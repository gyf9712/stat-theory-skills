"""Loads and validates the theory-pattern registry (shared data dir plus an optional data-only local overlay).

Fail closed: `load_registry` raises TheoryRegistryError (a ProofAuditError, exit code 2) carrying `.errors` when
anything is wrong; it never returns a partially valid registry.

Overlay layout (all paths relative to the overlay root, JSON and Markdown only):
    manifest.json   {"schema_version": 1, "namespace": "ACME", "files": {"patterns.json": "sha256:<hex>",
                                                                       "modules/x.md": "sha256:<hex>"}}
    patterns.json   same schema as the shared file; every id must start with LOCAL.<NAMESPACE>.
    modules/*.md    reference targets of overlay patterns
The manifest hash of a file is sha256 over the UTF-8 bytes of its text after CRLF -> LF normalisation, so a
checkout with different line endings still matches. Every file present must be listed and every listed file must
exist. An overlay can add patterns only: no id collision with shared ids, no new stages, enums or probes.
"""
import json
import os
import re
from pathlib import Path

from ..codec import canonical_sha256, normalize_newlines, parse_json_strict, sha256_bytes
from ..errors import GateError, ProofAuditError, UsageError
from ..registry import ENUMS, SHARED_DIR
from ..safepaths import contained, is_link_or_junction

SHARED_PATTERNS_DIR = SHARED_DIR / "theory-patterns"
SCHEMA_FILE = "patterns.schema.json"
NAMESPACE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
SHA_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
REL_FILE_RE = re.compile(r"^(?:manifest\.json|patterns\.json|modules/[A-Za-z0-9][A-Za-z0-9._-]*\.md)$")
REF_FILE_RE = re.compile(r"^modules/[A-Za-z0-9][A-Za-z0-9._-]*\.md$")
HEADING_RE = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$")
STAGE_KEYS = {"title", "depends_on", "cross_cutting"}


class TheoryRegistryError(ProofAuditError):
    exit_code = 2

    def __init__(self, message, errors=None, **detail):
        super().__init__(message, errors=errors or [], **detail)
        self.errors = list(errors or [])


class Registry:
    """Loaded registry. Attributes: patterns (id -> record), stages (id -> {title, depends_on, cross_cutting}),
    claim_types (claim type -> list of stage ids), stage_rules (blocking/passing statuses), origins (id ->
    'shared'|'local'), registry_sha256, overlay_sha256 (None without overlay), shared_dir, local_dir, namespace."""

    def __init__(self):
        self.patterns = {}
        self.stages = {}
        self.claim_types = {}
        self.stage_rules = {"blocking_statuses": [], "passing_statuses": []}
        self.origins = {}
        self.registry_sha256 = None
        self.overlay_sha256 = None
        self.shared_dir = None
        self.local_dir = None
        self.namespace = None

    def root_of(self, pattern_id):
        return self.local_dir if self.origins.get(pattern_id) == "local" else self.shared_dir


# ---------------------------------------------------------------- tiny JSON-schema subset validator
def _type_ok(value, t):
    if t == "string":
        return isinstance(value, str)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "array":
        return isinstance(value, list)
    if t == "object":
        return isinstance(value, dict)
    if t == "null":
        return value is None
    return False


def schema_errors(value, schema, root, where="$"):
    """Supports type, enum, pattern, minLength, minimum, required, properties, additionalProperties(false),
    items, minItems, uniqueItems and local $ref (#/definitions/x). Returns a list of error strings."""
    errs = []
    if "$ref" in schema:
        node = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        return schema_errors(value, node, root, where)
    t = schema.get("type")
    if t is not None:
        types = t if isinstance(t, list) else [t]
        if not any(_type_ok(value, x) for x in types):
            return ["%s: expected %s" % (where, "/".join(types))]
    if "enum" in schema and value not in schema["enum"]:
        errs.append("%s: %r not in %s" % (where, value, schema["enum"]))
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append("%s: %r does not match %s" % (where, value, schema["pattern"]))
        if len(value) < schema.get("minLength", 0):
            errs.append("%s: string too short" % where)
    if isinstance(value, int) and not isinstance(value, bool) and value < schema.get("minimum", value):
        errs.append("%s: below minimum %s" % (where, schema["minimum"]))
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                errs.append("%s: missing field %r" % (where, req))
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errs.extend(schema_errors(v, props[k], root, "%s.%s" % (where, k)))
            elif schema.get("additionalProperties") is False:
                errs.append("%s: unknown field %r" % (where, k))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errs.append("%s: needs at least %d item(s)" % (where, schema["minItems"]))
        if schema.get("uniqueItems"):
            seen = []
            for v in value:
                if v in seen:
                    errs.append("%s: duplicate item %r" % (where, v))
                seen.append(v)
        if "items" in schema:
            for i, v in enumerate(value):
                errs.extend(schema_errors(v, schema["items"], root, "%s[%d]" % (where, i)))
    return errs


# ---------------------------------------------------------------- file access
def _rel_ok(rel):
    return (isinstance(rel, str) and rel and "\\" not in rel and not rel.startswith("/") and ":" not in rel
            and ".." not in rel.split("/") and "" not in rel.split("/") and "." not in rel.split("/"))


def _read_json(path, what):
    try:
        return parse_json_strict(Path(path).read_bytes())
    except Exception as exc:  # noqa: BLE001
        raise TheoryRegistryError("cannot read %s: %s" % (what, exc), errors=["%s: %s" % (what, exc)])


def _read_text(path):
    return normalize_newlines(Path(path).read_bytes().decode("utf-8-sig"))


def _text_sha(text):
    return sha256_bytes(text.encode("utf-8"))


def _headings(text):
    return {m.group(1).strip() for m in (HEADING_RE.match(line) for line in text.split("\n")) if m}


def _module_hashes(root):
    out = {}
    mdir = Path(root) / "modules"
    if mdir.is_dir():
        for p in sorted(mdir.iterdir()):
            if p.is_file() and p.suffix == ".md":
                out["modules/" + p.name] = _text_sha(_read_text(p))
    return out


def _load_overlay(local_dir):
    """Returns (overlay_doc, namespace, patterns_doc). Every violation raises (fatal)."""
    root = Path(local_dir)
    if not root.is_absolute():
        raise TheoryRegistryError("--patterns-local must be an absolute path", errors=["overlay path not absolute"])
    if not root.is_dir():
        raise TheoryRegistryError("overlay directory does not exist: %s" % root, errors=["overlay missing"])
    if is_link_or_junction(root):
        raise TheoryRegistryError("overlay root is a symlink/junction", errors=["overlay root is a link"])
    errs = []
    present = {}
    for dirpath, dirnames, filenames in os.walk(str(root)):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        for d in list(dirnames):
            full = Path(dirpath) / d
            relname = ("" if rel_dir == "." else rel_dir + "/") + d
            if is_link_or_junction(full):
                errs.append("overlay entry %s is a symlink/junction" % relname)
                dirnames.remove(d)
            elif relname != "modules":
                errs.append("overlay directory %s not allowed (only modules/)" % relname)
                dirnames.remove(d)
        for f in filenames:
            full = Path(dirpath) / f
            rel = ("" if rel_dir == "." else rel_dir + "/") + f
            if is_link_or_junction(full):
                errs.append("overlay file %s is a symlink/junction" % rel)
            elif not REL_FILE_RE.match(rel):
                errs.append("overlay file %s not allowed (JSON manifest.json/patterns.json and modules/*.md only)"
                            % rel)
            else:
                present[rel] = full
    if errs:
        raise TheoryRegistryError("overlay rejected", errors=errs)
    for need in ("manifest.json", "patterns.json"):
        if need not in present:
            raise TheoryRegistryError("overlay lacks %s" % need, errors=["overlay lacks " + need])
    for rel, full in present.items():
        try:
            contained(root, full, "overlay file")
        except (GateError, UsageError) as exc:
            raise TheoryRegistryError("overlay path rejected: %s" % exc.message, errors=[exc.message])
    manifest = _read_json(present["manifest.json"], "overlay manifest.json")
    if (not isinstance(manifest, dict) or set(manifest) != {"schema_version", "namespace", "files"}
            or manifest.get("schema_version") != 1):
        raise TheoryRegistryError("overlay manifest.json must be {schema_version: 1, namespace, files}",
                                  errors=["bad overlay manifest shape"])
    ns = manifest["namespace"]
    if not isinstance(ns, str) or not NAMESPACE_RE.match(ns):
        raise TheoryRegistryError("overlay namespace must be uppercase ASCII [A-Z][A-Z0-9_]*",
                                  errors=["bad overlay namespace %r" % (ns,)])
    files = manifest["files"]
    if not isinstance(files, dict):
        raise TheoryRegistryError("overlay manifest files must be an object", errors=["bad files table"])
    for rel, h in files.items():
        if not _rel_ok(rel) or not REL_FILE_RE.match(rel) or rel == "manifest.json":
            errs.append("manifest lists a disallowed path %r" % (rel,))
        elif rel not in present:
            errs.append("manifest lists a missing file %s" % rel)
        elif not isinstance(h, str) or not SHA_RE.match(h):
            errs.append("manifest hash for %s is not sha256:<64 hex>" % rel)
    for rel in present:
        if rel != "manifest.json" and rel not in files:
            errs.append("overlay file %s is not listed in manifest.json" % rel)
    if errs:
        raise TheoryRegistryError("overlay manifest rejected", errors=errs)
    texts = {}
    for rel in sorted(files):
        try:
            texts[rel] = _read_text(present[rel])
        except UnicodeDecodeError as exc:
            errs.append("%s is not valid UTF-8: %s" % (rel, exc))
            continue
        if _text_sha(texts[rel]) != files[rel]:
            errs.append("hash mismatch for %s" % rel)
    if errs:
        raise TheoryRegistryError("overlay hash check failed", errors=errs)
    patterns_doc = _read_json(present["patterns.json"], "overlay patterns.json")
    overlay_doc = {"manifest": manifest, "patterns": patterns_doc,
                   "modules": {rel: _text_sha(t) for rel, t in texts.items() if rel.startswith("modules/")}}
    return overlay_doc, ns, patterns_doc


def load_registry(shared_dir=None, local_dir=None):
    """Load shared (and optionally overlay) data, validate, and return a Registry. Raises TheoryRegistryError."""
    shared = Path(shared_dir) if shared_dir else SHARED_PATTERNS_DIR
    shared = shared.resolve() if shared.exists() else shared
    if not shared.is_dir():
        raise TheoryRegistryError("shared theory-patterns dir not found: %s" % shared, errors=["shared dir missing"])
    patterns_doc = _read_json(shared / "patterns.json", "patterns.json")
    stages_doc = _read_json(shared / "stages.json", "stages.json")
    reg = Registry()
    reg.shared_dir = shared
    if not isinstance(patterns_doc, dict) or not isinstance(patterns_doc.get("patterns"), list):
        raise TheoryRegistryError("patterns.json must be {schema_version, patterns: [...]}",
                                  errors=["bad patterns.json shape"])
    if not isinstance(stages_doc, dict) or not isinstance(stages_doc.get("stages"), dict) \
            or not isinstance(stages_doc.get("claim_types"), dict):
        raise TheoryRegistryError("stages.json must contain stages and claim_types", errors=["bad stages.json shape"])
    reg.stages = stages_doc["stages"]
    reg.claim_types = stages_doc["claim_types"]
    reg.stage_rules = {"blocking_statuses": stages_doc.get("blocking_statuses"),
                       "passing_statuses": stages_doc.get("passing_statuses")}
    errs = []
    for rec in patterns_doc["patterns"]:
        pid = rec.get("id") if isinstance(rec, dict) else None
        if not isinstance(pid, str):
            errs.append("a pattern record has no string id")
        elif pid in reg.patterns:
            errs.append("duplicate pattern id %s" % pid)
        else:
            reg.patterns[pid] = rec
            reg.origins[pid] = "shared"
    shared_doc = {"patterns": patterns_doc, "stages": stages_doc, "modules": _module_hashes(shared)}
    overlay_doc = None
    if local_dir:
        overlay_doc, ns, opatterns = _load_overlay(local_dir)
        reg.local_dir = Path(local_dir).resolve()
        reg.namespace = ns
        if not isinstance(opatterns, dict) or not isinstance(opatterns.get("patterns"), list):
            raise TheoryRegistryError("overlay patterns.json must be {schema_version, patterns: [...]}",
                                      errors=["bad overlay patterns.json shape"])
        for rec in opatterns["patterns"]:
            pid = rec.get("id") if isinstance(rec, dict) else None
            if not isinstance(pid, str):
                errs.append("an overlay pattern record has no string id")
            elif pid in reg.patterns:
                errs.append("overlay id %s collides with an existing id (no override)" % pid)
            else:
                reg.patterns[pid] = rec
                reg.origins[pid] = "local"
    reg.overlay_sha256 = canonical_sha256(overlay_doc) if overlay_doc is not None else None
    reg.registry_sha256 = canonical_sha256({"shared": shared_doc, "overlay": overlay_doc})
    errs.extend(validate(reg))
    if errs:
        raise TheoryRegistryError("theory registry is invalid (%d error(s))" % len(errs), errors=errs)
    return reg


# ---------------------------------------------------------------- validation
def _stage_errors(reg):
    errs = []
    stages = reg.stages
    if not stages:
        return ["stages.json: no stages"]
    for sid, st in stages.items():
        if not isinstance(st, dict) or set(st) != STAGE_KEYS:
            errs.append("stage %s: must have exactly %s" % (sid, sorted(STAGE_KEYS)))
            continue
        if not re.match(r"^[A-Z][A-Z0-9_]*$", sid):
            errs.append("stage id %s must be uppercase ASCII" % sid)
        if not isinstance(st["title"], str) or not st["title"]:
            errs.append("stage %s: empty title" % sid)
        if not isinstance(st["cross_cutting"], bool):
            errs.append("stage %s: cross_cutting must be boolean" % sid)
        if not isinstance(st["depends_on"], list):
            errs.append("stage %s: depends_on must be a list" % sid)
            continue
        for d in st["depends_on"]:
            if d not in stages:
                errs.append("stage %s: depends_on unknown stage %r" % (sid, d))
        if st.get("cross_cutting") is True and st["depends_on"]:
            errs.append("stage %s: a cross-cutting stage has no dependencies" % sid)
    cc = {s for s, st in stages.items() if isinstance(st, dict) and st.get("cross_cutting") is True}
    for sid, st in stages.items():
        if isinstance(st, dict) and isinstance(st.get("depends_on"), list):
            for d in st["depends_on"]:
                if d in cc:
                    errs.append("stage %s: depends on cross-cutting stage %s" % (sid, d))
    # acyclic (Kahn)
    deps = {s: [d for d in st["depends_on"] if d in stages] for s, st in stages.items()
            if isinstance(st, dict) and isinstance(st.get("depends_on"), list)}
    indeg = {s: len(d) for s, d in deps.items()}
    ready = sorted(s for s, n in indeg.items() if n == 0)
    done = 0
    while ready:
        s = ready.pop()
        done += 1
        for t, d in deps.items():
            if s in d:
                indeg[t] -= 1
                if indeg[t] == 0:
                    ready.append(t)
    if done != len(deps):
        errs.append("stages.json: dependency cycle among %s" % sorted(s for s, n in indeg.items() if n > 0))
    for ct, lst in reg.claim_types.items():
        if not isinstance(lst, list) or not lst or not all(x in stages for x in lst) or len(set(lst)) != len(lst):
            errs.append("claim_type %s: must list distinct known stage ids" % ct)
    if "general" not in reg.claim_types:
        errs.append("claim_types lacks 'general'")
    enum = set(ENUMS["theory_stage_status"])
    bl, ps = reg.stage_rules.get("blocking_statuses"), reg.stage_rules.get("passing_statuses")
    if not isinstance(bl, list) or not isinstance(ps, list) or set(bl) | set(ps) != enum or set(bl) & set(ps):
        errs.append("blocking_statuses and passing_statuses must partition enums.json theory_stage_status")
    return errs


def validate(registry):
    """Return a list of error strings (empty = valid): structural schema, unique ids, uppercase ASCII ids, overlay
    namespace prefix, enum membership (categories, axis A, probes), reference files and heading anchors, stage
    references, acyclic stage DAG, unique variant/set/hypothesis/failure-mode ids, probe subsets."""
    errs = _stage_errors(registry)
    shared = registry.shared_dir
    try:
        schema = parse_json_strict((Path(shared) / SCHEMA_FILE).read_bytes())
    except Exception as exc:  # noqa: BLE001
        return errs + ["%s: %s" % (SCHEMA_FILE, exc)]
    probes_enum = set(ENUMS["theory_probe_id"])
    if set(schema["definitions"]["probe_id"]["enum"]) != probes_enum:
        errs.append("%s probe enum differs from enums.json theory_probe_id" % SCHEMA_FILE)
    doc = {"schema_version": 1, "patterns": list(registry.patterns.values())}
    errs.extend(schema_errors(doc, schema, schema))
    cats, axa = set(ENUMS["issue_categories_known"]), set(ENUMS["axis_a"])
    heading_cache = {}
    for pid in sorted(registry.patterns):
        p = registry.patterns[pid]
        if not isinstance(p, dict) or p.get("id") != pid:
            errs.append("%s: record id mismatch" % pid)
            continue
        origin = registry.origins.get(pid, "shared")
        if origin == "local":
            prefix = "LOCAL.%s." % registry.namespace
            if not pid.startswith(prefix):
                errs.append("%s: overlay ids must start with %s" % (pid, prefix))
        elif pid.startswith("LOCAL."):
            errs.append("%s: shared ids may not use the LOCAL. prefix" % pid)
        for k in ("stage_ids", "variants", "failure_modes", "probes", "references", "triggers"):
            if k not in p:
                break
        else:
            _pattern_errors(registry, pid, p, origin, cats, axa, probes_enum, heading_cache, errs)
    return errs


def _pattern_errors(registry, pid, p, origin, cats, axa, probes_enum, heading_cache, errs):
    if not isinstance(p["stage_ids"], list):
        return
    for s in p["stage_ids"]:
        if s not in registry.stages:
            errs.append("%s: unknown stage id %r" % (pid, s))
    trig = p["triggers"]
    if isinstance(trig, dict):
        for key in ("keywords", "latex_features", "negative_signals"):
            for t in trig.get(key, []) if isinstance(trig.get(key), list) else []:
                if isinstance(t, str) and (t != t.strip()):
                    errs.append("%s: trigger %r has leading/trailing whitespace" % (pid, t))
        for t in trig.get("keywords", []) if isinstance(trig.get("keywords"), list) else []:
            if isinstance(t, str) and t != t.lower():
                errs.append("%s: keyword %r must be lowercase" % (pid, t))
        if not trig.get("keywords") and not trig.get("latex_features"):
            errs.append("%s: needs at least one positive trigger" % pid)
    pprobes = [x for x in p["probes"] if isinstance(x, str)] if isinstance(p["probes"], list) else []
    for x in pprobes:
        if x not in probes_enum:
            errs.append("%s: unknown probe %r" % (pid, x))
    seen = {"variant": set(), "set": set(), "hyp": set()}
    for v in p["variants"] if isinstance(p["variants"], list) else []:
        if not isinstance(v, dict):
            continue
        if v.get("variant_id") in seen["variant"]:
            errs.append("%s: duplicate variant id %s" % (pid, v.get("variant_id")))
        seen["variant"].add(v.get("variant_id"))
        for s in v.get("hypothesis_sets", []) if isinstance(v.get("hypothesis_sets"), list) else []:
            if not isinstance(s, dict):
                continue
            sid = s.get("set_id")
            if sid in seen["set"]:
                errs.append("%s: duplicate set id %s" % (pid, sid))
            seen["set"].add(sid)
            for h in s.get("all_of", []) if isinstance(s.get("all_of"), list) else []:
                if not isinstance(h, dict):
                    continue
                hid = h.get("id")
                if hid in seen["hyp"]:
                    errs.append("%s: duplicate hypothesis id %s" % (pid, hid))
                seen["hyp"].add(hid)
                if isinstance(hid, str) and isinstance(sid, str) and not hid.startswith(sid + "."):
                    errs.append("%s: hypothesis id %s does not belong to set %s" % (pid, hid, sid))
                pr = h.get("probe")
                if pr is not None and pr not in probes_enum:
                    errs.append("%s: hypothesis %s names unknown probe %r" % (pid, hid, pr))
                elif pr is not None and pr not in pprobes:
                    errs.append("%s: hypothesis %s probe %s not listed in the pattern's probes" % (pid, hid, pr))
    fm_seen = set()
    for fm in p["failure_modes"] if isinstance(p["failure_modes"], list) else []:
        if not isinstance(fm, dict):
            continue
        if fm.get("id") in fm_seen:
            errs.append("%s: duplicate failure mode id %s" % (pid, fm.get("id")))
        fm_seen.add(fm.get("id"))
        cat = fm.get("category")
        if cat is not None and cat not in cats:
            errs.append("%s: failure mode %s has unknown category %r" % (pid, fm.get("id"), cat))
        for a in fm.get("axis_a_candidates", []) if isinstance(fm.get("axis_a_candidates"), list) else []:
            if a not in axa:
                errs.append("%s: failure mode %s has unknown axis A value %r" % (pid, fm.get("id"), a))
    root = registry.root_of(pid)
    for ref in p["references"] if isinstance(p["references"], list) else []:
        if not isinstance(ref, dict):
            continue
        rel, anchor = ref.get("file"), ref.get("anchor")
        if not isinstance(rel, str) or not REF_FILE_RE.match(rel) or not _rel_ok(rel):
            errs.append("%s: reference file %r must be modules/<name>.md" % (pid, rel))
            continue
        full = Path(root) / rel
        if not full.is_file() or is_link_or_junction(full):
            errs.append("%s: reference file %s does not exist" % (pid, rel))
            continue
        if full not in heading_cache:
            try:
                heading_cache[full] = _headings(_read_text(full))
            except UnicodeDecodeError:
                heading_cache[full] = set()
        if anchor not in heading_cache[full]:
            errs.append("%s: anchor %r is not a heading in %s" % (pid, anchor, rel))


# ---------------------------------------------------------------- propagation
def derive_blocked_by(stage_status, registry):
    """Map every stage in `stage_status` ({stage_id: theory_stage_status}) to the sorted list of stage ids that block it.

    The sub-graph is the set of stages present in `stage_status`; stages of stages.json that are absent are
    skipped and dependencies pass through them (so a finite-sample claim that omits L30 still sees L2x directly
    under L40). Cross-cutting stages (X_*) are outside the DAG: they are never blocked and never block.
    blocked_by(S) is the set of NEAREST upstream present stages whose status is in blocking_statuses
    (FAIL, BLOCKED, UNRESOLVED, CONDITIONAL): walking up depends_on edges, a stage with a blocking status is
    collected and the walk stops there (a further-upstream blocker behind it is its own business); PASS and
    NOT_APPLICABLE stages are traversed. A stage's own status is irrelevant to its blocked_by.
    Unknown stage ids or statuses raise TheoryRegistryError (fail closed)."""
    if not isinstance(stage_status, dict):
        raise TheoryRegistryError("stage_status must be an object", errors=["stage_status not an object"])
    errs = []
    enum = set(ENUMS["theory_stage_status"])
    for s, v in stage_status.items():
        if s not in registry.stages:
            errs.append("unknown stage id %r" % (s,))
        if v not in enum:
            errs.append("unknown stage status %r for %s" % (v, s))
    if errs:
        raise TheoryRegistryError("bad stage_status", errors=errs)
    bad = set(registry.stage_rules["blocking_statuses"])
    out = {}
    for s in sorted(stage_status):
        if registry.stages[s]["cross_cutting"]:
            out[s] = []
            continue
        found, seen = set(), set()
        stack = list(registry.stages[s]["depends_on"])
        while stack:
            u = stack.pop()
            if u in seen:
                continue
            seen.add(u)
            if u in stage_status and not registry.stages[u]["cross_cutting"] and stage_status[u] in bad:
                found.add(u)
            else:
                stack.extend(registry.stages[u]["depends_on"])
        out[s] = sorted(found)
    return out
