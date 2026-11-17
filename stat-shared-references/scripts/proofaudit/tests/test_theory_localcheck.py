"""theory_logic block of the local check: schema validation and route/registry/stage cross-checks."""
import copy
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from proofaudit import localcheck  # noqa: E402
from proofaudit.theory import registry as R, routing as T  # noqa: E402

SEM = "sha256:" + "c" * 64
PSEM = "sha256:" + "d" * 64
TEXT = (r"\begin{theorem} By the central limit theorem and Slutsky's theorem, "
        r"$\sqrt n(\bar X_n-\mu)/\sigma\to N(0,1)$ in distribution.\end{theorem}")


class FakeWs:
    def __init__(self, docs):
        self.docs = docs

    def read_json(self, name, **kw):
        return self.docs.get(name)


class TheoryLocalCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = R.load_registry()
        cls.route = T.route_unit(TEXT, cls.reg)
        top = cls.route["candidates"][0]["pattern_id"]
        cls.top = top
        acts = [{"pattern_id": top, "activation": "REQUIRED", "trigger_refs": cls.route["candidates"][0]["trigger_refs"]}]
        cls.doc = T.build_route_doc("U-0001", SEM, PSEM, cls.reg, cls.route, acts)
        cls.stage_ids = sorted(cls.reg.stages)

    def cur(self):
        return {"statement_semantic_sha256": SEM, "proof_semantic_sha256": PSEM, "proof_sha256": "sha256:" + "e" * 64}

    def tl(self, status="PASS", stages=None):
        stages = stages if stages is not None else [{"stage_id": "L20_USEPOINT", "status": status, "blocked_by": [],
                                                    "precondition_results": [], "probe_ids": []}]
        return {"schema_version": "1", "registry_sha256": self.reg.registry_sha256, "route_sha256": self.doc["route_sha256"],
                "probe_bundle_sha256": None, "pattern_ids": list(self.doc["required_pattern_ids"]), "stages": stages}

    def probs(self, tl, status, route=None):
        ws = FakeWs({"theory_route": route if route is not None else self.doc})
        chk = {"theory_logic": tl, "verification_status": status}
        return localcheck.theory_problems(ws, "U-0001", chk, self.cur())

    def test_schema_ok_and_rejects_unknown(self):
        self.assertEqual(localcheck.validate_theory_logic(self.tl()), [])
        bad = self.tl()
        bad["extra"] = 1
        self.assertTrue(localcheck.validate_theory_logic(bad))
        bad = self.tl()
        bad["stages"][0]["status"] = "MAYBE"
        self.assertTrue(localcheck.validate_theory_logic(bad))
        bad = self.tl()
        bad["stages"][0]["probe_ids"] = ["nope"]
        self.assertTrue(localcheck.validate_theory_logic(bad))

    def test_established_needs_support(self):
        t = self.tl()
        t["stages"][0]["precondition_results"] = [{"pattern_id": self.top, "variant_id": "v", "hypothesis_set_id": "s",
                                                   "hypothesis_id": "h", "status": "ESTABLISHED", "support_refs": []}]
        self.assertTrue(localcheck.validate_theory_logic(t))

    def test_absent_theory_logic_accepted(self):
        self.assertEqual(localcheck.theory_problems(FakeWs({}), "U-0001", {}, self.cur()), [])

    def test_sound_block_verified(self):
        self.assertEqual(self.probs(self.tl("PASS"), "VERIFIED"), [])

    def test_route_missing_or_stale(self):
        ws = FakeWs({})
        self.assertTrue(localcheck.theory_problems(ws, "U-0001", {"theory_logic": self.tl()}, self.cur()))
        stale = copy.deepcopy(self.doc)
        stale["route_sha256"] = "sha256:" + "0" * 64
        self.assertTrue(any("stale route" in e for e in self.probs(self.tl(), "VERIFIED", stale)))

    def test_statement_or_proof_change_makes_route_stale(self):
        ws = FakeWs({"theory_route": self.doc})
        for key in ("statement_semantic_sha256", "proof_semantic_sha256"):
            cur = self.cur()
            cur[key] = "sha256:" + "9" * 64
            errs = localcheck.theory_problems(ws, "U-0001", {"theory_logic": self.tl(), "verification_status": "VERIFIED"}, cur)
            self.assertTrue(errs, key)

    def test_pattern_ids_must_equal_required(self):
        t = self.tl()
        t["pattern_ids"] = []
        self.assertTrue(any("REQUIRED" in e for e in self.probs(t, "VERIFIED")))

    def test_status_rules(self):
        self.assertTrue(self.probs(self.tl("FAIL"), "VERIFIED"))          # FAIL cannot be passing
        self.assertTrue(self.probs(self.tl("CONDITIONAL"), "VERIFIED"))   # needs CONDITIONALLY_VERIFIED
        self.assertEqual(self.probs(self.tl("CONDITIONAL"), "CONDITIONALLY_VERIFIED"), [])
        self.assertTrue(self.probs(self.tl("PASS"), "CONDITIONALLY_VERIFIED"))
        self.assertEqual(self.probs(self.tl("FAIL"), "GAP_FOUND"), [])
        self.assertTrue(self.probs(self.tl("PASS"), "GAP_FOUND"))
        self.assertTrue(self.probs(self.tl("UNRESOLVED"), "VERIFIED"))    # forces NOT_CHECKED
        self.assertTrue(self.probs(self.tl("BLOCKED"), "CONDITIONALLY_VERIFIED"))

    def test_blocked_by_must_match_derived(self):
        a, b = "L20_USEPOINT", "L40_RATE"
        stages = [{"stage_id": a, "status": "FAIL", "blocked_by": [], "precondition_results": [], "probe_ids": []},
                  {"stage_id": b, "status": "BLOCKED", "blocked_by": [], "precondition_results": [], "probe_ids": []}]
        errs = self.probs(self.tl(stages=stages), "GAP_FOUND")
        self.assertTrue(any("blocked_by" in e for e in errs))
        derived = R.derive_blocked_by({a: "FAIL", b: "BLOCKED"}, self.reg)
        stages[1]["blocked_by"] = derived[b]
        self.assertFalse(any("blocked_by" in e for e in self.probs(self.tl(stages=stages), "GAP_FOUND")))

    def test_unknown_stage_and_stale_registry(self):
        stages = [{"stage_id": "L99_NOPE", "status": "PASS", "blocked_by": [], "precondition_results": [], "probe_ids": []}]
        self.assertTrue(any("unknown stage" in e for e in self.probs(self.tl(stages=stages), "VERIFIED")))
        t = self.tl()
        t["registry_sha256"] = "sha256:" + "1" * 64
        self.assertTrue(any("stale registry" in e for e in self.probs(t, "VERIFIED")))

    def test_possible_activation_blocks(self):
        d = copy.deepcopy(self.doc)
        d["unresolved_possible"] = ["TEST.WILKS.REGULAR"]
        self.assertTrue(any("POSSIBLE" in e for e in self.probs(self.tl(), "VERIFIED", d)))

    def test_probe_bundle_must_match(self):
        t = self.tl()
        t["probe_bundle_sha256"] = "sha256:" + "2" * 64
        ws = FakeWs({"theory_route": self.doc, "theory_probe_bundle": {"probe_bundle_sha256": "sha256:" + "3" * 64}})
        errs = localcheck.theory_problems(ws, "U-0001", {"theory_logic": t, "verification_status": "VERIFIED"}, self.cur())
        self.assertTrue(any("probe bundle" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
