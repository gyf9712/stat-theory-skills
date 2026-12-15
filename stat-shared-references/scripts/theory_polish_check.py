"""
theory_polish_check.py — is the theory text concise, on one main line, and (after a
readability polish) did every result, its proof and its hypotheses survive?

Two modes. Polish mode (--before-main given) compares the manuscript before and after a
stat-theory-polish pass. Draft mode (no --before-*) checks one manuscript as drafted by
stat-paper-write: the main line, section pointers and style signals, with no comparison and
no length budget. Both index with proof_index.py's own parser (theorem-like units, proof
attribution, \\ref edges), so every run agrees on what a unit and a proof are. The checks of
supplement structure (folds, dropped restatements, count, order) are in theory_polish_structure.py.

Finding tiers
-------------
  FAIL       mechanical; exit code 1.
             result_missing, proof_lost, cut_invalid               (polish mode)
             replacement_invalid, replacement_evidence_invalid, replacement_lock_unchecked,
             replacement_lock_invalid, replacement_chain_untraced   (polish mode; see below)
             ref_type_mismatch     a result word before \\ref names another kind than the
                                   target ("Lemma~\\ref{thm:x}"); unambiguous cases only
             fold_invalid, unrestated_invalid   (polish mode; see below)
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
             replacement_use_unverified, counted_scope_changed (a main section entered or left
             the counted theory region, or uncounted main text grew),
             relocation_suspected (an unlinked result reads like a restatement of a main
             result: a missing relocation or a variant), cut_use_unverified,
             proof_title_unresolved (a supplement proof titled by a printed main-text number that
             cannot be settled, so it is credited to nobody), baseline_proof_uncertain (the same on
             the before side), fold_unverified, unrestated_unverified,
             technical_before_main_proofs (auxiliary proofs before the last main proof ends),
             proof_pointer_unresolved (a pointer names a section that does not exist or
             holds no attributed proof of a result it names), proof_sketch_only (draft mode)
  CANDIDATE  exit 0; readability signals.
             hedge_added (polish) / hedge_present (draft), list_in_proof, generic_step_label,
             proof_roadmap_opener, proof_recap_close, statement_no_hypothesis_lead,
             statement_no_display, extension_before_proofs, fold_candidate (one proof uses it),
             auxiliary_statement_early, main_proof_order
  INFO       theory_length, formal_result_count, folded, result_grew, unlabeled units, free-text Locations, orphan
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
In a separate supplement, a proof titled exactly "Proof of Theorem 1 of the main paper" is credited to
the main-text theorem printed as 1 in a current --main-aux; its \\refs are the supplement's. Without
"of the main paper", and for "Proof of Lemma S.2", the --supplement-aux settles the local numbers too.
Such proofs are never left to proof_index's nearest-unproved guess. An .aux is refused when it is older
than its source or disagrees with it; passing that check does not prove it current, so compile first.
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
                  "cuts": {"lem:side": "reason"}, "splits": {"thm:x": ["cor:a", "cor:b"]},
                  "folds": {"supplement:lem:aux": "supplement:thm:host"},
                  "unrestated": {"supplement:thm:copy": "main:thm:x"}}
A cut is valid only for an appendix/supplement unit that nothing used (a side branch);
a main-text result is never cut by a polish (FAIL cut_invalid).
A replacement removes an appendix/supplement auxiliary unit, never a main-text unit or a
register main result. "label": the target exists, each surviving consumer uses it, and if the
old unit was proved the target is proved too. "schema" names a whitelisted schema (rules
SCHEMA_WHITELIST); "citation" names a lock site with an admissible purpose and a usable
Reference, and needs --lock. Both need a package_obligation "<path>#O<k>", resolved against the
map's directory, in a package with one active Obligation Ledger and a Proof section, defined once
and CLOSED-LOCAL (the package keeps the derivation). A consumer that is itself gone must be cut,
renamed, or replaced along an accepted chain to a label that reaches the first target. A source
may take only one action (a split result may also be renamed).
A fold removes an auxiliary result whose only use was one full proof, its host's (both named as
before the polish). The surviving host keeps one full proof that uses every input of the folded proof
directly. A chain D -> L -> T is two folds; all folds with one surviving host are accepted or rejected
together. "unrestated" drops a duplicate of a main-text result, assumption or definition: the
statements and hypotheses agree, every other use points to the main text where the copy was used,
and a result's one proof is the one proof credited to the main result outside the main text. Combined
with a fold or replacement, only that proof block counts as evidence. Passing these checks is structural
only; the mathematics is the preservation review's job.
A relocation says the proof of a main result now lives at a supplement unit (the
statement stays in main). A rename across roles ("lem:x" -> "supplement:lem:y")
moves the result itself. Both count as declared links for the dependency-closure
review, since a separate supplement cannot be reached by \\ref.

Exit codes: 0 no FAIL; 1 FAIL; 2 usage or I/O error.
"""

from __future__ import annotations

import argparse
import itertools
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
import theory_polish_structure as structure  # noqa: E402
from theory_polish_structure import closure as _closure, key as _key, uses as _uses  # noqa: E402

SCRIPT_VERSION = "1.4.0"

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
    full_proofs: list = field(default_factory=list)   # proof_bodies minus sketches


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
    label_count: dict = field(default_factory=dict)       # key -> \label occurrences in its namespace
    sure_kind: set = field(default_factory=set)           # keys whose printed heading names their kind
    # Supplement structure (theory_polish_structure). Positions are (doc index, start, end).
    full_spans: list = field(default_factory=list)        # active nonempty full proofs: g, start, end, zone,
                                                          # owners, body (active text), deps
    proof_spans: list = field(default_factory=list)       # every active proof block, sketches included
    unit_span: dict = field(default_factory=dict)         # key -> span of its environment
    label_pos: dict = field(default_factory=dict)         # key -> (doc index, position) of every \\label
    occurrences: list = field(default_factory=list)       # (key or None, kind, zone, starred) of every active unit
    numbering: dict = field(default_factory=dict)         # role -> units, aux, stale, labels, dup (printed numbers)
    unresolved_titles: list = field(default_factory=list)  # (place, title, why) of unsettled textual titles

    def zone_at(self, g: int, pos: int) -> str:
        d = self.docs[g]
        if d["role"] == "supplement":
            return "supplement"
        app = scope.appendix_pos(d["text"])
        return "appendix" if app is not None and pos >= app else "main"


def _result_word_rx(kind: str) -> str:
    return r"\b(?:" + rules.RESULT_KIND_WORDS.get(kind, re.escape(kind.capitalize()) + "s?") + r")\b"


def _strip_comments(text: str) -> str:
    return "\n".join(pi.strip_comment(line) for line in text.split("\n"))


def _index_docs(paths_roles: list, separate: bool, numbering, textual=None) -> tuple:
    """`numbering(docs, units)` records what the printed numbers rest on. `textual(doc)` returns proof blocks to settle by their printed title; they
    are withheld from proof_index's attribution, which would guess."""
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
    numbering(docs, recs)
    titled = []
    for di, d in enumerate(docs):
        here = textual(d) if textual else []
        titled += [(di, *x) for x in here]
        held = {x[0].start for x in here}
        d.spans = [sp for sp in d.spans if not (sp.name == "proof" and sp.start in held)]
    proofs = pi.attribute_proofs(docs, recs, known, findings)
    return docs, recs, proofs, known, titled


def index_side(main: Path, supplement: Optional[Path], mode: str, main_aux: Optional[Path] = None,
               supplement_aux: Optional[Path] = None) -> Side:
    """The .aux files resolve textual proof titles in a separate supplement."""
    separate = supplement is not None and mode == "separate-self-contained"
    groups = ([[(main, "main")], [(supplement, "supplement")]] if separate
              else [[(main, "main")] + ([(supplement, "supplement")] if supplement else [])])
    side = Side(units={}, labels=set(), uncertain=set())
    aux_of = {"main": (main_aux, main), "supplement": (supplement_aux, supplement)}

    def set_numbering(docs, recs) -> None:
        for di, d in enumerate(docs):
            active = active_text(d.text)
            app = scope.appendix_pos(d.text) if d.role == "main" else None
            aux, tex = aux_of[d.role]
            mine = [m.group(1).strip() for m in pi._LABEL_RE.finditer(active)]
            side.numbering[d.role] = {
                "units": [(r.kind, r.unit.label, r.span.name.endswith("*")) for r in recs if r.doc_idx == di
                          and active[r.span.start] == d.text[r.span.start] and (app is None or r.span.start < app)],
                "aux": scope.parse_aux(aux) if aux else {}, "stale": _older(aux, tex), "labels": set(mine),
                "dup": {x for x in mine if mine.count(x) > 1} | (scope.aux_conflicts(aux) if aux else set())}

    def textual(doc):
        active = active_text(doc.text)
        return [x for x in structure.textual_proofs(doc, side.numbering["main"], side.numbering["supplement"])
                if active[x[0].start] == doc.text[x[0].start]]
    for group in groups:
        docs, recs, proofs, known, titled = _index_docs(
            group, separate, set_numbering, textual if separate and group[0][1] == "supplement" else None)
        role_of = {i: d.role for i, d in enumerate(docs)}
        app_of = {i: (scope.appendix_pos(d.text) if d.role == "main" else None) for i, d in enumerate(docs)}

        def zone_at(di, pos):
            if docs[di].role == "supplement":
                return "supplement"
            return "appendix" if app_of[di] is not None and pos >= app_of[di] else "main"

        base = len(side.docs)
        actives = [active_text(d.text) for d in docs]

        def inactive(di, pos):          # an environment that starts in masked text never compiles
            return actives[di][pos:pos + 1] == _MASK and docs[di].text[pos:pos + 1] != _MASK
        titles = _printed_titles(actives)
        counts: dict = {}
        for t in actives:
            for m in pi._LABEL_RE.finditer(t):
                lab = m.group(1).strip()
                counts[lab] = counts.get(lab, 0) + 1
        for d in docs:
            for lab in pi.all_labels(d.text):
                side.label_count[_key(d.role, lab, separate)] = counts.get(lab, 0)
        for di, d in enumerate(docs):
            side.labels |= {_key(d.role, lab, separate) for lab in pi.all_labels(d.text)}
            side.docs.append({"role": d.role, "text": d.text, "active": actives[di], "origin": d.origin,
                              "env_starts": [r.span.start for r in recs if r.doc_idx == di]
                              + [p.span.start for p in proofs if p.doc_idx == di]
                              + [x[1].start for x in titled if x[0] == di]})
            for m in pi._LABEL_RE.finditer(actives[di]):
                side.label_pos[_key(d.role, m.group(1).strip(), separate)] = (base + di, m.start())
        rec_key, active_refs = {}, {}
        for i, r in enumerate(recs):
            u = r.unit
            if inactive(r.doc_idx, r.span.start):
                continue
            side.occurrences.append((_key(u.source, u.label, separate) if u.label else None, r.kind,
                                     zone_at(r.doc_idx, r.span.start), r.span.name.endswith("*")))
            if not u.label:
                side.unlabeled += 1
                side.unlabeled_zones.append(zone_at(r.doc_idx, r.span.start))
                continue
            k = _key(u.source, u.label, separate)
            rec_key[i] = k
            active_stmt = actives[r.doc_idx][r.span.start:max(r.span.end, r.span.body_end)]
            refs = [t for _, t in pi.iter_refs(active_stmt)]
            active_refs[i] = set()          # proof dependencies come from full proofs only
            side.units[k] = Unit(k, u.label, u.env_type, u.source, u.file, u.line,
                                 _strip_comments(r.body), refs)
            side.kinds[k] = u.env_type
            if _title_kind(titles.get(u.env_name.rstrip("*"))) == u.env_type:
                side.sure_kind.add(k)
            side.zone[k] = zone_at(r.doc_idx, r.span.start)
            side.unit_loc[k] = (base + r.doc_idx, r.span.start)
            side.unit_span[k] = (base + r.doc_idx, r.span.start, max(r.span.end, r.span.body_end))
        for pr in proofs:
            doc = docs[pr.doc_idx]
            if inactive(pr.doc_idx, pr.span.start):
                continue
            body = _strip_comments(doc.text[pr.title_end:pr.span.body_end])
            empty = _blank(actives[pr.doc_idx][pr.title_end:pr.span.body_end])
            span_ = (base + pr.doc_idx, pr.span.start, max(pr.span.end, pr.span.body_end))
            side.proof_spans.append(span_)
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
                if not empty:
                    side.full_spans.append({"g": span_[0], "start": span_[1], "end": span_[2],
                                            "zone": zone_at(pr.doc_idx, pr.span.start),
                                            "owners": [rec_key[i] for i in pr.owners if i in rec_key],
                                            "body": actives[pr.doc_idx][pr.title_end:pr.span.body_end],
                                            "deps": {_key(docs[pr.doc_idx].role, t, separate) for _, t in pi.iter_refs(
                                                actives[pr.doc_idx][pr.title_end:pr.span.body_end])}})
            proof_refs = {t for _, t in pi.iter_refs(actives[pr.doc_idx][pr.title_end:pr.span.body_end])}
            for i in pr.owners:
                if i in rec_key:
                    if not sketch and not empty:    # a sketch never supplies a proof dependency
                        active_refs[i] |= proof_refs
                    un = side.units[rec_key[i]]
                    if sketch:
                        side.sketched.add(rec_key[i])
                    elif not empty:
                        un.proved = un.proved or pr.how in rules.RELIABLE_HOWS
                        un.full_proofs.append(active_text(body))
                    un.proof_bodies.append(body)
        for i, r in enumerate(recs):
            if i in rec_key and side.units.get(rec_key[i]) is not None:
                side.units[rec_key[i]].depends_on = {   # only \refs in compiled text
                    _key(role_of[r.doc_idx], lab, separate) for lab in r.unit.depends_on
                    if lab in active_refs.get(i, set())}
        for p in side.full_spans:
            if p["g"] >= base:              # a \\ref that only mentions a result is no dependency
                p["deps"] &= set().union(*(side.units[k].depends_on for k in p["owners"]))
        for di, sp, title_end, owner, why in titled:
            _credit_title(side, docs[di], base + di, sp, title_end, owner, why, known, actives[di])
    return side


def _older(aux: Optional[Path], tex: Optional[Path]) -> bool:
    """The .aux was written before the last change of its source (the root or a .tex file it inputs)."""
    if not aux or not tex:
        return False
    files = [tex] + [tex.parent / (n if n.endswith(".tex") else n + ".tex") for n in re.findall(
        r"\\(?:input|include)\s*\{([^}]+)\}", tex.read_text(encoding="utf-8", errors="replace"))]
    return any(f.exists() and f.stat().st_mtime > aux.stat().st_mtime + 1 for f in files)


def _blank(active: str) -> bool:
    """A proof body with nothing in it once masked text, spacing and QED marks are dropped."""
    return not re.sub(r"[\s{}~." + _MASK + r"]|\\(?:qedhere|qed|par|noindent)\b", "", active)


def _credit_title(side: Side, doc, g: int, sp, title_end: int, owner: Optional[str], why: Optional[str],
                  known: set, active: str) -> None:
    """Credit a supplement proof whose title was settled by printed number ("Proof of Theorem 1 of the main
    paper"). Its \\refs are the supplement's own labels. An unsettled title credits nobody."""
    end = max(sp.end, sp.body_end)
    side.proof_spans.append((g, sp.start, end))
    body = active[title_end:sp.body_end]
    if owner is None:
        if why:
            f_, ln = doc.origin(sp.start)
            title = structure.title_text(doc.text[sp.tok_end:title_end].strip("[] \n"))
            side.unresolved_titles.append((f"{f_}:{ln}", title, why))
            side.zone_uncertain.add("supplement")
            kind = structure.claimed_kind(title)
            side.uncertain |= {k for k, u in side.units.items() if u.kind == kind and not u.proved}
        return
    if _blank(body):
        return
    u = side.units[owner]
    u.proved = True
    u.full_proofs.append(body)
    u.proof_bodies.append(_strip_comments(doc.text[title_end:sp.body_end]))
    deps = {_key(doc.role, t, True) for pos, t in pi.iter_refs(active, title_end, sp.body_end)
                     if t in known and not pi.is_mention(doc.text, pos, title_end, sp.body_end)}
    u.depends_on |= deps
    side.proof_locs.append((g, sp.start, [owner]))
    side.full_spans.append({"g": g, "start": sp.start, "end": end, "zone": "supplement", "owners": [owner],
                            "body": body, "deps": deps})


def _printed_titles(texts: list) -> dict:
    """Environment name -> printed heading, from \\newtheorem and \\declaretheorem[name=...] in
    active text. A name declared twice with different headings has no reliable heading (None)."""
    out: dict = {}

    def put(name, title):
        out[name] = title if out.get(name, title) == title else None
    for t in texts:
        for m in pi._NEWTHM_RE.finditer(t):
            put(m.group(2).strip(), m.group(3))
        for m in pi._DECLTHM_RE.finditer(t):
            nm = re.search(r"\bname\s*=\s*(\{[^{}]*\}|[^,\]]+)", m.group(1) or "")
            for name in (n.strip() for n in m.group(2).split(",") if n.strip()):
                if nm:
                    put(name, nm.group(1).strip("{} "))
    return out


def _title_kind(title: Optional[str]) -> Optional[str]:
    """The kind a printed heading names when it is one recognised word ("Lemma"), else None."""
    if not title or not re.fullmatch(r"\s*[A-Za-z]+\s*", title):
        return None
    for kind, rx in rules.RESULT_KIND_WORDS.items():
        if re.fullmatch(rx, title.strip()):
            return kind
    return None


_DEF_CMD_RE = re.compile(r"\\(?:newcommand|renewcommand|providecommand|DeclareRobustCommand|"
                         r"(?:New|Renew|Provide|Declare)DocumentCommand|(?:g|e|x)?def)\*?(?![A-Za-z])")
_VERBATIM_RE = re.compile(r"\\begin\{(verbatim|Verbatim|lstlisting|minted|comment)\*?\}.*?\\end\{\1\*?\}"
                          r"|\\(?:verb|lstinline)\*?([^A-Za-z\s{])(?:(?!\2).)*\2", re.S)
_IF_RE = re.compile(r"\\(?:if[A-Za-z@]*|fi|else)(?![A-Za-z@])")
_MASK = "\u00b7"     # not a space, so masked text never makes two words adjacent


def _mask(s: str) -> str:
    return "".join(ch if ch == "\n" else _MASK for ch in s)


def _skip_group(text: str, i: int, open_: str, close: str) -> int:
    depth = 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return i


def _mask_literal_ifs(text: str) -> str:
    """Mask the dead branch of \\iffalse ... [\\else ...] \\fi and \\iftrue ... \\else ... \\fi,
    keeping the live one; other conditionals are left as they are."""
    out, i = [], 0
    for m in re.finditer(r"\\if(false|true)(?![A-Za-z@])", text):
        if m.start() < i:
            continue
        depth, els, end = 0, None, None
        for t in _IF_RE.finditer(text, m.start()):
            tok = t.group(0)
            if tok == "\\else":
                if depth == 1 and els is None:
                    els = t
                continue
            depth += -1 if tok == "\\fi" else 1
            if depth == 0:
                end = t
                break
        if end is None:                 # unbalanced: leave it, nothing can be said safely
            continue
        if m.group(1) == "false":
            dead = (m.start(), els.end() if els else end.end())
            tail = (end.start(), end.end()) if els else None
        else:
            dead = (m.start(), m.end())
            tail = (els.start() if els else end.start(), end.end())
        out.append(text[i:dead[0]] + _mask(text[dead[0]:dead[1]]))
        i = dead[1]
        if tail:                        # the live branch may hold further literal conditionals
            out.append(_mask_literal_ifs(text[i:tail[0]]) + _mask(text[tail[0]:tail[1]]))
            i = tail[1]
    out.append(text[i:])
    return "".join(out)


def active_text(text: str) -> str:
    """Text with verbatim material, \\iffalse blocks and macro-definition bodies masked (same
    length, newlines kept), so an example of a reference, label or theorem declaration inside
    them is not read as one. Not a TeX interpreter: what it cannot resolve stays visible."""
    text = _VERBATIM_RE.sub(lambda m: _mask(m.group(0)), text)
    text = _mask_literal_ifs(text)
    out, last = [], 0
    for m in _DEF_CMD_RE.finditer(text):
        if m.start() < last:
            continue
        cmd = m.group(0)
        i = m.end()
        while i < len(text) and text[i].isspace():
            i += 1
        if i < len(text) and text[i] == "{":
            i = _skip_group(text, i, "{", "}")
        elif i < len(text) and text[i] == "\\":
            i += 1
            while i < len(text) and (text[i].isalpha() or text[i] == "@"):
                i += 1
        if "DocumentCommand" in cmd:            # argument specification, then the body
            groups, opts = 2, 0
        elif cmd.rstrip("*").endswith("def"):  # parameter text, then the body
            while i < len(text) and text[i] not in "{\n":
                i += 1
            groups, opts = 1, 0
        else:                                   # [n][default]{body}
            groups, opts = 1, 2
        for _ in range(groups + opts):
            j = i
            while j < len(text) and text[j].isspace():
                j += 1
            if opts and j < len(text) and text[j] == "[":
                i, opts = _skip_group(text, j, "[", "]"), opts - 1
            elif groups and j < len(text) and text[j] == "{":
                i, groups = _skip_group(text, j, "{", "}"), groups - 1
            else:
                break
            if not groups:
                break
        out.append(text[last:m.start()] + _mask(text[m.start():i]))
        last = i
    out.append(text[last:])
    return "".join(out)


_KIND_WORD_ALT = "|".join(rules.RESULT_KIND_WORDS.values())
_REF_KIND_RE = re.compile(r"(?<![A-Za-z\\])(" + _KIND_WORD_ALT + r")(?:~|\s|\\,|\\ )*\\ref\*?\s*\{([^}]*)\}")


def check_ref_kinds(A: Side, separate: bool, add) -> None:
    """A result word written right before \\ref must name the target's kind ("Lemma~\\ref{thm:x}" is
    wrong). Only an unambiguous case fails: a single label, defined once in its namespace, on a
    result whose printed heading is one recognised word. \\cref, \\autoref and \\eqref carry no
    written word and are skipped."""
    for d in A.docs:
        text = active_text(d["text"])
        for m in _REF_KIND_RE.finditer(text):
            word, target = m.group(1), m.group(2).strip()
            if not target or "," in target:
                continue
            k = _key(d["role"], target, separate)
            if k not in A.units or A.label_count.get(k) != 1 or k not in A.sure_kind:
                continue
            said = next((kind for kind, rx in rules.RESULT_KIND_WORDS.items() if re.fullmatch(rx, word)), None)
            if said and said != A.units[k].kind:
                f_, line = d["origin"](m.start()) if d.get("origin") else (d["role"], text.count("\n", 0, m.start()) + 1)
                add("ref_type_mismatch", "FAIL",
                    f"{f_}:{line}: '{m.group(0).strip()}' calls {target!r} a {said}, but it is a "
                    f"{A.units[k].kind}.", result=k, role=d["role"], file=str(f_), line=line)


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


def _schema_norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2019", "'").replace("$", "")
    return re.sub(r"\s+", " ", s).strip().lower()


def schema_canonical(name: str) -> Optional[str]:
    """The whitelisted schema a replacement target names (exact alias match), or None."""
    n = _schema_norm(name)
    for canon, spec in rules.SCHEMA_WHITELIST.items():
        if n in {_schema_norm(a) for a in spec["aliases"] + [canon]}:
            return canon
    return None


def _active_markdown(text: str) -> str:
    """Markdown with HTML comments and fenced blocks (fences indented up to three spaces) removed:
    an example inside them is not evidence."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[`~]*[ \t]*$", "", text)


_NOT_PROOF_HEADING = re.compile(r"sketch|outline|obligation|strateg|plan|idea|overview|roadmap")


def _retained_proof(text: str) -> str:
    """Content of the package's proof sections, excluding sketches, outlines and obligation lists."""
    import proof_gap_scan as pgs
    heads = list(pgs._HEADER_RE.finditer(text))
    out = []
    for i, h in enumerate(heads):
        name = pgs._heading_name(h.group(1))
        if name.startswith("proof") and not _NOT_PROOF_HEADING.search(name):
            out.append(text[h.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)])
    return "\n".join(out)


def check_package_obligation(ref: Optional[str], base: Optional[Path]) -> Optional[str]:
    """Why a replacement's proof-package obligation fails as retained-derivation evidence, or None.
    It must be <path>#O<k> resolved against the map's directory, in a package with one active
    Obligation Ledger (HTML comments and fenced blocks ignored) and a non-empty Proof section,
    naming that obligation exactly once, closed locally (the package keeps the derivation the paper
    cites away). Whether that proof really covers the removed derivation is the preservation
    review's question."""
    import proof_gap_scan as pgs
    if not ref or not isinstance(ref, str):
        return "name the proof-package obligation that keeps the verified derivation (<path>#O<k>)"
    m = re.fullmatch(r"\s*([^#\s][^#]*?)#(O\d+)\s*", ref)
    if not m:
        return f"package obligation {ref!r} is not of the form <path>#O<k>"
    path = (base or Path(".")) / m.group(1)
    if not path.is_file():
        return f"proof package {m.group(1)!r} not found (paths resolve against the map's directory)"
    text = _active_markdown(path.read_text(encoding="utf-8-sig", errors="replace"))
    ledgers = [h for h in pgs._HEADER_RE.finditer(text)
               if "obligation" in pgs._heading_name(h.group(1)) and "ledger" in pgs._heading_name(h.group(1))]
    if len(ledgers) != 1:
        return f"{m.group(1)} has {len(ledgers)} Obligation Ledger sections; it must have exactly one"
    sections = pgs.split_sections(text)
    if not _retained_proof(text).strip():
        return (f"{m.group(1)} has no Proof section with content (a sketch or obligation list does not "
                "count), so it keeps no derivation")
    obs = [o for o in pgs.parse_obligations(sections)[0] if o.oid == m.group(2)]
    if len(obs) != 1:
        return (f"{m.group(1)} defines obligation {m.group(2)} {len(obs)} times; it must define it exactly once")
    ob = obs[0]
    if ob.state is None:
        return (f"{ref}: obligation state is "
                + ("ambiguous (" + " / ".join(ob.state_candidates) + ")" if ob.state_candidates else "missing"))
    if ob.state != rules.REPLACEMENT_RETAINED_STATE:
        return (f"{ref} is {ob.state}; only a {rules.REPLACEMENT_RETAINED_STATE} obligation keeps the derivation "
                "that the replacement removes from the paper")
    return None


def parse_lock_rows(path: Path) -> tuple:
    """(rows, has_reference_column) of cited_results.lock.md; rows are {site, reference, purpose}.
    proof_architecture_check.parse_lock() keeps only site -> purposes and stays unchanged."""
    import proof_architecture_check as pac
    text = _active_markdown(path.read_text(encoding="utf-8-sig", errors="replace"))
    rows, _, _ = pac.parse_table(text, ["citation site", "citation purpose"])
    has_ref = any("reference" in r.cells for r in rows or [])
    return ([{"site": pac._cell(r.cells.get("citation site", "")),
              "reference": pac._cell(r.cells.get("reference", "")),
              "purpose": pac._cell(r.cells.get("citation purpose", ""))} for r in rows or []], has_ref)


def _bibkey(reference: str) -> str:
    """'paper:<bibkey>#<result_id>' (or a bare bibkey) -> bibkey."""
    ref = reference.strip()
    if ref.startswith("paper:"):
        ref = ref[len("paper:"):]
    return ref.split("#", 1)[0].strip()


def _cite_keys(text: str) -> set:
    return {k.strip() for m in re.finditer(rules.CITE_CMD_RE, active_text(text)) for k in m.group(1).split(",")}


def _names_schema(text: str, canon: str) -> bool:
    """Does text invoke the whitelisted schema by one of its names, as that tool (not, say, the
    'Hoeffding decomposition')? Word boundaries on both sides, and an allowed continuation."""
    follow = "|".join(rules.SCHEMA_FOLLOW_WORDS)
    t = _schema_norm(active_text(text).replace("~", " "))
    for n in sorted({_schema_norm(a) for a in rules.SCHEMA_WHITELIST[canon]["aliases"] + [canon]}, key=len, reverse=True):
        rx = (r"(?<![\w-])" + re.escape(n) + r"(?:'s(?![\w])|(?!'s)(?![\w-]))"
              r"(?=\s*(?:$|[^\w\s'\u00b7]|(?:" + follow + r")\b))")
        if re.search(rx, t):
            return True
    return False


def _evidence_text(B: Side, old: str, c: str, au: Unit) -> str:
    """Where a consumer must now show its replacement: the full proofs when the old unit was used by
    the consumer's proof, else its statement. A sketch is never evidence."""
    bu_c = B.units.get(c)
    if bu_c is not None and old in bu_c.depends_on:
        return " ".join(au.full_proofs)
    return au.body


def check_replacements(B: Side, A: Side, replacements: dict, renames: dict, separate: bool,
                       register: Optional[Path], lock: Optional[Path], add,
                       map_dir: Optional[Path] = None, cut_keys: Optional[set] = None,
                       blocked: Optional[set] = None, relocations: Optional[dict] = None,
                       identity: Optional[dict] = None) -> set:
    """Validate POLISH_MAP replacements; return the old keys whose removal is accepted.

    A replacement removes an auxiliary unit (never a main-text or registered main result). A label
    target must exist, be used by each surviving consumer, and, when the old unit was proved, carry
    a proof itself. A schema target must be a whitelisted schema; a citation target a lock site with
    an admissible purpose and a usable Reference (--lock required). Both need a proof-package
    obligation, closed locally, that keeps the removed derivation. A consumer that is itself gone
    must be cut, renamed, or replaced along an accepted chain. Keys in `blocked` (conflicting map
    actions) are rejected outright. `identity` holds the accepted unrestated pairs: for a consumer
    that was a dropped restatement, only the proof block that moved to its main result is evidence.
    None of this checks the mathematics (preservation review)."""
    if not replacements:
        return set()
    cut_keys, blocked, relocations = cut_keys or set(), blocked or set(), relocations or {}
    identity = identity or {}

    def proved_at(k):               # proved where it stands, or at its validated relocation target
        r = relocations.get(k)
        return A.units[k].proved or (r is not None and r in A.units and A.units[r].proved)

    def unsure_at(k):
        r = relocations.get(k)
        return k in A.uncertain or (r is not None and r in A.uncertain)
    main_labels = set()
    if register is not None:
        import proof_architecture_check as pac
        mains, _, _ = pac.parse_table(register.read_text(encoding="utf-8-sig", errors="replace"),
                                      ["id", "main result", "planned role", "tex label"])
        main_labels = {_norm_map_key(pac._cell(r.cells.get("tex label", "")), separate) for r in mains or []}
    lock_rows, lock_has_ref = parse_lock_rows(lock) if lock is not None else (None, False)
    after_refs = set()
    for d in A.docs:
        after_refs |= {_key(d["role"], t, separate) for _, t in pi.iter_refs(active_text(d["text"]))}
    fails: dict = {}            # old -> [(finding id, message)]
    needs: dict = {}            # old -> [consumer keys whose own replacement must be accepted]
    reviews: list = []
    for old, spec in replacements.items():
        ev = {"result": old, "by": spec["by"], "target": spec["target"]}
        F = fails.setdefault(old, [])
        needs[old] = []
        if old in blocked:
            F.append(("replacement_invalid", f"{old!r} has another, conflicting action in the map"))
        bu = B.units.get(old)
        if bu is None:
            F.append(("replacement_invalid", f"replacement source {old!r} is not a labeled unit before the polish"))
        elif B.zone.get(old) == "main":
            F.append(("replacement_invalid", f"{old!r} is a main-text {bu.kind}; removing a main-text conclusion "
                      "is the author's decision, not a polish (shorten its proof instead)"))
        elif bu.kind not in rules.REPLACEABLE_KINDS or old in main_labels:
            F.append(("replacement_invalid", f"{old!r} is a {bu.kind}"
                      f"{' and a main result' if old in main_labels else ''}; only auxiliary units may be replaced"))
        if old in A.units:
            F.append(("replacement_invalid", f"{old!r} still exists after the polish; a replacement removes it"))
        if old in after_refs:
            F.append(("replacement_invalid", f"a reference to the removed {old!r} remains"))
        if spec["by"] == "label":
            tu = A.units.get(spec["target"])
            if tu is None:
                F.append(("replacement_invalid", f"replacement target {spec['target']!r} is not a unit after the polish"))
            elif bu is not None and bu.proved and not proved_at(spec["target"]):
                if unsure_at(spec["target"]):
                    reviews.append(("proof_coverage_uncertain",
                                    f"{old!r} was proved; its replacement {spec['target']!r} has no attributable "
                                    "proof (ambiguous or orphan proof block); give the proof an explicit title.", ev))
                else:
                    F.append(("replacement_invalid", f"{old!r} was proved, but its replacement {spec['target']!r} "
                              "has no proof (a sketch does not count); a replacement must not drop a proof"))
        canon = None
        if spec["by"] == "schema":
            canon = schema_canonical(spec["target"])
            if canon is None:
                F.append(("replacement_invalid", f"schema {spec['target']!r} is not a graduate-core citation-exempt "
                          "schema (proof-strategy.md); cite it through the lock as a citation instead"))
        refs: set = set()
        if spec["by"] == "citation":
            if lock_rows is None:
                F.append(("replacement_lock_unchecked", f"{old!r} is replaced by citation {spec['target']!r}; "
                          "run with --lock so the lock row can be checked"))
            else:
                rows = [r for r in lock_rows if r["site"] == spec["target"]
                        and r["purpose"] in rules.REPLACEMENT_LOCK_PURPOSES]
                if not rows:
                    F.append(("replacement_lock_invalid", f"lock site {spec['target']!r} is missing or not "
                              "standard_tool / load_bearing (a row for the same paper at another site does not count)"))
                elif not lock_has_ref or any(not _bibkey(r["reference"]) for r in rows):
                    F.append(("replacement_lock_invalid", f"lock site {spec['target']!r}: a matching row has no "
                              "usable Reference (paper:<bibkey>#<result_id>)"))
                refs = {r["reference"].strip() for r in rows if _bibkey(r["reference"])}
                if len({(r["reference"].strip(), r["purpose"]) for r in rows}) > len(refs):
                    reviews.append(("replacement_use_unverified",
                                    f"lock site {spec['target']!r} gives one reference more than one purpose "
                                    f"({sorted({r['purpose'] for r in rows})}); settle which verification "
                                    "level applies.", ev))
        if spec["by"] != "label":
            why = check_package_obligation(spec.get("package_obligation"), map_dir)
            if why:
                F.append(("replacement_evidence_invalid", f"{old!r}: {why}"))
        consumers = [k for k, u in B.units.items() if old in _uses(u, separate) and k != old]
        for c in consumers:
            moved = structure.own_proofs(A, identity[c], outside_main=True) \
                if c in identity and old in B.units[c].depends_on else None
            au = A.units.get(identity.get(c, renames.get(c, c)))
            if au is None:
                if c in cut_keys:
                    continue
                cspec = replacements.get(c)
                if cspec is None:
                    continue            # result_missing reports the vanished consumer itself
                ok = (spec["by"] == "label" and cspec["by"] == "label" and cspec["target"] in A.units
                      and (cspec["target"] == spec["target"]
                           or spec["target"] in _closure(A, cspec["target"])
                           or spec["target"] in _uses(A.units[cspec["target"]], separate)))
                if not ok:
                    F.append(("replacement_chain_untraced",
                              f"consumer {c} of {old!r} is itself replaced, and its replacement "
                              f"{cspec['target']!r} does not reach {spec['target']!r}; the consequence {old!r} "
                              "supplied is not traced to a surviving unit"))
                else:
                    needs[old].append(c)
                continue
            if spec["by"] == "label":
                cr = relocations.get(renames.get(c, c))
                used = _uses(au, separate) | (_uses(A.units[cr], separate) if cr in A.units else set())
                if moved is not None:
                    used = set().union(*(p["deps"] for p in moved))
                if spec["target"] not in used:
                    F.append(("replacement_invalid", f"consumer {c} does not use the replacement {spec['target']!r}"))
                continue
            ck = renames.get(c, c)
            text = _evidence_text(B, old, c, au) if moved is None else " ".join(p["body"] for p in moved)
            r = relocations.get(ck)
            if r in A.units and B.units.get(c) is not None and old in B.units[c].depends_on:
                text += " " + " ".join(A.units[r].full_proofs)
            if spec["by"] == "schema":
                if canon and not _names_schema(text, canon):
                    reviews.append(("replacement_use_unverified",
                                    f"{c}: the proof does not invoke {canon!r} by name, which replaces {old!r}.", ev))
            elif lock_rows is not None and refs:
                cited = _cite_keys(text)
                if len(refs) != 1:
                    reviews.append(("replacement_use_unverified",
                                    f"{c}: lock site {spec['target']!r} names several references {sorted(refs)}; "
                                    "confirm which result the proof cites.", ev))
                elif _bibkey(next(iter(refs))) not in cited:
                    reviews.append(("replacement_use_unverified",
                                    f"{c}: no recognised citation command in the proof cites "
                                    f"{_bibkey(next(iter(refs)))!r} (lock site {spec['target']!r}), which replaces "
                                    f"{old!r}.", ev))
    # An upstream replacement stands only if every downstream replacement it relies on stands.
    rejected = {o for o, F in fails.items() if F}
    changed = True
    while changed:
        changed = False
        for old in replacements:
            if old not in rejected and any(c in rejected for c in needs[old]):
                bad = [c for c in needs[old] if c in rejected]
                fails[old].append(("replacement_chain_untraced",
                                   f"{old!r} relies on the replacement of its consumer(s) {bad}, which was rejected"))
                rejected.add(old)
                changed = True
    for fid, msg, ev in reviews:
        add(fid, "REVIEW", msg, **ev)
    for old, spec in replacements.items():
        ev = {"result": old, "by": spec["by"], "target": spec["target"]}
        for fid, msg in fails[old]:
            add(fid, "FAIL", msg, **ev)
    return set(replacements) - rejected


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


def load_pairs(path: Optional[Path], section: str, separate: bool, add) -> dict:
    """POLISH_MAP.json "folds" {source: host} or "unrestated" {restatement: main result}."""
    data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    raw = (data.get(section) if isinstance(data, dict) else None) or {}
    if not isinstance(raw, dict):
        return {}                       # load_map already reported it
    if not all(isinstance(v, str) and v.strip() for v in raw.values()):
        add("map_malformed", "FAIL", f"POLISH_MAP.json '{section}' must map strings to strings")
        return {}
    out: dict = {}
    for a, b in raw.items():
        k = _norm_map_key(a, separate)
        if k in out:
            add("map_malformed", "FAIL", f"'{section}' names {k!r} twice (after normalizing {a!r})")
            continue
        out[k] = _norm_map_key(b.strip(), separate)
    return out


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
        elif any(k in _uses(u, separate) for c, u in B.units.items() if c != k):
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
    edges = {k: _uses(u, separate) for k, u in A.units.items()}
    # A result moved whole into a separate supplement (cross-role rename) cannot be \ref'd
    # from main; the rename itself links each former consumer to it.
    aux_s = scope.parse_aux(supplement_aux) if supplement_aux else {}
    for old, new in (renames or {}).items():
        if B is not None and old.split(":", 1)[0] != new.split(":", 1)[0]:
            num = aux_s.get(new.split(":", 1)[1])
            for c, u in B.units.items():
                if old not in _uses(u, separate):
                    continue
                ck = (renames or {}).get(c, c)
                edges.setdefault(ck, set()).add(new)
                cu = A.units.get(ck)
                text = (cu.body + " " + " ".join(cu.proof_bodies)) if cu else ""
                if not (num and re.search(r"(?<![\w.])" + re.escape(num) + r"(?![\w.]*\w)", text)):
                    add("cross_role_use_unverified", "REVIEW",
                        f"{ck} used {old}, now {new} in the separate supplement; confirm its proof still "
                        "cites it (pass --supplement-aux to check the printed number).", result=ck, target=new)
    strip = structure.plain
    for src, dst in relocations.items():
        edges.setdefault(src, set()).add(dst)
        su, du = A.units.get(src), A.units.get(dst)
        if su is not None and du is not None:
            differs, conflict, missing = structure.compare_statements(A, su, du, separate)
            hyp_diff = sorted(conflict + missing)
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
    clauses = _clauses(structure.SPACE_RE.sub("~", main_body))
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
    check_ref_kinds(A, separate, add)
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
              supplement_aux: Optional[Path] = None, before_main_aux: Optional[Path] = None,
              before_supplement_aux: Optional[Path] = None) -> tuple:
    """Polish mode compares before and after. Draft mode (before_main None) checks one manuscript:
    the main line, section pointers and style signals, with no comparison and no length budget."""
    draft = before_main is None
    if draft and before_supp is not None:
        raise ValueError("--before-supplement needs --before-main")
    if not draft and (before_supp is None) != (after_supp is None):
        raise ValueError("give a supplement for both sides or for neither")
    mode = mode or ("separate-self-contained" if after_supp else "none")
    separate = after_supp is not None and mode == "separate-self-contained"
    A = index_side(after_main, after_supp, mode, main_aux, supplement_aux)
    findings: list = []

    def add(fid, status, msg, **ev):
        findings.append(Finding(fid, status, msg, ev))

    renames, relocations, replacements, map_errors = load_map(map_path, separate)
    for e in map_errors:
        add("map_malformed", "FAIL", e)
    _check_relocations(A, renames, relocations, add)
    if A.unresolved_titles:
        add("proof_title_unresolved", "REVIEW", "Supplement proofs credited to no result: "
            + "; ".join(f"{at} {t!r}: {why}" for at, t, why in A.unresolved_titles) + ".")
    protected = structure.register_protection(register, separate, _norm_map_key)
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
        _structure_signals(None, A, relocations, separate, protected, {}, add)
        ctx = {"script_version": SCRIPT_VERSION, "rules_version": rules.RULES_VERSION, "mode": mode,
               "draft": True, "results_before": None, "results_after": len(A.units)}
        return findings, ctx

    B = index_side(before_main, before_supp, mode, before_main_aux, before_supplement_aux)
    cuts, splits = load_cuts_splits(map_path, separate, add)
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
    for old, parts in splits.items():
        if old not in B.units or old not in A.units:
            add("map_malformed", "FAIL", f"split source {old!r} must exist before and after (it keeps its label)",
                key=old)
        for part in parts:
            if part not in A.units or part in B.units:
                add("map_malformed", "FAIL", f"split part {part!r} must be a new labeled unit after the polish",
                    key=old, part=part)
    # One action per source: a result cannot be both cut and replaced, renamed and removed, or split
    # and removed. A conflicting source is rejected under every action it names.
    folds = load_pairs(map_path, "folds", separate, add)
    unrestated = load_pairs(map_path, "unrestated", separate, add)
    actions = {"cut": set(cuts), "fold": set(folds), "rename": set(renames), "replacement": set(replacements),
               "split": set(splits), "unrestated result": set(unrestated)}
    blocked = set()
    for x, y in itertools.combinations(sorted(actions), 2):
        if (x, y) == ("rename", "split"):       # a split result may also change its label
            continue
        for k in sorted(actions[x] & actions[y]):
            add("map_malformed", "FAIL", f"{k!r} is both a {x} and a {y} in the map; give it one action", key=k)
            blocked.add(k)
    if B.unresolved_titles:
        add("baseline_proof_uncertain", "REVIEW", "Proofs of the original supplement credited to no result, so "
            "their survival is not checked: " + "; ".join(f"{at} {t!r}: {why}" for at, t, why in B.unresolved_titles)
            + ". Pass --before-main-aux, or compare them by hand.")
    restated_b = structure.restatements(B, set(unrestated) | set(relocations.values()))
    identity = structure.check_unrestated(B, A, unrestated, renames, separate, blocked, set(replacements), add)
    removed = set(cuts) | set(replacements) | set(splits)
    folded = structure.check_folds(B, A, folds, renames, identity, relocations, separate, protected, blocked,
                                   removed, restated_b, add)
    cut_ok = check_cuts(B, A, {k: v for k, v in cuts.items() if k not in blocked}, separate, add)
    replaced = check_replacements(B, A, replacements, renames, separate, register, lock, add,
                                  map_path.parent if map_path else None, cut_ok, blocked, relocations, identity)
    replaced |= cut_ok | folded

    def mapped(k: str) -> str:
        return renames.get(k, identity.get(k, k))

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
        if k not in identity:        # a dropped restatement's statement was compared already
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
                for d in before_c & set(identity.values()):     # reached through a dropped restatement
                    after_c |= {d} | _closure(A, d)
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
    _check_counted_scope(B, A, add)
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

    check_ref_kinds(A, separate, add)
    check_main_line(A, relocations, separate, main_aux, supplement_aux, add, B, renames)

    if A.orphans:
        add("orphan_proof", "INFO",
            f"Proof blocks attached to no result after the polish: {A.orphans}; give each an explicit title.")
    if B.unlabeled or A.unlabeled:
        add("unlabeled_units", "INFO",
            f"Unlabeled theorem-like units are not tracked (before {B.unlabeled}, after {A.unlabeled}).")

    _check_register(A, separate, register, add)
    _structure_signals(B, A, relocations, separate, protected, restated_b, add)

    ctx = {"script_version": SCRIPT_VERSION, "rules_version": rules.RULES_VERSION, "mode": mode,
           "results_before": len(B.units), "results_after": len(A.units)}
    return findings, ctx


def _structure_signals(B: Optional[Side], A: Side, relocations: dict, separate: bool, protected,
                       restated_b: dict, add) -> None:
    """Fewer formal results, main proofs first: the count, results worth folding, and proof order."""
    restated = structure.restatements(A, set(relocations.values()))
    structure.report_count(B, A, restated_b, restated, add)
    structure.fold_candidates(A, separate, restated, protected, unit_cost, add)
    structure.check_order(A, separate, relocations, restated, add)


def _check_counted_scope(B: Side, A: Side, add) -> None:
    """The length budget counts only main sections that hold a result or proof. Report a section
    that entered or left that region, a section added or removed, and uncounted main text that
    grew, so text that only moved out of the counted region is reconciled before it is called a
    saving. A heuristic: the report must reconcile moved theory text even when this is silent."""
    def secs(side):
        out = {}
        for d in side.docs:
            if d["role"] == "main":
                for key, counted, c in scope.main_sections(d["text"], d["env_starts"]):
                    out[key] = (counted, c)
        return out
    sb, sa = secs(B), secs(A)
    flipped = sorted(k for k in set(sb) & set(sa) if sb[k][0] != sa[k][0])
    added, removed = sorted(set(sa) - set(sb)), sorted(set(sb) - set(sa))
    ub = sum(c for counted, c in sb.values() if not counted)
    ua = sum(c for counted, c in sa.values() if not counted)
    if flipped or added or removed or ua > ub + 0.5:
        parts = []
        if flipped:
            parts.append("entered or left the counted region: " + ", ".join(
                f"{k} ({'counted' if sb[k][0] else 'uncounted'} -> {'counted' if sa[k][0] else 'uncounted'})"
                for k in flipped))
        if added or removed:
            parts.append(f"sections added {added}, removed {removed}")
        add("counted_scope_changed", "REVIEW",
            "Main sections " + "; ".join(parts or ["unchanged"]) + f". Uncounted main text {ub:.0f} -> {ua:.0f} "
            "word-equivalents. Reconcile any theory text that moved across the counted boundary before "
            "reporting a saving.",
            sections=flipped, added=added, removed=removed, uncounted_before=round(ub), uncounted_after=round(ua))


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
    ap.add_argument("--map", default=None, help="POLISH_MAP.json (keys: see the module docstring).")
    ap.add_argument("--register", default=None, help="PROOF_ARCHITECTURE.md (Main Results, Follow-Through).")
    ap.add_argument("--lock", default=None, help="cited_results.lock.md, to check citation replacements.")
    ap.add_argument("--main-aux", default=None, help="Compiled main .aux (printed appendix section numbers).")
    ap.add_argument("--supplement-aux", default=None, help="Compiled supplement .aux (printed section numbers).")
    ap.add_argument("--before-main-aux", default=None, help="Compiled .aux of the original main file.")
    ap.add_argument("--before-supplement-aux", default=None, help="Compiled .aux of the original supplement.")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    try:
        p = lambda x: Path(x) if x else None  # noqa: E731
        for x in (args.before_main, args.after_main, args.before_supplement, args.after_supplement,
                  args.map, args.register, args.lock, args.main_aux, args.supplement_aux, args.before_main_aux,
                  args.before_supplement_aux):
            if x and not Path(x).exists():
                raise FileNotFoundError(x)
        findings, ctx = run_check(p(args.before_main), p(args.after_main), p(args.before_supplement),
                                  p(args.after_supplement), args.supplement_mode, p(args.map), p(args.register),
                                  p(args.lock), p(args.main_aux), p(args.supplement_aux), p(args.before_main_aux),
                                  p(args.before_supplement_aux))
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
