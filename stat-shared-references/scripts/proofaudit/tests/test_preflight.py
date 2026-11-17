"""R2 #2: mutation preflight (chain + artifact hashes) and the deliberate repair_integrity path."""
import json
import unittest

try:
    import common
except ImportError:
    from . import common

from proofaudit import store
from proofaudit.errors import GateError, IntegrityError, UsageError
from proofaudit.store import Workspace


def one_commit(ws, label="t"):
    with ws.tx() as tx:
        i = tx.alloc("I")
        tx.write_text("check_plan", "plan %s %s" % (label, i))
        tx.commit("test_one", "issue", i)
    return i


class PreflightBase(common.WS):
    def setUp(self):
        super().setUp()
        store._FAULT = None
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")

    def tearDown(self):
        store._FAULT = None
        super().tearDown()

    def events(self):
        return len(Workspace(str(self.ws)).read_events())

    def hand_edit_issues(self):
        if not (self.ws / "audit/06_reports/issues.json").exists() or not json.loads(
                (self.ws / "audit/06_reports/issues.json").read_text(encoding="utf-8"))["issues"]:
            self.record_issue()
        p = self.ws / "audit/06_reports/issues.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["issues"][0]["summary"] = "I-9999 forged by hand"
        p.write_bytes(json.dumps(d, indent=2).encode("utf-8"))      # LF, so only the hand edit is detected

    def record_issue(self, expect=0):
        path = self.inbox("i.json", common.issue_sub(self.lem, "INVALID"))
        if expect == 0:
            return self.ok("record", "--kind", "issue", "--input", path)
        code, out = self.run_cli("record", "--kind", "issue", "--input", path)
        self.assertEqual(code, expect, out)
        return out


class MutationPreflightTests(PreflightBase):
    def test_handedited_issues_json_then_legal_command_is_refused(self):
        # first make sure issues.json is an event-recorded artifact
        self.record_issue()
        n = self.events()
        self.hand_edit_issues()
        out = self.record_issue(expect=3)                       # IntegrityError -> exit 3
        self.assertFalse(out["ok"])
        self.assertEqual(self.events(), n, "the refused command must not append an event")
        raw = (self.ws / "audit/06_reports/issues.json").read_text(encoding="utf-8")
        self.assertIn("I-9999", raw)                            # and it must not have 'laundered' anything
        self.assertEqual(self.run_cli("validate")[0], 1)

    def test_python_api_raises_integrity_error_and_every_mutator_is_covered(self):
        self.record_issue()
        self.hand_edit_issues()
        ws = Workspace(str(self.ws))
        with self.assertRaises(IntegrityError) as cm:
            with ws.tx():
                self.fail("body must not run")
        self.assertTrue(any("outside the CLI" in e for e in cm.exception.detail["errors"]))
        self.assertEqual(cm.exception.exit_code, 3)
        for args in (("freeze", "--new-revision"), ("snapshot",)):
            code, out = self.run_cli(*args)
            self.assertEqual(code, 3, (args, out))

    def test_tampered_results_json_refused_too(self):
        p = self.ws / "audit/state/RESULTS.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["results"][self.lem]["verdict"] = "AUDIT_PASS"
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")
        self.record_issue(expect=3)

    def test_broken_hash_chain_refused(self):
        ep = self.ws / "audit/state/events.jsonl"
        ep.write_bytes(ep.read_bytes().replace(b"EVT-000001", b"EVT-00000X", 1))
        self.record_issue(expect=3)

    def test_clean_workspace_is_unaffected(self):
        self.record_issue()
        self.record_issue()
        self.assertEqual(Workspace(str(self.ws)).integrity_report()["errors"], [])

    def test_recover_and_validate_remain_available(self):
        self.record_issue()
        self.hand_edit_issues()
        self.assertEqual(self.run_cli("recover")[0], 1)         # reports, does not mutate, does not raise
        self.assertEqual(self.run_cli("validate")[0], 1)


class RepairIntegrityTests(PreflightBase):
    """R4 #3: a generated doc can still be re-baselined by acceptance; a SEMANTIC authority file cannot."""

    ORDER = "audit/01_index/EXECUTION_ORDER.md"

    def hand_edit_generated(self):
        p = self.ws / self.ORDER
        p.write_bytes(p.read_bytes() + b"\n- U-9999 smuggled by hand\n")

    def test_dry_run_then_apply_records_a_chained_event_for_a_generated_doc(self):
        self.hand_edit_generated()
        ws = Workspace(str(self.ws))
        before = self.events()
        dry = ws.repair_integrity("reviewed the hand edit of the execution order, accepting it", dry_run=True)
        self.assertFalse(dry["applied"])
        self.assertEqual([d["rel"] for d in dry["discrepancies"]], [self.ORDER])
        self.assertFalse(dry["discrepancies"][0]["semantic"])
        self.assertEqual(self.events(), before)
        wrong = ws.repair_integrity("reviewed the hand edit of the execution order, accepting it",
                                    expected_digest="sha256:0")
        self.assertFalse(wrong["applied"])
        done = ws.repair_integrity("reviewed the hand edit of the execution order, accepting it",
                                   expected_digest=dry["digest"], operator="tester")
        self.assertTrue(done["applied"])
        evs = Workspace(str(self.ws)).read_events()
        self.assertEqual(len(evs), before + 1)
        last = evs[-1]
        self.assertEqual(last["action"], "repair_integrity")
        self.assertEqual(last["actor"], "human-repair")
        self.assertEqual(last["detail"]["operator"], "tester")
        self.assertFalse(last["detail"]["semantic"])
        self.assertEqual(last["detail"]["discrepancies"][0]["rel"], self.ORDER)
        rep = Workspace(str(self.ws)).integrity_report()
        self.assertEqual(rep["errors"], [], rep)
        self.record_issue()                                     # mutation works again, hash chain intact
        self.assertEqual(self.run_cli("validate")[0], 0)
        self.assertTrue(all(r["workflow_state"] != "STALE" for r in self.units().values()))   # nothing invalidated

    def test_semantic_hand_edit_cannot_be_accepted_as_the_new_baseline(self):
        self.record_issue()
        self.hand_edit_issues()
        ws = Workspace(str(self.ws))
        before = self.events()
        dry = ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", dry_run=True)
        self.assertEqual([d["rel"] for d in dry["discrepancies"]], ["audit/06_reports/issues.json"])
        self.assertTrue(dry["discrepancies"][0]["semantic"])
        self.assertEqual(dry["semantic_files"], ["audit/06_reports/issues.json"])
        # the dry run prints a normalized diff against the VERIFIED recorded bytes, not just hashes
        d0 = dry["diffs"][0]
        self.assertTrue(d0["baseline_verified"])
        text = "\n".join(d0["lines"])
        self.assertIn("-      \"summary\": \"x^2 >= x fails at x = 1/2\"", text.replace("\r", ""), text)
        self.assertIn("+      \"summary\": \"I-9999 forged by hand\"", text)
        self.assertIn("--invalidate-all --reviewed-diff-sha256", dry["note"])
        with self.assertRaises(GateError) as cm:
            ws.repair_integrity("reviewed the hand edit of issues.json, accepting it",
                                expected_digest=dry["digest"])
        self.assertIn("cannot be accepted", cm.exception.message)
        self.assertEqual(self.events(), before)
        raw = (self.ws / "audit/06_reports/issues.json").read_text(encoding="utf-8")
        self.assertIn("I-9999", raw)                            # still unrepaired
        # a wrong diff hash is refused as well
        with self.assertRaises(GateError):
            ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", expected_digest=dry["digest"],
                                invalidate_all=True, reviewed_diff_sha256="sha256:" + "0" * 64)
        self.assertEqual(self.events(), before)

    def test_semantic_rebaseline_needs_invalidate_all_and_the_reviewed_diff_hash(self):
        self.record_issue()
        self.hand_edit_issues()
        ws = Workspace(str(self.ws))
        before = self.events()
        dry = ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", dry_run=True)
        done = ws.repair_integrity("reviewed the hand edit of issues.json, accepting it",
                                   expected_digest=dry["digest"], invalidate_all=True,
                                   reviewed_diff_sha256=dry["diff_sha256"], operator="tester")
        self.assertTrue(done["applied"])
        self.assertEqual(done["invalidated_units"], sorted(u for u, r in self.units().items() if r["auditable"]))
        evs = Workspace(str(self.ws)).read_events()
        self.assertEqual(len(evs), before + 1)
        d = evs[-1]["detail"]
        self.assertTrue(d["semantic"])
        self.assertEqual(d["reviewed_diff_sha256"], dry["diff_sha256"])
        self.assertEqual(d["semantic_files"], ["audit/06_reports/issues.json"])
        self.assertTrue(all(r["workflow_state"] == "STALE" for r in self.units().values() if r["auditable"]))
        run = json.loads((self.ws / "audit/state/run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["semantic_repairs"][0]["event_seq"], evs[-1]["seq"])
        self.assertEqual(Workspace(str(self.ws)).integrity_report()["errors"], [])
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_non_json_semantic_file_keeps_a_verified_shadow_baseline(self):
        self.ok("report-data")
        rd = json.loads((self.ws / "audit/06_reports/REPORT_DATA.json").read_text(encoding="utf-8"))
        cand = self.ws / "audit/inbox" / "cand.md"
        cand.parent.mkdir(parents=True, exist_ok=True)
        cand.write_text(rd["skeleton"] + "Narrative: reviewed.\n", encoding="utf-8")
        self.ok("report-record", "--input", str(cand))
        rec = self.ws / "audit/06_reports/FINAL_REPORT.candidate.md"
        rec.write_bytes(rec.read_bytes() + b"\nThe main theorem is correct.\n")
        ws = Workspace(str(self.ws))
        dry = ws.repair_integrity("reviewed the hand edit of the candidate report", dry_run=True)
        d0 = dry["diffs"][0]
        self.assertTrue(d0["semantic"])
        self.assertTrue(d0["baseline_verified"], d0)               # the shadow now exists for non-JSON files too
        self.assertIn("+The main theorem is correct.", "\n".join(d0["lines"]))

    def test_apply_writes_an_immutable_full_diff_artifact_and_records_its_hash(self):
        self.record_issue()
        self.hand_edit_issues()
        ws = Workspace(str(self.ws))
        dry = ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", dry_run=True)
        ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", expected_digest=dry["digest"],
                            invalidate_all=True, reviewed_diff_sha256=dry["diff_sha256"])
        det = Workspace(str(self.ws)).read_events()[-1]["detail"]
        self.assertEqual(det["reviewed_diff_sha256"], dry["diff_sha256"])        # still the identifier
        art = self.ws / det["diff_artifact"]
        self.assertTrue(art.is_file())
        self.assertIn("audit/state/repair_diffs/", det["diff_artifact"])
        self.assertEqual(store.sha256_bytes(art.read_bytes()), det["diff_artifact_sha256"])
        full = json.loads(art.read_text(encoding="utf-8"))
        self.assertEqual(full[0]["rel"], "audit/06_reports/issues.json")
        self.assertTrue(any("I-9999 forged by hand" in x for x in full[0]["lines"]))
        # content-addressed + immutable: tampering with it is detected on the next write of the same diff
        art.write_bytes(b"[]")
        with self.assertRaises(IntegrityError):
            ws.write_repair_diff_artifact(full)

    def _lose_shadow(self):
        self.record_issue()
        self.hand_edit_issues()
        ws = Workspace(str(self.ws))
        sp = ws.shadow_path("audit/06_reports/issues.json")
        self.assertTrue(sp.exists())
        sp.unlink()
        dry = ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", dry_run=True)
        self.assertFalse(dry["diffs"][0]["baseline_verified"])
        return ws, dry

    def test_draft_still_allows_a_semantic_rebaseline_without_a_verified_baseline(self):
        ws, dry = self._lose_shadow()
        done = ws.repair_integrity("reviewed the hand edit of issues.json, accepting it",
                                   expected_digest=dry["digest"], invalidate_all=True,
                                   reviewed_diff_sha256=dry["diff_sha256"])
        self.assertTrue(done["applied"])
        self.assertEqual(Workspace(str(self.ws)).read_events()[-1]["detail"]["unverified_baseline"],
                         ["audit/06_reports/issues.json"])

    def test_submission_refuses_a_semantic_rebaseline_without_a_verified_baseline(self):
        self.upgrade()
        ws, dry = self._lose_shadow()
        n = self.events()
        with self.assertRaises(GateError) as cm:
            ws.repair_integrity("reviewed the hand edit of issues.json, accepting it",
                                expected_digest=dry["digest"], invalidate_all=True,
                                reviewed_diff_sha256=dry["diff_sha256"])
        self.assertIn("baseline_verified", cm.exception.message)
        self.assertEqual(self.events(), n)

    def test_cli_dry_run_prints_the_diff_and_apply_flags_work(self):
        self.record_issue()
        self.hand_edit_issues()
        code, dry = self.run_cli("repair-integrity", "--dry-run", "--reason", "reviewing the forged summary")
        self.assertEqual(code, 0, dry)
        self.assertIn("diffs", dry)
        self.assertTrue(any("I-9999" in ln for ln in dry["diffs"][0]["lines"]))
        code, out = self.run_cli("repair-integrity", "--expected-digest", dry["digest"], "--reason",
                                 "reviewing the forged summary")
        self.assertEqual(code, 1, out)                           # GateError: not without --invalidate-all
        code, out = self.run_cli("repair-integrity", "--expected-digest", dry["digest"], "--reason",
                                 "reviewing the forged summary", "--reviewed-diff-sha256", dry["diff_sha256"])
        self.assertEqual(code, 2, out)                           # the hash alone is a usage error
        code, out = self.run_cli("repair-integrity", "--expected-digest", dry["digest"], "--reason",
                                 "reviewing the forged summary", "--invalidate-all", "--reviewed-diff-sha256",
                                 dry["diff_sha256"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["applied"])

    def test_restoring_the_recorded_bytes_needs_no_repair(self):
        self.record_issue()
        p = self.ws / "audit/06_reports/issues.json"
        good = p.read_bytes()
        self.hand_edit_issues()
        self.assertEqual(self.run_cli("validate")[0], 1)
        p.write_bytes(good)                                      # put the recorded bytes back
        self.assertEqual(self.run_cli("validate")[0], 0)
        out = Workspace(str(self.ws)).repair_integrity("routine check, nothing expected here")
        self.assertEqual(out["note"], "nothing to repair")
        self.record_issue()

    def test_reason_is_mandatory(self):
        ws = Workspace(str(self.ws))
        with self.assertRaises(UsageError):
            ws.repair_integrity("x")

    def test_missing_semantic_artifact_is_also_refused_without_the_flag(self):
        self.record_issue()
        (self.ws / "audit/06_reports/issues.json").unlink()
        ws = Workspace(str(self.ws))
        dry = ws.repair_integrity("issues.json deleted on purpose for the test", dry_run=True)
        self.assertEqual(dry["discrepancies"][0]["actual"], store.ABSENT_HASH)
        with self.assertRaises(GateError):
            ws.repair_integrity("issues.json deleted on purpose for the test", expected_digest=dry["digest"])
        ws.repair_integrity("issues.json deleted on purpose for the test", expected_digest=dry["digest"],
                            invalidate_all=True, reviewed_diff_sha256=dry["diff_sha256"])
        self.assertEqual(Workspace(str(self.ws)).integrity_report()["errors"], [])

    def test_missing_generated_artifact_can_be_acknowledged(self):
        (self.ws / self.ORDER).unlink()
        ws = Workspace(str(self.ws))
        dry = ws.repair_integrity("execution order deleted on purpose for the test", dry_run=True)
        self.assertEqual(dry["discrepancies"][0]["actual"], store.ABSENT_HASH)
        ws.repair_integrity("execution order deleted on purpose for the test", expected_digest=dry["digest"])
        self.assertEqual(Workspace(str(self.ws)).integrity_report()["errors"], [])

    def test_broken_chain_cannot_be_repaired(self):
        ep = self.ws / "audit/state/events.jsonl"
        ep.write_bytes(ep.read_bytes().replace(b"EVT-000001", b"EVT-00000X", 1))
        with self.assertRaises(IntegrityError):
            Workspace(str(self.ws)).repair_integrity("chain was edited by hand, please fix", dry_run=True)

    def test_repair_integrity_never_touches_the_event_chain_bytes(self):
        self.record_issue()
        self.hand_edit_issues()
        ep = self.ws / "audit/state/events.jsonl"
        head = ep.read_bytes()
        ws = Workspace(str(self.ws))
        dry = ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", dry_run=True)
        self.assertEqual(ep.read_bytes(), head)
        ws.repair_integrity("reviewed the hand edit of issues.json, accepting it", expected_digest=dry["digest"],
                            invalidate_all=True, reviewed_diff_sha256=dry["diff_sha256"])
        self.assertTrue(ep.read_bytes().startswith(head))        # append-only: the old chain is a strict prefix

    def test_nothing_to_repair(self):
        out = Workspace(str(self.ws)).repair_integrity("routine check, nothing expected here")
        self.assertFalse(out["applied"])
        self.assertEqual(out["note"], "nothing to repair")


if __name__ == "__main__":
    unittest.main()
