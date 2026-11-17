"""R2 #10 (store half): cross-process anchor lock, per-workspace freshness, anchor_fresh()."""
import json
import os
import subprocess
import sys
import textwrap
import time
import unittest
from pathlib import Path

try:
    import common
except ImportError:
    from . import common

from proofaudit import freeze as freeze_mod
from proofaudit import store
from proofaudit.store import Workspace

SCRIPTS = str(common.SCRIPTS)

CHILD = textwrap.dedent("""
    import sys, time, os
    sys.path.insert(0, %r)
    from pathlib import Path
    from proofaudit import freeze
    from proofaudit.store import Workspace
    root, paper, anchor, go, n = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
    os.environ["PROOFAUDIT_LOCK_TIMEOUT"] = "60"
    ws = Workspace(root, anchor=anchor, lock_timeout=60)
    while not Path(go).exists():
        time.sleep(0.005)
    freeze.init_workspace(ws, paper)
    for k in range(n):
        with ws.tx() as tx:
            i = tx.alloc("I")
            tx.write_text("check_plan", "plan %%s" %% i)
            tx.commit("race", "issue", i)
        if ws.last_anchor_error:
            print("ANCHOR_ERROR", ws.last_anchor_error)
            sys.exit(7)
""" % SCRIPTS)


class AnchorRaceTests(common.WS):
    def test_two_processes_append_to_one_anchor_without_forking_the_chain(self):
        anchor = self.tmp / "outside" / "anchor.jsonl"
        anchor.parent.mkdir()
        go = self.tmp / "go.flag"
        procs, roots = [], []
        for k in range(2):
            root = self.tmp / ("wsp%d" % k)
            root.mkdir()
            paper = root / "paper.tex"
            paper.write_bytes(self.TEX.encode("utf-8"))
            roots.append(root)
            procs.append(subprocess.Popen([sys.executable, "-c", CHILD, str(root), str(paper), str(anchor),
                                           str(go), "12"], stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        time.sleep(1.0)                      # both children are polling for the start flag
        go.write_text("go")
        for p in procs:
            out, err = p.communicate(timeout=180)
            self.assertEqual(p.returncode, 0, (out, err))
        ws = Workspace(str(roots[0]), anchor=str(anchor))
        entries = ws.read_anchor()                       # raises UsageError on a forked / unchained record
        self.assertEqual(len(entries), 2 * 13)           # init + 12 commits, per workspace
        prevs = [e["prev_line_sha256"] for e in entries]
        self.assertEqual(len(set(prevs)), len(prevs), "two records share a parent: the chain forked")
        for r in roots:
            w = Workspace(str(r), anchor=str(anchor))
            v = w.verify_anchor(require_head=True)
            self.assertEqual(v["errors"], [], v)
            self.assertTrue(v["fresh"])
            self.assertTrue(w.anchor_fresh())
            self.assertEqual(w.integrity_report(require_head=True)["errors"], [])
        self.assertTrue(Path(str(anchor) + ".lock").exists(), "separate lock file next to the anchor")

    def test_lock_file_is_separate_from_the_workspace_lock(self):
        self.init()
        anchor = self.tmp / "outside" / "a.jsonl"
        ws = Workspace(str(self.ws))
        ws.write_anchor(str(anchor))
        self.assertTrue((Path(str(anchor) + ".lock")).exists())
        self.assertNotEqual(str(ws.p("lock")), str(anchor) + ".lock")


class AnchorFreshnessTests(common.WS):
    def setUp(self):
        super().setUp()
        self.anchor = self.tmp / "outside" / "anchor.jsonl"
        self.init()

    def commit(self):
        ws = Workspace(str(self.ws))
        with ws.tx() as tx:
            i = tx.alloc("I")
            tx.write_text("check_plan", "plan %s" % i)
            tx.commit("fresh", "issue", i)

    def test_no_anchor_is_never_fresh(self):
        ws = Workspace(str(self.ws))
        self.assertFalse(ws.anchor_fresh())
        v = ws.verify_anchor()
        self.assertFalse(v["anchored"])
        self.assertFalse(v["fresh"])

    def test_anchor_behind_head_fails_when_the_head_is_required(self):
        ws = Workspace(str(self.ws))
        ws.write_anchor(str(self.anchor))
        self.commit()                                    # head moves on, no anchor configured on that commit
        v = Workspace(str(self.ws)).verify_anchor(str(self.anchor))
        self.assertEqual(v["errors"], [])                # ordinary verification still passes (old behaviour)
        self.assertFalse(v["fresh"])
        v2 = Workspace(str(self.ws)).verify_anchor(str(self.anchor), require_head=True)
        self.assertTrue(any("stale" in e for e in v2["errors"]), v2)
        self.assertEqual(v2["head_seq"], v2["anchor_seq"] + 1)
        self.assertFalse(Workspace(str(self.ws)).anchor_fresh(str(self.anchor)))
        self.assertTrue(Workspace(str(self.ws)).integrity_report(str(self.anchor), require_head=True)["errors"])
        w = Workspace(str(self.ws))
        w.write_anchor(str(self.anchor))
        self.assertTrue(w.anchor_fresh(str(self.anchor)))
        self.assertEqual(w.verify_anchor(str(self.anchor), require_head=True)["errors"], [])

    def test_workspace_without_an_entry_is_not_fresh(self):
        other = self.tmp / "other"
        other.mkdir()
        (other / "paper.tex").write_bytes(self.TEX.encode("utf-8"))
        freeze_mod.init_workspace(Workspace(str(other)), str(other / "paper.tex"))
        Workspace(str(other)).write_anchor(str(self.anchor))
        ws = Workspace(str(self.ws))
        v = ws.verify_anchor(str(self.anchor), require_head=True)
        self.assertFalse(v["fresh"])
        self.assertTrue(v["errors"])

    def test_auto_anchoring_keeps_it_fresh(self):
        ws = Workspace(str(self.ws), anchor=str(self.anchor))
        with ws.tx() as tx:
            i = tx.alloc("I")
            tx.write_text("check_plan", "p")
            tx.commit("auto", "issue", i)
        self.assertTrue(ws.anchor_fresh())


if __name__ == "__main__":
    unittest.main()
