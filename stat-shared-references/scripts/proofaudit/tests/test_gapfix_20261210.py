"""2026-12-10 gap fix found on a real post-repair run:

5. a repair made outside the unit's statement and proof (prose next to it, a remark, the text of another unit) could
   never close, because issue-close required the unit itself to change. It now closes by location: the pre-fix copy
   of the file comes in as --baseline, counts only with the hash the baseline snapshot recorded, and the change from
   it must touch the issue's recorded location.
"""
import json
import unittest

try:
    import common
except ImportError:
    from . import common

PROSE = "The identity holds over every field."
TEX = common.CLEAN_TEX.replace("Expand the square.\n\\end{proof}\n",
                               "Expand the square.\n\\end{proof}\n%s\n" % PROSE)


def _set_state(t, iid, state):
    return t.run_cli("record", "--kind", "issue-state", "--input",
                     t.inbox("st-%s-%s.json" % (iid, state), {"issue_id": iid, "state": state}))


def _issue(t, iid):
    issues = json.loads((t.ws / "audit/06_reports/issues.json").read_text(encoding="utf-8"))["issues"]
    return next(i for i in issues if i["issue_id"] == iid)


def _line(text, needle):
    return next(n for n, ln in enumerate(text.split("\n"), 1) if needle in ln)


class LocationCloseTests(common.WS):
    TEX = TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("gate.json", {"unit_id": self.lem, "canonical": common.CANONICAL}))
        self.review("statement-gate", self.lem)        # gated before the baseline, so its canonical stays put
        self.iid = self._issue_at(_line(TEX, PROSE), "a.json")
        self.snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.baseline = self.scratch / "paper_prefix.tex"
        self.baseline.write_bytes(self.paper.read_bytes())

    def _issue_at(self, line, name):
        loc = {"path": "paper.tex", "line_start": line, "line_end": line}
        return self.ok("record", "--kind", "issue", "--input",
                       self.inbox(name, common.issue_sub(self.lem, a="UNCLEAR", location=loc)))["issue_id"]

    def _unit_review(self):
        state = json.loads((self.ws / "audit/state/RESULTS.json").read_text(encoding="utf-8"))["results"][self.lem][
            "workflow_state"]
        if state == "STALE":
            self.ok("advance", "--unit-id", self.lem, "--to", "GATE_PASSED")
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKING")
        self.local_check(self.lem)
        self.ok("advance", "--unit-id", self.lem, "--to", "CHECKED")
        return self.review("unit-review", self.lem, "ACCEPT")

    def _repair_and_review(self, *iids, old=b"over every field", new=b"in every commutative ring"):
        for iid in iids:
            self.assertEqual(_set_state(self, iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(old, new))
        self.ok("freeze", "--new-revision")
        cid = self._unit_review()
        return cid, self.ok("diff-record", "--from", self.snap)["diff_id"]

    def test_prose_repair_needs_a_baseline(self):
        cid, did = self._repair_and_review(self.iid)
        code, out = self.run_cli("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", did)
        self.assertEqual(code, 1, out)
        self.assertIn("--baseline", json.dumps(out))
        self.assertEqual(_issue(self, self.iid)["state"], "FIXED_PENDING_REAUDIT")

    def test_prose_repair_closes_by_location(self):
        cid, did = self._repair_and_review(self.iid)
        out = self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", did,
                      "--baseline", str(self.baseline))
        self.assertEqual(out["state"], "CLOSED")
        cb = _issue(self, self.iid)["closed_by"]
        self.assertEqual(cb["basis"], "location")
        self.assertIn("over every field", cb["hunks"][0]["removed"])
        self.assertIn("commutative ring", cb["hunks"][0]["added"])
        self.assertEqual(_issue(self, self.iid)["history"][-1]["basis"], "location")

    def test_baseline_must_match_the_snapshot_hash(self):
        cid, did = self._repair_and_review(self.iid)
        self.baseline.write_bytes(self.baseline.read_bytes().replace(b"every field", b"every ring"))
        code, out = self.run_cli("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", did,
                                 "--baseline", str(self.baseline))
        self.assertEqual(code, 1, out)
        self.assertIn("normalized hash", json.dumps(out))

    def test_change_elsewhere_does_not_close(self):
        other = self._issue_at(_line(TEX, "i.i.d."), "b.json")
        cid, did = self._repair_and_review(other)
        code, out = self.run_cli("issue-close", "--issue-id", other, "--review-call", cid, "--diff-id", did,
                                 "--baseline", str(self.baseline))
        self.assertEqual(code, 1, out)
        self.assertIn("no change inside", json.dumps(out))

    def test_baseline_path_must_be_absolute(self):
        cid, did = self._repair_and_review(self.iid)
        code, out = self.run_cli("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", did,
                                 "--baseline", "paper_prefix.tex")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(_issue(self, self.iid)["state"], "FIXED_PENDING_REAUDIT")

    def test_unit_change_still_closes_without_baseline(self):
        cid, did = self._repair_and_review(self.iid, old=b"Expand the square.",
                                           new=b"Expand the square and collect terms.")
        out = self.ok("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", did)
        self.assertEqual(_issue(self, self.iid)["closed_by"]["basis"], "unit")
        self.assertEqual(out["state"], "CLOSED")

    def test_explicit_baseline_is_not_bypassed_by_a_unit_change(self):
        cid, did = self._repair_and_review(self.iid, old=b"Expand the square.",
                                           new=b"Expand the square and collect terms.")
        code, out = self.run_cli("issue-close", "--issue-id", self.iid, "--review-call", cid, "--diff-id", did,
                                 "--baseline", str(self.baseline))
        self.assertEqual(code, 1, out)
        self.assertIn("no change inside", json.dumps(out))
        self.assertEqual(_issue(self, self.iid)["state"], "FIXED_PENDING_REAUDIT")


if __name__ == "__main__":
    unittest.main()
