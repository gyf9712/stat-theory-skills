"""
theory_polish_check.py — did a readability polish of theorem statements and proofs
keep every result, its proof, and its hypotheses?

Compares the manuscript before and after a stat-theory-polish pass. It indexes
both sides with proof_index.py's own parser (theorem-like units, proof
attribution, \\ref edges), so the two runs agree on what a unit and a proof are.

Finding tiers
-------------
  FAIL       mechanical; exit code 1.
             result_missing        an original labeled result is gone (after renames)
             proof_lost            a result proved before has no proof after, and the
                                   after side's attribution is unambiguous
             map_malformed         POLISH_MAP.json renames/relocations are not a
                                   clean injective mapping onto existing labels
             register_label_missing  (--register) a Main Results TeX label, or a
                                   label-shaped INCLUDE Location, is absent
  REVIEW     exit 0; a person (or the equivalence ledger) must look.
             statement_changed, hypothesis_reference_changed,
             dependency_closure_lost, proof_coverage_uncertain
  CANDIDATE  exit 0; readability signals on the after side.
             hedge_added, list_in_proof, generic_step_label,
             statement_no_hypothesis_lead, statement_no_display
  INFO       unlabeled units (not tracked), free-text Locations, hedge_moved, orphan proofs
             (attached to no result; they never soften a proof_lost FAIL).

Supplement modes: with --supplement-mode linked-appendix, main and supplement
are indexed together and labels share one namespace. With
separate-self-contained (default when a supplement is given), each file is
indexed on its own and units are keyed "main:<label>" / "supplement:<label>";
map keys use the same form (an unprefixed key means main).

POLISH_MAP.json: {"renames": {"old": "new"}, "relocations": {"main-key": "supplement-key"}}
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

import proof_index as pi  # noqa: E402
import proof_gap_scan_rules as gap_rules  # noqa: E402
import theory_polish_check_rules as rules  # noqa: E402

SCRIPT_VERSION = "1.0.1"

_HYP_LABEL_RE = re.compile(rules.HYPOTHESIS_LABEL_RE)
_LEAD_RE = re.compile(rules.HYPOTHESIS_LEAD_RE)
_DISPLAY_RE = re.compile(rules.DISPLAY_RE)
_LIST_RE = re.compile(rules.LIST_RE)
_STEP_RE = re.compile(rules.GENERIC_STEP_RE)
_LABEL_SHAPED_RE = re.compile(rules.LABEL_SHAPED_RE)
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
        for d in docs:
            side.labels |= {_key(d.role, lab, separate) for lab in pi.all_labels(d.text)}
        rec_key = {}
        for i, r in enumerate(recs):
            u = r.unit
            if not u.label:
                side.unlabeled += 1
                continue
            k = _key(u.source, u.label, separate)
            rec_key[i] = k
            refs = [t for _, t in pi.iter_refs(r.body)]
            side.units[k] = Unit(k, u.label, u.env_type, u.source, u.file, u.line,
                                 _strip_comments(r.body), refs)
            side.kinds[k] = u.env_type
        for pr in proofs:
            doc = docs[pr.doc_idx]
            body = _strip_comments(doc.text[pr.title_end:pr.span.body_end])
            if pr.how == "ambiguous":
                side.uncertain |= {rec_key[i] for i in pr.candidates if i in rec_key}
                continue
            if pr.how == "orphan":            # no plausible owner under proof_index's rules
                f_, ln = doc.origin(pr.span.start)
                side.orphans.append(f"{f_}:{ln}")
                continue
            for i in pr.owners:
                if i in rec_key:
                    un = side.units[rec_key[i]]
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


def load_map(path: Optional[Path], separate: bool) -> tuple:
    """Return (renames, relocations, errors). Structural problems are errors (FAIL), not exceptions."""
    if path is None:
        return {}, {}, []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}, {}, ["POLISH_MAP.json must be a JSON object"]
    out, errors = [], []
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
    return out[0], out[1], errors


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


def run_check(before_main: Path, after_main: Path, before_supp: Optional[Path] = None,
              after_supp: Optional[Path] = None, mode: Optional[str] = None,
              map_path: Optional[Path] = None, register: Optional[Path] = None) -> tuple:
    if (before_supp is None) != (after_supp is None):
        raise ValueError("give a supplement for both sides or for neither")
    mode = mode or ("separate-self-contained" if before_supp else "none")
    separate = before_supp is not None and mode == "separate-self-contained"
    B = index_side(before_main, before_supp, mode)
    A = index_side(after_main, after_supp, mode)
    findings: list = []

    def add(fid, status, msg, **ev):
        findings.append(Finding(fid, status, msg, ev))

    renames, relocations, map_errors = load_map(map_path, separate)
    for e in map_errors:
        add("map_malformed", "FAIL", e)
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
    for src, dst in relocations.items():
        if src not in A.units and renames.get(src, src) not in A.units:
            add("map_malformed", "FAIL", f"relocation source {src!r} is not a result after the polish", key=src)
        elif dst not in A.units:
            add("map_malformed", "FAIL", f"relocation target {dst!r} is not a result after the polish", key=dst)

    def mapped(k: str) -> str:
        return renames.get(k, k)

    def canon(k: str) -> str:
        """A before-side node as it should appear after: rename, then relocation."""
        m = mapped(k)
        return relocations.get(m, m) if m not in A.labels else m

    for k, bu in sorted(B.units.items()):
        ak = mapped(k)
        au = A.units.get(ak)
        where = {"result": k, "file": bu.file, "line": bu.line}
        if au is None:
            add("result_missing", "FAIL",
                f"{k} ({bu.kind}) is gone after the polish; restore it or record a rename.", **where)
            continue
        if re.sub(r"\s+", " ", bu.body).strip() != re.sub(r"\s+", " ", au.body).strip():
            add("statement_changed", "REVIEW",
                f"{k}: statement text changed; confirm layout-only or log it in EQUIVALENCE_LEDGER.md.", **where)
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
                        f"{k} was proved before and has no proof after; restore it, or record a relocation.",
                        **where)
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

    # Readability signals on the after side.
    def _hedges(units) -> int:
        return sum(len(rx.findall(b)) for u in units for rx in _HEDGES for b in u.proof_bodies)
    total_before, total_after = _hedges(B.units.values()), _hedges(A.units.values())
    for k, au in sorted(A.units.items()):
        where = {"result": k, "file": au.file, "line": au.line}
        bu = B.units.get(next((o for o, n in renames.items() if n == k), k))
        for body in au.proof_bodies:
            if _LIST_RE.search(body):
                add("list_in_proof", "CANDIDATE", f"{k}: itemize/enumerate inside the proof.", **where)
            if _STEP_RE.search(body):
                add("generic_step_label", "CANDIDATE",
                    f"{k}: 'Step k' label without a semantic title in the proof.", **where)
        hedges_after = sum(len(rx.findall(b)) for rx in _HEDGES for b in au.proof_bodies)
        hedges_before = sum(len(rx.findall(b)) for rx in _HEDGES for b in (bu.proof_bodies if bu else []))
        if hedges_after > hedges_before:
            if total_after > total_before:
                add("hedge_added", "CANDIDATE",
                    f"{k}: proof gained gap-hiding phrases ({hedges_before} -> {hedges_after}).", **where)
            else:   # moved with a step from another proof; the manuscript total did not rise
                add("hedge_moved", "INFO",
                    f"{k}: carries {hedges_after} gap-hiding phrase(s) moved from another proof "
                    f"(manuscript total {total_before} -> {total_after}).", **where)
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

    if A.orphans:
        add("orphan_proof", "INFO",
            f"Proof blocks attached to no result after the polish: {A.orphans}; give each an explicit title.")
    if B.unlabeled or A.unlabeled:
        add("unlabeled_units", "INFO",
            f"Unlabeled theorem-like units are not tracked (before {B.unlabeled}, after {A.unlabeled}).")

    if register is not None:
        import proof_architecture_check as pac
        text = register.read_text(encoding="utf-8-sig", errors="replace")
        mains, _, _ = pac.parse_table(text, ["id", "main result", "planned role", "tex label"])
        follow, _, _ = pac.parse_table(text, ["result", "kind", "claim", "disposition", "reason", "location"])
        for r in mains or []:
            lab = pac._cell(r.cells.get("tex label", ""))
            if lab and _norm_map_key(lab, separate) not in A.labels:
                add("register_label_missing", "FAIL",
                    f"Main result {pac._cell(r.cells['id'])}: TeX label {lab!r} is not in the manuscript.",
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

    ctx = {"script_version": SCRIPT_VERSION, "rules_version": rules.RULES_VERSION, "mode": mode,
           "results_before": len(B.units), "results_after": len(A.units)}
    return findings, ctx


def render(findings, ctx) -> str:
    n = {t: sum(1 for f in findings if f.status == t) for t in ("FAIL", "REVIEW", "CANDIDATE", "INFO")}
    out = ["# Theory Polish Check", "",
           f"- Script `{ctx['script_version']}`, rules `{ctx['rules_version']}`, mode `{ctx['mode']}`",
           f"- Labeled results: before {ctx['results_before']}, after {ctx['results_after']}",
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
    ap = argparse.ArgumentParser(description="Before/after check for a theorem and proof readability polish.")
    ap.add_argument("--before-main", required=True)
    ap.add_argument("--after-main", required=True)
    ap.add_argument("--before-supplement", default=None)
    ap.add_argument("--after-supplement", default=None)
    ap.add_argument("--supplement-mode", choices=rules.SUPPLEMENT_MODES, default=None)
    ap.add_argument("--map", default=None, help="POLISH_MAP.json with renames / relocations.")
    ap.add_argument("--register", default=None, help="PROOF_ARCHITECTURE.md (Main Results, Follow-Through).")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    try:
        p = lambda x: Path(x) if x else None  # noqa: E731
        for x in (args.before_main, args.after_main, args.before_supplement, args.after_supplement,
                  args.map, args.register):
            if x and not Path(x).exists():
                raise FileNotFoundError(x)
        findings, ctx = run_check(p(args.before_main), p(args.after_main), p(args.before_supplement),
                                  p(args.after_supplement), args.supplement_mode, p(args.map), p(args.register))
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
