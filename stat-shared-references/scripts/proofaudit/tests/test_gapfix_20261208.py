"""2026-12-08 gap fixes found on a real post-repair run:

1. evidence-review verdict judges the witness (ACCEPT/REJECT only); an S0/S1 issue repaired before it was
   confirmed has a route CANDIDATE/SUSPECT -> FIXED_PENDING_REAUDIT -> issue-close.
2. freeze --new-revision refreshes the source locator of unchanged statements; STALE -> GATE_PASSED keeps a gate
   whose statement did not change; canonical objects may not cite file lines.
3. convergence reviews are bound to a diff authority, see the diff record, a closure matrix and verified
   pre-repair copies, may run side by side per scope, and `convergence-verdict` writes the P6 verdict.
4. the report fact-checker may cite FRZ- (and SNAP-/D-) ids.
"""
import json
import unittest
from pathlib import Path

try:
    import common
except ImportError:
    from . import common

from proofaudit import reviews, schemas

issue_sub = common.issue_sub


def _set_state(t, iid, state, **extra):
    return t.run_cli("record", "--kind", "issue-state", "--input",
                     t.inbox("st-%s-%s-%d.json" % (iid, state, len(extra)), dict({"issue_id": iid, "state": state},
                                                                                 **extra)))


def _issue(t, iid):
    issues = json.loads((t.ws / "audit/06_reports/issues.json").read_text(encoding="utf-8"))["issues"]
    return next(i for i in issues if i["issue_id"] == iid)


# ---------------------------------------------------------------------------------------------------------- 1
class EvidenceVerdictTests(common.WS):
    TEX = common.ERROR_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        script = self.scratch / "cex.py"
        script.write_text("from fractions import Fraction as F\nx=F(1,2)\nassert x*x < x\nprint('ok')\n")
        self.eid = self.ok("evidence-run", "--issue-id", self.iid, "--script", str(script), "--numeric-mode",
                           "RATIONAL_EXACT", "--claim", "x=1/2 violates x^2>=x")["evidence_id"]

    def attempt(self, verdict, witness, findings):
        prev = getattr(self, "_prev", None)
        call = self.ok("review-begin", "--role", "evidence-review", "--unit-id", self.lem, "--evidence-id", self.eid,
                       *(["--supersedes", prev] if prev else []))
        cid = self._prev = call["call_id"]
        th = "th-" + cid
        self.ok("review-bind", "--call-id", cid, "--thread-id", th)
        ec = {"evidence_id": self.eid, "witness_satisfies_hypotheses": witness, "failing_step_location": "step 2",
              "statement_sha256": self.statement(self.lem)["verbatim_sha256"]}
        resp = self.response_for(cid, verdict, findings, extra={"evidence_check": ec})
        rcp, trace = self.receipt_for(cid, resp, th)
        return self.run_cli("review-complete", "--call-id", cid, "--response", resp, "--receipt", rcp,
                            "--trace", trace)

    def test_findings_verdict_is_refused_for_evidence_review(self):
        code, out = self.attempt("FINDINGS", True, [self.finding("the paper's step 2 fails")])
        self.assertEqual(code, 1, out)
        self.assertEqual(out["error_code"], "MALFORMED_RESPONSE", out)
        self.assertIn("FINDINGS is not allowed", json.dumps(out))

    def test_verdict_must_agree_with_the_witness_flag(self):
        code, out = self.attempt("ACCEPT", False, None)
        self.assertEqual((code, out.get("error_code")), (1, "MALFORMED_RESPONSE"), out)
        # ACCEPT says the witness is valid and carries no findings (REJECT with the flag true is legal: every
        # hypothesis holds but the failure is not real; see test_mergefix_20261215)
        code, out = self.attempt("ACCEPT", True, [self.finding("display spacing", "COSMETIC")])
        self.assertEqual((code, out.get("error_code")), (1, "MALFORMED_RESPONSE"), out)
        code, out = self.attempt("ACCEPT", True, None)
        self.assertEqual(code, 0, out)
        self.ok("evidence-validate", "--evidence-id", self.eid, "--review-call", self._prev)


class UnconfirmedFixRouteTests(common.WS):
    """An S0 found by a review is often repaired before a certificate exists. It may go FIXED_PENDING_REAUDIT
    without the evidence gate, but it can only come back to CONFIRMED through that gate."""
    TEX = common.ERROR_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        self.assertEqual(_issue(self, self.iid)["severity"], "S0")

    def test_candidate_s0_can_be_marked_fixed_and_remembers_where_it_came_from(self):
        code, out = _set_state(self, self.iid, "FIXED_PENDING_REAUDIT")
        self.assertEqual(code, 0, out)
        iss = _issue(self, self.iid)
        self.assertEqual((iss["state"], iss["fixed_from"]), ("FIXED_PENDING_REAUDIT", "CANDIDATE"))

    def test_unconfirmed_fix_cannot_be_confirmed_without_evidence(self):
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        code, out = _set_state(self, self.iid, "CONFIRMED")
        self.assertEqual(code, 1, out)
        self.assertEqual(_issue(self, self.iid)["state"], "FIXED_PENDING_REAUDIT")
        code, out = _set_state(self, self.iid, "SUSPECT")              # the fix did not hold, still unconfirmed
        self.assertEqual(code, 0, out)
        self.assertNotIn("fixed_from", _issue(self, self.iid))

    def test_confirmed_fix_cannot_drop_to_suspect(self):
        common.WS.validated_evidence(self, self.lem, self.iid)
        self.confirm(self.iid)
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.assertEqual(_issue(self, self.iid)["fixed_from"], "CONFIRMED")
        self.assertEqual(_set_state(self, self.iid, "SUSPECT")[0], 1)

    def test_unconfirmed_fix_closes_through_issue_close(self):
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        cid = self.drive(self.uid("lem:id"), finalize=False)
        d = self.ok("diff-record", "--from", snap)
        out = self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])
        self.assertEqual(out["state"], "CLOSED")
        self.assertNotIn("fixed_from", _issue(self, self.iid))


# ---------------------------------------------------------------------------------------------------------- 2
MACRO_TEX = common.CLEAN_TEX.replace(
    "\\begin{document}", "\\newcommand{\\cst}{1}\n\\begin{document}").replace(
    "$(x+1)^2 = x^2+2x+1$", "$(x+\\cst)^2 = x^2+2x+1$")


class LocatorAndCarryOverTests(common.WS):
    TEX = MACRO_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")

    def gate(self, unit):
        cap = self.inbox("gate-%s.json" % unit, {"unit_id": unit, "canonical": common.CANONICAL})
        self.ok("record", "--kind", "statement-gate", "--input", cap)
        self.review("statement-gate", unit)
        self.assertEqual(self.state(unit), "GATE_PASSED")

    def edit(self, old, new):
        src = self.paper.read_text(encoding="utf-8")
        self.assertIn(old, src)
        self.paper.write_bytes(src.replace(old, new, 1).encode("utf-8"))
        return self.ok("freeze", "--new-revision")

    def test_unchanged_statement_follows_its_new_lines(self):
        before = self.statement(self.lem)
        res = self.edit("\\begin{document}\n", "\\begin{document}\n% a new comment line\n")
        after = self.statement(self.lem)
        self.assertEqual(after["revision"], before["revision"])
        self.assertEqual(after["verbatim_sha256"], before["verbatim_sha256"])
        self.assertEqual(after["source"]["line_start"], before["source"]["line_start"] + 1)
        self.assertNotEqual(after["source"]["source_file_sha256"], before["source"]["source_file_sha256"])
        self.assertIn(self.lem, res["relocated"])

    def test_proof_only_change_keeps_the_gate(self):
        self.gate(self.lem)
        self.edit("Expand the square.", "Expand the square and collect the cross terms.")
        self.assertEqual(self.state(self.lem), "STALE")
        self.assertIn("proof_changed", self.units()[self.lem]["stale_reason"])
        self.ok("advance", "--unit-id", self.lem, "--to", "GATE_PASSED")
        self.assertEqual(self.state(self.lem), "GATE_PASSED")
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")

    def test_gate_carry_over_refused_without_a_passed_gate(self):
        self.edit("Expand the square.", "Expand the square and collect the cross terms.")
        self.assertEqual(self.state(self.lem), "STALE")
        out = self.fail("advance", "--unit-id", self.lem, "--to", "GATE_PASSED")
        self.assertIn("gate carry-over refused", out["error"])
        self.ok("advance", "--unit-id", self.lem, "--to", "STATEMENT_FROZEN")

    def test_gate_carry_over_refused_when_a_statement_macro_changed(self):
        self.gate(self.lem)
        self.edit("\\newcommand{\\cst}{1}", "\\newcommand{\\cst}{2}")
        self.assertEqual(self.state(self.lem), "STALE")
        self.assertIn("macro_or_definition_used_in_statement_changed", self.units()[self.lem]["stale_reason"])
        out = self.fail("advance", "--unit-id", self.lem, "--to", "GATE_PASSED")
        self.assertIn("statement-level cause", out["error"])

    def test_gate_carry_over_refused_when_an_assumption_changed(self):
        thm = self.uid("thm:main")
        self.gate(thm)
        self.edit("finite variance $\\sigma^2$", "finite fourth moment")
        self.assertEqual(self.state(thm), "STALE")
        out = self.fail("advance", "--unit-id", thm, "--to", "GATE_PASSED")
        self.assertIn("the statement rests on changed", out["error"])

    def test_gate_carry_over_refused_when_the_unit_was_already_stale(self):
        self.gate(self.lem)
        self.edit("Expand the square.", "Expand the square and collect the cross terms.")
        self.edit("\\newcommand{\\cst}{1}", "\\newcommand{\\cst}{2}")
        self.assertEqual(self.units()[self.lem]["stale_reason"],                       # every cause is kept
                         "proof_changed; macro_or_definition_used_in_statement_changed")
        out = self.fail("advance", "--unit-id", self.lem, "--to", "GATE_PASSED")
        self.assertIn("the statement rests on changed", out["error"])

    def test_gate_without_a_recorded_context_is_not_carried_over(self):
        self.gate(self.lem)
        p = self.ws / "audit/01_index/statements" / (self.lem + ".json")
        self.assertTrue(json.loads(p.read_text(encoding="utf-8"))["gate"]["context_sha256"])
        self.edit("Expand the square.", "Expand the square and collect the cross terms.")
        from unittest import mock
        from proofaudit import core
        with mock.patch.object(core, "statement_context_sha", return_value=None):
            out = self.fail("advance", "--unit-id", self.lem, "--to", "GATE_PASSED")
        self.assertIn("did not record the statement context", out["error"])

    def test_canonical_may_not_cite_file_lines(self):
        for bad in ("(x+1)^2 = x^2 + 2x + 1, see paper.tex:12", "(x+1)^2 = x^2 + 2x + 1 as on lines 12-14"):
            canon = dict(common.CANONICAL, conclusion=bad)
            out = self.fail("record", "--kind", "statement-gate", "--input",
                            self.inbox("g-bad.json", {"unit_id": self.lem, "canonical": canon}), expect=2)
            self.assertIn("line", json.dumps(out))
        canon = dict(common.CANONICAL, uniformity_scope="all real x, as in Lemma \\ref{lem:id}")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("g-ok.json", {"unit_id": self.lem, "canonical": canon}))


# ---------------------------------------------------------------------------------------------------------- 3
class ConvergenceTests(common.WS):
    TEX = common.ERROR_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        self.validated_evidence(self.lem, self.iid)
        self.confirm(self.iid)

    def repaired(self):
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.assertEqual(_set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        return snap, self.ok("diff-record", "--from", snap)["diff_id"]

    def pre_copy(self, text=None):
        p = self.ws / "old" / "paper_pre.tex"
        p.parent.mkdir(exist_ok=True)
        p.write_bytes((text if text is not None else self.TEX).encode("utf-8"))
        return p

    def entry(self, verdict="CLOSED", iid=None):
        return {"issue_id": iid or self.iid, "verdict": verdict, "location": "paper.tex, Lemma lem:id"}

    def converge(self, did, entries, verdict="ACCEPT", findings=None, paths=(), supersedes=None):
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", did,
                    *(["--paths", *map(str, paths)] if paths else []),
                    *(["--supersedes", supersedes] if supersedes else []))
        cid = r["call_id"]
        self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)
        self.complete(cid, "th-" + cid, verdict, findings,
                      extra={"convergence_check": {"diff_id": did, "entries": entries}})
        return cid

    def test_convergence_needs_a_diff_and_sees_diff_matrix_and_sources(self):
        _, did = self.repaired()
        self.fail("review-begin", "--role", "convergence", expect=2)
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", did)
        c = self.calls()[r["call_id"]]
        self.assertEqual(c["diff_id"], did)
        self.assertEqual(c["scope_files"], ["paper.tex"])
        self.assertEqual(c["closure_issue_ids"], [self.iid])
        names = {Path(p).name for p in c["input_paths"]}
        self.assertTrue({"paper.tex", did + ".json", r["call_id"] + ".closure_matrix.json"} <= names, names)
        matrix = json.loads(Path(next(p for p in c["input_paths"] if p.endswith(".closure_matrix.json")))
                            .read_text(encoding="utf-8"))
        self.assertEqual(matrix["matrix_sha256"], c["closure_matrix_sha256"])
        row = matrix["entries"][0]
        self.assertEqual(set(row), {"issue_id", "severity", "unit_id", "label", "pre_repair_location",
                                    "description"})
        self.assertNotIn("state", json.dumps(row))
        # the same scope of the same diff cannot be begun twice
        self.fail("review-begin", "--role", "convergence", "--diff-id", did)

    def test_only_a_verified_pre_repair_copy_may_be_added(self):
        _, did = self.repaired()
        junk = self.pre_copy("not the old paper\n")
        self.fail("review-begin", "--role", "convergence", "--diff-id", did, "--paths", str(junk))
        good = self.pre_copy()
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", did, "--paths", str(good))
        c = self.calls()[r["call_id"]]
        self.assertEqual(list(c["pre_repair_copies"].values()), ["paper.tex"])
        self.assertIn(str(good.resolve()), [str(Path(p).resolve()) for p in c["input_paths"]])

    def test_convergence_check_must_cover_the_matrix(self):
        _, did = self.repaired()
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", did)
        cid = r["call_id"]
        self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)
        for cc in (None, {"diff_id": did, "entries": []},
                   {"diff_id": did, "entries": [self.entry("STILL_OPEN")]}):
            extra = {"convergence_check": cc} if cc is not None else {}
            resp = self.response_for(cid, "ACCEPT", None, extra=extra)
            rcp, trace = self.receipt_for(cid, resp, "th-" + cid)
            code, out = self.run_cli("review-complete", "--call-id", cid, "--response", resp, "--receipt", rcp,
                                     "--trace", trace)
            self.assertEqual((code, out.get("error_code")), (1, "MALFORMED_RESPONSE"), (cc, out))
            r = self.ok("review-begin", "--role", "convergence", "--diff-id", did, "--supersedes", cid)
            cid = r["call_id"]
            self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)

    def test_verdict_blocks_on_open_s0_and_missing_lint_then_converges(self):
        snap, did = self.repaired()
        out = self.ok("convergence-verdict", "--diff-id", did)
        self.assertEqual(out["verdict"], "NOT CONVERGED")
        self.assertTrue(any("no RETURNED" in b for b in out["blockers"]), out)
        self.converge(did, [self.entry("CLOSED")])
        out = self.ok("convergence-verdict", "--diff-id", did)
        text = json.dumps(out["blockers"])
        self.assertIn("open S0/S1", text)
        self.assertIn("lock manifest lint not supplied", text)
        # close the issue through the delta audit; the closure stays in the matrix of a later convergence review
        cid = self.drive(self.lem if self.lem in self.units() else self.uid("lem:id"), finalize=False)
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", d2)
        self.assertEqual(self.calls()[r["call_id"]]["closure_issue_ids"], [self.iid])
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "th-d2")
        self.complete(r["call_id"], "th-d2", "FINDINGS", [self.finding("the repair does not close the gap")],
                      extra={"convergence_check": {"diff_id": d2, "entries": [self.entry("STILL_OPEN")]}})
        out = self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")
        text = json.dumps(out["blockers"])
        self.assertIn("STILL_OPEN/UNCLEAR for S0/S1", text)
        self.assertIn("without a disposition", text)
        self.assertTrue((self.ws / "audit/08_post_repair/CONVERGENCE_VERDICT.md").is_file())

    def test_an_unreturned_review_blocks_convergence(self):
        snap, _ = self.repaired()
        cid = self.drive(self.uid("lem:id"), finalize=False)
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        self.converge(d2, [self.entry("CLOSED")])
        second = self.ok("review-begin", "--role", "convergence", "--diff-id", d2)["call_id"]
        for state in ("PENDING", "TIMEOUT"):
            if state == "TIMEOUT":
                self.ok("review-bind", "--call-id", second, "--thread-id", "th-2")
                self.ok("review-timeout", "--call-id", second)
            out = self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")
            self.assertEqual(out["verdict"], "NOT CONVERGED", state)
            self.assertIn(second, json.dumps(out["blockers"]))
        self.converge(d2, [self.entry("CLOSED")], supersedes=second)
        out = self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")
        self.assertEqual(out["verdict"], "CONVERGED", out)

    def test_clean_convergence_is_converged(self):
        snap, did = self.repaired()
        cid = self.drive(self.uid("lem:id"), finalize=False)
        d2 = self.ok("diff-record", "--from", snap)["diff_id"]
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d2)
        self.converge(d2, [self.entry("CLOSED")])
        out = self.ok("convergence-verdict", "--diff-id", d2, "--no-lock-manifest")
        self.assertEqual(out["verdict"], "CONVERGED", out)
        self.assertEqual(out["blockers"], [])
        v = json.loads((self.ws / "audit/08_post_repair/CONVERGENCE_VERDICT.json").read_text(encoding="utf-8"))
        self.assertEqual(v["verdict"], "CONVERGED")
        lint = self.scratch / "lint.json"
        lint.write_text(json.dumps({"summary": {"FAIL": 1, "WARN": 0}}), encoding="utf-8")
        out = self.ok("convergence-verdict", "--diff-id", d2, "--lock-lint", str(lint))
        self.assertEqual(out["verdict"], "NOT CONVERGED")
        self.fail("convergence-verdict", "--diff-id", d2, "--lock-lint", str(lint), "--no-lock-manifest", expect=2)


# ---------------------------------------------------------------------------------------------------------- 4
class FactcheckRefTests(unittest.TestCase):
    def test_freeze_snapshot_and_diff_ids_are_valid_refs(self):
        for r in ("FRZ-0002", "SNAP-0001", "D-0003", "U-0010", "I-0063", "IN-0001", "E-0001", "RV-0042"):
            self.assertTrue(schemas.FACTCHECK_REF_RE.match(r), r)
        for r in ("FRZ-2", "lem:id", "paper.tex:12", "I-0063a"):
            self.assertFalse(schemas.FACTCHECK_REF_RE.match(r), r)

    def test_validate_response_accepts_a_freeze_ref(self):
        call = {"role": "report-factcheck", "input_paths": []}
        body = {"verdict": "ACCEPT", "findings": [], "coverage": {"files_read": [], "steps_reviewed": "all"},
                "claims": [{"claim_id": "CL-1", "status": "SUPPORTED", "refs": ["FRZ-0002"]}]}
        self.assertEqual(reviews.validate_response(body, call, ["CL-1"]), [])
        body["claims"][0]["refs"] = ["frozen manifest"]
        self.assertTrue(reviews.validate_response(body, call, ["CL-1"]))


if __name__ == "__main__":
    unittest.main()
