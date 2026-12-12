import contextlib
import io
import json
import unittest

try:
    import common
except ImportError:
    from . import common

from proofaudit import claims as claimlib
from proofaudit import cli

try:
    from common import issue_sub
except ImportError:
    from .common import issue_sub


class LifecycleTests(common.WS):
    def finish_all(self):
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.drive(self.uid("thm:main"))

    def test_clean_paper_pass_export_and_contract(self):
        self.init()
        self.finish_all()
        r = self.run_cli("finalize-audit")
        self.assertEqual(r[0], 0, r)
        self.assertEqual(r[1]["global_verdict"], "PASS")
        code, ex = self.run_cli("export", "--format", "proof-audit-v1", "--verify")
        self.assertEqual(code, 0, ex)
        doc = json.loads((self.ws / "PROOF_AUDIT.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["verdict"], "PASS")
        self.assertEqual(doc["reviewer_model"], "gpt-6.3-astra")
        self.assertEqual(doc["reviewer_reasoning"], "medium")
        self.assertEqual(doc["review_independence"], "cross-family")
        self.assertFalse(doc["details"]["formal_verification"])
        self.assertTrue(all(x["display"].endswith("(non-formal)") for x in doc["details"]["results"]))
        self.assertEqual(ex["contract_errors"], [])
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_declared_reviews_never_export_as_accepted_cross_family(self):
        self.init()
        self.ok("freeze")
        self.drive(self.uid("lem:id"), declared=True)
        self.drive(self.uid("thm:main"), declared=True)
        self.assertEqual(self.run_cli("finalize-audit")[1]["global_verdict"], "WARN")
        code, ex = self.run_cli("export", "--verify")
        self.assertEqual((ex["review_independence"], ex["acceptance_status"]), ("same-family", "provisional"))

    def test_conditional_result_exports_as_warn(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        self.ok("record", "--kind", "input", "--input", self.inbox("in.json", {
            "consumer_unit_id": lem, "used_at_step": "S1", "provenance": "PAPER_ASSERTED_UNPROVED",
            "statement": "Bernstein inequality", "load_bearing": True, "verification_status": "NOT_CHECKED"}))
        fin = self.drive(lem)
        self.assertEqual(fin["verdict"], "AUDIT_PASS_CONDITIONAL")
        thm = self.uid("thm:main")
        fin2 = self.drive(thm)
        self.assertEqual(fin2["verdict"], "AUDIT_PASS_CONDITIONAL")      # dependency not unconditional
        self.assertEqual(self.run_cli("finalize-audit")[1]["global_verdict"], "WARN")
        code, ex = self.run_cli("export", "--verify")
        self.assertEqual(code, 0)
        self.assertEqual(ex["verdict"], "WARN")
        doc = json.loads((self.ws / "PROOF_AUDIT.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["reason_code"], "conditional_inputs")

    def test_planted_error_confirmed_gives_fail(self):
        self.TEX = common.ERROR_TEX
        self.paper.write_bytes(self.TEX.encode())
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(lem)))["issue_id"]
        self.validated_evidence(lem, iid)
        self.confirm(iid)
        fin = self.drive(lem, verdict="FINDINGS", finalize=False)
        self.ok("record", "--kind", "issue", "--input", self.inbox("b.json", issue_sub(
            lem, "UNCLEAR", finding_refs=[fin + "#1"])))
        r = self.ok("finalize-result", "--unit-id", lem)
        self.assertEqual(r["verdict"], "ISSUE_RECORDED")
        self.drive(self.uid("thm:main"))
        code, out = self.run_cli("finalize-audit")
        self.assertEqual(code, 1)
        self.assertEqual(out["global_verdict"], "FAIL")
        code, ex = self.run_cli("export", "--verify")
        self.assertEqual(code, 1)
        self.assertEqual(ex["verdict"], "FAIL")
        self.assertEqual(ex["contract_errors"], [])

    def test_no_theorems_not_applicable(self):
        self.paper.write_bytes(b"\\section{Intro} no results here\n")
        self.init()
        self.ok("freeze")
        out = self.ok("finalize-audit")
        self.assertEqual(out["global_verdict"], "NOT_APPLICABLE")
        code, ex = self.run_cli("export", "--verify")
        self.assertEqual(code, 0)
        self.assertEqual(ex["verdict"], "NOT_APPLICABLE")

    def test_export_refuses_stale_sources(self):
        self.init()
        self.finish_all()
        self.ok("finalize-audit")
        self.paper.write_bytes(self.paper.read_bytes() + b"% edit\n")
        self.assertEqual(self.run_cli("export")[0], 3)
        self.assertEqual(self.run_cli("finalize-audit")[0], 3)

    def test_new_issue_on_finalized_unit_reopens_it(self):
        self.init()
        self.finish_all()
        lem = self.uid("lem:id")
        self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(lem, "COSMETIC")))
        self.assertEqual(self.state(lem), "STALE")
        self.assertEqual(self.run_cli("finalize-audit")[0], 1)

    def test_dependencies_must_be_finalized_first(self):
        self.init()
        self.ok("freeze")
        thm = self.uid("thm:main")
        self.drive(thm, finalize=False)
        out = self.fail("finalize-result", "--unit-id", thm)
        self.assertIn("dependencies not finalized", out["error"])
        out = self.ok("finalize-result", "--unit-id", thm, "--allow-pending-deps")
        self.assertEqual(out["verdict"], "AUDIT_PASS_CONDITIONAL")


class ContainmentTests(common.WS):
    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.snap = self.ok("snapshot")["snapshot_id"]

    def test_diff_json_out_confined_under_audit(self):
        targets = [self.ws / "audit/state/RESULTS.json", self.paper, self.ws / "audit/state/x.json",
                   self.ws / "audit/inbox/x.json", self.scratch / "d.json", self.ws / "audit/06_reports/issues.json",
                   self.ws / "audit/08_post_repair/not_json.txt", self.ws / "audit/state/reviews/q.json"]
        for t in targets:
            before = t.read_bytes() if t.exists() else None
            self.fail("diff", "--from", self.snap, "--json-out", str(t))
            self.assertEqual(t.read_bytes() if t.exists() else None, before)
        self.ok("diff", "--from", self.snap, "--json-out", str(self.ws / "audit/08_post_repair/ok.json"))
        self.fail("diff", "--from", self.snap, "--json-out", "relative.json", expect=2)

    def test_export_output_only_workspace_proof_audit_json(self):
        results = self.ws / "audit/state/RESULTS.json"
        before = results.read_bytes()
        for t in (results, self.paper, self.scratch / "x.json", self.ws / "audit/state/events.jsonl",
                  self.ws / "other.json"):
            self.fail("export", "--output", str(t))
        self.assertEqual(results.read_bytes(), before)
        self.run_cli("export", "--output", str(self.ws / "PROOF_AUDIT.json"))
        self.assertTrue((self.ws / "PROOF_AUDIT.json").exists())

    def test_report_record_rejects_inbox_prefix_sibling(self):
        evil = self.ws / "audit" / "inbox_evil"
        evil.mkdir(parents=True)
        (evil / "c.md").write_text("# x\n", encoding="utf-8")
        self.ok("report-data")
        out = self.fail("report-record", "--input", str(evil / "c.md"))
        self.assertIn("audit/inbox", out["error"])


class SubmissionReportTests(common.WS):
    ASSURANCE = "submission"

    def candidate(self, extra=""):
        rd = json.loads((self.ws / "audit/06_reports/REPORT_DATA.json").read_text(encoding="utf-8"))
        return rd["skeleton"] + "Narrative: all results were reviewed.%s\n" % extra

    def record_candidate(self, text=None, name="cand.md", expect=0):
        self.inbox("keep.json", {})                              # create inbox dir
        p = self.ws / "audit/inbox" / name
        p.write_text(text if text is not None else self.candidate(), encoding="utf-8")
        if expect == 0:
            return p, self.ok("report-record", "--input", str(p))
        self.fail("report-record", "--input", str(p), expect=expect)
        return p, None

    def prepare(self):
        self.init()
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.drive(self.uid("thm:main"))
        self.ok("report-data")
        p, _ = self.record_candidate()
        return p

    def universe(self):
        return json.loads((self.ws / "audit/06_reports/REPORT_CLAIMS.json").read_text(encoding="utf-8"))["claims"]

    def supported(self):
        thm = self.uid("thm:main")
        return [{"claim_id": c["claim_id"], "status": "SUPPORTED", "refs": [thm]} for c in self.universe()]

    def factcheck(self, claims=None, declared=False, verdict=None, complete_expect=0):
        """begin -> bind -> complete -> factcheck-record. Returns (code, payload, call_id)."""
        r = self.ok("factcheck-begin")
        cid = r["call_id"]
        self._fc = getattr(self, "_fc", 0) + 1
        th = "t-fc-%d" % self._fc
        self.ok("review-bind", "--call-id", cid, "--thread-id", th)
        claims = self.supported() if claims is None else claims
        if verdict is None:
            verdict = "ACCEPT" if all(c.get("status") == "SUPPORTED" for c in claims) and claims else "FINDINGS"
        resp = self.response_for(cid, verdict, None, extra={"claims": claims})
        rcp, trace = self.receipt_for(cid, resp, th, declared)
        args = ["review-complete", "--call-id", cid, "--response", resp, "--receipt", rcp] + (
            ["--trace", trace] if trace else [])
        code, out = self.run_cli(*args)
        if complete_expect == 0:
            self.assertEqual(code, 0, out)
            code, out = self.run_cli("factcheck-record", "--call-id", cid)
        else:
            self.assertEqual(code, complete_expect, out)
        return code, out, cid

    def test_submission_requires_report_and_factcheck(self):
        self.init()
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.drive(self.uid("thm:main"))
        self.assertEqual(self.run_cli("finalize-audit")[0], 1)

    def test_factcheck_bound_to_candidate_hash(self):
        self.prepare()
        code, fc, _ = self.factcheck()
        self.assertEqual(code, 0, fc)
        self.assertEqual(fc["trace_status"], "SELF_ATTESTED_TRACE_BOUND")
        out = self.ok("finalize-audit")
        self.assertEqual(out["global_verdict"], "PASS")
        self.assertEqual((self.ws / "audit/06_reports/FINAL_REPORT.md").read_bytes(),
                         (self.ws / "audit/06_reports/FINAL_REPORT.candidate.md").read_bytes())
        self.assertEqual(self.run_cli("validate")[0], 0)
        doc = json.loads((self.ws / "audit/06_reports/REPORT_FACTCHECK.json").read_text(encoding="utf-8"))
        for k in ("claims_sha256", "prompt_sha256", "response_sha256", "candidate_sha256"):
            self.assertTrue(doc[k].startswith("sha256:"), k)

    def test_claim_ids_are_script_derived_and_stable(self):
        self.prepare()
        text = (self.ws / "audit/06_reports/FINAL_REPORT.candidate.md").read_text(encoding="utf-8")
        again = claimlib.derive_claims(text)
        self.assertEqual(again, self.universe())
        self.assertGreater(len(self.universe()), 5)
        self.assertTrue(any(c["generated"] for c in self.universe()))
        self.assertTrue(any(not c["generated"] for c in self.universe()))

    def test_edit_after_factcheck_invalidates_it(self):
        p = self.prepare()
        self.assertEqual(self.factcheck()[0], 0)
        p.write_text(self.candidate(" A sentence the fact-checker never saw."), encoding="utf-8")
        self.ok("report-record", "--input", str(p))
        out = self.fail("finalize-audit")
        self.assertIn("hash mismatch", json.dumps(out))

    def test_candidate_changed_while_factcheck_pending_is_stale(self):
        p = self.prepare()
        r = self.ok("factcheck-begin")
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "t-fc")
        p.write_text(self.candidate(" late edit"), encoding="utf-8")
        self.ok("report-record", "--input", str(p))          # candidate changes while the call is pending
        resp = self.response_for(r["call_id"], extra={"claims": self.supported()})
        rcp, trace = self.receipt_for(r["call_id"], resp, "t-fc")
        code, out = self.run_cli("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                                 "--trace", trace)
        self.assertEqual(code, 3)

    def test_unsupported_claim_fails_factcheck(self):
        self.prepare()
        bad = self.supported()
        bad[0] = dict(bad[0], status="UNSUPPORTED", refs=[])
        code, out, _ = self.factcheck(claims=bad)
        self.assertEqual(code, 0)
        self.assertEqual(out["verdict"], "FAIL")
        self.assertEqual(self.run_cli("finalize-audit")[0], 1)

    def test_reviewer_verdict_must_agree_with_claim_statuses(self):
        self.prepare()
        bad = self.supported()
        bad[0] = dict(bad[0], status="CONTRADICTED", refs=[])
        code, out, _ = self.factcheck(claims=bad, verdict="ACCEPT")
        self.assertEqual(code, 1)

    def test_empty_missing_duplicate_unknown_claims_fail(self):
        self.prepare()
        full = self.supported()
        cases = {"empty": [], "missing": full[:-1], "duplicate": full + [full[0]],
                 "unknown": full + [{"claim_id": "CL-000000000000", "status": "SUPPORTED", "refs": ["U-0001"]}]}
        for name, claims in cases.items():
            if name != "empty":
                pass
            r = self.ok("factcheck-begin", *(["--supersedes", self._prev] if getattr(self, "_prev", None) else []))
            self._prev = r["call_id"]
            th = "t-%s" % name
            self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", th)
            resp = self.response_for(r["call_id"], "FINDINGS", None, extra={"claims": claims})
            rcp, trace = self.receipt_for(r["call_id"], resp, th)
            out = self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                            "--trace", trace)
            self.assertEqual(out["error_code"], "MALFORMED_RESPONSE", name)
        self.fail("finalize-audit")

    def test_non_id_refs_and_unsupported_without_refs_fail(self):
        self.prepare()
        for n, mut in enumerate((lambda c: dict(c, refs=["see section 3"]), lambda c: dict(c, refs=[]))):
            claims = self.supported()
            claims[0] = mut(claims[0])
            r = self.ok("factcheck-begin", *(["--supersedes", self._prev] if getattr(self, "_prev", None) else []))
            self._prev = r["call_id"]
            self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "t-ref-%d" % n)
            resp = self.response_for(r["call_id"], "ACCEPT", None, extra={"claims": claims})
            rcp, trace = self.receipt_for(r["call_id"], resp, "t-ref-%d" % n)
            out = self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                            "--trace", trace)
            self.assertEqual(out["error_code"], "MALFORMED_RESPONSE")

    def test_ref_to_unknown_id_fails_at_record(self):
        self.prepare()
        claims = self.supported()
        claims[0] = dict(claims[0], refs=["U-9999"])
        code, out, _ = self.factcheck(claims=claims)
        self.assertEqual(code, 1)
        self.assertIn("unknown id", out["error"])

    def test_duplicate_or_misplaced_generated_block_fails(self):
        self.init()
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.ok("report-data")
        rd = json.loads((self.ws / "audit/06_reports/REPORT_DATA.json").read_text(encoding="utf-8"))
        base = self.candidate()
        dup = base + "\n" + rd["blocks"]["counts"] + "\n"
        self.record_candidate(dup, "dup.md", expect=1)
        reordered = "# Audit report (non-formal)\n\n" + "\n\n".join(
            rd["blocks"][k] for k in ("issues_table", "counts", "results_table")) + "\n\n## Narrative\n\nok.\n"
        self.record_candidate(reordered, "ord.md", expect=1)
        self.record_candidate(base.replace("AUDIT_PASS (non-formal): 1", "AUDIT_PASS (non-formal): 9"), "alt.md",
                              expect=1)
        self.record_candidate("# Audit report\n\nNo blocks at all.\n", "none.md", expect=1)
        self.record_candidate(base, "good.md")

    def test_hand_typed_counts_rejected(self):
        self.init()
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.ok("report-data")
        bad = self.candidate().replace("AUDIT_PASS (non-formal): 1", "AUDIT_PASS (non-formal): 9")
        self.assertNotEqual(bad, self.candidate())
        p, _ = self.record_candidate(bad, "c.md", expect=1)

    def test_tampered_claims_inventory_blocks_finalize(self):
        self.prepare()
        self.assertEqual(self.factcheck()[0], 0)
        p = self.ws / "audit/06_reports/REPORT_CLAIMS.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["claims"] = d["claims"][:-1]
        p.write_text(json.dumps(d), encoding="utf-8")
        self.fail("finalize-audit", expect=3)                  # hand edit: the mutation preflight refuses first

    def test_declared_factcheck_works_for_draft_but_not_submission(self):
        self.prepare()
        code, fc, _ = self.factcheck(declared=True)
        self.assertEqual(code, 0, fc)
        self.assertEqual(fc["trace_status"], "DECLARED")
        out = self.fail("finalize-audit")                              # run is assurance=submission
        self.assertIn("DECLARED", json.dumps(out))


class SubmissionGateTests(common.WS):
    """finalize-audit --assurance submission succeeds only when every gate is satisfied."""

    def candidate_and_factcheck(self, declared=False):
        self.ok("report-data")
        rd = json.loads((self.ws / "audit/06_reports/REPORT_DATA.json").read_text(encoding="utf-8"))
        p = self.ws / "audit/inbox" / "cand.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rd["skeleton"] + "Narrative: reviewed.\n", encoding="utf-8")
        self.ok("report-record", "--input", str(p))
        cl = json.loads((self.ws / "audit/06_reports/REPORT_CLAIMS.json").read_text(encoding="utf-8"))["claims"]
        thm = self.uid("thm:main")
        r = self.ok("factcheck-begin")
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "t-gate-fc")
        claims = [{"claim_id": c["claim_id"], "status": "SUPPORTED", "refs": [thm]} for c in cl]
        resp = self.response_for(r["call_id"], extra={"claims": claims})
        rcp, trace = self.receipt_for(r["call_id"], resp, "t-gate-fc", declared)
        self.ok("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                *(["--trace", trace] if trace else []))
        self.ok("factcheck-record", "--call-id", r["call_id"])

    def test_declared_run_fails_submission_with_the_unmet_gate_list(self):
        self.init(assurance="draft")
        self.ok("freeze")
        self.drive(self.uid("lem:id"), declared=True)
        self.drive(self.uid("thm:main"), declared=True)
        self.candidate_and_factcheck(declared=True)
        out = self.fail("finalize-audit", "--assurance", "submission")         # R4 #1: cannot raise the run ad hoc
        self.assertIn("set-assurance", out["error"])
        self.upgrade()
        out = self.fail("finalize-audit")
        gates = out["unmet_gates"]
        self.assertTrue(any("statement gate" in g for g in gates), gates)
        self.assertTrue(any("non-DECLARED" in g for g in gates), gates)
        self.assertTrue(any("DECLARED" in g and "report" in g for g in gates), gates)
        self.assertEqual(json.loads((self.ws / "audit/state/run.json").read_text())["phase"], "FROZEN")

    def test_everything_satisfied_submission_succeeds(self):
        self.init(assurance="draft")
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.drive(self.uid("thm:main"))
        self.candidate_and_factcheck()
        self.upgrade()
        out = self.ok("finalize-audit", "--assurance", "submission")
        self.assertEqual((out["global_verdict"], out["assurance_checked"]), ("PASS", "submission"))

    def test_no_report_means_unmet_gate(self):
        self.init(assurance="draft")
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.drive(self.uid("thm:main"))
        self.upgrade()
        out = self.fail("finalize-audit")
        self.assertTrue(any("candidate report" in g for g in out["unmet_gates"]), out)

    def test_local_check_tamper_is_an_unmet_gate(self):
        self.init(assurance="draft")
        self.ok("freeze")
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        self.drive(lem)
        self.drive(thm)
        self.candidate_and_factcheck()
        self.upgrade()
        p = self.ws / "audit/04_local_checks" / lem / "check.json"
        d = json.loads(p.read_text())
        d["steps"] = []
        p.write_text(json.dumps(d), encoding="utf-8")
        out = self.fail("finalize-audit", expect=3)    # preflight, before any gate
        self.assertIn("outside the CLI", " ".join(out["errors"]))

    def test_open_fixed_pending_reaudit_and_unvalidated_s0_are_unmet(self):
        self.init(assurance="draft")
        self.ok("freeze")
        lem = self.uid("lem:id")
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(lem)))["issue_id"]
        self.validated_evidence(lem, iid, approve=True)
        self.confirm(iid)
        self.ok("record", "--kind", "issue-state", "--input",
                self.inbox("f.json", {"issue_id": iid, "state": "FIXED_PENDING_REAUDIT"}))
        self.drive(lem, finalize=False)
        self.upgrade()
        out = self.fail("finalize-audit")
        self.assertTrue(any("FIXED_PENDING_REAUDIT" in g for g in out["unmet_gates"]), out)


class HelpTests(unittest.TestCase):
    def test_every_subcommand_has_help_and_flags_documented(self):
        parser = cli.build_parser()
        sub = [a for a in parser._actions if a.dest == "cmd"][0]
        required = {"init", "freeze", "capture", "record", "advance", "review-begin", "review-reply", "review-bind",
                    "review-complete", "review-timeout", "review-fail", "finalize-result", "finalize-audit",
                    "export", "validate", "status", "resume", "snapshot", "diff", "invalidate", "evidence-record",
                    "evidence-validate", "evidence-run", "issue-close", "issue-waive", "report-data",
                    "factcheck-begin", "factcheck-record", "lint-prompt", "lint-skills", "replay"}
        self.assertTrue(required <= set(sub.choices))
        for name, sp in sub.choices.items():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main([name, "--help"])
            self.assertEqual(code, 0)
            self.assertIn("usage:", out.getvalue())
            text = sp.format_help()
            for act in sp._actions:
                for opt in act.option_strings:
                    if opt.startswith("--"):
                        self.assertIn(opt, text)
                if act.option_strings and act.dest not in ("help",):
                    self.assertTrue(act.help or act.dest == "help", "%s %s undocumented" % (name, act.dest))

    def test_review_complete_has_no_default_model_options(self):
        parser = cli.build_parser()
        sub = [a for a in parser._actions if a.dest == "cmd"][0]
        opts = {o for a in sub.choices["review-complete"]._actions for o in a.option_strings}
        self.assertIn("--receipt", opts)
        self.assertNotIn("--model", opts)
        self.assertNotIn("--reasoning", opts)
        self.assertNotIn("--parent-call", {o for a in sub.choices["review-begin"]._actions for o in a.option_strings})

    def test_relative_workspace_exit_2(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["status", "--workspace", "rel/dir", "--json"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
