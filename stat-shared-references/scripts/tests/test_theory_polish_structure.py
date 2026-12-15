"""
Stdlib unittest for the supplement-structure checks (theory_polish_structure.py): folds, dropped
restatements, textual proof titles, the formal-result count and proof order. Fixtures follow the
Codex acceptance list, threadId 01a276d7-e820-7733-8f76-74a6920b7cfd. They are structural; their
mathematics is not meant to be right.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import theory_polish_check as tpc  # noqa: E402

PRE = r"""\documentclass{article}
\usepackage{amsthm}
\newtheorem{theorem}{Theorem}
\newtheorem{lemma}{Lemma}
\newtheorem{assumption}{Assumption}
\begin{document}
"""
END = "\n\\end{document}\n"
PAD = "This sentence only keeps the original longer than the polished text. " * 12


def res(kind, label, body):
    lab = r"\label{%s}" % label if label else ""
    return "\\begin{%s}%s%s\\end{%s}\n" % (kind, lab, body, kind)


def proof(title, body):
    return "\\begin{proof}[%s]%s\\end{proof}\n" % (title, body)


def lem(label, uses="", extra=""):
    """A lemma with a titled proof that uses the given labels."""
    cites = " ".join(r"By Lemma~\ref{%s}." % x for x in uses.split())
    return res("lemma", label, f"For every $t$, $f_{{{label[-1]}}}(t)\\le 1$.") + \
        proof(r"Proof of Lemma~\ref{%s}" % label, f"A direct bound. {cites}{extra}")


def thm_proof(uses="", text="The claim follows."):
    cites = " ".join(r"By Lemma~\ref{%s}." % x for x in uses.split())
    return proof(r"Proof of Theorem~\ref{thm:T}", f"{cites} {text}")


THM = res("theorem", "thm:T", r"For every $n$, \[ \|\hat\theta-\theta\|\le C_n. \]")
APP = "All proofs are in the Appendix.\n\\appendix\n\\section{Proofs}\\label{app:p}\n"


THM_U = res("theorem", "thm:U", "A second result, $u\\le v$.")


def doc(*app, main=THM + THM_U, pad=""):
    return PRE + "\\section{Theory}\n" + main + APP + "".join(app) + pad + END


def run(before, after, pmap=None, bs=None, as_=None, aux=None, saux=None, baux=None, bsaux=None, register=None,
        lock=None, files=None, mode=None):
    with tempfile.TemporaryDirectory() as d:
        r = Path(d)

        def put(name, text):
            if text is None:
                return None
            (r / name).parent.mkdir(parents=True, exist_ok=True)
            (r / name).write_text(text, encoding="utf-8")
            return r / name
        for n, t in (files or {}).items():
            put(n, t)
        f, _ = tpc.run_check(
            put("b/main.tex", before), put("a/main.tex", after), put("b/supp.tex", bs), put("a/supp.tex", as_), mode,
            put("POLISH_MAP.json", json.dumps(pmap) if pmap is not None else None),
            put("PROOF_ARCHITECTURE.md", register), put("lock.md", lock), put("a/main.aux", aux),
            put("a/supp.aux", saux), put("b/main.aux", baux), put("b/supp.aux", bsaux))
        return f


def ids(f, status=None):
    return [x.id for x in f if status is None or x.status == status]


def only(f, fid):
    return [x for x in f if x.id == fid]


def missing(f):
    return {x.evidence["result"] for x in only(f, "result_missing")}


def text_of(f, fid):
    return " | ".join(x.message for x in only(f, fid))


class FoldTest(unittest.TestCase):
    """X and Y stay; D -> L -> T are single-use. The host proof must keep every outside input."""
    XY = lem("lem:X") + lem("lem:Y") + \
        proof(r"Proof of Theorem~\ref{thm:U}", r"By Lemma~\ref{lem:X} and Lemma~\ref{lem:Y}.")

    def one(self, after_proof, before=None, pmap=None, extra_after="", **kw):
        b = before or doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD)
        return run(b, doc(after_proof, self.XY, extra_after), pmap or {"folds": {"lem:L": "thm:T"}}, **kw)

    def rejected(self, f, *sources):
        self.assertIn("fold_invalid", ids(f, "FAIL"), [x.message for x in f])
        self.assertEqual({x.evidence["result"] for x in only(f, "fold_invalid")}, set(sources))
        gone = missing(f)
        for s in sources:
            self.assertIn(s, gone, "a rejected fold must not hide the missing result")

    def test_single_use_lemma_folds(self):
        f = self.one(thm_proof("lem:Y", "First, $f_L\\le1$. The claim follows."))
        self.assertEqual(ids(f, "FAIL"), [])
        self.assertEqual([x.evidence["result"] for x in only(f, "folded")], ["lem:L"])
        self.assertNotIn("dependency_closure_lost", ids(f))
        self.assertIn("auxiliary 3 -> 2", text_of(f, "formal_result_count").replace("main text", ""))

    def test_without_the_map_it_is_missing(self):
        f = run(doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD), doc(thm_proof("lem:Y"), self.XY))
        self.assertEqual(missing(f), {"lem:L"})

    def test_lost_input_rejects(self):
        self.rejected(self.one(thm_proof("", "The claim follows.")), "lem:L")

    def test_input_reached_only_through_another_result_is_not_enough(self):
        xy = self.XY.replace("A direct bound. ", r"By Lemma~\ref{lem:Y}. ", 1)     # X now uses Y
        b = doc(thm_proof("lem:L lem:X"), lem("lem:L", "lem:Y"), xy, pad=PAD)
        f = run(b, doc(thm_proof("lem:X"), xy), {"folds": {"lem:L": "thm:T"}})
        self.rejected(f, "lem:L")

    def test_second_consumer_rejects(self):
        b = doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, lem("lem:Z", "lem:L"), pad=PAD)
        f = self.one(thm_proof("lem:Y"), before=b, extra_after=lem("lem:Z", "lem:Y"))
        self.rejected(f, "lem:L")

    def test_use_outside_the_host_proof_rejects(self):
        for where in (
                doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD,
                    main=THM.replace("For every $n$,", r"For every $n$ as in Lemma~\ref{lem:L},") + THM_U),
                doc(thm_proof("lem:L"), proof(r"Proof sketch of Theorem~\ref{thm:U}", r"See Lemma~\ref{lem:L}."),
                    lem("lem:L", "lem:Y"), self.XY, pad=PAD),
                doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD,
                    main=THM + THM_U + "Lemma~\\ref{lem:L} is of interest.\n")):
            self.rejected(self.one(thm_proof("lem:Y"), before=where), "lem:L")

    def test_only_a_statement_sketch_or_inactive_use_rejects(self):
        for p in (proof(r"Proof sketch of Theorem~\ref{thm:T}", r"By Lemma~\ref{lem:L}.") + thm_proof(),
                  thm_proof("", r"\iffalse By Lemma~\ref{lem:L}. \fi The claim follows.")):
            f = self.one(thm_proof("lem:Y"), before=doc(p, lem("lem:L", "lem:Y"), self.XY, pad=PAD))
            self.rejected(f, "lem:L")

    def test_host_without_a_full_proof_rejects(self):
        for p in (proof(r"Proof of Theorem~\ref{thm:T}", "  "),
                  proof(r"Proof sketch of Theorem~\ref{thm:T}", r"By Lemma~\ref{lem:Y}.")):
            self.rejected(self.one(p), "lem:L")

    def test_source_without_a_full_proof_rejects(self):
        stmt = res("lemma", "lem:L", "For every $t$, $f_L(t)\\le 1$.")
        for p in ("", proof(r"Proof sketch of Lemma~\ref{lem:L}", "Clear."), proof(r"Proof of Lemma~\ref{lem:L}", " ")):
            b = doc(thm_proof("lem:L"), stmt + p, self.XY, pad=PAD)
            self.rejected(self.one(thm_proof("lem:Y"), before=b), "lem:L")

    def test_input_with_another_action_rejects(self):
        b = doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), lem("lem:Y"), pad=PAD)
        f = run(b, doc(thm_proof("", "By Hoeffding's inequality the claim follows.")),
                {"folds": {"lem:L": "thm:T"},
                 "replacements": {"lem:Y": {"by": "schema", "target": "Hoeffding", "package_obligation": "P.md#O1"}}},
                files={"P.md": "## Obligation Ledger\n- O1 [a] — CLOSED-LOCAL.\n\n## Proof\nText.\n"})
        self.rejected(f, "lem:L")

    def test_one_action_per_source(self):
        for other in ({"renames": {"lem:L": "lem:L2"}}, {"cuts": {"lem:L": "x"}}, {"splits": {"lem:L": ["lem:L3"]}},
                      {"replacements": {"lem:L": {"by": "label", "target": "lem:Y"}}}):
            f = self.one(thm_proof("lem:Y"), pmap={"folds": {"lem:L": "thm:T"}, **other})
            self.assertIn("map_malformed", ids(f, "FAIL"))
            self.assertIn("lem:L", missing(f) | {"lem:L" if only(f, "fold_invalid") else ""})
            self.assertEqual(only(f, "folded"), [])

    def test_protected_and_restating_sources_reject(self):
        reg = ("| ID | Main result | Planned role | TeX label |\n|---|---|---|---|\n| MR-1 | a | headline | lem:L |\n")
        self.rejected(self.one(thm_proof("lem:Y"), register=reg), "lem:L")
        twin = res("lemma", "lem:M", "For every $t$, $f_{L}(t)\\le 1$.")
        f = run(doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD, main=THM + THM_U + twin),
                doc(thm_proof("lem:Y"), self.XY, main=THM + THM_U + twin), {"folds": {"lem:L": "thm:T"}})
        self.rejected(f, "lem:L")

    def test_main_text_names_the_lemma_by_number(self):
        old = supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), lem("lem:d"))
        new = supp(proof(TITLE, "First, $f_d\\le1$. The claim follows."))
        m = MAIN.replace("All proofs", "Lemma~S.1 of the Supplement supplies the bound. All proofs")
        pmap = {"folds": {"supplement:lem:d": "main:thm:T"}}
        num = "\\newlabel{lem:d}{{%s}{1}}\n"
        f = run(m, m, pmap, bs=old, as_=new, aux=AUX, baux=AUX, bsaux=num % "S.1")
        self.rejected_key(f, "supplement:lem:d", "printed number")
        f = run(m, m, pmap, bs=old, as_=new, aux=AUX, baux=AUX, bsaux=num % "S.2")
        self.assertEqual(ids(f, "FAIL") + only(f, "fold_unverified"), [])
        self.assertIn("names a supplement result", text_of(run(m, m, pmap, bs=old, as_=new, aux=AUX, baux=AUX),
                                                           "fold_unverified"))

    def test_printed_number_with_weak_evidence(self):
        old = supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), lem("lem:d"))
        new = supp(proof(TITLE, "First, $f_d\\le1$. The claim follows."))
        pmap = {"folds": {"supplement:lem:d": "main:thm:T"}}

        def go(prose, num, aux=AUX, extra=""):
            m = MAIN.replace("All proofs", extra + prose + " All proofs")
            return run(m, m, pmap, bs=old, as_=new, aux=aux, baux=aux, bsaux=num)
        num = "\\newlabel{lem:d}{{%s}{1}}\n"
        f = go("Lemma S.1 gives the bound.", num % "S.1" + num % "S.2")          # contradictory numbers: no verdict
        self.assertEqual(only(f, "fold_invalid"), [])
        self.assertIn("fold_unverified", ids(f))
        own, aux = res("lemma", "lem:m", "A main lemma, $m\\le 1$."), AUX + "\\newlabel{lem:m}{{1}{1}}\n"
        for prose in ("Lemma 1 of the main paper is proved in the Supplement.", "Lemma 1 is proved in the Supplement."):
            f = go(prose, num % "1", aux, own)
            self.assertEqual(only(f, "fold_invalid") + only(f, "fold_unverified"), [], prose)
        f = go("We give the proof of Lemma 1 in the Supplement.", num % "1", aux, own)
        self.assertEqual(only(f, "fold_invalid"), [])
        self.assertIn("fold_unverified", ids(f))
        self.rejected_key(go("We use Lemma 1 of the Supplement.", num % "1", aux, own), "supplement:lem:d", "printed number")

    def rejected_key(self, f, source, why):
        self.assertIn(why, text_of(f, "fold_invalid"))
        self.assertIn(source, missing(f))

    def test_theorem_is_not_folded(self):
        extra = res("theorem", "thm:A", "An auxiliary theorem, $a\\le 1$.") + proof(r"Proof of Theorem~\ref{thm:A}", "Direct.")
        b = doc(proof(r"Proof of Theorem~\ref{thm:T}", r"By Theorem~\ref{thm:A}."), extra, self.XY, pad=PAD)
        f = run(b, doc(thm_proof(), self.XY), {"folds": {"thm:A": "thm:T"}})
        self.assertIn("only auxiliary units", text_of(f, "fold_invalid"))
        self.assertEqual(missing(f), {"thm:A"})

    def test_main_text_range_that_may_cover_the_lemma(self):
        m = MAIN.replace("All proofs", "Lemmas S.1--S.3 of the Supplement supply the bounds. All proofs")
        f = run(m, m, {"folds": {"supplement:lem:d": "main:thm:T"}},
                bs=supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), lem("lem:d")), as_=supp(proof(TITLE, "The claim follows.")),
                aux=AUX, baux=AUX, bsaux="\\newlabel{lem:d}{{S.2}{1}}\n")
        self.assertIn("names a supplement result", text_of(f, "fold_unverified"))

    def test_extract_row_cannot_be_folded(self):
        for loc, hit in (("lem:L", True), ("see lem:L, Section S.2", True), ("lem:L2", False)):
            reg = ("| ID | Kind | Recalled claim | Sources | Consumers | Disposition | Lock site | Reason | Location |\n"
                   "|---|---|---|---|---|---|---|---|---|\n"
                   f"| SI-1 | shared-intermediate | x | p | Thm 1 | EXTRACT | | | {loc} |\n")
            f = self.one(thm_proof("lem:Y"), register=reg)
            self.assertEqual("EXTRACT row" in text_of(f, "fold_invalid"), hit, loc)
            self.assertEqual("lem:L" in missing(f), hit, loc)

    def test_extract_rows_for_the_same_label_in_both_documents(self):
        rows = [f"| SI-{i} | shared-intermediate | x | p | Thm 1 | EXTRACT | | | {x}:lem:d |\n"
                for i, x in enumerate(("main", "supplement"))]
        head = ("| ID | Kind | Recalled claim | Sources | Consumers | Disposition | Lock site | Reason | Location |\n"
                "|---|---|---|---|---|---|---|---|---|\n")
        old, new = supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), lem("lem:d")), supp(proof(TITLE, "The claim follows."))
        for body, hit in ((rows[0] + rows[1], True), (rows[1] + rows[0], True), (rows[0], False)):
            f = run(MAIN, MAIN, {"folds": {"supplement:lem:d": "main:thm:T"}}, bs=old, as_=new, aux=AUX, baux=AUX,
                    register=head + body)
            self.assertEqual("EXTRACT row" in text_of(f, "fold_invalid"), hit, body)

    def test_each_reason_is_named(self):
        """Each condition is reported by itself, not only through a neighbouring one."""
        both = doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD)
        L = lem("lem:L", "lem:Y")
        m = {"folds": {"lem:L": "thm:T"}}
        for why, before, after, pmap in (
                ("still exists", both, doc(thm_proof("lem:Y"), self.XY, L), m),
                ("a reference to it remains", both, doc(thm_proof("lem:Y lem:L"), self.XY), m),
                ("main-text result", doc(thm_proof("lem:L"), self.XY, pad=PAD, main=THM + THM_U + L),
                 doc(thm_proof("lem:Y"), self.XY), m),
                ("a statement refers", doc(thm_proof("lem:L"), L, self.XY, pad=PAD, main=THM.replace(
                    "For every $n$,", r"For every $n$ as in Lemma~\ref{lem:L},") + THM_U),
                 doc(thm_proof("lem:Y"), self.XY), m),
                ("the main text refers", doc(thm_proof("lem:L"), L, self.XY, pad=PAD, main=THM + THM_U
                                             + "Lemma~\\ref{lem:L} is of interest.\n"),
                 doc(thm_proof("lem:Y"), self.XY), m),
                ("a sketch refers", doc(thm_proof("lem:L"), proof("Proof sketch", r"See Lemma~\ref{lem:L}."), L,
                                        self.XY, pad=PAD), doc(thm_proof("lem:Y"), self.XY), m),
                ("used in one proof block", doc(thm_proof("lem:L"), thm_proof("lem:L"), L, self.XY, pad=PAD),
                 doc(thm_proof("lem:Y"), self.XY), m),
                ("host 'lem:Q' is not", both, doc(thm_proof("lem:Y"), self.XY), {"folds": {"lem:L": "lem:Q"}}),
                ("does not survive", both, doc(thm_proof(), self.XY.replace("lem:Y", "lem:Y9")), m),
                ("host 'thm:T' does not survive", both, doc(self.XY, main=THM_U), m),
                ("input 'lem:Y' is also cut", both, doc(thm_proof("lem:Y"), self.XY),
                 {**m, "replacements": {"lem:Y": {"by": "label", "target": "lem:X"}}}),
                ("host 'thm:T' is also cut, split", both, doc(thm_proof("lem:Y"), self.XY, res(
                    "theorem", "thm:T2", "Second half.")), {**m, "splits": {"thm:T": ["thm:T2"]}})):
            f = run(before, after, pmap)
            self.assertIn(why, text_of(f, "fold_invalid"), [x.message for x in f])
            self.assertEqual(only(f, "folded"), [])

    def test_uncertain_uses_are_reviewed(self):
        b = doc(thm_proof("lem:L"), "The next bound is simple.\n", lem("lem:L", "lem:Y"),
                "Lemma~\\ref{lem:L} is sharp.\n", self.XY, pad=PAD)
        self.assertIn("prose refers", text_of(self.one(thm_proof("lem:Y"), before=b), "fold_unverified"))
        twin = res("lemma", "lem:M", "For every $t$, $f_{L}(t)\\le 2$.")
        f = run(doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD, main=THM + THM_U + twin),
                doc(thm_proof("lem:Y"), self.XY, main=THM + THM_U + twin), {"folds": {"lem:L": "thm:T"}})
        self.assertIn("reads like a main result", text_of(f, "fold_unverified"))

    def test_renamed_host_and_input(self):
        after = doc(thm_proof("lem:Y").replace("thm:T", "thm:T2").replace("lem:Y", "lem:Y2"),
                    self.XY.replace("lem:Y", "lem:Y2"), main=THM.replace("thm:T", "thm:T2") + THM_U)
        f = run(doc(thm_proof("lem:L"), lem("lem:L", "lem:Y"), self.XY, pad=PAD), after,
                {"folds": {"lem:L": "thm:T"}, "renames": {"thm:T": "thm:T2", "lem:Y": "lem:Y2"}})
        self.assertEqual(ids(f, "FAIL"), [])

    def test_cited_display_that_disappears_is_reviewed(self):
        eq = r"\begin{equation}\label{eq:k}k\le 1\end{equation}"
        xy = self.XY.replace("A direct bound. ", "A direct bound. " + eq, 1)
        b = doc(thm_proof("lem:L"), lem("lem:L", "lem:Y", r" By \eqref{eq:k}."), xy, pad=PAD)
        f = run(b, doc(thm_proof("lem:Y"), xy), {"folds": {"lem:L": "thm:T"}})
        self.assertEqual(ids(f, "FAIL"), [])
        self.assertIn("eq:k", text_of(f, "fold_unverified"))
        own = doc(thm_proof("lem:L"), lem("lem:L", "lem:Y", eq + r" By \eqref{eq:k}."), self.XY, pad=PAD)
        self.assertEqual(only(self.one(thm_proof("lem:Y"), before=own), "fold_unverified"), [])

    def chain(self, after_proof, d="lem:X", more="", after_more="", order=None, l_uses="lem:D lem:Y"):
        b = doc(thm_proof("lem:L"), lem("lem:L", l_uses), lem("lem:D", d), self.XY, more, pad=PAD * 2)
        folds = {"lem:D": "lem:L", "lem:L": "thm:T"}
        return run(b, doc(after_proof, self.XY, after_more),
                   {"folds": {k: folds[k] for k in (order or folds)}})

    def test_chain_accepted_in_either_order(self):
        for order in (["lem:D", "lem:L"], ["lem:L", "lem:D"]):
            f = self.chain(thm_proof("lem:X lem:Y"), order=order)
            self.assertEqual(ids(f, "FAIL"), [], order)
            self.assertEqual(len(only(f, "folded")), 2)

    def test_chain_is_all_or_nothing(self):
        both = ("lem:D", "lem:L")
        for order in (both, both[::-1]):
            # L's own input Y is lost though D's survives; then the reverse
            self.rejected(self.chain(thm_proof("lem:X"), order=order), *both)
            self.rejected(self.chain(thm_proof("lem:Y"), order=order), *both)
            # D has a second consumer, L is locally fine
            self.rejected(self.chain(thm_proof("lem:X lem:Y"), more=lem("lem:Z", "lem:D"),
                                     after_more=lem("lem:Z", "lem:X"), order=order), *both)
            # L is used twice, D is locally fine
            self.rejected(self.chain(thm_proof("lem:X lem:Y"), more=lem("lem:Z", "lem:L"),
                                     after_more=lem("lem:Z", "lem:X"), order=order), *both)

    def test_cycle_rejected(self):
        b = doc(thm_proof("lem:X"), lem("lem:L", "lem:D"), lem("lem:D", "lem:L"), self.XY, pad=PAD)
        f = run(b, doc(thm_proof("lem:X"), self.XY), {"folds": {"lem:D": "lem:L", "lem:L": "lem:D"}})
        self.rejected(f, "lem:D", "lem:L")

    def test_draft_map_takes_no_folds(self):
        f = run(None, doc(thm_proof("lem:Y"), self.XY), {"folds": {"lem:L": "thm:T"}})
        self.assertIn("map_malformed", ids(f, "FAIL"))


ASS = res("assumption", "ass:a", "The noise is sub-Gaussian.")
CLAIM = r"Under Assumption~\ref{ass:a}, \[ \|\hat\theta-\theta\|\le C_n. \]"
MAIN = PRE + "\\section{Theory}\\label{s:t}\n" + ASS + res("theorem", "thm:T", CLAIM) + \
    "All proofs are in the Supplementary Material.\n" + END
AUX = "\\newlabel{ass:a}{{1}{1}}\n\\newlabel{thm:T}{{1}{1}}\n"
TITLE = "Proof of Theorem~1 of the main paper"


def supp(*parts):
    return PRE + "\\section{Proofs}\\label{s:p}\n" + "".join(parts) + END


class TextualTitleTest(unittest.TestCase):
    LEMD = lem("lem:d")

    def draft(self, title, *parts, aux=AUX, saux=None, body=r"By Lemma~\ref{lem:d}.", main=MAIN):
        return run(None, main, as_=supp(proof(title, body), self.LEMD, *parts), aux=aux, saux=saux)

    def unsettled(self, f, word=""):
        self.assertIn("proof_title_unresolved", ids(f, "REVIEW"), [x.message for x in f])
        self.assertIn(word, text_of(f, "proof_title_unresolved"))

    def test_credited_to_the_main_result(self):
        for title in (TITLE, "Proof of Theorem 1", "Proof of Theorem 1 of the main text.",
                      "Proof of theorem 1 of the main paper", r"\textbf{Proof of Theorem~1 of the paper}"):
            f = self.draft(title)
            self.assertEqual(ids(f, "FAIL") + ids(f, "REVIEW"), [], title)

    def test_no_aux_or_stale_aux_is_unsettled(self):
        self.unsettled(self.draft(TITLE, aux=None), "aux")
        self.unsettled(self.draft("Proof of Theorem 1", aux=None), "aux")
        self.unsettled(self.draft(TITLE, aux="\\newlabel{ass:a}{{1}{1}}\n"), "aux")          # result not in it
        self.unsettled(self.draft(TITLE, aux=AUX + "\\newlabel{thm:old}{{2}{1}}\n"), "aux")   # removed result
        two = MAIN.replace("All proofs", res("theorem", "thm:V", "Another, $v\\le 1$.") + "All proofs")
        self.unsettled(self.draft(TITLE, main=two, aux="\\newlabel{thm:T}{{2}{1}}\n\\newlabel{thm:V}{{1}{1}}\n"), "aux")

    def test_wrong_kind_or_number_or_loose_title(self):
        self.unsettled(self.draft("Proof of Theorem 7 of the main paper"), "no theorem is printed")
        self.unsettled(self.draft("Proof of Lemma 1 of the main paper"), "no lemma is printed")
        self.unsettled(self.draft("Proof of Theorem 1 of the main paper, upper bound"), "exactly")

    def test_local_number_clash(self):
        own = res("theorem", "thm:S", "A local result, $s\\le 1$.") + proof(r"Proof of Theorem~\ref{thm:S}", "Direct.")
        self.unsettled(self.draft("Proof of Theorem 1", own), "supplement")
        self.unsettled(self.draft("Proof of Theorem 1", own, saux="\\newlabel{thm:S}{{1}{1}}\\newlabel{lem:d}{{1}{1}}\n"), "both documents")
        for title, saux in ((TITLE, None), ("Proof of Theorem 1", "\\newlabel{thm:S}{{S.1}{1}}\\newlabel{lem:d}{{S.1}{1}}\n")):
            self.assertNotIn("proof_title_unresolved", ids(self.draft(title, own, saux=saux)))

    def test_sketch_empty_or_inactive_is_no_proof(self):
        for title, body in ((TITLE, "  "), ("Proof sketch of Theorem 1 of the main paper", r"By Lemma~\ref{lem:d}."),
                            (TITLE, r"\iffalse By Lemma~\ref{lem:d}. \fi")):
            f = run(MAIN, MAIN, bs=supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), self.LEMD, PAD),
                    as_=supp(proof(title, body), self.LEMD), aux=AUX, baux=AUX)
            self.assertIn("proof_lost", ids(f, "FAIL"), title + body)

    def test_nearby_unproved_local_lemma_gets_no_credit(self):
        local = res("lemma", "lem:local", "A local claim, $c\\le 1$.")
        for title, aux in ((TITLE, AUX), (TITLE, None), ("Proof of Theorem 1", None)):
            with tempfile.TemporaryDirectory() as d:
                r = Path(d)
                (r / "m.tex").write_text(MAIN, encoding="utf-8")
                (r / "s.tex").write_text(supp(local, proof(title, r"By Lemma~\ref{lem:d}."), self.LEMD),
                                         encoding="utf-8")
                (r / "m.aux").write_text(aux or "", encoding="utf-8")
                S = tpc.index_side(r / "m.tex", r / "s.tex", "separate-self-contained", r / "m.aux" if aux else None)
            self.assertFalse(S.units["supplement:lem:local"].proved)
            self.assertEqual(S.units["main:thm:T"].proved, aux is not None)

    def test_same_label_in_both_documents(self):
        both = MAIN.replace("All proofs", res("lemma", "lem:d", "A main lemma, $m\\le 1$.") + "All proofs")
        aux = AUX + "\\newlabel{lem:d}{{1}{1}}\n"
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            (r / "m.tex").write_text(both, encoding="utf-8")
            (r / "s.tex").write_text(supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), self.LEMD), encoding="utf-8")
            (r / "m.aux").write_text(aux, encoding="utf-8")
            S = tpc.index_side(r / "m.tex", r / "s.tex", "separate-self-contained", r / "m.aux")
        self.assertEqual(S.units["main:thm:T"].depends_on, {"supplement:lem:d"})

    def side(self, supplement, main=MAIN, aux=AUX, saux=None, touch=None):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            for n, x in (("m.tex", main), ("s.tex", supplement), ("m.aux", aux), ("s.aux", saux)):
                if x is not None:
                    (r / n).write_text(x, encoding="utf-8")
            if touch:
                t = (r / touch).stat().st_mtime + 60
                os.utime(r / touch, (t, t))
            return tpc.index_side(r / "m.tex", r / "s.tex", "separate-self-contained", r / "m.aux" if aux else None,
                                  r / "s.aux" if saux else None)

    def test_local_number_needs_the_supplement_aux(self):
        """A local number is credited to the local result printed with it, and to nothing otherwise."""
        own = res("lemma", "lem:d", "A bound, $d\\le 1$.") + proof("Proof of Lemma S.1", "Direct.")
        num = "\\newlabel{lem:d}{{S.1}{1}}\n"
        S = self.side(supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), own), saux=num)
        self.assertTrue(S.units["supplement:lem:d"].proved)
        self.assertEqual(S.unresolved_titles, [])
        for title, saux in (("Proof of Lemma S.1", None), ("Proof of Lemma S.9", num), ("Proof of Theorem 99", num),
                            ("Proof of Theorem S.1", num), ("Proof of Proposition 2", num),
                            ("Proof of THEOREM 99", num), ("Proof of theorem 7 of the main paper", num)):
            S = self.side(supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), own.replace("Proof of Lemma S.1", title)),
                          saux=saux)
            self.assertFalse(S.units["supplement:lem:d"].proved, title)
            self.assertEqual(len(S.unresolved_titles), 1, title)

    def test_printed_owner_followed_by_an_incidental_ref(self):
        own = res("lemma", "lem:d", "A bound.") + proof(r"Proof of Theorem 1 of the main paper using Lemma~\ref{lem:d}", "Done.")
        S = self.side(supp(own))
        self.assertFalse(S.units["supplement:lem:d"].proved or S.units["main:thm:T"].proved)
        self.assertEqual(len(S.unresolved_titles), 1)
        S = self.side(supp(own.replace("Proof of Theorem 1 of the main paper using Lemma~\\ref{lem:d}",
                                       "Proof of Lemma~\\ref{lem:d}, as in Theorem 1")))
        self.assertTrue(S.units["supplement:lem:d"].proved)

    def test_same_lettered_number_in_both_documents(self):
        own = res("theorem", "thm:S", "Another claim.") + proof("Proof of Theorem A.1", "Done.")
        S = self.side(supp(own), aux=AUX.replace("thm:T}{{1}", "thm:T}{{A.1}"), saux="\\newlabel{thm:S}{{A.1}{1}}\n")
        self.assertFalse(S.units["supplement:thm:S"].proved or S.units["main:thm:T"].proved)

    def test_lowercase_title_does_not_prove_a_neighbour(self):
        S = self.side(supp(res("lemma", "lem:d", "A claim."), proof("Proof of theorem 1 of the main paper", "Done.")))
        self.assertTrue(S.units["main:thm:T"].proved)
        self.assertFalse(S.units["supplement:lem:d"].proved)

    def test_capitalized_qualifier(self):
        num = "\\newlabel{%s}{{1}{1}}\n"
        title = "Proof of %s 1 of the Main Paper"
        S = self.side(supp(res("lemma", "lem:d", "A claim."), proof(title % "Lemma", "Done.")), saux=num % "lem:d")
        self.assertFalse(S.units["supplement:lem:d"].proved)
        self.assertEqual(len(S.unresolved_titles), 1)
        S = self.side(supp(res("theorem", "thm:S", "A claim."), proof(title % "Theorem", "Done.")), saux=num % "thm:S")
        self.assertTrue(S.units["main:thm:T"].proved)
        self.assertFalse(S.units["supplement:thm:S"].proved)

    def test_numbers_that_cannot_be_trusted(self):
        s = supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), self.LEMD)
        credited = lambda **kw: self.side(s, **kw).units["main:thm:T"].proved  # noqa: E731
        self.assertTrue(credited())
        first = res("theorem", "", "First, $a\\le 1$.")
        self.assertFalse(credited(main=MAIN.replace(ASS, ASS + first)))             # it may have shifted T to 2
        self.assertTrue(credited(main=MAIN.replace(ASS, ASS + first.replace("{theorem}", "{theorem*}"))))
        self.assertFalse(credited(touch="m.tex"))                                   # source newer than its .aux
        self.assertTrue(credited(touch="m.aux"))
        self.assertFalse(credited(aux="\\newlabel{thm:T}{{2}{1}}\n" + AUX))         # two numbers for one label
        self.assertTrue(credited(aux="\\newlabel{thm:T}{{1}{1}}\n" + AUX))

    def test_unsettled_baseline_is_reported(self):
        s = supp(proof(TITLE, r"By Lemma~\ref{lem:d}."), self.LEMD)
        f = run(MAIN, MAIN, bs=s, as_=s, aux=AUX)
        self.assertIn("baseline_proof_uncertain", ids(f, "REVIEW"))
        self.assertNotIn("baseline_proof_uncertain", ids(run(MAIN, MAIN, bs=s, as_=s, aux=AUX, baux=AUX)))


class UnrestatedTest(unittest.TestCase):
    MAP = {"unrestated": {"supplement:thm:S": "main:thm:T", "supplement:ass:a": "main:ass:a"}}
    LEMD = lem("lem:d")
    OLD_PROOF = proof(r"Proof of Theorem~\ref{thm:S}", r"By Lemma~\ref{lem:d}.")
    NEW_PROOF = proof(TITLE, r"By Lemma~\ref{lem:d}.")

    def go(self, stmt=CLAIM, ass=ASS, after=None, pmap=None, extra="", extra_after="", before_main=MAIN, main=MAIN, **kw):
        if not ass:
            pmap = pmap or {"unrestated": {"supplement:thm:S": "main:thm:T"}}
        kw.setdefault("aux", AUX)
        return run(before_main, main, pmap or self.MAP,
                   bs=supp(ass, res("theorem", "thm:S", stmt), self.OLD_PROOF, self.LEMD, extra),
                   as_=after or supp(self.NEW_PROOF, self.LEMD, extra_after), **kw)

    def rejected(self, f, word):
        self.assertIn(word, text_of(f, "unrestated_invalid"), [x.message for x in f])
        self.assertIn("supplement:thm:S", missing(f))

    def test_exact_restatement_goes(self):
        for stmt in (CLAIM, "[Theorem 1, restated]" + CLAIM):
            f = self.go(stmt)
            self.assertEqual(ids(f, "FAIL") + ids(f, "REVIEW"), [], stmt)
        self.assertIn("restatements of main results 1 -> 0", text_of(f, "formal_result_count"))

    def test_heading_that_restricts_the_claim_is_not_dropped(self):
        for note in ("Theorem 1 under an extra moment assumption", r"Theorem 1 for fixed \(n\) only", "Restated rate"):
            self.rejected(self.go(f"[{note}]" + CLAIM), "differs")

    def test_kind_changed_in_the_main_text(self):
        f = self.go(main=MAIN.replace("{theorem}\\label{thm:T}", "{lemma}\\label{thm:T}").replace(
            CLAIM + "\\end{theorem}", CLAIM + "\\end{lemma}"),
            after=supp(proof(TITLE.replace("Theorem", "Lemma"), r"By Lemma~\ref{lem:d}."), self.LEMD))
        self.rejected(f, "its kind is theorem")

    def test_another_supplement_proof_does_not_hide_the_loss(self):
        f = self.go(extra=self.NEW_PROOF, baux=AUX)
        self.rejected(f, "already had a proof outside")
        f = self.go(extra=self.NEW_PROOF)                   # the same, but the baseline title is unsettled
        self.assertIn("could not be credited", text_of(f, "unrestated_unverified"))

    def test_copy_without_its_own_proof(self):
        with_sketch = self.OLD_PROOF.replace("Proof of", "Proof sketch of")
        f = run(MAIN, MAIN, self.MAP, bs=supp(ASS, res("theorem", "thm:S", CLAIM), with_sketch, self.LEMD),
                as_=supp(self.NEW_PROOF, self.LEMD), aux=AUX)
        self.rejected(f, "one full proof of its own")

    def test_use_is_checked_where_it_was(self):
        """Inactive, statement-only and negated mentions do not stand in for the proof's use."""
        only_ass = {"unrestated": {"supplement:ass:a": "main:ass:a"}}

        def go(text, stmt=""):
            def e(x):
                return lem("lem:e", extra=x).replace("For every $t$,", "For every $t$" + stmt + ",")
            s1 = supp(ASS, proof(TITLE, r"By Lemma~\ref{lem:e}."), e(r" By Assumption~\ref{ass:a}."))
            return run(MAIN, MAIN, only_ass, bs=s1, as_=supp(proof(TITLE, r"By Lemma~\ref{lem:e}."), e(text)),
                       aux=AUX, baux=AUX)
        for text, stmt in (("", r"\iffalse Assumption 1\fi"), ("", " as in Assumption 1 of the main paper"),
                           (r" \iffalse By Assumption 1.\fi", ""), (" By Assumption 2 of the main paper.", "")):
            self.assertIn("does not now cite", text_of(go(text, stmt), "unrestated_invalid"), text + stmt)
        f = go(" Assumption 1 is not needed.")
        self.assertIn("confirm it now cites", text_of(f, "unrestated_unverified"))
        for text in (" By Assumptions 1--3 of the main paper.", " By Assumptions 0--3 of the main paper.", " By Assumptions 1 to 3."):
            self.assertIn("unrestated_unverified", ids(go(text)), text)
        self.assertIn("unrestated_invalid", ids(go(" By Assumption 1 of the Supplement.")))
        for text in (" By assumption 1 of the main paper.", r" By Assumption\,1 of the main paper.", " By Assumptions~1 and 2 of the main paper.", " By Assumption 1."):
            f = go(text)
            self.assertEqual(only(f, "unrestated_invalid") + only(f, "unrestated_unverified"), [], text)

    def test_use_in_a_statement_is_checked_in_the_statement(self):
        def go(hyp, text=""):
            def e(h, x=""):
                return lem("lem:e", extra=x).replace("For every $t$,", h + "for every $t$,")
            old = supp(ASS, proof(TITLE, r"By Lemma~\ref{lem:e}."), e(r"Under Assumption~\ref{ass:a}, "))
            return run(MAIN, MAIN, {"unrestated": {"supplement:ass:a": "main:ass:a"}}, bs=old,
                       as_=supp(proof(TITLE, r"By Lemma~\ref{lem:e}."), e(hyp, text)), aux=AUX, baux=AUX)
        f = go("Under Assumption 1 of the main paper, ")
        self.assertEqual(only(f, "unrestated_invalid") + only(f, "unrestated_unverified"), [])
        self.assertIn("the statement of supplement:lem:e", text_of(go("", " By Assumption 1 of the main paper."),
                                                                  "unrestated_invalid"))

    def test_linked_appendix_points_by_ref(self):
        copy = res("theorem", "thm:S", r"For every $n$, \[ \|\hat\theta-\theta\|\le C_n. \]")
        pu = r"Proof of Theorem~\ref{thm:U}"
        b = doc(copy, proof(r"Proof of Theorem~\ref{thm:S}", "Direct."), proof(pu, r"By Theorem~\ref{thm:S}."))
        for use, bad in ((r"By Theorem~\ref{thm:T}.", False), ("Direct.", True)):
            f = run(b, doc(proof(r"Proof of Theorem~\ref{thm:T}", "Direct."), proof(pu, use)),
                    {"unrestated": {"thm:S": "thm:T"}})
            self.assertEqual(bool(only(f, "unrestated_invalid")), bad, use)
            self.assertEqual(only(f, "unrestated_unverified"), [])

    def test_only_results_and_setup_statements(self):
        rem = "\\newtheorem{remark}{Remark}\n\\begin{document}"
        m = MAIN.replace("\\begin{document}", rem).replace("All proofs", res("remark", "rem:a", "A note.") + "All proofs")
        s = supp(res("remark", "rem:b", "A note."), self.NEW_PROOF, self.LEMD).replace("\\begin{document}", rem)
        f = run(m, m, {"unrestated": {"supplement:rem:b": "main:rem:a"}}, bs=s,
                as_=supp(self.NEW_PROOF, self.LEMD), aux=AUX, baux=AUX)
        self.assertIn("neither a result nor a setup", text_of(f, "unrestated_invalid"))

    def test_pointer_wording_needs_review(self):
        f = self.go(CLAIM.replace(r"Assumption~\ref{ass:a}", "Assumption 1 of the main paper"), ass="")
        self.assertEqual(ids(f, "FAIL"), [])
        self.assertIn("unrestated_unverified", ids(f, "REVIEW"))

    def test_differing_statement_or_hypothesis(self):
        self.rejected(self.go(CLAIM.replace("C_n", "2C_n")), "differs")
        self.rejected(self.go(CLAIM.replace(r"Assumption~\ref{ass:a}", r"Assumption~\ref{ass:a} and $n\ge2$")), "differs")
        self.rejected(self.go(CLAIM.replace(r"Assumption~\ref{ass:a}", "Assumption 2"), ass="", baux=AUX), "differs")
        self.rejected(self.go(ass=ASS.replace("sub-Gaussian", "bounded")), "read differently")

    def test_restated_assumption_still_in_use_stays(self):
        use = lem("lem:e", extra=r" By Assumption~\ref{ass:a}.")
        f = self.go(extra=use, extra_after=lem("lem:e"))
        self.assertEqual({x.evidence["result"] for x in only(f, "unrestated_invalid")}, {"supplement:ass:a"})
        self.assertIn("supplement:ass:a", missing(f))

    def test_pointer_that_resolves_to_something_else(self):
        """Same wording, but the two \\refs reach different assumptions."""
        m = MAIN.replace(ASS, ASS + res("assumption", "ass:b", "The design is fixed."))
        aux = AUX.replace("thm:T}{{1}", "thm:T}{{1}") + "\\newlabel{ass:b}{{2}{1}}\n"
        f = self.go(CLAIM.replace("ass:a", "ass:b"), ass=ASS + res("assumption", "ass:b", "The design is fixed."),
                    before_main=m, main=m, aux=aux, baux=aux,
                    pmap={"unrestated": {"supplement:thm:S": "main:thm:T"}})
        self.rejected(f, "differs")

    def test_each_reason_is_named(self):
        S = "supplement:thm:S"
        two = res("theorem", "thm:R", CLAIM) + proof(r"Proof of Theorem~\ref{thm:R}", "Direct.")
        for why, kw in (("not an appendix or supplement result", {"pmap": {"unrestated": {"main:thm:T": "main:thm:T"}}}),
                        ("is not a main-text result", {"pmap": {"unrestated": {S: "main:thm:Q"}}}),
                        ("two restatements", {"pmap": {"unrestated": {S: "main:thm:T",
                                                                      "supplement:thm:R": "main:thm:T"}}, "extra": two}),
                        ("is assumption", {"pmap": {"unrestated": {S: "main:ass:a"}}}),
                        ("still exists", {"extra_after": res("theorem", "thm:S", CLAIM)})):
            self.assertIn(why, text_of(self.go(**kw), "unrestated_invalid"), why)

    def test_use_that_cannot_be_checked_without_aux(self):
        only_ass = {"unrestated": {"supplement:ass:a": "main:ass:a"}}
        use, pointed = (lem("lem:e", extra=x) for x in (r" By Assumption~\ref{ass:a}.", " By Assumption 1 of the paper."))
        s1, s2 = (supp(a, proof(TITLE, r"By Lemma~\ref{lem:e}."), x) for a, x in ((ASS, use), ("", pointed)))
        f = run(MAIN, MAIN, only_ass, bs=s1, as_=s2)
        self.assertIn("confirm it now cites", text_of(f, "unrestated_unverified"))
        f = run(MAIN, MAIN, only_ass, bs=s1, as_=s2, aux=AUX, baux=AUX)
        self.assertEqual(ids(f, "FAIL") + ids(f, "REVIEW"), [])

    def test_missing_proof_is_not_masked_by_a_main_text_proof(self):
        own = MAIN.replace("All proofs", proof(r"Proof of Theorem~\ref{thm:T}", "A short argument.") + "All proofs")
        self.rejected(self.go(after=supp(self.LEMD), before_main=own, main=own), "exactly one full proof outside")
        self.rejected(self.go(after=supp(proof(TITLE, " "), self.LEMD)), "exactly one full proof outside")

    def test_other_uses_must_point_to_the_main_result(self):
        use = lem("lem:e", extra=r" By Theorem~\ref{thm:S}.")
        good, bad = (lem("lem:e", extra=x) for x in (" By Theorem 1 of the main paper.", ""))
        self.assertNotIn("unrestated_invalid", ids(self.go(extra=use, extra_after=good)))
        self.rejected(self.go(extra=use, extra_after=bad), "does not now cite")
        self.rejected(self.go(extra=use, extra_after=use), "reference to it remains")

    def test_lost_dependency_is_reviewed(self):
        f = self.go(after=supp(proof(TITLE, "Direct."), self.LEMD))
        self.assertIn("dependency_closure_lost", ids(f, "REVIEW"))

    def test_conflicting_action(self):
        f = self.go(pmap={**self.MAP, "cuts": {"supplement:thm:S": "x"}})
        self.assertIn("map_malformed", ids(f, "FAIL"))
        self.rejected(f, "conflicting")

    def test_fold_into_the_proof_whose_restatement_goes(self):
        folds = {"folds": {"supplement:lem:d": "supplement:thm:S"}}
        f = self.go(after=supp(proof(TITLE, "First, $f_d\\le1$. The claim follows.")), pmap={**self.MAP, **folds})
        self.assertEqual(ids(f, "FAIL") + ids(f, "REVIEW"), [])
        # the restatement is rejected, so the host is gone and the fold falls with it
        f = self.go(after=supp(proof(TITLE, "The claim.")), pmap={**self.MAP, **folds}, aux=None)
        self.assertEqual(missing(f), {"supplement:lem:d", "supplement:thm:S"})

    def test_replacement_evidence_follows_the_proof(self):
        """The vanished consumer must not let a citation that nobody invokes pass."""
        pkg = {"P.md": "## Obligation Ledger\n- O1 [a] — CLOSED-LOCAL.\n\n## Proof\nText.\n"}
        pmap = {**self.MAP, "replacements": {"supplement:lem:d": {"by": "schema", "target": "Hoeffding",
                                                                 "package_obligation": "P.md#O1"}}}
        # A main-text proof that invokes the schema is not evidence about the proof that moved.
        own = MAIN.replace("All proofs", proof(r"Proof of Theorem~\ref{thm:T}", "By Hoeffding's inequality.")
                           + "All proofs")
        for m in (MAIN, own):
            for body, seen in (("By Hoeffding's inequality.", False), ("The claim follows.", True)):
                f = self.go(after=supp(proof(TITLE, body)), pmap=pmap, files=pkg, before_main=m, main=m)
                self.assertEqual(ids(f, "FAIL"), [])
                self.assertEqual("replacement_use_unverified" in ids(f, "REVIEW"), seen, body)

    def test_label_replacement_evidence_follows_the_proof(self):
        pmap = {**self.MAP, "replacements": {"supplement:lem:d": {"by": "label", "target": "supplement:lem:g"}}}
        g = lem("lem:g")
        for body, ok in ((r"By Lemma~\ref{lem:g}.", True), ("The claim follows.", False)):
            f = self.go(extra=g, after=supp(proof(TITLE, body), g), pmap=pmap)
            self.assertEqual("replacement_invalid" not in ids(f), ok, body)

    def test_replaced_consumer_of_a_dropped_assumption(self):
        """D used Assumption 1; G replaces it. Nothing shows where the assumption is met now."""
        g = lem("lem:g")
        old = supp(ASS, res("theorem", "thm:S", CLAIM), self.OLD_PROOF, lem("lem:d", extra=r" By Assumption~\ref{ass:a}."), g)
        f = run(MAIN, MAIN, {**self.MAP, "replacements": {"supplement:lem:d": {"by": "label", "target": "supplement:lem:g"}}},
                bs=old, as_=supp(proof(TITLE, r"By Lemma~\ref{lem:g}."), g), aux=AUX)
        self.assertIn("was replaced", text_of(f, "unrestated_unverified"))

    def test_dropped_assumption_in_the_statement_of_a_folded_lemma(self):
        free = MAIN.replace(CLAIM, CLAIM.replace(r"Under Assumption~\ref{ass:a}, ", "For every $n$, "))
        self.assertNotEqual(free, MAIN)
        claim = CLAIM.replace(r"Under Assumption~\ref{ass:a}, ", "For every $n$, ")
        stated = [lem(x, u).replace("For every $t$", r"Under Assumption~\ref{ass:a}, for every $t$") if x == "lem:d"
                  else lem(x, u) for x, u in (("lem:d", ""), ("lem:e", "lem:d"))]
        for uses, extra, folds in (("lem:d", "", {"supplement:lem:d": "supplement:thm:S"}),
                                   ("lem:e", stated[1], {"supplement:lem:d": "supplement:lem:e",
                                                         "supplement:lem:e": "supplement:thm:S"})):
            old = proof(r"Proof of Theorem~\ref{thm:S}", r"By Lemma~\ref{%s}." % uses) + stated[0] + extra
            for body, ok in (("The claim follows.", False), ("By Assumption 1 of the main paper, $f_d\\le1$.", True)):
                f = run(free, free, {**self.MAP, "folds": folds}, bs=supp(ASS, res("theorem", "thm:S", claim), old),
                        as_=supp(proof(TITLE, body)), aux=AUX)
                self.assertEqual(missing(f), set() if ok else set(folds), body)
            # with the assumption in the theorem's own statement, the proof need not repeat it
            f = run(MAIN, MAIN, {**self.MAP, "folds": folds}, bs=supp(ASS, res("theorem", "thm:S", CLAIM), old),
                    as_=supp(proof(TITLE, "The claim follows.")), aux=AUX)
            self.assertEqual(missing(f), set())
            # but a pointer to the copy that is gone is a dangling reference
            f = run(MAIN, MAIN, {**self.MAP, "folds": folds}, bs=supp(ASS, res("theorem", "thm:S", CLAIM), old),
                    as_=supp(proof(TITLE, "By Assumption 1 of the Supplement, the claim follows.")), aux=AUX)
            self.assertIn("no longer exists", text_of(f, "fold_invalid"))
            self.assertEqual(missing(f), set(folds))

    def test_fold_whose_input_is_a_dropped_assumption(self):
        pmap = {**self.MAP, "folds": {"supplement:lem:e": "supplement:thm:S"}}
        uses_e = proof(r"Proof of Theorem~\ref{thm:S}", r"By Lemma~\ref{lem:e}.")
        old = supp(ASS, res("theorem", "thm:S", CLAIM), uses_e, lem("lem:e", extra=r" By Assumption~\ref{ass:a}."))
        for body, fid in (("By Assumption 1 of the main paper, $f_e\\le1$.", "folded"), ("The claim.", "fold_invalid"),
                          ("By Assumption 1 of the Supplement.", "fold_invalid"),
                          ("By Assumption 1 of the Supplement. By Assumption 1 of the main paper.", "fold_invalid"),
                          ("By Assumption 1 of the main paper. By Assumption 1 of the Supplement.", "fold_invalid"),
                          (r"By Assumption\,1 of the main paper.", "folded"),
                          ("Assumption 1 is not needed.", "fold_unverified")):
            f = run(MAIN, MAIN, pmap, bs=old, as_=supp(proof(TITLE, body)), aux=AUX)
            self.assertIn(fid, ids(f), body)
        self.assertEqual(missing(run(MAIN, MAIN, pmap, bs=old, as_=supp(proof(TITLE, "The claim.")), aux=AUX)),
                         {"supplement:lem:e"})


class OrderTest(unittest.TestCase):
    MAIN2 = THM + THM_U
    U = proof(r"Proof of Theorem~\ref{thm:U}", r"By Lemma~\ref{lem:X}.")

    def order(self, *app, main=None):
        return run(None, doc(*app, main=main or self.MAIN2))

    def test_main_proofs_first_is_clean(self):
        f = self.order(thm_proof("lem:X"), self.U, lem("lem:X"))
        self.assertFalse({"technical_before_main_proofs", "auxiliary_statement_early", "main_proof_order"} & set(ids(f)))

    def test_auxiliary_proof_between_main_proofs(self):
        for parts in ((thm_proof("lem:X"), lem("lem:X"), self.U), (lem("lem:X"), thm_proof("lem:X"), self.U)):
            f = self.order(*parts)
            self.assertEqual(only(f, "technical_before_main_proofs")[0].evidence["results"], ["lem:X"])
            self.assertNotIn("auxiliary_statement_early", ids(f))

    def test_lookalike_of_a_main_result_is_still_listed(self):
        twin = res("lemma", "lem:A", "For every $t$, $f_{X}(t)\\le 2$.")
        f = self.order(lem("lem:X"), thm_proof("lem:X"), self.U, main=self.MAIN2 + twin)
        self.assertEqual(only(f, "technical_before_main_proofs")[0].evidence["results"], ["lem:X"])

    def test_early_statement_with_late_proof_is_advisory(self):
        stmt, pr = lem("lem:X").split("\\begin{proof}")
        f = self.order(stmt, thm_proof("lem:X"), self.U, "\\begin{proof}" + pr)
        self.assertNotIn("technical_before_main_proofs", ids(f))
        self.assertIn("auxiliary_statement_early", ids(f, "CANDIDATE"))

    def test_inverted_main_proofs(self):
        self.assertIn("main_proof_order", ids(self.order(self.U, thm_proof("lem:X"), lem("lem:X")), "CANDIDATE"))
        needs = thm_proof("lem:X", r"By Theorem~\ref{thm:U}.")
        self.assertNotIn("main_proof_order", ids(self.order(self.U, needs, lem("lem:X"))))

    def test_no_main_proof_no_order(self):
        f = run(None, doc(lem("lem:X"), main=THM + thm_proof("lem:X")))
        self.assertNotIn("technical_before_main_proofs", ids(f))

    def test_empty_proof_is_no_boundary(self):
        f = self.order(thm_proof("lem:X"), lem("lem:X"), proof(r"Proof of Theorem~\ref{thm:U}", " "))
        self.assertNotIn("technical_before_main_proofs", ids(f))

    def test_restated_main_results_are_main(self):
        m = MAIN.replace("All proofs", res("theorem", "thm:V", "Another, $v\\le 1$.") + "All proofs")
        s = supp(ASS, res("theorem", "thm:S", CLAIM), proof(r"Proof of Theorem~\ref{thm:S}", r"By Lemma~\ref{lem:X}."),
                 res("theorem", "thm:VS", "Another, $v\\le 1$."),
                 proof(r"Proof of Theorem~\ref{thm:VS}", r"By Lemma~\ref{lem:X}."), lem("lem:X"))
        f = run(None, m, {"relocations": {"thm:T": "supplement:thm:S", "thm:V": "supplement:thm:VS"}}, as_=s)
        self.assertFalse({"technical_before_main_proofs", "auxiliary_statement_early", "main_proof_order",
                          "fold_candidate"} & set(ids(f)))
        self.assertIn("auxiliary 1 (lemma 1), restatements of main results 2", text_of(f, "formal_result_count"))


class SpacingTest(unittest.TestCase):
    def test_spacing_commands_do_not_hide_a_main_text_use(self):
        for gap in (" ", "~", r"\,", r"\ "):
            m = MAIN.replace("All proofs", f"Lemma{gap}S.1 of the Supplement supplies the bound. All proofs")
            f = run(None, m, as_=supp(proof(TITLE, "Direct."), lem("lem:d")), aux=AUX,
                    saux="\\newlabel{lem:d}{{S.1}{1}}\n\\newlabel{s:p}{{S.1}{1}}\n")
            self.assertNotIn("supplement_orphan_unit", ids(f), gap)


class CountAndCandidateTest(unittest.TestCase):
    def test_count_is_of_active_occurrences(self):
        f = run(None, doc(thm_proof("lem:X"), lem("lem:X"), res("lemma", "", "Unlabeled."),
                          "\\begin{comment}" + res("lemma", "lem:c", "Inactive.") + "\\end{comment}",
                          res("assumption", "ass:z", "Setup.")))
        self.assertIn("auxiliary 2 (lemma 2)", text_of(f, "formal_result_count"))

    def test_fold_candidate(self):
        f = run(None, doc(thm_proof("lem:X lem:Y"), lem("lem:X"), lem("lem:Y", "lem:X")))
        self.assertEqual(only(f, "fold_candidate")[0].evidence["results"], ["lem:Y"])

    def test_count_keeps_the_zones_apart(self):
        m = MAIN.replace("\\end{document}", "\\appendix\\section{More}" + lem("lem:z") + "\\end{document}")
        f = run(None, m, as_=supp(lem("lem:d")), aux=AUX)
        self.assertEqual(only(f, "formal_result_count")[0].evidence["after"]["by_zone"],
                         {"main": {"theorem": 1}, "appendix": {"lemma": 1}, "supplement": {"lemma": 1}})

    def test_mentions_that_would_block_the_fold(self):
        for extra in (proof("Proof sketch", r"See Lemma~\ref{lem:X}."), thm_proof("lem:X")):
            self.assertNotIn("fold_candidate", ids(run(None, doc(thm_proof("lem:X"), extra, lem("lem:X")))))

    def test_extract_row_is_not_a_candidate(self):
        reg = ("| ID | Kind | Recalled claim | Sources | Consumers | Disposition | Lock site | Reason | Location |\n"
               "|---|---|---|---|---|---|---|---|---|\n"
               "| SI-1 | shared-intermediate | x | p | Thm 1 | EXTRACT | | | lem:X |\n")
        d = doc(thm_proof("lem:X"), lem("lem:X"))
        self.assertIn("fold_candidate", ids(run(None, d)))
        self.assertNotIn("fold_candidate", ids(run(None, d, register=reg)))


if __name__ == "__main__":
    unittest.main()
