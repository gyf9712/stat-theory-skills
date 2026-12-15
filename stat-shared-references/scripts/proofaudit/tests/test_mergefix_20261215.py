"""2026-12-15 fixes from an independent review of the merge of the gap fixes (#1-#7) with origin/master:

- fact-check refs FRZ-/SNAP-/D- resolve in factcheck-record, not only in review-complete;
- a statement that cites a label inside another unit's proof keeps its gate only while that proof is unchanged;
- a closing review must have read the files of the repair (statement, proof, location, repair site);
- the closure matrix places an issue through its unit's proof files and its closure's location and repair site;
- convergence-verdict: adverse entries stand, provisional findings need dispositions, invalidated audited units
  must be re-audited, lock-lint FAIL must be the integer 0;
- a malformed convergence_check is a schema error, not a crash; parallel convergence scopes can be corrected;
- evidence-review: ACCEPT takes no findings, REJECT may say every hypothesis holds.

Round 2 (second review of the same merge):
- a statement that cites a label inside a changed proof changed its meaning, so its consumers go stale too;
- the verdict binds the round: its diff starts before every repair closed since the last CONVERGED verdict, and the
  re-audit duty covers source changes of the round only (semantic statement revisions included), discharged by a
  fresh trace-bound unit review whose findings are all disposed;
- an adverse convergence entry is settled by another repair or by the author (reopen, then waive or dismiss with a
  user receipt);
- an S0/S1 enters CONFIRMED only with evidence for its current statement, also on reopening;
- the convergence reviewer receives every file a matrix issue lies in; a superseding review keeps diff and scope;
- fact-check refs resolve only to recorded artifacts; malformed lock lint is a usage error or a blocker.

Round 3: the round's baseline is the first pre-apply snapshot after the last CONVERGED verdict; units the round
creates are audited; a STALE unit hit again keeps the new cause; reopening clears the closure and voids a final
verdict; an author's decision counts only after the adverse review returned, with a receipt used once; a review of
older sources is retired by any new one; undated legacy history is dated through the event log.

Round 4: the verdict's diff starts exactly at the round's baseline, which a re-run keeps; a waived issue can be
reopened; a receipt is single-use by content and settles an adverse entry only when signed after that review
returned; a reopened issue closes only through a later repair; a correction never crosses a source change.

Round 5: issue-close refuses a diff from before the round's baseline; a round whose latest verdict failed stays open;
issue-waive follows the state moves; a correction keeps the original request's freshness; only the move into the
current state settles an adverse entry; a second-review dismissal is of the current sources and after the latest
reopening; a receipt's signed_at is a zoned time, not in the future; undatable legacy entries date to the upgrade.

Round 6: a closure before the round's first baseline blocks the verdict; freshness is the root request of a correction
chain; a superseded call can no longer be bound or completed; an issue whose file the repair removed is in every
closure matrix.

Round 7: a re-evaluated round starts at the CONVERGED verdict before its baseline; an issue in a removed file needs the
CLI's record of the removal; a receipt settles an adverse entry only when signed in a later whole second.

Round 8: an undated removal is dated by its freeze event or not counted; the early-closure check reads the round's own
baseline; the location "removed" is accepted only for an entry the matrix marks as removed.
"""
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

try:
    import common
    import test_gapfix_20261208 as t08
    import test_gapfix_20261210 as t10
    import test_gapfix_20261215 as t15
    import test_reports_export as trep
    import test_findings_reviews as tfr
except ImportError:
    from . import common
    from . import test_gapfix_20261208 as t08
    from . import test_gapfix_20261210 as t10
    from . import test_gapfix_20261215 as t15
    from . import test_reports_export as trep
    from . import test_findings_reviews as tfr

from proofaudit import convergence, findings, tex_index
from proofaudit.state import request_seq

_set_state, _issue, _line = t08._set_state, t08._issue, t10._line


def _now():
    import time
    time.sleep(1.05)                          # review-return times are kept to the second
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------------------------- pure functions
class ConvergenceCheckValidationTests(unittest.TestCase):
    def test_non_string_issue_ids_are_errors_not_crashes(self):
        call = {"diff_id": "D-0001", "closure_issue_ids": ["I-0001"]}
        for bad in ([], {}, 7):
            cc = {"diff_id": "D-0001", "entries": [{"issue_id": bad, "verdict": "CLOSED", "location": "x"},
                                                    {"issue_id": "I-0001", "verdict": "CLOSED", "location": "x"}]}
            errs = convergence.validate_convergence_check(cc, call, "ACCEPT")
            self.assertTrue(any("issue_id" in e for e in errs), errs)


class StatementProofRefContextTests(unittest.TestCase):
    FP = {"units": {"U-0001": {"kind": "theorem", "sem_sha": "a", "cs_stmt": [], "proof_sem_sha": "p1",
                               "cs_proof": []},
                    "U-0002": {"kind": "lemma", "sem_sha": "b", "cs_stmt": [], "proof_sem_sha": "p2",
                               "cs_proof": []}},
          "macros": {}, "residue": {"sha": "r"}}

    def sha(self, where, proof_sha="p2"):
        fp = json.loads(json.dumps(self.FP))
        fp["units"]["U-0002"]["proof_sem_sha"] = proof_sha
        graph = {"edges": [{"from": "U-0001", "to": "U-0002", "type": "proof_ref", "where": where}]}
        return tex_index.statement_context_sha(fp, graph, {}, "U-0001")

    def test_statement_level_proof_ref_binds_the_cited_proof(self):
        self.assertNotEqual(self.sha("statement"), self.sha("statement", proof_sha="p2-changed"))

    # the digest the implementation before this change (merge commit 8fa1e57) gives for U-0001 of FP
    LEGACY = "sha256:bc173368a7b6e43ee206f337892092ecdbb1bff14f8507dc175552df3cf226f8"

    def test_proof_level_proof_ref_leaves_the_context_and_its_legacy_hash_alone(self):
        self.assertEqual(self.sha("proof"), self.sha("proof", proof_sha="p2-changed"))
        self.assertEqual(self.sha("proof"), self.LEGACY)
        self.assertEqual(tex_index.statement_context_sha(self.FP, {"edges": []}, {}, "U-0001"), self.LEGACY)

    def test_statement_proof_ref_units(self):
        edges = [{"from": "U-0001", "to": "U-0002", "type": "proof_ref", "where": "statement"},
                 {"from": "U-0003", "to": "U-0002", "type": "proof_ref", "where": "proof"}]
        self.assertEqual(tex_index.statement_proof_ref_units(edges, {"U-0002"}), {"U-0001"})


# ---------------------------------------------------------------------------------------------- carry-over
PROOF_EQ = common.CLEAN_TEX.replace(
    "Expand the square.\n\\end{proof}",
    "Expand the square:\n\\begin{equation}\\label{eq:key}\n(x+1)^2 = x^2 + x + x + 1.\n\\end{equation}\n"
    "\\end{proof}")
STMT_CITES = PROOF_EQ.replace("Under Assumption~\\ref{as:A}, $\\bar X_n",
                              "Under Assumption~\\ref{as:A} and with \\eqref{eq:key}, $\\bar X_n")
PROOF_CITES = PROOF_EQ.replace("By Lemma~\\ref{lem:id} and Chebyshev",
                               "By Lemma~\\ref{lem:id}, \\eqref{eq:key} and Chebyshev")


class StatementCitesProofLabelTests(common.WS):
    TEX = STMT_CITES

    def gated_then_lemma_proof_edit(self):
        self.init()
        self.ok("freeze")
        thm = self.uid("thm:main")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("g.json", {"unit_id": thm, "canonical": common.CANONICAL}))
        self.review("statement-gate", thm)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 + x + x + 1", b"x^2 + 2x + 1"))
        self.ok("freeze", "--new-revision")
        self.assertEqual(self.state(thm), "STALE")
        return thm

    def test_gate_is_not_carried_over(self):
        thm = self.gated_then_lemma_proof_edit()
        self.assertIn("statement_cites_a_label_inside_a_changed_proof", self.units()[thm]["stale_reason"])
        out = self.fail("advance", "--unit-id", thm, "--to", "GATE_PASSED")
        self.assertIn("gate carry-over refused", json.dumps(out))


class ProofCitesProofLabelTests(StatementCitesProofLabelTests):
    TEX = PROOF_CITES

    def test_gate_is_not_carried_over(self):          # the proof-only citation keeps the gate
        thm = self.gated_then_lemma_proof_edit()
        reason = self.units()[thm]["stale_reason"]
        self.assertIn("cites_a_label_inside_a_changed_proof", reason)
        self.assertNotIn("statement_cites", reason)
        self.ok("advance", "--unit-id", thm, "--to", "GATE_PASSED")


# ---------------------------------------------------------------------------------------------- closing review files
class RepairInAnotherFileTests(common.WS):
    TEX = common.CLEAN_TEX.replace("\\end{document}", "\\input{notes}\n\\end{document}")

    def setUp(self):
        super().setUp()
        self.notes = self.ws / "notes.tex"
        self.notes.write_bytes(t15.NOTES.encode("utf-8"))
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("gate.json", {"unit_id": self.lem, "canonical": common.CANONICAL}))
        self.review("statement-gate", self.lem)
        line = _line(self.TEX, "For all real $x$")
        self.iid = self.ok("record", "--kind", "issue", "--input", self.inbox("i.json", common.issue_sub(
            self.lem, a="UNCLEAR", location={"path": "paper.tex", "line_start": line, "line_end": line})))["issue_id"]
        self.snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.baseline = self.scratch / "notes_prefix.tex"
        self.baseline.write_bytes(self.notes.read_bytes())
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.notes.write_bytes(self.notes.read_bytes().replace(b"nonnegative.", b"nonnegative, as used in Lemma 1."))
        self.ok("freeze", "--new-revision")
        self.site = "notes.tex:%d-%d" % ((_line(t15.NOTES, "nonnegative."),) * 2)

    def closing_review(self, *extra):
        if self.state(self.lem) in ("GATE_PASSED",):
            self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
            self.local_check(self.lem)
            self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        return self.review("unit-review", self.lem, "ACCEPT", extra_args=extra)

    def close(self, cid, expect=0):
        did = self.ok("diff-record", "--from", self.snap)["diff_id"]
        args = ["issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", did,
                "--baseline", str(self.baseline), "--fix-location", self.site]
        return (self.ok(*args) if expect == 0 else self.fail(*args, expect=expect)), did

    def test_closing_review_must_read_the_repair_site(self):
        out, _ = self.close(self.closing_review(), expect=1)
        self.assertIn("did not read", json.dumps(out))
        self.assertIn("notes.tex", json.dumps(out))
        self.assertEqual(_issue(self, self.iid)["state"], "FIXED_PENDING_REAUDIT")
        out, did = self.close(self.closing_review("--paths", str(self.notes)))
        self.assertEqual(out["state"], "CLOSED")
        # the closure matrix of the changed file (notes.tex) now carries the issue through its repair site
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", did)
        self.assertEqual(self.calls()[r["call_id"]]["scope_files"], ["notes.tex"])
        self.assertIn(self.iid, self.calls()[r["call_id"]]["closure_issue_ids"])
        # the theorem and its defect live in paper.tex: the reviewer receives it as context
        self.assertEqual(self.calls()[r["call_id"]]["context_files"], ["paper.tex"])
        self.assertIn(str(self.paper.resolve()), self.calls()[r["call_id"]]["input_paths"])


# ---------------------------------------------------------------------------------------------- convergence verdict
class VerdictTests(common.WS):
    TEX = common.ERROR_TEX

    def setUp(self):                                   # as t08.ConvergenceTests
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input",
                           self.inbox("a.json", common.issue_sub(self.lem)))["issue_id"]
        self.validated_evidence(self.lem, self.iid)
        self.confirm(self.iid)

    repaired = t08.ConvergenceTests.repaired
    entry = t08.ConvergenceTests.entry
    converge = t08.ConvergenceTests.converge

    def closed(self):
        snap, _ = self.repaired()
        cid = self.drive(self.uid("lem:id"), finalize=False)
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        return d2

    def converge_all(self, did, verdict, findings=None, mine="CLOSED"):
        """one convergence review whose entries cover the whole matrix: `mine` for the repaired issue"""
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", did)
        cid = r["call_id"]
        ents = [self.entry(mine if i == self.iid else "CLOSED", i) for i in self.calls()[cid]["closure_issue_ids"]]
        self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)
        self.complete(cid, "th-" + cid, verdict, findings, extra={"convergence_check": {"diff_id": did,
                                                                                       "entries": ents}})
        return cid

    def dispose(self, cid, n=1, name="disp.json"):
        self.ok("record", "--kind", "issue", "--input", self.inbox(name, common.issue_sub(
            self.uid("lem:id"), a="COSMETIC", finding_refs=["%s#%d" % (cid, k + 1) for k in range(n)])))

    def test_adverse_entry_is_not_overruled_by_a_later_review(self):
        d2 = self.closed()
        first = self.converge_all(d2, "FINDINGS", [self.finding("gap remains")], mine="STILL_OPEN")
        self.dispose(first)
        self.converge_all(d2, "ACCEPT")
        out = self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")
        self.assertEqual(out["verdict"], "NOT CONVERGED")
        self.assertTrue(any("STILL_OPEN/UNCLEAR" in b and first in b for b in out["blockers"]), out["blockers"])

    def test_provisional_review_findings_need_a_disposition(self):
        d2 = self.closed()
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", d2)
        prov = r["call_id"]
        self.ok("review-bind", "--call-id", prov, "--thread-id", "th-p")
        self.complete(prov, "th-p", "FINDINGS", [self.finding("new gap in the repaired step", "UNJUSTIFIED")],
                      declared=True, extra={"convergence_check": {"diff_id": d2, "entries": [self.entry("CLOSED")]}})
        self.converge(d2, [self.entry("CLOSED")])
        out = self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")
        self.assertTrue(any("without a disposition" in b and prov in b for b in out["blockers"]), out["blockers"])
        self.dispose(prov)
        self.assertEqual(self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")["verdict"],
                         "CONVERGED")

    def test_lock_lint_fail_must_be_the_integer_zero(self):
        d2 = self.closed()
        self.converge(d2, [self.entry("CLOSED")])
        for fail in (False, -1, "0", None):
            lint = self.scratch / "lint.json"
            lint.write_text(json.dumps({"summary": {"FAIL": fail, "WARN": 0}}), encoding="utf-8")
            out = self.ok("convergence-verdict", "--diff-id", d2, "--lock-lint", str(lint))
            self.assertEqual(out["verdict"], "NOT CONVERGED", fail)
        lint.write_text(json.dumps({"summary": {"FAIL": 0, "WARN": 2}}), encoding="utf-8")
        self.assertEqual(self.ok("convergence-verdict", "--diff-id", d2, "--lock-lint", str(lint))["verdict"],
                         "CONVERGED")

    def test_invalidated_audited_consumer_must_be_re_audited(self):
        thm = self.uid("thm:main")
        self.drive(thm, finalize=False)                          # audited (REVIEWED) before the repair
        d2 = self.closed()
        self.assertEqual(self.state(thm), "STALE")
        self.converge(d2, [self.entry("CLOSED")])
        out = self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")
        self.assertTrue(any("not re-audited" in b and thm in b for b in out["blockers"]), out["blockers"])
        self.ok("advance", "--unit-id", thm, "--to", "GATE_PASSED")
        self.ok("advance", "--unit-id", thm, "--to", "CHECKING")
        self.local_check(thm)
        self.ok("advance", "--unit-id", thm, "--to", "CHECKED")
        self.review("unit-review", thm, "ACCEPT")
        self.assertEqual(self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")["verdict"],
                         "CONVERGED")


class ParallelScopeCorrectionTests(common.WS):
    TEX = t15.ContextPathTests.TEX
    def setUp(self):                                   # as t15.ContextPathTests
        super().setUp()
        self.notes = self.ws / "notes.tex"
        self.notes.write_bytes(t15.NOTES.encode("utf-8"))
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input",
                           self.inbox("a.json", common.issue_sub(self.lem)))["issue_id"]
        self.validated_evidence(self.lem, self.iid)
        self.confirm(self.iid)

    repaired = t15.ContextPathTests.repaired
    begin = t15.ContextPathTests.begin

    def test_a_malformed_scope_can_be_corrected_while_another_scope_is_live(self):
        did = self.repaired(notes_too=True)
        a = self.begin(did, "paper.tex")["call_id"]
        self.begin(did, "notes.tex")                             # second scope stays PENDING
        self.ok("review-bind", "--call-id", a, "--thread-id", "th-a")
        out = self.complete(a, "th-a", "ACCEPT", None, extra={"convergence_check": {"diff_id": did, "entries": []}},
                            expect=1)
        self.assertEqual(out.get("error_code"), "MALFORMED_RESPONSE", out)
        fix = self.ok("review-correct-response", "--call-id", a)
        self.assertTrue(fix["call_id"].startswith("RV-"), fix)
        calls = self.calls()
        self.assertEqual(calls[fix["call_id"]]["created_event_seq"], calls[a]["created_event_seq"])

    def test_a_replacement_keeps_the_diff_and_the_scope(self):
        did = self.repaired(notes_too=True)
        a = self.begin(did, "paper.tex")["call_id"]
        out = self.fail("review-begin", "--role", "convergence", "--diff-id", did, "--paths", str(self.notes),
                        "--supersedes", a)
        self.assertIn("keeps the diff", json.dumps(out))
        self.ok("review-begin", "--role", "convergence", "--diff-id", did, "--paths", str(self.paper),
                "--supersedes", a)

    def test_a_correction_never_crosses_a_source_change(self):
        did = self.repaired(notes_too=True)
        a = self.begin(did, "paper.tex")["call_id"]
        self.ok("review-bind", "--call-id", a, "--thread-id", "th-a")
        self.complete(a, "th-a", "ACCEPT", None, extra={"convergence_check": {"diff_id": did, "entries": []}},
                      expect=1)
        self.notes.write_bytes(self.notes.read_bytes().replace(b"so the claim holds.",
                                                               b"so the claim holds for every real $y$."))
        self.ok("freeze", "--new-revision")
        out = self.fail("review-correct-response", "--call-id", a)
        self.assertIn("older sources", json.dumps(out))

    user_receipt = tfr.IssueLifecycleTests.user_receipt

    def test_an_issue_in_a_removed_file_is_in_every_matrix(self):
        note = self.uid("lem:note")
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("n.json", common.issue_sub(note)))["issue_id"]
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        code, out = _set_state(self, iid, "DISMISSED", disposition="CHECKER_MISREAD",
                               user_receipt=self.user_receipt(iid, "DISMISS", signed_at=_now()))
        self.assertEqual(code, 0, out)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"\\input{notes}\n", b""))
        self.notes.unlink()
        self.ok("freeze", "--new-revision")
        d = self.ok("diff-record", "--from", snap)["diff_id"]
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", d)
        self.assertIn(iid, self.calls()[r["call_id"]]["closure_issue_ids"])
        self.assertEqual(self.calls()[r["call_id"]]["removed_issue_ids"], [iid])

    def test_an_obsolete_review_is_retired_by_any_new_one(self):
        did = self.repaired(notes_too=True)
        a = self.begin(did, "paper.tex")["call_id"]                  # left PENDING, then the sources change
        self.notes.write_bytes(self.notes.read_bytes().replace(b"so the claim holds.",
                                                               b"so the claim holds for every real $y$."))
        self.ok("freeze", "--new-revision")
        snap = json.loads((self.ws / ("audit/state/diffs/%s.json" % did)).read_text(encoding="utf-8"))[
            "from_snapshot_id"]
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", d2, "--paths", str(self.notes),
                    "--supersedes", a)
        self.assertEqual(self.calls()[a]["superseded_by"], r["call_id"])


# ---------------------------------------------------------------------------------------------- evidence review
class EvidenceVerdictMeaningTests(common.WS):
    TEX = common.ERROR_TEX
    def setUp(self):                                   # as t08.EvidenceVerdictTests
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input",
                           self.inbox("a.json", common.issue_sub(self.lem)))["issue_id"]
        script = self.scratch / "cex.py"
        script.write_text("from fractions import Fraction as F\nx=F(1,2)\nassert x*x < x\nprint('ok')\n")
        self.eid = self.ok("evidence-run", "--issue-id", self.iid, "--script", str(script), "--numeric-mode",
                           "RATIONAL_EXACT", "--claim", "x=1/2 violates x^2>=x")["evidence_id"]

    attempt = t08.EvidenceVerdictTests.attempt

    def test_accept_takes_no_findings(self):
        code, out = self.attempt("ACCEPT", True, [self.finding("display spacing", "COSMETIC")])
        self.assertEqual((code, out.get("error_code")), (1, "MALFORMED_RESPONSE"), out)

    def test_reject_may_say_every_hypothesis_holds(self):
        code, out = self.attempt("REJECT", True, [self.finding("x = 1/2 meets the hypotheses but the step holds")])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.calls()[self._prev]["reviewer_verdict"], "REJECT")


# ---------------------------------------------------------------------------------------------- fact-check refs
class FactcheckRecordRefTests(common.WS):
    ASSURANCE = "submission"
    candidate = trep.SubmissionReportTests.candidate
    record_candidate = trep.SubmissionReportTests.record_candidate
    prepare = trep.SubmissionReportTests.prepare
    universe = trep.SubmissionReportTests.universe
    factcheck = trep.SubmissionReportTests.factcheck

    def claims(self, ref):
        return [{"claim_id": c["claim_id"], "status": "SUPPORTED", "refs": [ref]} for c in self.universe()]

    def test_the_current_freeze_id_resolves(self):
        self.prepare()
        frz = json.loads((self.ws / "audit/06_reports/REPORT_DATA.json").read_text(encoding="utf-8"))["freeze_id"]
        self.assertTrue(frz.startswith("FRZ-"), frz)
        code, out, _ = self.factcheck(self.claims(frz))
        self.assertEqual(code, 0, out)

    def test_unknown_freeze_snapshot_and_diff_ids_do_not(self):
        for n, bad in enumerate(("FRZ-9999", "SNAP-9999", "D-9999")):
            if n:
                self.tearDown()
                self.setUp()
            self.prepare()
            code, out, _ = self.factcheck(self.claims(bad))
            self.assertEqual(code, 1, out)
            self.assertIn("unknown id " + bad, json.dumps(out))


# ---------------------------------------------------------------------------------------------- round 2
MIXED = STMT_CITES.replace(
    "\\end{document}",
    "\\begin{theorem}\\label{thm:cor}\nBy Theorem~\\ref{thm:main}, $\\bar X_n$ is a consistent estimate of $\\mu$.\n"
    "\\end{theorem}\n\\begin{proof}\nImmediate.\n\\end{proof}\n\\end{document}")


class MixedChainTests(common.WS):
    """thm:main's statement cites a label in lem:id's proof; thm:cor cites thm:main by an ordinary reference"""
    TEX = MIXED

    def test_consumer_of_the_citing_statement_goes_stale(self):
        for via in ("freeze", "invalidate"):
            with self.subTest(via=via):
                if via == "invalidate":
                    self.tearDown()
                    self.setUp()
                self.init()
                self.ok("freeze")
                thm, cor = self.uid("thm:main"), self.uid("thm:cor")
                for u in (thm, cor):
                    self.ok("record", "--kind", "statement-gate", "--input",
                            self.inbox("g-%s.json" % u, {"unit_id": u, "canonical": common.CANONICAL}))
                    self.review("statement-gate", u)
                snap = self.ok("snapshot", "--kind", "manual")["snapshot_id"]
                self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 + x + x + 1", b"x^2 + 2x + 1"))
                if via == "freeze":
                    self.ok("freeze", "--new-revision")
                else:
                    dp = self.scratch / "d.json"
                    diff = self.ok("diff", "--from", snap)
                    self.assertEqual([c["unit_id"] for c in diff["statements_changed"]], [])     # proof-only
                    dp.write_text(json.dumps(diff), encoding="utf-8")
                    out = self.ok("invalidate", "--diff", str(dp))
                    self.assertIn(cor, out["transitive_consumers"])
                    self.assertIn(thm, out["transitive_consumers"])
                units = self.units()
                self.assertEqual(units[thm]["workflow_state"], "STALE")
                self.assertIn("statement_cites_a_label_inside_a_changed_proof", units[thm]["stale_reason"])
                self.assertEqual(units[cor]["workflow_state"], "STALE")
                self.assertIn("depends_on_a_changed_unit", units[cor]["stale_reason"])


class RoundVerdictTests(VerdictTests):
    user_receipt = tfr.IssueLifecycleTests.user_receipt

    # the parent's tests run once, in VerdictTests
    test_adverse_entry_is_not_overruled_by_a_later_review = None
    test_provisional_review_findings_need_a_disposition = None
    test_lock_lint_fail_must_be_the_integer_zero = None
    test_invalidated_audited_consumer_must_be_re_audited = None

    def verdict(self, did):
        return self.ok("convergence-verdict", "--diff-id", did, "--no-lock-manifest")

    def reaudit(self, unit, verdict="ACCEPT", findings=None, declared=False):
        self.ok("advance", "--unit-id", unit, "--to", "GATE_PASSED")
        self.ok("advance", "--unit-id", unit, "--to", "CHECKING")
        self.local_check(unit)
        self.ok("advance", "--unit-id", unit, "--to", "CHECKED")
        return self.review("unit-review", unit, verdict, findings=findings, declared=declared)

    def pending(self, out, unit):
        return any("not re-audited" in b and unit in b for b in out["blockers"])

    def test_a_snapshot_after_the_repairs_cannot_hide_them(self):
        d2 = self.closed()
        late = self.ok("snapshot", "--kind", "manual")["snapshot_id"]
        d3 = self.ok("diff-record", "--from", late)["diff_id"]
        self.converge(d3, [], paths=[self.paper])
        out = self.verdict(d3)
        self.assertEqual(out["verdict"], "NOT CONVERGED")
        self.assertTrue(any("not at the round's baseline" in b for b in out["blockers"]), out["blockers"])
        self.assertFalse(any("before its baseline" in b for b in out["blockers"]), out["blockers"])   # valid closure
        self.converge(d2, [self.entry("CLOSED")])
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")

    def test_semantic_revision_of_an_audited_theorem_must_be_re_audited(self):
        thm = self.uid("thm:main")
        self.drive(thm, finalize=False)
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0").replace(
            b"\\to \\mu$ in probability", b"\\to \\mu$ in probability as $n \\to \\infty$"))
        self.ok("freeze", "--new-revision")
        self.assertEqual(self.state(thm), "STATEMENT_FROZEN")
        cid = self.drive(self.lem, finalize=False)
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        self.converge(d2, [self.entry("CLOSED")])
        self.assertTrue(self.pending(self.verdict(d2), thm))

    def test_a_rejecting_re_audit_counts_once_its_findings_are_disposed(self):
        thm = self.uid("thm:main")
        self.drive(thm, finalize=False)
        d2 = self.closed()
        self.converge(d2, [self.entry("CLOSED")])
        cid = self.reaudit(thm, "REJECT", [self.finding("the variance is written two ways", "COSMETIC")])
        self.assertEqual(self.state(thm), "REVIEWED")
        self.assertTrue(self.pending(self.verdict(d2), thm))
        self.ok("record", "--kind", "issue", "--input", self.inbox("t.json", common.issue_sub(
            thm, a="COSMETIC", finding_refs=[cid + "#1"])))
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")

    def test_a_provisional_re_audit_does_not_count(self):
        thm = self.uid("thm:main")
        self.drive(thm, finalize=False)
        d2 = self.closed()
        self.converge(d2, [self.entry("CLOSED")])
        self.reaudit(thm, "ACCEPT", declared=True)
        self.assertEqual(self.state(thm), "REVIEWED")
        self.assertTrue(self.pending(self.verdict(d2), thm))

    def test_a_unit_the_repair_creates_must_be_audited(self):
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0").replace(
            b"\\begin{theorem}\\label{thm:main}", NEW_LEMMA + b"\\begin{theorem}\\label{thm:main}"))
        self.ok("freeze", "--new-revision")
        new = self.uid("lem:new")
        cid = self.drive(self.lem, finalize=False)
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        self.converge(d2, [self.entry("CLOSED")])
        self.assertTrue(self.pending(self.verdict(d2), new))
        self.drive(new, finalize=False)
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")

    def test_a_round_needs_a_pre_apply_baseline(self):
        snap = self.ok("snapshot", "--kind", "manual")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        cid = self.drive(self.lem, finalize=False)
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        self.converge(d2, [self.entry("CLOSED")])
        out = self.verdict(d2)
        self.assertTrue(any("no pre-apply snapshot" in b for b in out["blockers"]), out["blockers"])

    def test_a_reopened_and_repaired_issue_keeps_its_first_repair_in_the_round(self):
        d2 = self.closed()
        base = json.loads((self.ws / ("audit/state/diffs/%s.json" % d2)).read_text(encoding="utf-8"))["from_snapshot_id"]
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re.json", {
            "issue_id": self.iid, "state": "SUSPECT"}))
        snap2 = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge 0", b"x^2 \\ge 0 \\ge -x^2"))
        self.ok("freeze", "--new-revision")
        cid = self.drive(self.lem, finalize=False)
        d3 = self.ok("diff-record", "--from", snap2)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d3)
        self.converge(d3, [self.entry("CLOSED")])
        out = self.verdict(d3)
        self.assertTrue(any("baseline" in b and base in b for b in out["blockers"]), out["blockers"])
        d4 = self.ok("diff-record", "--from", base)["diff_id"]
        self.converge(d4, [self.entry("CLOSED")])
        out = self.verdict(d4)
        self.assertEqual(out["verdict"], "CONVERGED", out["blockers"])

    def test_a_decision_before_the_adverse_review_returned_does_not_settle_it(self):
        d2 = self.closed()
        cid = self.ok("review-begin", "--role", "convergence", "--diff-id", d2)["call_id"]
        self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)
        reopen = {"issue_id": self.iid, "state": "SUSPECT"}
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re1.json", reopen))
        dismiss = {"issue_id": self.iid, "state": "DISMISSED", "disposition": "CHECKER_MISREAD",
                   "user_receipt": self.user_receipt(self.iid, "DISMISS")}
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("d1.json", dismiss))
        self.complete(cid, "th-" + cid, "FINDINGS", [self.finding("gap remains")],
                      extra={"convergence_check": {"diff_id": d2, "entries": [self.entry("STILL_OPEN")]}})
        self.dispose(cid)
        out = self.verdict(d2)
        self.assertTrue(any("STILL_OPEN/UNCLEAR" in b for b in out["blockers"]), out["blockers"])
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re2.json", reopen))
        code, out = _set_state(self, self.iid, "DISMISSED", disposition="CHECKER_MISREAD",
                               user_receipt=self.user_receipt(self.iid, "DISMISS"))
        self.assertEqual(code, 1, out)
        self.assertIn("used before", json.dumps(out))
        # the same content in another layout is the same receipt
        again = self.scratch / "again.json"
        again.write_text(json.dumps(json.loads(open(self.user_receipt(self.iid, "DISMISS"), encoding="utf-8").read()),
                                    indent=3, sort_keys=True), encoding="utf-8")
        code, out = _set_state(self, self.iid, "DISMISSED", disposition="CHECKER_MISREAD", user_receipt=str(again))
        self.assertEqual(code, 1, out)
        self.assertIn("used before", json.dumps(out))
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("d2.json", dict(
            dismiss, user_receipt=self.user_receipt(self.iid, "DISMISS", signed_at=_now()))))
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")

    def test_rerunning_a_converged_verdict_keeps_its_round(self):
        d2 = self.closed()
        self.converge(d2, [self.entry("CLOSED")])
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")
        out = self.verdict(d2)
        self.assertEqual(out["verdict"], "CONVERGED", out["blockers"])

    def test_an_earlier_snapshot_is_not_the_baseline(self):
        early = self.ok("snapshot", "--kind", "manual")["snapshot_id"]
        self.closed()
        d = self.ok("diff-record", "--from", early)["diff_id"]
        self.converge(d, [self.entry("CLOSED")])
        out = self.verdict(d)
        self.assertTrue(any("not at the round's baseline" in b for b in out["blockers"]), out["blockers"])

    def test_a_waived_issue_can_be_reopened_and_waived_again(self):
        d2 = self.closed()
        cid = self.ok("review-begin", "--role", "convergence", "--diff-id", d2)["call_id"]
        self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re1.json", {
            "issue_id": self.iid, "state": "SUSPECT"}))
        self.ok("issue-waive", "--issue-id", self.iid, "--user-receipt", self.user_receipt(self.iid))
        self.complete(cid, "th-" + cid, "FINDINGS", [self.finding("gap remains")],
                      extra={"convergence_check": {"diff_id": d2, "entries": [self.entry("STILL_OPEN")]}})
        self.dispose(cid)
        self.assertEqual(self.verdict(d2)["verdict"], "NOT CONVERGED")       # waived before the review returned
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re2.json", {
            "issue_id": self.iid, "state": "SUSPECT"}))
        self.assertIn("previous_waived_by", _issue(self, self.iid)["history"][-1])
        self.ok("issue-waive", "--issue-id", self.iid, "--user-receipt",
                self.user_receipt(self.iid, signed_at=_now()))
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")

    def test_a_reopened_issue_does_not_close_on_its_earlier_repair(self):
        d2 = self.closed()
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re.json", {
            "issue_id": self.iid, "state": "SUSPECT"}))
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        cid = next(c for c, v in self.calls().items() if v["role"] == "unit-review")
        out = self.fail("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        self.assertIn("reopened", json.dumps(out))

    def test_a_closing_diff_from_before_the_baseline_is_refused(self):
        early = self.ok("snapshot", "--kind", "manual")["snapshot_id"]
        base = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        cid = self.drive(self.lem, finalize=False)
        d = self.ok("diff-record", "--from", early)["diff_id"]
        out = self.fail("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d)
        self.assertIn("before the round's baseline", json.dumps(out))
        d2 = self.ok("diff-record", "--from", base)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)

    def test_a_closure_before_the_first_baseline_is_found(self):
        snap = self.ok("snapshot", "--kind", "manual")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        cid = self.drive(self.lem, finalize=False)
        d = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d)    # no baseline yet
        base = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]                          # taken too late
        d2 = self.ok("diff-record", "--from", base)["diff_id"]
        self.converge(d2, [], paths=[self.paper])
        out = self.verdict(d2)
        self.assertEqual(out["verdict"], "NOT CONVERGED")
        self.assertTrue(any("before its baseline" in b and self.iid in b for b in out["blockers"]), out["blockers"])

    def test_a_superseded_call_is_retired(self):
        d2 = self.closed()
        a = self.ok("review-begin", "--role", "convergence", "--diff-id", d2)["call_id"]
        self.ok("review-bind", "--call-id", a, "--thread-id", "th-a")
        b = self.ok("review-begin", "--role", "convergence", "--diff-id", d2, "--supersedes", a)["call_id"]
        out = self.complete(a, "th-a", "FINDINGS", [self.finding("gap remains")], expect=1,
                            extra={"convergence_check": {"diff_id": d2, "entries": [self.entry("STILL_OPEN")]}})
        self.assertIn("superseded", json.dumps(out))
        self.assertIn("superseded", json.dumps(self.fail("review-bind", "--call-id", a, "--thread-id", "th-a2")))
        self.ok("review-bind", "--call-id", b, "--thread-id", "th-b")
        self.complete(b, "th-b", "ACCEPT", None,
                      extra={"convergence_check": {"diff_id": d2, "entries": [self.entry("CLOSED")]}})
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")

    def test_removed_is_no_location_for_a_live_issue(self):
        d2 = self.closed()
        cid = self.ok("review-begin", "--role", "convergence", "--diff-id", d2)["call_id"]
        self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)
        out = self.complete(cid, "th-" + cid, "ACCEPT", None, expect=1, extra={"convergence_check": {
            "diff_id": d2, "entries": [dict(self.entry("CLOSED"), location="removed")]}})
        self.assertEqual(out.get("error_code"), "MALFORMED_RESPONSE", out)
        self.assertIn("marks as removed", json.dumps(out))

    def test_a_failed_re_evaluation_keeps_the_round_open(self):
        d2 = self.closed()
        self.converge(d2, [self.entry("CLOSED")])
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")
        lint = self.scratch / "lint.json"
        lint.write_text(json.dumps({"summary": {"FAIL": 1, "WARN": 0}}), encoding="utf-8")
        out = self.ok("convergence-verdict", "--diff-id", d2, "--lock-lint", str(lint))
        self.assertEqual(out["verdict"], "NOT CONVERGED")
        s2 = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        d3 = self.ok("diff-record", "--from", s2)["diff_id"]
        self.converge(d3, [], paths=[self.paper])
        out = self.verdict(d3)
        self.assertTrue(any("not at the round's baseline" in b for b in out["blockers"]), out["blockers"])
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")

    def test_a_receipt_is_dated_and_not_in_the_future(self):
        self.closed()
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re.json", {
            "issue_id": self.iid, "state": "SUSPECT"}))
        for bad, word in (("2099-01-01T00:00:00Z", "future"), ("yesterday", "ISO-8601"),
                          ("2026-12-15T09:00:00", "time zone")):
            code, out = self.run_cli("issue-waive", "--issue-id", self.iid, "--user-receipt",
                                     self.user_receipt(self.iid, signed_at=bad))
            self.assertNotEqual(code, 0, out)
            self.assertIn(word, json.dumps(out))
        self.ok("issue-waive", "--issue-id", self.iid, "--user-receipt", self.user_receipt(self.iid, signed_at=_now()))

    def test_reopening_clears_the_closure_and_voids_a_final_verdict(self):
        d2 = self.closed()
        self.ok("finalize-result", "--unit-id", self.lem)
        self.assertEqual(self.state(self.lem), "FINALIZED")
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("re.json", {
            "issue_id": self.iid, "state": "SUSPECT"}))
        iss = _issue(self, self.iid)
        self.assertNotIn("closed_by", iss)
        self.assertEqual((iss["disposition"], iss["repair_status"]), ("NONE", "NOT_STARTED"))
        self.assertEqual(iss["history"][-1]["previous_closed_by"]["diff_id"], d2)
        self.assertEqual(self.state(self.lem), "STALE")

    def test_the_author_settles_an_adverse_entry_by_reopening_and_dismissing(self):
        d2 = self.closed()
        first = self.converge_all(d2, "FINDINGS", [self.finding("gap remains")], mine="STILL_OPEN")
        self.dispose(first)
        self.assertEqual(self.verdict(d2)["verdict"], "NOT CONVERGED")
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("reopen.json", {
            "issue_id": self.iid, "state": "SUSPECT", "note": "the convergence review finds the gap open"}))
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("dismiss.json", {
            "issue_id": self.iid, "state": "DISMISSED", "disposition": "CHECKER_MISREAD",
            "user_receipt": self.user_receipt(self.iid, "DISMISS", signed_at=_now())}))
        out = self.verdict(d2)
        self.assertEqual(out["verdict"], "CONVERGED", out["blockers"])
        self.assertTrue(any("waived or dismissed" in n and self.iid in n for n in out["notes"]), out["notes"])

    def test_malformed_lock_lint(self):
        d2 = self.closed()
        self.converge(d2, [self.entry("CLOSED")])
        lint = self.scratch / "lint.json"
        lint.write_text(json.dumps({"summary": {"FAIL": 0.0, "WARN": 0}}), encoding="utf-8")
        out = self.ok("convergence-verdict", "--diff-id", d2, "--lock-lint", str(lint))
        self.assertEqual(out["verdict"], "NOT CONVERGED")
        for bad in ([], {"summary": []}, {"summary": 3}, {}):
            lint.write_text(json.dumps(bad), encoding="utf-8")
            self.fail("convergence-verdict", "--diff-id", d2, "--lock-lint", str(lint), expect=2)


NEW_LEMMA = (b"\\begin{lemma}\\label{lem:new}\nFor all real $y$, $y^2 \\ge 0$.\n\\end{lemma}\n"
             b"\\begin{proof}\nA square is nonnegative.\n\\end{proof}\n")
OTHER_TEX = common.ERROR_TEX.replace("\\begin{theorem}\\label{thm:main}",
                                     NEW_LEMMA.decode().replace("lem:new", "lem:other")
                                     + "\\begin{theorem}\\label{thm:main}")


class PreRoundTests(VerdictTests):
    """a paper with an independent lemma (lem:other) besides lem:id and thm:main"""
    TEX = OTHER_TEX
    test_adverse_entry_is_not_overruled_by_a_later_review = None
    test_provisional_review_findings_need_a_disposition = None
    test_lock_lint_fail_must_be_the_integer_zero = None
    test_invalidated_audited_consumer_must_be_re_audited = None
    verdict, reaudit, pending = RoundVerdictTests.verdict, RoundVerdictTests.reaudit, RoundVerdictTests.pending

    def edit_proof_before_the_round(self, unit, old, new):
        self.drive(unit, finalize=False)
        self.paper.write_bytes(self.paper.read_bytes().replace(old, new))
        self.ok("freeze", "--new-revision")
        self.assertEqual(self.state(unit), "STALE")

    def test_an_invalidation_before_the_round_is_not_its_duty(self):
        self.edit_proof_before_the_round(self.uid("lem:other"), b"A square is nonnegative.",
                                         b"A square of a real number is nonnegative.")
        d2 = self.closed()
        self.converge(d2, [self.entry("CLOSED")])
        out = self.verdict(d2)
        self.assertEqual(out["verdict"], "CONVERGED", out["blockers"])

    def test_a_source_change_of_the_round_renews_the_duty_of_a_stale_unit(self):
        thm = self.uid("thm:main")
        self.edit_proof_before_the_round(thm, b"Chebyshev's inequality.", b"Chebyshev's inequality for $\\bar X_n$.")
        d2 = self.closed()                                  # the lemma's new statement reaches thm:main again
        self.assertIn("depends_on_a_changed_unit", self.units()[thm]["stale_reason"])
        self.converge(d2, [self.entry("CLOSED")])
        self.assertTrue(self.pending(self.verdict(d2), thm))
        self.reaudit(thm)
        self.assertEqual(self.verdict(d2)["verdict"], "CONVERGED")


class LegacyDatingTests(unittest.TestCase):
    def test_undated_entries_are_dated_through_their_events(self):
        res = {"history": [
            {"event": "stale:refreeze:FRZ-0002", "state": "REVIEWED"},
            {"event": "new_statement_revision", "state": "GATE_PASSED"},
            {"event": "stale:invalidate:sha256:abc", "state": "REVIEWED"},
            {"event": "stale:local_check_rebind", "state": "REVIEWED"},
            {"event": "stale:new_issue:I-0001", "state": "FINALIZED"},
            {"event": "stale:invalidate:sha256:def", "state": "REVIEWED"},
            {"event": "stale:refreeze:FRZ-0009", "state": "STALE", "event_seq": 90}]}
        listed = {"revision": {"U-0001": [30]}, "invalidate": {"U-0001": [40]}, "rebind": {"U-0001": [50]}}
        self.assertEqual(convergence._invalidation_seqs("U-0001", res, {"FRZ-0002": 20}, listed, 77),
                         [20, 30, 40, 50, 77, 90])


class DecisionRuleTests(unittest.TestCase):
    def test_only_the_move_into_the_current_state_counts(self):
        rec = {"from": "SUSPECT", "to": "DISMISSED", "event_seq": 10, "user_receipt_sha256": "sha256:" + "a" * 64,
               "user_receipt_signed_at": "2026-12-15T10:00:00Z"}
        self.assertTrue(convergence._decided_after({"state": "DISMISSED", "history": [rec]}, 5,
                                                   "2026-12-15T09:00:00Z"))
        self.assertFalse(convergence._decided_after({"state": "DISMISSED", "history": [rec]}, 5,
                                                    "2026-12-15T11:00:00Z"))            # signed before it returned
        later = [rec, {"from": "DISMISSED", "to": "SUSPECT", "event_seq": 12},
                 {"from": "SUSPECT", "to": "DISMISSED", "event_seq": 14}]
        self.assertFalse(convergence._decided_after({"state": "DISMISSED", "history": later}, 5,
                                                    "2026-12-15T09:00:00Z"))

    def test_a_second_review_is_fresh_current_and_not_a_closing_one(self):
        call = {"state": "RETURNED", "trace_status": "SELF_ATTESTED_TRACE_BOUND", "role": "unit-review",
                "kind": "review", "unit_id": "U", "reviewer_verdict": "ACCEPT", "superseded_by": None,
                "created_event_seq": 20, "source_set_sha256": "S"}
        tx = SimpleNamespace(calls={"calls": {"RV-0001": call}})
        issue = {"unit_id": "U", "review_call_ids": [], "created_event_seq": 5, "history": []}
        self.assertEqual(findings._independent_confirmation(tx, issue, ["RV-0001"], "S"), "RV-0001")
        self.assertIsNone(findings._independent_confirmation(tx, issue, ["RV-0001"], "T"))
        reopened = dict(issue, history=[{"from": "CLOSED", "to": "SUSPECT", "event_seq": 30}])
        self.assertIsNone(findings._independent_confirmation(tx, reopened, ["RV-0001"], "S"))
        closing = dict(issue, history=[{"from": "CLOSED", "to": "SUSPECT", "event_seq": 15,
                                        "previous_closed_by": {"review_call": "RV-0001"}}])
        self.assertIsNone(findings._independent_confirmation(tx, closing, ["RV-0001"], "S"))

    def test_freshness_is_the_root_request_of_a_correction_chain(self):
        calls = {"RV-0001": {"created_event_seq": 10}, "RV-0002": {"created_event_seq": 30, "correction_of": "RV-0001"},
                 "RV-0003": {"created_event_seq": 40, "correction_of": "RV-0002"}}
        self.assertEqual(request_seq(calls, calls["RV-0003"]), 10)
        self.assertEqual(request_seq(calls, calls["RV-0001"]), 10)

    def test_a_time_in_the_same_second_is_not_later(self):
        self.assertFalse(convergence._later("2026-12-15T10:00:00.900+00:00", "2026-12-15T10:00:00Z"))
        self.assertTrue(convergence._later("2026-12-15T10:00:01Z", "2026-12-15T10:00:00Z"))
        self.assertTrue(convergence._later("2026-12-15T11:00:01+01:00", "2026-12-15T10:00:00Z"))

    def test_the_round_starts_at_the_converged_verdict_before_its_baseline(self):
        ev = [{"seq": 10, "action": "convergence_verdict", "detail": {"verdict": "CONVERGED"}},
              {"seq": 80, "action": "convergence_verdict", "detail": {"verdict": "CONVERGED"}}]
        ws = SimpleNamespace(read_events=lambda: ev)
        self.assertEqual(convergence.last_converged_seq(ws), 80)
        self.assertEqual(convergence.last_converged_seq(ws, before=60), 10)

    def test_a_removal_needs_the_cli_record(self):
        issue = {"unit_id": "U"}
        tx = SimpleNamespace(results={"results": {"U": {"workflow_state": "STALE", "history": []}}})
        self.assertIsNone(convergence.removal_evidence(tx, issue, {"diff_id": "D-0001"}))
        self.assertTrue(convergence.removal_evidence(tx, issue, {"diff_id": "D-0001", "statements_removed": ["U"]}))
        tx.results["results"]["U"] = {"workflow_state": "SUPERSEDED",
                                      "history": [{"event": "removed_from_source", "event_seq": 42}]}
        self.assertEqual(convergence.removal_evidence(tx, issue, {"diff_id": "D-0001"}),
                         {"removed_from_source_at_event": 42})
        tx.results["results"]["U"]["history"] = [{"event": "removed_from_source"}]          # legacy, undated
        self.assertIsNone(convergence.removal_evidence(tx, issue, {"diff_id": "D-0001"}))
        self.assertEqual(convergence.removal_evidence(tx, issue, {"diff_id": "D-0001"}, {"U": 7}),
                         {"removed_from_source_at_event": 7})

    def test_the_migration_boundary_is_the_first_event_of_the_dating_tool(self):
        evs = [{"seq": 1, "tool_version": "2.0.0"}, {"seq": 2, "tool_version": "2.0.0"},
               {"seq": 3, "tool_version": "2.1.0"}, {"seq": 4, "tool_version": "2.1.0"}]
        self.assertEqual(convergence.migration_seq(evs), 3)
        self.assertIsNone(convergence.migration_seq(evs[:2]))


class ReopenEvidenceTests(common.WS):
    TEX = common.ERROR_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input",
                           self.inbox("a.json", common.issue_sub(self.lem)))["issue_id"]
        self.validated_evidence(self.lem, self.iid)
        self.confirm(self.iid)
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)

    user_receipt = tfr.IssueLifecycleTests.user_receipt

    def test_a_pending_fix_is_not_waived(self):           # CONFIRMED -> FIXED_PENDING_REAUDIT -> WAIVED is no move
        out = self.fail("issue-waive", "--issue-id", self.iid, "--user-receipt", self.user_receipt(self.iid))
        self.assertIn("not a move", json.dumps(out))

    def test_evidence_still_bound_reopens_as_confirmed(self):
        self.assertEqual(_set_state(self, self.iid, "SUSPECT")[0], 1)
        self.assertEqual(_set_state(self, self.iid, "CONFIRMED")[0], 0)

    def test_evidence_for_an_older_statement_reopens_as_suspect(self):
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        code, out = _set_state(self, self.iid, "CONFIRMED")
        self.assertEqual(code, 1, out)
        self.assertIn("SUSPECT", json.dumps(out))
        self.assertEqual(_set_state(self, self.iid, "SUSPECT")[0], 0)


class FactcheckHistoricalRefTests(FactcheckRecordRefTests):
    test_the_current_freeze_id_resolves = None
    test_unknown_freeze_snapshot_and_diff_ids_do_not = None

    def prepare_with_history(self):
        self.init()
        self.ok("freeze")
        snap = self.ok("snapshot", "--kind", "manual")["snapshot_id"]
        self.drive(self.uid("lem:id"))
        self.drive(self.uid("thm:main"))
        did = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("report-data")
        self.record_candidate()
        return snap, did

    def test_recorded_snapshot_and_diff_ids_resolve(self):
        snap, did = self.prepare_with_history()
        code, out, _ = self.factcheck(self.claims(snap))
        self.assertEqual(code, 0, out)
        code, out, _ = self.factcheck(self.claims(did))
        self.assertEqual(code, 0, out)

    def test_an_unrecorded_file_with_a_diff_name_does_not(self):
        _, did = self.prepare_with_history()
        d = self.ws / "audit/state/diffs"
        (d / "D-0099.json").write_bytes((d / ("%s.json" % did)).read_bytes())
        code, out, _ = self.factcheck(self.claims("D-0099"))
        self.assertNotEqual(code, 0, out)
        self.assertIn("D-0099", json.dumps(out))


class LegacyPinTests(common.WS):
    """Round 10: a call begun under a retired pin (gpt-6.3-astra/xhigh, installed copies of 2026-12-15) still
    completes; a call begun under the current pin accepts only a receipt with that pin."""

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        cap = self.inbox("g.json", {"unit_id": self.lem, "canonical": common.CANONICAL})
        self.ok("record", "--kind", "statement-gate", "--input", cap)

    def _begin(self, reasoning=None):
        from unittest import mock
        from proofaudit import reviews
        if reasoning is None:
            r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        else:
            with mock.patch.dict(reviews.FIXED, {"reasoning": reasoning}):
                r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "th-" + r["call_id"])
        return r["call_id"]

    def test_call_begun_under_legacy_pin_completes(self):
        cid = self._begin(reasoning="xhigh")
        self.assertEqual(self.calls()[cid]["reasoning"], "xhigh")
        self.complete(cid, "th-" + cid, receipt_override={"reasoning": "xhigh"})
        c = self.calls()[cid]
        self.assertEqual(c["state"], "RETURNED")
        self.assertEqual(c["acceptance_status"], "accepted")

    def test_current_call_refuses_legacy_receipt(self):
        cid = self._begin()
        out = self.complete(cid, "th-" + cid, receipt_override={"reasoning": "xhigh"}, expect=1)
        self.assertEqual(out["error_code"], "CONFIG_MISMATCH")

    def test_call_begun_under_unaccepted_pin_refused(self):
        cid = self._begin(reasoning="high")
        out = self.complete(cid, "th-" + cid, receipt_override={"reasoning": "high"}, expect=1)
        self.assertEqual(out["error_code"], "CONFIG_MISMATCH")

    def _malformed(self, cid, reasoning):
        resp = self.scratch / ("bad_%s.json" % cid)
        resp.write_text(json.dumps({"verdict": "ACCEPT", "findings": []}), encoding="utf-8")       # no coverage
        rcp, trace = self.receipt_for(cid, str(resp), "th-" + cid, reasoning=reasoning)
        return self.fail("review-complete", "--call-id", cid, "--response", str(resp), "--receipt", rcp,
                         "--trace", trace)

    def test_correction_keeps_the_legacy_thread_pin(self):
        cid = self._begin(reasoning="xhigh")
        self._malformed(cid, "xhigh")
        new = self.ok("review-correct-response", "--call-id", cid)["call_id"]
        self.assertEqual(self.calls()[new]["reasoning"], "xhigh")        # the thread resumes under its own pin
        self.complete(new, "th-" + cid, receipt_override={"reasoning": "xhigh"})
        self.assertEqual(self.calls()[new]["acceptance_status"], "accepted")

    def test_correction_of_a_current_call_keeps_medium(self):
        cid = self._begin()
        self._malformed(cid, "medium")
        new = self.ok("review-correct-response", "--call-id", cid)["call_id"]
        self.assertEqual(self.calls()[new]["reasoning"], "medium")

    def test_export_names_the_pin_of_the_cited_review(self):
        cid = self._begin(reasoning="xhigh")
        self.complete(cid, "th-" + cid, receipt_override={"reasoning": "xhigh"})
        self.run_cli("export", "--format", "proof-audit-v1")
        doc = json.loads((self.ws / "PROOF_AUDIT.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["thread_id"], "th-" + cid)
        self.assertEqual((doc["reviewer_model"], doc["reviewer_reasoning"]), ("gpt-6.3-astra", "xhigh"))
        self.assertEqual(doc["details"]["reviewer_pins"], ["gpt-6.3-astra/xhigh"])


class TemplateUpgradeTests(common.WS):
    """Round 10: a call begun under older template bytes cannot complete after an install changes the template;
    it is reissued with review-begin --supersedes (proof-review-protocol.md, "Upgrading with calls in flight")."""

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        cap = self.inbox("g.json", {"unit_id": self.lem, "canonical": common.CANONICAL})
        self.ok("record", "--kind", "statement-gate", "--input", cap)

    def _begin_old_template(self, role="statement-gate"):
        from unittest import mock
        from proofaudit import reviews
        real = reviews.load_template

        def older(name, check_approved=True):
            return real(name, check_approved=False).replace("Do not include a severity field",
                                                            "Do not add a severity field")
        with mock.patch.object(reviews, "load_template", older):
            r = self.ok("review-begin", "--role", role, "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "th-" + r["call_id"])
        return r["call_id"]

    def test_old_template_call_is_refused_then_reissued(self):
        cid = self._begin_old_template()
        out = self.complete(cid, "th-" + cid, expect=1)
        self.assertEqual(out["error_code"], "PROMPT_TAMPERED")
        self.assertIn("template_changed_since_begin", json.dumps(out))
        new = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem, "--supersedes", cid)
        self.ok("review-bind", "--call-id", new["call_id"], "--thread-id", "th-" + new["call_id"])
        self.complete(new["call_id"], "th-" + new["call_id"])
        self.assertEqual(self.calls()[new["call_id"]]["acceptance_status"], "accepted")

    def test_pending_old_template_call_can_be_reissued_directly(self):
        cid = self._begin_old_template()
        new = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem, "--supersedes", cid)
        self.assertEqual(self.calls()[cid]["superseded_by"], new["call_id"])

    def test_pending_unit_review_from_an_older_template_is_failed_then_reissued(self):
        self.review("statement-gate", self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        cid = self._begin_old_template(role="unit-review")
        self.fail("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--supersedes", cid)
        self.ok("review-fail", "--call-id", cid, "--error-code", "NOT_RUN")
        new = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--supersedes", cid)["call_id"]
        self.ok("review-bind", "--call-id", new, "--thread-id", "th-" + new)
        self.complete(new, "th-" + new)
        self.assertEqual(self.calls()[new]["acceptance_status"], "accepted")
        self.assertEqual(self.calls()[cid]["superseded_by"], new)


if __name__ == "__main__":
    unittest.main()
