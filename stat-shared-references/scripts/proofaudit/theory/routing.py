"""Deterministic routing of a theorem/proof unit to candidate theory patterns, and activation validation.

Routing uses only keyword and LaTeX-structure features of the unit text (no model call, no randomness). It proposes
CANDIDATES; a pattern becomes REQUIRED only through an activation that `validate_activations` accepts.
Scores are integers (the authority JSON layer forbids floats).
"""
import re

from ..codec import canonical_sha256, normalize_newlines, sha256_text
from ..errors import UsageError
from ..registry import ENUMS
from .registry import SHA_RE, TheoryRegistryError

SCHEMA_VERSION = 1
MAX_CANDIDATES = 8
MIN_SCORE = 2
MIN_HITS = 2   # a theorem-family candidate needs two independent trigger hits (CORE checks may rest on one)
MAX_CORE_CANDIDATES = 2   # cross-cutting CORE.* patterns kept per route (best raw scores); the rest are not listed
W_KEYWORD, W_LATEX, W_NEGATIVE = 2, 3, 3
W_SHARED = 1   # weight of a keyword / LaTeX feature listed by patterns of more than one module (generic evidence)
W_PROOF_ONLY = 1   # a trigger found only in the proof (not in the theorem statement) loses this much weight
W_TITLE = 6    # extra weight of a keyword found in the optional title of a theorem-like environment
_ACTIVATION_KEYS = {"pattern_id", "activation", "trigger_refs"}
_CMD_RE = re.compile(r"\\[A-Za-z]+")
_SPACING_RE = re.compile(r"\\(?:left|right|[bB]igg?[lrm]?(?![A-Za-z])|[,;:! ])")
_PROB_RE = re.compile(r"(?:\\mathbb\s*\{?\s*[PE]\b|\\Pr\b|probab|expect|\\mathrm\s*\{\s*(?:Var|Cov)\b)", re.I)
_ASYMP_RE = re.compile(r"(?:O_p|o_p|\\mathcal\s*\{?\s*O\b|\\lim|\\to\b|\\rightarrow|\\xrightarrow|\\asymp|n\s*\\to)")


def strip_comments(text):
    """Remove LaTeX % comments (an unescaped % to end of line); \\% stays."""
    out = []
    for line in normalize_newlines(text).split("\n"):
        i, cut = 0, None
        while i < len(line):
            c = line[i]
            if c == "\\":
                i += 2
                continue
            if c == "%":
                cut = i
                break
            i += 1
        out.append(line if cut is None else line[:cut])
    return "\n".join(out)


def _clean(text):
    return " ".join(strip_comments(text).split())


_BRACE_ARG_RE = re.compile(r"(\\(?:sqrt|hat|bar|tilde|widehat|widetilde|mathbb|mathcal|mathbf|mathrm|boldsymbol))"
                           r"\s*(\\[A-Za-z]+|[A-Za-z0-9])(?![A-Za-z])")
_LATEX_ALIASES = ((re.compile(r"\\(?:operatorname|textrm|mathop)(?![A-Za-z])"), "\\mathrm"),
                  (re.compile(r"\\[dt]frac(?![A-Za-z])"), "\\frac"),
                  (re.compile(r"\\leqslant(?![A-Za-z])|\\leq(?![A-Za-z])"), "\\le"),
                  (re.compile(r"\\geqslant(?![A-Za-z])|\\geq(?![A-Za-z])"), "\\ge"),
                  (re.compile(r"\\varepsilon(?![A-Za-z])"), "\\epsilon"),
                  (re.compile(r"\\ldots(?![A-Za-z])"), "\\dots"))
_ACCENT_RE = re.compile(r"\\['`^\"~=.]\s*\{?\s*(\\?[A-Za-z])\s*\}?")


def _canon_latex(text):
    """Notation-insensitive form: \\sqrt n == \\sqrt{n}, \\hat\\theta == \\hat{\\theta}, \\leq == \\le, ..."""
    text = _BRACE_ARG_RE.sub(lambda m: "%s{%s}" % (m.group(1), m.group(2)), text)
    for rx, rep in _LATEX_ALIASES:
        text = rx.sub(lambda m, rep=rep: rep, text)
    return text


def _compact(text):
    return "".join(_canon_latex(_SPACING_RE.sub("", text)).split())


def _lower_words(text):
    """Prose view for keywords: LaTeX accents (Cram\\'er) are removed and -, ~ read as spaces; case is folded."""
    text = _ACCENT_RE.sub(lambda m: m.group(1).lstrip("\\"), text)
    return text.lower().replace("~", " ").replace("-", " ")


_TITLE_RE = re.compile(r"\\begin\{(?:theorem|lemma|proposition|corollary|claim)\*?\}\s*\[([^\]]*)\]")
_END_STMT_RE = re.compile(r"\\end\{(?:theorem|lemma|proposition|corollary|claim)\*?\}")
_SHARED_CACHE = {}


def _shared_triggers(registry):
    """Set of ("kw"|"latex", canonical trigger) listed by at least three patterns spanning at least two modules.

    Such a trigger is generic notation or vocabulary (\\xrightarrow{d}, "in probability"); siblings in one module
    legitimately share their family's words, so those are not discounted."""
    key = (registry.registry_sha256, getattr(registry, "overlay_sha256", None))
    if key not in _SHARED_CACHE:
        mods = {}
        for p in registry.patterns.values():
            seen = {("kw", _lower_words(k)) for k in p["triggers"]["keywords"]}
            seen |= {("latex", _compact(x)) for x in p["triggers"]["latex_features"]}
            for t in seen:
                mods.setdefault(t, []).append(p["module"])
        _SHARED_CACHE[key] = {t for t, m in mods.items() if len(m) >= 3 and len(set(m)) > 1}
    return _SHARED_CACHE[key]


def _kw_regex(kw):
    parts = [re.escape(p) for p in _lower_words(kw).split()]
    return re.compile(r"(?<![a-z0-9])" + r"\s+".join(parts) + r"(?![a-z0-9])")


def _is_latex(signal):
    return "\\" in signal


def route_unit(text, registry, claim_type=None, *, max_candidates=MAX_CANDIDATES):
    """Route `text` to candidate patterns.

    Returns {"candidates": [{"pattern_id", "score", "trigger_refs", "negative_refs", "raw_score", "cross_cutting"}],
    "features": {...}, "overflow": bool, "primary": id of the best-scoring non-CORE candidate, or None}.
    Candidates are sorted by (-score, pattern_id).

    Scoring (integers): every distinct trigger counts once however often it occurs (spelling variants that
    canonicalise alike, and a trigger contained in a longer matched trigger, count once). A keyword is worth +2 and a
    LaTeX feature +3; one listed by at least three patterns across two modules is generic and worth +1; a trigger
    found only in the proof (after the first theorem-like \\end) loses 1 (not for CORE checks); a keyword in the
    optional title of a theorem-like environment adds +6; negative signals subtract 3 once however many fire.
    A non-CORE pattern is a candidate when its net score is at least 2 AND it has at least two distinct positive hits
    (MIN_HITS); a CORE pattern needs one. `trigger_refs` are "kw:<keyword>" / "latex:<feature>" strings (sorted);
    `negative_refs` are "neg:<signal>".

    CORE.* patterns are cross-cutting: they are listed (at most MAX_CORE_CANDIDATES, best raw score first; the
    number dropped is features["core_candidates_dropped"]) but never primary, and their ranking "score" is clamped
    below the primary's ("raw_score" keeps the unclamped value). If more than `max_candidates` patterns qualify the
    list is cut to the best `max_candidates`, `overflow` is True and features["flags"] contains "ROUTE_OVERFLOW"
    (never silent).
    With `claim_type` (a key of stages.json claim_types) only patterns with a stage in that sub-graph are
    considered. Whitespace, line breaks, % comments, \\left/\\right and spacing macros do not change the result.
    """
    if not isinstance(text, str):
        raise UsageError("route text must be a string")
    subgraph = None
    if claim_type is not None:
        if claim_type not in registry.claim_types:
            raise UsageError("unknown claim type %r (known: %s)" % (claim_type, sorted(registry.claim_types)))
        subgraph = set(registry.claim_types[claim_type])
    clean = _clean(text)
    low = _lower_words(clean)
    compact = _compact(clean)
    title_low = _lower_words(" ".join(_TITLE_RE.findall(clean)))
    m_end = _END_STMT_RE.search(clean)
    stmt = clean[:m_end.end()] if m_end else clean      # what the theorem claims; the rest is proof
    stmt_low, stmt_compact = _lower_words(stmt), _compact(stmt)
    shared = _shared_triggers(registry)
    cands = []
    for pid in sorted(registry.patterns):
        p = registry.patterns[pid]
        if subgraph is not None and not (set(p["stage_ids"]) & subgraph):
            continue
        trig = p["triggers"]
        refs, neg, score, counted = [], [], 0, 0
        hits = {}   # (kind, canonical form) -> in-title flag; spelling variants of one trigger count once
        for kw in trig["keywords"]:
            if _kw_regex(kw).search(low):
                refs.append("kw:" + kw)
                hits[("kw", _lower_words(kw))] = (bool(title_low) and bool(_kw_regex(kw).search(title_low)),
                                                  bool(_kw_regex(kw).search(stmt_low)))
        for lx in trig["latex_features"]:
            if _compact(lx) in compact:
                refs.append("latex:" + lx)
                hits[("latex", _compact(lx))] = (False, _compact(lx) in stmt_compact)
        for (kind, form), (in_title, in_stmt) in hits.items():
            # a hit contained in a longer hit of the same kind ("quadratic mean" in "differentiable in quadratic
            # mean") is the same evidence and is not counted twice
            if any(k2 == kind and form != f2 and form in f2 for (k2, f2) in hits):
                continue
            generic = (kind, form) in shared
            counted += 1
            w = W_SHARED if generic else (W_KEYWORD if kind == "kw" else W_LATEX)
            score += w if (in_stmt or p["module"] == "core") else max(1, w - W_PROOF_ONLY)   # proof-only evidence counts less (CORE checks concern proofs by nature)
            if in_title:
                score += W_TITLE
        for ns in trig["negative_signals"]:
            hit = (_compact(ns) in compact) if _is_latex(ns) else bool(_kw_regex(ns).search(low))
            if hit:
                neg.append("neg:" + ns)
        # negative signals say "a different family is the main claim": evidence of one kind, so the penalty is
        # applied once however many fire (all are still listed in negative_refs)
        score -= W_NEGATIVE if neg else 0
        if refs and score >= MIN_SCORE and (p["module"] == "core" or counted >= MIN_HITS):
            cands.append({"pattern_id": pid, "score": score, "trigger_refs": sorted(refs),
                          "negative_refs": sorted(neg)})
    # CORE.* patterns are cross-cutting checks, never the unit's primary theorem family: the primary is the best
    # non-CORE candidate. CORE candidates stay listed (at most MAX_CORE_CANDIDATES, best raw score first) with their
    # unclamped score in "raw_score"; their ranking "score" is clamped strictly below the primary so that any
    # consumer ordering by score sees the primary first.
    cands.sort(key=lambda c: (-c["score"], c["pattern_id"]))
    core = [c for c in cands if registry.patterns[c["pattern_id"]]["module"] == "core"]
    spec = [c for c in cands if registry.patterns[c["pattern_id"]]["module"] != "core"]
    core_dropped = max(0, len(core) - MAX_CORE_CANDIDATES)
    core = core[:MAX_CORE_CANDIDATES]
    cap = (spec[0]["score"] - 1) if spec else None
    for c in cands:
        c["raw_score"] = c["score"]
        c["cross_cutting"] = False
    for c in core:
        c["cross_cutting"] = True
        if cap is not None:
            c["score"] = min(c["score"], max(cap, 1))
    cands = sorted(spec + core, key=lambda c: (-c["score"], c["pattern_id"]))
    qualified = len(cands)
    overflow = qualified > max_candidates
    if overflow:
        cands = cands[:max_candidates]
    primary = next((c["pattern_id"] for c in cands if not c["cross_cutting"]), None)
    features = {
        "claim_type": claim_type,
        "subgraph": sorted(subgraph) if subgraph is not None else None,
        "text_sha256": sha256_text(clean),
        "char_count": len(clean),
        "latex_commands": sorted(set(_CMD_RE.findall(clean))),
        "has_probability_symbols": bool(_PROB_RE.search(clean)),
        "has_asymptotic_symbols": bool(_ASYMP_RE.search(clean)),
        "qualified_count": qualified,
        "core_candidates_dropped": core_dropped,
        "flags": ["ROUTE_OVERFLOW"] if overflow else [],
    }
    return {"candidates": cands, "features": features, "overflow": overflow, "primary": primary}


def validate_activations(route_doc, activations, registry):
    """Return a list of error strings for `activations` = [{"pattern_id", "activation", "trigger_refs"}].

    Rules: pattern ids must be registered (unknown ids are rejected; unregistered obligations go in the separate
    AD_HOC_OBLIGATION list, not here); no duplicates; activation in enums.json theory_pattern_activation;
    REQUIRED and POSSIBLE need non-empty trigger_refs, each of which must appear in that pattern's candidate
    trigger_refs in `route_doc`. A pattern that is not a candidate may be activated only if it belongs to the
    cross-cutting `core` module and every ref is a free-text "claim:<label>" structural reference; any other
    non-candidate is rejected. NOT_APPLICABLE needs no refs. If `route_doc` carries a registry_sha256 it must equal
    the registry's (stale route otherwise)."""
    errs = []
    if not isinstance(activations, list):
        return ["activations must be a list"]
    cand = {c["pattern_id"]: c for c in (route_doc or {}).get("candidates", [])}
    rd_sha = (route_doc or {}).get("registry_sha256")
    if rd_sha is not None and rd_sha != registry.registry_sha256:
        errs.append("route is stale: registry_sha256 differs from the loaded registry")
    enum = set(ENUMS["theory_pattern_activation"])
    seen = set()
    for i, a in enumerate(activations):
        w = "activations[%d]" % i
        if not isinstance(a, dict):
            errs.append("%s: expected object" % w)
            continue
        if set(a) - _ACTIVATION_KEYS or "pattern_id" not in a or "activation" not in a:
            errs.append("%s: fields must be pattern_id, activation, trigger_refs" % w)
            continue
        pid, act, refs = a["pattern_id"], a["activation"], a.get("trigger_refs", [])
        if pid not in registry.patterns:
            errs.append("%s: unknown pattern id %r" % (w, pid))
            continue
        if pid in seen:
            errs.append("%s: duplicate activation for %s" % (w, pid))
        seen.add(pid)
        if act not in enum:
            errs.append("%s: activation %r not in %s" % (w, act, sorted(enum)))
            continue
        if not isinstance(refs, list) or not all(isinstance(r, str) and r for r in refs):
            errs.append("%s: trigger_refs must be a list of non-empty strings" % w)
            continue
        if act == "NOT_APPLICABLE":
            continue
        if not refs:
            errs.append("%s: %s activation of %s needs trigger_refs" % (w, act, pid))
            continue
        if pid in cand:
            allowed = set(cand[pid]["trigger_refs"])
            core_ok = registry.patterns[pid]["module"] == "core"
            for r in refs:
                if r not in allowed and not (core_ok and r.startswith("claim:") and len(r) > len("claim:")):
                    errs.append("%s: trigger ref %r does not exist for %s" % (w, r, pid))
        elif registry.patterns[pid]["module"] == "core":
            for r in refs:
                if not (r.startswith("claim:") and len(r) > len("claim:")):
                    errs.append("%s: %s is not a route candidate; only 'claim:<label>' refs are allowed" % (w, pid))
                    break
        else:
            errs.append("%s: %s is not among the route candidates" % (w, pid))
    return errs


def build_route_doc(unit_id, statement_semantic_sha256, proof_semantic_sha256, registry, route, activations):
    """Canonical route document (everything sorted, integers only) with route_sha256 = canonical hash of the
    document without that field. Raises TheoryRegistryError when inputs or activations are invalid."""
    errs = []
    if not isinstance(unit_id, str) or not re.match(r"^U-\d{4,}$", unit_id):
        errs.append("unit_id must look like U-0001")
    for name, h in (("statement_semantic_sha256", statement_semantic_sha256),
                    ("proof_semantic_sha256", proof_semantic_sha256)):
        if not isinstance(h, str) or not SHA_RE.match(h):
            errs.append("%s must be sha256:<64 hex>" % name)
    errs.extend(validate_activations(route, activations, registry))
    if errs:
        raise TheoryRegistryError("cannot build route document", errors=errs)
    acts = []
    for a in sorted(activations, key=lambda x: x["pattern_id"]):
        acts.append({"pattern_id": a["pattern_id"], "activation": a["activation"],
                     "trigger_refs": sorted(set(a.get("trigger_refs", [])))})
    required = sorted(a["pattern_id"] for a in acts if a["activation"] == "REQUIRED")
    refs = {}
    for pid in required:
        origin = registry.origins.get(pid, "shared")
        for r in registry.patterns[pid]["references"]:
            refs[(origin, r["file"], r["anchor"])] = {"origin": origin, "file": r["file"], "anchor": r["anchor"]}
    doc = {
        "schema_version": SCHEMA_VERSION,
        "unit_id": unit_id,
        "statement_semantic_sha256": statement_semantic_sha256,
        "proof_semantic_sha256": proof_semantic_sha256,
        "registry_sha256": registry.registry_sha256,
        "overlay_sha256": registry.overlay_sha256,
        "claim_type": route["features"].get("claim_type"),
        "text_sha256": route["features"]["text_sha256"],
        "overflow": bool(route["overflow"]),
        "candidates": [dict(c, trigger_refs=sorted(c["trigger_refs"]), negative_refs=sorted(c.get("negative_refs", [])))
                       for c in sorted(route["candidates"], key=lambda c: (-c["score"], c["pattern_id"]))],
        "activations": acts,
        "required_pattern_ids": required,
        "required_references": [refs[k] for k in sorted(refs)],
    }
    doc["route_sha256"] = canonical_sha256(doc)
    return doc
