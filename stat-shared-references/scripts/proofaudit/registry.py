"""Loads enums.json and artifact-paths.json at import and validates their shape."""
import json
import re
from pathlib import Path

SHARED_DIR = Path(__file__).resolve().parents[2]
ENUMS_PATH = SHARED_DIR / "enums.json"
PATHS_PATH = SHARED_DIR / "artifact-paths.json"


class RegistryError(RuntimeError):
    pass


def _load(path):
    try:
        with open(path, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise RegistryError("cannot load %s: %s" % (path, exc))


ENUMS = _load(ENUMS_PATH)
_PATHS_DOC = _load(PATHS_PATH)
PATHS = _PATHS_DOC["paths"]
AUTHORITY_NAMES = list(_PATHS_DOC["authority"])
INIT_DIRS = list(_PATHS_DOC["dirs_created_by_init"])

_REQUIRED_LISTS = [
    "severity", "axis_a", "axis_b", "responsibility", "issue_state", "open_issue_states", "disposition",
    "input_provenance", "verification_status", "result_verdict", "global_verdict", "workflow_state",
    "review_call_state", "review_blocking_states", "review_role", "evidence_kind",
    "s0s1_allowed_evidence_kind", "theorem_kinds", "auditable_kinds", "prompt_forbidden_phrases",
    # round 2 additions
    "review_error_codes", "review_blocking_error_codes", "review_trace_status", "review_providers",
    "prompt_forbidden_patterns", "local_check_status", "local_check_passing_status", "local_check_sketch_class",
    "local_check_step_status", "dropped_term_disposition", "evidence_ref_types", "evidence_ref_types_available",
    "paper_citation_max_verification", "claim_status", "inventory_kinds", "unit_verification_status",
    "writer_result", "event_actions",
]
_REQUIRED_STRINGS = ["waiver_receipt_kind"]
# (subset key, superset key): every value of the first must appear in the second
_SUBSETS = [
    ("open_issue_states", "issue_state"), ("review_blocking_states", "review_call_state"),
    ("review_blocking_error_codes", "review_error_codes"), ("local_check_passing_status", "local_check_status"),
    ("evidence_ref_types_available", "evidence_ref_types"), ("theorem_kinds", "inventory_kinds"),
    ("auditable_kinds", "theorem_kinds"), ("main_result_kinds", "theorem_kinds"),
    ("s0s1_allowed_evidence_kind", "evidence_kind"), ("verification_satisfying_pass", "verification_status"),
    ("verification_requires_evidence", "verification_status"), ("review_state_changing_roles", "review_role"),
    ("review_unit_roles", "review_role"), ("exact_numeric_modes", "numeric_mode"),
    ("paper_citation_max_verification", "verification_status"),
]


def _validate():
    for key in _REQUIRED_LISTS:
        if not isinstance(ENUMS.get(key), list) or not ENUMS[key]:
            raise RegistryError("enums.json: missing or empty list %r" % key)
    for key in _REQUIRED_STRINGS:
        if not isinstance(ENUMS.get(key), str) or not ENUMS[key]:
            raise RegistryError("enums.json: missing or empty string %r" % key)
    for key, sup in _SUBSETS:
        extra = set(ENUMS.get(key) or []) - set(ENUMS.get(sup) or [])
        if extra:
            raise RegistryError("enums.json: %s has values not in %s: %s" % (key, sup, sorted(extra)))
    for key in ("review_error_codes", "review_trace_status", "review_providers", "claim_status",
                "dropped_term_disposition", "unit_verification_status", "writer_result"):
        vals = ENUMS[key]
        if len(set(vals)) != len(vals) or not all(isinstance(v, str) and v for v in vals):
            raise RegistryError("enums.json: %s must be unique non-empty strings" % key)
    for pat in ENUMS["prompt_forbidden_patterns"]:
        try:
            re.compile(pat)
        except re.error as exc:
            raise RegistryError("enums.json: prompt_forbidden_patterns entry does not compile: %r (%s)" % (pat, exc))
    if set(ENUMS["writer_result"]) != {"DRAFTED_COMPLETE", "BLOCKED"}:
        raise RegistryError("enums.json: writer_result must be DRAFTED_COMPLETE/BLOCKED")
    if len(ENUMS["unit_verification_status"]) != 5:
        raise RegistryError("enums.json: unit_verification_status must have the five per-unit statuses")
    if set(ENUMS["inventory_kinds"]) - set(ENUMS["theorem_kinds"]) != {"remark", "example"}:
        raise RegistryError("enums.json: inventory_kinds must be theorem_kinds plus remark and example")
    # env_aliases is the single alias table shared with proof_index_rules.py (R2 #14); a missing table is not fatal
    # here (tex_index falls back to its built-in copy with a WARN) but a malformed one is
    aliases = ENUMS.get("env_aliases")
    if aliases is not None:
        if not isinstance(aliases, dict) or set(aliases.values()) - set(ENUMS["inventory_kinds"]):
            raise RegistryError("enums.json: env_aliases maps to a kind outside inventory_kinds")
        known = set(ENUMS["inventory_kinds"]) | set(aliases)
        if set(ENUMS.get("env_alias_prefixes") or []) - known:
            raise RegistryError("enums.json: env_alias_prefixes has an entry that is not a kind or alias")
        try:
            re.compile(ENUMS.get("env_alias_prefix_remainder") or "")
        except re.error as exc:
            raise RegistryError("enums.json: env_alias_prefix_remainder does not compile (%s)" % exc)
    appr = ENUMS.get("approved_template_sha256")
    if (not isinstance(appr, dict) or not appr
            or not all(isinstance(k, str) and k == Path(k).name and re.fullmatch(r"sha256:[0-9a-f]{64}", str(v))
                       for k, v in appr.items())):
        raise RegistryError("enums.json: approved_template_sha256 must map bare template names to sha256 hashes")
    if "PENDING_PREDECESSOR_CLAUSE" not in ENUMS["input_provenance"]:
        raise RegistryError("enums.json: input_provenance lacks PENDING_PREDECESSOR_CLAUSE")
    if set(ENUMS["review_call_state"]) != {"PENDING", "RETURNED", "TIMEOUT", "ERROR"}:
        raise RegistryError("enums.json: review_call_state must be PENDING/RETURNED/TIMEOUT/ERROR")
    if set(ENUMS["result_verdict"]) != {"AUDIT_PASS", "AUDIT_PASS_CONDITIONAL", "ISSUE_RECORDED", "UNFINISHED"}:
        raise RegistryError("enums.json: bad result_verdict set")
    matrix = ENUMS["severity_matrix"]
    for a in ENUMS["axis_a"]:
        for b in ENUMS["axis_b"]:
            if matrix.get(a, {}).get(b) not in ENUMS["severity"]:
                raise RegistryError("enums.json: severity_matrix missing %s x %s" % (a, b))
    if set(ENUMS["mechanical_severity_to_s"].values()) - set(ENUMS["severity"]):
        raise RegistryError("enums.json: bad mechanical_severity_to_s")
    for role in ENUMS["review_role"]:
        if ENUMS["role_objective"].get(role) not in ENUMS["review_objectives"]:
            raise RegistryError("enums.json: role %s has no objective" % role)
    for name in ("results", "events", "review_calls", "run", "issues", "inputs", "graph", "frozen_manifest",
                 "inbox", "lock", "statement", "paper_audit_export"):
        if name not in PATHS:
            raise RegistryError("artifact-paths.json: missing logical name %r" % name)
    for name in AUTHORITY_NAMES + INIT_DIRS:
        if name not in PATHS:
            raise RegistryError("artifact-paths.json: authority/dir name %r not in paths" % name)
    for name, rel in PATHS.items():
        if rel.startswith("/") or ":" in rel.split("{")[0] or ".." in rel.split("/"):
            raise RegistryError("artifact-paths.json: %s must be workspace-relative: %s" % (name, rel))


_validate()


def check_code_constants():
    """Cross-check that every enum-like value hard-coded in the package exists in enums.json.

    Returns a list of problems (empty = consistent). Imports lazily because the modules import this one.
    """
    import inspect
    from . import findings, localcheck, reports, reviews, state, tex_index
    probs = []

    def need(label, values, key):
        have = ENUMS[key] if isinstance(ENUMS[key], list) else list(ENUMS[key])
        miss = sorted(set(values) - set(have))
        if miss:
            probs.append("%s: %s not in enums.json[%s]" % (label, miss, key))

    need("state.TRANSITIONS", set(state.TRANSITIONS) | {t for v in state.TRANSITIONS.values() for t in v},
         "workflow_state")
    need("state.ADVANCE_TARGETS", state.ADVANCE_TARGETS, "workflow_state")
    need("findings.ISSUE_STATE_MOVES", set(findings.ISSUE_STATE_MOVES)
         | {t for v in findings.ISSUE_STATE_MOVES.values() for t in v}, "issue_state")
    need("findings.SEMANTIC_EDGE_TYPES", findings.SEMANTIC_EDGE_TYPES, "dependency_edge_type")
    import pathlib
    pkg = pathlib.Path(__file__).resolve().parent
    emitted = set()
    for f in sorted(pkg.glob("*.py")):
        emitted.update(re.findall(r"\.commit\(\s*\"([a-z_]+)\"", f.read_text(encoding="utf-8")))
    need("tx.commit literals", emitted, "event_actions")
    need("tex_index.INVENTORY_KINDS", tex_index.INVENTORY_KINDS, "inventory_kinds")
    need("tex_index.AUDITABLE_KINDS", tex_index.AUDITABLE_KINDS, "auditable_kinds")
    need("tex_index.INVENTORY_ONLY_ALIASES", tex_index.INVENTORY_ONLY_ALIASES.values(), "inventory_kinds")
    src = {m.__name__.rsplit(".", 1)[-1]: inspect.getsource(m) for m in (reviews, findings, reports, localcheck)}
    for name, text in src.items():
        for m in re.finditer(r"trace_status[\"')\]]* *[!=]=+ *\"([A-Z_]+)\"", text):
            need("%s trace_status literal" % name, [m.group(1)], "review_trace_status")
        for m in re.finditer(r"\"(codex-mcp)\"", text):
            need("%s provider literal" % name, [m.group(1)], "review_providers")
    codes = set(ENUMS["review_error_codes"])
    for m in re.finditer(r"\"([A-Z][A-Z_]{3,})\"", src["reviews"]):
        # a quoted constant that is a known code spelling in a different case-set would be a typo of one
        w = m.group(1)
        if w not in codes and re.fullmatch(r"(TIMEOUT|QUOTA_\w+|ORPHAN\w+|MALFORMED\w*|REVIEW_UNAV\w*|NOT_RUN|CONFIG_\w+"
                                           r"|RECEIPT_\w+|INPUT_\w+|PROMPT_\w+|UNKNOWN\w*)", w):
            probs.append("reviews.py: %r looks like a review error code but is not in enums.json" % w)
    if "waiver_receipt_kind" not in src["findings"]:
        probs.append("findings.py does not read enums.json waiver_receipt_kind")
    for key in ("review_error_codes", "review_blocking_error_codes"):
        if "TIMEOUT" not in ENUMS[key] or "QUOTA_WAIT" not in ENUMS[key]:
            probs.append("enums.json[%s] must contain TIMEOUT and QUOTA_WAIT" % key)
    return probs


def enum(name):
    return ENUMS[name]
