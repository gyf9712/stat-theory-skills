"""R2 #3: a forged or malformed commit journal is quarantined and blocks mutation; it is never executed."""
import json
import os
import shutil
import subprocess
import unittest

try:
    import common
except ImportError:
    from . import common

from proofaudit import store
from proofaudit.codec import canonical_json, dumps_human, sha256_bytes
from proofaudit.errors import IntegrityError
from proofaudit.store import Workspace


class SimulatedCrash(BaseException):
    pass


def multi_commit(ws, label="t"):
    with ws.tx() as tx:
        i = tx.alloc("I")
        tx.write_text("check_plan", "plan %s %s" % (label, i))
        tx.write_json("invalidation", {"schema_version": "2.0", "marker": "%s-%s" % (label, i)})
        tx.commit("test_multi", "issue", i)
    return i


def rehash(intent):
    intent.pop("intent_sha256", None)
    intent["intent_sha256"] = sha256_bytes(canonical_json(intent).encode("utf-8"))
    return intent


class JournalBase(common.WS):
    def setUp(self):
        super().setUp()
        store._FAULT = None
        self.init()
        self.ok("freeze")
        self.outside = self.tmp / "outside"
        self.outside.mkdir()

    def tearDown(self):
        store._FAULT = None
        super().tearDown()

    def crashed_journal(self):
        """A genuine journal left behind by a crash right after intent.json became durable."""
        def boom(p):
            if p == "intent_written":
                raise SimulatedCrash(p)
        store._FAULT = boom
        ws = Workspace(str(self.ws))
        with self.assertRaises(SimulatedCrash):
            multi_commit(ws, "evil")
        store._FAULT = None
        names = ws.pending_journals()
        self.assertEqual(len(names), 1)
        return ws.journal_root() / names[0]

    def rewrite_intent(self, jdir, mutate):
        ip = jdir / "intent.json"
        intent = json.loads(ip.read_text(encoding="utf-8"))
        mutate(intent)
        ip.write_bytes(dumps_human(rehash(intent)).encode("utf-8"))

    def edit_event(self, intent, rehash_event=True, **changes):
        ev = json.loads(intent["event_line"])
        ev.update(changes)
        if rehash_event:
            ev.pop("event_sha256", None)
            ev["event_sha256"] = sha256_bytes(canonical_json(ev).encode("utf-8"))
        intent["event_line"] = canonical_json(ev) + "\n"

    def assert_quarantined(self, jdir, evil_paths=()):
        name = jdir.name
        ws = Workspace(str(self.ws))
        before = len(ws.read_events())
        rep = ws.recover()
        self.assertEqual(rep["recovered"][0]["action"], "quarantined", rep)
        self.assertTrue(rep["recovered"][0]["reasons"])
        self.assertFalse(jdir.exists(), "the journal must leave audit/state/journal")
        self.assertTrue((ws.quarantine_root() / name).is_dir(), "moved, not deleted")
        self.assertEqual(len(Workspace(str(self.ws)).read_events()), before, "never executed")
        for p in evil_paths:
            self.assertFalse(p.exists(), "malicious target was written: %s" % p)
        self.assertEqual(ws.pending_journals(), [])
        self.assertEqual(Workspace(str(self.ws)).unacknowledged_quarantine(), [name])
        # blocks every mutation (API and CLI) and shows up in validate
        with self.assertRaises(IntegrityError):
            with Workspace(str(self.ws)).tx():
                self.fail("must not run")
        code, out = self.run_cli("freeze", "--new-revision")
        self.assertEqual(code, 3, out)
        self.assertEqual(self.run_cli("validate")[0], 1)
        return name


class MaliciousIntentTests(JournalBase):
    def test_dotdot_target(self):
        j = self.crashed_journal()
        evil = self.tmp / "evil.txt"
        self.rewrite_intent(j, lambda i: i["targets"][0].__setitem__("rel", "../../../evil.txt"))
        self.assert_quarantined(j, [evil, self.tmp.parent / "evil.txt"])

    def test_dotdot_inside_allowed_looking_path(self):
        j = self.crashed_journal()
        self.rewrite_intent(j, lambda i: i["targets"][0].__setitem__("rel", "audit/01_index/../../../evil.txt"))
        self.assert_quarantined(j)

    def test_absolute_target(self):
        j = self.crashed_journal()
        target = self.outside / "abs.txt"
        self.rewrite_intent(j, lambda i: i["targets"][0].__setitem__("rel", target.as_posix()))
        self.assert_quarantined(j, [target])

    def test_posix_absolute_and_backslash_targets(self):
        for rel in ("/evil.txt", "audit\\state\\RESULTS.json", "\\\\server\\share\\x"):
            with self.subTest(rel=rel):
                j = self.crashed_journal()
                self.rewrite_intent(j, lambda i, rel=rel: i["targets"][0].__setitem__("rel", rel))
                self.assert_quarantined(j)
                self.repair_ack()

    def test_alternate_data_stream_target(self):
        j = self.crashed_journal()
        self.rewrite_intent(j, lambda i: i["targets"][0].__setitem__("rel", "audit/06_reports/issues.json:evil"))
        self.assert_quarantined(j)

    def test_target_outside_the_artifact_allowlist(self):
        for rel in ("paper.tex", "audit/state/events.jsonl", "audit/state/.proofaudit.lock", "audit/inbox/x.json",
                    "audit/state/journal/x/intent.json", "audit/state/freezes/../RESULTS.json", "evil.py"):
            with self.subTest(rel=rel):
                j = self.crashed_journal()
                self.rewrite_intent(j, lambda i, rel=rel: i["targets"][0].__setitem__("rel", rel))
                self.assert_quarantined(j)
                self.assertEqual((self.ws / "paper.tex").read_bytes(), self.TEX.encode("utf-8"))
                self.repair_ack()

    def test_windows_unsafe_components(self):
        for rel in ("audit/06_reports/CON", "audit/06_reports/issues.json.", "audit/06_reports/PROGRA~1.json"):
            with self.subTest(rel=rel):
                j = self.crashed_journal()
                self.rewrite_intent(j, lambda i, rel=rel: i["targets"][0].__setitem__("rel", rel))
                self.assert_quarantined(j)
                self.repair_ack()

    def test_wrong_staged_hash(self):
        j = self.crashed_journal()
        (j / "staged" / "0.bin").write_bytes(b"attacker controlled bytes")
        self.assert_quarantined(j)

    def test_wrong_prev_hash(self):
        j = self.crashed_journal()
        prevs = sorted((j / "prev").glob("*.bin"))
        self.assertTrue(prevs)
        prevs[0].write_bytes(b"{}")
        self.assert_quarantined(j)

    def test_staged_copy_missing(self):
        j = self.crashed_journal()
        (j / "staged" / "1.bin").unlink()
        self.assert_quarantined(j)

    def test_intent_hash_mismatch_with_valid_json(self):
        j = self.crashed_journal()
        ip = j / "intent.json"
        d = json.loads(ip.read_text(encoding="utf-8"))
        d["seq"] = d["seq"] + 3
        ip.write_text(json.dumps(d), encoding="utf-8")
        self.assert_quarantined(j)

    def test_unknown_key_and_bad_types(self):
        for mutate in (lambda i: i.__setitem__("extra", 1),
                       lambda i: i.__setitem__("targets", []),
                       lambda i: i["targets"][0].__setitem__("idx", 7),
                       lambda i: i["targets"][0].__setitem__("new_sha256", "sha256:zz"),
                       lambda i: i["targets"][0].__setitem__("had_prev", "yes"),
                       lambda i: i.__setitem__("events_prev_size", -1)):
            with self.subTest(mutate=mutate):
                j = self.crashed_journal()
                self.rewrite_intent(j, mutate)
                self.assert_quarantined(j)
                self.repair_ack()

    def test_wrong_event_line(self):
        cases = {
            "seq_skipped": lambda i: self.edit_event(i, seq=99),
            "prev_hash_wrong": lambda i: self.edit_event(i, prev_event_sha256="sha256:" + "1" * 64),
            "event_hash_wrong": lambda i: self.edit_event(i, rehash_event=False, action="forged"),
            "artifact_hash_wrong": lambda i: self.edit_event(
                i, artifact_hashes={t["rel"]: "sha256:" + "2" * 64 for t in i["targets"]}),
            "not_canonical": lambda i: i.__setitem__("event_line", " " + i["event_line"]),
            "two_lines": lambda i: i.__setitem__("event_line", i["event_line"] * 2),
            "not_json": lambda i: i.__setitem__("event_line", "oops\n"),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                j = self.crashed_journal()
                self.rewrite_intent(j, mutate)
                self.assert_quarantined(j)
                self.repair_ack()

    def test_txid_mismatch(self):
        j = self.crashed_journal()
        renamed = j.parent / "000000-deadbeef"
        os.replace(str(j), str(renamed))
        self.assert_quarantined(renamed)

    def test_txid_not_in_canonical_form(self):
        j = self.crashed_journal()
        self.rewrite_intent(j, lambda i: i.__setitem__("txid", "../../x"))
        self.assert_quarantined(j)

    def test_unexpected_entries_in_the_journal(self):
        j = self.crashed_journal()
        (j / "run_me.py").write_text("print('x')", encoding="utf-8")
        self.assert_quarantined(j)

    def test_journal_without_intent_but_with_junk_is_quarantined_not_discarded(self):
        ws = Workspace(str(self.ws))
        jd = ws.journal_root() / "000000-aaaaaaaa"
        (jd / "staged").mkdir(parents=True)
        (jd / "staged" / "0.bin").write_bytes(b"x")
        (jd / "payload.exe").write_bytes(b"MZ")
        self.assert_quarantined(jd)

    def test_junction_target_component_is_rejected(self):
        victim = self.outside / "victim"
        victim.mkdir()
        link = self.ws / "audit" / "06_reports"
        shutil.rmtree(str(link), ignore_errors=True)
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(victim)], capture_output=True)
        if r.returncode != 0:
            self.skipTest("cannot create a junction here")
        j = self.crashed_journal() if False else None
        try:
            ws = Workspace(str(self.ws))
            jd = ws.journal_root() / "000000-bbbbbbbb"
            (jd / "staged").mkdir(parents=True)
            data = b'{"schema_version": "2.0", "issues": []}\n'
            (jd / "staged" / "0.bin").write_bytes(data)
            ev = {"seq": len(ws.read_events()) + 1, "prev_event_sha256": ws.read_events()[-1]["event_sha256"],
                  "artifact_hashes": {"audit/06_reports/issues.json": sha256_bytes(data)}, "action": "x"}
            ev["event_sha256"] = sha256_bytes(canonical_json(ev).encode("utf-8"))
            cur = (ws.root / "audit/state/events.jsonl").read_bytes()
            intent = {"txid": jd.name, "seq": ev["seq"], "event_line": canonical_json(ev) + "\n",
                      "events_prev_size": len(cur), "events_prev_sha256": sha256_bytes(cur),
                      "targets": [{"idx": 0, "rel": "audit/06_reports/issues.json", "new_sha256": sha256_bytes(data),
                                   "had_prev": False, "prev_sha256": None}]}
            (jd / "intent.json").write_bytes(dumps_human(rehash(intent)).encode("utf-8"))
            self.assertEqual(Workspace(str(self.ws)).recover()["recovered"][0]["action"], "quarantined")
            self.assertEqual(list(victim.iterdir()), [], "nothing may be written through the junction")
        finally:
            subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True)

    def repair_ack(self):
        """Acknowledge the quarantine so the next sub-case starts from an unblocked workspace."""
        ws = Workspace(str(self.ws))
        dry = ws.repair_integrity("test acknowledges the quarantined journal", dry_run=True)
        ws.repair_integrity("test acknowledges the quarantined journal", expected_digest=dry["digest"])
        self.assertEqual(Workspace(str(self.ws)).unacknowledged_quarantine(), [])


class QuarantineLifecycleTests(JournalBase):
    def test_human_repair_acknowledges_and_unblocks(self):
        j = self.crashed_journal()
        self.rewrite_intent(j, lambda i: i["targets"][0].__setitem__("rel", "../x"))
        name = self.assert_quarantined(j)
        ws = Workspace(str(self.ws))
        dry = ws.repair_integrity("journal reviewed by a human and found forged", dry_run=True)
        self.assertEqual(dry["quarantined"], [name])
        done = ws.repair_integrity("journal reviewed by a human and found forged", expected_digest=dry["digest"])
        self.assertTrue(done["applied"])
        ev = Workspace(str(self.ws)).read_events()[-1]
        self.assertEqual(ev["detail"]["acknowledged_quarantine"], [name])
        self.assertTrue((ws.quarantine_root() / name).is_dir(), "evidence stays on disk")
        multi_commit(Workspace(str(self.ws)), "after")           # mutation allowed again
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_second_forged_journal_with_same_txid_gets_a_unique_quarantine_name(self):
        j = self.crashed_journal()
        self.rewrite_intent(j, lambda i: i["targets"][0].__setitem__("rel", "../x"))
        a = self.assert_quarantined(j)
        self.assertTrue(a)
        ws = Workspace(str(self.ws))
        jd = ws.journal_root() / a
        (jd / "staged").mkdir(parents=True)
        (jd / "junk").write_text("x")
        ws.recover()
        self.assertEqual(len(ws.quarantined_journals()), 2)

    def test_legit_journal_still_rolls_forward_and_back(self):
        j = self.crashed_journal()                              # crash after intent: nothing installed -> rollback
        rep = Workspace(str(self.ws)).recover()
        self.assertEqual(rep["recovered"][0]["action"], "rolled_back")
        self.assertEqual(rep["quarantined"], [])
        self.assertFalse(j.exists())
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_allowlist_covers_every_logical_artifact_a_commit_can_write(self):
        for name, rel in {"check_plan": "audit/01_index/CHECK_PLAN.md",
                          "statement": "audit/01_index/statements/U-0001.json",
                          "statement_revision": "audit/01_index/statements/history/U-0001.r002.json",
                          "evidence_script": "audit/05_adversarial/evidence/E-0001/counterexample.py",
                          "review_prompt": "audit/state/reviews/RV-0001/prompt.txt",
                          "snapshot_manifest": "audit/state/snapshots/SNAP-0001/manifest.json",
                          "paper_audit_export": "PROOF_AUDIT.json", "final_report": "audit/06_reports/FINAL_REPORT.md",
                          "run": "audit/state/run.json", "freeze_archive": "audit/state/freezes/FRZ-0001.json"}.items():
            self.assertEqual(store.allowed_artifact(rel), name, rel)
        for rel in ("paper.tex", "audit/state/events.jsonl", "audit/state/run.json/x", "audit/inbox/a.json"):
            self.assertIsNone(store.allowed_artifact(rel), rel)
        self.assertIsNone(store.rel_path_problem("audit/06_reports/issues.json"))


if __name__ == "__main__":
    unittest.main()
