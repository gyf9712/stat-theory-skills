import json
import os
import subprocess
import unittest
from pathlib import Path

try:
    import common
except ImportError:
    from . import common

from proofaudit import reviews, schemas

try:
    from common import issue_sub
except ImportError:
    from .common import issue_sub

ISO_TEX = common.CLEAN_TEX.replace(
    r"\end{document}",
    "\\begin{lemma}\\label{lem:iso}\nFor all real $y$, $y^2 \\ge 0$.\n\\end{lemma}\n"
    "\\begin{proof}\nSquares are nonnegative.\n\\end{proof}\n\\end{document}")


class FindingsTests(common.WS):
    TEX = common.ERROR_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")

    def test_severity_is_computed_and_axis_b_derived(self):
        cases = {"INVALID": "S0", "UNJUSTIFIED": "S1", "OVERSTATED": "S1", "COSMETIC": "S3"}
        for a, s in cases.items():
            self.assertEqual(schemas.compute_severity(a, "GLOBAL"), s)
            r = self.ok("record", "--kind", "issue", "--input", self.inbox("i.json", issue_sub(self.lem, a)))
            self.assertEqual(r["severity"], s)
            self.assertEqual(r["axis_b"], "GLOBAL")          # lem:id is used by the main theorem
            self.assertIn("main result", r["axis_b_basis"])

    def test_axis_b_cannot_be_downgraded_by_label(self):
        out = self.fail("record", "--kind", "issue", "--input", self.inbox("i.json", issue_sub(self.lem, "INVALID", "LOCAL")),
                        expect=2)
        self.assertIn("derived", json.dumps(out))
        # the main theorem itself is GLOBAL as well
        thm = self.uid("thm:main")
        self.fail("record", "--kind", "issue", "--input", self.inbox("j.json", issue_sub(thm, "INVALID", "LOCAL")),
                  expect=2)
        # an affected claim that is a main result makes the issue GLOBAL
        r = self.ok("record", "--kind", "issue", "--input", self.inbox("k.json", issue_sub(
            self.lem, "COSMETIC", affected_claim_ids=[self.lem, thm])))
        self.assertEqual(r["axis_b"], "GLOBAL")

    def test_unknown_unit_or_no_main_results_is_global(self):
        # unknown affected claim id -> GLOBAL
        r = self.ok("record", "--kind", "issue", "--input", self.inbox("u.json", issue_sub(
            self.lem, "COSMETIC", affected_claim_ids=["U-9999"])))
        self.assertEqual(r["axis_b"], "GLOBAL")

    def test_llm_supplied_disagreeing_severity_rejected(self):
        code, out = self.run_cli("record", "--kind", "issue", "--input",
                                 self.inbox("i.json", issue_sub(self.lem, severity="S3")))
        self.assertEqual(code, 2)
        self.assertTrue(any("disagrees with computed S0" in e for e in out["errors"]), out)
        self.ok("record", "--kind", "issue", "--input", self.inbox("i2.json", issue_sub(self.lem, severity="S0")))
        self.ok("record", "--kind", "issue", "--input", self.inbox("i3.json", issue_sub(self.lem, severity="CRITICAL")))

    def test_unknown_category_rejected(self):
        self.fail("record", "--kind", "issue", "--input",
                  self.inbox("c.json", issue_sub(self.lem, category="MECHANICAL_SNEAKY")), expect=2)
        self.fail("record", "--kind", "issue", "--input",
                  self.inbox("c2.json", issue_sub(self.lem, category="MADE_UP")), expect=2)

    def test_llm_supplied_issue_id_rejected(self):
        code, out = self.run_cli("record", "--kind", "issue", "--input",
                                 self.inbox("i.json", issue_sub(self.lem, issue_id="I-0099")))
        self.assertEqual(code, 2)

    def test_record_requires_inbox(self):
        p = self.scratch / "outside.json"
        p.write_text(json.dumps(issue_sub(self.lem)))
        self.fail("record", "--kind", "issue", "--input", str(p))

    def test_inbox_prefix_sibling_rejected(self):
        evil = self.ws / "audit" / "inbox_evil"
        evil.mkdir(parents=True)
        (evil / "x.json").write_text(json.dumps(issue_sub(self.lem)), encoding="utf-8")
        out = self.fail("record", "--kind", "issue", "--input", str(evil / "x.json"))
        self.assertIn("audit/inbox", out["error"])

    def test_inbox_junction_escape_rejected(self):
        if os.name != "nt":
            self.skipTest("junctions are Windows-specific")
        outside = self.scratch / "outside_dir"
        outside.mkdir()
        (outside / "x.json").write_text(json.dumps(issue_sub(self.lem)), encoding="utf-8")
        link = self.ws / "audit" / "inbox"
        link.mkdir(parents=True, exist_ok=True)
        junction = link / "jn"
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(outside)], capture_output=True)
        if r.returncode != 0:
            self.skipTest("cannot create a junction here")
        self.fail("record", "--kind", "issue", "--input", str(junction / "x.json"))

    def test_ids_allocated_sequentially(self):
        a = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        b = self.ok("record", "--kind", "issue", "--input", self.inbox("b.json", issue_sub(self.lem)))["issue_id"]
        self.assertEqual((a, b), ("I-0001", "I-0002"))

    def test_s0_s1_cannot_start_confirmed_or_be_confirmed_without_evidence(self):
        self.fail("record", "--kind", "issue", "--input", self.inbox("c.json", issue_sub(self.lem, state="CONFIRMED")))
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        out = self.fail("record", "--kind", "issue-state", "--input",
                        self.inbox("s.json", {"issue_id": iid, "state": "CONFIRMED"}))
        self.assertIn("evidence", out["error"])

    def cert(self, **kw):
        d = {"kind": "FAILED_STEP_CERTIFICATE", "exactness": "EXACT", "claim": "claim fails at 1/2",
             "failure_certificate": {"premises": ["x = 1/2"], "claimed_transition": "x^2 >= x",
                                     "failed_condition": "1/4 < 1/2", "source_refs": [self.lem]}}
        d.update(kw)
        return d

    def test_fake_certificate_is_candidate_and_cannot_confirm(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        ev = self.ok("evidence-record", "--issue-id", iid, "--input", self.inbox("e.json", self.cert()))
        self.assertEqual(ev["status"], "CANDIDATE")              # never auto-VALIDATED
        out = self.fail("record", "--kind", "issue-state", "--input",
                        self.inbox("s.json", {"issue_id": iid, "state": "CONFIRMED"}))
        self.assertIn("evidence-review", out["error"])
        # a receipt that the reviewer REJECTED the witness cannot validate it either
        cid = self.evidence_review(self.lem, ev["evidence_id"], accept=False)
        self.fail("evidence-validate", "--evidence-id", ev["evidence_id"], "--review-call", cid)
        # a DECLARED (no provider trace) evidence-review cannot validate it
        cid2 = self.evidence_review(self.lem, ev["evidence_id"], declared=True)
        self.fail("evidence-validate", "--evidence-id", ev["evidence_id"], "--review-call", cid2)
        self.fail("record", "--kind", "issue-state", "--input",
                  self.inbox("s2.json", {"issue_id": iid, "state": "CONFIRMED"}))

    def test_certificate_with_independent_receipt_allows_confirm(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        ev = self.ok("evidence-record", "--issue-id", iid, "--input", self.inbox("e.json", self.cert()))
        cid = self.evidence_review(self.lem, ev["evidence_id"])
        out = self.ok("evidence-validate", "--evidence-id", ev["evidence_id"], "--review-call", cid)
        self.assertEqual(out["status"], "VALIDATED")
        self.confirm(iid)

    def test_certificate_source_refs_must_resolve(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        bad = self.cert(failure_certificate={"premises": ["p"], "claimed_transition": "t", "failed_condition": "f",
                                             "source_refs": ["anything"]})
        ev = self.ok("evidence-record", "--issue-id", iid, "--input", self.inbox("e.json", bad))
        cid = self.evidence_review(self.lem, ev["evidence_id"])
        out = self.fail("evidence-validate", "--evidence-id", ev["evidence_id"], "--review-call", cid)
        self.assertIn("source_refs", out["error"])

    def test_hand_edited_evidence_blocks_the_next_mutation(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        ev = self.ok("evidence-record", "--issue-id", iid, "--input", self.inbox("e.json", self.cert()))
        r = self.ok("review-begin", "--role", "evidence-review", "--unit-id", self.lem, "--evidence-id",
                    ev["evidence_id"])
        epath = self.ws / "audit/05_adversarial/evidence" / ev["evidence_id"] / "evidence.json"
        epath.write_bytes(epath.read_bytes() + b" ")
        # a hand edit is caught by the mutation preflight before anything is recorded on top of it
        code, out = self.run_cli("review-bind", "--call-id", r["call_id"], "--thread-id", "te")
        self.assertEqual(code, 3, out)
        self.assertIn("outside the CLI", " ".join(out["errors"]))

    def test_float_or_random_evidence_cannot_confirm(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        ev = self.ok("evidence-record", "--issue-id", iid, "--input", self.inbox("e.json", self.cert(
            kind="COUNTEREXAMPLE_NUMERIC", exactness="NUMERIC",
            failure_certificate={"premises": ["grid"], "claimed_transition": "t", "failed_condition": "f",
                                 "source_refs": []})))
        self.assertEqual(ev["status"], "CANDIDATE")
        cid = self.evidence_review(self.lem, ev["evidence_id"])
        self.fail("evidence-validate", "--evidence-id", ev["evidence_id"], "--review-call", cid)
        script = self.scratch / "cex_float.py"
        script.write_text("print(0.5**2 < 0.5)\n")
        run = self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "FLOAT")
        self.assertEqual(run["status"], "CANDIDATE")
        cid2 = self.evidence_review(self.lem, run["evidence_id"])
        self.fail("evidence-validate", "--evidence-id", run["evidence_id"], "--review-call", cid2)
        self.fail("record", "--kind", "issue-state", "--input",
                  self.inbox("s.json", {"issue_id": iid, "state": "CONFIRMED"}))

    def test_exact_script_receipt_needs_review_then_replays(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        script = self.scratch / "cex.py"
        script.write_text("from fractions import Fraction as F\nx=F(1,2)\nprint(x*x < x)\n")
        run = self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "RATIONAL_EXACT",
                      "--claim", "x=1/2 violates x^2>=x")
        self.assertEqual(run["status"], "CANDIDATE")                # exact script alone is not enough
        self.fail("record", "--kind", "issue-state", "--input",
                  self.inbox("s0.json", {"issue_id": iid, "state": "CONFIRMED"}))
        rc = json.loads((self.ws / "audit/05_adversarial/evidence/E-0001/receipt.json").read_text())
        self.assertEqual(rc["exit_code"], 0)
        self.assertTrue(rc["stdout_sha256"].startswith("sha256:"))
        self.assertFalse(rc["isolation"]["os_sandbox"])
        cid = self.evidence_review(self.lem, "E-0001")
        self.ok("evidence-validate", "--evidence-id", "E-0001", "--review-call", cid)
        self.confirm(iid)
        self.assertEqual(self.run_cli("replay")[0], 0)
        (self.ws / "audit/05_adversarial/evidence/E-0001/stdout.txt").write_bytes(b"forged\n")
        self.assertEqual(self.run_cli("replay")[0], 1)

    def test_evidence_script_timeout_is_candidate(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        script = self.scratch / "slow.py"
        script.write_text("import time\ntime.sleep(30)\n")
        run = self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--timeout-seconds", "1",
                      "--numeric-mode", "RATIONAL_EXACT")
        self.assertTrue(run["timed_out"])
        self.assertEqual(run["status"], "CANDIDATE")

    def test_evidence_run_detects_and_undoes_workspace_tampering(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        results = self.ws / "audit/state/RESULTS.json"
        before = {p: p.read_bytes() for p in (results, self.paper, self.ws / "audit/06_reports/issues.json")}
        for target in before:
            script = self.scratch / "evil.py"
            script.write_text("open(%r, 'ab').write(b' tampered')\n" % str(target))
            out = self.fail("evidence-run", "--issue-id", iid, "--script", str(script),
                            "--numeric-mode", "RATIONAL_EXACT")
            self.assertIn("modified workspace files", out["error"])
            for p, b in before.items():
                self.assertEqual(p.read_bytes(), b, "tampering must be undone: %s" % p.name)
        # a script that merely tries to launder by deleting a file is detected too
        script = self.scratch / "rm.py"
        script.write_text("import os\nos.remove(%r)\n" % str(self.ws / "audit/06_reports/issues.json"))
        self.fail("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "RATIONAL_EXACT")
        self.assertTrue((self.ws / "audit/06_reports/issues.json").exists())
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_evidence_run_cwd_is_not_the_workspace(self):
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        script = self.scratch / "cwd.py"
        script.write_text("import os\nprint(os.getcwd())\n")
        self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode", "RATIONAL_EXACT")
        out = (self.ws / "audit/05_adversarial/evidence/E-0001/stdout.txt").read_text()
        self.assertNotIn(str(self.ws), out)

    def test_mechanical_severity_mapping(self):
        for lvl, s in (("CRITICAL", "S0"), ("HIGH", "S1"), ("MEDIUM", "S2"), ("LOW", "S3")):
            r = self.ok("record", "--kind", "mechanical-finding", "--input", self.inbox("m.json", {
                "tool": "proof_index", "code": "dependency_cycle", "mechanical_severity": lvl,
                "summary": "demo", "label": "lem:id"}))
            self.assertEqual(r["severity"], s)

    def test_unstated_input_generates_issue_and_blocks_pass(self):
        r = self.ok("record", "--kind", "input", "--input", self.inbox("in.json", {
            "consumer_unit_id": self.lem, "used_at_step": "S2", "provenance": "UNSTATED_USED",
            "statement": "independence of X_i", "load_bearing": True, "verification_status": "NOT_CHECKED"}))
        self.assertTrue(r["generated_issue_id"])
        res = json.loads((self.ws / "audit/06_reports/issues.json").read_text())["issues"]
        self.assertEqual(res[0]["category"], "HIDDEN_ASSUMPTION")
        self.assertEqual(res[0]["state"], "CANDIDATE")

    def test_input_schema_rules(self):
        base = {"consumer_unit_id": self.lem, "used_at_step": "S1", "statement": "s", "load_bearing": True}
        bad = [
            dict(base, provenance="UPSTREAM_ISSUE_CLAUSE", verification_status="NOT_CHECKED"),
            dict(base, provenance="PENDING_PREDECESSOR_CLAUSE", verification_status="NOT_CHECKED"),
            dict(base, provenance="PAPER_CITATION", verification_status="NOT_CHECKED"),
            dict(base, provenance="STANDARD_NAMED_FACT", verification_status="INDEPENDENTLY_CHECKED"),
        ]
        for i, sub in enumerate(bad):
            code, out = self.run_cli("record", "--kind", "input", "--input", self.inbox("b%d.json" % i, sub))
            self.assertEqual(code, 2, sub["provenance"])
        ok = dict(base, provenance="PENDING_PREDECESSOR_CLAUSE", verification_status="PENDING")
        self.ok("record", "--kind", "input", "--input", self.inbox("ok.json", ok))

    def test_free_text_evidence_refs_cannot_upgrade_an_input(self):
        base = {"consumer_unit_id": self.lem, "used_at_step": "S1", "statement": "s", "load_bearing": True,
                "provenance": "STANDARD_NAMED_FACT"}
        for vs in ("INDEPENDENTLY_CHECKED", "EXACT_STATEMENT_CHECKED"):
            self.fail("record", "--kind", "input", "--input",
                      self.inbox("a-%s.json" % vs, dict(base, verification_status=vs, evidence_refs=["anything"])),
                      expect=2)
        # well-formed but unresolvable typed refs
        self.fail("record", "--kind", "input", "--input", self.inbox("b.json", dict(
            base, verification_status="EXACT_STATEMENT_CHECKED", evidence_refs=["evidence:E-0042"])))
        self.fail("record", "--kind", "input", "--input", self.inbox("c.json", dict(
            base, verification_status="INDEPENDENTLY_CHECKED", evidence_refs=["review:RV-0042"])))
        self.fail("record", "--kind", "input", "--input", self.inbox("d.json", dict(
            base, verification_status="EXACT_STATEMENT_CHECKED", evidence_refs=["quote:Q-0001"])))

    def test_paper_citation_capped_until_quote_record_exists(self):
        base = {"consumer_unit_id": self.lem, "used_at_step": "S1", "statement": "s", "load_bearing": True,
                "provenance": "PAPER_CITATION", "source_ref": {"bibkey": "k", "result_locator": "Thm 1"}}
        self.fail("record", "--kind", "input", "--input", self.inbox("a.json", dict(
            base, verification_status="INDEPENDENTLY_CHECKED", evidence_refs=["review:RV-0001"])), expect=2)
        self.ok("record", "--kind", "input", "--input", self.inbox("b.json", dict(
            base, verification_status="LOCAL_EXCERPT_ONLY")))

    def test_exact_statement_checked_needs_a_matching_input_check_receipt(self):
        lem, thm = self.lem, self.uid("thm:main")
        iid = self.new_input(lem)
        # a unit review (even trace-bound, even of the consumer) never upgrades an input
        cid_unit = self.drive(lem, finalize=False)
        self.fail("record", "--kind", "input-state", "--input", self.inbox("s1.json", {
            "input_id": iid, "verification_status": "INDEPENDENTLY_CHECKED", "evidence_refs": ["review:" + cid_unit]}))
        # failure evidence never doubles as input evidence
        iss = self.ok("record", "--kind", "issue", "--input", self.inbox("i.json", issue_sub(lem, "COSMETIC")))
        eid = self.ok("evidence-record", "--issue-id", iss["issue_id"], "--input",
                      self.inbox("e.json", self.cert()))["evidence_id"]
        self.fail("record", "--kind", "input-state", "--input", self.inbox("s2.json", {
            "input_id": iid, "verification_status": "EXACT_STATEMENT_CHECKED", "evidence_refs": ["evidence:" + eid]}))
        # creation with a strong status is refused outright
        self.fail("record", "--kind", "input", "--input", self.inbox("c.json", {
            "consumer_unit_id": lem, "used_at_step": "S1", "statement": "s", "load_bearing": True,
            "provenance": "STANDARD_NAMED_FACT", "verification_status": "EXACT_STATEMENT_CHECKED",
            "evidence_refs": ["review:" + cid_unit]}))
        # the proper path: input-review of THIS input, then input-check
        rc = self.input_review(lem, iid)
        out = self.ok("input-check", "--input-id", iid, "--review-call", rc)
        self.assertEqual(out["verification_status"], "EXACT_STATEMENT_CHECKED")
        rec = out["receipt"]
        self.assertEqual((rec["consumer_unit_id"], rec["input_id"], rec["status"], rec["review_call_id"]),
                         (lem, iid, "VALIDATED", rc))
        self.assertTrue(rec["source_locator"] and rec["statement_sha256"].startswith("sha256:"))
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_cross_unit_input_check_is_rejected(self):
        lem, thm = self.lem, self.uid("thm:main")
        iid = self.new_input(lem)
        other = self.new_input(thm, statement="Chebyshev inequality")
        rc_other = self.input_review(thm, other)
        # the receipt of another input/unit cannot be attached here
        self.fail("input-check", "--input-id", iid, "--review-call", rc_other)
        # an input-review must be begun for the input's own consumer
        self.fail("review-begin", "--role", "input-review", "--unit-id", thm, "--input-id", iid)
        # a REJECTed or DECLARED review gives no receipt
        rc_no = self.input_review(lem, iid, accept=False)
        self.fail("input-check", "--input-id", iid, "--review-call", rc_no)
        rc_decl = self.input_review(lem, iid, declared=True)
        self.fail("input-check", "--input-id", iid, "--review-call", rc_decl)
        # the echoed statement hash must be the input statement's
        out = self.fail("review-begin", "--role", "input-review", "--unit-id", lem, expect=2)
        self.assertIn("input-id", json.dumps(out))

    def test_independently_checked_needs_independent_level(self):
        lem = self.lem
        iid = self.new_input(lem)
        rc = self.input_review(lem, iid, level="EXACT_STATEMENT")
        self.ok("input-check", "--input-id", iid, "--review-call", rc)
        self.fail("record", "--kind", "input-state", "--input", self.inbox("u.json", {
            "input_id": iid, "verification_status": "INDEPENDENTLY_CHECKED"}))
        iid2 = self.new_input(lem, statement="Hoeffding inequality")
        rc2 = self.input_review(lem, iid2, level="INDEPENDENT")
        out = self.ok("input-check", "--input-id", iid2, "--review-call", rc2)
        self.assertEqual(out["verification_status"], "INDEPENDENTLY_CHECKED")

    def test_receipted_input_does_not_cap_the_verdict_unchecked_one_does(self):
        lem = self.lem
        iid = self.new_input(lem)
        rc = self.input_review(lem, iid)
        self.ok("input-check", "--input-id", iid, "--review-call", rc)
        self.drive(lem, finalize=False)
        self.assertEqual(self.ok("finalize-result", "--unit-id", lem)["verdict"], "AUDIT_PASS")
        thm = self.uid("thm:main")
        self.new_input(thm, statement="Markov inequality")
        self.drive(thm, finalize=False)
        out = self.ok("finalize-result", "--unit-id", thm)
        self.assertEqual(out["verdict"], "AUDIT_PASS_CONDITIONAL")

    def test_pending_input_makes_result_unfinished(self):
        self.ok("record", "--kind", "input", "--input", self.inbox("ok.json", {
            "consumer_unit_id": self.lem, "used_at_step": "S1", "statement": "s", "load_bearing": True,
            "provenance": "PENDING_PREDECESSOR_CLAUSE", "verification_status": "PENDING"}))
        self.drive(self.lem, finalize=False)
        self.fail("finalize-result", "--unit-id", self.lem)           # UNFINISHED is not a pass
        self.assertEqual(self.state(self.lem), "UNFINISHED")


class IsolatedUnitTests(common.WS):
    TEX = ISO_TEX

    def test_axis_b_local_only_when_no_main_result_depends_on_it(self):
        self.init()
        self.ok("freeze")
        iso = self.uid("lem:iso")
        r = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(iso, "INVALID")))
        self.assertEqual((r["axis_b"], r["severity"]), ("LOCAL", "S1"))
        self.fail("record", "--kind", "issue", "--input", self.inbox("b.json", issue_sub(iso, "INVALID", "GLOBAL")),
                  expect=2)

    def test_no_main_results_means_unknown_global(self):
        self.paper.write_bytes(b"\\begin{lemma}\\label{l}\nx\n\\end{lemma}\n")
        self.init()
        self.ok("freeze")
        r = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.uid("l"), "COSMETIC")))
        self.assertEqual(r["axis_b"], "GLOBAL")


class LocalCheckTests(common.WS):
    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("g.json", {"unit_id": self.lem, "canonical": common.CANONICAL}))
        self.review("statement-gate", self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")

    def test_checked_requires_a_local_check(self):
        out = self.fail("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.assertIn("local check", out["error"])
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")

    def test_check_bound_to_current_statement_and_proof_hash(self):
        self.local_check(self.lem, expect=1, statement_sha256="sha256:" + "0" * 64)
        self.local_check(self.lem, expect=1, proof_sha256="sha256:" + "1" * 64)
        r = self.local_check(self.lem)
        self.assertEqual(r["statement_sha256"], self.statement(self.lem)["verbatim_sha256"])
        g = json.loads((self.ws / "audit/03_dependencies/graph.json").read_text())
        node = next(n for n in g["nodes"] if n["unit_id"] == self.lem)
        self.assertEqual(r["proof_sha256"], node["proof_sha256"])

    def test_empty_steps_unclosed_sketch_open_dropped_term_fail(self):
        for over in ({"steps": []}, {"sketch_class": "SKETCH_OPEN"},
                     {"dropped_term_ledger": [{"term": "o(1)", "disposition": "OPEN", "step_id": "S1"}]},
                     {"verification_status": "NOT_CHECKED"}, {"sketch_class": "NO_PROOF"}):
            self.local_check(self.lem, **over)
            self.fail("advance", "--unit-id", self.lem, "--to", "CHECKED")

    def test_gap_found_needs_a_recorded_issue(self):
        self.local_check(self.lem, status="GAP_FOUND", steps=[
            {"step_id": "S1", "claim": "c", "justification": "j", "status": "GAP"}])
        self.fail("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.ok("record", "--kind", "issue", "--input", self.inbox("i.json", issue_sub(self.lem, "COSMETIC")))
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")

    def test_unlisted_input_forces_a_new_check(self):
        self.local_check(self.lem)
        self.ok("record", "--kind", "input", "--input", self.inbox("in.json", {
            "consumer_unit_id": self.lem, "used_at_step": "S1", "statement": "s", "load_bearing": True,
            "provenance": "PAPER_ASSERTED_UNPROVED", "verification_status": "NOT_CHECKED"}))
        out = self.fail("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.assertIn("does not list", json.dumps(out))
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")

    def test_finalize_reverifies_the_check(self):
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.review("unit-review", self.lem)
        self.new_input(self.lem)                       # recorded after the check: the check does not list it
        out = self.fail("finalize-result", "--unit-id", self.lem)
        self.assertIn("local proof check", out["error"])

    def test_hand_edited_check_blocks_the_next_mutation(self):
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.review("unit-review", self.lem)
        p = self.ws / "audit/04_local_checks" / self.lem / "check.json"
        d = json.loads(p.read_text())
        d["statement_sha256"] = "sha256:" + "2" * 64
        p.write_text(json.dumps(d), encoding="utf-8")
        code, out = self.run_cli("finalize-result", "--unit-id", self.lem)
        self.assertEqual(code, 3, out)

    def test_dropped_term_ledger_step_must_exist(self):
        out = self.local_check(self.lem, expect=2, dropped_term_ledger=[
            {"term": "R_n", "disposition": "BOUNDED", "step_id": "S99"}])
        self.assertIn("S99", json.dumps(out))
        self.local_check(self.lem, dropped_term_ledger=[{"term": "R_n", "disposition": "BOUNDED", "step_id": "S1"}])

    def test_conditional_check_caps_the_verdict(self):
        self.local_check(self.lem, status="CONDITIONALLY_VERIFIED")
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.review("unit-review", self.lem)
        out = self.ok("finalize-result", "--unit-id", self.lem)
        self.assertEqual(out["verdict"], "AUDIT_PASS_CONDITIONAL")
        self.assertIn("local_check_conditional", out["reasons"])

    def test_check_only_recordable_while_checking(self):
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.local_check(self.lem, expect=1)


class ReviewTests(common.WS):
    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        cap = self.inbox("g.json", {"unit_id": self.lem, "canonical": common.CANONICAL})
        self.ok("record", "--kind", "statement-gate", "--input", cap)

    def to_checked(self):
        self.review("statement-gate", self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")

    # -- prompt lint -----------------------------------------------------------
    def test_prompt_lint_phrases(self):
        bad = self.scratch / "p.txt"
        bad.write_text("Task: review.\nClaude claims that the bound is wrong. Another reviewer marked this as fatal.\n"
                       "- File: C:\\x\\y.json\n")
        code, out = self.run_cli("lint-prompt", "--file", str(bad), workspace=False)
        self.assertEqual(code, 1)
        phrases = {v["phrase"] for v in out["violations"] if v["code"] == "forbidden_phrase"}
        self.assertTrue({"claude claims", "another reviewer", "marked this as"} <= phrases)
        good = self.scratch / "g.txt"
        good.write_text("Task: review.\n- File: C:\\x\\y.json\n")
        self.assertEqual(self.run_cli("lint-prompt", "--file", str(good), workspace=False)[0], 0)
        rel = self.scratch / "r.txt"
        rel.write_text("- File: relative/path.json\n")
        self.assertEqual(self.run_cli("lint-prompt", "--file", str(rel), workspace=False)[0], 1)
        self.assertEqual(reviews.lint_prompt_text("fix summary: done")[0]["phrase"], "fix summary")

    def test_prompt_lint_bypass_strings_rejected(self):
        bypasses = [
            "Claude    claims the theorem is false",
            "Claude\u200b claims the theorem is false",
            "C\u200dlaude  \u00a0 claims",
            "\uff23\uff4c\uff41\uff55\uff44\uff45 claims it",                 # fullwidth
            "Claude\nclaims the lemma holds",
            "Claude claims the theorem is false",
            "Claude found that step 3 fails",
            "Claude flagged a gap",
            "the lemma is false",
            "known fatal gap I-0001",
            "a fatal flaw was reported",
            "see issue I-0007 for the problem",
            "The executor found an error",
            "Cl\u0430ude says it is wrong",                                    # cyrillic a
            "A previous reviewer disagreed",
            "this is an S1 issue",
            "ALREADY   VERIFIED",
        ]
        for text in bypasses:
            self.assertTrue(reviews.lint_prompt_text(text), "lint missed: %r" % text)
        for ok in ("Check the proof of Lemma 2 for quantifier order.", "Read the files and report each step."):
            self.assertEqual([v for v in reviews.lint_prompt_text(ok) if v["code"] != "relative_path"], [], ok)
        f = self.scratch / "bp.txt"
        f.write_text("- File: C:\\x\\y.json\nClaude\u200b  claims it\n", encoding="utf-8")
        self.assertEqual(self.run_cli("lint-prompt", "--file", str(f), workspace=False)[0], 1)

    def test_rendered_prompt_is_path_only_and_hash_recorded(self):
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        prompt = Path(r["prompt_path"]).read_text(encoding="utf-8")
        self.assertEqual(reviews.lint_prompt_text(prompt), [])
        self.assertIn(str(self.ws), prompt)
        self.assertNotIn("(x+1)^2", prompt)                    # no inline statement content
        c = self.calls()[r["call_id"]]
        self.assertEqual((c["state"], c["thread_id"], c["model"], c["reasoning"]),
                         ("PENDING", None, "gpt-6.3-astra", "medium"))
        self.assertTrue(c["template_sha256"].startswith("sha256:") and c["prompt_sha256"].startswith("sha256:"))
        self.assertEqual(r["mcp"]["config"], {"model_reasoning_effort": "medium"})

    # -- mandatory paths ---------------------------------------------------------
    def test_paths_cannot_replace_mandatory_inputs_or_leave_workspace(self):
        st = str(self.ws / "audit/01_index/statements" / (self.lem + ".json"))
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem, "--paths", str(self.paper))
        c = self.calls()[r["call_id"]]
        self.assertIn(os.path.normcase(os.path.realpath(st)), {os.path.normcase(p) for p in c["input_paths"]})
        self.assertIn(os.path.normcase(os.path.realpath(self.paper)), {os.path.normcase(p) for p in c["input_paths"]})
        self.assertEqual(len(c["mandatory_paths"]), 2)
        self.ok("review-timeout", "--call-id", r["call_id"])
        outside = self.scratch / "elsewhere.tex"
        outside.write_text("x")
        out = self.fail("review-begin", "--role", "statement-gate", "--unit-id", self.lem, "--supersedes",
                        r["call_id"], "--paths", str(outside))
        self.assertIn("outside", out["error"])
        inside_other = self.ws / "notes.txt"
        inside_other.write_text("hints")
        out = self.fail("review-begin", "--role", "statement-gate", "--unit-id", self.lem, "--supersedes",
                        r["call_id"], "--paths", str(inside_other))
        self.assertIn("allowlist", out["error"])

    def test_mandatory_paths_are_present_for_every_role(self):
        from proofaudit.reviews import mandatory_paths
        from proofaudit.store import Workspace
        w = Workspace(str(self.ws))
        for role in ("statement-gate", "unit-review"):
            names = {p.name for p in mandatory_paths(w, role, self.lem)}
            self.assertIn(self.lem + ".json", names)
            self.assertIn("paper.tex", names)
        self.assertIn("FINAL_REPORT.candidate.md", {p.name for p in mandatory_paths(w, "report-factcheck")})
        self.assertIn("REPORT_CLAIMS.json", {p.name for p in mandatory_paths(w, "report-factcheck")})

    def test_forbidden_review_paths_rejected(self):
        issues = self.ws / "audit/06_reports/issues.json"
        self.to_checked()
        self.fail("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--paths", str(issues))
        lc = self.ws / "audit/04_local_checks" / self.lem / "check.json"
        self.fail("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--paths", str(lc))

    # -- receipts ------------------------------------------------------------------
    def test_receipt_flag_is_required_and_has_no_defaults(self):
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "t1")
        resp = self.response_for(r["call_id"])
        self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, expect=2)
        self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, "--model", "gpt-6.3-astra",
                  "--reasoning", "medium", expect=2)

    def test_complete_requires_bind(self):
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        resp = self.response_for(r["call_id"])
        rcp, trace = self.receipt_for(r["call_id"], resp, "t")
        out = self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp)
        self.assertIn("review-bind", out["error"])

    def test_fake_thread_and_local_accept_do_not_count(self):
        # a receipt for another thread (the executor invented a thread id) is rejected and blocks
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "made-up-thread")
        resp = self.response_for(r["call_id"])
        rcp, trace = self.receipt_for(r["call_id"], resp, "another-thread")
        out = self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                        "--trace", trace)
        self.assertEqual(out["error_code"], "RECEIPT_INVALID")
        c = self.calls()[r["call_id"]]
        self.assertEqual((c["state"], c["error_code"]), ("ERROR", "RECEIPT_INVALID"))
        self.assertEqual(self.state(self.lem), "GATE_PENDING")

    def test_declared_receipt_is_provisional_and_capped(self):
        cid = self.review("statement-gate", self.lem, declared=True)
        c = self.calls()[cid]
        self.assertEqual((c["trace_status"], c["acceptance_status"]), ("DECLARED", "provisional"))
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        self.review("unit-review", self.lem, declared=True)
        fin = self.ok("finalize-result", "--unit-id", self.lem)           # draft run: allowed, but capped
        self.assertEqual(fin["verdict"], "AUDIT_PASS_CONDITIONAL")
        self.assertIn("statement_gate_not_trace_bound", fin["reasons"])
        self.assertIn("no_accepted_cross_model_review", fin["reasons"])

    def test_missing_model_or_effort_in_receipt_fails(self):
        for field_, value, code in (("model", None, "RECEIPT_INVALID"), ("reasoning", None, "RECEIPT_INVALID"),
                                    ("reasoning", "high", "CONFIG_MISMATCH"), ("model", "gpt-5.5", "CONFIG_MISMATCH"),
                                    ("provider", "local", "CONFIG_MISMATCH")):
            call = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem,
                           *(["--supersedes", self._last] if getattr(self, "_last", None) else []))
            self._last = call["call_id"]
            self.ok("review-bind", "--call-id", call["call_id"], "--thread-id", "th-%s-%s" % (field_, value))
            resp = self.response_for(call["call_id"])
            rcp, trace = self.receipt_for(call["call_id"], resp, "th-%s-%s" % (field_, value), **{field_: value})
            out = self.fail("review-complete", "--call-id", call["call_id"], "--response", resp, "--receipt", rcp,
                            "--trace", trace)
            self.assertEqual(out["error_code"], code, (field_, value))
            self.assertEqual(self.calls()[call["call_id"]]["acceptance_status"], "rejected")
        self.assertNotIn(self.state(self.lem), ("GATE_PASSED",))

    def test_receipt_hashes_must_match_prompt_and_response(self):
        for over in ({"prompt_sha256": "sha256:" + "a" * 64}, {"response_sha256": "sha256:" + "b" * 64}):
            call = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem,
                           *(["--supersedes", self._last] if getattr(self, "_last", None) else []))
            self._last = call["call_id"]
            th = "th-" + call["call_id"]
            self.ok("review-bind", "--call-id", call["call_id"], "--thread-id", th)
            resp = self.response_for(call["call_id"])
            rcp, trace = self.receipt_for(call["call_id"], resp, th, **over)
            out = self.fail("review-complete", "--call-id", call["call_id"], "--response", resp, "--receipt", rcp,
                            "--trace", trace)
            self.assertEqual(out["error_code"], "RECEIPT_INVALID")

    def test_trace_must_match_hash_and_mention_the_call(self):
        call = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", call["call_id"], "--thread-id", "tt")
        resp = self.response_for(call["call_id"])
        rcp, trace = self.receipt_for(call["call_id"], resp, "tt")
        Path(trace).write_text("forged trace", encoding="utf-8")
        out = self.fail("review-complete", "--call-id", call["call_id"], "--response", resp, "--receipt", rcp,
                        "--trace", trace)
        self.assertEqual(out["error_code"], "RECEIPT_INVALID")

    def test_replayed_receipt_or_response_rejected(self):
        a = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", a["call_id"], "--thread-id", "ta")
        resp = self.response_for(a["call_id"])
        rcp, trace = self.receipt_for(a["call_id"], resp, "ta")
        self.ok("review-complete", "--call-id", a["call_id"], "--response", resp, "--receipt", rcp, "--trace", trace)
        used = self.calls()[a["call_id"]]["receipt"]
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        b = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", b["call_id"], "--thread-id", "tb")
        resp_b = self.response_for(b["call_id"])
        rcp_b, _ = self.receipt_for(b["call_id"], resp_b, "tb", declared=True, tool_call_id=used["tool_call_id"])
        out = self.fail("review-complete", "--call-id", b["call_id"], "--response", resp_b, "--receipt", rcp_b)
        self.assertEqual(out["error_code"], "RECEIPT_INVALID")
        self.assertIn("replay", out["error"])

    # -- response schema --------------------------------------------------------------
    def malformed(self, mutate, role="statement-gate"):
        call = self.ok("review-begin", "--role", role, "--unit-id", self.lem,
                       *(["--supersedes", self._last] if getattr(self, "_last", None) else []))
        self._last = call["call_id"]
        th = "th-" + call["call_id"]
        self.ok("review-bind", "--call-id", call["call_id"], "--thread-id", th)
        resp = Path(self.response_for(call["call_id"]))
        body = json.loads(resp.read_text())
        mutate(body, self.calls()[call["call_id"]])
        resp.write_text(json.dumps(body), encoding="utf-8")
        rcp, trace = self.receipt_for(call["call_id"], str(resp), th)
        out = self.fail("review-complete", "--call-id", call["call_id"], "--response", str(resp), "--receipt", rcp,
                        "--trace", trace)
        self.assertEqual(out["error_code"], "MALFORMED_RESPONSE", out)
        return out

    def test_response_schema_includes_coverage(self):
        self.malformed(lambda b, c: b.pop("coverage"))
        self.malformed(lambda b, c: b.update(coverage="all files"))
        self.malformed(lambda b, c: b["coverage"].update(files_read=b["coverage"]["files_read"][:1]))
        self.malformed(lambda b, c: b["coverage"].update(steps_reviewed=""))
        self.malformed(lambda b, c: b.update(verdict="ACCEPT", findings=[self.finding()]))
        self.malformed(lambda b, c: b.update(verdict="FINDINGS", findings=[]))
        self.malformed(lambda b, c: b.update(verdict="REJECT", findings=[{"description": "x"}]))
        self.malformed(lambda b, c: b.update(severity="S0"))
        self.malformed(lambda b, c: b.update(verdict="MAYBE"))

    def test_malformed_response_is_error(self):
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "t1")
        bad = self.scratch / "bad.txt"
        bad.write_text("looks fine to me")
        rcp, trace = self.receipt_for(r["call_id"], str(bad), "t1")
        out = self.fail("review-complete", "--call-id", r["call_id"], "--response", str(bad), "--receipt", rcp,
                        "--trace", trace)
        self.assertIn("malformed", out["error"])

    # -- lifecycle ---------------------------------------------------------------------
    def test_pending_bind_timeout_blocks_finalize(self):
        self.to_checked()
        r = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem)
        cid = r["call_id"]
        self.assertEqual(self.state(self.lem), "REVIEW_PENDING")
        self.fail("finalize-result", "--unit-id", self.lem)                           # PENDING blocks
        b = self.ok("review-bind", "--call-id", cid, "--thread-id", "t-timeout")
        self.assertEqual(b["thread_id"], "t-timeout")
        t = self.ok("review-timeout", "--call-id", cid, "--reason", "1800s idle abort")
        self.assertTrue(t["blocks_finalize"])
        self.assertEqual(t["error_code"], "TIMEOUT")
        self.assertEqual(self.state(self.lem), "REVIEW_TIMEOUT")
        out = self.fail("finalize-result", "--unit-id", self.lem)                     # TIMEOUT blocks
        self.assertIn(cid, json.dumps(out))
        self.fail("finalize-audit")
        self.fail("resume", expect=5)
        # no blind retry: a second begin without --supersedes is refused
        self.fail("review-begin", "--role", "unit-review", "--unit-id", self.lem)
        r2 = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--supersedes", cid)
        self.ok("review-bind", "--call-id", r2["call_id"], "--thread-id", "t-retry")
        self.complete(r2["call_id"], "t-retry")
        fin = self.ok("finalize-result", "--unit-id", self.lem)
        self.assertEqual(fin["verdict"], "AUDIT_PASS")

    def test_typed_error_codes_block_finalize(self):
        self.to_checked()
        prev = None
        for code in ("QUOTA_WAIT", "ORPHANED_PENDING", "REVIEW_UNAVAILABLE", "NOT_RUN", "UNKNOWN"):
            args = ["review-begin", "--role", "unit-review", "--unit-id", self.lem] + (
                ["--supersedes", prev] if prev else [])
            r = self.ok(*args)
            prev = r["call_id"]
            if code == "QUOTA_WAIT":
                out = self.ok("review-timeout", "--call-id", prev, "--error-code", "QUOTA_WAIT", "--reason", "429")
                self.assertEqual((out["state"], out["error_code"]), ("TIMEOUT", "QUOTA_WAIT"))
            else:
                out = self.ok("review-fail", "--call-id", prev, "--error-code", code, "--reason", "demo")
                self.assertEqual((out["state"], out["error_code"], out["blocks_finalize"]), ("ERROR", code, True))
            c = self.calls()[prev]
            self.assertEqual(c["error_code"], code)
            self.fail("finalize-result", "--unit-id", self.lem)
            self.fail("finalize-audit")
            self.fail("resume", expect=5)
        self.fail("review-fail", "--call-id", prev, "--error-code", "NOT_RUN")        # not PENDING any more
        self.fail("review-fail", "--call-id", prev, "--error-code", "BOGUS", expect=2)
        self.fail("review-timeout", "--call-id", prev, "--error-code", "NOT_RUN", expect=2)

    def test_wrong_reviewer_config_is_error_and_blocks(self):
        self.to_checked()
        r = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "t1")
        resp = self.response_for(r["call_id"])
        rcp, trace = self.receipt_for(r["call_id"], resp, "t1", reasoning="high")
        out = self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                        "--trace", trace)
        self.assertEqual(out["error_code"], "CONFIG_MISMATCH")
        c = self.calls()[r["call_id"]]
        self.assertEqual(c["state"], "ERROR")
        self.assertNotEqual(c["acceptance_status"], "accepted")
        self.fail("finalize-result", "--unit-id", self.lem)

    def test_thread_reuse_rejected(self):
        a = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", a["call_id"], "--thread-id", "same")
        self.complete(a["call_id"], "same")
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        b = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem)
        self.fail("review-bind", "--call-id", b["call_id"], "--thread-id", "same")

    def test_review_begin_has_no_parent_call_option(self):
        out = self.fail("review-begin", "--role", "statement-gate", "--unit-id", self.lem, "--parent-call", "RV-0001",
                        expect=2)

    def test_gate_reject_goes_back_and_cannot_check(self):
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "tg")
        self.complete(r["call_id"], "tg", "REJECT", [self.finding("domain wrong")])
        self.assertEqual(self.state(self.lem), "GATE_REJECTED")
        self.fail("advance", "--unit-id", self.lem, "--to", "CHECKING")

    def test_review_reply_stays_in_the_reviewers_thread(self):
        self.to_checked()
        cid = self.review("unit-review", self.lem, "FINDINGS", thread="t-parent",
                          findings=[self.finding("first"), self.finding("second")])
        self.fail("review-reply", "--parent-call", cid, "--finding-id", cid + "#3")
        self.fail("review-reply", "--parent-call", cid, "--finding-id", "RV-0099#1", expect=2)
        rep = self.ok("review-reply", "--parent-call", cid, "--finding-id", cid + "#2")
        self.assertEqual(rep["thread_id"], "t-parent")
        self.assertEqual(rep["mcp"]["tool"], "mcp__codex__codex-reply")
        prompt = Path(rep["prompt_path"]).read_text(encoding="utf-8")
        self.assertIn(cid + "#2", prompt)
        self.assertEqual(reviews.lint_prompt_text(prompt), [])
        self.fail("review-bind", "--call-id", rep["call_id"], "--thread-id", "another-thread")
        self.ok("review-bind", "--call-id", rep["call_id"], "--thread-id", "t-parent")
        self.assertEqual(self.state(self.lem), "REVIEWED")
        out = self.complete(rep["call_id"], "t-parent", "FINDINGS", [self.finding("second, restated")])
        self.assertEqual(self.state(self.lem), "REVIEWED")                      # a reply never moves the unit
        self.assertEqual(self.calls()[rep["call_id"]]["kind"], "reply")
        # the parent's two findings AND the reply's NEW finding are disposition obligations
        und = self.fail("finalize-result", "--unit-id", self.lem)
        self.assertEqual(sorted(und["undisposed"]), [cid + "#1", cid + "#2", rep["call_id"] + "#1"])

    def test_every_finding_needs_a_disposition(self):
        self.to_checked()
        cid = self.review("unit-review", self.lem, "FINDINGS", findings=[self.finding("one"), self.finding("two")])
        out = self.fail("finalize-result", "--unit-id", self.lem)
        self.assertEqual(sorted(out["undisposed"]), [cid + "#1", cid + "#2"])
        # an issue that only names the call (old style) covers nothing
        self.ok("record", "--kind", "issue", "--input", self.inbox("old.json", issue_sub(
            self.lem, "COSMETIC", review_call_ids=[cid])))
        self.fail("finalize-result", "--unit-id", self.lem)
        self.ok("record", "--kind", "issue", "--input", self.inbox("i1.json", issue_sub(
            self.lem, "COSMETIC", finding_refs=[cid + "#1"])))
        out = self.fail("finalize-result", "--unit-id", self.lem)
        self.assertEqual(out["undisposed"], [cid + "#2"])
        # second finding: dismissed as a checker misread
        iid = self.ok("record", "--kind", "issue", "--input", self.inbox("i2.json", issue_sub(
            self.lem, "COSMETIC", finding_refs=[cid + "#2"])))["issue_id"]
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("d.json", {
            "issue_id": iid, "state": "DISMISSED", "disposition": "CHECKER_MISREAD"}))
        fin = self.ok("finalize-result", "--unit-id", self.lem)
        self.assertEqual(fin["verdict"], "AUDIT_PASS")        # S3 issues only: pass, global verdict is WARN
        self.fail("record", "--kind", "issue", "--input", self.inbox("bad.json", issue_sub(
            self.lem, "COSMETIC", finding_refs=["RV-0099#1"])))

    def test_input_change_during_review_is_stale(self):
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "tg")
        self.paper.write_bytes(self.paper.read_bytes() + b"% edited while the reviewer was reading\n")
        resp = self.response_for(r["call_id"])
        rcp, trace = self.receipt_for(r["call_id"], resp, "tg")
        code, out = self.run_cli("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                                 "--trace", trace)
        self.assertEqual(code, 3)
        self.assertEqual(self.calls()[r["call_id"]]["error_code"], "INPUT_CHANGED")


class IssueLifecycleTests(common.WS):
    TEX = common.ERROR_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input", self.inbox("a.json", issue_sub(self.lem)))["issue_id"]
        self.validated_evidence(self.lem, self.iid)
        self.confirm(self.iid)                                                 # CONFIRMED S0

    def state_of(self, iid):
        issues = json.loads((self.ws / "audit/06_reports/issues.json").read_text())["issues"]
        return next(i for i in issues if i["issue_id"] == iid)["state"]

    def user_receipt(self, iid, action="WAIVE", **over):
        from proofaudit.codec import sha256_text
        issues = json.loads((self.ws / "audit/06_reports/issues.json").read_text())["issues"]
        summary = next(i for i in issues if i["issue_id"] == iid)["summary"]
        d = {"kind": "USER_WAIVER", "action": action, "issue_id": iid, "issue_summary_sha256": sha256_text(summary),
             "signed_by": "user", "reason": "accepted risk", "signed_at": "2026-10-29T00:00:00Z",
             "attestation": "I, the user, personally authorize this action."}
        d.update(over)
        p = self.scratch / ("user_%s_%s.json" % (iid, action))
        p.write_text(json.dumps(d), encoding="utf-8")
        return str(p)

    def test_confirmed_s0_cannot_be_closed_directly(self):
        self.fail("record", "--kind", "issue-state", "--input",
                  self.inbox("f.json", {"issue_id": self.iid, "state": "FIXED"}), expect=2)       # FIXED is gone
        for new, extra in (("WAIVED", {"disposition": "ACCEPTED_BY_AUTHOR"}), ("WAIVED", {"disposition": "WONT_FIX"}),
                           ("DISMISSED", {"disposition": "CHECKER_MISREAD"}),
                           ("CLOSED", {"disposition": "REPAIRED"}), ("CANDIDATE", {})):
            self.fail("record", "--kind", "issue-state", "--input",
                      self.inbox("x.json", dict({"issue_id": self.iid, "state": new}, **extra)))
            self.assertEqual(self.state_of(self.iid), "CONFIRMED")

    def test_fixed_pending_reaudit_blocks(self):
        self.ok("record", "--kind", "issue-state", "--input",
                self.inbox("f.json", {"issue_id": self.iid, "state": "FIXED_PENDING_REAUDIT"}))
        self.drive(self.lem, finalize=False)
        out = self.fail("finalize-result", "--unit-id", self.lem)           # UNFINISHED
        self.assertEqual(self.state(self.lem), "UNFINISHED")
        self.fail("record", "--kind", "issue-state", "--input",
                  self.inbox("c.json", {"issue_id": self.iid, "state": "CLOSED"}))
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", "RV-0001", "--diff-id", "D-0001")
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", "RV-0001", "--diff",
                  str(self.ws / "audit" / "x.json"), expect=2)             # the old file option is gone

    def test_ordinary_s0_waiver_refused_receipt_waiver_works(self):
        self.fail("record", "--kind", "issue-state", "--input", self.inbox("w.json", {
            "issue_id": self.iid, "state": "WAIVED", "disposition": "WONT_FIX"}))
        self.fail("issue-waive", "--issue-id", self.iid, "--user-receipt", self.user_receipt(
            self.iid, attestation="I agree."), expect=2)
        self.fail("issue-waive", "--issue-id", self.iid, "--user-receipt", self.user_receipt(self.iid, "DISMISS"))
        self.fail("issue-waive", "--issue-id", self.iid, "--user-receipt", self.user_receipt(
            self.iid, issue_summary_sha256="sha256:" + "0" * 64))
        inbox_copy = self.ws / "audit" / "inbox" / "r.json"
        inbox_copy.parent.mkdir(parents=True, exist_ok=True)
        inbox_copy.write_text(Path(self.user_receipt(self.iid)).read_text(), encoding="utf-8")
        self.fail("issue-waive", "--issue-id", self.iid, "--user-receipt", str(inbox_copy))     # LLM zone
        out = self.ok("issue-waive", "--issue-id", self.iid, "--user-receipt", self.user_receipt(self.iid))
        self.assertEqual(self.state_of(self.iid), "WAIVED")
        self.assertTrue(out["user_receipt_sha256"].startswith("sha256:"))

    def test_dismissing_a_high_severity_candidate_needs_second_reviewer_or_user(self):
        iid2 = self.ok("record", "--kind", "issue", "--input", self.inbox("b.json", issue_sub(self.lem)))["issue_id"]
        sub = {"issue_id": iid2, "state": "DISMISSED", "disposition": "CHECKER_MISREAD"}
        self.fail("record", "--kind", "issue-state", "--input", self.inbox("d1.json", sub))
        self.ok("record", "--kind", "issue-state", "--input", self.inbox("d2.json", dict(
            sub, user_receipt=self.user_receipt(iid2, "DISMISS"))))
        self.assertEqual(self.state_of(iid2), "DISMISSED")

    def repaired(self):
        """snapshot -> FIXED_PENDING_REAUDIT -> edit paper -> refreeze; returns (snapshot id, unit)."""
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.ok("record", "--kind", "issue-state", "--input",
                self.inbox("f.json", {"issue_id": self.iid, "state": "FIXED_PENDING_REAUDIT"}))
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        return snap, self.uid("lem:id")

    def test_repair_close_needs_authority_diff_and_reaudit_receipt(self):
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.ok("record", "--kind", "issue-state", "--input",
                self.inbox("f.json", {"issue_id": self.iid, "state": "FIXED_PENDING_REAUDIT"}))
        # an unchanged workspace gives an empty diff record -> cannot close
        empty = self.ok("diff-record", "--from", snap)
        self.assertTrue(empty["empty"])
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", "RV-0001", "--diff-id", empty["diff_id"])
        # the baseline must be a recorded snapshot id, never 'current' or a path
        self.fail("diff-record", "--from", "current", expect=2)
        # repair the paper: statement changes, refreeze, full re-audit cycle
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        self.ok("freeze", "--new-revision")
        d0 = self.ok("diff-record", "--from", snap)
        self.assertFalse(d0["empty"])
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", "RV-0001", "--diff-id", d0["diff_id"])
        unit = self.uid("lem:id")
        cid = self.drive(unit, finalize=False)                    # fresh trace-bound ACCEPT begun after the fix
        self.assertEqual(self.state(unit), "REVIEWED")
        # the diff is recorded LAST (the statement gate recorded a canonical object since d0): d0 no longer
        # reproduces from the snapshot, the new one does
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d0["diff_id"])
        d = self.ok("diff-record", "--from", snap)
        self.assertEqual(d["from_snapshot_id"], snap)
        self.assertTrue(d["to_source_set_sha256"].startswith("sha256:") and d["generated_event_seq"] > 0)
        self.assertEqual(self.calls()[cid]["source_set_sha256"], d["to_source_set_sha256"])
        out = self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])
        self.assertEqual(out["state"], "CLOSED")
        self.assertEqual(out["closed_by"]["to_source_set_sha256"], d["to_source_set_sha256"])
        self.assertEqual(self.state_of(self.iid), "CLOSED")
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])

    def test_self_recomputed_diff_hash_is_not_an_authority(self):
        snap, unit = self.repaired()
        cid = self.drive(unit, finalize=False)
        d = self.ok("diff-record", "--from", snap)
        # forge: edit the record (empty -> true... or any field) and recompute its own hash
        from proofaudit.codec import canonical_sha256, dumps_human
        path = self.ws / "audit/state/diffs" / (d["diff_id"] + ".json")
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["to_source_set_sha256"] = "sha256:" + "a" * 64
        doc.pop("diff_sha256")
        doc["diff_sha256"] = canonical_sha256(doc)
        path.write_text(dumps_human(doc), encoding="utf-8")
        code, out = self.run_cli("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])
        self.assertIn(code, (1, 3), out)                       # preflight (3) or authority check (1): never CLOSED
        self.assertEqual(self.state_of(self.iid), "FIXED_PENDING_REAUDIT")
        # a diff file the CLI never recorded (hand-made, self-hash valid) is refused too
        fake = dict(json.loads(json.dumps(doc)), diff_id="D-0099")
        fake.pop("diff_sha256")
        fake["diff_sha256"] = canonical_sha256(fake)
        (self.ws / "audit/state/diffs" / "D-0099.json").write_text(dumps_human(fake), encoding="utf-8")
        code, out = self.run_cli("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", "D-0099")
        self.assertIn(code, (1, 3), out)
        self.assertEqual(self.state_of(self.iid), "FIXED_PENDING_REAUDIT")

    def test_stale_diff_after_further_edit_is_refused(self):
        snap, unit = self.repaired()
        d = self.ok("diff-record", "--from", snap)
        self.paper.write_bytes(self.paper.read_bytes() + b"% another edit\n")
        self.ok("freeze", "--new-revision")
        cid = self.drive(self.uid("lem:id"), finalize=False)
        out = self.fail("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])
        self.assertIn("stale diff", out["error"])
        d2 = self.ok("diff-record", "--from", snap)
        self.assertNotEqual(d2["to_source_set_sha256"], d["to_source_set_sha256"])

    def test_closing_review_must_bind_the_diff_target(self):
        snap, unit = self.repaired()
        cid = self.drive(unit, finalize=False)                 # reviewed on source set A
        self.paper.write_bytes(self.paper.read_bytes() + b"% later edit\n")
        self.ok("freeze", "--new-revision")
        d = self.ok("diff-record", "--from", snap)             # diff targets source set B
        self.assertNotEqual(self.calls()[cid]["source_set_sha256"], d["to_source_set_sha256"])
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])

    def test_cosmetic_remarks_do_not_block_the_closing_review(self):
        """An ACCEPT that lists only COSMETIC remarks is still an ACCEPT: it closes the repaired issue; the remark
        itself must still be disposed before the unit finalizes."""
        snap, unit = self.repaired()
        cid = self.drive(unit, finalize=False, findings=[self.finding("typesetting of the display", "COSMETIC")])
        self.assertEqual(self.calls()[cid]["reviewer_verdict"], "ACCEPT")
        self.assertEqual(self.calls()[cid]["finding_count"], 1)
        d = self.ok("diff-record", "--from", snap)
        out = self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])
        self.assertEqual(out["state"], "CLOSED")
        self.fail("finalize-result", "--unit-id", unit)                      # the cosmetic remark has no disposition
        self.assertEqual(self.state(unit), "REVIEWED")
        self.ok("record", "--kind", "issue", "--input", self.inbox("cos.json", issue_sub(
            unit, "COSMETIC", category="NOTATION", finding_refs=[cid + "#1"])))
        self.assertEqual(self.ok("finalize-result", "--unit-id", unit)["verdict"], "AUDIT_PASS")

    def test_edit_after_the_closing_review_needs_only_a_fresh_review(self):
        """An edit after the closing review breaks its source-set binding. The REVIEWED unit (not invalidated by an
        unrelated edit) takes a fresh unit-review directly, without CHECKING / local check / CHECKED again."""
        snap, unit = self.repaired()
        old = self.drive(unit, finalize=False)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"\\begin{document}",
                                                               b"\\begin{document}\n% a note to the author\n"))
        self.ok("freeze", "--new-revision")
        self.assertEqual(self.state(unit), "REVIEWED")
        d = self.ok("diff-record", "--from", snap)
        self.fail("issue-close", "--issue-id", self.iid, "--review-call", old, "--diff-id", d["diff_id"])
        new = self.review("unit-review", unit)
        self.assertEqual(self.state(unit), "REVIEWED")
        out = self.ok("issue-close", "--issue-id", self.iid, "--review-call", new, "--diff-id", d["diff_id"])
        self.assertEqual(out["state"], "CLOSED")
        self.assertEqual(self.ok("finalize-result", "--unit-id", unit)["verdict"], "AUDIT_PASS")

    def test_reviewed_unit_without_a_pending_repair_still_needs_checked(self):
        """The shortcut exists only while a repair of the unit awaits its closing review."""
        snap, unit = self.repaired()
        cid = self.drive(unit, finalize=False)
        d = self.ok("diff-record", "--from", snap)
        self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", d["diff_id"])
        out = self.fail("review-begin", "--role", "unit-review", "--unit-id", unit)
        self.assertIn("FIXED_PENDING_REAUDIT", out["error"])

    def test_fresh_review_resets_the_earlier_review_until_it_returns(self):
        """While the fresh review is pending the unit is REVIEW_PENDING and the earlier review no longer counts."""
        _, unit = self.repaired()
        self.drive(unit, finalize=False)
        r = self.ok("review-begin", "--role", "unit-review", "--unit-id", unit)
        self.assertEqual(self.state(unit), "REVIEW_PENDING")
        self.assertFalse(self.units()[unit]["reviewed"])
        self.fail("finalize-result", "--unit-id", unit)
        self.ok("review-timeout", "--call-id", r["call_id"])
        self.assertEqual(self.state(unit), "REVIEW_TIMEOUT")


class ConvergenceFindingTests(common.WS):
    """Reviews tied to no unit (convergence, report-factcheck) and ACCEPT verdicts that carry COSMETIC remarks."""

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem, self.thm = self.uid("lem:id"), self.uid("thm:main")

    def convergence_call(self, findings):
        # a convergence review is bound to a diff of a repair round (diff-record from a pre-repair snapshot)
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.paper.write_bytes(self.paper.read_bytes().replace(b"Expand the square.",
                                                               b"Expand the square and collect terms."))
        self.ok("freeze", "--new-revision")
        did = self.ok("diff-record", "--from", snap)["diff_id"]
        r = self.ok("review-begin", "--role", "convergence", "--diff-id", did)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "th-" + r["call_id"])
        out = self.complete(r["call_id"], "th-" + r["call_id"], "FINDINGS", findings,
                            extra={"convergence_check": {"diff_id": did, "entries": []}})
        return r["call_id"], out

    def test_unit_less_review_can_be_cited_by_any_unit(self):
        cid, _ = self.convergence_call([self.finding("lemma weakened, theorem not propagated")])
        self.assertIsNone(self.calls()[cid]["unit_id"])
        for unit in (self.lem, self.thm):
            out = self.ok("record", "--kind", "issue", "--input", self.inbox("c-%s.json" % unit, issue_sub(
                unit, finding_refs=[cid + "#1"])))
            issues = json.loads((self.ws / "audit/06_reports/issues.json").read_text())["issues"]
            rec = next(i for i in issues if i["issue_id"] == out["issue_id"])
            self.assertEqual(rec["finding_refs"], [cid + "#1"])
            self.assertIn(cid, rec["review_call_ids"])
        self.fail("record", "--kind", "issue", "--input", self.inbox("c-bad.json", issue_sub(
            self.thm, finding_refs=[cid + "#2"])))                         # the call returned one finding only

    def test_unit_bound_review_still_binds_its_unit(self):
        cid = self.drive(self.lem, "FINDINGS", finalize=False)
        out = self.fail("record", "--kind", "issue", "--input", self.inbox("x.json", issue_sub(
            self.thm, finding_refs=[cid + "#1"])))
        self.assertIn("does not name a RETURNED review", out["error"])
        self.ok("record", "--kind", "issue", "--input", self.inbox("y.json", issue_sub(
            self.lem, finding_refs=[cid + "#1"])))

    def test_unit_less_review_hint_says_findings_are_not_gated(self):
        _, conv = self.convergence_call([self.finding()])
        self.assertIn("not part of the finalize disposition gate", conv["next"])
        self.assertIn("finding_refs", conv["next"])

    def test_unit_review_hint_asks_for_dispositions(self):
        self.ok("record", "--kind", "statement-gate", "--input", self.inbox("g.json", {
            "unit_id": self.lem, "canonical": common.CANONICAL}))
        self.review("statement-gate", self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        r = self.ok("review-begin", "--role", "unit-review", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "th-ur")
        out = self.complete(r["call_id"], "th-ur", "FINDINGS", [self.finding()])
        self.assertIn("dispose of each finding", out["next"])

    def test_accept_may_carry_only_cosmetic_findings(self):
        cos = self.finding("display spacing", "COSMETIC")
        cid = self.drive(self.lem, "ACCEPT", finalize=False, findings=[cos])
        self.assertEqual(self.calls()[cid]["reviewer_verdict"], "ACCEPT")
        self.assertEqual(self.calls()[cid]["finding_count"], 1)
        self.assertTrue(self.units()[self.lem]["reviewed"])

    def test_accept_with_a_substantive_finding_is_still_malformed(self):
        self.ok("record", "--kind", "statement-gate", "--input", self.inbox("g2.json", {
            "unit_id": self.lem, "canonical": common.CANONICAL}))
        r = self.ok("review-begin", "--role", "statement-gate", "--unit-id", self.lem)
        self.ok("review-bind", "--call-id", r["call_id"], "--thread-id", "th-g")
        mixed = [self.finding("display spacing", "COSMETIC"), self.finding("step 2 is not justified", "UNJUSTIFIED")]
        resp = self.response_for(r["call_id"], "ACCEPT", mixed)
        rcp, trace = self.receipt_for(r["call_id"], resp, "th-g")
        out = self.fail("review-complete", "--call-id", r["call_id"], "--response", resp, "--receipt", rcp,
                        "--trace", trace)
        self.assertEqual(out["error_code"], "MALFORMED_RESPONSE", out)
        self.assertIn("COSMETIC", json.dumps(out))

    def test_cosmetic_accept_still_needs_every_remark_disposed(self):
        cid = self.drive(self.lem, "ACCEPT", finalize=False, findings=[self.finding("spacing", "COSMETIC")])
        out = self.fail("finalize-result", "--unit-id", self.lem)
        self.assertIn("have no disposition", out["error"])
        self.ok("record", "--kind", "issue", "--input", self.inbox("cs.json", issue_sub(
            self.lem, "COSMETIC", category="NOTATION", finding_refs=[cid + "#1"])))
        self.assertEqual(self.ok("finalize-result", "--unit-id", self.lem)["verdict"], "AUDIT_PASS")


if __name__ == "__main__":
    unittest.main()
