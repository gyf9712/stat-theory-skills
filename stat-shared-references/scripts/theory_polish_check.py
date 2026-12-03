"""
theory_polish_check.py — is the theory text concise, on one main line, and (after a
readability polish) did every result, its proof and its hypotheses survive?

Two modes. Polish mode (--before-main given) compares the manuscript before and after a
stat-theory-polish pass. Draft mode (no --before-*) checks one manuscript as drafted by
stat-paper-write: the main line, section pointers and style signals, with no comparison and
no length budget. Both index with proof_index.py's own parser (theorem-like units, proof
attribution, \\ref edges), so every run agrees on what a unit and a proof are.

Finding tiers
-------------
  FAIL       mechanical; exit code 1.
             result_missing, proof_lost, cut_invalid, replacement_*   (polish mode)
             theory_length_grew    the theory text grew (polish mode; no tolerance)
             supplement_orphan_unit     an appendix/supplement unit no main-text result
                                   uses, outside any section the main text names
             supplement_orphan_section  an appendix/supplement section with a printed
                                   number (.aux) that the main text never points to
             map_malformed         POLISH_MAP.json has unknown keys, non-object values, or
                                   is not a clean mapping onto existing labels (draft mode
                                   accepts only "relocations")
             register_label_missing  (--register) a Main Results label is not a labeled
                                   result, or a label-shaped INCLUDE Location is absent
  REVIEW     exit 0; a person (or the equivalence ledger) must look.
             statement_changed, hypothesis_reference_changed, dependency_closure_lost,
             proof_coverage_uncertain, section_pointer_unverified, reachability_uncertain,
             relocation_unverified, cross_role_use_unverified, announced_extension,
             relocation_suspected (an unlinked result reads like a restatement of a main
             result: a missing relocation or a variant), cut_use_unverified,
             proof_pointer_unresolved (a pointer names a section that does not exist or
             holds no attributed proof of a result it names), proof_sketch_only (draft mode)
  CANDIDATE  exit 0; readability signals.
             hedge_added (polish) / hedge_present (draft), list_in_proof, generic_step_label,
             proof_roadmap_opener, proof_recap_close, statement_no_hypothesis_lead,
             statement_no_display, extension_before_proofs
  INFO       theory_length, result_grew, unlabeled units, free-text Locations, orphan
             proofs (attached to no result; never soften a proof_lost FAIL).

Main line: the main-text results, plus any appendix/supplement unit the main-text prose
\\refs (or names by kind and printed number through the supplement .aux), and everything
their proofs use. A section the main text names specifically but that holds no main-line
content is an announced extension: its units are reached, the author must confirm it
(REVIEW), and it belongs after the proofs.

Pointers are read clause by clause. "All proofs are in the Appendix" (proofs and the
zone in one clause, no section number) points to every section of that zone holding
main-line content. "The proof of Theorem 1 is in the Appendix" points to the sections of
the named zone on that proof's chain. A purely numeric locator ("Section 2", "Lemma 2")
names an appendix/supplement item only when the clause also names the zone; with only
one zone present, either word names it. A separate supplement's numbers come only from
--supplement-aux.

A proof titled as a sketch or outline ("\\begin{proof}[Proof sketch]") is not a proof.
A declared relocation is compared case-preserving, together with the hypotheses each
statement cites in its own document.

Supplement modes: with --supplement-mode linked-appendix, main and supplement
are indexed together and labels share one namespace. With
separate-self-contained (default when a supplement is given), each file is
indexed on its own and units are keyed "main:<label>" / "supplement:<label>";
map keys use the same form (an unprefixed key means main).

POLISH_MAP.json: {"renames": {"old": "new"}, "relocations": {"main-key": "supplement-key"},
                  "replacements": {"lem:x": {"by": "label|citation|schema", "target": ...,
                                             "package_obligation": ...}},
                  "cuts": {"lem:side": "reason"}, "splits": {"thm:x": ["cor:a", "cor:b"]}}
A cut is valid only for an appendix/supplement unit that nothing used (a side branch);
a main-text result is never cut by a polish (FAIL cut_invalid).
A relocation says the proof of a main result now lives at a supplement unit (the
statement stays in main). A rename across roles ("lem:x" -> "supplement:lem:y")
moves the result itself. Both count as declared links for the dependency-closure
review, since a separate supplement cannot be reached by \\ref.

Exit codes: 0 no FAIL; 1 FAIL; 2 usage or I/O error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import difflib  # noqa: E402

import proof_index as pi  # noqa: E402
import proof_gap_scan_rules as gap_rules  # noqa: E402
import theory_polish_check_rules as rules  # noqa: E402
import theory_polish_scope as scope  # noqa: E402

SCRIPT_VERSION = "1.2.0"

_HYP_LABEL_RE = re.compile(rules.HYPOTHESIS_LABEL_RE)
_LEAD_RE = re.compile(rules.HYPOTHESIS_LEAD_RE)
_DISPLAY_RE = re.compile(rules.DISPLAY_RE)
_LIST_RE = re.compile(rules.LIST_RE)
_STEP_RE = re.compile(rules.GENERIC_STEP_RE)
_LABEL_SHAPED_RE = re.compile(rules.LABEL_SHAPED_RE)
_ROADMAP_RE = re.compile(rules.ROADMAP_OPENER_RE)
_RECAP_RE = re.compile(rules.RECAP_CLOSE_RE)
_HEDGES = [re.compile(r"(?<![\w-])(?:" + b + r")(?![\w-])", re.I) for _, b in gap_rules.HEDGE_PATTERNS]


@dataclass
class Finding:
    id: str
    status: str          # FAIL | REVIEW | CANDIDATE | INFO
    message: str
    evidence: dict = field(default_factory=dict)


@dataclass
class Unit:
    key: str
    label: str
    kind: str
    source: str
    file: str
    line: int
    body: str
    refs: list
    proved: bool = False
    depends_on: set = field(default_factory=set)
    proof_bodies: list = field(default_factory=list)


@dataclass
class Side:
    units: dict                      # key -> Unit
    labels: set                      # every \label key on this side
    uncertain: set                   # keys that an ambiguous/orphan proof might belong to
    unlabeled: int = 0
    kinds: dict = field(default_factory=dict)   # key -> kind, for hypothesis detection
    orphans: list = field(default_factory=list)  # "file:line" of proofs attached to nothing
    docs: list = field(default_factory=list)     # {"role", "text", "env_starts"} per document
    zone: dict = field(default_factory=dict)     # key -> "main" | "appendix" | "supplement"
    zone_uncertain: set = field(default_factory=set)   # zones holding ambiguous/orphan proofs
    unlabeled_zones: list = field(default_factory=list)  # zone of each unlabeled unit
    unit_loc: dict = field(default_factory=dict)          # key -> (doc index, position)
    proof_locs: list = field(default_factory=list)        # (doc index, position, [owner keys])
    sketched: set = field(default_factory=set)            # keys with a proof titled as a sketch


def _result_word_rx(kind: str) -> str:
    return r"\b(?:" + rules.RESULT_KIND_WORDS.get(kind, re.escape(kind.capitalize()) + "s?") + r")\b"


def _key(source: str, label: str, separate: bool) -> str:
    return f"{source}:{label}" if separate else label


def _strip_comments(text: str) -> str:
    return "\n".join(pi.strip_comment(line) for line in text.split("\n"))


def _index_docs(paths_roles: list, separate: bool) -> tuple:
    base = paths_roles[0][0].parent
    docs = []
    for path, role in paths_roles:
        reader = pi.SourceReader(path.parent, base)
        docs.append(reader.build_doc(role, path))
    for d in docs:
        d.spans = pi.parse_spans(d.text)
    findings: list = []
    registry = pi.build_registry(docs, findings, None)
    recs = []
    for di, d in enumerate(docs):
        recs += pi.index_units(d, di, registry, findings)
    known = set()
    for d in docs:
        known |= pi.all_labels(d.text)
    proofs = pi.attribute_proofs(docs, recs, known, findings)
    return docs, recs, proofs, known


def index_side(main: Path, supplement: Optional[Path], mode: str) -> Side:
    separate = supplement is not None and mode == "separate-self-contained"
    groups = ([[(main, "main")], [(supplement, "supplement")]] if separate
              else [[(main, "main")] + ([(supplement, "supplement")] if supplement else [])])
    side = Side(units={}, labels=set(), uncertain=set())
    for group in groups:
        docs, recs, proofs, known = _index_docs(group, separate)
        role_of = {i: d.role for i, d in enumerate(docs)}
        app_of = {i: (scope.appendix_pos(d.text) if d.role == "main" else None) for i, d in enumerate(docs)}

        def zone_at(di, pos):
            if docs[di].role == "supplement":
                return "supplement"
            return "appendix" if app_of[di] is not None and pos >= app_of[di] else "main"

        base = len(side.docs)
        for di, d in enumerate(docs):
            side.labels |= {_key(d.role, lab, separate) for lab in pi.all_labels(d.text)}
            side.docs.append({"role": d.role, "text": d.text, "env_starts":
                              [r.span.start for r in recs if r.doc_idx == di]
                              + [p.span.start for p in proofs if p.doc_idx == di]})
        rec_key = {}
        for i, r in enumerate(recs):
            u = r.unit
            if not u.label:
                side.unlabeled += 1
                side.unlabeled_zones.append(zone_at(r.doc_idx, r.span.start))
                continue
            k = _key(u.source, u.label, separate)
            rec_key[i] = k
            refs = [t for _, t in pi.iter_refs(r.body)]
            side.units[k] = Unit(k, u.label, u.env_type, u.source, u.file, u.line,
                                 _strip_comments(r.body), refs)
            side.kinds[k] = u.env_type
            side.zone[k] = zone_at(r.doc_idx, r.span.start)
            side.unit_loc[k] = (base + r.doc_idx, r.span.start)
        for pr in proofs:
            doc = docs[pr.doc_idx]
            body = _strip_comments(doc.text[pr.title_end:pr.span.body_end])
            if pr.how == "ambiguous":
                side.uncertain |= {rec_key[i] for i in pr.candidates if i in rec_key}
                side.zone_uncertain.add(zone_at(pr.doc_idx, pr.span.start))
                continue
            if pr.how == "orphan":            # no plausible owner under proof_index's rules
                f_, ln = doc.origin(pr.span.start)
                side.orphans.append(f"{f_}:{ln}")
                side.zone_uncertain.add(zone_at(pr.doc_idx, pr.span.start))
                continue
            # "\begin{proof}[Proof sketch]" or "[Outline of the proof]" is not a full proof.
            sketch = pr.sketch
            if not sketch:
                side.proof_locs.append((base + pr.doc_idx, pr.span.start,
                                        [rec_key[i] for i in pr.owners if i in rec_key]))
            for i in pr.owners:
                if i in rec_key:
                    un = side.units[rec_key[i]]
                    if sketch:
                        side.sketched.add(rec_key[i])
                    else:
                        un.proved = un.proved or pr.how in rules.RELIABLE_HOWS
                    un.proof_bodies.append(body)
        for i, r in enumerate(recs):
            if i in rec_key:
                side.units[rec_key[i]].depends_on = {
                    _key(role_of[r.doc_idx], lab, separate) for lab in r.unit.depends_on}
    return side


def _norm_map_key(k: str, separate: bool) -> str:
    if not separate:
        return k
    head = k.split(":", 1)[0]
    return k if head in ("main", "supplement") else f"main:{k}"


def load_replacements(data: dict, separate: bool, errors: list) -> dict:
    """POLISH_MAP.json "replacements": {old: {"by", "target", "package_obligation"}}."""
    raw = data.get("replacements", {}) or {}
    out: dict = {}
    if not isinstance(raw, dict):
        errors.append("POLISH_MAP.json 'replacements' must be an object")
        return out
    for old, spec in raw.items():
        k = _norm_map_key(old, separate)
        if not isinstance(spec, dict) or spec.get("by") not in rules.REPLACEMENT_BY \
                or not isinstance(spec.get("target"), str) or not spec.get("target").strip():
            errors.append(f"replacement for {old!r} needs by in {rules.REPLACEMENT_BY} and a target")
            continue
        if k in out:
            errors.append(f"'replacements' names {k!r} twice")
            continue
        tgt = spec["target"].strip()
        out[k] = {"by": spec["by"], "package_obligation": spec.get("package_obligation"),
                  "target": _norm_map_key(tgt, separate) if spec["by"] == "label" else tgt}
    return out


def load_map(path: Optional[Path], separate: bool) -> tuple:
    """Return (renames, relocations, replacements, errors). Structural problems are errors (FAIL)."""
    if path is None:
        return {}, {}, {}, []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}, {}, {}, ["POLISH_MAP.json must be a JSON object"]
    out, errors = [], []
    for key, val in data.items():
        if key not in rules.MAP_KEYS:
            errors.append(f"POLISH_MAP.json has an unknown key {key!r} (known: {sorted(rules.MAP_KEYS)})")
        elif not isinstance(val, dict):
            errors.append(f"POLISH_MAP.json {key!r} must be an object")
    data = {k: v for k, v in data.items() if isinstance(v, dict)}
    for section in ("renames", "relocations"):
        raw = data.get(section, {}) or {}
        if not isinstance(raw, dict) or not all(isinstance(a, str) and isinstance(b, str) for a, b in raw.items()):
            errors.append(f"POLISH_MAP.json '{section}' must map strings to strings")
            out.append({})
            continue
        norm: dict = {}
        for a, b in raw.items():
            na = _norm_map_key(a, separate)
            if na in norm:
                errors.append(f"'{section}' names {na!r} twice (after normalizing {a!r})")
                continue
            norm[na] = _norm_map_key(b, separate)
        out.append(norm)
    return out[0], out[1], load_replacements(data, separate, errors), errors


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def theory_length(side: Side) -> dict:
    """zone -> word-equivalents of the counted theory text (theory_polish_scope)."""
    out: dict = {}
    for d in side.docs:
        for z, txt in scope.counted_text(d["role"], d["text"], d["env_starts"]).items():
            out[z] = out.get(z, 0.0) + scope.cost(txt)
    return out


def unit_cost(u: Unit) -> float:
    return scope.cost(u.body) + sum(scope.cost(b) for b in u.proof_bodies)


def _closure(side: Side, start: str) -> set:
    seen, stack = set(), [start]
    while stack:
        k = stack.pop()
        u = side.units.get(k)
        if u is None:
            continue
        for d in u.depends_on:
            if d not in seen:
                seen.add(d)
                stack.append(d)
    return seen


def _hyp_refs(side: Side, unit: Unit, separate: bool) -> set:
    out = set()
    for t in unit.refs:
        k = _key(unit.source, t, separate)
        if side.kinds.get(k) in rules.HYPOTHESIS_KINDS or _HYP_LABEL_RE.match(t):
            out.add(k)
    return out


def _first_clause(sentence: str) -> str:
    """Text up to the first comma or colon at brace depth 0 and outside $...$,
    so `\\ref{ass:tail}` and `$f:X\\to Y$` do not end the clause."""
    depth, math = 0, False
    for i, ch in enumerate(sentence):
        if ch == "\\" and i + 1 < len(sentence) and sentence[i + 1] in "{}$":
            continue
        if ch == "{" and (i == 0 or sentence[i - 1] != "\\"):
            depth += 1
        elif ch == "}" and depth and (i == 0 or sentence[i - 1] != "\\"):
            depth -= 1
        elif ch == "$" and (i == 0 or sentence[i - 1] != "\\"):
            math = not math
        elif ch in ",:" and depth == 0 and not math:
            return sentence[:i]
    return sentence


def _first_sentence(body: str) -> str:
    _, after = pi.parse_opt_arg(body, 0, len(body))
    text = body[after:] if after else body
    text = re.sub(r"\\label\s*\{[^}]*\}", "", text).strip()
    m = re.search(r"(?<!\\)[.](?:\s|$)|\\\[|\\begin\{", text)
    return text[: m.start()] if m else text


def _uses(side: Side, u: Unit, separate: bool) -> set:
    """Keys a unit uses: its proof's \\ref edges and the \\refs in its statement."""
    return set(u.depends_on) | {_key(u.source, t, separate) for t in u.refs}


def check_replacements(B: Side, A: Side, replacements: dict, renames: dict, separate: bool,
                       register: Optional[Path], lock: Optional[Path], add) -> set:
    """Validate POLISH_MAP replacements; return the old keys whose removal is accepted."""
    if not replacements:
        return set()
    main_labels = set()
    if register is not None:
        import proof_architecture_check as pac
        mains, _, _ = pac.parse_table(register.read_text(encoding="utf-8-sig", errors="replace"),
                                      ["id", "main result", "planned role", "tex label"])
        main_labels = {_norm_map_key(pac._cell(r.cells.get("tex label", "")), separate) for r in mains or []}
    lock_sites = None
    if lock is not None:
        import proof_architecture_check as pac
        lock_sites = pac.parse_lock(lock)
    after_refs = set()
    for d in A.docs:
        after_refs |= {_key(d["role"], t, separate) for _, t in pi.iter_refs(d["text"])}
    accepted = set()
    for old, spec in replacements.items():
        ev = {"result": old, "by": spec["by"], "target": spec["target"]}
        fails = []
        bu = B.units.get(old)
        if bu is None:
            fails.append(f"replacement source {old!r} is not a labeled unit before the polish")
        elif bu.kind not in rules.REPLACEABLE_KINDS or old in main_labels:
            fails.append(f"{old!r} is a {bu.kind}{' and a main result' if old in main_labels else ''}; "
                         "only auxiliary units may be replaced")
        if old in A.units:
            fails.append(f"{old!r} still exists after the polish; a replacement removes it")
        if old in after_refs:
            fails.append(f"a reference to the removed {old!r} remains")
        if spec["by"] == "label" and spec["target"] not in A.units:
            fails.append(f"replacement target {spec['target']!r} is not a unit after the polish")
        if spec["by"] == "citation" and lock_sites is not None:
            purposes = lock_sites.get(spec["target"], set())
            if not purposes & rules.REPLACEMENT_LOCK_PURPOSES:
                fails.append(f"lock site {spec['target']!r} is missing or not standard_tool / load_bearing")
        consumers = [k for k, u in B.units.items() if old in _uses(B, u, separate) and k != old]
        for c in consumers:
            au = A.units.get(renames.get(c, c))
            if au is None:
                continue
            if spec["by"] == "label":
                if spec["target"] not in _uses(A, au, separate):
                    fails.append(f"consumer {c} does not use the replacement {spec['target']!r}")
            elif spec["target"].lower() not in _norm_text(au.body + " " + " ".join(au.proof_bodies)):
                add("replacement_use_unverified", "REVIEW",
                    f"{c}: the proof does not name {spec['target']!r}, which replaces {old!r}.", **ev)
        if fails:
            for msg in fails:
                add("replacement_invalid", "FAIL", msg, **ev)
            continue
        if spec["by"] == "citation" and lock_sites is None:
            add("replacement_lock_unchecked", "REVIEW",
                f"{old!r} replaced by citation {spec['target']!r}; run with --lock to check the lock row.", **ev)
        if spec["by"] != "label" and not spec.get("package_obligation"):
            add("replacement_evidence_missing", "REVIEW",
                f"{old!r}: name the proof-package obligation that keeps the verified derivation.", **ev)
        accepted.add(old)
    return accepted


def load_cuts_splits(path: Optional[Path], separate: bool, add) -> tuple:
    """POLISH_MAP.json "cuts": {label: reason} and "splits": {label: [new labels]}."""
    if path is None:
        return {}, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}, {}
    cuts, splits = {}, {}
    raw = data.get("cuts", {}) or {}
    if not isinstance(raw, dict) or not all(isinstance(v, str) and v.strip() for v in raw.values()):
        add("map_malformed", "FAIL", "POLISH_MAP.json 'cuts' must map labels to a non-empty reason")
    else:
        cuts = {_norm_map_key(k, separate): v for k, v in raw.items()}
    raw = data.get("splits", {}) or {}
    if not isinstance(raw, dict) or not all(isinstance(v, list) and v and all(isinstance(x, str) for x in v)
                                            for v in raw.values()):
        add("map_malformed", "FAIL", "POLISH_MAP.json 'splits' must map a label to a list of new labels")
    else:
        splits = {_norm_map_key(k, separate): [_norm_map_key(x, separate) for x in v] for k, v in raw.items()}
    return cuts, splits


def check_cuts(B: Side, A: Side, cuts: dict, separate: bool, add) -> set:
    """A cut removes a side branch: an appendix/supplement unit nothing used. Returns accepted keys."""
    accepted = set()
    after_refs, before_main_refs, before_main_clauses = set(), set(), []
    for d in A.docs:
        after_refs |= {_key(d["role"], t, separate) for _, t in pi.iter_refs(d["text"])}
    for d in B.docs:
        if d["role"] == "main":
            lo, hi = scope.body_bounds(d["text"])
            app = scope.appendix_pos(d["text"])
            body = d["text"][lo:(app if app is not None else hi)]
            before_main_refs |= {_key("main", t, separate) for _, t in pi.iter_refs(body)}
            before_main_clauses += _clauses(body)
    for k, reason in cuts.items():
        bu = B.units.get(k)
        why = None
        if bu is None:
            why = f"cut {k!r} is not a labeled unit before the polish"
        elif B.zone.get(k) == "main":
            why = f"{k!r} is a main-text result; removing a conclusion is the author's decision, not a polish"
        elif k in before_main_refs:
            why = f"{k!r} was used by the main text, so it is not a side branch; use a replacement"
        elif any(k in _uses(B, u, separate) for c, u in B.units.items() if c != k):
            why = f"{k!r} was used by another result, so it is not a side branch; use a replacement"
        elif k in A.units:
            why = f"{k!r} still exists after the polish"
        elif k in after_refs:
            why = f"a reference to the cut {k!r} remains"
        if why:
            add("cut_invalid", "FAIL", why, result=k)
            continue
        accepted.add(k)
        add("cut", "INFO", f"{k} cut as a side branch: {reason}", result=k)
        # The original main text may name it by printed number ("Lemma S.4 of the Supplement"),
        # which no .aux of the original resolves here.
        loc = r"[\s~]*([A-Z]?[.\-]?\d+(?:\.\d+)*)"
        for c in before_main_clauses:
            for m in re.finditer(_result_word_rx(bu.kind) + loc, c):
                if not re.fullmatch(r"\d+(?:\.\d+)*", m.group(1)) or \
                        re.search(r"(?i)\b(?:appendix|appendices|supplement|supplementary|supplemental)\b", c):
                    add("cut_use_unverified", "REVIEW",
                        f"cut {k}: the original main text names a {bu.kind} by number ({m.group(0).strip()!r}); "
                        "confirm it was not this one.", result=k)
                    break
            else:
                continue
            break
    return accepted


_ABBREV_RE = re.compile(r"(?:\b(?:Sec|Secs|Eq|Eqs|Thm|Lem|Prop|Cor|Def|Ass|Fig|Ch|App|Supp|pp|vs|cf|resp|al"
                        r"|e\.g|i\.e)\.)$", re.I)


def _sentences(text: str) -> list:
    """Sentences of LaTeX prose; an abbreviation such as 'Sec.' or 'e.g.' does not end one."""
    out: list = []
    # A blank line, or the start or end of a non-inline environment, ends a sentence.
    text = re.sub(r"\\(?:begin|end)\s*\{(?!(?:cases|array|[pbBvV]?matrix|aligned|split|gathered)\})[^{}]*\}",
                  lambda m: "\n\n" + m.group(0) + "\n\n", text)
    for block in re.split(r"\n\s*\n", text):
        start = len(out)
        for piece in re.split(r"(?<=[.!?])\s+(?=[A-Z\\])", block):
            if len(out) > start and _ABBREV_RE.search(out[-1]):
                out[-1] = out[-1] + " " + piece
            else:
                out.append(piece)
    return [s for s in out if s.strip()]


def _clauses(text: str) -> list:
    """Clauses of the main-text prose: sentences split at ';' and at ', and|but|while|whereas'."""
    out = []
    for s in _sentences(text):
        # ", and" before a number or \\ref continues a list ("Theorems 1, 2, and 3"): no split.
        out += [c for c in re.split(r";|,\s+(?:and|but|while|whereas)\s+(?![~\s]*(?:\\ref\{|S?[.\-]?\d|[A-Z]"
                                    r"(?:\.?\d+)*(?!\w)))", s) if c.strip()]
    return out


def check_main_line(A: Side, relocations: dict, separate: bool, main_aux: Optional[Path],
                    supplement_aux: Optional[Path], add, B: Optional[Side] = None,
                    renames: Optional[dict] = None) -> None:
    """Every appendix/supplement unit is used by the main line, or sits in a section the main text
    names specifically (an announced extension); every appendix/supplement section is pointed to."""
    edges = {k: _uses(A, u, separate) for k, u in A.units.items()}
    # A result moved whole into a separate supplement (cross-role rename) cannot be \ref'd
    # from main; the rename itself links each former consumer to it.
    aux_s = scope.parse_aux(supplement_aux) if supplement_aux else {}
    for old, new in (renames or {}).items():
        if B is not None and old.split(":", 1)[0] != new.split(":", 1)[0]:
            num = aux_s.get(new.split(":", 1)[1])
            for c, u in B.units.items():
                if old not in _uses(B, u, separate):
                    continue
                ck = (renames or {}).get(c, c)
                edges.setdefault(ck, set()).add(new)
                cu = A.units.get(ck)
                text = (cu.body + " " + " ".join(cu.proof_bodies)) if cu else ""
                if not (num and re.search(r"(?<![\w.])" + re.escape(num) + r"(?![\w.]*\w)", text)):
                    add("cross_role_use_unverified", "REVIEW",
                        f"{ck} used {old}, now {new} in the separate supplement; confirm its proof still "
                        "cites it (pass --supplement-aux to check the printed number).", result=ck, target=new)
    # Case matters in TeX (X_n is not x_n); only labels and spacing are ignored.
    strip = lambda s: re.sub(r"\s+", " ", re.sub(r"\\label\s*\{[^}]*\}", "", s)).strip()  # noqa: E731

    def hyp_labels(u: Unit) -> set:
        return {t for t in u.refs if _HYP_LABEL_RE.match(t) or any(
            A.kinds.get(_key(src_, t, separate)) in rules.HYPOTHESIS_KINDS for src_ in ("main", "supplement"))}

    def label_text(role: str, t: str) -> Optional[str]:
        """Text of the list item (or the passage) that carries \\label{t} in a document of `role`."""
        for d in A.docs:
            if d["role"] != role:
                continue
            text = _strip_comments(d["text"])
            m = re.search(r"\\label\s*\{" + re.escape(t) + r"\}", text)
            if not m:
                continue
            item = text.rfind("\\item", 0, m.start())
            env = max(text.rfind("\\begin", 0, m.start()), text.rfind("\\end", 0, m.start()))
            start = item if item > env else m.end()
            stop = re.search(r"\\item\b|\\end\s*\{|\\(?:sub)*section\b|\n\s*\n", text[m.end():])
            return strip(text[start:m.end() + (stop.start() if stop else 400)])
        return None

    for src, dst in relocations.items():
        edges.setdefault(src, set()).add(dst)
        su, du = A.units.get(src), A.units.get(dst)
        if su is not None and du is not None:
            differs = strip(su.body) != strip(du.body)
            hyp_diff = []
            for t in sorted(hyp_labels(su) | hyp_labels(du)):
                ks, kd = _key(su.source, t, separate), _key(du.source, t, separate)
                hs, hd = A.units.get(ks), A.units.get(kd)
                if ks == kd:
                    continue
                if hs is None and hd is None:   # not a unit: compare the list items that carry it
                    ts, td = label_text(su.source, t), label_text(du.source, t)
                    if ts is None or td is None or ts != td:
                        hyp_diff.append(t)
                elif hs is None or hd is None or strip(hs.body) != strip(hd.body):
                    hyp_diff.append(t)
            if not du.proved or differs or hyp_diff:
                why = []
                if not du.proved:
                    why.append("the target has no attributed proof")
                if differs:
                    sim = difflib.SequenceMatcher(None, strip(su.body), strip(du.body)).ratio()
                    why.append(f"the restated statement differs from the main one (similarity {sim:.2f}); "
                               "confirm they are equivalent")
                if hyp_diff:
                    why.append(f"the hypotheses it cites ({', '.join(hyp_diff)}) read differently in the main "
                               "text and the supplement, or exist in only one")
                add("relocation_unverified", "REVIEW", f"relocation {src} -> {dst}: " + " and ".join(why) + ".",
                    source=src, target=dst)

    main_g = next((g for g, d in enumerate(A.docs) if d["role"] == "main"), None)
    main_body, main_refs, regions = "", set(), []
    aux_main = scope.parse_aux(main_aux) if main_aux else {}
    if main_g is not None:
        text = A.docs[main_g]["text"]
        lo, hi = scope.body_bounds(text)
        app = scope.appendix_pos(text)
        main_body = text[lo:(app if app is not None else hi)]
        main_refs = {t for _, t in pi.iter_refs(main_body)}
        if app is not None:
            regions.append(("appendix", main_g, text, app, hi, aux_main, True))
        for g, d in enumerate(A.docs):
            if d["role"] == "supplement":
                s_lo, s_hi = scope.body_bounds(d["text"])
                # A separate supplement has its own label namespace: never borrow the main .aux.
                regions.append(("supplement", g, d["text"], s_lo, s_hi,
                                aux_s if separate else (aux_s or aux_main), not separate))

    # Which zones a clause names. With only one of the two zones present, either word names it.
    present = {z: any(r[0] == z for r in regions) for z in ("appendix", "supplement")}
    zone_rx = {}
    for z in ("appendix", "supplement"):
        other = "appendix" if z == "supplement" else "supplement"
        zone_rx[z] = rules.ZONE_WORDS[z] + ("|" + rules.ZONE_WORDS[other] if not present[other] else "")
    clauses = _clauses(main_body)
    # Printed numbers of each zone, to tell whether a bare locator is ambiguous.
    zone_nums = {z: {num for zz, _g, _t, _a, _b, ax, _ok in regions if zz == z for num in ax.values()}
                 for z in ("appendix", "supplement")}
    main_nums = set(aux_main.values()) - zone_nums["appendix"]

    def names(c: str) -> set:
        return {z for z in ("appendix", "supplement") if present[z] and re.search(zone_rx[z], c, re.I)}

    def printed(num: str, c: str, zone: str, words: str, section: bool = True) -> bool:
        """'<words> num' in clause c names an item of `zone`. For a section, a zone word in the
        locator itself ("Appendix B") settles it, and "B.2" points into B. Otherwise a generic word
        ("Section 2", "Lemma S.4") also needs the zone named in the clause, unless the number is not
        numeric and no other document prints it."""
        tail = (r"[\s~]*" + rules.NUMBER_LIST_PREFIX + re.escape(num)
                + (r"(?:\.\d+)*" if section else "") + r"(?![\w.]*\w)")
        if section and re.search(r"(?:" + zone_rx[zone] + r")" + tail, c, re.I):
            return True
        if not (re.search(words + tail, c, re.I)
                or (not section and in_range(num, c, words, aux_s if separate else (aux_s or aux_main)))):
            return False
        if zone in names(c):
            return True
        other = "appendix" if zone == "supplement" else "supplement"
        clash = num in main_nums or num in zone_nums[other]
        return not re.fullmatch(r"\d+(?:\.\d+)*", num) and not clash

    def result_word_rx(kind: str) -> str:
        return r"\b(?:" + rules.RESULT_KIND_WORDS.get(kind, re.escape(kind.capitalize()) + "s?") + r")\b"

    def in_range(num: str, c: str, words: str, aux: dict) -> bool:
        """num lies inside a printed range after `words` in clause c ("Theorems 1--3", "Lemmas S.2 to
        S.4", "Theorems~\\ref{a}--\\ref{c}"), with the same prefix and the last component between."""
        pn = re.fullmatch(r"(.*?)(\d+)", num)
        if not pn:
            return False
        for m in re.finditer(words + r"[\s~]*" + rules.NUMBER_LIST_PREFIX + rules.RANGE_RE, c, re.I):
            ends = [aux.get(x[5:-1]) if x.startswith("\\ref") else x for x in m.groups()[-2:]]
            pe = [re.fullmatch(r"(.*?)(\d+)", e) if e else None for e in ends]
            if all(pe) and pe[0].group(1) == pe[1].group(1) == pn.group(1) \
                    and int(pe[0].group(2)) <= int(pn.group(2)) <= int(pe[1].group(2)):
                return True
        return False

    # Roots: the main-text results, plus any appendix/supplement unit the main-text prose uses at
    # the point of use (CFQY cites Lemma A4 where it builds a permutation): a \ref in a shared
    # namespace, or "Lemma S.4" through the supplement .aux (kind and document must match).
    roots = {k for k, z in A.zone.items() if z == "main"}
    for t in main_refs:
        k = _key("main", t, separate)
        if A.zone.get(k) not in (None, "main"):
            roots.add(k)
    if separate and aux_s:
        for k, u in A.units.items():
            num = aux_s.get(u.label) if A.zone.get(k) == "supplement" else None
            if num and any(printed(num, c, "supplement", result_word_rx(u.kind), section=False)
                           for c in clauses):
                roots.add(k)

    def reach(start) -> set:
        seen, stack = set(start), list(start)
        while stack:
            for nxt in edges.get(stack.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    core = reach(roots)

    # A result that looks like a restatement of a main result but is linked to nothing may be a
    # missing relocation, or a different claim (a variant). Similarity alone cannot tell: REVIEW.
    reloc_targets = set(relocations.values())
    mains = [(m, strip(mu.body)) for m, mu in A.units.items() if A.zone.get(m) == "main"]
    restates = {}
    for k, u in A.units.items():
        # Results only: a self-contained supplement restates assumptions by design.
        if A.zone.get(k) == "main" or k in reloc_targets or k in core or u.kind not in rules.LEAD_KINDS:
            continue
        body = strip(u.body)
        for m, mb in mains:
            if A.units[m].kind == u.kind and \
                    difflib.SequenceMatcher(None, mb, body).ratio() >= rules.RELOCATION_MIN_SIMILARITY:
                restates[k] = m
                break
    for k, m in sorted(restates.items()):
        u = A.units[k]
        add("relocation_suspected", "REVIEW",
            f"{k} reads like a restatement of the main result {m} but nothing links them. If it holds "
            f'the proof of {m}, add "{m}": "{k}" to the map\'s relocations; if it is a different claim, '
            "it must serve the main line like any other unit.", result=k, file=u.file, line=u.line)

    # Pointers, clause by clause. A global pointer ("All proofs are in the Appendix") names the
    # proofs and a zone in one clause, with no section number; it credits that zone's sections
    # holding main-line content. A per-result pointer ("The proof of Theorem 1 is in the Appendix")
    # credits the sections of the named zone on those proofs' chain.
    zone_labels = {lab for _z, _g, tt, aa, bb, _ax, _ok in regions
                   for _s0, _s1, lab, sec in scope.sections(tt, aa, bb) if sec and lab}
    main_num = {k: aux_main[u.label] for k, u in A.units.items()
                if A.zone.get(k) == "main" and aux_main.get(u.label)}
    def in_sec(g, s0, s1, keys) -> bool:
        return (any(loc[0] == g and s0 <= loc[1] < s1 and k in keys for k, loc in A.unit_loc.items())
                or any(pg == g and s0 <= pos < s1 and set(owners) & keys for pg, pos, owners in A.proof_locs))

    def generic_locator(c: str, z: str) -> bool:
        """A "Section N" in clause c that points into zone z: "Section 3 of the Supplement", or, when
        the main .aux is known and N is no main-text number, any "Section N" in a clause naming z."""
        for m in re.finditer(rules.SECTION_WORDS + r"[\s~]*(\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)\b", c):
            num = m.group(1)
            if re.search(rules.GENERIC_ZONE_LOCATOR.format(num=re.escape(num), zone=zone_rx[z]), c):
                return True
            if aux_main and num not in set(aux_main.values()) - zone_nums[z]:
                return True
        return False

    def proof_in_sec(sec, owners) -> bool:
        """The section holds an attributed proof of one of `owners` (a restatement alone does not count)."""
        return any(pg == sec["g"] and sec["s0"] <= pos < sec["s1"] and set(ow) & owners
                   for pg, pos, ow in A.proof_locs)

    def named_by(sec, c: str) -> bool:
        refs_c = {t for _, t in pi.iter_refs(c)}
        return bool((sec["label"] and sec["ref_ok"] and sec["label"] in refs_c)
                    or (sec["num"] and printed(sec["num"], c, sec["zone"], rules.SECTION_WORDS)))

    secs = []
    for zone, g, t, a, b, aux, ref_ok in regions:
        for s0, s1, label, is_sec in scope.sections(t, a, b):
            if is_sec:
                secs.append({"zone": zone, "g": g, "t": t, "s0": s0, "s1": s1, "label": label,
                             "num": aux.get(label) if label else None, "ref_ok": ref_ok})

    global_ptr = {"appendix": False, "supplement": False}
    credit = {"appendix": set(), "supplement": set()}
    for c in clauses:
        refs = {t for _, t in pi.iter_refs(c)}
        # "\autoref{app:proofs}" names its zone through the label it resolves to.
        zs = names(c) | {sec["zone"] for sec in secs if sec["label"] and sec["ref_ok"] and sec["label"] in refs}
        if not zs:
            continue
        specific = bool(re.search(rules.SPECIFIC_LOCATOR_RE, c)) or bool(refs & zone_labels)
        res = {_key("main", t, separate) for t in refs if A.zone.get(_key("main", t, separate)) == "main"
               and A.kinds.get(_key("main", t, separate)) in pi.rules.PROOF_TARGET_KINDS}
        res |= {k for k, num in main_num.items()
                if re.search(result_word_rx(A.units[k].kind) + r"[\s~]*" + rules.NUMBER_LIST_PREFIX
                             + re.escape(num) + r"(?![\w.]*\w)", c)
                or in_range(num, c, result_word_rx(A.units[k].kind), aux_main)}
        if res and re.search(rules.PROOF_WORD_RE, c):
            def own(r):
                return {r} | ({relocations[r]} if r in relocations else set())
            named = [sec for sec in secs if named_by(sec, c)]
            # A zone locator whose zone has known section numbers must resolve, and each result the
            # clause names must have an attributed proof in a named section.
            loc_zones = {z for z in zs if any(sec["zone"] == z and sec["num"] for sec in secs)
                         and (re.search(rules.ZONE_LOCATOR_RE[z], c) or generic_locator(c, z))}
            if named:
                bad = sorted(r for r in res if not any(proof_in_sec(sec, own(r)) for sec in named))
                where_ = ", ".join(f"{sec['zone']} {sec['num'] or sec['label']}" for sec in named)
            else:
                bad = sorted(res) if loc_zones else []
                where_ = "a section that does not exist"
            good = set().union(*(own(r) for r in res if r not in bad)) if len(bad) < len(res) else set()
            if good:
                chain = reach(good)
                for z in zs:
                    credit[z] |= chain
            if bad:
                add("proof_pointer_unresolved", "REVIEW",
                    f"The main text points to the proof of {bad} in {where_}, which holds no attributed "
                    f"proof of it: \"{c.strip()[:120]}\". Fix the locator.", results=bad)
            continue
        if specific or re.search(rules.NEGATION_RE, c):
            continue
        for z in zs:
            if (re.search(rules.GLOBAL_POINTER_RE + r"[^.;,]*?(?:" + zone_rx[z] + ")", c, re.I)
                    or re.search(r"(?:" + zone_rx[z] + r")[^.;,]*?" + rules.GLOBAL_POINTER_RE, c, re.I)):
                global_ptr[z] = True

    for sec in secs:
        g, s0, s1 = sec["g"], sec["s0"], sec["s1"]
        sec["spec"] = bool((sec["label"] and sec["ref_ok"] and sec["label"] in main_refs)
                           or any(named_by(sec, c) for c in clauses))
        sec["core"] = in_sec(g, s0, s1, core)
        sec["credited"] = in_sec(g, s0, s1, credit[sec["zone"]])

    # An announced extension: a section the main text names specifically that holds no main-line
    # content. Its units (and what they use) are reached, but the author must confirm the extension.
    announced = {k for sec in secs if sec["spec"] and not sec["core"]
                 for k, loc in A.unit_loc.items() if loc[0] == sec["g"] and sec["s0"] <= loc[1] < sec["s1"]}
    seen = reach(core | announced)
    ext = sorted(seen - core)
    if ext:
        add("announced_extension", "REVIEW",
            f"Units reached only through a section the main text names, not through the main line: {ext}. "
            "Keep them only if the author wants this extension; otherwise cut them.")

    for k in sorted(k for k, z in A.zone.items() if z != "main" and k not in seen):
        u = A.units[k]
        where = {"result": k, "file": u.file, "line": u.line}
        if A.zone[k] in A.zone_uncertain:
            add("reachability_uncertain", "REVIEW",
                f"{k} is not reached from the main text, but an unattributed proof in the {A.zone[k]} "
                "may be the missing link; title the proofs.", **where)
        else:
            add("supplement_orphan_unit", "FAIL",
                f"{k} ({u.kind}, {A.zone[k]}) is not used by any main-text result: a side branch. Cut it "
                "from the paper, or make the main line use it"
                + (f" (if it holds the proof of {restates[k]}, map the relocation)." if k in restates else "."),
                **where)
    if any(z != "main" for z in A.unlabeled_zones):
        add("unlabeled_supplement_units", "REVIEW",
            f"{sum(z != 'main' for z in A.unlabeled_zones)} unlabeled appendix/supplement unit(s) cannot be "
            "traced to the main text; label them.")

    last_core = {}
    for i, sec in enumerate(secs):
        if sec["core"]:
            last_core[(sec["zone"], sec["g"])] = i
    for i, sec in enumerate(secs):
        m = re.match(r"\\section\*?\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}", sec["t"][sec["s0"]:sec["s0"] + 300])
        title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
        ev = {"zone": sec["zone"], "section": sec["label"] or title}
        if sec["spec"] and not sec["core"] and i < last_core.get((sec["zone"], sec["g"]), -1):
            add("extension_before_proofs", "CANDIDATE",
                f"{sec['zone']} section {sec['label'] or title!r} is an announced extension placed before "
                "the proofs; move it after them.", **ev)
        if sec["spec"] or sec["credited"] or (sec["core"] and global_ptr[sec["zone"]]):
            continue
        if sec["label"] and sec["num"]:
            add("supplement_orphan_section", "FAIL",
                f"{sec['zone']} section {sec['label']!r} ({sec['num']}) is not pointed to from the main text; "
                "point to it where the main line needs it, or cut it.", **ev)
        else:
            add("section_pointer_unverified", "REVIEW",
                f"{sec['zone']} section {sec['label'] or title!r}: no pointer from the main text that the "
                f"checker can confirm{'' if sec['label'] else ' (and no label)'}; add a global sentence for "
                "the proofs, or pass the compiled .aux to check printed pointers.", **ev)


def _check_relocations(A: Side, renames: dict, relocations: dict, add) -> None:
    """A relocation links a main-text result to the one appendix/supplement unit holding its proof."""
    targets = list(relocations.values())
    for src, dst in relocations.items():
        s = src if src in A.units else renames.get(src, src)
        if s not in A.units:
            add("map_malformed", "FAIL", f"relocation source {src!r} is not a labeled result", key=src)
        elif dst not in A.units:
            add("map_malformed", "FAIL", f"relocation target {dst!r} is not a labeled result", key=dst)
        elif A.zone.get(s) != "main" or A.zone.get(dst) == "main":
            add("map_malformed", "FAIL", f"relocation {src!r} -> {dst!r} must run from a main-text result to "
                "an appendix/supplement unit", key=src)
        elif targets.count(dst) > 1:
            add("map_malformed", "FAIL", f"two results are relocated to {dst!r}", key=dst)


def _style_signals(A: Side, separate: bool, add, before_all: Optional[str]) -> None:
    """Readability signals (CANDIDATE) on one side. With before_all, a hedge counts only when its
    surrounding text appears nowhere in the before manuscript; without it (draft), every hedge counts."""
    w = rules.HEDGE_CONTEXT_CHARS
    for k, au in sorted(A.units.items()):
        where = {"result": k, "file": au.file, "line": au.line}
        hedges = []
        for body in au.proof_bodies:
            if _LIST_RE.search(body):
                add("list_in_proof", "CANDIDATE", f"{k}: itemize/enumerate inside the proof.", **where)
            if _STEP_RE.search(body):
                add("generic_step_label", "CANDIDATE",
                    f"{k}: 'Step k' label without a semantic title in the proof.", **where)
            if _ROADMAP_RE.search(_proof_opening(body)):
                add("proof_roadmap_opener", "CANDIDATE",
                    f"{k}: the proof opens by announcing its plan; open with the first mathematical move.",
                    **where)
            if _RECAP_RE.search(_last_sentence(body)):
                add("proof_recap_close", "CANDIDATE",
                    f"{k}: the proof ends with a recap; close at the target display.", **where)
            for rx in _HEDGES:
                for m in rx.finditer(body):
                    if before_all is None or \
                            _norm_text(body[max(0, m.start() - w):m.end() + w]) not in before_all:
                        hedges.append(m.group(0))
        if hedges:
            if before_all is None:
                add("hedge_present", "CANDIDATE",
                    f"{k}: gap-hiding phrase(s) in the proof: {sorted(set(hedges))}.", **where)
            else:
                add("hedge_added", "CANDIDATE",
                    f"{k}: new gap-hiding phrase(s) in the proof: {sorted(set(hedges))}.", **where)
        if au.kind in rules.LEAD_KINDS:
            first = _first_sentence(au.body)
            clause = _first_clause(first)
            if not (_LEAD_RE.search(first) or any(_HYP_LABEL_RE.match(t) or
                    A.kinds.get(_key(au.source, t, separate)) in rules.HYPOTHESIS_KINDS
                    for _, t in pi.iter_refs(clause))):
                add("statement_no_hypothesis_lead", "CANDIDATE",
                    f"{k}: the statement does not open with its hypotheses.", **where)
        if au.kind in rules.DISPLAY_KINDS and not _DISPLAY_RE.search(au.body):
            add("statement_no_display", "CANDIDATE", f"{k}: no displayed conclusion.", **where)


def _proof_opening(body: str) -> str:
    text = re.sub(r"^(?:\s|\\label\s*\{[^}]*\}|\\noindent\b)+", "", body)
    m = re.search(r"(?<!\\)[.](?:\s|$)|\\\[|\\begin\{", text)
    return text[: m.start()] if m else text


def _last_sentence(body: str) -> str:
    text = re.sub(r"(?:\s|\\qedhere|\\qed\b|\\hfill|\$\\(?:square|Box|blacksquare)\$|[.])+$", "", body)
    parts = re.split(r"(?<!\\)[.!?]\s+|\\\]|\\end\{[a-z*]+\}", text)
    return parts[-1] if parts else text


def _check_register(A: Side, separate: bool, register: Optional[Path], add) -> None:
    """Main Results labels and label-shaped INCLUDE Locations must exist in the manuscript."""
    if register is None:
        return
    import proof_architecture_check as pac
    text = register.read_text(encoding="utf-8-sig", errors="replace")
    mains, _, _ = pac.parse_table(text, ["id", "main result", "planned role", "tex label"])
    follow, _, _ = pac.parse_table(text, ["result", "kind", "claim", "disposition", "reason", "location"])
    for r in mains or []:
        lab = pac._cell(r.cells.get("tex label", ""))
        if lab and _norm_map_key(lab, separate) not in A.units:
            add("register_label_missing", "FAIL",
                f"Main result {pac._cell(r.cells['id'])}: TeX label {lab!r} is not a labeled result in the "
                "manuscript.",
                row=pac._cell(r.cells["id"]))
    for r in follow or []:
        if pac._cell(r.cells.get("disposition", "")).upper() != "INCLUDE":
            continue
        loc = pac._cell(r.cells.get("location", ""))
        if _LABEL_SHAPED_RE.match(loc):
            if _norm_map_key(loc, separate) not in A.labels:
                add("register_label_missing", "FAIL",
                    f"Follow-through for {pac._cell(r.cells['result'])} ({pac._cell(r.cells['kind'])}): "
                    f"Location {loc!r} is not in the manuscript.", row=pac._cell(r.cells["result"]))
        elif loc:
            add("location_unverifiable", "INFO",
                f"Follow-through Location {loc!r} is free text; use a TeX label to make it checkable.")


def _draft_tail(A: Side, relocations: dict, separate: bool, main_aux: Optional[Path],
                supplement_aux: Optional[Path], register: Optional[Path], add) -> None:
    """Draft mode: one manuscript, no before snapshot."""
    la = theory_length(A)
    add("theory_length", "INFO", f"Theory text {sum(la.values()):.0f} word-equivalents ("
        + ", ".join(f"{z} {v:.0f}" for z, v in sorted(la.items())) + ").", after=round(sum(la.values())))
    _style_signals(A, separate, add, None)
    check_main_line(A, relocations, separate, main_aux, supplement_aux, add)
    for k in sorted(A.sketched):
        u = A.units[k]
        reloc = relocations.get(k)
        if not u.proved and not (reloc and A.units.get(reloc) is not None and A.units[reloc].proved):
            add("proof_sketch_only", "REVIEW",
                f"{k} has only a proof titled as a sketch or outline; give the full proof in the appendix "
                "or supplement.", result=k, file=u.file, line=u.line)
    if A.orphans:
        add("orphan_proof", "INFO",
            f"Proof blocks attached to no result: {A.orphans}; give each an explicit title.")
    if A.unlabeled:
        add("unlabeled_units", "INFO", f"Unlabeled theorem-like units are not tracked ({A.unlabeled}).")
    _check_register(A, separate, register, add)


def run_check(before_main: Optional[Path], after_main: Path, before_supp: Optional[Path] = None,
              after_supp: Optional[Path] = None, mode: Optional[str] = None,
              map_path: Optional[Path] = None, register: Optional[Path] = None,
              lock: Optional[Path] = None, main_aux: Optional[Path] = None,
              supplement_aux: Optional[Path] = None) -> tuple:
    """Polish mode compares before and after. Draft mode (before_main None) checks one manuscript:
    the main line, section pointers and style signals, with no comparison and no length budget."""
    draft = before_main is None
    if draft and before_supp is not None:
        raise ValueError("--before-supplement needs --before-main")
    if not draft and (before_supp is None) != (after_supp is None):
        raise ValueError("give a supplement for both sides or for neither")
    mode = mode or ("separate-self-contained" if after_supp else "none")
    separate = after_supp is not None and mode == "separate-self-contained"
    A = index_side(after_main, after_supp, mode)
    findings: list = []

    def add(fid, status, msg, **ev):
        findings.append(Finding(fid, status, msg, ev))

    renames, relocations, replacements, map_errors = load_map(map_path, separate)
    for e in map_errors:
        add("map_malformed", "FAIL", e)
    _check_relocations(A, renames, relocations, add)
    norm_rel: dict = {}
    for k, v in relocations.items():
        nk = k if k in A.units else renames.get(k, k)
        if nk in norm_rel and norm_rel[nk] != v:
            add("map_malformed", "FAIL", f"relocations give {nk!r} two targets ({norm_rel[nk]!r}, {v!r}) "
                "once renames are followed", key=nk)
        norm_rel[nk] = v
    relocations = norm_rel
    if draft:
        raw = json.loads(map_path.read_text(encoding="utf-8")) if map_path else {}
        extra = sorted(k for k, v in (raw.items() if isinstance(raw, dict) else []) if v and k != "relocations")
        if extra:
            add("map_malformed", "FAIL", f"a draft check takes only 'relocations' in the map, not {extra}")
        _draft_tail(A, relocations, separate, main_aux, supplement_aux, register, add)
        ctx = {"script_version": SCRIPT_VERSION, "rules_version": rules.RULES_VERSION, "mode": mode,
               "draft": True, "results_before": None, "results_after": len(A.units)}
        return findings, ctx

    B = index_side(before_main, before_supp, mode)
    replaced = check_replacements(B, A, replacements, renames, separate, register, lock, add)
    cuts, splits = load_cuts_splits(map_path, separate, add)
    replaced |= check_cuts(B, A, cuts, separate, add)
    for old, parts in splits.items():
        if old not in B.units or old not in A.units:
            add("map_malformed", "FAIL", f"split source {old!r} must exist before and after (it keeps its label)",
                key=old)
        for part in parts:
            if part not in A.units or part in B.units:
                add("map_malformed", "FAIL", f"split part {part!r} must be a new labeled unit after the polish",
                    key=old, part=part)
    targets = list(renames.values())
    for old, new in renames.items():
        why = None
        if old not in B.units:
            why = f"rename source {old!r} is not a labeled result before the polish"
        elif new not in A.units:
            why = f"rename target {new!r} is not a labeled result after the polish"
        elif targets.count(new) > 1:
            why = f"two results are renamed to {new!r}"
        elif new in renames:
            why = f"rename chain or cycle through {new!r}"
        elif new in B.units and new not in renames and new in A.units:
            why = f"rename target {new!r} already names a different result that still exists"
        if why:
            add("map_malformed", "FAIL", why, old=old, new=new)
    def mapped(k: str) -> str:
        return renames.get(k, k)

    def canon(k: str) -> str:
        """A before-side node as it should appear after: rename, then relocation."""
        m = mapped(k)
        return relocations.get(m, m) if m not in A.labels else m

    for k, bu in sorted(B.units.items()):
        if k in replaced:            # removed on purpose; the replacement was validated
            continue
        ak = mapped(k)
        au = A.units.get(ak)
        where = {"result": k, "file": bu.file, "line": bu.line}
        if au is None:
            add("result_missing", "FAIL",
                f"{k} ({bu.kind}) is gone after the polish; restore it or record a rename.", **where)
            continue
        if re.sub(r"\s+", " ", bu.body).strip() != re.sub(r"\s+", " ", au.body).strip():
            parts = splits.get(k)
            add("statement_changed", "REVIEW",
                f"{k}: statement text changed; confirm layout-only or log it in EQUIVALENCE_LEDGER.md."
                + (f" It was split: compare the old statement with {[ak] + parts} taken together." if parts else ""),
                **where)
        bh = {mapped(h) for h in _hyp_refs(B, bu, separate)}
        ah = _hyp_refs(A, au, separate)
        if bh != ah:
            add("hypothesis_reference_changed", "REVIEW",
                f"{k}: hypothesis labels changed (removed {sorted(bh - ah)}, added {sorted(ah - bh)}).",
                **where)
        if bu.proved:
            reloc = relocations.get(k) or relocations.get(ak)
            covered = au.proved or (reloc is not None and A.units.get(reloc) is not None
                                    and A.units[reloc].proved)
            if not covered:
                if ak in A.uncertain or (reloc and reloc in A.uncertain):
                    add("proof_coverage_uncertain", "REVIEW",
                        f"{k}: proof not attributable after the polish (ambiguous or orphan proof block); "
                        "give the proof an explicit title.", **where)
                else:
                    add("proof_lost", "FAIL",
                        f"{k} was proved before and has no proof after"
                        + (" (a proof titled as a sketch or outline is not a proof)" if ak in A.sketched else "")
                        + "; restore it, or record a relocation.", **where)
            else:
                before_c = {canon(x) for x in _closure(B, k)}
                after_c = _closure(A, ak) | (_closure(A, reloc) if reloc else set())
                if reloc:
                    after_c.add(reloc)
                # A declared relocation is itself the link: a self-contained supplement
                # cannot be reached by \ref, so a relocated node counts as reached.
                declared = set(relocations.values()) | {
                    new for old, new in renames.items() if old.split(":", 1)[0] != new.split(":", 1)[0]}
                lost = sorted(x for x in before_c - after_c - declared if x in A.labels and x != ak)
                if lost:
                    add("dependency_closure_lost", "REVIEW",
                        f"{k}: its proof no longer reaches {lost} (directly or through lemmas); "
                        "confirm the dependency was really removed, not dropped.", **where)

    # Length budget: the polish must not lengthen the theory text.
    lb, la = theory_length(B), theory_length(A)
    tb, ta = sum(lb.values()), sum(la.values())
    zones = sorted(set(lb) | set(la))
    detail = ", ".join(f"{z} {lb.get(z, 0):.0f} -> {la.get(z, 0):.0f}" for z in zones)
    if ta > tb:
        add("theory_length_grew", "FAIL",
            f"Theory text grew from {tb:.0f} to {ta:.0f} word-equivalents ({detail}); cut it back to at most "
            "the original. A real gap goes through /proofcheck and /proof-repair first.",
            before=round(tb), after=round(ta))
    else:
        add("theory_length", "INFO", f"Theory text {tb:.0f} -> {ta:.0f} word-equivalents ({detail}).",
            before=round(tb), after=round(ta))
    grew = []
    for k, au in A.units.items():
        bu = B.units.get(next((o for o, n in renames.items() if n == k), k))
        if bu is not None and unit_cost(au) > unit_cost(bu) + 0.5:
            grew.append((unit_cost(au) - unit_cost(bu), k))
    if grew:
        add("result_grew", "INFO", "Results whose statement + proof grew: "
            + ", ".join(f"{k} (+{d:.0f})" for d, k in sorted(grew, reverse=True)) + ".")

    # Readability signals on the after side. A hedge is new when its surrounding
    # text appears nowhere in the before manuscript (moved text keeps its context).
    _style_signals(A, separate, add, _norm_text(" ".join(d["text"] for d in B.docs)))

    check_main_line(A, relocations, separate, main_aux, supplement_aux, add, B, renames)

    if A.orphans:
        add("orphan_proof", "INFO",
            f"Proof blocks attached to no result after the polish: {A.orphans}; give each an explicit title.")
    if B.unlabeled or A.unlabeled:
        add("unlabeled_units", "INFO",
            f"Unlabeled theorem-like units are not tracked (before {B.unlabeled}, after {A.unlabeled}).")

    _check_register(A, separate, register, add)

    ctx = {"script_version": SCRIPT_VERSION, "rules_version": rules.RULES_VERSION, "mode": mode,
           "results_before": len(B.units), "results_after": len(A.units)}
    return findings, ctx


def render(findings, ctx) -> str:
    n = {t: sum(1 for f in findings if f.status == t) for t in ("FAIL", "REVIEW", "CANDIDATE", "INFO")}
    out = ["# Theory Polish Check", "",
           f"- Script `{ctx['script_version']}`, rules `{ctx['rules_version']}`, mode `{ctx['mode']}`",
           (f"- Draft check: {ctx['results_after']} labeled results" if ctx.get("draft") else
            f"- Labeled results: before {ctx['results_before']}, after {ctx['results_after']}"),
           f"- FAIL {n['FAIL']}  REVIEW {n['REVIEW']}  CANDIDATE {n['CANDIDATE']}  INFO {n['INFO']}", "",
           "> Checks that results, proofs and hypothesis references survived; it does not check the mathematics.",
           ""]
    for f in findings:
        out.append(f"- [{f.status}] `{f.id}` {f.message}")
    return "\n".join(out).rstrip() + "\n"


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="Theory check: draft mode (one manuscript) or polish mode "
                                 "(before/after a theorem and proof readability polish).")
    ap.add_argument("--before-main", default=None, help="Omit for a draft check of --after-main alone.")
    ap.add_argument("--after-main", required=True)
    ap.add_argument("--before-supplement", default=None)
    ap.add_argument("--after-supplement", default=None)
    ap.add_argument("--supplement-mode", choices=rules.SUPPLEMENT_MODES, default=None)
    ap.add_argument("--map", default=None, help="POLISH_MAP.json with renames / relocations.")
    ap.add_argument("--register", default=None, help="PROOF_ARCHITECTURE.md (Main Results, Follow-Through).")
    ap.add_argument("--lock", default=None, help="cited_results.lock.md, to check citation replacements.")
    ap.add_argument("--main-aux", default=None, help="Compiled main .aux (printed appendix section numbers).")
    ap.add_argument("--supplement-aux", default=None, help="Compiled supplement .aux (printed section numbers).")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    try:
        p = lambda x: Path(x) if x else None  # noqa: E731
        for x in (args.before_main, args.after_main, args.before_supplement, args.after_supplement,
                  args.map, args.register, args.lock, args.main_aux, args.supplement_aux):
            if x and not Path(x).exists():
                raise FileNotFoundError(x)
        findings, ctx = run_check(p(args.before_main), p(args.after_main), p(args.before_supplement),
                                  p(args.after_supplement), args.supplement_mode, p(args.map), p(args.register),
                                  p(args.lock), p(args.main_aux), p(args.supplement_aux))
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(render(findings, ctx))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(
            {"context": ctx, "findings": [asdict(f) for f in findings]}, indent=2, ensure_ascii=False),
            encoding="utf-8")
    return 1 if any(f.status == "FAIL" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
