"""Final integration pass: repair-integrity CLI, freeze --no-strict-crosscheck, resume stale_reason, recover/validate
quarantine, anchor policy for submission (--accept-no-anchor), event-action registry."""
import json
import re
import unittest
from pathlib import Path

try:
    import common
    from test_round3_hardening import Helpers
except ImportError:
    from . import common
    from .test_round3_hardening import Helpers

from proofaudit.registry import ENUMS, check_code_constants


class AnchorPolicyInit(Helpers):
    def test_submission_without_anchor_fails_with_clear_message(self):
        code, out = self.run_cli("init", "--main", str(self.paper), "--assurance", "submission")
        self.assertEqual(code, 2, out)
        self.assertIn("--accept-no-anchor", out["error"])
        self.assertFalse((self.ws / "audit/state/run.json").exists())

    def test_accept_no_anchor_records_waiver_and_trust_model(self):
        out = self.ok("init", "--main", str(self.paper), "--assurance", "submission", "--accept-no-anchor")
        self.assertTrue(out["anchor_waived"])
        self.assertFalse(out["anchor_required"])
        run = json.loads((self.ws / "audit/state/run.json").read_text(encoding="utf-8"))
        self.assertTrue(run["anchor_waived"])
        self.drive_all()
        self.candidate_and_factcheck()
        self.ok("finalize-audit")
        fm = json.loads((self.ws / "audit/06_reports/FINAL_MANIFEST.json").read_text(encoding="utf-8"))
        self.assertTrue(fm["anchor_waived"])
        self.assertIn("no external anchor; detects accidental/naive edits only", fm["trust_model"])
        self.ok("export")
        ex = json.loads((self.ws / "PROOF_AUDIT.json").read_text(encoding="utf-8"))
        self.assertIn("no external anchor; detects accidental/naive edits only", ex["details"]["trust_model"])

    def test_anchor_given_sets_anchor_required_automatically(self):
        a = str(self.tmp / "anchors" / "a.jsonl")
        out = self.ok("init", "--main", str(self.paper), "--assurance", "submission", "--anchor", a)
        self.assertTrue(out["anchor_required"])
        self.assertFalse(out["anchor_waived"])
        run = json.loads((self.ws / "audit/state/run.json").read_text(encoding="utf-8"))
        self.assertTrue(run["anchor_required"])
        self.assertFalse(run.get("anchor_waived"))
        r = self.fail("freeze", expect=2)                        # later commands now need the anchor too
        self.assertIn("anchor", r["error"])

    def test_accept_no_anchor_with_anchor_is_a_contradiction(self):
        a = str(self.tmp / "anchors" / "a.jsonl")
        code, out = self.run_cli("init", "--main", str(self.paper), "--assurance", "submission", "--anchor", a,
                                 "--accept-no-anchor")
        self.assertEqual(code, 2, out)

    def test_draft_default_needs_no_anchor_and_no_waiver(self):
        out = self.ok("init", "--main", str(self.paper))
        self.assertFalse(out.get("anchor_waived"))
        run = json.loads((self.ws / "audit/state/run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["assurance"], "draft")
        self.assertFalse(run.get("anchor_waived"))


class RepairIntegrityCli(common.WS):
    def test_two_step_repair_after_hand_edit(self):
        """A GENERATED doc (execution order) can still be accepted by the plain two-step; a semantic file cannot."""
        self.init()
        self.ok("freeze")
        target = self.ws / "audit/01_index/EXECUTION_ORDER.md"
        target.write_bytes(target.read_bytes() + b"\n- hand edit\n")
        code, out = self.run_cli("snapshot")                     # mutation is refused after the hand edit
        self.assertEqual(code, 3, out)
        # apply without the digest / reason is a usage error
        self.assertEqual(self.run_cli("repair-integrity")[0], 2)
        dry = self.ok("repair-integrity", "--dry-run")
        self.assertFalse(dry["applied"])
        self.assertTrue(dry["discrepancies"])
        self.assertTrue(dry["digest"])
        code, wrong = self.run_cli("repair-integrity", "--expected-digest", "0" * 64, "--reason", "reviewed the edit")
        self.assertEqual(code, 0)
        self.assertFalse(wrong["applied"])                       # wrong digest only reports
        done = self.ok("repair-integrity", "--expected-digest", dry["digest"], "--reason", "reviewed the edit",
                       "--operator", "tester")
        self.assertTrue(done["applied"])
        self.assertTrue(done["event_seq"])
        self.ok("snapshot")                                      # mutation works again, chain extended
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_semantic_hand_edit_needs_invalidate_all_and_the_reviewed_diff(self):
        self.init()
        self.ok("freeze")
        target = self.ws / "audit/06_reports/issues.json"
        target.write_bytes(target.read_bytes().replace(b'"issues": []', b'"issues":  []'))
        dry = self.ok("repair-integrity", "--dry-run")
        self.assertEqual(dry["semantic_files"], ["audit/06_reports/issues.json"])
        code, out = self.run_cli("repair-integrity", "--expected-digest", dry["digest"], "--reason", "reviewed the edit")
        self.assertEqual(code, 1, out)                           # refused: semantic authority file
        done = self.ok("repair-integrity", "--expected-digest", dry["digest"], "--reason", "reviewed the edit",
                       "--invalidate-all", "--reviewed-diff-sha256", dry["diff_sha256"])
        self.assertTrue(done["applied"])
        self.assertTrue(done["invalidated_units"])
        self.ok("snapshot")
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_broken_chain_exits_3(self):
        self.init()
        ev = self.ws / "audit/state/events.jsonl"
        ev.write_bytes(ev.read_bytes().replace(b'"init"', b'"inix"', 1))
        code, out = self.run_cli("repair-integrity", "--dry-run")
        self.assertEqual(code, 3, out)

    def test_validate_and_recover_report_quarantine(self):
        self.init()
        self.assertEqual(self.ok("recover")["quarantined"], [])
        self.assertEqual(self.ok("validate")["quarantined"], [])


class QuarantineCli(common.WS):
    def test_forged_journal_is_reported_by_recover_validate_and_acknowledged_by_repair_integrity(self):
        self.init()
        jd = self.ws / "audit/state/journal/00000000-forged"
        jd.mkdir(parents=True)
        (jd / "intent.json").write_text('{"junk": true}', encoding="utf-8")
        code, rec = self.run_cli("recover")
        self.assertEqual(code, 1, rec)                                   # unacknowledged quarantine remains
        self.assertEqual(len(rec["quarantined"]), 1)
        code, val = self.run_cli("validate")
        self.assertEqual(code, 1, val)
        self.assertEqual(val["quarantined"], rec["quarantined"])
        self.assertTrue(any("quarantine" in w for w in val["warnings"]))
        self.assertEqual(self.run_cli("snapshot")[0], 3)                 # mutation refused
        dry = self.ok("repair-integrity", "--dry-run")
        self.assertEqual(dry["quarantined"], rec["quarantined"])
        done = self.ok("repair-integrity", "--expected-digest", dry["digest"], "--reason", "forged journal inspected")
        self.assertTrue(done["applied"])
        self.assertEqual(self.ok("recover")["quarantined"], [])
        self.ok("snapshot")


class FreezeCrosscheckFlag(common.WS):
    def test_flags_are_mutually_exclusive(self):
        self.init()
        self.fail("freeze", "--strict-crosscheck", "--no-strict-crosscheck", expect=2)

    def test_no_strict_crosscheck_accepted_on_submission(self):
        self.init(assurance="submission")
        self.ok("freeze", "--no-strict-crosscheck")


class ResumeStale(common.WS):
    def test_resume_prints_stale_reason_and_clear_on_refinalize(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        from proofaudit.store import Workspace
        from proofaudit import diffing
        ws = Workspace(str(self.ws))
        with ws.tx() as tx:
            tx.results["results"][lem]["workflow_state"] = "STALE"
            tx.results["results"][lem]["stale_reason"] = "proof_changed: test"
            tx.touch("results")
            tx.commit("snapshot")
        code, out = self.run_cli("resume")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["next"]["stale_reason"], "proof_changed: test")
        self.assertEqual(out["stale_units"][lem], "proof_changed: test")


class EventActionRegistry(unittest.TestCase):
    def test_new_actions_registered_and_code_consistent(self):
        for a in ("rebind_local_check_proof", "local_check_rebind_failed", "repair_integrity"):
            self.assertIn(a, ENUMS["event_actions"])
        self.assertEqual(check_code_constants(), [])


if __name__ == "__main__":
    unittest.main()
