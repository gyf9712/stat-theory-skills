"""
Stdlib unittest for theory_polish_check.py (fixtures follow the Codex acceptance list,
threadId 01a23321-4021-7940-bfd4-6b8e46a13476).

Run:
    uv run python -m unittest discover -s <scripts>/tests -p "test_theory_polish_check.py"
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import theory_polish_check as tpc  # noqa: E402

PRE = r"""\documentclass{article}
\newtheorem{theorem}{Theorem}
\newtheorem{lemma}{Lemma}
\newtheorem{corollary}{Corollary}
\newtheorem{assumption}{Assumption}
\newtheorem{condition}{Condition}
\begin{document}
\begin{assumption}\label{ass:tail}The noise is sub-Gaussian.\end{assumption}
"""
END = "\n\\end{document}\n"

LEM = r"""
\begin{lemma}\label{lem:dev}
Under Assumption~\ref{ass:tail}, for every $t>0$,
\[ P(|\bar X - \mu| > t) \le 2e^{-nt^2/2}. \]
\end{lemma}
\begin{proof}
By the Chernoff bound and \eqref{eq:mgf},
\begin{equation}\label{eq:mgf} E e^{\lambda X} \le e^{\lambda^2/2}, \end{equation}
which gives the claim.
\end{proof}
"""

THM = r"""
\begin{theorem}\label{thm:main}
Under Assumption~\ref{ass:tail}, with probability at least $1-\delta$,
\[ \|\hat\theta - \theta\| \le C\sqrt{\log(1/\delta)/n}. \]
\end{theorem}
\begin{proof}[Proof of Theorem~\ref{thm:main}]
Combining Lemma~\ref{lem:dev} with a union bound gives the claim.
\end{proof}
"""


class Case:
    def __init__(self, before, after, before_supp=None, after_supp=None, mode=None, pmap=None, register=None):
        self._d = tempfile.TemporaryDirectory()
        r = Path(self._d.name)
        (r / "b").mkdir()
        (r / "a").mkdir()
        self.bm, self.am = r / "b" / "main.tex", r / "a" / "main.tex"
        self.bm.write_text(before, encoding="utf-8")
        self.am.write_text(after, encoding="utf-8")
        self.bs = self.as_ = None
        if before_supp is not None:
            self.bs, self.as_ = r / "b" / "supp.tex", r / "a" / "supp.tex"
            self.bs.write_text(before_supp, encoding="utf-8")
            self.as_.write_text(after_supp, encoding="utf-8")
        self.map = None
        if pmap is not None:
            self.map = r / "POLISH_MAP.json"
            self.map.write_text(json.dumps(pmap), encoding="utf-8")
        self.reg = None
        if register is not None:
            self.reg = r / "PROOF_ARCHITECTURE.md"
            self.reg.write_text(register, encoding="utf-8")
        self.mode = mode

    def run(self):
        try:
            f, _ = tpc.run_check(self.bm, self.am, self.bs, self.as_, self.mode, self.map, self.reg)
            return f
        finally:
            self._d.cleanup()


def ids(findings, status):
    return [f.id for f in findings if f.status == status]


def core_fails(findings):
    """FAILs other than the length budget (identity, proof coverage, map)."""
    return [i for i in ids(findings, "FAIL") if i != "theory_length_grew"]


def actionable(findings):
    return [f for f in findings if f.status != "INFO"]


BASE = PRE + LEM + THM + END


class IdentityTest(unittest.TestCase):
    def test_noop_has_no_findings(self):
        self.assertEqual(actionable(Case(BASE, BASE).run()), [])

    def test_layout_only_edit_is_review(self):
        after = BASE.replace(r"with probability at least $1-\delta$,", r"with probability $\ge 1-\delta$,")
        f = Case(BASE, after).run()
        self.assertEqual(ids(f, "FAIL"), [])
        self.assertIn("statement_changed", ids(f, "REVIEW"))
        # pure reflow is not a change
        self.assertEqual(actionable(Case(BASE, BASE.replace("Under Assumption", "Under\n  Assumption")).run()), [])

    def test_deleted_result_fails(self):
        after = PRE + THM + END
        self.assertIn("result_missing", ids(Case(BASE, after).run(), "FAIL"))

    def test_valid_rename_and_collision(self):
        after = BASE.replace("lem:dev}", "lem:deviation}").replace("ref{lem:dev}", "ref{lem:deviation}")
        f = Case(BASE, after, pmap={"renames": {"lem:dev": "lem:deviation"}}).run()
        self.assertEqual(ids(f, "FAIL"), [])
        f = Case(BASE, BASE, pmap={"renames": {"lem:dev": "thm:main"}}).run()
        self.assertIn("map_malformed", ids(f, "FAIL"))

    def test_theorem_split_keeps_original_label(self):
        cor = (r"\begin{corollary}\label{cor:rate}Under Assumption~\ref{ass:tail}, "
               r"\[ E\|\hat\theta-\theta\| \le C n^{-1/2}. \]\end{corollary}"
               r"\begin{proof}Integrate the tail bound of Theorem~\ref{thm:main}.\end{proof}")
        after = PRE + LEM + THM + cor + END
        f = Case(BASE, after).run()
        self.assertEqual(core_fails(f), [])
        self.assertIn("theory_length_grew", ids(f, "FAIL"))


class HypothesisAndDependencyTest(unittest.TestCase):
    def test_condition_extraction_is_review(self):
        cond = r"\begin{condition}\label{cond:n}$n \ge \log(1/\delta)$.\end{condition}"
        after = (PRE + LEM + cond + THM + END).replace(
            r"Under Assumption~\ref{ass:tail}, with", r"Under Assumption~\ref{ass:tail} and Condition~\ref{cond:n}, with")
        f = Case(BASE, after).run()
        self.assertIn("hypothesis_reference_changed", ids(f, "REVIEW"))
        self.assertEqual(core_fails(f), [])

    def test_lemma_extraction_preserves_closure(self):
        before = PRE + r"""
\begin{theorem}\label{thm:main}Under Assumption~\ref{ass:tail}, \[ a \le b. \]\end{theorem}
\begin{proof}[Proof of Theorem~\ref{thm:main}]
Since \begin{equation}\label{eq:key} a \le c \end{equation} and \eqref{eq:key} with $c\le b$, done.
\end{proof}""" + END
        after = PRE + r"""
\begin{lemma}\label{lem:key}Under Assumption~\ref{ass:tail}, \begin{equation}\label{eq:key} a \le c. \end{equation}\end{lemma}
\begin{proof}Direct.\end{proof}
\begin{theorem}\label{thm:main}Under Assumption~\ref{ass:tail}, \[ a \le b. \]\end{theorem}
\begin{proof}[Proof of Theorem~\ref{thm:main}]
By Lemma~\ref{lem:key}, that is \eqref{eq:key}, and $c \le b$, done.
\end{proof}""" + END
        f = Case(before, after).run()
        self.assertNotIn("dependency_closure_lost", ids(f, "REVIEW"))
        self.assertEqual(core_fails(f), [])

    def test_imported_result_drops_edge_as_review(self):
        after = BASE.replace(r"Combining Lemma~\ref{lem:dev} with a union bound",
                             r"Combining Hoeffding's inequality with a union bound")
        f = Case(BASE, after).run()
        self.assertIn("dependency_closure_lost", ids(f, "REVIEW"))
        self.assertEqual(core_fails(f), [])


class ProofCoverageTest(unittest.TestCase):
    def test_proof_deleted_fails(self):
        after = BASE.replace(THM, THM.split(r"\begin{proof}")[0])
        self.assertIn("proof_lost", ids(Case(BASE, after).run(), "FAIL"))

    def test_proof_moved_to_linked_appendix(self):
        main_after = BASE.replace(THM, THM.split(r"\begin{proof}")[0])
        supp = "\\section{Proofs}\n" + THM.split("\\end{theorem}")[1]
        f = Case(BASE, main_after, before_supp="\\section{Proofs}\n", after_supp=supp,
                 mode="linked-appendix").run()
        self.assertEqual(ids(f, "FAIL"), [])

    def test_separate_supplement_needs_relocation(self):
        main_after = BASE.replace(THM, THM.split(r"\begin{proof}")[0])
        supp = PRE + (r"\begin{theorem}\label{thm:main-S}Under Assumption~\ref{ass:tail}, \[ x \le y. \]"
                      r"\end{theorem}\begin{proof}[Proof of Theorem~\ref{thm:main-S}]By the tail bound.\end{proof}") + END
        empty = PRE + END
        f = Case(BASE, main_after, before_supp=empty, after_supp=supp).run()
        self.assertIn("proof_lost", ids(f, "FAIL"))
        f = Case(BASE, main_after, before_supp=empty, after_supp=supp,
                 pmap={"relocations": {"thm:main": "supplement:thm:main-S"}}).run()
        self.assertEqual(ids(f, "FAIL"), [])

    def test_ambiguous_after_is_review_not_fail(self):
        two = PRE + r"""
\begin{lemma}\label{lem:a}Under Assumption~\ref{ass:tail}, $a$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:a}]Fine.\end{proof}
\begin{lemma}\label{lem:b}Under Assumption~\ref{ass:tail}, $b$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:b}]Fine.\end{proof}""" + END
        after = PRE + r"""
\begin{lemma}\label{lem:a}Under Assumption~\ref{ass:tail}, $a$.\end{lemma}
\begin{lemma}\label{lem:b}Under Assumption~\ref{ass:tail}, $b$.\end{lemma}
\begin{proof}Fine.\end{proof}""" + END
        f = Case(two, after).run()
        self.assertIn("proof_coverage_uncertain", ids(f, "REVIEW"))
        self.assertNotIn("proof_lost", ids(f, "FAIL"))


class CandidateTest(unittest.TestCase):
    def test_style_signals_are_candidates_only(self):
        after = BASE.replace("Combining Lemma", r"\emph{Step 1.} Clearly, combining Lemma").replace(
            "gives the claim.\n\\end{proof}\n",
            "gives the claim.\n\\begin{itemize}\\item x\\end{itemize}\n\\end{proof}\n", 1)
        f = Case(BASE, after).run()
        cands = ids(f, "CANDIDATE")
        for c in ("hedge_added", "generic_step_label", "list_in_proof"):
            self.assertIn(c, cands)
        self.assertEqual(core_fails(f), [])

    def test_statement_lead_and_display(self):
        after = BASE.replace(
            r"Under Assumption~\ref{ass:tail}, with probability at least $1-\delta$,"
            "\n\\[ \\|\\hat\\theta - \\theta\\| \\le C\\sqrt{\\log(1/\\delta)/n}. \\]",
            r"The estimator is accurate: $\|\hat\theta-\theta\| \le C\sqrt{\log(1/\delta)/n}$ "
            r"with probability $1-\delta$ under Assumption~\ref{ass:tail}.")
        cands = ids(Case(BASE, after).run(), "CANDIDATE")
        self.assertIn("statement_no_hypothesis_lead", cands)
        self.assertIn("statement_no_display", cands)

    def test_exit_code_ignores_candidates(self):
        c = Case(BASE, BASE.replace("Combining Lemma", "Clearly, Lemma"))   # same length
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = tpc.main(["--before-main", str(c.bm), "--after-main", str(c.am)])
            self.assertEqual(code, 0)
        finally:
            c._d.cleanup()


class CodexReviewFixesTest(unittest.TestCase):
    """Defects from the Codex review of the first build."""

    def test_orphan_proof_does_not_soften_proof_lost(self):
        orphan = PRE + "\\begin{proof}A stray proof before any statement.\\end{proof}\n" + LEM + \
            THM.split(r"\begin{proof}")[0] + END
        f = Case(BASE, orphan).run()
        self.assertIn("proof_lost", ids(f, "FAIL"))
        self.assertIn("orphan_proof", ids(f, "INFO"))

    def test_normalized_key_collision_is_malformed(self):
        body = PRE + LEM + THM + END
        f = Case(BASE, BASE, before_supp=body, after_supp=body,
                 pmap={"renames": {"lem:dev": "lem:dev", "main:lem:dev": "lem:dev"}}).run()
        self.assertIn("map_malformed", ids(f, "FAIL"))

    def test_whole_lemma_moved_to_separate_supplement(self):
        # separate mode: the lemma itself moves to the supplement -> a cross-role rename.
        # The main proof can no longer \ref it, so the rename is the declared link.
        main_after = PRE + THM.replace(r"Combining Lemma~\ref{lem:dev}",
                                       r"Combining Lemma S.1 of the supplement") + END
        supp_after = PRE + LEM.replace("lem:dev", "lem:devS") + END
        empty = PRE + END
        f = Case(BASE, main_after, before_supp=empty, after_supp=supp_after,
                 pmap={"renames": {"lem:dev": "supplement:lem:devS"}}).run()
        self.assertEqual(core_fails(f), [])
        self.assertNotIn("supplement_orphan_unit", ids(f, "FAIL"))
        # without the supplement .aux the moved lemma's continued use cannot be confirmed
        self.assertIn("cross_role_use_unverified", ids(f, "REVIEW"))
        self.assertNotIn("dependency_closure_lost", ids(f, "REVIEW"))
        # without the rename it is a lost result
        f = Case(BASE, main_after, before_supp=empty, after_supp=supp_after).run()
        self.assertIn("result_missing", ids(f, "FAIL"))

    def test_colon_inside_ref_does_not_end_the_clause(self):
        after = BASE.replace(r"Under Assumption~\ref{ass:tail}, with probability",
                             r"By Assumption~\ref{ass:tail}, with probability")
        self.assertNotIn("statement_no_hypothesis_lead", ids(Case(BASE, after).run(), "CANDIDATE"))
        self.assertEqual(tpc._first_clause(r"By Assumption~\ref{ass:tail} and $f:X\to Y$, then"),
                         r"By Assumption~\ref{ass:tail} and $f:X\to Y$")


class HedgeMovedTest(unittest.TestCase):
    """Acceptance run 2: a hedge moving with its step into a new corollary is not 'added'."""

    def test_moved_hedge_is_not_new(self):
        thm_plain = THM
        before = PRE + LEM + THM.replace("gives the claim.", "gives the claim; "
                                         "it is easy to see the mean is finite.") + END
        self.assertIn("easy to see", before)
        cor = (r"\begin{corollary}\label{cor:mean}Under Assumption~\ref{ass:tail}, \[ m<\infty. \]\end{corollary}"
               r"\begin{proof}It is easy to see the mean is finite.\end{proof}")
        after = PRE + LEM + thm_plain + cor + END
        f = Case(before, after).run()
        self.assertNotIn("hedge_added", ids(f, "CANDIDATE"))


APPX = r"""
\appendix
\section{Proofs}\label{app:proofs}
\begin{lemma}\label{lem:side}Under Assumption~\ref{ass:tail}, $c \le d$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:side}]Direct.\end{proof}
"""


class LengthBudgetTest(unittest.TestCase):
    def test_shrink_passes_and_growth_fails(self):
        shorter = BASE.replace(" with a union bound", "")
        f = Case(BASE, shorter).run()
        self.assertNotIn("theory_length_grew", ids(f, "FAIL"))
        self.assertIn("theory_length", ids(f, "INFO"))
        longer = BASE.replace("gives the claim.", "gives the claim, as we now explain in some detail.")
        self.assertIn("theory_length_grew", ids(Case(BASE, longer).run(), "FAIL"))

    def test_math_spacing_is_free(self):
        spaced = BASE.replace(r"E e^{\lambda X} \le e^{\lambda^2/2}", r"E  e^{ \lambda X }\le e^{\lambda^2 / 2}")
        self.assertNotIn("theory_length_grew", ids(Case(BASE, spaced).run(), "FAIL"))

    def test_prose_outside_environments_in_theory_section_counts(self):
        sect = PRE.replace("\\begin{assumption}", "\\section{Theory}\n\\begin{assumption}")
        before = sect + LEM + THM + END
        after = before.replace(r"\begin{theorem}", "This remark adds words between results. " * 3 + r"\begin{theorem}")
        self.assertIn("theory_length_grew", ids(Case(before, after).run(), "FAIL"))

    def test_bibliography_excluded(self):
        bib = "\\begin{thebibliography}{9}\\bibitem{h} W. Hoeffding. Probability inequalities. 1963.\\end{thebibliography}"
        self.assertNotIn("theory_length_grew", ids(Case(BASE, BASE.replace(END, "\n" + bib + END)).run(), "FAIL"))

    def test_masked_new_hedge_is_flagged(self):
        before = BASE.replace("which gives the claim.", "which clearly gives the claim.")
        after = before.replace("which clearly gives the claim.", "which gives the claim.").replace(
            "Combining Lemma", "Clearly, Lemma")
        self.assertIn("hedge_added", ids(Case(before, after).run(), "CANDIDATE"))


class ReplacementTest(unittest.TestCase):
    AFTER = PRE + THM.replace(r"Combining Lemma~\ref{lem:dev} with a union bound",
                              r"Hoeffding's inequality and a union bound") + END

    def test_schema_replacement_accepted(self):
        pmap = {"replacements": {"lem:dev": {"by": "schema", "target": "Hoeffding",
                                             "package_obligation": "PROOF_PACKAGE_thm.md#O3"}}}
        f = Case(BASE, self.AFTER, pmap=pmap).run()
        self.assertEqual(core_fails(f), [])
        self.assertNotIn("result_missing", ids(f, "FAIL"))

    def test_stale_reference_and_main_result_rejected(self):
        stale = self.AFTER.replace("and a union bound", r"and a union bound (cf.~Lemma~\ref{lem:dev})")
        pmap = {"replacements": {"lem:dev": {"by": "schema", "target": "Hoeffding", "package_obligation": "x#O1"}}}
        f = Case(BASE, stale, pmap=pmap).run()
        self.assertIn("replacement_invalid", ids(f, "FAIL"))
        self.assertIn("result_missing", ids(f, "FAIL"))
        pmap = {"replacements": {"thm:main": {"by": "schema", "target": "x", "package_obligation": "x#O1"}}}
        self.assertIn("replacement_invalid", ids(Case(BASE, PRE + LEM + END, pmap=pmap).run(), "FAIL"))

    def test_citation_needs_lock_and_evidence(self):
        pmap = {"replacements": {"lem:dev": {"by": "citation", "target": "Hoeffding"}}}
        f = Case(BASE, self.AFTER, pmap=pmap).run()
        for r in ("replacement_lock_unchecked", "replacement_evidence_missing"):
            self.assertIn(r, ids(f, "REVIEW"))


class MainLineTest(unittest.TestCase):
    def test_orphan_appendix_lemma_fails(self):
        f = Case(BASE, BASE.replace(END, APPX + END)).run()
        self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))

    def test_used_appendix_lemma_is_reached(self):
        used = BASE.replace("with a union bound", r"and Lemma~\ref{lem:side} with a union bound").replace(
            END, APPX + END)
        self.assertNotIn("supplement_orphan_unit", ids(Case(BASE, used).run(), "FAIL"))

    USED = BASE.replace("with a union bound", r"and Lemma~\ref{lem:side} with a union bound").replace(
        END, APPX + END)
    DISC = "\n" + r"\section{Further discussion}\label{app:disc}" + "\nSome remarks on other noise models.\n"

    GLOBAL = r"All proofs are in the Appendix." + "\n" + r"\begin{lemma}\label{lem:dev}"

    def test_main_line_section_needs_only_a_global_pointer(self):
        used = self.USED.replace(r"\begin{lemma}\label{lem:dev}", self.GLOBAL)
        f = Case(BASE, used).run()     # its lemma is used by Theorem 1, and the main text points once
        self.assertNotIn("section_pointer_unverified", ids(f, "REVIEW"))
        self.assertNotIn("supplement_orphan_section", ids(f, "FAIL"))
        f = Case(BASE, self.USED).run()     # no pointer at all: the section must be pointed to
        self.assertIn("section_pointer_unverified", ids(f, "REVIEW"))

    def test_mixed_section_still_flags_its_orphan(self):
        mixed = self.USED.replace(r"\begin{lemma}\label{lem:dev}", self.GLOBAL).replace(
            END, r"\begin{lemma}\label{lem:extra}An unused side fact, $e \le f$.\end{lemma}" + END)
        f = Case(BASE, mixed).run()
        self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))

    def test_side_section_needs_a_pointer(self):
        side = self.USED.replace(END, self.DISC + END)
        f = Case(BASE, side).run()          # no \ref and no aux -> cannot confirm
        self.assertIn("section_pointer_unverified", ids(f, "REVIEW"))
        pointed = side.replace(r"\begin{lemma}\label{lem:dev}",
                               r"Other noise models are discussed in Appendix~\ref{app:disc}." "\n"
                               r"\begin{lemma}\label{lem:dev}")
        f = Case(BASE, pointed).run()
        self.assertNotIn("section_pointer_unverified", ids(f, "REVIEW"))

    def test_printed_pointer_through_aux(self):
        side = self.USED.replace(END, self.DISC + END)
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text(r"\newlabel{app:disc}{{B}{14}}" + "\n", encoding="utf-8")
            c = Case(BASE, side.replace("Combining", "As discussed in Appendix B, combining"))
            try:
                f, _ = tpc.run_check(c.bm, c.am, main_aux=aux)
            finally:
                c._d.cleanup()
            self.assertNotIn("supplement_orphan_section", ids(f, "FAIL"))
            c = Case(BASE, side)
            try:
                f, _ = tpc.run_check(c.bm, c.am, main_aux=aux)
            finally:
                c._d.cleanup()
            self.assertIn("supplement_orphan_section", ids(f, "FAIL"))

    def test_relocation_to_a_different_claim_is_review(self):
        main_after = BASE.replace(THM, THM.split(r"\begin{proof}")[0])
        supp = PRE + (r"\begin{theorem}\label{thm:main-S}Something else entirely about $x$.\end{theorem}"
                      r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]By the tail bound.\end{proof}") + END
        f = Case(BASE, main_after, before_supp=PRE + END, after_supp=supp,
                 pmap={"relocations": {"thm:main": "supplement:thm:main-S"}}).run()
        self.assertIn("relocation_unverified", ids(f, "REVIEW"))


class CutSplitTest(unittest.TestCase):
    """Acceptance runs: a side-branch cut and a theorem split need their own map entries."""

    def test_side_branch_cut_accepted(self):
        before = BASE.replace(END, APPX + END)
        f = Case(before, BASE, pmap={"cuts": {"lem:side": "unused extension"}}).run()
        self.assertNotIn("result_missing", ids(f, "FAIL"))
        self.assertIn("cut", ids(f, "INFO"))

    def test_cut_of_used_or_main_result_rejected(self):
        used = BASE.replace("with a union bound", r"and Lemma~\ref{lem:side} with a union bound").replace(
            END, APPX + END)
        f = Case(used, BASE, pmap={"cuts": {"lem:side": "x"}}).run()
        self.assertIn("cut_invalid", ids(f, "FAIL"))
        f = Case(BASE, PRE + LEM + END, pmap={"cuts": {"thm:main": "x"}}).run()
        self.assertIn("cut_invalid", ids(f, "FAIL"))
        self.assertIn("result_missing", ids(f, "FAIL"))

    def test_split_review_names_the_parts(self):
        cor = (r"\begin{corollary}\label{cor:rate}Under Assumption~\ref{ass:tail}, "
               r"\[ E\|\hat\theta-\theta\| \le C n^{-1/2}. \]\end{corollary}")
        after = BASE.replace(r"with probability at least $1-\delta$,", r"with probability $\ge 1-\delta$,").replace(
            END, cor + END)
        f = Case(BASE, after, pmap={"splits": {"thm:main": ["cor:rate"]}}).run()
        msg = [x.message for x in f if x.id == "statement_changed"][0]
        self.assertIn("cor:rate", msg)
        f = Case(BASE, after, pmap={"splits": {"thm:main": ["cor:nope"]}}).run()
        self.assertIn("map_malformed", ids(f, "FAIL"))


class RegisterTest(unittest.TestCase):
    REG = """
| ID | Main result | Planned role | TeX label |
|---|---|---|---|
| MR-1 | deviation rate | headline | thm:main |

| Result | Kind | Claim | Disposition | Reason | Location |
|---|---|---|---|---|---|
| MR-1 | corollary | expectation bound | INCLUDE | | cor:rate |
| MR-1 | recovers-known | Hoeffding rate | INCLUDE | | Remark after Theorem 1 |
"""

    def test_missing_labels_fail(self):
        f = Case(BASE, BASE, register=self.REG).run()
        self.assertIn("register_label_missing", ids(f, "FAIL"))      # cor:rate absent
        self.assertIn("location_unverifiable", ids(f, "INFO"))
        f = Case(BASE, BASE, register=self.REG.replace("thm:main", "thm:gone")).run()
        self.assertEqual(ids(f, "FAIL").count("register_label_missing"), 2)


if __name__ == "__main__":
    unittest.main()
