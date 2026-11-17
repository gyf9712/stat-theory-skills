"""Round-3 hardening (review/finding/report side): export gating, headings as claims, supersede/reply/correction,
main labels, anchor policy, evidence-run approval, formatting-only local-check rebinding, prompt independence."""
import json
import unittest
from pathlib import Path

try:
    import common
except ImportError:
    from . import common

from proofaudit import claims as claimlib
from proofaudit import localcheck, schemas
from proofaudit.store import Workspace

try:
    from common import issue_sub
except ImportError:
    from .common import issue_sub


class Helpers(common.WS):
    def candidate_and_factcheck(self, extra="", declared=False):
        self.ok("report-data")
        rd = json.loads((self.ws / "audit/06_reports/REPORT_DATA.json").read_text(encoding="utf-8"))
        p = self.ws / "audit/inbox" / "cand.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rd["skeleton"] + "Narrative: reviewed.\n" + extra, encoding="utf-8")
        self.ok("report-record", "--input", str(p))
        cl = json.loads((self.ws / "audit/06_reports/REPORT_CLAIMS.json").read_text(encoding="utf-8"))["claims"]
        thm = self.uid("thm:main")
        r = self.ok("factcheck-begin")
        self._thr = getattr(self, "_thr", 0) + 1
        th = "t-fc3-%d" % self._thr
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", th)
        claims = [{"claim_id": c["claim_id"], "status": "SUPPORTED", "refs": [thm]} for c in cl]
        resp = self.response_for(r["call_id"], extra={"claims": claims})
        rcp, trace = self.receipt_for(r["call_id"], resp, th, declared)
        self.ok("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                *(["--trace", trace] if trace else []))
        self.ok("factcheck-record", "--call-id", r["call_id"])
        return cl

    def drive_all(self):
        self.ok("freeze")
        self.drive(self.uid("lem:id"))
        self.drive(self.uid("thm:main"))


# ---------------------------------------------------------------- #1 export needs a matching FINAL_MANIFEST
class ExportFinalizeTests(Helpers):
    def test_export_before_finalize_audit_never_passes(self):
        self.init()
        self.drive_all()
        code, ex = self.run_cli("export")                     # draft run, all results final, NOT finalized
        self.assertEqual(code, 0, ex)
        self.assertEqual((ex["verdict"], ex["reason_code"]), ("WARN", "not_finalized"))
        doc = json.loads((self.ws / "PROOF_AUDIT.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["acceptance_status"], "provisional")
        self.assertFalse(doc["details"]["finalized"])
        self.ok("finalize-audit")
        code, ex = self.run_cli("export", "--verify")
        self.assertEqual((code, ex["verdict"]), (0, "PASS"))
        self.assertTrue(json.loads((self.ws / "PROOF_AUDIT.json").read_text())["details"]["finalized"])
        self.assertEqual(self.run_cli("export")[1]["verdict"], "PASS")          # export events never unfinalize

    def test_submission_export_refuses_without_a_matching_final_manifest(self):
        self.init(assurance="submission")
        self.drive_all()
        out = self.fail("export")
        self.assertTrue(any("FINAL_MANIFEST" in g for g in out["unmet_gates"]), out)
        self.assertFalse((self.ws / "PROOF_AUDIT.json").exists())
        self.candidate_and_factcheck()
        self.ok("finalize-audit")
        self.assertEqual(self.ok("export")["verdict"], "PASS")

    def test_export_refuses_when_state_changed_after_finalize(self):
        self.init(assurance="submission")
        self.drive_all()
        self.candidate_and_factcheck()
        self.ok("finalize-audit")
        self.assertEqual(self.ok("export")["verdict"], "PASS")
        self.ok("snapshot")                                       # any event after finalize-audit
        out = self.fail("export")
        self.assertTrue(any("state changed after finalize-audit" in g for g in out["unmet_gates"]), out)

    def test_draft_manifest_cannot_back_a_submission_export(self):
        self.init(assurance="submission")
        self.drive_all()
        self.candidate_and_factcheck()
        fm_path = self.ws / "audit/06_reports/FINAL_MANIFEST.json"
        self.ok("finalize-audit")
        fm = json.loads(fm_path.read_text(encoding="utf-8"))
        self.assertEqual(fm["assurance_checked"], "submission")
        self.assertIn("self-attested", fm["trust_model"])


# ---------------------------------------------------------------- #7 headings are claims
class HeadingClaimTests(Helpers):
    SKEL = "# Audit report (non-formal)\n\n## Narrative\n\n"

    def texts(self, body):
        return [c["text"] for c in claimlib.derive_claims(self.SKEL + body)]

    def test_markdown_heading_is_a_claim(self):
        self.assertIn("All proofs are correct", self.texts("## All proofs are correct\n"))
        self.assertIn("All proofs are correct", self.texts("###### All proofs are correct ######\n"))
        self.assertIn("All proofs are correct", self.texts("#\tAll proofs are correct\n"))

    def test_html_and_bold_only_headings_are_claims(self):
        t = self.texts("<h2>All proofs are correct</h2>\n\n**All proofs are correct**\n\n__All proofs hold__\n")
        self.assertIn("<h2>All proofs are correct</h2>", t)
        self.assertIn("**All proofs are correct**", t)
        self.assertIn("__All proofs hold__", t)

    def test_setext_heading_text_is_a_claim_underline_is_not(self):
        t = self.texts("All proofs are correct\n======================\n")
        self.assertEqual(t, ["All proofs are correct"])

    def test_only_the_fixed_skeleton_headings_are_exempt(self):
        self.assertEqual(self.texts(""), [])
        t = self.texts("## Narrative\n# Audit report (non-formal)\n")
        self.assertEqual(t, ["Narrative", "Audit report (non-formal)"])      # a repeated skeleton heading is content

    def test_heading_claim_must_be_covered_by_the_factcheck(self):
        self.init(assurance="submission")
        self.drive_all()
        self.ok("report-data")
        rd = json.loads((self.ws / "audit/06_reports/REPORT_DATA.json").read_text(encoding="utf-8"))
        p = self.ws / "audit/inbox" / "h.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rd["skeleton"] + "## All proofs are correct\n", encoding="utf-8")
        out = self.ok("report-record", "--input", str(p))
        cl = json.loads((self.ws / "audit/06_reports/REPORT_CLAIMS.json").read_text(encoding="utf-8"))["claims"]
        self.assertTrue(any(c["text"] == "All proofs are correct" for c in cl), cl)
        self.assertEqual(out["claim_count"], len(cl))


# ---------------------------------------------------------------- #8 supersede / reply / #9 correction
class ReviewLifecycleTests(Helpers):
    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("g.json", {"unit_id": self.lem, "canonical": common.CANONICAL}))

    def to_checked(self):
        self.review("statement-gate", self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")

    def begin_bound(self, role="unit-review", thread="t-x"):
        r = self.ok("review-begin", "--role", role, "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", thread)
        return r["call_id"]

    def malformed(self, cid, thread):
        resp = self.scratch / ("bad_%s.json" % cid)
        resp.write_text(json.dumps({"verdict": "ACCEPT", "findings": []}), encoding="utf-8")       # no coverage
        rcp, trace = self.receipt_for(cid, str(resp), thread)
        return self.fail("review-complete", "--call-id", cid, "--response", str(resp), "--receipt", rcp,
                         "--trace", trace)

    def test_a_returned_call_is_never_superseded(self):
        self.to_checked()
        cid = self.review("unit-review", self.lem, "FINDINGS", findings=[self.finding("gap")])
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        out = self.fail("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--supersedes", cid)
        self.assertIn("RETURNED", out["error"])
        # a fresh re-review is fine, and the old finding stays in the disposition universe
        cid2 = self.review("unit-review", self.lem, "ACCEPT")
        self.assertIsNone(self.calls()[cid]["superseded_by"])
        und = self.fail("finalize-result", "--unit-id", self.lem)
        self.assertEqual(und["undisposed"], [cid + "#1"])

    def test_pending_timeout_and_error_calls_can_still_be_superseded(self):
        self.to_checked()
        a = self.begin_bound(thread="t-a")
        self.ok("review-timeout", "--call-id", a)
        b = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--supersedes", a)["call_id"]
        self.assertEqual(self.calls()[a]["superseded_by"], b)
        self.ok("review-bind", "--call-id", b, "--thread-id", "t-b")
        self.ok("review-fail", "--call-id", b, "--error-code", "NOT_RUN")
        c = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--supersedes", b)["call_id"]
        self.ok("review-bind", "--call-id", c, "--thread-id", "t-c")
        self.complete(c, "t-c")
        self.assertEqual(self.state(self.lem), "REVIEWED")

    def test_reply_needs_resolution_of_finding(self):
        self.to_checked()
        cid = self.review("unit-review", self.lem, "FINDINGS", thread="t-p", findings=[self.finding("one")])
        rep = self.ok("review-reply", "--parent-call", cid, "--finding-id", cid + "#1")
        self.ok("review-bind", "--call-id", rep["call_id"], "--thread-id", "t-p")
        resp = self.scratch / "reply_no_res.json"
        resp.write_text(json.dumps({"verdict": "ACCEPT", "findings": [], "coverage": {
            "files_read": list(self.calls()[rep["call_id"]]["input_paths"]), "steps_reviewed": "all"}}),
            encoding="utf-8")
        rcp, trace = self.receipt_for(rep["call_id"], str(resp), "t-p")
        out = self.fail("review-complete", "--call-id", rep["call_id"], "--response", str(resp), "--receipt", rcp,
                        "--trace", trace)
        self.assertIn("resolution_of_finding", out["error"])
        self.assertEqual(self.calls()[rep["call_id"]]["error_code"], "MALFORMED_RESPONSE")
        # a failed reply can be retried (superseded) without a fresh thread of the parent
        rep2 = self.ok("review-reply", "--parent-call", cid, "--finding-id", cid + "#1", "--supersedes", rep["call_id"])
        self.ok("review-bind", "--call-id", rep2["call_id"], "--thread-id", "t-p")
        out = self.complete(rep2["call_id"], "t-p", "ACCEPT")
        self.assertEqual(self.calls()[rep2["call_id"]]["resolution_of_finding"]["finding_id"], cid + "#1")

    def test_reply_resolution_must_name_the_asked_finding(self):
        self.to_checked()
        cid = self.review("unit-review", self.lem, "FINDINGS", thread="t-p", findings=[self.finding("one"),
                                                                                       self.finding("two")])
        rep = self.ok("review-reply", "--parent-call", cid, "--finding-id", cid + "#2")
        self.ok("review-bind", "--call-id", rep["call_id"], "--thread-id", "t-p")
        resp = self.response_for(rep["call_id"], "ACCEPT", extra={"resolution_of_finding": {
            "finding_id": cid + "#1", "resolution": "WITHDRAWN", "explanation": "x"}})
        rcp, trace = self.receipt_for(rep["call_id"], resp, "t-p")
        out = self.fail("review-complete", "--call-id", rep["call_id"], "--response", resp, "--receipt", rcp,
                        "--trace", trace)
        self.assertIn("not the finding this reply asks about", out["error"])

    def test_correct_response_for_a_malformed_unit_review(self):
        self.to_checked()
        cid = self.begin_bound(thread="t-m")
        self.malformed(cid, "t-m")
        self.assertEqual(self.state(self.lem), "REVIEW_TIMEOUT")
        fresh = self.ok("review-correct-response", "--call-id", cid)
        new = fresh["call_id"]
        self.assertEqual((fresh["corrects"], fresh["thread_id"]), (cid, "t-m"))
        self.assertEqual(fresh["mcp"]["tool"], "mcp__codex__codex-reply")
        c = self.calls()
        self.assertEqual(c[cid]["superseded_by"], new)
        self.assertEqual((c[new]["kind"], c[new]["correction_of"], c[new]["thread_id"]), ("correction", cid, "t-m"))
        self.assertEqual(self.state(self.lem), "REVIEW_PENDING")
        self.assertTrue(Path(fresh["prompt_path"]).read_text(encoding="utf-8"))
        self.complete(new, "t-m")                                  # once valid: the original transition
        self.assertEqual(self.state(self.lem), "REVIEWED")
        self.assertEqual(self.calls()[new]["prompt_independence"], "VERIFIED")
        self.assertEqual(self.ok("finalize-result", "--unit-id", self.lem)["verdict"], "AUDIT_PASS")

    def test_correct_response_for_a_malformed_statement_gate(self):
        cid = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)["call_id"]
        self.ok("review-bind", "--call-id", cid, "--thread-id", "t-g")
        self.malformed(cid, "t-g")
        self.assertEqual(self.state(self.lem), "GATE_PENDING")
        new = self.ok("review-correct-response", "--call-id", cid)["call_id"]
        self.complete(new, "t-g")
        self.assertEqual(self.state(self.lem), "GATE_PASSED")

    def test_correct_response_only_for_malformed_error_calls(self):
        self.to_checked()
        a = self.begin_bound(thread="t-a")
        self.fail("review-correct-response", "--call-id", a)                     # still PENDING
        self.ok("review-fail", "--call-id", a, "--error-code", "NOT_RUN")
        self.fail("review-correct-response", "--call-id", a)                     # ERROR but not MALFORMED_RESPONSE
        self.fail("review-correct-response", "--call-id", "RV-0099")

    def test_correction_chain_is_bounded(self):
        self.to_checked()
        cid = self.begin_bound(thread="t-m")
        self.malformed(cid, "t-m")
        n1 = self.ok("review-correct-response", "--call-id", cid)["call_id"]
        self.malformed(n1, "t-m")
        n2 = self.ok("review-correct-response", "--call-id", n1)["call_id"]
        self.malformed(n2, "t-m")
        self.fail("review-correct-response", "--call-id", n2)
        self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--supersedes", n2)

    def test_correction_needs_unchanged_inputs(self):
        self.to_checked()
        cid = self.begin_bound(thread="t-m")
        self.malformed(cid, "t-m")
        self.paper.write_bytes(self.paper.read_bytes() + b"% edit\n")
        self.fail("review-correct-response", "--call-id", cid, expect=3)

    def test_prompt_independence_is_verified_from_the_fixed_template(self):
        self.to_checked()
        cid = self.review("unit-review", self.lem)
        c = self.calls()[cid]
        self.assertEqual(c["prompt_independence"], "VERIFIED")
        self.assertEqual(c["template"], "proof_review.txt")
        self.assertTrue(set(c["mandatory_paths"]) <= set(c["prompt_paths"]))
        # a template other than the fixed one cannot back an independence claim
        r = self.fail("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--template", "proof_reply.txt")
        self.assertIn("fixed review template", r["error"])

    def test_prompt_not_equal_to_the_rendering_is_prompt_tampered(self):
        self.to_checked()
        cid = self.begin_bound(thread="t-x")
        # same hash bookkeeping, but a prompt that is not the fixed rendering: simulate by changing the recorded
        # path set through the API (a hand edit would be stopped by the preflight, so go through a tx)
        ws = Workspace(str(self.ws))
        with ws.tx() as tx:
            tx.calls["calls"][cid]["prompt_paths"] = tx.calls["calls"][cid]["prompt_paths"][:-1]
            tx.touch("review_calls")
            tx.commit("test_tamper")
        resp = self.response_for(cid)
        rcp, trace = self.receipt_for(cid, resp, "t-x")
        out = self.fail("review-complete", "--call-id", cid, "--response", resp, "--receipt", rcp, "--trace", trace)
        self.assertEqual(out["error_code"], "PROMPT_TAMPERED")

    def test_trace_must_embed_prompt_and_response_hashes(self):
        self.to_checked()
        cid = self.begin_bound(thread="t-x")
        resp = self.response_for(cid)
        rcp, trace = self.receipt_for(cid, resp, "t-x")
        c = self.calls()[cid]
        rec = json.loads(Path(rcp).read_text())
        for drop in ("prompt_sha256", "response_sha256"):
            tp = self.scratch / ("trace_no_%s.txt" % drop)
            tp.write_text("mcp codex tool_call_id=%s threadId=t-x" % rec["tool_call_id"]
                          + (" response_sha256=%s" % rec["response_sha256"] if drop == "prompt_sha256" else "")
                          + (" prompt_sha256=%s" % rec["prompt_sha256"] if drop == "response_sha256" else ""),
                          encoding="utf-8")
            from proofaudit.codec import sha256_bytes
            rec2 = dict(rec, provider_trace_sha256=sha256_bytes(tp.read_bytes()))
            rp2 = self.scratch / ("rc_%s.json" % drop)
            rp2.write_text(json.dumps(rec2), encoding="utf-8")
            out = self.fail("review-complete", "--call-id", cid, "--response", resp, "--receipt", str(rp2),
                            "--trace", str(tp))
            self.assertEqual(out["error_code"], "RECEIPT_INVALID")
            self.assertIn(drop, out["error"])
            break                                                # call is ERROR now; one case is enough here

    def test_status_is_renamed_and_never_called_forgery_resistant(self):
        self.to_checked()
        cid = self.review("unit-review", self.lem)
        c = self.calls()[cid]
        self.assertEqual(c["trace_status"], "SELF_ATTESTED_TRACE_BOUND")
        text = (Path(schemas.__file__).parent / "reviews.py").read_text(encoding="utf-8")
        self.assertNotIn('"TRACE_BOUND"', text)
        self.assertIn("NOT forgery resistance", " ".join(text.split()))


# ---------------------------------------------------------------- #15 main labels, results validation
class MainLabelTests(common.WS):
    def test_init_main_label_marks_a_lemma_as_main(self):
        self.ok("init", "--main", str(self.paper), "--main-label", "lem:id")
        out = self.ok("freeze")
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        self.assertEqual(sorted(out["main_result_ids"]), sorted([lem, thm]))
        results = json.loads((self.ws / "audit/state/RESULTS.json").read_text(encoding="utf-8"))
        self.assertIn(lem, results["main_result_ids"])
        # a lemma that is a main result makes its issue GLOBAL
        r = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(lem, "INVALID")))
        self.assertEqual((r["axis_b"], r["severity"]), ("GLOBAL", "S0"))

    def test_freeze_main_label_and_refreeze_keeps_it(self):
        self.init()
        out = self.ok("freeze", "--main-label", "lem:id")
        self.assertIn(self.uid("lem:id"), out["main_result_ids"])
        self.paper.write_bytes(self.paper.read_bytes().replace(b"Expand the square.", b"Expand the square (by FOIL)."))
        out = self.ok("freeze", "--new-revision")
        self.assertIn(self.uid("lem:id"), out["main_result_ids"])

    def test_unknown_or_non_auditable_main_label_is_refused_before_freezing(self):
        self.init()
        out = self.fail("freeze", "--main-label", "no:such")
        self.assertIn("no:such", json.dumps(out))
        self.fail("freeze", "--main-label", "as:A")                  # an assumption is not an auditable result
        self.assertFalse((self.ws / "audit/state/frozen_manifest.json").exists())
        self.ok("freeze", "--main-label", "lem:id")

    def test_repeatable_flag(self):
        self.init()
        out = self.ok("freeze", "--main-label", "lem:id", "--main-label", "thm:main")
        self.assertEqual(len(out["main_labels"]), 2)

    def test_results_validation_of_main_result_ids(self):
        self.init(assurance="submission")
        self.ok("freeze")
        doc = json.loads((self.ws / "audit/state/RESULTS.json").read_text(encoding="utf-8"))
        self.assertEqual(schemas.validate_results(doc), [])
        bad = dict(doc, main_result_ids=["U-9999"])
        self.assertTrue(any("main_result_ids" in e for e in schemas.validate_results(bad)))
        asm = self.uid("as:A")
        self.assertTrue(any("main_result_ids" in e for e in schemas.validate_results(dict(doc, main_result_ids=[asm]))))
        empty = dict(doc, main_result_ids=[])
        self.assertTrue(any("non-empty" in e for e in schemas.validate_results(empty)))
        self.assertEqual(schemas.validate_results(dict(empty, assurance="draft")), [])

    def test_init_help_makes_the_assurance_default_explicit(self):
        import io
        import contextlib
        from proofaudit import cli
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main(["init", "--help"])
        text = " ".join(buf.getvalue().split())
        self.assertIn("The DEFAULT is draft", text)
        self.assertIn("--assurance submission", text)


# ---------------------------------------------------------------- #10 anchor policy
class AnchorPolicyTests(Helpers):
    def anchor(self):
        return str(self.tmp / "anchors" / "anchor.jsonl")

    def test_anchor_required_needs_an_anchor_at_init_and_for_every_mutation(self):
        self.fail("init", "--main", str(self.paper), "--anchor-required", expect=2)
        a = self.anchor()
        out = self.ok("init", "--main", str(self.paper), "--assurance", "submission", "--anchor-required",
                      "--anchor", a)
        self.assertTrue(out["anchor_required"])
        self.assertTrue(json.loads((self.ws / "audit/state/run.json").read_text())["anchor_required"])
        r = self.fail("freeze", expect=2)                                  # no anchor given
        self.assertIn("anchor-required", r["error"])
        self.ok("freeze", "--anchor", a)
        # read-only commands still work without the anchor
        self.assertEqual(self.run_cli("status")[0], 0)
        self.assertEqual(self.run_cli("index")[0], 0)
        self.assertEqual(self.run_cli("resume")[0], 0)

    def test_submission_needs_a_current_anchor_when_required(self):
        a = self.anchor()
        self.ok("init", "--main", str(self.paper), "--assurance", "submission", "--anchor-required", "--anchor", a)
        self.ok("freeze", "--anchor", a)
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        # drive both units with the anchor on every command
        import io
        orig = self.run_cli

        def anchored(*args, **kw):
            return orig(*args, "--anchor", a, **kw)
        self.run_cli = anchored
        try:
            self.drive(lem)
            self.drive(thm)
            self.candidate_and_factcheck()
            # advance the chain WITHOUT the anchor through the API: the anchor is now behind the head
            ws = Workspace(str(self.ws))
            from proofaudit import reports
            reports.report_data(ws)
            out = self.fail("finalize-audit")
            self.assertTrue(any("anchor is not current" in g for g in out["unmet_gates"]), out)
            self.ok("anchor", "write")
            self.ok("report-data")
            self.candidate_and_factcheck(extra="Second pass after the anchor was refreshed.\n")
            res = self.ok("finalize-audit")
            self.assertEqual(res["global_verdict"], "PASS")
            self.ok("export")
            ev = [json.loads(l) for l in Path(a).read_text(encoding="utf-8").splitlines() if l.strip()]
            head = json.loads((self.ws / "audit/state/RESULTS.json").read_text(encoding="utf-8"))["event_head"]
            self.assertEqual(ev[-1]["seq"], head)                         # re-anchored after finalize and export
            fm = json.loads((self.ws / "audit/06_reports/FINAL_MANIFEST.json").read_text(encoding="utf-8"))
            self.assertTrue(fm["anchor_required"])
        finally:
            self.run_cli = orig


# ---------------------------------------------------------------- #12 evidence-run approval
class EvidenceRunApprovalTests(common.WS):
    TEX = common.ERROR_TEX
    SCRIPT = "from fractions import Fraction as F\nx=F(1,2)\nassert x*x < x\nprint('ok')\n"

    def issue(self):
        lem = self.uid("lem:id")
        return self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(lem)))["issue_id"]

    def test_submission_refuses_unapproved_scripts(self):
        from proofaudit.codec import sha256_bytes
        self.init(assurance="submission")
        self.ok("freeze")
        iid = self.issue()
        script = self.scratch / "cex.py"
        script.write_text(self.SCRIPT, encoding="utf-8")
        out = self.fail("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode",
                        "RATIONAL_EXACT")
        self.assertIn("human-approved", out["error"])
        self.fail("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "RATIONAL_EXACT",
                  "--approved-script-sha256", "sha256:" + "0" * 64, expect=2)
        h = sha256_bytes(script.read_bytes())
        r = self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "RATIONAL_EXACT",
                    "--approved-script-sha256", h)
        rec = json.loads((self.ws / "audit/05_adversarial/evidence" / r["evidence_id"] / "receipt.json").read_text())
        self.assertEqual((rec["human_approved"], rec["approved_script_sha256"]), (True, h))
        # a bare hex digest is accepted too
        self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "RATIONAL_EXACT",
                "--approved-script-sha256", h.split(":", 1)[1])

    def test_draft_runs_without_approval_and_checks_a_given_hash(self):
        self.init(assurance="draft")
        self.ok("freeze")
        iid = self.issue()
        script = self.scratch / "cex.py"
        script.write_text(self.SCRIPT, encoding="utf-8")
        r = self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "RATIONAL_EXACT")
        rec = json.loads((self.ws / "audit/05_adversarial/evidence" / r["evidence_id"] / "receipt.json").read_text())
        self.assertFalse(rec["human_approved"])
        self.fail("evidence-run", "--issue-id", iid, "--script", str(script), "--approved-script-sha256",
                  "sha256:" + "1" * 64, expect=2)


# ---------------------------------------------------------------- #11 formatting-only revision keeps the check
class FormattingRebindTests(common.WS):
    def checked_unit(self):
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("g.json", {"unit_id": self.lem, "canonical": common.CANONICAL}))
        self.review("statement-gate", self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.review("unit-review", self.lem)

    def reformat(self):
        self.paper.write_bytes(self.paper.read_bytes().replace(
            b"For all real $x$, $(x+1)^2 = x^2+2x+1$.", b"For all real $x$,   % a comment\n$(x+1)^2 = x^2+2x+1$."))
        return self.ok("freeze", "--new-revision")

    def test_formatting_only_statement_revision_keeps_the_local_check_valid(self):
        self.checked_unit()
        out = self.reformat()
        self.assertIn(self.lem, out["reformatted"])
        self.assertEqual(self.state(self.lem), "REVIEWED")
        v = self.run_cli("validate")
        self.assertEqual(v[0], 0, v)
        fin = self.ok("finalize-result", "--unit-id", self.lem)
        self.assertEqual(fin["verdict"], "AUDIT_PASS")

    def test_semantic_revision_still_stales_the_unit(self):
        self.checked_unit()
        self.paper.write_bytes(self.paper.read_bytes().replace(b"(x+1)^2 = x^2+2x+1", b"(x+1)^2 = x^2+2x+2"))
        out = self.ok("freeze", "--new-revision")
        self.assertIn(self.lem, out["revised"])
        self.assertEqual(self.state(self.lem), "STATEMENT_FROZEN")

    def test_freeze_rebinds_the_check_and_the_helper_is_idempotent(self):
        self.checked_unit()
        old = self.statement(self.lem)
        self.reformat()
        new = self.statement(self.lem)
        chk = json.loads((self.ws / "audit/04_local_checks" / self.lem / "check.json").read_text(encoding="utf-8"))
        self.assertEqual((chk["statement_id"], chk["statement_sha256"]), (new["statement_id"], new["verbatim_sha256"]))
        self.assertEqual(chk["rebound_from"][0]["statement_sha256"], old["verbatim_sha256"])
        ws = Workspace(str(self.ws))
        self.assertIsNone(localcheck.rebind_local_check(ws, self.lem, old, new))      # already rebound

    def test_helper_and_lineage_fallback_for_an_unrebound_check(self):
        self.checked_unit()
        old = self.statement(self.lem)
        self.reformat()
        new = self.statement(self.lem)
        ws = Workspace(str(self.ws))
        chk = ws.read_json("local_check", unit_id=self.lem)
        orig = {k: v for k, v in chk.items() if k != "rebound_from"}
        orig.update(statement_id=old["statement_id"], statement_sha256=old["verbatim_sha256"])
        with ws.tx() as tx:                                  # state as it was before any rebinding existed
            tx.write_json("local_check", orig, unit_id=self.lem)
            tx.commit("test_unbind", "result", self.lem)
        v = self.run_cli("validate")
        self.assertEqual(v[0], 0, v)                          # accepted through the FORMATTING_ONLY lineage
        self.assertEqual(self.ok("finalize-result", "--unit-id", self.lem)["verdict"], "AUDIT_PASS")
        rec = localcheck.rebind_local_check(ws, self.lem, old, new)
        self.assertTrue(rec is not None)
        self.assertEqual((rec["statement_id"], rec["statement_sha256"]), (new["statement_id"], new["verbatim_sha256"]))
        self.assertEqual(rec["rebound_from"][0]["statement_sha256"], old["verbatim_sha256"])
        sem = dict(new, semantic_token_sha256="sha256:" + "9" * 64)
        self.assertIsNone(localcheck.rebind_local_check(ws, self.lem, new, sem))      # semantic difference: no rebind


if __name__ == "__main__":
    unittest.main()
