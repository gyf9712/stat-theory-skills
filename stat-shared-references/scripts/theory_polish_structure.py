"""
theory_polish_structure.py: supplement-structure checks for theory_polish_check.py.

Three goals of a supplement polish, each with its evidence here:
  fewer formal results        POLISH_MAP "folds" (a lemma absorbed by the proof that used it),
                              formal_result_count, fold_candidate
  main content first          order of proofs in an appendix or supplement
  the main text is assumed    textual proof titles ("Proof of Theorem 1 of the main paper") credited
                              to the main result, and POLISH_MAP "unrestated" (a duplicate statement
                              dropped, its proof kept)

Structure only. Whether an absorbed argument really survives is the preservation review's question
(stat-theory-polish, references/preservation-review.md). Design converged with Codex, threadId
01a276d7-e820-7733-8f76-74a6920b7cfd. A `Side` is theory_polish_check.Side.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Optional

import proof_index as pi
import theory_polish_check_rules as rules
import theory_polish_scope as scope


def key(source: str, label: str, separate: bool) -> str:
    return f"{source}:{label}" if separate else label


def uses(u, separate: bool) -> set:
    """Keys a unit uses: its proof's \\ref edges and the \\refs in its statement."""
    return set(u.depends_on) | {key(u.source, t, separate) for t in u.refs}


def closure(side, start: str) -> set:
    seen, stack = set(), [start]
    while stack:
        u = side.units.get(stack.pop())
        for d in (u.depends_on if u is not None else ()):
            if d not in seen:
                seen.add(d)
                stack.append(d)
    return seen


def plain(s: str) -> str:
    """Statement text without labels and spacing. Case matters in TeX (X_n is not x_n)."""
    return re.sub(r"\s+", " ", re.sub(r"\\label\s*\{[^}]*\}", "", s)).strip()


def kind_of_word(word: str) -> Optional[str]:
    return next((k for k, rx in rules.RESULT_KIND_WORDS.items() if re.fullmatch(rx, word, re.I)), None)


# ---------------------------------------------------------------------------
# Textual proof titles: "Proof of Theorem 1 of the main paper"
# ---------------------------------------------------------------------------

_KIND_WORDS = "|".join(rx for k, rx in rules.RESULT_KIND_WORDS.items() if k in pi.rules.PROOF_TARGET_KINDS)
_TITLE_NUM = r"([A-Z]?[.\-]?\d+(?:\.\d+)*)"
_CLAIMS_RE = re.compile(r"\b(" + _KIND_WORDS + r")\s*" + _TITLE_NUM, re.I)
_WHOLE_TITLE_RE = re.compile(r"Proof of (" + _KIND_WORDS + r")\s*" + _TITLE_NUM
                             + r"(\s+" + rules.MAIN_PAPER_RE + r")?\s*[.:]?", re.I)


SPACE_RE = re.compile(r"~|(?<!\\)\\[,;:! ]|\\(?:thinspace|enspace|nobreakspace)\b(?:\{\})?")


def title_text(title: str) -> str:
    t = re.sub(r"\\(?:textbf|textit|textnormal|textup|textsc|emph|bfseries|itshape|bf|it|noindent)\b", "",
               SPACE_RE.sub(" ", title))
    return re.sub(r"[\s~{}]+", " ", t).strip()


def claimed_kind(title: str) -> Optional[str]:
    m = _CLAIMS_RE.search(title_text(title))
    return kind_of_word(m.group(1)) if m else None


def numbering_problem(num: dict, kind: Optional[str], where: str) -> Optional[str]:
    """Why the printed numbers of a document cannot be used, or None when nothing speaks against them.

    num is Side.numbering[role]: units [(kind, label or None, starred)] in source order, aux, stale,
    labels, dup. These are consistency checks, not a proof that the .aux is current: the workflow
    compiles before it runs the checker. An .aux older than its source, a result without a number,
    numbers that do not rise, a label that is gone or doubled, or an unlabeled result of this kind
    (which may have shifted the others) each withhold the credit."""
    units, aux, stale, labels, dup = num["units"], num["aux"], num["stale"], num["labels"], num["dup"]
    if not aux:
        return f"pass the freshly compiled .aux of the {where}"
    if stale:
        return f"the .aux of the {where} is older than its source; compile and pass it again"
    old = f"the .aux of the {where} does not match its source; compile and pass it again"
    last: dict = {}
    for k, lab, starred in units:
        if (k not in pi.rules.PROOF_TARGET_KINDS and k != kind) or starred or not lab:
            continue
        if not aux.get(lab) or lab in dup:
            return old
        m = re.fullmatch(r"([A-Z]?[.\-]?)(\d+(?:\.\d+)*)", aux[lab])
        if m:
            v = (m.group(1), [int(x) for x in m.group(2).split(".")])
            if k in last and v[0] == last[k][0] and v[1] <= last[k][1]:
                return old
            last[k] = v
    prefixes = {lab.split(":", 1)[0] for k, lab, _s in units if lab and ":" in lab and k in pi.rules.PROOF_TARGET_KINDS}
    if any(lab.split(":", 1)[0] in prefixes and lab not in labels for lab in aux if ":" in lab and "@" not in lab):
        return old
    if any(k == kind and not lab and not starred for k, lab, starred in units):
        return f"the {where} has an unlabeled {kind}; label it so that the numbers can be checked"
    return None


def number_of(S, role: str, label: str, kind: Optional[str] = None) -> Optional[str]:
    """The printed number of a label, or None when it is unknown or the .aux cannot be relied on."""
    num = S.numbering.get(role)
    return num["aux"].get(label) if num and numbering_problem(num, kind, role) is None else None


def textual_proofs(doc, main: dict, local: dict) -> list:
    """[(span, title end, owner key or None, why)] for the proofs of a separate supplement whose title
    names a result by printed number. proof_index never sees them: its nearest-unproved guess can
    credit such a proof to an unrelated unproved result and hide that result's missing proof. The
    owner is settled by kind and number through the .aux files, or left open with the reason.

    main, local: Side.numbering of the two documents."""
    out = []
    for sp in doc.spans:
        if sp.name != "proof":
            continue
        title, after = pi.parse_opt_arg(doc.text, sp.tok_end, sp.body_end)
        t = title_text(title or "")
        m, ref = _CLAIMS_RE.search(t), re.search(r"\\[a-zA-Z]*ref\b", t)
        if not m or (ref and ref.start() < m.start()):          # the owner is named by \\ref, or not at all
            continue
        if re.search(pi.rules.SKETCH_TITLE_RE, t):              # attributed to nothing, proves nothing
            out.append((sp, after, None, None))
            continue
        kind, num = kind_of_word(m.group(1)), m.group(2).upper()
        marked = bool(re.search(rules.MAIN_PAPER_RE, t))

        def look(side, where, role):
            """(does it hold this kind, why unusable, keys printed with this number)"""
            labs = [lab for k, lab, starred in side["units"] if k == kind and not starred]
            why = numbering_problem(side, kind, where)
            return bool(labs), why, [f"{role}:{lab}" for lab in labs if lab and side["aux"].get(lab) == num]
        has_m, why_m, hit_m = look(main, "main paper", "main")
        has_l, why_l, hit_l = look(local, "supplement", "supplement")
        if marked or (has_m and not has_l):
            why, hits = why_m, hit_m
        elif has_l and (not has_m or (num.startswith("S") and not hit_m)):       # S.n is the supplement's by convention
            why, hits = why_l, hit_l
        else:
            why, hits = why_m or why_l, hit_m + hit_l
            if why is None and len(hits) > 1:
                why = f"both documents have a {kind} {num}; write 'of the main paper'"
        if not _WHOLE_TITLE_RE.fullmatch(t):
            why = "the title must read exactly 'Proof of <Result> <number>', with 'of the main paper' for a main result"
        elif why is None and len(hits) != 1:
            why = f"no {kind} is printed with the number {num}"
        out.append((sp, after, hits[0] if why is None else None, why))
    return out


# ---------------------------------------------------------------------------
# Printed pointers
# ---------------------------------------------------------------------------

def _clauses(text: str) -> list:
    return [c for c in re.split(r"(?<=[.;!?])\s+|\n\s*\n", SPACE_RE.sub(" ", text)) if c.strip()]


_PRINTED_ITEM = r"(?:\\ref\{[^}]*\}|[A-Z]?[.\-]?\d+(?:\.\d+)*)"
_RANGE_TAIL_RE = re.compile(r"\s*(?:--|–|—|-|\bto\b|\bthrough\b)\s*" + _PRINTED_ITEM)
_LIST_TAIL = r"(?:\s*(?:,\s*and|,|and|&)\s*" + _PRINTED_ITEM + r")*"
_MAIN_TAIL_RE = re.compile(_LIST_TAIL + r"\s+" + rules.MAIN_PAPER_RE)
_SUPP_TAIL_RE = re.compile(_LIST_TAIL + r"\s+(of|in|from)\s+(?:the|this|our)\s+(?i:online\s+)?(?i:supplement|appendi)")


def _result_word(kind: str) -> str:
    return r"(?i:\b(?:" + rules.RESULT_KIND_WORDS.get(kind, kind) + r")\b)\s*" + rules.NUMBER_LIST_PREFIX


def _mentions(clause: str, kind: str, num: str) -> list:
    """The text after each printed mention of `kind` `num` in a clause."""
    return [clause[m.end():] for m in re.finditer(_result_word(kind) + re.escape(num) + r"(?![\w.]*\w)", clause)]


def printed_pointer(text: str, kind: str, num: Optional[str], ambiguous: bool) -> str:
    """Does active `text` cite the main-text `kind` printed as `num`? "yes": a plain citation that says
    "of the main paper", or one without a qualifier when the supplement has no result of that kind
    (`ambiguous` False). "maybe": a negated clause, an unqualified number that may be local, a range,
    or no number to look for. "wrong", whatever else is there: it cites "Assumption 1 of the Supplement",
    which has no result of that kind any more. "no": no such words."""
    found = {"no"}
    for c in _clauses(text):
        if not num:
            if re.search(_result_word(kind) + _PRINTED_ITEM, c):
                found.add("maybe")
            continue
        for tail in _mentions(c, kind, num):
            if _SUPP_TAIL_RE.match(tail):
                if not ambiguous:
                    found.add("wrong")
                continue
            if (_MAIN_TAIL_RE.match(tail) or not ambiguous) and not _RANGE_TAIL_RE.match(tail) \
                    and not re.search(rules.NEGATION_RE, c):
                found.add("yes")
            else:
                found.add("maybe")
        if re.search(_result_word(kind) + rules.RANGE_RE, c):
            found.add("maybe")
    return next(x for x in ("wrong", "yes", "maybe", "no") if x in found)


def main_text_names(S, u) -> str:
    """Does the main text name supplement unit u by its printed number ("Lemma S.1 of the Supplement")?
    "yes" needs a trusted number and a pointer that can only mean the supplement's result."""
    num = number_of(S, "supplement", u.label, u.kind)
    mains = [lab for kd, lab, starred in S.numbering["main"]["units"] if kd == u.kind and not starred]
    own = {number_of(S, "main", lab, u.kind) for lab in mains if lab}
    zone = r"(?i)" + rules.ZONE_WORDS["supplement"]
    found = "no"
    for d in S.docs:
        if d["role"] != "main":
            continue
        lo, hi = scope.body_bounds(d["text"])
        for c in _clauses(d["active"][lo:hi]):
            for tail in _mentions(c, u.kind, num) if num else ():
                if _MAIN_TAIL_RE.match(tail):
                    continue
                at = _SUPP_TAIL_RE.match(tail)
                # "the proof of Lemma 1 in the Supplement" may place the main paper's own Lemma 1.
                if num.startswith("S") or (at and not (at.group(1) == "in" and num in own)) \
                        or (not mains and re.search(zone, c)):
                    return "yes"
                if at or num not in own:    # else the main paper's own result of that number
                    found = "maybe"
            word = _result_word(u.kind)
            if re.search(word + rules.RANGE_RE, c) and (re.search(zone, c) or re.search(word + r"S", c)):
                found = "maybe"
            elif not num and (re.search(word + r"S[.\-]?\d", c)
                              or (re.search(word + _PRINTED_ITEM, c) and re.search(zone, c))):
                found = "maybe"
    return found


# ---------------------------------------------------------------------------
# Restatements
# ---------------------------------------------------------------------------

def compare_statements(S, su, du, separate: bool) -> tuple:
    """(text differs, hypotheses that read differently, hypotheses found in only one document) for two
    statements on side S, with the hypotheses each cites in its own document."""
    def hyp_labels(u) -> set:
        return {t for t in u.refs if re.match(rules.HYPOTHESIS_LABEL_RE, t) or any(
            S.kinds.get(key(s, t, separate)) in rules.HYPOTHESIS_KINDS for s in ("main", "supplement"))}

    def label_text(role: str, t: str) -> Optional[str]:
        """Text of the list item (or the passage) that carries \\label{t} in a document of `role`."""
        for d in S.docs:
            if d["role"] != role:
                continue
            text = "\n".join(pi.strip_comment(line) for line in d["text"].split("\n"))
            m = re.search(r"\\label\s*\{" + re.escape(t) + r"\}", text)
            if not m:
                continue
            item = text.rfind("\\item", 0, m.start())
            env = max(text.rfind("\\begin", 0, m.start()), text.rfind("\\end", 0, m.start()))
            start = item if item > env else m.end()
            stop = re.search(r"\\item\b|\\end\s*\{|\\(?:sub)*section\b|\n\s*\n", text[m.end():])
            return plain(text[start:m.end() + (stop.start() if stop else 400)])
        return None

    conflict, missing = [], []
    for t in sorted(hyp_labels(su) | hyp_labels(du)):
        ks, kd = key(su.source, t, separate), key(du.source, t, separate)
        if ks == kd:
            continue
        hs, hd = S.units.get(ks), S.units.get(kd)
        ts = plain(hs.body) if hs is not None else label_text(su.source, t)
        td = plain(hd.body) if hd is not None else label_text(du.source, t)
        if ts is None or td is None:
            missing.append(t)
        elif ts != td:
            conflict.append(t)
    return plain(su.body) != plain(du.body), conflict, missing


_ITEM = r"(?:\\(?:eq)?ref\{[^}]*\}|\(?[A-Z]?\.?\d+(?:\.\d+)*\)?)"
_POINTER_RE = re.compile(r"\b(Assumption|Condition|Hypothes|Definition|Equation)(?:s|is|es)?[\s~]*(" + _ITEM
                         + r"(?:[\s~]*(?:,\s*and|,|and|--)[\s~]*" + _ITEM + r")*)"
                         + r"(?:\s+" + rules.MAIN_PAPER_RE + r")?")


def _same_up_to_pointers(S, su, du, separate: bool) -> bool:
    """Statements that agree except in how they point to hypotheses ("Assumption~\\ref{ass:a}" against
    "Assumption 1 of the main paper"), with no pointer known to name something else."""
    def split(u):
        items: list = []

        def sub(m):
            found = re.findall(_ITEM, m.group(2))
            items.extend((u.source, x) for x in found)
            return f"<{m.group(1)}:{len(found)}>"
        return _POINTER_RE.sub(sub, _drop_restated_note(plain(u.body))), items

    def resolve(src, x):
        m = re.match(r"\\(?:eq)?ref\{([^}]*)\}", x)
        if not m:
            return None, x.strip("()")
        h = S.units.get(key(src, m.group(1), separate))
        return (plain(h.body) if h is not None else None), number_of(S, src, m.group(1), h.kind if h is not None else None)
    (ts, is_), (td, id_) = split(su), split(du)
    if ts != td or len(is_) != len(id_):
        return False
    for a, b in zip(is_, id_):
        (body_a, num_a), (body_b, num_b) = resolve(*a), resolve(*b)
        if body_a is not None and body_b is not None:
            if body_a != body_b:
                return False
        elif num_a is not None and num_b is not None and num_a != num_b:
            return False
    return True


_RESTATED_NOTE_RE = re.compile(
    r"(?:Restate(?:d|ment)(?: of)?:? )?(?:" + _KIND_WORDS + r"|Assumptions?|Conditions?|Definitions?) " + _TITLE_NUM
    + r"(?: " + rules.MAIN_PAPER_RE + r")?(?:,? \(?restated(?: " + rules.MAIN_PAPER_RE + r")?\)?)?")


def _drop_restated_note(body: str) -> str:
    """Drop a heading that only says which result is restated: [Theorem 1, restated], [Theorem 1 of the
    main paper]. Any other heading may restrict the claim and stays in the comparison."""
    m = re.match(r"\[([^\[\]]*)\]\s*", body)
    return body[m.end():] if m and _RESTATED_NOTE_RE.fullmatch(title_text(m.group(1))) else body


def restatements(S, linked: set) -> dict:
    """key -> True (known restatement of a main result) or False (only looks like one)."""
    mains = [(u.kind, plain(u.body)) for k, u in S.units.items() if S.zone.get(k) == "main"]
    out = {}
    for k, u in S.units.items():
        if S.zone.get(k) == "main" or u.kind not in rules.LEAD_KINDS:
            continue
        body = _drop_restated_note(plain(u.body))
        if k in linked or any(kind == u.kind and mb == body for kind, mb in mains):
            out[k] = True
        elif any(kind == u.kind and difflib.SequenceMatcher(None, mb, body).ratio()
                 >= rules.RELOCATION_MIN_SIMILARITY for kind, mb in mains):
            out[k] = False
    return out


def active_refs(S, separate: bool) -> list:
    """[(key, doc index, position)] of every \\ref in compiled text."""
    return [(key(d["role"], t, separate), g, pos) for g, d in enumerate(S.docs)
            for pos, t in pi.iter_refs(d["active"])]


def own_proofs(S, k: str, outside_main: bool = False) -> list:
    """The full proof blocks credited to k."""
    return [p for p in S.full_spans if k in p["owners"] and not (outside_main and p["zone"] == "main")]


def _ambiguous(S, kind: str) -> bool:
    """The supplement has a result of this kind, so an unmarked printed number may be its own."""
    return any(kd == kind and zone == "supplement" for _k, kd, zone, _s in S.occurrences)


def cites_main(S, blocks: list, target: str) -> str:
    """Do these proof blocks use main-text unit `target`, by \\ref or by printed number? The answers are
    those of printed_pointer."""
    if any(target in p["deps"] for p in blocks):
        return "yes"
    u = S.units[target]
    return printed_pointer("\n\n".join(p["body"] for p in blocks), u.kind,
                           number_of(S, "main", u.label, u.kind), _ambiguous(S, u.kind))


def check_unrestated(B, A, unrestated: dict, renames: dict, separate: bool, blocked: set, replaced: set,
                     add) -> dict:
    """Validate POLISH_MAP "unrestated"; return the accepted {restatement: main key after the polish}.

    The duplicate statement goes. If it is a result, its one proof is now the one proof credited to the
    main result outside the main text; with any other proof there already, the transfer is ambiguous
    and refused. A duplicate assumption or definition has no proof to keep. Every other use of the
    copy must point to the main text in the place (proof or statement) where the copy was used."""
    ok = {}
    after = {k for k, _g, _p in active_refs(A, separate)}
    targets = list(unrestated.values())

    def final(k):
        return renames.get(k, k)
    for src, dst in unrestated.items():
        bs, bd, new = B.units.get(src), B.units.get(dst), final(dst)
        ad = A.units.get(new)
        why, review = None, []
        result = bs is not None and bs.kind in pi.rules.PROOF_TARGET_KINDS
        if src in blocked:
            why = "it has another, conflicting action in the map"
        elif bs is None or B.zone.get(src) == "main":
            why = "it is not an appendix or supplement result before the polish"
        elif not result and bs.kind not in rules.HYPOTHESIS_KINDS | {"definition"}:
            why = f"a {bs.kind} is neither a result nor a setup statement; cut it or keep it"
        elif bd is None or B.zone.get(dst) != "main" or ad is None or A.zone.get(new) != "main":
            why = f"{dst!r} is not a main-text result before and after the polish"
        elif targets.count(dst) > 1:
            why = f"two restatements are mapped to {dst!r}"
        elif not bs.kind == bd.kind == ad.kind:
            why = f"its kind is {bs.kind}, but that of {dst!r} is {bd.kind} before and {ad.kind} after the polish"
        elif src in A.units:
            why = "it still exists after the polish"
        elif src in after:
            why = "a reference to it remains"
        elif result and (src in B.uncertain or [p["owners"] for p in own_proofs(B, src)] != [[src]]):
            why = "it needs exactly one full proof of its own before the polish"
        elif result and own_proofs(B, dst, outside_main=True):
            why = (f"{dst!r} already had a proof outside the main text, so the checker cannot tell that the proof "
                   "of the restatement is the one that survives")
        elif result and [p["owners"] for p in own_proofs(A, new, outside_main=True)] != [[new]]:
            why = (f"it needs exactly one full proof outside the main text credited to {new!r} after the polish; "
                   "title it 'Proof of <Result> <number> of the main paper' and pass the compiled main .aux")
        else:
            _differs, conflict, missing = compare_statements(B, bs, bd, separate)
            same = _drop_restated_note(plain(bs.body)) == _drop_restated_note(plain(bd.body))
            if conflict:
                why = f"the hypotheses it cites ({', '.join(conflict)}) read differently in the main text"
            elif not same and not _same_up_to_pointers(B, bs, bd, separate):
                why = f"its statement differs from {dst!r}; a different form is not a duplicate"
            elif not same or missing:
                review.append("its statement points to the hypotheses differently; confirm with the "
                              "preservation review that both cite the same ones")
            if result and B.unresolved_titles:
                review.append("a proof of the original supplement could not be credited; confirm that the proof of "
                              "the restatement is the one that survives")
        for c, u in B.units.items() if why is None else ():
            if c == src or src not in uses(u, separate):
                continue
            copy = c in unrestated          # its statement was compared, its proof moved to the main result
            ck = final(unrestated[c]) if copy else final(c)
            if ck not in A.units:
                if c in replaced:           # check_folds follows the inputs of a folded consumer
                    review.append(f"{c} used it and was replaced; confirm where its replacement, or the argument "
                                  f"that now stands, meets the main-text {ad.kind}")
                continue
            said = []
            if src in u.depends_on:
                said.append(("proof", cites_main(A, own_proofs(A, ck, outside_main=copy), new)))
            if src in {key(u.source, t, separate) for t in u.refs} and not copy:
                au = A.units[ck]
                g, a, b = A.unit_span[ck]
                said.append(("statement", "yes" if new in {key(au.source, t, separate) for t in au.refs} else
                             printed_pointer(A.docs[g]["active"][a:b], ad.kind,
                                             number_of(A, "main", ad.label, ad.kind), _ambiguous(A, ad.kind))))
            for where, hit in said:
                if hit in ("no", "wrong"):
                    why = f"the {where} of {c} used it and does not now cite the main-text {ad.kind}"
                elif hit == "maybe":
                    review.append(f"the {where} of {c} used it; confirm it now cites the main-text {ad.kind} "
                                  "(write '... of the main paper')")
        ev = {"result": src, "target": new}
        if why:
            add("unrestated_invalid", "FAIL", f"{src!r} cannot be dropped as a restatement: {why}.", **ev)
            continue
        for r in review:
            add("unrestated_unverified", "REVIEW", f"{src}: {r}.", **ev)
        ok[src] = new
    return ok


# ---------------------------------------------------------------------------
# Folds
# ---------------------------------------------------------------------------

def check_folds(B, A, folds: dict, renames: dict, identity: dict, relocations: dict, separate: bool,
                protected, blocked: set, removed: set, restated: dict, add) -> set:
    """Validate POLISH_MAP "folds" {source: host}, both before-side keys; return the accepted sources.

    The source was an auxiliary result used by one full proof, its host's. A host may itself be
    folded: the chain ends at a surviving terminal host whose final proof must still use, directly,
    every input of every absorbed source. All sources with one terminal host stand or fall together,
    so a partly valid chain never hides a missing result.

    identity   accepted unrestated pairs. A host that was a dropped restatement is judged on the one
               proof block now credited to its main result outside the main text.
    protected  key -> is it a registered main result or an EXTRACT row's result
    removed    keys cut, split or replaced by the map: neither an input nor a terminal host"""
    if not folds:
        return set()
    to_after = {**renames, **identity}

    def final(k):
        return to_after.get(k, k)
    refs_b = active_refs(B, separate)
    gone_refs = {k for k, _g, _p in active_refs(A, separate)}

    def inside(g, pos, loc):
        return loc is not None and loc[0] == g and loc[1] <= pos < loc[2]

    errs: dict = {s: [] for s in folds}
    reviews: list = []
    for s, h in folds.items():
        E = errs[s]
        u = B.units.get(s)
        if s in blocked:
            E.append("it has another, conflicting action in the map")
        if u is None:
            E.append("it is not a labeled unit before the polish")
            continue
        if B.zone.get(s) == "main":
            E.append("it is a main-text result; removing a conclusion is the author's decision")
        elif u.kind not in rules.REPLACEABLE_KINDS:
            E.append(f"it is a {u.kind}; only auxiliary units may be folded")
        if protected(s):
            E.append(f"the register protects it ({protected(s)})")
        named = main_text_names(B, u) if separate else "no"
        if named == "yes":
            E.append("the main text names it by its printed number")
        elif named == "maybe":
            reviews.append((s, "the main text names a supplement result by number; confirm it is not this one"))
        if restated.get(s) is True:
            E.append("it restates a main result; use 'unrestated' or a relocation")
        elif restated.get(s) is False:
            reviews.append((s, "it reads like a main result; confirm it is a different, auxiliary claim"))
        mine = own_proofs(B, s)
        if len(mine) != 1 or mine[0]["owners"] != [s] or s in B.uncertain:
            E.append(f"it needs exactly one full proof of its own before the polish (found {len(mine)})")
        if s in A.units:
            E.append("it still exists after the polish")
        if s in gone_refs:
            E.append("a reference to it remains")
        hosts = {c for c, cu in B.units.items() if c != s and s in cu.depends_on}
        if h not in B.units:
            E.append(f"its host {h!r} is not a labeled unit before the polish")
        if hosts != {h}:
            E.append(f"it must be used by the proof of its host {h!r} alone; it is used by {sorted(hosts) or 'none'}")
        blocks = [p for p in own_proofs(B, h) if any(k == s and inside(g, pos, (p["g"], p["start"], p["end"]))
                                                     for k, g, pos in refs_b)]
        if hosts == {h} and (len(blocks) != 1 or blocks[0]["owners"] != [h]):
            E.append(f"it must be used in one proof block that belongs to {h!r} alone (found {len(blocks)})")
        allowed = [(p["g"], p["start"], p["end"]) for p in mine + blocks] + [B.unit_span.get(s)]
        for k, g, pos in refs_b:
            if k != s or any(inside(g, pos, a) for a in allowed):
                continue
            if any(inside(g, pos, (pg, a, b)) for pg, a, b in B.proof_spans):
                E.append("another proof or a sketch refers to it")
            elif any(inside(g, pos, loc) for loc in B.unit_span.values()):
                E.append("a statement refers to it")
            elif B.zone_at(g, pos) == "main":
                E.append("the main text refers to it")
            else:
                reviews.append((s, "supplement prose refers to it; confirm that nothing relies on it there"))

    # Follow each chain to its terminal host; a cycle has none.
    term: dict = {}
    for s in folds:
        seen, k = [], s
        while k in folds and k not in seen:
            seen.append(k)
            k = folds[k]
        term[s] = None if k in folds else k
        if term[s] is None:
            errs[s].append("the folds form a cycle")
    groups: dict = {}
    for s, t in term.items():
        groups.setdefault(t, []).append(s)

    accepted = set()
    for t, comp in groups.items():
        F = set(comp)
        shared: list = []
        if t is not None:
            site = final(t)
            au = A.units.get(site)
            if t in removed:
                shared.append(f"the host {t!r} is also cut, split or replaced")
            if au is None:
                shared.append(f"the host {t!r} does not survive the polish")
            else:
                held = [x for x in (site, relocations.get(site)) if x in A.units]
                blocks = [(x, p) for x in held for p in own_proofs(A, x, outside_main=t in identity)]
                if len(blocks) != 1 or blocks[0][1]["owners"] != [blocks[0][0]]:
                    shared.append(f"the host {site!r} needs exactly one full proof of its own after the polish "
                                  f"(found {len(blocks)})")
                else:
                    block = blocks[0][1]
                    have = block["deps"]
                    absorbed = [B.unit_span[x] for x in F | {t} if x in B.unit_span] + [
                        (p["g"], p["start"], p["end"]) for x in F | {t} for p in own_proofs(B, x)]
                    for s in sorted(F):
                        if s not in B.units:
                            continue
                        for x in sorted(uses(B.units[s], separate) - F):
                            if x in removed:
                                errs[s].append(f"its input {x!r} is also cut, split or replaced")
                        # A dropped assumption may have entered only through the statement ("Under Assumption 1").
                        stated = ({key(B.units[s].source, r, separate) for r in B.units[s].refs} & set(identity)) \
                            - B.units[s].depends_on
                        for x in sorted((B.units[s].depends_on | stated) - F):
                            if x in removed:
                                continue
                            if x in B.units:
                                if final(x) not in A.units:
                                    errs[s].append(f"its input {x!r} does not survive the polish")
                                    continue
                                hit = "yes" if final(x) in have else "no"
                                if hit == "no" and x in identity:       # now cited in words
                                    hit = cites_main(A, [block], final(x))
                                    if hit == "no" and x in stated and final(x) in {
                                            key(au.source, r, separate) for r in au.refs}:
                                        hit = "yes"                     # the host's own statement assumes it
                                if hit == "wrong":
                                    errs[s].append(f"the final proof of {site!r} cites its input {x!r} as a result of "
                                                   "the supplement, where it no longer exists")
                                elif hit == "no":
                                    errs[s].append(f"its input {x!r} is not used in the final proof of {site!r}")
                                elif hit == "maybe":
                                    reviews.append((s, f"confirm that the final proof of {site!r} cites {final(x)!r}"))
                            elif not any(inside(*B.label_pos[x], loc) for loc in absorbed if x in B.label_pos) \
                                    and final(x) not in have:
                                reviews.append((s, f"it used the display {x!r}, which the final proof of {site!r} "
                                                   "does not cite; confirm that the step survives"))
        bad = bool(shared) or any(errs[s] for s in F)
        for s in sorted(F):
            why = errs[s] + shared
            if bad:
                add("fold_invalid", "FAIL", f"{s!r} cannot be folded into {folds[s]!r}: "
                    + ("; ".join(dict.fromkeys(why)) if why else
                       "another fold of the same chain or host was rejected") + ".", result=s, host=folds[s])
            else:
                accepted.add(s)
                add("folded", "INFO", f"{s} absorbed by the proof of {final(t)}; it needs a fold packet in the "
                    "preservation review.", result=s, host=final(t))
    for s, msg in reviews:
        if s in accepted:
            add("fold_unverified", "REVIEW", f"{s}: {msg}.", result=s)
    return accepted


# ---------------------------------------------------------------------------
# Count, fold candidates, order
# ---------------------------------------------------------------------------

def _count(S, restated: dict) -> dict:
    out = {"main": 0, "restated": 0, "auxiliary": 0, "kinds": {}, "by_zone": {}}
    for k, kind, zone, _starred in S.occurrences:
        if kind not in pi.rules.PROOF_TARGET_KINDS:
            continue
        in_zone = out["by_zone"].setdefault(zone, {})
        in_zone[kind] = in_zone.get(kind, 0) + 1
        where = "main" if zone == "main" else "restated" if restated.get(k) is True else "auxiliary"
        out[where] += 1
        if where == "auxiliary":
            out["kinds"][kind] = out["kinds"].get(kind, 0) + 1
    return out


def report_count(B, A, restated_b: dict, restated_a: dict, add) -> None:
    """Active formal results, labeled or not. An editorial goal with evidence, never a gate."""
    a = _count(A, restated_a)
    b = _count(B, restated_b) if B is not None else None

    def show(name):
        return f"{b[name]} -> {a[name]}" if b else str(a[name])
    kinds = sorted(set(a["kinds"]) | set(b["kinds"] if b else ()))
    detail = ", ".join(f"{k} " + (f"{b['kinds'].get(k, 0)} -> " if b else "") + str(a["kinds"].get(k, 0))
                       for k in kinds)
    add("formal_result_count", "INFO", f"Formal results outside the main text: auxiliary {show('auxiliary')}"
        + (f" ({detail})" if detail else "") + f", restatements of main results {show('restated')}; main text "
        f"{show('main')}.", before=b, after=a)


def register_protection(register: Optional[Path], separate: bool, norm):
    """key -> why PROOF_ARCHITECTURE.md protects it ("" if it does not): a Main Results label, or a
    label named in the Location of an EXTRACT row. A free-text Location protects nothing here; the
    trace of stat-theory-polish Step 1 covers it."""
    if register is None:
        return lambda k: ""
    import proof_architecture_check as pac
    text = register.read_text(encoding="utf-8-sig", errors="replace")
    mains, _, _ = pac.parse_table(text, ["id", "main result", "planned role", "tex label"])
    rows, _, _ = pac.parse_table(text, ["id", "kind", "disposition", "location"])
    keep = " ".join(r.cells.get("location", "") for r in rows or []
                    if pac._cell(r.cells.get("disposition", "")).upper() == "EXTRACT")
    main = {norm(pac._cell(r.cells.get("tex label", "")), separate) for r in mains or []}

    def why(k: str) -> str:
        if k in main:
            return "a main result"
        role, label = k.split(":", 1) if separate else ("", k)
        found = re.finditer(r"(?<![\w:.-])(?:(main|supplement):)?" + re.escape(label) + r"(?![\w:-])", keep)
        return "an EXTRACT row" if any(m.group(1) in (None, role) for m in found) else ""
    return why


def fold_candidates(S, separate: bool, restated: dict, protected, unit_cost, add) -> None:
    """Auxiliary results that one proof uses and nothing else mentions: worth a keep-or-fold decision."""
    refs = active_refs(S, separate)
    out = []
    for k, u in S.units.items():
        if S.zone.get(k) == "main" or u.kind not in rules.REPLACEABLE_KINDS or k in restated or protected(k):
            continue
        hosts = {c for c, cu in S.units.items() if c != k and k in cu.depends_on}
        if not u.proved or len(hosts) != 1:
            continue
        host = next(iter(hosts))
        own = [(p["g"], p["start"], p["end"]) for p in own_proofs(S, k)] + [S.unit_span[k]]
        at = {next((i for i, p in enumerate(S.proof_spans) if p[0] == g and p[1] <= pos < p[2]), None)
              for x, g, pos in refs if x == k and not any(a[0] == g and a[1] <= pos < a[2] for a in own)}
        if len(at - {None}) != 1 or any(x == k and (S.zone_at(g, pos) == "main" and not any(
                p[0] == g and p[1] <= pos < p[2] for p in S.proof_spans)) for x, g, pos in refs) \
                or any(k in {key(cu.source, t, separate) for t in cu.refs} for c, cu in S.units.items() if c != k):
            continue
        out.append((unit_cost(u), k, host))
    if out:
        add("fold_candidate", "CANDIDATE", "Only one proof was found to use each of these; keep it with a reason, "
            "or check the remaining mentions and fold it into that proof: " + ", ".join(f"{k} (in {h}, {c:.0f} words)" for c, k, h in sorted(out)) + ".",
            results=[k for _c, k, _h in sorted(out)])


def check_order(S, separate: bool, relocations: dict, restated: dict, add) -> None:
    """In each appendix or supplement: proofs of main results first, auxiliary arguments after them."""
    home = {dst: src for src, dst in relocations.items()}

    def main_of(k):
        """The main-text result a proof owner stands for, or None."""
        if S.zone.get(k) == "main":
            return k
        src = home.get(k)
        return src if src is not None and S.zone.get(src) == "main" else None

    def place(g, pos):
        f, line = S.docs[g]["origin"](pos)
        return f"{f}:{line}"
    for g, zone in sorted({(p["g"], p["zone"]) for p in S.full_spans if p["zone"] != "main"}):
        here = sorted((p for p in S.full_spans if (p["g"], p["zone"]) == (g, zone)), key=lambda p: p["start"])
        mains = [p for p in here if any(main_of(k) for k in p["owners"])]
        if not mains:
            continue
        end = max(p["end"] for p in mains)

        def nested(pos):
            return any(p["start"] < pos < p["end"] for p in mains)
        # A known restatement of a main result is no auxiliary proof; one that only looks like it is listed.
        early = [p for p in here if p not in mains and p["start"] < end and not nested(p["start"])
                 and not any(restated.get(k) for k in p["owners"])]
        if early:
            add("technical_before_main_proofs", "REVIEW",
                f"{zone}: auxiliary proofs come before the last main proof ends ({place(g, end)}): "
                + ", ".join(f"{'/'.join(p['owners'])} at {place(g, p['start'])}" for p in early)
                + ". Put them after the main proofs, or record why the reader needs them earlier.",
                zone=zone, results=[k for p in early for k in p["owners"]])
        told = {k for p in early for k in p["owners"]}
        stmts = sorted((loc[1], k) for k, loc in S.unit_loc.items()
                       if loc[0] == g and S.zone.get(k) == zone and loc[1] < end and k not in told
                       and not restated.get(k) and k not in home and not nested(loc[1])
                       and S.units[k].kind in pi.rules.PROOF_TARGET_KINDS)
        if stmts:
            add("auxiliary_statement_early", "CANDIDATE",
                f"{zone}: auxiliary statements before the last main proof ends: " + ", ".join(k for _p, k in stmts)
                + ". Keep one there only if the reader needs it to follow the argument.",
                zone=zone, results=[k for _p, k in stmts])
        seq = [min((S.unit_loc[m], m) for m in map(main_of, p["owners"]) if m) for p in mains]
        for (loc1, m1), (loc2, m2) in zip(seq, seq[1:]):
            c2 = closure(S, m2) | closure(S, relocations.get(m2, ""))
            if loc2 < loc1 and m1 not in c2 and relocations.get(m1) not in c2 - {None}:
                add("main_proof_order", "CANDIDATE",
                    f"{zone}: the proof of {m1} comes before that of {m2}, against main-text order; swap them "
                    "unless the argument needs this order.", zone=zone, results=[m1, m2])
