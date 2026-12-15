"""Conservative LaTeX scanner: theorem-like environments, proofs, labels, refs, dependency graph.

Fail-closed policy: nested theorem-like environments, unmatched environments and duplicate labels
are reported as INDEX_AMBIGUOUS instead of being guessed.
"""
import re
from pathlib import Path

from .codec import semantic_normalize, sha256_bytes
from .registry import ENUMS

# Theorem-kind sets (finding #22). enums.json keys `inventory_kinds` (every kind that is indexed and may be
# cited, e.g. remark/example) and `auditable_kinds` (kinds that get an audit verdict) are read when present;
# otherwise the built-ins below apply. Module attributes are read at call time so tests can override them.
BUILTIN_INVENTORY_KINDS = list(ENUMS["theorem_kinds"])
INVENTORY_KINDS = list(ENUMS.get("inventory_kinds") or BUILTIN_INVENTORY_KINDS)
AUDITABLE_KINDS = list(ENUMS.get("auditable_kinds") or [])
# Environment-alias table (R2 #14): ONE table, enums.json `env_aliases` (+ `env_alias_prefixes` /
# `env_alias_prefix_remainder`), shared with proof_index_rules.py. The built-in copy is a fallback only and
# every use of it is reported through ALIAS_WARNINGS (scan_sources turns it into a freeze warning).
BUILTIN_ENV_ALIASES = {
    "thm": "theorem", "theo": "theorem", "thrm": "theorem", "lem": "lemma", "lemm": "lemma",
    "prop": "proposition", "propo": "proposition", "prp": "proposition", "cor": "corollary", "coro": "corollary",
    "corol": "corollary", "defn": "definition", "def": "definition", "dfn": "definition", "defi": "definition",
    "defin": "definition", "ass": "assumption", "assump": "assumption", "asm": "assumption",
    "assum": "assumption", "asmp": "assumption", "assumptions": "assumption", "cond": "condition",
    "conj": "conjecture", "hyp": "hypothesis", "hypo": "hypothesis", "clm": "claim", "fct": "fact",
    "propty": "property", "rem": "remark", "rmk": "remark", "rema": "remark", "ex": "example", "exa": "example",
    "exmp": "example", "exam": "example"}
BUILTIN_PREFIXES = ["theorem", "lemma", "proposition", "corollary", "conjecture", "definition", "assumption",
                    "hypothesis", "remark", "thm", "lem"]
BUILTIN_PREFIX_REMAINDER = r"^(?:[A-Za-z]|\d+|app|main|supp|bis|prime)?$"
ALIAS_WARNINGS = []


def _load_alias_table():
    tbl = ENUMS.get("env_aliases")
    if isinstance(tbl, dict) and tbl:
        return (dict(tbl), list(ENUMS.get("env_alias_prefixes") or BUILTIN_PREFIXES),
                ENUMS.get("env_alias_prefix_remainder") or BUILTIN_PREFIX_REMAINDER, "enums.json")
    msg = "enums.json has no env_aliases table: using the built-in alias copy (WARN: may disagree with proof_index)"
    ALIAS_WARNINGS.append({"code": "env_aliases_builtin_fallback", "message": msg})
    import sys
    sys.stderr.write("WARN: proofaudit.tex_index: " + msg + "\n")
    return dict(BUILTIN_ENV_ALIASES), list(BUILTIN_PREFIXES), BUILTIN_PREFIX_REMAINDER, "builtin"


ENV_ALIASES, ENV_ALIAS_PREFIXES, ENV_ALIAS_PREFIX_REMAINDER, ALIAS_SOURCE = _load_alias_table()
INVENTORY_ONLY_ALIASES = {}      # kept for API compatibility: remark/example aliases now live in env_aliases


def alias_kind(word):
    """Canonical kind for an environment name / title word via the shared table (exact alias or canonical name,
    or canonical-name-with-short-suffix like thmA); None when unknown. Honours the active INVENTORY_KINDS."""
    base = word.rstrip("*")
    k = base if base in INVENTORY_KINDS else (ENV_ALIASES.get(base) or INVENTORY_ONLY_ALIASES.get(base))
    if k is None:
        for pre in sorted(ENV_ALIAS_PREFIXES, key=len, reverse=True):
            if base.startswith(pre) and re.match(ENV_ALIAS_PREFIX_REMAINDER, base[len(pre):]):
                k = pre if pre in INVENTORY_KINDS else ENV_ALIASES.get(pre)
                break
    return k if k in INVENTORY_KINDS else None


def kind_sets():
    """Which kind sets are active and which enums.json keys are missing (for reporting / contract checks)."""
    missing = [k for k in ("inventory_kinds", "auditable_kinds") if not ENUMS.get(k)]
    return {"inventory_kinds": list(INVENTORY_KINDS), "auditable_kinds": list(AUDITABLE_KINDS),
            "inventory_from_enums": bool(ENUMS.get("inventory_kinds")),
            "auditable_from_enums": bool(ENUMS.get("auditable_kinds")), "missing_enum_keys": missing}


VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "comment"}
TOKEN_RE = re.compile(r"\\(begin|end)\{([^{}]+)\}")
LABEL_RE = re.compile(r"\\label\{([^{}]+)\}")
REF_RE = re.compile(r"\\(?:[cC]ref|[cC]refrange|autoref|eqref|ref|vref|Vref|labelcref|nameref|pageref|subref)\*?"
                    r"(?:\[[^\]]*\])?\{([^{}]*)\}(?:\{([^{}]*)\})?")
HYPERREF_RE = re.compile(r"\\hyperref\[([^\]]*)\]")
NEWTHM_RE = re.compile(r"\\newtheorem\*?\{(\w+)\}(?:\[[^\]]*\])?\{([^{}]*)\}")
DECLTHM_RE = re.compile(r"\\declaretheorem(?:\[([^\]]*)\])?\{(\w+)\}")
INPUT_RE = re.compile(r"\\(?:input|include)\{([^{}]+)\}")
DISPLAY_ENVS = {"equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*",
                "eqnarray", "eqnarray*", "split", "aligned", "cases", "array", "tabular", "figure", "table"}


def mask_comments(text):
    out = []
    for line in text.split("\n"):
        i, n = 0, len(line)
        cut = None
        while i < n:
            ch = line[i]
            if ch == "\\":
                if line.startswith("\\verb", i) and not (i + 5 < n and line[i + 5].isalpha()):
                    j = i + 5
                    if j < n and line[j] == "*":
                        j += 1
                    if j < n:
                        k = line.find(line[j], j + 1)
                        i = (k + 1) if k >= 0 else n
                        continue
                i += 2
                continue
            if ch == "%":
                cut = i
                break
            i += 1
        out.append(line if cut is None else line[:cut] + " " * (n - cut))
    return "\n".join(out)


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def kind_of(envname, extra):
    base = envname.rstrip("*")
    if base in extra:
        return extra[base]
    return alias_kind(base)


def _kind_from_word(word):
    if word in INVENTORY_KINDS:
        return word
    k = ENV_ALIASES.get(word) or INVENTORY_ONLY_ALIASES.get(word)
    return k if k in INVENTORY_KINDS else None


def discover_theorem_envs(text):
    """Map custom environment names to kinds from \\newtheorem / \\declaretheorem."""
    extra, warns = {}, []
    masked = mask_comments(text)
    for m in NEWTHM_RE.finditer(masked):
        name, title = m.group(1), m.group(2).strip().lower()
        first = re.split(r"[\s~]+", title)[0] if title else ""
        k = _kind_from_word(first)
        if k is None and first.endswith("s") and first[:-1] in INVENTORY_KINDS:
            k = first[:-1]
        if k:
            extra[name] = k
        elif name not in ("remark", "example", "notation", "rem", "ex", "exa", "note", "proof"):
            warns.append({"code": "unknown_theorem_env", "env": name, "title": title})
    for m in DECLTHM_RE.finditer(masked):
        name = m.group(2)
        opts = m.group(1) or ""
        t = re.search(r"name\s*=\s*\{?([A-Za-z ]+)\}?", opts)
        first = (t.group(1).strip().lower().split()[0] if t else name.lower())
        k = _kind_from_word(first)
        if k:
            extra[name] = k
    return extra, warns


def tokenize_envs(masked):
    """Yield ('begin'|'end', name, start, end). Skips verbatim-like bodies."""
    toks = []
    pos = 0
    while True:
        m = TOKEN_RE.search(masked, pos)
        if not m:
            break
        kind, name = m.group(1), m.group(2)
        if kind == "begin" and name in VERBATIM_ENVS:
            endpat = "\\end{%s}" % name
            j = masked.find(endpat, m.end())
            pos = (j + len(endpat)) if j >= 0 else len(masked)
            continue
        toks.append((kind, name, m.start(), m.end()))
        pos = m.end()
    return toks


def parse_env_tree(masked):
    """Return (blocks, problems). block = dict(name, start, end, body_start, body_end, depth, parent)."""
    stack, blocks, problems = [], [], []
    for kind, name, s, e in tokenize_envs(masked):
        if kind == "begin":
            stack.append({"name": name, "start": s, "body_start": e})
        else:
            # find matching begin
            j = len(stack) - 1
            while j >= 0 and stack[j]["name"] != name:
                j -= 1
            if j < 0:
                problems.append({"code": "unmatched_end", "env": name, "pos": s})
                continue
            for dropped in stack[j + 1:]:
                problems.append({"code": "unmatched_begin", "env": dropped["name"], "pos": dropped["start"]})
            top = stack[j]
            del stack[j:]
            blocks.append({"name": name, "start": top["start"], "end": e, "body_start": top["body_start"],
                           "body_end": s, "depth": len(stack)})
    for rest in stack:
        problems.append({"code": "unmatched_begin", "env": rest["name"], "pos": rest["start"]})
    blocks.sort(key=lambda b: (b["start"], -b["end"]))
    return blocks, problems


def _children(block, blocks):
    return [b for b in blocks if b is not block and b["start"] >= block["body_start"] and b["end"] <= block["body_end"]]


def split_optional(masked, body_start, body_end):
    """If body starts with [..] return (title, content_start)."""
    i = body_start
    while i < body_end and masked[i] in " \t\n":
        i += 1
    if i < body_end and masked[i] == "[":
        depth, j = 0, i
        while j < body_end:
            if masked[j] == "[":
                depth += 1
            elif masked[j] == "]":
                depth -= 1
                if depth == 0:
                    return masked[i + 1:j], j + 1
            j += 1
    return None, body_start


def extract_refs(masked, offset=0):
    out = []
    for m in REF_RE.finditer(masked):
        labels = [x.strip() for x in m.group(1).split(",") if x.strip()]
        if m.group(2) and "crefrange" in m.group(0)[:12].lower():
            labels.append(m.group(2).strip())
        for lab in labels:
            out.append({"label": lab, "pos": offset + m.start()})
    for m in HYPERREF_RE.finditer(masked):
        out.append({"label": m.group(1).strip(), "pos": offset + m.start()})
    return out


def extract_file(rel_path, text, extra_envs=None):
    """Scan one normalized file. Returns dict(units, proofs, labels, refs, warnings, ambiguities)."""
    extra = dict(extra_envs or {})
    more, warns = discover_theorem_envs(text)
    extra.update(more)
    masked = mask_comments(text)
    blocks, problems = parse_env_tree(masked)
    ambiguities = [dict(p, path=rel_path, line=line_of(text, p["pos"]), code="INDEX_AMBIGUOUS:" + p["code"])
                   for p in problems]
    units, proofs, ordinal_by_kind = [], [], {}
    thm_blocks = [b for b in blocks if kind_of(b["name"], extra)]
    for b in thm_blocks:
        parent_thm = [p for p in thm_blocks if p is not b and p["start"] <= b["start"] and p["end"] >= b["end"]]
        if parent_thm:
            ambiguities.append({"code": "INDEX_AMBIGUOUS:nested_theorem_env", "path": rel_path,
                                "line": line_of(text, b["start"]), "env": b["name"]})
            continue
        kind = kind_of(b["name"], extra)
        title, cstart = split_optional(masked, b["body_start"], b["body_end"])
        kids = _children(b, blocks)
        label = None
        for m in LABEL_RE.finditer(masked, cstart, b["body_end"]):
            if not any(k["start"] <= m.start() < k["end"] for k in kids):
                label = m.group(1)
                break
        n = ordinal_by_kind.get(kind, 0) + 1
        ordinal_by_kind[kind] = n
        units.append({
            "kind": kind, "env": b["name"], "label": label, "title": title,
            "source_path": rel_path, "ordinal_in_kind": n,
            "char_start": b["start"], "char_end": b["end"],
            "line_start": line_of(text, b["start"]), "line_end": line_of(text, b["end"] - 1),
            "verbatim_latex": text[b["start"]:b["end"]],
            "refs": [r["label"] for r in extract_refs(masked[b["body_start"]:b["body_end"]])],
        })
    for b in blocks:
        if b["name"] != "proof":
            continue
        opt, cstart = split_optional(masked, b["body_start"], b["body_end"])
        body = masked[cstart:b["body_end"]]
        proofs.append({
            "source_path": rel_path, "char_start": b["start"], "char_end": b["end"],
            "line_start": line_of(text, b["start"]), "line_end": line_of(text, b["end"] - 1),
            "opt": opt, "opt_refs": [r["label"] for r in extract_refs(opt or "")],
            "refs": [r["label"] for r in extract_refs(body)],
            "sha256_input": text[b["start"]:b["end"]],
        })
    labels = []
    for m in LABEL_RE.finditer(masked):
        labels.append({"label": m.group(1), "path": rel_path, "line": line_of(text, m.start()), "pos": m.start()})
    refs = [{"label": r["label"], "path": rel_path, "line": line_of(text, r["pos"])} for r in extract_refs(masked)]
    return {"units": units, "proofs": proofs, "labels": labels, "refs": refs, "warnings": warns,
            "ambiguities": ambiguities, "extra_envs": extra}


STYLE_RE = re.compile(r"\\(usepackage|RequirePackage|RequirePackageWithOptions|documentclass|LoadClass|"
                      r"LoadClassWithOptions)\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
STYLE_SUFFIXES = (".sty", ".cls")


def is_style_path(path):
    return str(path).lower().endswith(STYLE_SUFFIXES)


def discover_inputs(main_abs, read_text, root=None):
    r"""Follow \input/\include from main (resolved against the main dir, then the including dir).

    With `root` (the workspace directory) it also follows workspace-local \usepackage / \RequirePackage /
    \documentclass / \LoadClass into .sty / .cls files (R2 #12): a macro or theorem environment declared there
    is part of the audited source. Only files that resolve INSIDE `root` (safepaths.contained: resolved
    relative_to, no symlink/junction component) are followed; a system package simply has no local file and is
    skipped, a local path that escapes the workspace is skipped with a closure_path_rejected warning.

    read_text(path) -> normalized text. Returns (ordered abs paths incl. main, warnings)."""
    main_abs = Path(main_abs)
    order, seen, warns = [], set(), []

    def inside(c, name, including, line):
        if root is None:
            return False
        from . import safepaths
        try:
            safepaths.contained(root, c, "source closure file")
            return True
        except Exception as exc:  # noqa: BLE001 - any containment failure rejects the file
            warns.append({"code": "closure_path_rejected", "name": name, "including_file": str(including),
                          "line": line, "reason": getattr(exc, "message", str(exc))})
            return False

    def visit(path):
        key = str(path.resolve())
        if key in seen:
            return
        seen.add(key)
        order.append(path.resolve())
        masked = mask_comments(read_text(path))
        for m in INPUT_RE.finditer(masked):
            name = m.group(1).strip()
            cands = []
            for base in (main_abs.parent, path.parent):
                p = base / name
                cands.append(p)
                if p.suffix != ".tex":
                    cands.append(base / (name + ".tex"))
            found = next((c for c in cands if c.is_file()), None)
            if found is None:
                warns.append({"code": "input_not_found", "name": name, "including_file": str(path),
                              "line": line_of(masked, m.start())})
            else:
                visit(found)
        if root is None:
            return
        for m in STYLE_RE.finditer(masked):
            ext = ".cls" if m.group(1) in ("documentclass", "LoadClass", "LoadClassWithOptions") else ".sty"
            for name in (n.strip() for n in m.group(2).split(",")):
                if not name or "\\" in name or "#" in name or "{" in name:
                    continue
                found = None
                for base in (main_abs.parent, path.parent):
                    c = base / (name if name.lower().endswith(ext) else name + ext)
                    try:
                        hit = c.is_file()
                    except OSError:
                        hit = False
                    if hit:
                        if inside(c, name, path, line_of(masked, m.start())):
                            found = c
                        break
                if found is not None:
                    visit(found)

    visit(main_abs)
    return order, warns


def tarjan_scc(nodes, deps):
    index, low, onstack, stack, out = {}, {}, set(), [], []
    counter = [0]

    def strong(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        onstack.add(v)
        for w in deps.get(v, ()):
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in onstack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                onstack.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                out.append(sorted(comp))

    for n in sorted(nodes):
        if n not in index:
            strong(n)
    return sorted(out)


def build_graph(units, proofs, all_labels, all_refs, sha_fn, sem_fn=None):
    """units: list of dicts with unit_id,label,kind,source_path,refs,char range;
    proofs: list of raw proofs. Returns graph dict (no semantic edges)."""
    label_to_unit = {}
    dup = []
    label_defs = {}
    for l in all_labels:
        label_defs.setdefault(l["label"], []).append(l)
    for lab, defs in label_defs.items():
        if len(defs) > 1:
            dup.append({"label": lab, "locations": [{"path": d["path"], "line": d["line"]} for d in defs]})
    for u in units:
        if u.get("label") and u["label"] not in label_to_unit:
            label_to_unit[u["label"]] = u["unit_id"]
    by_id = {u["unit_id"]: u for u in units}
    provable = {"theorem", "lemma", "proposition", "corollary", "claim", "conjecture", "property", "fact"}
    attribution, ambiguous = {}, []
    proofs_by_unit = {}
    for p in sorted(proofs, key=lambda p: (p["source_path"], p["char_start"])):
        target = None
        for lab in p["opt_refs"]:
            if lab in label_to_unit:
                target = label_to_unit[lab]
                break
        if target is None:
            cands = [u for u in units if u["source_path"] == p["source_path"] and u["char_end"] <= p["char_start"]
                     and u["kind"] in provable and u["unit_id"] not in proofs_by_unit]
            if cands:
                target = max(cands, key=lambda u: u["char_end"])["unit_id"]
        if target is None:
            ambiguous.append({"code": "INDEX_AMBIGUOUS:proof_unattributed", "path": p["source_path"],
                              "line": p["line_start"]})
            continue
        proofs_by_unit.setdefault(target, []).append(p)
    # Secondary labels (an equation, item or step labelled inside a unit's statement or inside a proof) resolve to
    # the unit that owns them. A reference into a statement is an ordinary dependency on that unit; a reference
    # into a proof is a proof_ref: the citing unit relies on the proof text, so a proof change reaches it.
    secondary = {}
    for lab, defs in label_defs.items():
        if lab in label_to_unit or len(defs) != 1 or defs[0].get("pos") is None:
            continue
        d = defs[0]
        owner = next((u["unit_id"] for u in units if u["source_path"] == d["path"]
                      and u["char_start"] <= d["pos"] < u["char_end"]), None)
        if owner is not None:
            secondary[lab] = (owner, None)
            continue
        for uid, ps in proofs_by_unit.items():
            if any(p["source_path"] == d["path"] and p["char_start"] <= d["pos"] < p["char_end"] for p in ps):
                secondary[lab] = (uid, "proof_ref")
                break
    edges, seen = [], set()

    def add(frm, to, where, et=None):
        if frm == to:
            return
        tkind = by_id[to]["kind"]
        et = et or ("definition_dependency" if tkind == "definition" else
                    "assumption_dependency" if tkind in ("assumption", "condition", "hypothesis") else "syntactic_ref")
        key = (frm, to, et, where)
        if key not in seen:
            seen.add(key)
            edges.append({"from": frm, "to": to, "type": et, "provenance": "syntactic", "where": where})

    def resolve(frm, lab, where):
        if lab in label_to_unit:
            add(frm, label_to_unit[lab], where)
        elif lab in secondary:
            add(frm, secondary[lab][0], where, secondary[lab][1])

    for u in units:
        for lab in u["refs"]:
            resolve(u["unit_id"], lab, "statement")
        for p in proofs_by_unit.get(u["unit_id"], []):
            for lab in p["refs"]:
                resolve(u["unit_id"], lab, "proof")
    edges.sort(key=lambda e: (e["from"], e["to"], e["type"], e["where"]))
    deps = {}
    for e in edges:
        deps.setdefault(e["from"], set()).add(e["to"])
    cycles = tarjan_scc([u["unit_id"] for u in units], deps)
    undefined = sorted({(r["path"], r["line"], r["label"]) for r in all_refs if r["label"] not in label_defs})
    nodes = []
    for u in units:
        ps = proofs_by_unit.get(u["unit_id"], [])
        nodes.append({
            "unit_id": u["unit_id"], "label": u.get("label"), "kind": u["kind"], "source_path": u["source_path"],
            "proof_spans": [{"path": p["source_path"], "line_start": p["line_start"], "line_end": p["line_end"]}
                            for p in ps],
            "proof_sha256": sha_fn("\n".join(p["sha256_input"] for p in ps)) if ps else None,
        })
        if sem_fn is not None:   # comment/whitespace-insensitive proof fingerprint + dependency tokens
            ptxt = "\n".join(p["sha256_input"] for p in ps)
            nodes[-1]["proof_semantic_sha256"] = sem_fn(ptxt) if ps else None
            nodes[-1]["proof_cs"] = control_tokens(ptxt) if ps else []
            nodes[-1]["proof_words"] = text_words(ptxt) if ps else []
            nodes[-1]["proof_mentions_assumption"] = mentions_assumption(ptxt) if ps else False
    return {
        "schema_version": "2.0", "nodes": nodes, "edges": edges, "cycles": cycles,
        "duplicate_labels": sorted(dup, key=lambda d: d["label"]),
        "undefined_refs": [{"path": a, "line": b, "label": c} for a, b, c in undefined],
        "ambiguous_proofs": ambiguous,
    }


def transitive_consumers(graph, semantic_edges, seeds):
    """All units that (transitively) depend on any seed: union of syntactic and semantic edges."""
    rev = {}
    for e in list(graph.get("edges", [])) + list(semantic_edges.get("edges", [])):
        rev.setdefault(e["to"], set()).add(e["from"])
    out, frontier = set(), list(seeds)
    while frontier:
        x = frontier.pop()
        for c in rev.get(x, ()):
            if c not in out and c not in seeds:
                out.add(c)
                frontier.append(c)
    return out


def proof_ref_consumers(edges, seeds):
    """Units whose text cites a label inside the proof of a seed (edge type proof_ref), transitively along
    proof_ref edges: a proof change of a seed reaches them although its statement is unchanged."""
    rev = {}
    for e in edges:
        if e.get("type") == "proof_ref":
            rev.setdefault(e["to"], set()).add(e["from"])
    out, frontier = set(), list(seeds)
    while frontier:
        x = frontier.pop()
        for c in rev.get(x, ()):
            if c not in out and c not in seeds:
                out.add(c)
                frontier.append(c)
    return out


def all_dependencies(graph, semantic_edges, unit_id):
    deps = {}
    for e in list(graph.get("edges", [])) + list(semantic_edges.get("edges", [])):
        deps.setdefault(e["from"], set()).add(e["to"])
    return sorted(deps.get(unit_id, ()))


def statement_context_sha(fingerprints, graph, semantic_edges, unit_id):
    """Hash of everything outside a statement's own text that fixes its meaning: every assumption and definition
    of the paper, the units its statement points to (transitively), the macros all of these use, and the preamble.
    A gate review records it; a gate may be carried over only while it is unchanged. None without fingerprints."""
    from .codec import canonical_sha256
    if not fingerprints:
        return None
    units, macros = fingerprints.get("units") or {}, fingerprints.get("macros") or {}
    follow, proof_cited = {}, {}
    for e in (graph or {}).get("edges", []):
        if e.get("where") == "statement" or e.get("type") in ("assumption_dependency", "definition_dependency"):
            follow.setdefault(e["from"], set()).add(e["to"])
        if e.get("where") == "statement" and e.get("type") == "proof_ref":
            proof_cited.setdefault(e["from"], set()).add(e["to"])
    for e in (semantic_edges or {}).get("edges", []):
        follow.setdefault(e["from"], set()).add(e["to"])
    context = {u for u, v in units.items() if v.get("kind") in ("definition", "assumption", "condition", "hypothesis")}
    frontier = [unit_id] + sorted(context)
    while frontier:
        for t in follow.get(frontier.pop(), ()):
            if t not in context:
                context.add(t)
                frontier.append(t)
    # a statement that cites a label inside another unit's proof rests on that proof text
    proofs = set()
    for u in context | {unit_id}:
        proofs |= proof_cited.get(u, set())
    proofs.discard(unit_id)
    context.discard(unit_id)
    used, todo = set(), []
    for u in context | {unit_id}:
        todo += (units.get(u) or {}).get("cs_stmt", [])
    for u in proofs:
        todo += (units.get(u) or {}).get("cs_proof", [])
    while todo:
        name = todo.pop()
        if name in macros and name not in used:
            used.add(name)
            todo += macros[name].get("cs", [])
    doc = {"units": {u: (units.get(u) or {}).get("sem_sha") for u in sorted(context)},
           "macros": {n: macros[n].get("sha") for n in sorted(used)},
           "preamble": (fingerprints.get("residue") or {}).get("sha")}
    if proofs:       # only then: gates recorded without statement-level proof refs keep their context hash
        doc["proofs"] = {u: (units.get(u) or {}).get("proof_sem_sha") for u in sorted(proofs)}
    return canonical_sha256(doc)


def statement_proof_ref_units(edges, targets):
    """Units whose STATEMENT cites a label inside the proof of a unit in `targets` (a statement-level proof_ref):
    a change of that proof touches the statement's meaning, not only its proof."""
    return {e["from"] for e in edges if e.get("type") == "proof_ref" and e.get("where") == "statement"
            and e["to"] in targets}


# ---------------------------------------------------------------- macros / fingerprints (finding #12)
_CS_RE = re.compile(r"\\([A-Za-z@]+)")
_BEGIN_RE = re.compile(r"\\begin\s*\{([^{}]+)\}")
_WORD_RE = re.compile(r"[A-Za-z]{3,}")
_ASSUMP_RE = re.compile(r"(?i)\b(?:assum|hypothes|condition|regularity|standing|throughout|maintained)")
_TERM_RE = re.compile(r"\\(?:emph|textit|textbf|textsl|defn|defi|term|index)\s*\{([^{}]+)\}")
_ANY_CS_RE = re.compile(r"\\(?:[A-Za-z@]+|.)", re.S)
_MACRO_START = re.compile(
    r"\\(?:(?:re|provide)?newcommand\*?|DeclareMathOperator\*?|DeclareRobustCommand\*?|"
    r"(?:New|Renew|Provide|Declare)DocumentCommand|(?:g|e|x)?def|let|renewtheorem\*?|newtheorem\*?|"
    r"declaretheorem|(?:re)?newenvironment\*?|(?:New|Renew|Provide|Declare)DocumentEnvironment|"
    r"DeclarePairedDelimiterX?\*?|newif)(?![A-Za-z@])")
_METADATA_CMDS = ("title", "author", "date", "thanks")
_ENV_DEFS = ("newenvironment", "renewenvironment", "NewDocumentEnvironment", "RenewDocumentEnvironment",
             "ProvideDocumentEnvironment", "DeclareDocumentEnvironment")


def _skip_ws(s, i):
    while i < len(s) and s[i] in " \t\n":
        i += 1
    return i


def _group_end(s, i, op="{", cl="}"):
    """If s[i] == op return the index just past the matching close (escapes respected), else None."""
    if i >= len(s) or s[i] != op:
        return None
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == op:
            depth += 1
        elif c == cl:
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return None


def _cs_at(s, i):
    if i < len(s) and s[i] == "\\":
        m = _ANY_CS_RE.match(s, i)
        return m.group(0), m.end()
    return None, i


def _consume_groups(s, j, want):
    """Consume `want` brace groups, skipping any [..] optionals. Returns (end or None)."""
    j, got, end = _skip_ws(s, j), 0, None
    while got < want:
        g = _group_end(s, j, "[", "]")
        if g:
            j = _skip_ws(s, g)
            continue
        g = _group_end(s, j)
        if not g:
            return None
        got += 1
        end = g
        j = _skip_ws(s, g)
    return end


def find_macro_defs(masked):
    """Definitions of macros/environments/operators/theorem environments in comment-masked text.

    Returns [{name, kind, start, end, text}]; name is `\\cs` or `env:NAME`. A definition that cannot be parsed is
    left out (its text then stays in the preamble residue, which is fingerprinted conservatively).
    """
    out, pos = [], 0
    while True:
        m = _MACRO_START.search(masked, pos)
        if not m:
            break
        base = m.group(0).lstrip("\\").rstrip("*")
        i = _skip_ws(masked, m.end())
        name, end = None, None
        if base in ("def", "gdef", "edef", "xdef"):
            name, j = _cs_at(masked, i)
            if name:
                k = masked.find("{", j)
                end = _group_end(masked, k) if k >= 0 else None
        elif base == "let":
            name, j = _cs_at(masked, i)
            if name:
                j = _skip_ws(masked, j)
                if j < len(masked) and masked[j] == "=":
                    j += 1
                j = _skip_ws(masked, j)
                tok, e = _cs_at(masked, j)
                end = e if tok else min(len(masked), j + 1)
        elif base == "newif":
            name, end = _cs_at(masked, i)
        elif base in ("newtheorem", "renewtheorem"):
            e = _group_end(masked, i)
            if e:
                name, end = "env:" + masked[i + 1:e - 1].strip(), e
                j = _skip_ws(masked, e)
                for _ in range(3):
                    for op, cl in (("[", "]"), ("{", "}")):
                        g = _group_end(masked, j, op, cl)
                        if g:
                            end = g
                            j = _skip_ws(masked, g)
        elif base == "declaretheorem":
            j = i
            g = _group_end(masked, j, "[", "]")
            if g:
                j = _skip_ws(masked, g)
            e = _group_end(masked, j)
            if e:
                name, end = "env:" + masked[j + 1:e - 1].strip(), e
        elif base in _ENV_DEFS:
            e = _group_end(masked, i)
            if e:
                name = "env:" + masked[i + 1:e - 1].strip()
                end = _consume_groups(masked, e, 2)
        else:  # newcommand family, DeclareMathOperator, DeclarePairedDelimiter, *DocumentCommand
            e = _group_end(masked, i)
            if e and masked[i + 1:i + 2] == "\\":
                name, j = masked[i + 1:e - 1].strip(), e
            else:
                name, j = _cs_at(masked, i)
            if name:
                want = 2 if (base.startswith("DeclarePairedDelimiter") or "DocumentCommand" in base) else 1
                end = _consume_groups(masked, j, want)
        if name and end:
            out.append({"name": name, "kind": base, "start": m.start(), "end": end, "text": masked[m.start():end]})
            pos = end
        else:
            pos = m.end()
    return out


def control_tokens(text):
    """Sorted set of control sequences (`\\cs`) and begun environments (`env:NAME`) in the comment-free text."""
    t = semantic_normalize(text)
    toks = {"\\" + m.group(1) for m in _CS_RE.finditer(t)}
    toks |= {"env:" + m.group(1).strip() for m in _BEGIN_RE.finditer(t)}
    return sorted(toks)


def text_words(text):
    t = _CS_RE.sub(" ", semantic_normalize(text))
    return sorted({w.lower() for w in _WORD_RE.findall(t)})


def mentions_assumption(text):
    return bool(_ASSUMP_RE.search(_CS_RE.sub(" ", semantic_normalize(text))))


def definition_terms(text):
    return sorted({" ".join(m.group(1).lower().split()) for m in _TERM_RE.finditer(semantic_normalize(text))})


def _blank_spans(text, spans):
    chars = list(text)
    for a, b in spans:
        for k in range(a, b):
            if chars[k] != "\n":
                chars[k] = " "
    return "".join(chars)


def _metadata_spans(masked):
    spans = []
    for cmd in _METADATA_CMDS:
        pat = re.compile(r"\\%s(?![A-Za-z@])" % cmd)
        pos = 0
        while True:
            m = pat.search(masked, pos)
            if not m:
                break
            g = _group_end(masked, _skip_ws(masked, m.end()))
            if g:
                spans.append((m.start(), g))
            pos = m.end()
    return spans


def file_macros_and_residue(text, path=None):
    """(macro_defs, residue_text) for one normalised source file.

    residue = the preamble (text before \\begin{document}; the whole file when it has no \\begin at all) with macro
    definitions and \\title/\\author/\\date/\\thanks removed. Anything in it (\\usepackage, \\theoremstyle, ...) that
    changes cannot be localised, so it stales every auditable unit. The residue is cut from the ORIGINAL text (not the
    comment-masked copy) so comment handling follows semantic_normalize: a comment line is not a paragraph break.
    """
    masked = mask_comments(text)
    defs = find_macro_defs(masked)
    for d in defs:
        d["text"] = text[d["start"]:d["end"]]
    blanked = _blank_spans(text, [(d["start"], d["end"]) for d in defs] + _metadata_spans(masked))
    m = re.search(r"\\begin\s*\{document\}", masked)
    if path is not None and is_style_path(path):
        residue = blanked      # .sty/.cls are preamble code throughout, even when a macro body contains \begin
    elif m:
        residue = blanked[:m.start()]
    elif "\\begin" not in masked:      # pure preamble/macro file pulled in by \input
        residue = blanked
    else:
        residue = ""
    return defs, residue


def compute_fingerprints(files, units, nodes):
    """Fingerprints of everything an auditable unit can silently depend on.

    files: [{path, _text}] (scan files); units: raw units that carry unit_id; nodes: graph nodes (proof data).
    """
    from .codec import canonical_sha256
    macros, residues = {}, {}
    for f in files:
        defs, residue = file_macros_and_residue(f["_text"], f.get("path"))
        residues[f["path"]] = sha256_bytes(semantic_normalize(residue).encode("utf-8"))
        for d in defs:
            e = macros.setdefault(d["name"], {"kind": d["kind"], "texts": []})
            e["texts"].append(semantic_normalize(d["text"]))
    mac = {}
    for name, e in macros.items():
        joined = "\n".join(e["texts"])
        mac[name] = {"kind": e["kind"], "sha": sha256_bytes(joined.encode("utf-8")),
                     "cs": [t for t in control_tokens(joined) if t != name]}
    by_node = {n["unit_id"]: n for n in nodes}
    uf = {}
    for u in units:
        n = by_node.get(u["unit_id"], {})
        stmt = u["verbatim_latex"]
        words = set(text_words(stmt)) | set(n.get("proof_words") or [])
        cs_stmt = set(control_tokens(stmt)) | {"env:" + (u.get("env") or "").rstrip("*")}
        uf[u["unit_id"]] = {
            "kind": u["kind"], "sem_sha": sha256_bytes(semantic_normalize(stmt).encode("utf-8")),
            "proof_sem_sha": n.get("proof_semantic_sha256"),
            "cs_stmt": sorted(cs_stmt), "cs_proof": list(n.get("proof_cs") or []),
            "words": sorted(words),
            "mentions_assumption": mentions_assumption(stmt) or bool(n.get("proof_mentions_assumption")),
            "terms": definition_terms(stmt) if u["kind"] == "definition" else [],
        }
    return {"version": 1, "macros": mac,
            "residue": {"sha": canonical_sha256(residues), "files": residues}, "units": uf}


def _macro_closure(changed, macros_old, macros_new):
    """changed macro names + every macro whose body (old or new) uses one of them, transitively."""
    impacted, grew = set(changed), True
    while grew:
        grew = False
        for table in (macros_old, macros_new):
            for name, e in table.items():
                if name not in impacted and impacted & set(e.get("cs", ())):
                    impacted.add(name)
                    grew = True
    return impacted


def fingerprint_impact(old_fp, new_fp, edges, changed_units=(), added_units=(), removed_units=(),
                       sources_changed=False):
    """Localise the effect of macro / preamble / definition / assumption changes.

    Returns {stale_all, reasons, macros_changed, preamble_changed, statement_units, proof_units, macro_impacts}.
    Whatever cannot be localised sets stale_all with a reason (conservative). edges: iterable of {from,to}
    (syntactic + semantic) used to decide whether an assumption change is fully covered by dependency edges.
    """
    res = {"stale_all": False, "reasons": [], "macros_changed": [], "preamble_changed": False,
           "statement_units": set(), "proof_units": set(), "macro_impacts": {}}
    if old_fp is None or new_fp is None:
        if sources_changed:
            res["stale_all"] = True
            res["reasons"].append("fingerprints_unavailable:cannot_localise_source_change")
        return res
    mo, mn = old_fp["macros"], new_fp["macros"]
    changed = sorted(n for n in set(mo) | set(mn) if (mo.get(n) or {}).get("sha") != (mn.get(n) or {}).get("sha"))
    res["macros_changed"] = changed
    if old_fp["residue"]["sha"] != new_fp["residue"]["sha"]:
        res["preamble_changed"] = True
        res["stale_all"] = True
        res["reasons"].append("preamble_changed:%s" % ",".join(
            sorted(p for p in set(old_fp["residue"]["files"]) | set(new_fp["residue"]["files"])
                   if old_fp["residue"]["files"].get(p) != new_fp["residue"]["files"].get(p))))
    imp = _macro_closure(changed, mo, mn) if changed else set()
    impacts = {}
    for uid, u in new_fp["units"].items():
        hit_s = sorted(imp & set(u["cs_stmt"]))
        hit_p = sorted(imp & set(u["cs_proof"]))
        if hit_s:
            res["statement_units"].add(uid)
        elif hit_p:
            res["proof_units"].add(uid)
        for mname in hit_s + hit_p:
            impacts.setdefault(mname, set()).add(uid)
    res["macro_impacts"] = {k: sorted(v) for k, v in sorted(impacts.items())}
    rev = {}
    for e in edges:
        rev.setdefault(e["to"], set()).add(e["from"])

    def consumers(seed):
        out, fr = set(), [seed]
        while fr:
            x = fr.pop()
            for c in rev.get(x, ()):
                if c not in out:
                    out.add(c)
                    fr.append(c)
        return out

    for uid in sorted(set(changed_units) | set(added_units) | set(removed_units)):
        u = new_fp["units"].get(uid) or old_fp["units"].get(uid)
        if not u:
            continue
        if u["kind"] == "definition":
            terms = set(u["terms"]) | set((old_fp["units"].get(uid) or {}).get("terms", ()))
            if not terms:
                res["stale_all"] = True
                res["reasons"].append("definition_without_extractable_term:%s" % uid)
                continue
            for v, vu in new_fp["units"].items():
                if v != uid and any(set(t.split()) <= set(vu["words"]) for t in terms):
                    res["statement_units"].add(v)
        elif u["kind"] in ("assumption", "condition", "hypothesis"):
            covered = consumers(uid) | {uid}
            for v, vu in new_fp["units"].items():
                if v not in covered and vu["kind"] in AUDITABLE_KINDS and vu["mentions_assumption"]:
                    res["stale_all"] = True
                    res["reasons"].append("assumption_changed_%s_mentions_assumptions_without_edge:%s" % (uid, v))
                    break
    res["reasons"] = sorted(set(res["reasons"]))
    return res
