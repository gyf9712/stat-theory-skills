"""
Stdlib unittest for proof_architecture_check.py.

Run:
    uv run python -m unittest discover -s <scripts>/tests -p "test_proof_architecture_check.py"
"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import proof_architecture_check as pac  # noqa: E402

PKG = """# Proof Package

## Status
PROVABLE AS STATED
Writer result: DRAFTED_COMPLETE
Verification: Not checked

## Obligation Ledger
{ledger}

## Proof
Combining the displays gives the claim.

## Verification Checks
- citation identity: pass
"""

PKG_A = PKG.format(ledger="""- O1 [Bernstein for blocks] — CLOSED-LOCAL. Closed at: step 2.
  - attribution-candidate: Bernstein inequality for beta-mixing sequences
  - source-hint: Merlevede, Peligrad and Rio (2009)
  - relation: variant
- O2 [uniform deviation on good event] — CLOSED-LOCAL. Closed at: step 3.
  - reuse-id: SI-1""")

PKG_B = PKG.format(ledger="""- O1 [uniform deviation on good event] — CLOSED-LOCAL. Closed at: step 1.
  - reuse-id: SI-1
- O2 [rate] — CLOSED-LOCAL. Closed at: step 4.""")

HEADER = ("| ID | Kind | Statement | Sources | Consumers | Disposition | Reason | Lock site | Location |\n"
          "|---|---|---|---|---|---|---|---|---|\n")
ROW_KR = ("| KR-1 | known-result | Bernstein for beta-mixing | PROOF_PACKAGE_thm2.md#O1 | Thm 2 "
          "| REPROVE_ATTRIBUTED | | supp:bernstein | Supplement S.2 |\n")
ROW_SI = ("| SI-1 | shared-intermediate | uniform deviation | PROOF_PACKAGE_thm2.md#O2, "
          "repairs/I-03/proof_package.md#O1 | Thm 2, Thm 3 | EXTRACT | | | Supplement Lemma S.4 |\n")

LOCK = """| Citation site | Reference | Citation purpose | Verification level at decision |
|---|---|---|---|
| supp:bernstein | merlevede2009 | attribution | source_checked |
| thm3:hoeffding | hoeffding1963 | load_bearing | independently_checked |
"""


FOLLOW = """

| ID | Main result | Planned role | TeX label |
|---|---|---|---|
| MR-1 | uniform deviation rate | headline theorem | thm:main |

| Result | Kind | Claim | Disposition | Reason | Location |
|---|---|---|---|---|---|
| MR-1 | corollary | expectation bound | INCLUDE | | cor:rate |
| MR-1 | recovers-known | Hoeffding rate when p = 1 | INCLUDE | | rem:hoeffding |
| MR-1 | boundary-case | | NONE | no natural degenerate regime | |
| MR-1 | prior-work-link | | NONE | covered by the introduction's comparison table | |
"""


class Project:
    def __init__(self, rows=ROW_KR + ROW_SI, pkg_a=PKG_A, pkg_b=PKG_B, lock=LOCK, follow=FOLLOW):
        self._d = tempfile.TemporaryDirectory()
        self.root = Path(self._d.name)
        (self.root / "repairs" / "I-03").mkdir(parents=True)
        (self.root / "PROOF_PACKAGE_thm2.md").write_text(pkg_a, encoding="utf-8")
        (self.root / "repairs" / "I-03" / "proof_package.md").write_text(pkg_b, encoding="utf-8")
        self.register = self.root / "PROOF_ARCHITECTURE.md"
        self.register.write_text("# Proof Architecture Register\n\n" + HEADER + rows + follow, encoding="utf-8")
        self.lock = self.root / "cited_results.lock.md"
        self.lock.write_text(lock, encoding="utf-8")

    def check(self, stage="draft", lock=True):
        return pac.run_check(self.register, stage, None, self.lock if lock else None)

    def close(self):
        self._d.cleanup()


def ids(findings, status=None):
    return [f.id for f in findings if status is None or f.status == status]


class GoodRegisterTest(unittest.TestCase):
    def test_clean_at_draft_with_lock(self):
        p = Project()
        try:
            findings, ctx = p.check()
            self.assertEqual(ids(findings), [])
            self.assertEqual(ctx["packages"], 2)
            self.assertEqual(ctx["rows"], 2)
        finally:
            p.close()

    def test_main_exit_codes(self):
        p = Project()
        try:
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(pac.main(["--register", str(p.register), "--stage", "draft"]), 0)
                self.assertEqual(pac.main(["--register", str(p.root / "nope.md"), "--stage", "plan"]), 2)
        finally:
            p.close()


class RegisterFormTest(unittest.TestCase):
    def _fails(self, rows, stage="draft"):
        p = Project(rows=rows)
        try:
            return ids(p.check(stage)[0], "FAIL")
        finally:
            p.close()

    def test_missing_table(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "PROOF_ARCHITECTURE.md"
            f.write_text("| ID | Kind |\n|---|---|\n| KR-1 | known-result |\n", encoding="utf-8")
            self.assertEqual(ids(pac.run_check(f, "plan")[0], "FAIL"), ["register_table_missing"])

    def test_duplicate_and_malformed_id(self):
        f = self._fails(ROW_KR + ROW_SI + ROW_KR.replace("PROOF_PACKAGE_thm2.md#O1", "-"))
        self.assertIn("id_duplicate", f)
        self.assertIn("id_malformed", self._fails(ROW_KR.replace("KR-1", "kr1") + ROW_SI))

    def test_kind_disposition_mismatch(self):
        self.assertIn("disposition_invalid", self._fails(ROW_KR.replace("REPROVE_ATTRIBUTED", "EXTRACT") + ROW_SI))
        self.assertIn("kind_invalid", self._fails(ROW_KR.replace("known-result", "lemma") + ROW_SI))
        # parameterized values are rejected: free text belongs in Reason
        self.assertIn("disposition_invalid", self._fails(ROW_KR + ROW_SI.replace("EXTRACT", "INLINE(short)")))

    def test_reason_and_lock_site_required(self):
        self.assertIn("reason_missing", self._fails(ROW_KR + ROW_SI.replace("| EXTRACT |", "| INLINE |")))
        self.assertIn("lock_site_missing", self._fails(ROW_KR.replace("supp:bernstein", "") + ROW_SI))

    def test_import_may_rest_on_a_standard_tool(self):
        lock = LOCK + "| supp:hoeff-tool | hoeffding1963 | standard_tool | source_checked |\n"
        p = Project(rows=ROW_KR.replace("REPROVE_ATTRIBUTED", "IMPORT").replace("supp:bernstein", "supp:hoeff-tool")
                    + ROW_SI, lock=lock)
        try:
            self.assertEqual(ids(p.check()[0], "FAIL"), [])
        finally:
            p.close()
        both = lock + "| supp:hoeff-tool | hoeffding1963 | load_bearing | independently_checked |\n"
        p = Project(rows=ROW_KR.replace("REPROVE_ATTRIBUTED", "IMPORT").replace("supp:bernstein", "supp:hoeff-tool")
                    + ROW_SI, lock=both)
        try:
            self.assertIn("lock_purpose_ambiguous", ids(p.check()[0], "WARN"))
        finally:
            p.close()

    def test_lock_cross_check(self):
        self.assertIn("lock_site_absent", self._fails(ROW_KR.replace("supp:bernstein", "supp:other") + ROW_SI))
        imp = ROW_KR.replace("REPROVE_ATTRIBUTED", "IMPORT")
        self.assertIn("lock_purpose_mismatch", self._fails(imp + ROW_SI))
        ok = imp.replace("supp:bernstein", "thm3:hoeffding")
        self.assertNotIn("lock_purpose_mismatch", self._fails(ok + ROW_SI))


class CodexReviewFixesTest(unittest.TestCase):
    """Defects found in the Codex review of the first build."""

    def _run(self, stage="draft", **kw):
        p = Project(**kw)
        try:
            return p.check(stage)[0]
        finally:
            p.close()

    def test_pipes_in_math_code_and_escapes_are_content(self):
        cells = pac._split_row(r"| SI-1 | shared-intermediate | $\sup_f |f| \le 1$ and `a|b` and x \| y | s |")
        self.assertEqual(len(cells), 4)
        self.assertEqual(cells[3], "s")
        self.assertIn("x | y", cells[2])
        rows = ROW_KR + ROW_SI.replace("uniform deviation", r"bound on $\max_j |\bar X_j - \mu_j|$")
        self.assertEqual(ids(self._run(rows=rows), "FAIL"), [])

    def test_escaped_final_pipe_without_closing_delimiter(self):
        cells = pac._split_row(r"| KR-1 | known-result | ends with \|")
        self.assertEqual(cells, ["KR-1", "known-result", "ends with |"])
        self.assertEqual(pac._split_row("| a | b |"), ["a", "b"])
        self.assertEqual(pac._split_row("a | b"), ["a", "b"])

    def test_duplicate_kr_does_not_cascade_to_unregistered_candidate(self):
        dup = ROW_KR.replace("Supplement S.2", "Supplement S.3")
        f = ids(self._run(rows=ROW_KR + dup + ROW_SI), "FAIL")
        self.assertIn("id_duplicate", f)
        self.assertNotIn("unregistered_attribution_candidate", f)

    def test_two_register_tables_are_ambiguous(self):
        p = Project()
        try:
            p.register.write_text(HEADER + ROW_KR + "\n\n" + HEADER + ROW_SI + FOLLOW, encoding="utf-8")
            self.assertEqual(ids(p.check()[0], "FAIL"), ["register_table_ambiguous"])
        finally:
            p.close()

    def test_prefix_must_match_kind(self):
        rows = ROW_KR.replace("KR-1", "SI-7") + ROW_SI
        self.assertIn("id_prefix_mismatch", ids(self._run(rows=rows), "FAIL"))

    def test_candidate_owned_by_shared_intermediate_row(self):
        rows = ROW_SI.replace("PROOF_PACKAGE_thm2.md#O2", "PROOF_PACKAGE_thm2.md#O1, PROOF_PACKAGE_thm2.md#O2")
        self.assertIn("attribution_candidate_wrong_kind", ids(self._run(rows=rows), "FAIL"))

    def test_sources_missing_is_draft_only(self):
        rows = ROW_KR + ROW_SI + ("| SI-2 | shared-intermediate | planned step | | Thm 2, Thm 3 | PENDING "
                                  "| | | |\n")
        self.assertIn("sources_missing", ids(self._run("draft", rows=rows), "FAIL"))
        self.assertIn("sources_missing", ids(self._run("plan", rows=rows), "INFO"))
        self.assertEqual(ids(self._run("plan", rows=rows), "FAIL"), [])

    def test_duplicate_id_suppresses_cascade(self):
        dup = ROW_SI.replace("Supplement Lemma S.4", "Supplement Lemma S.5")
        f = ids(self._run(rows=ROW_KR + ROW_SI + dup), "FAIL")
        self.assertIn("id_duplicate", f)
        for cascade in ("source_duplicate", "reuse_id_unknown", "reuse_id_not_in_sources", "reuse_id_wrong_kind"):
            self.assertNotIn(cascade, f)


class FollowThroughTest(unittest.TestCase):
    """The consequence pass: one decision per (main result, kind)."""

    def _run(self, follow, stage="draft"):
        p = Project(follow=follow)
        try:
            return p.check(stage)[0]
        finally:
            p.close()

    def test_complete_table_is_clean(self):
        self.assertEqual(ids(self._run(FOLLOW)), [])

    def test_missing_tables(self):
        self.assertIn("main_results_missing", ids(self._run("", "draft"), "FAIL"))
        self.assertIn("main_results_missing", ids(self._run("", "plan"), "INFO"))

    def test_empty_main_results_table(self):
        empty = "\n\n| ID | Main result | Planned role | TeX label |\n|---|---|---|---|\n"
        self.assertIn("main_results_empty", ids(self._run(empty, "draft"), "FAIL"))
        self.assertIn("main_results_empty", ids(self._run(empty, "plan"), "INFO"))

    def test_missing_pair_is_draft_only(self):
        f = FOLLOW.replace("| MR-1 | boundary-case | | NONE | no natural degenerate regime | |\n", "")
        self.assertIn("follow_through_missing", ids(self._run(f, "draft"), "FAIL"))
        self.assertEqual(ids(self._run(f, "plan"), "FAIL"), [])

    def test_always_fail_rules(self):
        cases = {
            "follow_reason_missing": FOLLOW.replace("no natural degenerate regime", ""),
            "follow_claim_missing": FOLLOW.replace("expectation bound", ""),
            "follow_result_unknown": FOLLOW + "| MR-9 | corollary | x | INCLUDE | | cor:x |\n",
            "follow_kind_invalid": FOLLOW.replace("| boundary-case |", "| side-result |"),
            "follow_disposition_invalid": FOLLOW.replace("| NONE | no natural", "| SKIP | no natural"),
            "follow_duplicate": FOLLOW.replace(
                "| MR-1 | prior-work-link |", "| MR-1 | corollary | y | INCLUDE | | cor:y |\n| MR-1 | prior-work-link |"),
            "main_id_malformed": FOLLOW.replace("| MR-1 | uniform", "| M1 | uniform"),
        }
        for fid, follow in cases.items():
            self.assertIn(fid, ids(self._run(follow, "plan"), "FAIL"), fid)

    def test_pending_and_location_are_draft_only(self):
        f = FOLLOW.replace("| INCLUDE | | rem:hoeffding |", "| PENDING | | |").replace(
            "| INCLUDE | | cor:rate |", "| INCLUDE | | |")
        draft = ids(self._run(f, "draft"), "FAIL")
        self.assertIn("follow_pending", draft)
        self.assertIn("follow_location_missing", draft)
        self.assertEqual(ids(self._run(f, "plan"), "FAIL"), [])


class PackageAgreementTest(unittest.TestCase):
    def _run(self, stage="draft", **kw):
        p = Project(**kw)
        try:
            return p.check(stage)[0]
        finally:
            p.close()

    def test_source_errors(self):
        f = ids(self._run(rows=ROW_KR.replace("#O1", "#O9") + ROW_SI), "FAIL")
        self.assertIn("source_obligation_missing", f)
        f = ids(self._run(rows=ROW_KR.replace("PROOF_PACKAGE_thm2.md", "gone.md") + ROW_SI), "FAIL")
        self.assertIn("source_package_missing", f)
        f = ids(self._run(rows=ROW_KR.replace("PROOF_PACKAGE_thm2.md#O1", "thm2 O1") + ROW_SI), "FAIL")
        self.assertIn("source_malformed", f)
        dup = ROW_SI.replace("PROOF_PACKAGE_thm2.md#O2", "PROOF_PACKAGE_thm2.md#O1")
        self.assertIn("source_duplicate", ids(self._run(rows=ROW_KR + dup), "FAIL"))

    def test_unregistered_candidate_is_draft_only(self):
        rows = ROW_SI
        self.assertIn("unregistered_attribution_candidate", ids(self._run("draft", rows=rows), "FAIL"))
        plan = self._run("plan", rows=rows)
        self.assertIn("unregistered_attribution_candidate", ids(plan, "INFO"))
        self.assertNotIn("unregistered_attribution_candidate", ids(plan, "FAIL"))

    def test_pending_and_location_are_draft_only(self):
        rows = ROW_KR.replace("REPROVE_ATTRIBUTED", "PENDING").replace("supp:bernstein", "") + \
            ROW_SI.replace("Supplement Lemma S.4", "")
        draft = ids(self._run("draft", rows=rows), "FAIL")
        self.assertIn("pending_row", draft)
        self.assertIn("location_missing", draft)
        self.assertEqual(ids(self._run("plan", rows=rows), "FAIL"), [])

    def test_reuse_id_agreement(self):
        f = ids(self._run(rows=ROW_KR + ROW_SI.replace("SI-1", "SI-2")), "FAIL")
        self.assertIn("reuse_id_unknown", f)
        omit = ROW_SI.replace(", repairs/I-03/proof_package.md#O1", "")
        f = ids(self._run(rows=ROW_KR + omit), "FAIL")
        self.assertIn("reuse_id_not_in_sources", f)
        wrong = PKG_B.replace("reuse-id: SI-1", "reuse-id: KR-1")
        self.assertIn("reuse_id_wrong_kind", ids(self._run(pkg_b=wrong), "FAIL"))

    def test_malformed_attribution_metadata_fails_at_draft(self):
        bad = PKG_A.replace("relation: variant", "relation: proof-template")
        self.assertIn("attribution_metadata_malformed", ids(self._run("draft", pkg_a=bad), "FAIL"))
        self.assertIn("attribution_metadata_malformed", ids(self._run("plan", pkg_a=bad), "INFO"))

    def test_single_consumer_warns_only(self):
        rows = ROW_KR + ROW_SI.replace("Thm 2, Thm 3", "Thm 2")
        f = self._run(rows=rows)
        self.assertIn("single_consumer", ids(f, "WARN"))
        self.assertEqual(ids(f, "FAIL"), [])

    def test_retrospective_row_needs_no_reuse_id(self):
        # A row minted at reconciliation may cite an obligation that has no reuse-id.
        rows = ROW_KR + ROW_SI.replace("#O2,", "#O2, PROOF_PACKAGE_thm2.md#O1,").replace(
            "repairs/I-03/proof_package.md#O1", "repairs/I-03/proof_package.md#O2")
        f = ids(self._run(rows=rows), "FAIL")
        self.assertIn("source_duplicate", f)          # O1 already owned by KR-1
        rows2 = ROW_KR + ROW_SI.replace("repairs/I-03/proof_package.md#O1",
                                         "repairs/I-03/proof_package.md#O1, repairs/I-03/proof_package.md#O2")
        self.assertEqual(ids(self._run(rows=rows2), "FAIL"), [])


if __name__ == "__main__":
    unittest.main()
