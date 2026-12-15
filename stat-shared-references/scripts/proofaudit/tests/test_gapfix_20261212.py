"""2026-12-12 gap fix found on a real post-repair run:

6. a repair placed next to the defect rather than on it (a convention stated before the theorem, not in the theorem
   the issue was recorded on) could never close by location, because the change had to touch the issue's recorded
   location and the CLI cannot move an issue. issue-close now takes --fix-location PATH:LO-HI with --baseline: the
   change must touch the declared repair site, read in the line numbers of the hash-checked pre-fix copy of PATH,
   and the closure records both the issue's location and the repair site (basis "repair_site").
"""
import json
import unittest

try:
    import common
    import test_gapfix_20261210 as t10
except ImportError:
    from . import common
    from . import test_gapfix_20261210 as t10

_issue, _line = t10._issue, t10._line


class RepairSiteCloseTests(common.WS):
    TEX = t10.TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem = self.uid("lem:id")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("gate.json", {"unit_id": self.lem, "canonical": common.CANONICAL}))
        self.review("statement-gate", self.lem)
        self.snap = None

    def _snapshot(self):
        self.snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.baseline = self.scratch / "paper_prefix.tex"
        self.baseline.write_bytes(self.paper.read_bytes())

    _issue_at = t10.LocationCloseTests._issue_at
    _unit_review = t10.LocationCloseTests._unit_review
    _repair_and_review = t10.LocationCloseTests._repair_and_review

    def _off_site_issue(self):
        """an issue recorded on the i.i.d. line; the repair below rewrites the prose line instead"""
        other = self._issue_at(_line(t10.TEX, "i.i.d."), "b.json")
        self._snapshot()
        cid, did = self._repair_and_review(other)
        return other, cid, did, "paper.tex:%d" % _line(t10.TEX, t10.PROSE)

    def test_repair_site_closes_and_records_both_places(self):
        iid, cid, did, site = self._off_site_issue()
        out = self.ok("issue-close", "--issue-id", iid, "--review-call", cid, "--diff-id", did,
                      "--baseline", str(self.baseline), "--fix-location", site)
        self.assertEqual(out["state"], "CLOSED")
        cb = _issue(self, iid)["closed_by"]
        self.assertEqual(cb["basis"], "repair_site")
        self.assertEqual(cb["location"]["line_start"], _line(t10.TEX, "i.i.d."))
        self.assertEqual(cb["repair_site"], {"path": "paper.tex", "line_start": _line(t10.TEX, t10.PROSE),
                                             "line_end": _line(t10.TEX, t10.PROSE)})
        self.assertIn("commutative ring", cb["hunks"][0]["added"])
        last = _issue(self, iid)["history"][-1]
        self.assertEqual((last["basis"], last["repair_site"]["path"]), ("repair_site", "paper.tex"))

    def test_repair_site_must_be_changed(self):
        iid, cid, did, _ = self._off_site_issue()
        code, out = self.run_cli("issue-close", "--issue-id", iid, "--review-call", cid, "--diff-id", did,
                                 "--baseline", str(self.baseline), "--fix-location", "paper.tex:1-2")
        self.assertEqual(code, 1, out)
        self.assertIn("declared repair site", json.dumps(out))
        self.assertEqual(_issue(self, iid)["state"], "FIXED_PENDING_REAUDIT")

    def test_repair_site_needs_a_baseline(self):
        iid, cid, did, site = self._off_site_issue()
        code, out = self.run_cli("issue-close", "--issue-id", iid, "--review-call", cid, "--diff-id", did,
                                 "--fix-location", site)
        self.assertNotEqual(code, 0, out)
        self.assertIn("--baseline", json.dumps(out))
        self.assertEqual(_issue(self, iid)["state"], "FIXED_PENDING_REAUDIT")

    def test_malformed_or_foreign_site_is_refused(self):
        iid, cid, did, _ = self._off_site_issue()
        for spec, needle in (("paper.tex", "PATH:LO-HI"), ("paper.tex:5-3", "LO <= HI"),
                             ("other.tex:3", "not a frozen source"), ("paper.tex:9000", "past the end")):
            code, out = self.run_cli("issue-close", "--issue-id", iid, "--review-call", cid, "--diff-id", did,
                                     "--baseline", str(self.baseline), "--fix-location", spec)
            self.assertNotEqual(code, 0, (spec, out))
            self.assertIn(needle, json.dumps(out), spec)
        self.assertEqual(_issue(self, iid)["state"], "FIXED_PENDING_REAUDIT")

    def test_plain_baseline_still_checks_the_recorded_location(self):
        iid, cid, did, _ = self._off_site_issue()
        code, out = self.run_cli("issue-close", "--issue-id", iid, "--review-call", cid, "--diff-id", did,
                                 "--baseline", str(self.baseline))
        self.assertEqual(code, 1, out)
        self.assertIn("the issue's recorded location", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
