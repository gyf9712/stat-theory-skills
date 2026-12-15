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
    def __init__(self, before, after, before_supp=None, after_supp=None, mode=None, pmap=None, register=None,
                 files=None, lock=None):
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
        for name, text in (files or {}).items():      # proof packages etc., beside the map
            (r / name).parent.mkdir(parents=True, exist_ok=True)
            (r / name).write_text(text, encoding="utf-8")
        self.lock = None
        if lock is not None:
            self.lock = r / "cited_results.lock.md"
            self.lock.write_text(lock, encoding="utf-8")

    def run(self):
        try:
            f, _ = tpc.run_check(self.bm, self.am, self.bs, self.as_, self.mode, self.map, self.reg, self.lock)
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


PKG = """# Proof package
## Status
PROVABLE AS STATED

## Obligation Ledger
{ledger}

## Proof
Combining the displays gives the claim.
"""
PKG_OK = PKG.format(ledger="- O3 [deviation bound] — CLOSED-LOCAL. Closed at: step 2.")
APP_HEAD = "\n" + r"\appendix" + "\n" + r"\section{Proofs}\label{app:proofs}" + "\n"
# The lemma sits in the appendix (an auxiliary unit); the theorem in the main text uses it.
ABASE = PRE + r"All proofs are in the Appendix." + "\n" + THM + APP_HEAD + LEM + END
LOCK_HEAD = ("| Citation site | Reference | Citation purpose | Verification level at decision |\n"
             "|---|---|---|---|\n")


def schema_map(target="Hoeffding", ob="PROOF_PACKAGE_thm.md#O3", old="lem:dev"):
    spec = {"by": "schema", "target": target}
    if ob is not None:
        spec["package_obligation"] = ob
    return {"replacements": {old: spec}}


class ReplacementTest(unittest.TestCase):
    TOOL = r"Hoeffding's inequality and a union bound"
    # The appendix held only the replaced lemma, so it goes too: a complete, clean polish.
    AFTER = PRE + THM.replace(r"Combining Lemma~\ref{lem:dev} with a union bound", TOOL) + END
    MAIN_AFTER = PRE + THM.replace(r"Combining Lemma~\ref{lem:dev} with a union bound", TOOL) + END

    def run_case(self, after=None, pmap=None, files=None, lock=None, before=None):
        files = {"PROOF_PACKAGE_thm.md": PKG_OK} if files is None else files
        return Case(before or ABASE, after or self.AFTER, pmap=pmap or schema_map(), files=files, lock=lock).run()

    def test_schema_replacement_accepted(self):
        self.assertEqual(actionable(self.run_case()), [])

    def test_main_text_lemma_is_not_replaceable(self):
        f = self.run_case(before=BASE, after=self.MAIN_AFTER)
        self.assertIn("replacement_invalid", ids(f, "FAIL"))
        self.assertTrue(any("main-text" in x.message for x in f if x.id == "replacement_invalid"))
        self.assertIn("result_missing", ids(f, "FAIL"))

    def test_main_result_is_not_replaceable(self):
        f = self.run_case(after=PRE + APP_HEAD + LEM + END, pmap=schema_map(old="thm:main"))
        self.assertIn("replacement_invalid", ids(f, "FAIL"))

    def test_stale_reference_is_rejected(self):
        stale = self.AFTER.replace("and a union bound", r"and a union bound (cf.~Lemma~\ref{lem:dev})")
        f = self.run_case(after=stale)
        self.assertTrue(any("reference to the removed" in x.message for x in f if x.id == "replacement_invalid"))
        self.assertIn("result_missing", ids(f, "FAIL"))

    def test_schema_names_match_exactly(self):
        for name in ("Hoeffding", "Bernstein", "Bernstein's inequality", "Slutsky's theorem"):
            self.assertIsNotNone(tpc.schema_canonical(name), name)
        bern = self.AFTER.replace("Hoeffding's inequality", "Bernstein's inequality")
        self.assertEqual(core_fails(self.run_case(after=bern, pmap=schema_map("Bernstein"))), [])
        for bad in ("Bernstein inequality for beta-mixing sequences", "Talagrand", "Hoeffding decomposition",
                    "Donsker"):
            self.assertIsNone(tpc.schema_canonical(bad), bad)
            f = self.run_case(pmap=schema_map(bad))
            self.assertIn("replacement_invalid", ids(f, "FAIL"), bad)
            self.assertIn("result_missing", ids(f, "FAIL"), bad)

    def test_unnamed_schema_in_consumer_is_review(self):
        plain = self.AFTER.replace("Hoeffding's inequality", "a standard bound")
        f = self.run_case(after=plain)
        self.assertEqual(core_fails(f), [])
        self.assertIn("replacement_use_unverified", ids(f, "REVIEW"))

    def test_package_evidence_must_resolve_to_one_local_closure(self):
        bad = {
            "missing": (schema_map(ob=None), None),
            "no file": (schema_map(ob="PROOF_PACKAGE_other.md#O3"), None),
            "malformed": (schema_map(ob="PROOF_PACKAGE_thm.md O3"), None),
            "absent id": (schema_map(ob="PROOF_PACKAGE_thm.md#O9"), None),
            "duplicate": (None, PKG.format(ledger="- O3 [a] — CLOSED-LOCAL.\n- O3 [b] — CLOSED-LOCAL.")),
            "blocked": (None, PKG.format(ledger="- O3 [a] — BLOCKED.")),
            "ambiguous": (None, PKG.format(ledger="- O3 [a] — CLOSED-LOCAL / BLOCKED.")),
            "cited only": (None, PKG.format(ledger="- O3 [a] — CLOSED-CITED.")),
            "commented out": (None, PKG.format(ledger="<!--\n- O3 [a] — CLOSED-LOCAL.\n-->")),
            "two ledgers": (None, PKG.format(ledger="- O3 [a] — BLOCKED.") + "\n## Obligation Ledger\n"
                            "- O3 [a] — CLOSED-LOCAL.\n"),
            "no proof": (None, PKG_OK.replace("## Proof\nCombining the displays gives the claim.\n", "")),
            "indented fence": (None, PKG.format(ledger="  ```\n  - O3 [a] — CLOSED-LOCAL.\n  ```")),
            "proof sketch": (None, PKG_OK.replace("## Proof\n", "## Proof sketch\n")),
            "proof obligations": (None, PKG_OK.replace("## Proof\n", "## Proof obligations\n")),
        }
        for why, (pmap, pkg) in bad.items():
            f = self.run_case(pmap=pmap, files={"PROOF_PACKAGE_thm.md": pkg or PKG_OK})
            self.assertIn("replacement_evidence_invalid", ids(f, "FAIL"), why)
            self.assertIn("result_missing", ids(f, "FAIL"), why)
        nested = self.run_case(pmap=schema_map(ob="pkgs/PROOF_PACKAGE_thm.md#O3"),
                               files={"pkgs/PROOF_PACKAGE_thm.md": PKG_OK})
        self.assertEqual(core_fails(nested), [])

    CITED = PRE + THM.replace(r"Combining Lemma~\ref{lem:dev} with a union bound",
                              r"Theorem~2 of \citet{hoeffding1963} and a union bound") + END
    OK_LOCK = LOCK_HEAD + "| thm1:hoeffding | paper:hoeffding1963#thm2 | load_bearing | independently_checked |\n"

    def cite_case(self, lock, after=None):
        pmap = {"replacements": {"lem:dev": {"by": "citation", "target": "thm1:hoeffding",
                                             "package_obligation": "PROOF_PACKAGE_thm.md#O3"}}}
        return self.run_case(after=after or self.CITED, pmap=pmap, lock=lock)

    def test_citation_needs_a_lock(self):
        f = self.cite_case(None)
        self.assertIn("replacement_lock_unchecked", ids(f, "FAIL"))
        self.assertIn("result_missing", ids(f, "FAIL"))

    def test_citation_lock_rows(self):
        ok = self.OK_LOCK
        self.assertEqual(actionable(self.cite_case(ok)), [])
        history = (LOCK_HEAD + "| thm1:hoeffding | paper:hoeffding1963#thm2 | attribution | source_checked |\n"
                   + ok.split("\n", 2)[2])
        self.assertEqual(core_fails(self.cite_case(history)), [])
        for why, lock in {
            "site absent": LOCK_HEAD + "| thm9:other | paper:hoeffding1963#thm2 | load_bearing | x |\n",
            "same paper, other site": LOCK_HEAD + "| supp:hoeff | paper:hoeffding1963#thm2 | load_bearing | x |\n",
            "inadmissible purpose": LOCK_HEAD + "| thm1:hoeffding | paper:hoeffding1963#thm2 | attribution | x |\n",
        }.items():
            f = self.cite_case(lock)
            self.assertIn("replacement_lock_invalid", ids(f, "FAIL"), why)
        uncited = self.CITED.replace(r"\citet{hoeffding1963}", "Hoeffding (1963)")
        f = self.cite_case(ok, after=uncited)
        self.assertEqual(core_fails(f), [])
        self.assertIn("replacement_use_unverified", ids(f, "REVIEW"))
        macro = self.CITED.replace(r"\citet{hoeffding1963}", r"\mycite{hoeffding1963}")
        self.assertIn("replacement_use_unverified", ids(self.cite_case(ok, after=macro), "REVIEW"))
        for extra in ("| thm1:hoeffding | paper:bennett1962#thm1 | standard_tool | source_checked |\n",
                      "| thm1:hoeffding | paper:hoeffding1963#thm9 | standard_tool | source_checked |\n"):
            f = self.cite_case(ok + extra)
            self.assertEqual(core_fails(f), [])
            self.assertTrue(any("several references" in x.message for x in f if x.id == "replacement_use_unverified"))

    def test_lock_row_needs_a_usable_reference(self):
        blank = LOCK_HEAD + "| thm1:hoeffding | | load_bearing | independently_checked |\n"
        nocol = ("| Citation site | Citation purpose | Verification level at decision |\n|---|---|---|\n"
                 "| thm1:hoeffding | load_bearing | independently_checked |\n")
        for lock in (blank, nocol):
            uncited = self.CITED.replace(r"\citet{hoeffding1963}", "the classical bound")
            self.assertIn("replacement_lock_invalid", ids(self.cite_case(lock, after=uncited), "FAIL"))

    def test_only_real_citations_in_the_full_proof_count(self):
        for cmd in (r"\nocite{hoeffding1963}", r"\citejunk{hoeffding1963}", r"\verb|\cite{hoeffding1963}|",
                    r"\citeauthor{hoeffding1963}"):
            f = self.cite_case(self.OK_LOCK, after=self.CITED.replace(r"\citet{hoeffding1963}", cmd))
            self.assertEqual(core_fails(f), [], cmd)
            self.assertIn("replacement_use_unverified", ids(f, "REVIEW"), cmd)
        sketch = self.CITED.replace(r"Theorem~2 of \citet{hoeffding1963}", "the classical bound").replace(
            r"\begin{proof}[Proof of Theorem~\ref{thm:main}]",
            r"\begin{proof}[Proof sketch of Theorem~\ref{thm:main}]By \citet{hoeffding1963}.\end{proof}" "\n"
            r"\begin{proof}[Proof of Theorem~\ref{thm:main}]")
        self.assertIn("replacement_use_unverified", ids(self.cite_case(self.OK_LOCK, after=sketch), "REVIEW"))

    def test_schema_name_must_be_the_tool(self):
        for other in ("the Hoeffding decomposition", "Hoeffding's decomposition", "Hoeffding~decomposition"):
            dec = self.AFTER.replace("Hoeffding's inequality", other)
            self.assertIn("replacement_use_unverified", ids(self.run_case(after=dec), "REVIEW"), other)

    def test_lock_and_citation_must_be_active(self):
        for wrap in ("<!--\n{}-->\n", "```\n{}```\n", "   ~~~md\n{}   ~~~\n"):
            f = self.cite_case(wrap.format(self.OK_LOCK))
            self.assertIn("replacement_lock_invalid", ids(f, "FAIL"), wrap)
        dead = self.CITED.replace(r"Theorem~2 of \citet{hoeffding1963}",
                                  r"\iftrue the classical bound\else \citet{hoeffding1963}\fi")
        self.assertIn("replacement_use_unverified", ids(self.cite_case(self.OK_LOCK, after=dead), "REVIEW"))
        live = self.CITED.replace(r"Theorem~2 of \citet{hoeffding1963}",
                                  r"\iffalse the classical bound\else \citet{hoeffding1963}\fi")
        self.assertEqual(actionable(self.cite_case(self.OK_LOCK, after=live)), [])

    def test_one_reference_with_two_purposes(self):
        two = self.OK_LOCK + "| thm1:hoeffding | paper:hoeffding1963#thm2 | standard_tool | source_checked |\n"
        f = self.cite_case(two)
        self.assertEqual(core_fails(f), [])
        self.assertTrue(any("more than one purpose" in x.message for x in f if x.id == "replacement_use_unverified"))

    LEM_A = r"""
\begin{lemma}\label{lem:a}For every $t>0$, $a_t \le 1$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:a}]Direct.\end{proof}
"""
    LEM_B = r"""
\begin{lemma}\label{lem:b}For every $t>0$, $b_t \le 2$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:b}]By Lemma~\ref{lem:a}, $b_t \le a_t + 1$.\end{proof}
"""
    CHAIN = PRE + r"All proofs are in the Appendix." + "\n" + THM.replace(
        r"Combining Lemma~\ref{lem:dev}", r"Combining Lemma~\ref{lem:b}") + APP_HEAD + LEM_A + LEM_B + END

    def test_replacement_chain_must_be_traced(self):
        lem_n = r"""
\begin{lemma}\label{lem:n}For every $t>0$, $b_t \le 2$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:n}]By Hoeffding's inequality, $b_t \le 2$.\end{proof}
"""
        after = PRE + r"All proofs are in the Appendix." + "\n" + THM.replace(
            r"Combining Lemma~\ref{lem:dev}", r"Combining Lemma~\ref{lem:n}") + APP_HEAD + lem_n + END
        pmap = {"replacements": {"lem:b": {"by": "label", "target": "lem:n"},
                                 "lem:a": {"by": "schema", "target": "Hoeffding",
                                           "package_obligation": "PROOF_PACKAGE_thm.md#O3"}}}
        f = self.run_case(before=self.CHAIN, after=after, pmap=pmap)
        self.assertIn("replacement_chain_untraced", ids(f, "FAIL"))
        lem_c = r"""
\begin{lemma}\label{lem:c}For every $t>0$, $a_t \le 1$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:c}]Direct.\end{proof}
"""
        traced = after.replace(lem_n, lem_c + lem_n.replace("By Hoeffding's inequality", r"By Lemma~\ref{lem:c}"))
        pmap = {"replacements": {"lem:b": {"by": "label", "target": "lem:n"},
                                 "lem:a": {"by": "label", "target": "lem:c"}}}
        f = self.run_case(before=self.CHAIN, after=traced, pmap=pmap)
        self.assertEqual(core_fails(f), [])


class ReplacementProofTest(unittest.TestCase):
    """A replacement must not discard a proof, and conflicting or rejected actions cannot vouch."""
    NEW = r"""
\begin{lemma}\label{lem:new}
Under Assumption~\ref{ass:tail}, for every $t>0$,
\[ P(|\bar X - \mu| > t) \le 2e^{-nt^2/2}. \]
\end{lemma}
"""
    NEW_PROOF = "\\begin{proof}[Proof of Lemma~\\ref{lem:new}]By the Chernoff bound.\\end{proof}\n"

    def after(self, unit):
        return PRE + r"All proofs are in the Appendix." + "\n" + THM.replace("lem:dev", "lem:new") + APP_HEAD + unit + END

    def run_map(self, pmap, after=None, before=ABASE):
        return Case(before, after or self.after(self.NEW), pmap=pmap,
                    files={"PROOF_PACKAGE_thm.md": PKG_OK}).run()

    def test_label_replacement_keeps_the_proof(self):
        pmap = {"replacements": {"lem:dev": {"by": "label", "target": "lem:new"}}}
        f = self.run_map(pmap)
        self.assertTrue(any("has no proof" in x.message for x in f if x.id == "replacement_invalid"))
        self.assertIn("result_missing", ids(f, "FAIL"))
        self.assertEqual(core_fails(self.run_map(pmap, after=self.after(self.NEW + self.NEW_PROOF))), [])

    def test_inactive_or_empty_proof_does_not_count(self):
        pmap = {"replacements": {"lem:dev": {"by": "label", "target": "lem:new"}}}
        for proof in ("\\iffalse\n" + self.NEW_PROOF + "\\fi\n",
                      "\\begin{comment}\n" + self.NEW_PROOF + "\\end{comment}\n",
                      "\\begin{proof}[Proof of Lemma~\\ref{lem:new}]\n\\end{proof}\n",
                      "\\begin{proof}[Proof of Lemma~\\ref{lem:new}]\\iffalse argument\\fi\\end{proof}\n",
                      "\\begin{proof}[Proof of Lemma~\\ref{lem:new}]\\iftrue \\else argument\\fi\\end{proof}\n",
                      "\\begin{proof}[Proof of Lemma~\\ref{lem:new}]\\begin{comment}argument\\end{comment}"
                      "\\end{proof}\n"):
            f = self.run_map(pmap, after=self.after(self.NEW + proof))
            self.assertTrue(any("has no proof" in x.message for x in f if x.id == "replacement_invalid"), proof)

    def test_proof_held_at_a_relocation_target_counts(self):
        main_j = r"\begin{lemma}\label{lem:j}Under Assumption~\ref{ass:tail}, $P(|\bar X-\mu|>t)\le 2e^{-nt^2/2}$." \
            r"\end{lemma}" + "\n"
        rest = r"\begin{lemma}\label{lem:jS}Under Assumption~\ref{ass:tail}, $P(|\bar X-\mu|>t)\le 2e^{-nt^2/2}$." \
            r"\end{lemma}" + "\n"
        full = r"\begin{proof}[Proof of Lemma~\ref{lem:jS}]By the Chernoff bound.\end{proof}" + "\n"
        sketch = r"\begin{proof}[Proof sketch of Lemma~\ref{lem:jS}]By the Chernoff bound.\end{proof}" + "\n"
        pmap = {"replacements": {"lem:dev": {"by": "label", "target": "lem:j"}}, "relocations": {"lem:j": "lem:jS"}}

        def after(held):
            return PRE + main_j + THM.replace("lem:dev", "lem:j") + APP_HEAD + rest + held + END
        ok = self.run_map(pmap, after=after(full))
        self.assertNotIn("replacement_invalid", ids(ok, "FAIL"))
        self.assertNotIn("result_missing", ids(ok, "FAIL"))
        self.assertNotIn("map_malformed", ids(ok, "FAIL"))
        bad = self.run_map(pmap, after=after(sketch))
        self.assertTrue(any("has no proof" in x.message for x in bad if x.id == "replacement_invalid"))

    def test_inactive_use_is_no_use(self):
        pmap = {"replacements": {"lem:dev": {"by": "label", "target": "lem:new"}}}
        after = self.after(self.NEW + self.NEW_PROOF).replace(
            r"Combining Lemma~\ref{lem:new} with", r"\iffalse Lemma~\ref{lem:new}\fi Combining a bound with")
        f = self.run_map(pmap, after=after)
        self.assertTrue(any("does not use" in x.message for x in f if x.id == "replacement_invalid"))
        # an active sketch citing the successor does not revive the inactive reference in the full proof
        both = after.replace(r"\begin{proof}[Proof of Theorem~\ref{thm:main}]",
                             r"\begin{proof}[Proof sketch of Theorem~\ref{thm:main}]By Lemma~\ref{lem:new}.\end{proof}"
                             "\n" r"\begin{proof}[Proof of Theorem~\ref{thm:main}]")
        self.assertNotEqual(both, after)
        f = self.run_map(pmap, after=both)
        self.assertTrue(any("does not use" in x.message for x in f if x.id == "replacement_invalid"))

    def test_statement_reference_is_no_proof_dependency(self):
        after = self.after(self.NEW + self.NEW_PROOF).replace(
            r"Combining Lemma~\ref{lem:new} with", r"\iffalse Lemma~\ref{lem:new}\fi Combining a bound with").replace(
            r"\end{theorem}", r"See also Lemma~\ref{lem:new}.\end{theorem}", 1)
        d = tempfile.TemporaryDirectory()
        try:
            path = Path(d.name) / "main.tex"
            path.write_text(after, encoding="utf-8")
            u = tpc.index_side(path, None, "none").units["thm:main"]
        finally:
            d.cleanup()
        self.assertIn("lem:new", u.refs)
        self.assertNotIn("lem:new", u.depends_on)
        self.assertNotIn("lem:new", " ".join(u.full_proofs).replace("\u00b7", ""))

    def test_relocated_consumer_uses_the_replacement(self):
        pmap = {"replacements": {"lem:dev": {"by": "label", "target": "lem:new"}}, "relocations": {"thm:main": "thm:s"}}
        stmt = r"""
\begin{theorem}\label{thm:main}
Under Assumption~\ref{ass:tail}, with probability at least $1-\delta$,
\[ \|\hat\theta - \theta\| \le C\sqrt{\log(1/\delta)/n}. \]
\end{theorem}
"""
        held = stmt.replace("thm:main", "thm:s").replace(r"\begin{theorem}", r"\begin{theorem}", 1) + \
            r"\begin{proof}[Proof of Theorem~\ref{thm:s}]Combining Lemma~\ref{lem:new} with a union bound gives " \
            r"the claim.\end{proof}" + "\n"
        after = PRE + stmt + APP_HEAD + self.NEW + self.NEW_PROOF + held + END
        f = self.run_map(pmap, after=after)
        self.assertNotIn("replacement_invalid", ids(f, "FAIL"))
        self.assertNotIn("result_missing", ids(f, "FAIL"))

    def test_a_replacement_cannot_hide_a_rename(self):
        pmap = {"replacements": {"lem:dev": {"by": "label", "target": "lem:new"}}, "renames": {"lem:dev": "lem:new"}}
        f = self.run_map(pmap, after=self.after(self.NEW + self.NEW_PROOF))
        self.assertIn("map_malformed", ids(f, "FAIL"))
        self.assertIn("replacement_invalid", ids(f, "FAIL"))

    def test_cut_and_replacement_conflict(self):
        unused = ABASE.replace(END, r"\begin{lemma}\label{lem:side}A side fact, $e \le f$.\end{lemma}"
                               r"\begin{proof}[Proof of Lemma~\ref{lem:side}]Direct.\end{proof}" + END)
        pmap = {"cuts": {"lem:side": "unused"}, "replacements": {"lem:side": {
            "by": "schema", "target": "Hoeffding", "package_obligation": "PROOF_PACKAGE_thm.md#O3"}}}
        f = self.run_map(pmap, before=unused, after=ABASE)
        self.assertIn("map_malformed", ids(f, "FAIL"))
        self.assertIn("result_missing", ids(f, "FAIL"))

    def test_merge_into_an_unproved_result_fails(self):
        chain = ReplacementTest.CHAIN
        merged = PRE + r"All proofs are in the Appendix." + "\n" + THM.replace("lem:dev", "lem:m") + APP_HEAD + \
            r"\begin{lemma}\label{lem:m}For every $t>0$, $b_t \le 2$.\end{lemma}" + END
        pmap = {"replacements": {"lem:a": {"by": "label", "target": "lem:m"},
                                 "lem:b": {"by": "label", "target": "lem:m"}}}
        f = self.run_map(pmap, before=chain, after=merged)
        bad = {x.evidence["result"] for x in f if x.id == "replacement_invalid" and "has no proof" in x.message}
        self.assertEqual(bad, {"lem:a", "lem:b"})

    def test_rejected_downstream_replacement_rejects_its_chain(self):
        lem_c = r"""
\begin{lemma}\label{lem:c}For every $t>0$, $a_t \le 1$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:c}]Direct.\end{proof}
"""
        lem_n = r"\begin{lemma}\label{lem:n}By Lemma~\ref{lem:c}, $b_t \le 2$.\end{lemma}" + "\n"   # no proof
        after = PRE + r"All proofs are in the Appendix." + "\n" + THM.replace("lem:dev", "lem:n") + APP_HEAD + \
            lem_c + lem_n + END
        for order in ((("lem:a", "lem:c"), ("lem:b", "lem:n")), (("lem:b", "lem:n"), ("lem:a", "lem:c"))):
            pmap = {"replacements": {o: {"by": "label", "target": t} for o, t in order}}
            f = self.run_map(pmap, before=ReplacementTest.CHAIN, after=after)
            chained = {x.evidence["result"] for x in f if x.id == "replacement_chain_untraced"}
            self.assertEqual(chained, {"lem:a"}, order)
            self.assertTrue(any(x.evidence.get("result") == "lem:b" and "has no proof" in x.message
                                for x in f if x.id == "replacement_invalid"))


class SchemaWhitelistSyncTest(unittest.TestCase):
    """rules.SCHEMA_WHITELIST must match proof-strategy.md's closed list, bullet for bullet."""

    def test_every_bullet_and_name_agree(self):
        import theory_polish_check_rules as rules
        text = (HERE.parent.parent / "proof-strategy.md").read_text(encoding="utf-8")
        sec = text.split("### Graduate-core citation-exempt schemas", 1)[1].split("Everything outside this list", 1)
        bullets = [ln for ln in sec[0].splitlines() if ln.startswith("- ")]
        excluded = [ln for ln in sec[1].split("\n\n", 2)[1].splitlines() if ln.startswith("- ")]
        self.assertEqual((len(bullets), len(excluded)), (9, 10))
        self.assertEqual(set(rules.SCHEMA_WHITELIST), {
            "Borel-Cantelli", "Weak law of large numbers", "Classical CLT", "Continuous mapping theorem",
            "Slutsky", "Portmanteau", "Delta method", "Glivenko-Cantelli", "Hoeffding", "Bernstein", "Doob"})
        owner = {}
        for canon, spec in rules.SCHEMA_WHITELIST.items():
            for a in spec["aliases"] + [canon]:
                self.assertIn(owner.setdefault(tpc._schema_norm(a), canon), (canon,), a)
        for name in ("Skorohod representation", "Talagrand", "Donsker", "chaining", "Fano", "Le Cam", "Assouad",
                     "Bernstein-von Mises", "Lindeberg-Feller CLT", "triangular array CLT", "CLT",
                     "functional delta method", "Glivenko-Cantelli class", "bracketing"):
            self.assertIsNone(tpc.schema_canonical(name), name)
        anchors = [v["anchor"] for v in rules.SCHEMA_WHITELIST.values()]
        for a in anchors:
            self.assertTrue(any(a in b for b in bullets), a)
        for b in bullets:
            self.assertTrue(any(a in b for a in anchors), b)
        for b in excluded:
            self.assertIsNone(tpc.schema_canonical(b[2:].strip()), b)


class RefKindTest(unittest.TestCase):
    def fails(self, text, draft=False, supp=None, mode=None):
        d = tempfile.TemporaryDirectory()
        try:
            r = Path(d.name)
            (r / "main.tex").write_text(text, encoding="utf-8")
            sp = None
            if supp is not None:
                sp = r / "supp.tex"
                sp.write_text(supp, encoding="utf-8")
            if draft:
                f, _ = tpc.run_check(None, r / "main.tex", None, sp, mode)
            else:
                (r / "b.tex").write_text(text, encoding="utf-8")
                f, _ = tpc.run_check(r / "b.tex", r / "main.tex", None, None, mode)
            return [x for x in f if x.id == "ref_type_mismatch"]
        finally:
            d.cleanup()

    def with_text(self, sentence):
        return BASE.replace(r"\begin{lemma}\label{lem:dev}", sentence + "\n" + r"\begin{lemma}\label{lem:dev}")

    def test_wrong_kind_fails_in_both_modes(self):
        for draft in (False, True):
            self.assertEqual(len(self.fails(self.with_text(r"See Theorem~\ref{lem:dev}."), draft)), 1)
        self.assertEqual(len(self.fails(self.with_text(r"See Lemmas~\ref{thm:main}."))), 1)
        self.assertEqual(len(self.fails(self.with_text(r"See Theorem~\ref*{lem:dev}."))), 1)
        self.assertEqual(self.fails(BASE), [])

    def test_right_kind_and_skipped_forms(self):
        for ok in (r"See Lemmas~\ref{lem:dev}.", r"Theorem 1 and Lemma~\ref{lem:dev}.",
                   r"See Theorem~\cref{lem:dev}.", r"See Theorem~\autoref{lem:dev}.",
                   r"See Theorem~\eqref{lem:dev}.", r"See \verb|Theorem~\ref{lem:dev}|.",
                   r"Theorems~\ref{thm:main} and~\ref{lem:dev}.", r"Theorem \verb|x| \ref{lem:dev}."):
            self.assertEqual(self.fails(self.with_text(ok)), [], ok)

    def test_inactive_text_is_not_read(self):
        for inactive in (r"\newcommand{\badref}{Theorem~\ref{lem:dev}}",
                         r"\NewDocumentCommand{\badref}{}{Theorem~\ref{lem:dev}}",
                         r"\def\badref{Theorem~\ref{lem:dev}}",
                         "\\iffalse\nTheorem~\\ref{lem:dev}\n\\fi"):
            self.assertEqual(self.fails(self.with_text(inactive)), [], inactive)
        self.assertEqual(len(self.fails(self.with_text(r"\newcommand{\x}{y} See Theorem~\ref{lem:dev}."))), 1)
        # a \label inside verbatim does not make the target ambiguous
        hidden = self.with_text(r"See Theorem~\ref{lem:dev}. \verb|\label{lem:dev}|")
        self.assertEqual(len(self.fails(hidden)), 1)
        # a theorem declaration inside a comment environment does not change the printed kind
        decl = BASE.replace(r"\begin{document}", r"\begin{document}\begin{comment}\newtheorem{lemma}{Theorem}"
                            r"\end{comment}")
        self.assertEqual(self.fails(decl), [])
        # A heading declared only inside inactive text is no printed heading: no hard FAIL from it.
        only = BASE.replace(r"\newtheorem{lemma}{Lemma}", "").replace(
            r"\begin{document}", r"\begin{document}\begin{comment}\newtheorem{lemma}{Theorem}\end{comment}")
        self.assertEqual(self.fails(only), [])

    def test_inactive_units_and_live_branches(self):
        twin = BASE.replace(END, r"\begin{comment}\begin{theorem}\label{lem:dev}X\end{theorem}\end{comment}" + END)
        self.assertEqual(self.fails(twin, draft=True), [])
        self.assertEqual(self.fails(twin), [])
        self.assertEqual(len(self.fails(self.with_text("\\iffalse Unused \\else Theorem~\\ref{lem:dev}\\fi"))), 1)
        self.assertEqual(self.fails(self.with_text("\\iftrue Lemma~\\ref{lem:dev}\\else Theorem~\\ref{lem:dev}\\fi")), [])
        self.assertEqual(self.fails(self.with_text("\\iftrue \\iffalse Theorem~\\ref{lem:dev}\\fi \\fi"), draft=True), [])
        self.assertEqual(len(self.fails(self.with_text("\\iftrue \\iftrue Theorem~\\ref{lem:dev}\\fi \\fi"))), 1)
        self.assertEqual(len(self.fails(self.with_text("\\newcommand{\\hi}{ok}\n{Theorem~\\ref{lem:dev}}"))), 1)
        self.assertEqual(len(self.fails(self.with_text("\\NewDocumentCommand{\\hi}{m}{#1}\n{Theorem~\\ref{lem:dev}}"))), 1)

    def test_reported_line_is_the_source_line(self):
        f = self.fails(self.with_text(r"See Theorem~\ref{lem:dev}."))
        line = self.with_text(r"See Theorem~\ref{lem:dev}.").split("\n").index(r"See Theorem~\ref{lem:dev}.") + 1
        self.assertEqual(f[0].evidence["line"], line)

    def test_ambiguous_targets_are_skipped(self):
        dup = self.with_text(r"See Theorem~\ref{lem:dev}.").replace(
            END, r"\begin{remark}\label{lem:dev}A note.\end{remark}" + END)
        self.assertEqual(self.fails(dup), [])
        custom = (PRE.replace(r"\newtheorem{lemma}{Lemma}", r"\newtheorem{keylem}{Key Lemma}")
                  + LEM.replace("{lemma}", "{keylem}") + THM + END)
        self.assertEqual(self.fails(custom.replace("Combining Lemma", "Combining Theorem")), [])

    def test_separate_documents_have_separate_namespaces(self):
        supp = PRE + r"\begin{theorem}\label{lem:dev}A restated result, $x \le y$.\end{theorem}" + END
        text = self.with_text(r"See Lemma~\ref{lem:dev}.")
        self.assertEqual(self.fails(text, draft=True, supp=supp, mode="separate-self-contained"), [])
        bad = supp.replace(END, r"By Lemma~\ref{lem:dev}." + END)
        f = self.fails(text, draft=True, supp=bad, mode="separate-self-contained")
        self.assertEqual([x.evidence["role"] for x in f], ["supplement"])


class SeparateIndexingTest(unittest.TestCase):
    """Why stat-theory-polish runs proof_index.py per document for a separate supplement: a label
    reused in the other document can hide a cycle. Indexed alone, the main document shows it."""

    def test_cycle_found_when_the_main_document_is_indexed_alone(self):
        import proof_index as pi
        cyc = PRE + r"""
\begin{lemma}\label{lem:x}$a \le b$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:x}]By Lemma~\ref{lem:y}.\end{proof}
\begin{lemma}\label{lem:y}$b \le c$.\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:y}]By Lemma~\ref{lem:x}.\end{proof}
""" + END
        d = tempfile.TemporaryDirectory()
        try:
            r = Path(d.name)
            (r / "main.tex").write_text(cyc, encoding="utf-8")
            out = r / "idx.json"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                pi.main(["--main", str(r / "main.tex"), "--json-out", str(out)])
            found = [f["id"] for f in json.loads(out.read_text(encoding="utf-8"))["findings"]]
            self.assertIn("dependency_cycle", found)
        finally:
            d.cleanup()


class CountedScopeTest(unittest.TestCase):
    SETUP = "\n" + r"\section{Setup}\label{s:setup}" + "\nWe observe $n$ draws.\n"
    RES = "\n" + r"\section{Results}\label{s:res}" + "\n"

    def review(self, before, after):
        return [x for x in Case(before, after).run() if x.id == "counted_scope_changed"]

    def test_section_leaving_the_counted_region(self):
        before = PRE + self.SETUP + LEM + self.RES + THM + END
        after = PRE + self.SETUP + self.RES + LEM + THM + END
        f = self.review(before, after)
        self.assertEqual(len(f), 1)
        self.assertIn("s:setup", f[0].evidence["sections"])

    def test_prose_moved_into_an_uncounted_section(self):
        extra = " The deviation bound below is the key input to the rate, and we use it twice." * 3
        before = PRE + self.SETUP + self.RES + LEM.replace("which gives the claim.", "which gives the claim." + extra) \
            + THM + END
        after = PRE + self.SETUP.replace("draws.", "draws." + extra) + self.RES + LEM + THM + END
        f = self.review(before, after)
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].evidence["sections"], [])

    def test_repeated_titles_stay_distinct(self):
        a = "\n" + r"\section{A}" + "\n"
        before = PRE + a + LEM + a + THM + END
        after = PRE + a + "Extra prose. " * 40 + a + LEM + THM + END
        f = self.review(before, after)
        self.assertEqual(len(f), 1)
        self.assertIn("title:a#1", f[0].evidence["sections"])

    def test_membership_change_without_uncounted_growth(self):
        intro = "\n" + r"\section{Introduction}\label{s:intro}" + "\n" + "Context and motivation here. " * 6
        before = PRE + intro + self.SETUP + LEM + self.RES + THM + END
        after = PRE + intro.replace("Context and motivation here. " * 6, "Context.") + self.SETUP + self.RES + LEM \
            + THM + END
        f = self.review(before, after)
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].evidence["sections"], ["s:setup"])
        self.assertLess(f[0].evidence["uncounted_after"], f[0].evidence["uncounted_before"])

    def test_added_section_is_reported(self):
        base = PRE + self.SETUP + self.RES + LEM + THM + END
        f = self.review(base, base.replace(self.RES, self.RES.replace("s:res", "s:res2")))
        self.assertEqual(f[0].evidence["added"], ["s:res2"])

    def test_unchanged_scope_is_silent(self):
        base = PRE + self.SETUP + self.RES + LEM + THM + END
        self.assertEqual(self.review(base, base.replace("which gives the claim.", "which gives it.")), [])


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
        # The specific pointer covers the discussion section only, not the proofs section.
        flagged = [x.evidence.get("section") for x in f if x.id == "section_pointer_unverified"]
        self.assertEqual(flagged, ["app:proofs"])
        both = pointed.replace("Other noise models", "All proofs are in the Appendix. Other noise models")
        self.assertNotIn("section_pointer_unverified", ids(Case(BASE, both).run(), "REVIEW"))

    def test_main_text_prose_use_reaches_an_appendix_lemma(self):
        cited = BASE.replace(r"\begin{lemma}\label{lem:dev}",
                             r"All proofs are in the Appendix; by Lemma~\ref{lem:side}, $c \le d$." "\n"
                             r"\begin{lemma}\label{lem:dev}").replace(END, APPX + END)
        f = Case(BASE, cited).run()
        self.assertNotIn("supplement_orphan_unit", ids(f, "FAIL"))

    EXT = ("\n" + r"\section{Heavy tails}\label{app:ext}" + "\n"
           r"\begin{lemma}\label{lem:heavy}Under a fourth moment, $g \le h$.\end{lemma}"
           r"\begin{proof}[Proof of Lemma~\ref{lem:heavy}]By Markov's inequality.\end{proof}" + "\n")

    def test_announced_extension_is_reached_and_listed(self):
        g = self.USED.replace(r"\begin{lemma}\label{lem:dev}",
                              r"All proofs are in the Appendix; heavy tails are treated in "
                              r"Appendix~\ref{app:ext}." "\n" r"\begin{lemma}\label{lem:dev}")
        f = Case(BASE, g.replace(END, self.EXT + END)).run()
        self.assertNotIn("supplement_orphan_unit", ids(f, "FAIL"))
        self.assertIn("announced_extension", ids(f, "REVIEW"))     # the author must want it
        self.assertNotIn("extension_before_proofs", ids(f, "CANDIDATE"))
        before = g.replace(r"\appendix", r"\appendix" + self.EXT)
        self.assertIn("extension_before_proofs", ids(Case(BASE, before).run(), "CANDIDATE"))
        unnamed = self.USED.replace(r"\begin{lemma}\label{lem:dev}", self.GLOBAL).replace(END, self.EXT + END)
        self.assertIn("supplement_orphan_unit", ids(Case(BASE, unnamed).run(), "FAIL"))

    def test_global_pointer_is_scoped_to_its_zone(self):
        supp_word = self.USED.replace(r"\begin{lemma}\label{lem:dev}",
                                      r"All proofs are in the Supplementary Material." "\n"
                                      r"\begin{lemma}\label{lem:dev}")
        # Only an appendix exists, so "Supplementary Material" can only name it.
        self.assertNotIn("section_pointer_unverified", ids(Case(BASE, supp_word).run(), "REVIEW"))
        supp = PRE + r"\section{Extra}\label{s:extra}Further simulations." + END
        c = Case(BASE, supp_word, before_supp=PRE + END, after_supp=supp, mode="linked-appendix")
        flagged = [x.evidence.get("section") for x in c.run() if x.id == "section_pointer_unverified"]
        self.assertIn("app:proofs", flagged)       # the sentence names the supplement, not the appendix
        self.assertIn("s:extra", flagged)          # empirical section: no main-line content, no pointer

    def test_per_result_pointer_credits_that_proof_chain_only(self):
        per = self.USED.replace(r"\begin{lemma}\label{lem:dev}",
                                r"The proof of Theorem~\ref{thm:main} is in the Appendix." "\n"
                                r"\begin{lemma}\label{lem:dev}")
        moved = per.replace(THM, THM.split(r"\begin{proof}")[0]).replace(
            r"\section{Proofs}\label{app:proofs}",
            r"\section{Proofs}\label{app:proofs}" + "\n" + THM.split(r"\end{theorem}")[1].replace(
                "with a union bound", r"and Lemma~\ref{lem:side} with a union bound"))
        f = Case(BASE, moved).run()
        self.assertNotIn("section_pointer_unverified", ids(f, "REVIEW"))
        self.assertNotIn("supplement_orphan_unit", ids(f, "FAIL"))
        f = Case(BASE, moved.replace(END, self.DISC + END)).run()
        flagged = [x.evidence.get("section") for x in f if x.id == "section_pointer_unverified"]
        self.assertEqual(flagged, ["app:disc"])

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


def draft(main, supp=None, mode=None, pmap=None, register=None, **kw):
    with tempfile.TemporaryDirectory() as d:
        r = Path(d)
        m = r / "main.tex"
        m.write_text(main, encoding="utf-8")
        s = None
        if supp is not None:
            s = r / "supp.tex"
            s.write_text(supp, encoding="utf-8")
        mp = None
        if pmap is not None:
            mp = r / "map.json"
            mp.write_text(json.dumps(pmap), encoding="utf-8")
        reg = None
        if register is not None:
            reg = r / "reg.md"
            reg.write_text(register, encoding="utf-8")
        f, ctx = tpc.run_check(None, m, None, s, mode, mp, reg, **kw)
        return f, ctx


class DraftModeTest(unittest.TestCase):
    def test_clean_draft_passes_with_length_info(self):
        f, ctx = draft(BASE)
        self.assertEqual(ids(f, "FAIL"), [])
        self.assertIn("theory_length", ids(f, "INFO"))
        self.assertTrue(ctx["draft"])
        self.assertNotIn("theory_length_grew", ids(f, "FAIL"))

    def test_side_branch_fails_in_a_draft(self):
        f, _ = draft(BASE.replace(END, APPX + END))
        self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))

    def test_style_signals_in_a_draft(self):
        f, _ = draft(BASE.replace("Combining Lemma", "Clearly, combining Lemma"))
        self.assertIn("hedge_present", ids(f, "CANDIDATE"))
        self.assertEqual(ids(f, "FAIL"), [])

    def test_roadmap_and_recap(self):
        def run(proof):
            return ids(draft(BASE.replace("Combining Lemma~\\ref{lem:dev} with a union bound gives the claim.",
                                          proof))[0], "CANDIDATE")
        self.assertIn("proof_roadmap_opener",
                      run(r"The proof proceeds in three steps. Combining Lemma~\ref{lem:dev} gives the claim."))
        self.assertIn("proof_roadmap_opener", run(r"We first sketch the argument. By Lemma~\ref{lem:dev}, done."))
        self.assertNotIn("proof_roadmap_opener",
                         run(r"It suffices to prove \eqref{eq:mgf}. By Lemma~\ref{lem:dev}, it holds."))
        self.assertNotIn("proof_roadmap_opener",
                         run(r"We first outline the construction of $\hat\theta$. By Lemma~\ref{lem:dev}, done."))
        self.assertIn("proof_recap_close",
                      run(r"By Lemma~\ref{lem:dev}, the bound holds. In summary, we have shown the claim."))
        self.assertNotIn("proof_recap_close",
                         run(r"By Lemma~\ref{lem:dev}, combining the two bounds, we have shown the claim."))

    def test_draft_map_takes_only_relocations(self):
        f, _ = draft(BASE, pmap={"renames": {"thm:main": "thm:x"}})
        self.assertIn("map_malformed", ids(f, "FAIL"))
        f, _ = draft(BASE, pmap={"relocations": {}})
        self.assertNotIn("map_malformed", ids(f, "FAIL"))

    def test_before_supplement_needs_before_main(self):
        with self.assertRaises(ValueError):
            tpc.run_check(None, Path("x.tex"), Path("y.tex"), Path("z.tex"))
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = tpc.main(["--after-main", "nope.tex", "--before-supplement", "nope2.tex"])
        self.assertEqual(code, 2)

    MAIN_S = BASE.replace(THM, THM.split(r"\begin{proof}")[0]).replace(
        r"\begin{lemma}\label{lem:dev}", r"All proofs are in the Supplementary Material." "\n"
        r"\begin{lemma}\label{lem:dev}")
    SUPP_S = PRE + (r"\section{Proof of Theorem 1}\label{s:thm1}"
                    r"\begin{theorem}\label{thm:main-S}Under Assumption~\ref{ass:tail}, with probability at "
                    r"least $1-\delta$, \[ \|\hat\theta - \theta\| \le C\sqrt{\log(1/\delta)/n}. \]\end{theorem}"
                    r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]By Lemma~\ref{lem:aux}, done.\end{proof}"
                    r"\begin{lemma}\label{lem:aux}Under Assumption~\ref{ass:tail}, $a \le b$.\end{lemma}"
                    r"\begin{proof}[Proof of Lemma~\ref{lem:aux}]Direct.\end{proof}") + END

    def test_separate_supplement_needs_relocation_links(self):
        f, _ = draft(self.MAIN_S, self.SUPP_S)
        self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))     # no link from main to the restatement
        self.assertIn("relocation_suspected", ids(f, "REVIEW"))
        f, _ = draft(self.MAIN_S, self.SUPP_S, pmap={"relocations": {"thm:main": "supplement:thm:main-S"}})
        self.assertEqual(ids(f, "FAIL"), [])
        self.assertNotIn("section_pointer_unverified", ids(f, "REVIEW"))

    def test_relocation_endpoints_validated(self):
        f, _ = draft(self.MAIN_S, self.SUPP_S, pmap={"relocations": {
            "thm:main": "supplement:thm:main-S", "lem:dev": "supplement:thm:main-S"}})
        self.assertIn("map_malformed", ids(f, "FAIL"))               # two sources, one target
        f, _ = draft(self.MAIN_S, self.SUPP_S, pmap={"relocations": {
            "supplement:lem:aux": "supplement:thm:main-S"}})
        self.assertIn("map_malformed", ids(f, "FAIL"))               # source is not a main-text result

    def test_printed_result_number_reaches_a_supplement_lemma(self):
        main = self.MAIN_S.replace("All proofs", "Lemma S.2 gives $a \\le b$. All proofs")
        supp = self.SUPP_S.replace(r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]By Lemma~\ref{lem:aux}, done.",
                                   r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]Direct.")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{lem:aux}{{S.2}{3}}" + "\n" + r"\newlabel{s:thm1}{{S.1}{1}}" + "\n",
                           encoding="utf-8")
            reloc = {"relocations": {"thm:main": "supplement:thm:main-S"}}
            f, _ = draft(main, supp, pmap=reloc, supplement_aux=aux)
            self.assertNotIn("supplement_orphan_unit", ids(f, "FAIL"))
            f, _ = draft(self.MAIN_S, supp, pmap=reloc, supplement_aux=aux)
            self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))
            # A main-text "Theorem S.2" does not name the supplement *lemma* S.2.
            f, _ = draft(main.replace("Lemma S.2", "Theorem S.2"), supp, pmap=reloc, supplement_aux=aux)
            self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))
            # A bare numeric "Lemma 2" is the main text's own lemma unless the sentence names the supplement.
            aux.write_text(r"\newlabel{lem:aux}{{2}{3}}" + "\n" + r"\newlabel{s:thm1}{{1}{1}}" + "\n",
                           encoding="utf-8")
            f, _ = draft(main.replace("Lemma S.2", "Lemma 2"), supp, pmap=reloc, supplement_aux=aux)
            self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))
            f, _ = draft(main.replace("Lemma S.2 gives", "Lemma 2 of the Supplement gives"), supp, pmap=reloc,
                         supplement_aux=aux)
            self.assertNotIn("supplement_orphan_unit", ids(f, "FAIL"))

    def test_unmapped_restatement_is_a_missing_relocation(self):
        main = self.MAIN_S.replace("All proofs are in the Supplementary Material.",
                                   "The argument is in Section S.1 of the Supplement.")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{s:thm1}{{S.1}{1}}" + "\n", encoding="utf-8")
            f, _ = draft(main, self.SUPP_S, supplement_aux=aux)
            # Similarity alone cannot tell a missing relocation from a variant: both need a person.
            self.assertIn("relocation_suspected", ids(f, "REVIEW"))
            self.assertIn("announced_extension", ids(f, "REVIEW"))
            variant = self.SUPP_S.replace(r"least $1-\delta$", r"least $1-\delta/n$")
            f, _ = draft(main, variant, supplement_aux=aux)
            self.assertEqual(ids(f, "FAIL"), [])
            self.assertIn("relocation_suspected", ids(f, "REVIEW"))


class PointerScopeTest(unittest.TestCase):
    """Codex review repros (threadId 01a23d73-1cdb-7ee2-b424-45c209b894ef)."""
    MAIN = BASE.replace(THM, THM.split(r"\begin{proof}")[0])
    APP = "\n" + r"\appendix" + "\n" + r"\section{Proofs}\label{app:proofs}" + "\n" + \
        r"\begin{proof}[Proof of Theorem~\ref{thm:main}]By Lemma~\ref{lem:dev}.\end{proof}" + "\n"
    SUPP = PRE + r"\section{Simulations}\label{s:sim}More tables." + END

    def flagged(self, main, supp=None, mode="linked-appendix", **kw):
        f, _ = draft(main, supp, mode=mode if supp else None, **kw)
        return [x.evidence.get("section") for x in f if x.id in ("section_pointer_unverified",
                                                                 "supplement_orphan_section")]

    def with_sentence(self, sentence, app=True):
        body = self.MAIN.replace(r"\begin{lemma}\label{lem:dev}", sentence + "\n" + r"\begin{lemma}\label{lem:dev}")
        return body.replace(END, self.APP + END) if app else body

    def test_per_result_pointer_binds_to_the_named_zone(self):
        # The proof is in the appendix, but the sentence names the supplement.
        m = self.with_sentence(r"The proof of Theorem~\ref{thm:main} is in the Supplement.")
        self.assertIn("app:proofs", self.flagged(m, self.SUPP))
        m = self.with_sentence(r"The proof of Theorem~\ref{thm:main} is in the Appendix.")
        self.assertNotIn("app:proofs", self.flagged(m, self.SUPP))

    def test_printed_theorem_number_through_main_aux(self):
        m = self.with_sentence("The proof of Theorem 1 is in the Appendix.")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text(r"\newlabel{thm:main}{{1}{2}}" + "\n" + r"\newlabel{app:proofs}{{A}{9}}" + "\n",
                           encoding="utf-8")
            self.assertEqual(self.flagged(m, main_aux=aux), [])

    def test_section_number_needs_the_zone_when_numeric(self):
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{s:sim}{{2}{1}}" + "\n", encoding="utf-8")
            m = self.with_sentence("All proofs are in the Appendix. Section 2 presents the estimator.")
            self.assertIn("s:sim", self.flagged(m, self.SUPP, mode="separate-self-contained",
                                                 supplement_aux=aux))
            m = self.with_sentence("All proofs are in the Appendix. Section 2 of the Supplement has simulations.")
            self.assertNotIn("s:sim", self.flagged(m, self.SUPP, mode="separate-self-contained",
                                                    supplement_aux=aux))

    def test_global_pointer_needs_proofs_and_zone_in_one_clause(self):
        m = self.with_sentence("Proofs are in the main text, and the Appendix reports simulations.")
        self.assertIn("app:proofs", self.flagged(m))
        self.assertEqual(self.flagged(self.with_sentence("All proofs are in the appendix.")), [])
        self.assertEqual(self.flagged(self.with_sentence("The appendix contains all proofs.")), [])
        m = self.with_sentence(r"All proofs are in Sec.~A.1 of the Appendix.")   # specific, not global
        self.assertIn("app:proofs", self.flagged(m))

    def test_cut_of_a_lemma_the_main_text_used_is_invalid(self):
        before = BASE.replace(END, APPX + END).replace(
            r"\begin{lemma}\label{lem:dev}", r"We apply Lemma~\ref{lem:side} below." "\n" r"\begin{lemma}\label{lem:dev}")
        f = Case(before, BASE, pmap={"cuts": {"lem:side": "side"}}).run()
        self.assertIn("cut_invalid", ids(f, "FAIL"))

    def test_map_keys_and_types_are_validated(self):
        f, _ = draft(BASE, pmap={"unknown": {}, "relocations": []})
        self.assertEqual(ids(f, "FAIL").count("map_malformed"), 2)

    # Round 3 repros.
    SUPP_PROOF = PRE + (r"\section{Proofs}\label{s:proofs}"
                        r"\begin{proof}[Proof of Theorem~\ref{thm:main}]By Lemma~\ref{lem:dev}.\end{proof}"
                        r"\section{More proofs}\label{s:more}"
                        r"\begin{lemma}\label{lem:s3}Under Assumption~\ref{ass:tail}, $p \le q$.\end{lemma}"
                        r"\begin{proof}[Proof of Lemma~\ref{lem:s3}]Direct.\end{proof}") + END

    def test_per_result_pointer_is_bound_to_its_clause(self):
        m = self.with_sentence(r"The proof of Theorem~\ref{thm:main} is in the Appendix; "
                               r"the Supplement reports simulations.", app=False)
        m = m.replace(END, "\n" + r"\appendix" + "\n" + r"\section{Notes}\label{app:notes}Remarks." + END)
        self.assertIn("s:proofs", self.flagged(m, self.SUPP_PROOF))

    def test_abbreviation_does_not_split_a_specific_pointer(self):
        m = self.with_sentence(r"All proofs are in the Supplement, Sec. S.1, and Lemma~\ref{lem:s3} is "
                               r"used in the proof of Theorem~\ref{thm:main}.", app=False)
        main = m.replace("All proofs", "All proofs")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text(r"\newlabel{s:proofs}{{S.1}{1}}" + "\n" + r"\newlabel{s:more}{{S.2}{2}}" + "\n",
                           encoding="utf-8")
            flagged = self.flagged(main, self.SUPP_PROOF, main_aux=aux)
        self.assertIn("s:more", flagged)         # the sentence is specific: it does not credit S.2
        self.assertNotIn("s:proofs", flagged)

    def test_appendix_letter_does_not_name_a_supplement_section(self):
        supp = PRE + r"\section{Simulations}\label{s:sim}Tables." + END
        m = self.with_sentence("All proofs are in the Appendix. Appendix A has the proof of Theorem 1.")
        with tempfile.TemporaryDirectory() as d:
            saux = Path(d) / "supp.aux"
            saux.write_text(r"\newlabel{s:sim}{{A}{1}}" + "\n", encoding="utf-8")
            flagged = self.flagged(m, supp, mode="separate-self-contained", supplement_aux=saux)
        self.assertIn("s:sim", flagged)

    def test_separate_supplement_never_borrows_the_main_aux(self):
        supp = PRE + r"\section{Extra}\label{sec:proofs}Tables." + END
        m = self.with_sentence("All proofs are in the Appendix.").replace(
            r"\section{Proofs}\label{app:proofs}", r"\section{Proofs}\label{sec:proofs}")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text(r"\newlabel{sec:proofs}{{A}{9}}" + "\n", encoding="utf-8")
            f, _ = draft(m, supp, mode="separate-self-contained", main_aux=aux)
        self.assertNotIn("supplement_orphan_section", ids(f, "FAIL"))
        self.assertIn("section_pointer_unverified", ids(f, "REVIEW"))

    def test_cut_of_a_lemma_named_by_number_needs_review(self):
        before = BASE.replace(END, APPX + END).replace(
            r"\begin{lemma}\label{lem:dev}", r"We use Lemma A.1 of the Appendix." "\n" r"\begin{lemma}\label{lem:dev}")
        f = Case(before, BASE, pmap={"cuts": {"lem:side": "side"}}).run()
        self.assertIn("cut_use_unverified", ids(f, "REVIEW"))
        f = Case(BASE.replace(END, APPX + END), BASE, pmap={"cuts": {"lem:side": "side"}}).run()
        self.assertNotIn("cut_use_unverified", ids(f, "REVIEW"))

    def test_rename_plus_relocation_keeps_the_proof_on_the_main_line(self):
        before_main = BASE.replace(THM, THM.split(r"\begin{proof}")[0])
        after_main = before_main.replace("thm:main", "thm:new")
        supp = PRE + (r"\begin{theorem}\label{thm:s}Under Assumption~\ref{ass:tail}, with probability at least "
                      r"$1-\delta$, \[ \|\hat\theta - \theta\| \le C\sqrt{\log(1/\delta)/n}. \]\end{theorem}"
                      r"\begin{proof}[Proof of Theorem~\ref{thm:s}]Direct.\end{proof}") + END
        f = Case(before_main, after_main, before_supp=supp, after_supp=supp,
                 pmap={"renames": {"thm:main": "thm:new"},
                       "relocations": {"thm:main": "supplement:thm:s"}}).run()
        self.assertNotIn("supplement_orphan_unit", ids(f, "FAIL"))
        self.assertNotIn("map_malformed", ids(f, "FAIL"))

    # Round 4 repros.
    def test_relocation_to_a_changed_statement_is_reviewed(self):
        supp = DraftModeTest.SUPP_S.replace(r"least $1-\delta$", r"least $1-\delta/n$")
        f, _ = draft(DraftModeTest.MAIN_S, supp, pmap={"relocations": {"thm:main": "supplement:thm:main-S"}})
        self.assertIn("relocation_unverified", ids(f, "REVIEW"))
        f, _ = draft(DraftModeTest.MAIN_S, DraftModeTest.SUPP_S,
                     pmap={"relocations": {"thm:main": "supplement:thm:main-S"}})
        self.assertNotIn("relocation_unverified", ids(f, "REVIEW"))

    def test_named_section_must_hold_the_proof(self):
        two = (self.MAIN.replace(r"\begin{lemma}\label{lem:dev}",
                                 r"The proof of Theorem~\ref{thm:main} is in Appendix~\ref{app:a}." "\n"
                                 r"\begin{lemma}\label{lem:dev}")
               .replace(END, "\n" + r"\appendix" + "\n" + r"\section{Notes}\label{app:a}Remarks." + "\n"
                        + r"\section{Proofs}\label{app:b}" + "\n"
                        + r"\begin{proof}[Proof of Theorem~\ref{thm:main}]By Lemma~\ref{lem:dev}.\end{proof}" + END))
        self.assertIn("app:b", self.flagged(two))      # the pointer names A, the proof is in B
        right = two.replace(r"Appendix~\ref{app:a}.", r"Appendix~\ref{app:b}.")
        self.assertNotIn("app:b", self.flagged(right))

    def test_negated_clause_is_not_a_global_pointer(self):
        self.assertIn("app:proofs", self.flagged(self.with_sentence("The Appendix contains no proofs.")))

    def test_section_number_does_not_name_a_lemma(self):
        main = DraftModeTest.MAIN_S.replace("All proofs", "See Supplement 1 for the tables. All proofs")
        supp = DraftModeTest.SUPP_S.replace(r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]By Lemma~\ref{lem:aux}, done.",
                                            r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]Direct.")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{lem:aux}{{1}{3}}" + "\n" + r"\newlabel{s:thm1}{{1}{1}}" + "\n", encoding="utf-8")
            f, _ = draft(main, supp, pmap={"relocations": {"thm:main": "supplement:thm:main-S"}}, supplement_aux=aux)
        self.assertIn("supplement_orphan_unit", ids(f, "FAIL"))

    def test_renamed_relocation_sources_stay_unique(self):
        before_main = BASE.replace(THM, THM.split(r"\begin{proof}")[0])
        after_main = before_main.replace("thm:main", "thm:new")
        supp = DraftModeTest.SUPP_S
        f = Case(before_main, after_main, before_supp=supp, after_supp=supp,
                 pmap={"renames": {"thm:main": "thm:new"},
                       "relocations": {"thm:main": "supplement:thm:main-S", "thm:new": "supplement:lem:aux"}}).run()
        self.assertIn("map_malformed", ids(f, "FAIL"))

    # Round 5 repros.
    def test_relocation_compares_case_and_cited_hypotheses(self):
        rel = {"relocations": {"thm:main": "supplement:thm:main-S"}}
        supp = DraftModeTest.SUPP_S.replace(r"\|\hat\theta - \theta\|", r"\|\hat\Theta - \Theta\|")
        f, _ = draft(DraftModeTest.MAIN_S, supp, pmap=rel)
        self.assertIn("relocation_unverified", ids(f, "REVIEW"))          # theta vs Theta
        supp = DraftModeTest.SUPP_S.replace("The noise is sub-Gaussian.", "The noise is bounded.")
        f, _ = draft(DraftModeTest.MAIN_S, supp, pmap=rel)
        self.assertTrue(any(x.id == "relocation_unverified" and "ass:tail" in x.message for x in f))

    def test_stale_proof_locator_is_reviewed(self):
        m = self.with_sentence(r"The proof of Theorem~\ref{thm:main} is in Appendix C.")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text(r"\newlabel{thm:main}{{1}{2}}" + "\n" + r"\newlabel{app:proofs}{{A}{9}}" + "\n",
                           encoding="utf-8")
            f, _ = draft(m, main_aux=aux)
            self.assertIn("proof_pointer_unresolved", ids(f, "REVIEW"))
            f, _ = draft(m.replace("Appendix C.", "Appendix A."), main_aux=aux)
            self.assertNotIn("proof_pointer_unresolved", ids(f, "REVIEW"))
            self.assertEqual(ids(f, "FAIL"), [])

    def test_section_holding_only_the_restatement_is_not_the_proof(self):
        rel = {"relocations": {"thm:main": "supplement:thm:main-S"}}
        supp = DraftModeTest.SUPP_S.replace(r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]",
                                            r"\section{Proofs}\label{s:two}\begin{proof}[Proof of Theorem~\ref{thm:main-S}]")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{s:thm1}{{S.1}{1}}" + "\n" + r"\newlabel{s:two}{{S.2}{2}}" + "\n",
                           encoding="utf-8")
            for loc, bad in (("S.1", True), ("S.2", False)):
                main = DraftModeTest.MAIN_S.replace(
                    "All proofs are in the Supplementary Material.",
                    r"All proofs are in the Supplementary Material. The proof of Theorem~\ref{thm:main} "
                    f"is in Supplement {loc}.")
                f, _ = draft(main, supp, pmap=rel, supplement_aux=aux)
                self.assertEqual("proof_pointer_unresolved" in ids(f, "REVIEW"), bad, loc)

    def test_titled_sketch_is_not_a_proof(self):
        sk = BASE.replace(r"\begin{proof}[Proof of Theorem~\ref{thm:main}]",
                          r"\begin{proof}[Proof sketch of Theorem~\ref{thm:main}]")
        self.assertNotEqual(sk, BASE)
        self.assertIn("proof_lost", ids(Case(BASE, sk).run(), "FAIL"))
        f, _ = draft(sk)
        self.assertIn("proof_sketch_only", ids(f, "REVIEW"))
        f, _ = draft(BASE)
        self.assertNotIn("proof_sketch_only", ids(f, "REVIEW"))

    # Round 6 repros.
    def test_numeric_supplement_section_pointer_must_resolve(self):
        rel = {"relocations": {"thm:main": "supplement:thm:main-S"}}
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{s:thm1}{{2}{1}}" + "\n", encoding="utf-8")
            for loc, bad in (("3", True), ("2", False)):
                main = DraftModeTest.MAIN_S.replace(
                    "All proofs are in the Supplementary Material.",
                    r"The proof of Theorem~\ref{thm:main} is in Section " + loc + " of the Supplement.")
                f, _ = draft(main, DraftModeTest.SUPP_S, pmap=rel, supplement_aux=aux)
                self.assertEqual("proof_pointer_unresolved" in ids(f, "REVIEW"), bad, loc)

    def test_each_named_result_needs_its_proof_in_the_named_section(self):
        main = self.MAIN.replace(
            r"\begin{lemma}\label{lem:dev}",
            r"The proofs of Theorems~\ref{thm:main} and~\ref{thm:n} are in Appendix~\ref{app:a}." "\n"
            r"\begin{lemma}\label{lem:dev}").replace(
            END, "\n" + r"\begin{theorem}\label{thm:n}Under Assumption~\ref{ass:tail}, $a \le b$.\end{theorem}"
            + "\n" + r"\appendix" + "\n" + r"\section{A}\label{app:a}"
            + r"\begin{proof}[Proof of Theorem~\ref{thm:main}]By Lemma~\ref{lem:dev}.\end{proof}" + "\n"
            + r"\section{B}\label{app:b}" + r"\begin{proof}[Proof of Theorem~\ref{thm:n}]Direct.\end{proof}" + END)
        f, _ = draft(main)
        self.assertTrue(any(x.id == "proof_pointer_unresolved" and x.evidence.get("results") == ["thm:n"]
                            for x in f))
        f, _ = draft(main.replace(r"Appendix~\ref{app:a}.", r"Appendices~\ref{app:a} and~\ref{app:b}."))
        self.assertNotIn("proof_pointer_unresolved", ids(f, "REVIEW"))

    def test_sketch_does_not_take_the_full_proof(self):
        after = BASE.replace(r"\begin{proof}[Proof of Theorem~\ref{thm:main}]", r"\begin{proof}[Proof sketch]") \
            .replace(r"\begin{lemma}\label{lem:dev}", "All proofs are in the Appendix.\n" r"\begin{lemma}\label{lem:dev}") \
            .replace(END, "\n" + r"\appendix" + "\n" + r"\section{Proof of Theorem~\ref{thm:main}}" + "\n"
                     + r"\begin{proof}Combining Lemma~\ref{lem:dev} with a union bound gives the claim.\end{proof}"
                     + END)
        self.assertNotIn("proof_lost", ids(Case(BASE, after).run(), "FAIL"))
        f, _ = draft(after)
        self.assertNotIn("proof_sketch_only", ids(f, "REVIEW"))
        self.assertNotIn("orphan_proof", [x.id for x in f])

    # Round 7 repros.
    def test_grouped_theorem_numbers_point_to_each_proof(self):
        main = self.MAIN.replace(
            r"\begin{lemma}\label{lem:dev}",
            "The proofs of Theorems 1 and 2 are in the Appendix.\n" r"\begin{lemma}\label{lem:dev}").replace(
            END, "\n" + r"\begin{theorem}\label{thm:n}Under Assumption~\ref{ass:tail}, $a \le b$.\end{theorem}"
            + "\n" + r"\appendix" + "\n" + r"\section{A}\label{app:a}"
            + r"\begin{proof}[Proof of Theorem~\ref{thm:main}]By Lemma~\ref{lem:dev}.\end{proof}" + "\n"
            + r"\section{B}\label{app:b}" + r"\begin{proof}[Proof of Theorem~\ref{thm:n}]Direct.\end{proof}" + END)
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text("\n".join([r"\newlabel{thm:main}{{1}{2}}", r"\newlabel{thm:n}{{2}{3}}",
                                      r"\newlabel{app:a}{{A}{9}}", r"\newlabel{app:b}{{B}{10}}"]) + "\n",
                           encoding="utf-8")
            self.assertEqual(self.flagged(main, main_aux=aux), [])
            f, _ = draft(main, main_aux=aux)
            self.assertEqual(ids(f, "FAIL"), [])

    def test_list_item_hypotheses_are_compared_across_documents(self):
        def doc(errors, body):
            return PRE + r"\begin{enumerate}\item\label{ass:tails} The errors are " + errors + r".\end{enumerate}" \
                + "\n" + body + END
        main = doc("sub-Gaussian", r"\begin{theorem}\label{thm:m}Under Assumption~\ref{ass:tails}, $a \le b$."
                   r"\end{theorem}" "\nAll proofs are in the Supplementary Material.\n")
        thm_s = (r"\section{Proofs}\label{s:p}\begin{theorem}\label{thm:mS}Under Assumption~\ref{ass:tails}, "
                 r"$a \le b$.\end{theorem}\begin{proof}[Proof of Theorem~\ref{thm:mS}]Direct.\end{proof}")
        rel = {"relocations": {"thm:m": "supplement:thm:mS"}}
        f, _ = draft(main, doc("bounded", thm_s), pmap=rel)
        self.assertTrue(any(x.id == "relocation_unverified" and "ass:tails" in x.message for x in f))
        f, _ = draft(main, doc("sub-Gaussian", thm_s), pmap=rel)
        self.assertNotIn("relocation_unverified", ids(f, "REVIEW"))

    def test_sketch_citations_are_not_dependencies(self):
        rel = {"relocations": {"thm:main": "supplement:thm:main-S"}}
        supp = DraftModeTest.SUPP_S.replace(
            r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]By Lemma~\ref{lem:aux}, done.\end{proof}",
            r"\begin{proof}[Proof sketch of Theorem~\ref{thm:main-S}]Use Lemma~\ref{lem:aux}.\end{proof}"
            r"\begin{proof}[Proof of Theorem~\ref{thm:main-S}]Direct.\end{proof}")
        self.assertNotEqual(supp, DraftModeTest.SUPP_S)
        f, _ = draft(DraftModeTest.MAIN_S, supp, pmap=rel)
        self.assertTrue(any(x.id == "supplement_orphan_unit" and "lem:aux" in x.message for x in f))

    # Round 8 repros.
    def test_oxford_comma_list_and_proved_in(self):
        thm = lambda lab: (r"\begin{theorem}\label{" + lab + r"}Under Assumption~\ref{ass:tail}, $a \le b$."
                           r"\end{theorem}" "\n")
        prf = lambda sec, lab: (r"\section{" + sec + r"}\label{app:" + sec + "}" + r"\begin{proof}[Proof of Theorem~\ref{"
                                + lab + r"}]Direct.\end{proof}" "\n")
        main = (self.MAIN.replace(END, "\n" + thm("thm:n") + thm("thm:o") + r"\appendix" + "\n"
                                  + prf("a", "thm:main") + prf("b", "thm:n") + prf("c", "thm:o") + END))
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text("\n".join([r"\newlabel{thm:main}{{1}{2}}", r"\newlabel{thm:n}{{2}{3}}",
                                      r"\newlabel{thm:o}{{3}{3}}", r"\newlabel{app:a}{{A}{9}}",
                                      r"\newlabel{app:b}{{B}{10}}", r"\newlabel{app:c}{{C}{11}}"]) + "\n",
                           encoding="utf-8")
            m = main.replace(r"\begin{lemma}\label{lem:dev}",
                             "The proofs of Theorems 1, 2, and 3 are in the Appendix.\n" r"\begin{lemma}\label{lem:dev}")
            self.assertEqual(self.flagged(m, main_aux=aux), [])
            m = main.replace(r"\begin{lemma}\label{lem:dev}",
                             r"Theorems~\ref{thm:main}, \ref{thm:n}, and~\ref{thm:o} are proved in the Appendix."
                             "\n" r"\begin{lemma}\label{lem:dev}")
            self.assertEqual(self.flagged(m, main_aux=aux), [])

    # Round 9 repros.
    def test_theorem_range_names_the_middle_result(self):
        thm = lambda lab: (r"\begin{theorem}\label{" + lab + r"}Under Assumption~\ref{ass:tail}, $a \le b$."
                           r"\end{theorem}" "\n")
        prf = lambda sec, lab: (r"\section{" + sec + r"}\label{app:" + sec + "}" + r"\begin{proof}[Proof of Theorem~\ref{"
                                + lab + r"}]Direct.\end{proof}" "\n")
        main = (self.MAIN.replace(END, "\n" + thm("thm:n") + thm("thm:o") + r"\appendix" + "\n"
                                  + prf("a", "thm:main") + prf("b", "thm:n") + prf("c", "thm:o") + END))
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text("\n".join([r"\newlabel{thm:main}{{1}{2}}", r"\newlabel{thm:n}{{2}{3}}",
                                      r"\newlabel{thm:o}{{3}{3}}", r"\newlabel{app:a}{{A}{9}}",
                                      r"\newlabel{app:b}{{B}{10}}", r"\newlabel{app:c}{{C}{11}}"]) + "\n",
                           encoding="utf-8")
            for sent in (r"The proofs of Theorems~\ref{thm:main}--\ref{thm:o} are in the Appendix.",
                         "The proofs of Theorems 1--3 are in the Appendix."):
                m = main.replace(r"\begin{lemma}\label{lem:dev}", sent + "\n" r"\begin{lemma}\label{lem:dev}")
                self.assertEqual(self.flagged(m, main_aux=aux), [], sent)
            m = main.replace(r"\begin{lemma}\label{lem:dev}",
                             "The proofs of Theorems 1--2 are in the Appendix.\n" r"\begin{lemma}\label{lem:dev}")
            self.assertEqual(self.flagged(m, main_aux=aux), ["app:c"])

    def test_supplemental_material_is_the_supplement(self):
        rel = {"relocations": {"thm:main": "supplement:thm:main-S"}}
        main = DraftModeTest.MAIN_S.replace("Supplementary Material", "Supplemental Material")
        self.assertNotEqual(main, DraftModeTest.MAIN_S)
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{s:thm1}{{S1}{1}}" + "\n", encoding="utf-8")
            f, _ = draft(main, DraftModeTest.SUPP_S, pmap=rel, supplement_aux=aux)
        self.assertEqual(ids(f, "FAIL"), [])

    # Round 10 repro.
    def test_pointer_after_a_display_ending_statement_is_its_own_sentence(self):
        rel = {"relocations": {"thm:main": "supplement:thm:main-S"}}
        main = self.MAIN.replace(END, "\n\nAll proofs are in the Supplementary Material.\n" + END)
        self.assertTrue(main.index(r"\end{theorem}") < main.index("All proofs"))
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "supp.aux"
            aux.write_text(r"\newlabel{s:thm1}{{S1}{1}}" + "\n", encoding="utf-8")
            f, _ = draft(main, DraftModeTest.SUPP_S, pmap=rel, supplement_aux=aux)
        self.assertEqual(ids(f, "FAIL"), [])
        self.assertEqual([x.strip() for x in tpc._sentences("Under A, $x$ \\[ y \\] \\end{theorem}\n\nAll proofs are here.")],
                         ["Under A, $x$ \\[ y \\]", "\\end{theorem}", "All proofs are here."])

    # Round 11 repro.
    def test_autoref_names_its_zone(self):
        app = ("\n" + r"\appendix" + "\n" + r"\section{Proofs}\label{app:proofs}"
               + r"\begin{proof}[Proof of Theorem~\ref{thm:main}]By Lemma~\ref{lem:b}.\end{proof}" + "\n"
               + r"\section{Lemmas}\label{app:lem}" + r"\begin{lemma}\label{lem:b}$a \le b$.\end{lemma}"
               + r"\begin{proof}Direct.\end{proof}" + "\n")
        with tempfile.TemporaryDirectory() as d:
            aux = Path(d) / "main.aux"
            aux.write_text("\n".join([r"\newlabel{thm:main}{{1}{2}}", r"\newlabel{app:proofs}{{A}{9}}",
                                      r"\newlabel{app:lem}{{B}{10}}", r"\newlabel{lem:b}{{B.1}{10}}"]) + "\n",
                           encoding="utf-8")
            for ref in (r"\autoref{app:proofs}", r"Appendix~\ref{app:proofs}"):
                m = self.with_sentence(r"The proof of Theorem~\ref{thm:main} is in " + ref + ".", app=False) \
                    .replace(END, app + END)
                self.assertEqual(self.flagged(m, main_aux=aux), [], ref)
                f, _ = draft(m, main_aux=aux)
                self.assertEqual(ids(f, "FAIL"), [], ref)

    def test_register_main_label_must_name_a_result(self):
        reg = RegisterTest.REG.replace("thm:main", "eq:mgf").replace("| MR-1 | corollary", "| MR-9 | corollary")
        f, _ = draft(BASE, register=reg)
        self.assertTrue(any(x.id == "register_label_missing" and "eq:mgf" in x.message for x in f))


if __name__ == "__main__":
    unittest.main()
