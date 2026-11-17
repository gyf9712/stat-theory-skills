"""Crash safety, external anchor and Windows lock hardening for proofaudit.store (R1 findings 9, 13)."""
import json
import os
import shutil
import subprocess
import sys
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    import common
except ImportError:
    from . import common

from proofaudit import store
from proofaudit.codec import canonical_json, ext, sha256_bytes
from proofaudit.errors import GateError, LockError, UsageError
from proofaudit.store import Workspace

SCRIPTS = str(common.SCRIPTS)


class SimulatedCrash(BaseException):
    """BaseException so commit() cannot 'handle' it: the journal is left behind like after a real crash."""


def multi_commit(ws, label="t"):
    """A commit that rewrites 4 files (results, run + two generated files) and appends one event."""
    with ws.tx() as tx:
        i = tx.alloc("I")
        tx.write_text("check_plan", "plan %s %s" % (label, i))
        tx.write_json("invalidation", {"schema_version": "2.0", "marker": "%s-%s" % (label, i)})
        tx.commit("test_multi", "issue", i)
    return i


class StoreBase(common.WS):
    def setUp(self):
        super().setUp()
        store._FAULT = None

    def tearDown(self):
        store._FAULT = None
        shutil.rmtree(str(ext(self.tmp)), ignore_errors=True)
        super().tearDown()

    def fresh(self):
        self.init()
        self.ok("freeze")
        return Workspace(str(self.ws))

    def assert_consistent(self, ws=None):
        ws = ws or Workspace(str(self.ws))
        rep = ws.integrity_report()
        self.assertEqual(rep["errors"], [], rep)
        self.assertEqual(ws.pending_journals(), [])
        code, out = self.run_cli("validate")
        self.assertEqual(code, 0, out)


class CrashRecoveryTests(StoreBase):
    def points(self, ws):
        seen = []
        store._FAULT = seen.append
        multi_commit(ws, "dry")
        store._FAULT = None
        return [p for p in seen if p != "mid_append"] + ["mid_append"]

    def test_fault_points_cover_every_replace_and_the_append(self):
        ws = self.fresh()
        pts = self.points(ws)
        for expect in ("staged", "intent_written", "before_replace:0", "after_replace:3", "before_append",
                       "mid_append", "after_append"):
            self.assertIn(expect, pts)
        self.assertEqual(len([p for p in pts if p.startswith("before_replace:")]), 4)

    def test_crash_at_every_point_recovers_to_a_valid_workspace(self):
        ws = self.fresh()
        pts = self.points(ws)
        n_targets = len([p for p in pts if p.startswith("before_replace:")])
        for point in pts:
            with self.subTest(point=point):
                ws = Workspace(str(self.ws))
                before = len(ws.read_events())

                def boom(p, point=point):
                    if p == point:
                        raise SimulatedCrash(p)

                store._FAULT = boom
                with self.assertRaises(SimulatedCrash):
                    multi_commit(ws, point)
                store._FAULT = None
                self.assertTrue(ws.pending_journals(), "journal must survive the crash")
                self.assertTrue(Workspace(str(self.ws)).verify_artifact_hashes(), "pending journal must be reported")
                rep = Workspace(str(self.ws)).recover()
                self.assertEqual(len(rep["recovered"]), 1)
                action = rep["recovered"][0]["action"]
                if point == "staged":
                    expect, delta = "discarded_incomplete_staging", 0
                elif point in ("intent_written",) or point.startswith("before_replace:") or (
                        point.startswith("after_replace:") and int(point.split(":")[1]) < n_targets - 1):
                    expect, delta = "rolled_back", 0
                else:
                    expect, delta = "rolled_forward", 1
                self.assertEqual(action, expect)
                self.assertEqual(len(Workspace(str(self.ws)).read_events()), before + delta)
                self.assert_consistent()
                # the workspace keeps working and ids stay unique
                a = multi_commit(Workspace(str(self.ws)), "after")
                self.assert_consistent()
                self.assertTrue(a.startswith("I-"))

    def test_real_os_replace_failure_rolls_back_immediately(self):
        ws = self.fresh()
        calls = []
        real = os.replace
        with mock.patch("os.replace", side_effect=lambda a, b: calls.append(b) or real(a, b)):
            multi_commit(ws, "count")
        total = len(calls)
        self.assertEqual(total, 5)             # intent + 4 targets
        for k in range(1, total + 1):
            with self.subTest(failing_replace=k):
                ws = Workspace(str(self.ws))
                before = len(ws.read_events())
                n = {"i": 0}

                def flaky(a, b, k=k):
                    n["i"] += 1
                    if n["i"] == k:
                        raise OSError("injected failure at replace %d" % k)
                    return real(a, b)

                with mock.patch("os.replace", side_effect=flaky):
                    with self.assertRaises(OSError):
                        multi_commit(ws, "k%d" % k)
                self.assertEqual(len(Workspace(str(self.ws)).read_events()), before)
                self.assert_consistent()

    def test_hard_crash_at_every_os_replace_then_recover(self):
        ws = self.fresh()
        real = os.replace
        for k in range(1, 6):
            with self.subTest(crashing_replace=k):
                ws = Workspace(str(self.ws))
                n = {"i": 0}

                def crashy(a, b, k=k):
                    n["i"] += 1
                    if n["i"] == k:
                        raise SimulatedCrash("replace %d" % k)
                    return real(a, b)

                with mock.patch("os.replace", side_effect=crashy):
                    with self.assertRaises(SimulatedCrash):
                        multi_commit(ws, "c%d" % k)
                rep = Workspace(str(self.ws)).recover()
                self.assertEqual(rep["chain_errors"], [])
                self.assertEqual(rep["artifact_errors"], [])
                self.assert_consistent()

    def test_crash_during_recovery_is_idempotent(self):
        ws = self.fresh()
        before = len(ws.read_events())
        real = os.replace

        def boom(p):
            if p == "after_replace:2":
                raise SimulatedCrash(p)

        store._FAULT = boom
        with self.assertRaises(SimulatedCrash):
            multi_commit(ws, "r")
        store._FAULT = None
        n = {"i": 0}

        def crashy(a, b):                     # recovery attempt 1 dies inside its first os.replace
            n["i"] += 1
            if n["i"] == 1:
                raise SimulatedCrash("during recovery replace")
            return real(a, b)

        with mock.patch("os.replace", side_effect=crashy):
            with self.assertRaises(SimulatedCrash):
                Workspace(str(self.ws)).recover()
        # attempt 2 dies right before cleanup
        store._FAULT = lambda p: (_ for _ in ()).throw(SimulatedCrash(p)) if p == "recover_before_cleanup" else None
        with self.assertRaises(SimulatedCrash):
            Workspace(str(self.ws)).recover()
        store._FAULT = None
        Workspace(str(self.ws)).recover()
        self.assertEqual(len(Workspace(str(self.ws)).read_events()), before)
        self.assert_consistent()

    def test_next_mutating_command_recovers_automatically(self):
        ws = self.fresh()
        store._FAULT = lambda p: (_ for _ in ()).throw(SimulatedCrash(p)) if p == "after_replace:1" else None
        with self.assertRaises(SimulatedCrash):
            multi_commit(ws, "auto")
        store._FAULT = None
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)                     # read-only validation reports it
        self.assertTrue(any("interrupted commit" in e for e in out["errors"]))
        self.ok("snapshot")                           # any mutating command recovers first
        self.assert_consistent()

    def test_torn_event_tail_is_completed_not_left_behind(self):
        ws = self.fresh()
        store._FAULT = lambda p: (_ for _ in ()).throw(SimulatedCrash(p)) if p == "mid_append" else None
        with self.assertRaises(SimulatedCrash):
            multi_commit(ws, "torn")
        store._FAULT = None
        raw = (self.ws / "audit/state/events.jsonl").read_bytes()
        self.assertFalse(raw.endswith(b"\n"))        # half a line is on disk
        rep = Workspace(str(self.ws)).recover()
        self.assertEqual(rep["recovered"][0]["action"], "rolled_forward")
        self.assert_consistent()

    def test_unparsable_intent_is_quarantined_not_discarded(self):
        ws = self.fresh()
        jd = ws.journal_root() / "bogus"
        jd.mkdir(parents=True)
        (jd / "intent.json").write_bytes(b'{"txid": "bog')
        rep = Workspace(str(self.ws)).recover()
        self.assertEqual(rep["recovered"][0]["action"], "quarantined")
        self.assertTrue(any("unreadable" in r for r in rep["recovered"][0]["reasons"]))
        self.assertTrue(rep["quarantined"])                      # a human must acknowledge it

    def test_events_prefix_mismatch_quarantines_the_journal_and_reports_a_chain_error(self):
        ws = self.fresh()
        store._FAULT = lambda p: (_ for _ in ()).throw(SimulatedCrash(p)) if p == "after_replace:0" else None
        with self.assertRaises(SimulatedCrash):
            multi_commit(ws, "x")
        store._FAULT = None
        ep = self.ws / "audit/state/events.jsonl"
        ep.write_bytes(ep.read_bytes().replace(b"EVT-000001", b"EVT-00000X", 1))
        rep = Workspace(str(self.ws)).recover()                  # R4 #5: no GateError; quarantine + chain error
        self.assertEqual(rep["recovered"][0]["action"], "quarantined")
        self.assertTrue(rep["recovered"][0]["chain_error"])
        self.assertTrue(rep["chain_errors"], rep)
        self.assertTrue(any("quarantined" in e for e in rep["chain_errors"]), rep["chain_errors"])
        # and repair-integrity refuses to touch the broken chain
        from proofaudit.errors import IntegrityError
        with self.assertRaises(IntegrityError):
            Workspace(str(self.ws)).repair_integrity("chain was edited by hand, please fix", dry_run=True)

    def test_foreign_events_tail_quarantines_the_journal(self):
        ws = self.fresh()
        store._FAULT = lambda p: (_ for _ in ()).throw(SimulatedCrash(p)) if p == "before_append" else None
        with self.assertRaises(SimulatedCrash):
            multi_commit(ws, "x")
        store._FAULT = None
        ep = self.ws / "audit/state/events.jsonl"
        ep.write_bytes(ep.read_bytes() + b"garbage that is no prefix of the journalled line\n")
        rep = Workspace(str(self.ws)).recover()
        self.assertEqual(rep["recovered"][0]["action"], "quarantined")
        self.assertTrue(rep["recovered"][0]["chain_error"])
        self.assertTrue(rep["chain_errors"], rep)

    def test_no_intent_but_a_dirty_workspace_is_quarantined_not_discarded(self):
        ws = self.fresh()
        jd = ws.journal_root() / "000000-cccccccc"
        (jd / "staged").mkdir(parents=True)
        (jd / "staged" / "0.bin").write_bytes(b"x")
        # an install may have started: a recorded artifact no longer holds its recorded bytes
        (self.ws / "audit/01_index/EXECUTION_ORDER.md").write_bytes(b"torn\n")
        rep = Workspace(str(self.ws)).recover()
        self.assertEqual(rep["recovered"][0]["action"], "quarantined")
        self.assertTrue(any("not provably" in r for r in rep["recovered"][0]["reasons"]))

    def test_no_intent_with_a_clean_workspace_is_a_legal_incomplete_staging(self):
        ws = self.fresh()
        jd = ws.journal_root() / "000000-dddddddd"
        (jd / "staged").mkdir(parents=True)
        (jd / "staged" / "0.bin").write_bytes(b"x")
        rep = Workspace(str(self.ws)).recover()
        self.assertEqual(rep["recovered"][0]["action"], "discarded_incomplete_staging")
        self.assert_consistent()

    def test_live_exception_in_commit_leaves_consistent_state(self):
        ws = self.fresh()
        before = len(ws.read_events())
        store._FAULT = lambda p: (_ for _ in ()).throw(RuntimeError(p)) if p == "after_replace:2" else None
        with self.assertRaises(RuntimeError):
            multi_commit(ws, "live")
        store._FAULT = None
        self.assertEqual(len(Workspace(str(self.ws)).read_events()), before)
        self.assert_consistent()

    def test_real_process_killed_mid_commit(self):
        """A child process dies (os._exit) between two target replacements; the parent recovers."""
        self.init()
        self.ok("freeze")
        code = textwrap.dedent("""
            import os, sys
            sys.path.insert(0, %r)
            from proofaudit import store
            from proofaudit.store import Workspace
            def die(p):
                if p == "after_replace:1":
                    os._exit(9)
            store._FAULT = die
            ws = Workspace(sys.argv[1])
            with ws.tx() as tx:
                i = tx.alloc("I")
                tx.write_text("check_plan", "plan " + i)
                tx.write_json("invalidation", {"schema_version": "2.0", "m": i})
                tx.commit("child", "issue", i)
        """ % SCRIPTS)
        r = subprocess.run([sys.executable, "-c", code, str(self.ws)], capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 9, r.stderr)
        ws = Workspace(str(self.ws))
        self.assertTrue(ws.pending_journals())
        self.assertEqual(self.run_cli("validate")[0], 1)
        rep = ws.recover()
        self.assertEqual(rep["recovered"][0]["action"], "rolled_back")
        self.assert_consistent()


class DefenderHoldTests(StoreBase):
    """Antivirus / indexer holds surface as PermissionError from os.replace: retry with backoff, then fail safe."""

    def test_replace_retry_backs_off_and_succeeds(self):
        sleeps, real = [], os.replace
        n = {"i": 0}

        def held(a, b):
            n["i"] += 1
            if n["i"] <= 4:
                raise PermissionError(13, "held by scanner")
            return real(a, b)

        p = self.tmp / "f.bin"
        with mock.patch("os.replace", side_effect=held), mock.patch("proofaudit.store.time.sleep", sleeps.append):
            store.atomic_write_bytes(p, b"payload")
        self.assertEqual(p.read_bytes(), b"payload")
        self.assertEqual(len(sleeps), 4)
        self.assertEqual(sleeps, sorted(sleeps))                       # non-decreasing backoff
        self.assertLessEqual(max(sleeps), 0.25)
        self.assertEqual([x.name for x in p.parent.iterdir() if ".tmp." in x.name], [])

    def test_permanent_hold_raises_after_bounded_retries_and_cleans_tmp(self):
        sleeps = []
        p = self.tmp / "g.bin"
        with mock.patch("os.replace", side_effect=PermissionError(13, "held")), \
                mock.patch("proofaudit.store.time.sleep", sleeps.append):
            with self.assertRaises(PermissionError):
                store.atomic_write_bytes(p, b"x")
        self.assertEqual(len(sleeps), 39)
        self.assertFalse(p.exists())
        self.assertEqual([x.name for x in self.tmp.iterdir() if x.name.startswith("g.bin")], [])

    def test_hold_that_outlasts_the_commit_is_repaired_by_recover(self):
        ws = self.fresh()
        before = len(ws.read_events())
        real, n = os.replace, {"i": 0}

        def held_from_third(a, b):
            n["i"] += 1
            if n["i"] >= 5:
                raise PermissionError(13, "held")
            return real(a, b)

        with mock.patch("os.replace", side_effect=held_from_third), mock.patch("proofaudit.store.time.sleep",
                                                                                 lambda s: None):
            with self.assertRaises(PermissionError):
                multi_commit(ws, "held")
        ws2 = Workspace(str(self.ws))
        self.assertTrue(ws2.pending_journals())                 # rollback itself was blocked too
        rep = ws2.recover()                                     # hold released
        self.assertEqual(rep["recovered"][0]["action"], "rolled_back")
        self.assertEqual(len(Workspace(str(self.ws)).read_events()), before)
        self.assert_consistent()


class LockHardeningTests(StoreBase):
    def child(self, body):
        return textwrap.dedent("""
            import sys
            sys.path.insert(0, %r)
            from proofaudit.store import Workspace
        """ % SCRIPTS) + textwrap.dedent(body)

    def test_cross_process_contention_unique_ids_and_valid_chain(self):
        self.init()
        code = self.child("""
            ws = Workspace(sys.argv[1], lock_timeout=90)
            ids = []
            for _ in range(8):
                with ws.tx() as tx:
                    i = tx.alloc("I")
                    tx.write_text("check_plan", "p " + i)
                    tx.commit("xproc", "issue", i)
                    ids.append(i)
            print(" ".join(ids))
        """)
        procs = [subprocess.Popen([sys.executable, "-c", code, str(self.ws)], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) for _ in range(2)]
        outs = [p.communicate(timeout=240) for p in procs]
        for p, (o, e) in zip(procs, outs):
            self.assertEqual(p.returncode, 0, e.decode())
        ids = [i for o, _ in outs for i in o.decode().split()]
        self.assertEqual(len(ids), 16)
        self.assertEqual(len(set(ids)), 16)
        self.assert_consistent()
        self.assertEqual(len(Workspace(str(self.ws)).read_events()), 17)

    def test_stale_lock_after_holder_is_killed(self):
        self.init()
        code = self.child("""
            import time
            ws = Workspace(sys.argv[1])
            with ws.lock():
                print("LOCKED", flush=True)
                time.sleep(120)
        """)
        p = subprocess.Popen([sys.executable, "-c", code, str(self.ws)], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
        try:
            self.assertEqual(p.stdout.readline().strip(), b"LOCKED")
            with self.assertRaises(LockError):
                with Workspace(str(self.ws), lock_timeout=0.4).lock():
                    pass
            p.kill()
            p.wait(timeout=30)
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()
            p.stderr.close()
        t0 = time.monotonic()
        with Workspace(str(self.ws), lock_timeout=10).lock():
            pass
        self.assertLess(time.monotonic() - t0, 8)                # the OS released the dead holder's lock
        multi_commit(Workspace(str(self.ws)), "afterkill")
        self.assert_consistent()

    def test_long_path_workspace(self):
        parts = []
        root = self.tmp
        while len(str(root)) < 215:
            parts.append("longsegment_" + "x" * 36)
            root = self.tmp.joinpath(*parts)
        ext(root).mkdir(parents=True, exist_ok=True)
        self.ws, self.paper = root, root / "paper.tex"
        self.paper.write_bytes(self.TEX.encode("utf-8"))
        self.assertGreater(len(str(root / "audit/01_index/statements/history/U-0001.r001.json")), 260)
        self.init()
        self.ok("freeze")
        self.assertTrue(ext(root / "audit/01_index/statements/history/U-0001.r001.json").exists())
        ws = Workspace(str(root))
        multi_commit(ws, "long")
        self.assert_consistent(ws)
        # crash + recover also works with >260 char paths
        store._FAULT = lambda p: (_ for _ in ()).throw(SimulatedCrash(p)) if p == "after_replace:1" else None
        with self.assertRaises(SimulatedCrash):
            multi_commit(ws, "longcrash")
        store._FAULT = None
        self.assertEqual(Workspace(str(root)).recover()["recovered"][0]["action"], "rolled_back")
        self.assert_consistent(Workspace(str(root)))


class AnchorTests(StoreBase):
    def setUp(self):
        super().setUp()
        self.anchor = self.tmp / "outside" / "anchor.jsonl"

    def forge_chain(self, mutate):
        """Rewrite events.jsonl with ALL hashes recomputed, so verify_chain() still passes."""
        ep = self.ws / "audit/state/events.jsonl"
        events = [json.loads(l) for l in ep.read_bytes().decode().split("\n") if l.strip()]
        mutate(events)
        prev, out = store.GENESIS_HASH, []
        for i, ev in enumerate(events, 1):
            ev.pop("event_sha256", None)
            ev["seq"], ev["prev_event_sha256"] = i, prev
            ev["event_sha256"] = sha256_bytes(canonical_json(ev).encode("utf-8"))
            prev = ev["event_sha256"]
            out.append(canonical_json(ev))
        ep.write_bytes(("\n".join(out) + "\n").encode("utf-8"))

    def test_unanchored_results_say_so(self):
        ws = self.fresh()
        self.assertEqual(ws.verify_chain(), [])
        v = ws.verify_anchor()
        self.assertFalse(v["anchored"])
        rep = ws.integrity_report()
        self.assertTrue(rep["ok"])
        self.assertIs(rep["anchored"], False)
        self.assertIn("accidental", rep["assurance_note"])

    def test_forged_recomputed_chain_passes_without_anchor_but_not_with_it(self):
        ws = self.fresh()
        info = ws.write_anchor(self.anchor)
        self.assertTrue(info["appended"])
        self.forge_chain(lambda evs: evs[1]["detail"].update({"forged": True}))
        ws = Workspace(str(self.ws))
        self.assertEqual(ws.verify_chain(), [])                           # naive chain check is fooled
        self.assertFalse(ws.integrity_report()["anchored"])
        errs = ws.verify_chain(anchor=self.anchor)
        self.assertTrue(any("anchored hash" in e for e in errs), errs)
        rep = ws.integrity_report(anchor=self.anchor)
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["anchored"])
        with self.assertRaises(GateError):
            ws.write_anchor(self.anchor)                                 # never anchors a forged chain

    def test_truncated_chain_detected(self):
        ws = self.fresh()
        multi_commit(ws, "a")
        ws.write_anchor(self.anchor)
        self.forge_chain(lambda evs: evs.pop())
        v = Workspace(str(self.ws)).verify_anchor(self.anchor)
        self.assertTrue(v["anchored"])
        self.assertTrue(any("beyond the workspace chain" in e for e in v["errors"]), v)

    def test_extending_chain_is_accepted_and_reanchoring_appends(self):
        ws = self.fresh()
        ws.write_anchor(self.anchor)
        multi_commit(ws, "more")
        self.assertEqual(ws.verify_anchor(self.anchor)["errors"], [])
        again = ws.write_anchor(self.anchor)
        self.assertTrue(again["appended"])
        self.assertFalse(ws.write_anchor(self.anchor)["appended"])      # same head: no duplicate line
        lines = self.anchor.read_bytes().decode().strip().split("\n")
        self.assertEqual(len(lines), 2)
        self.assertEqual([json.loads(x)["seq"] for x in lines], sorted(json.loads(x)["seq"] for x in lines))

    def test_anchor_inside_workspace_and_relative_paths_refused(self):
        ws = self.fresh()
        with self.assertRaises(UsageError):
            ws.write_anchor(self.ws / "audit" / "anchor.jsonl")
        with self.assertRaises(UsageError):
            ws.write_anchor("anchor.jsonl")
        with self.assertRaises(UsageError):
            Workspace(str(self.ws)).write_anchor()

    def test_anchor_file_tampering_detected(self):
        ws = self.fresh()
        ws.write_anchor(self.anchor)
        multi_commit(ws, "b")
        ws.write_anchor(self.anchor)
        lines = self.anchor.read_bytes().decode().strip().split("\n")
        self.anchor.write_bytes((lines[1] + "\n").encode())               # drop the first line
        v = Workspace(str(self.ws)).verify_anchor(self.anchor)
        self.assertTrue(v["errors"])

    def test_env_anchor_is_enforced_before_every_mutation_and_auto_extended(self):
        self.init()
        with mock.patch.dict(os.environ, {store.ANCHOR_ENV: str(self.anchor)}):
            ws = Workspace(str(self.ws))
            self.assertEqual(ws.anchor, str(self.anchor))
            multi_commit(ws, "e1")
            multi_commit(ws, "e2")
            self.assertIsNone(ws.last_anchor_error)
            heads = [json.loads(x)["seq"] for x in self.anchor.read_bytes().decode().strip().split("\n")]
            self.assertEqual(heads[-1], len(ws.read_events()))
            self.forge_chain(lambda evs: evs[0]["detail"].update({"x": 1}))
            with self.assertRaises(GateError):
                multi_commit(Workspace(str(self.ws)), "blocked")          # refuses to build on a forged chain
            code, out = self.run_cli("validate")
            self.assertEqual(code, 1)
            self.assertTrue(any("anchored" in e for e in out["errors"]), out)


if __name__ == "__main__":
    unittest.main()
