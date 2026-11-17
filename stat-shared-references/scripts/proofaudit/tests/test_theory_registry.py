"""Theory-pattern registry: shipped data, overlay fail-closed rules, validation, stage propagation, CLI."""
import contextlib
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from proofaudit import cli  # noqa: E402
from proofaudit.codec import normalize_newlines, sha256_bytes  # noqa: E402
from proofaudit.registry import ENUMS, SHARED_DIR  # noqa: E402
from proofaudit.theory import registry as R  # noqa: E402

DATA = SHARED_DIR / "theory-patterns"
EXPECTED_IDS = """CORE.QUANTIFIER_SCOPE CORE.DOMAIN_BOUNDARY CORE.THEOREM_USEPOINT PROB.CONVERGENCE_MODES_UI PROB.LLN
PROB.CLT.LINDEBERG_LYAPUNOV PROB.CMT_SLUTSKY_DELTA PROB.CONDITIONAL_EXPECTATION_STOPPING
EST.MLE.EXISTENCE_IDENTIFICATION EST.MLE.CONSISTENCY_WALD EST.MLE.ASYMPTOTIC_NORMALITY EST.MZ_GMM.LINEARIZATION
EST.USTAT.HOEFFDING DEC.SUFFICIENCY_COMPLETE_RB_LS DEC.CRAMER_RAO.REGULARITY TEST.NEYMAN_PEARSON TEST.UMP_UMPU_MLR
TEST.WILKS.REGULAR TEST.LAN_CONTIGUITY_LECAM3 INFER.COVERAGE_UNIFORM_POSTSELECTION RESAMPLE.BOOTSTRAP_SUBSAMPLING
EP.GC_DONSKER_ENTROPY SEMI.IF_EFFICIENCY_CROSSFIT DEP.MIXING_MARTINGALE_MARKOV HD.SPARSE_ORACLE_DEBIASED""".split()
SET_COUNTS = {"CORE.QUANTIFIER_SCOPE": 1, "CORE.DOMAIN_BOUNDARY": 1, "CORE.THEOREM_USEPOINT": 1,
              "PROB.CONVERGENCE_MODES_UI": 3, "PROB.LLN": 3, "PROB.CLT.LINDEBERG_LYAPUNOV": 3,
              "PROB.CMT_SLUTSKY_DELTA": 3, "PROB.CONDITIONAL_EXPECTATION_STOPPING": 3,
              "EST.MLE.EXISTENCE_IDENTIFICATION": 3, "EST.MLE.CONSISTENCY_WALD": 2,
              "EST.MLE.ASYMPTOTIC_NORMALITY": 2, "EST.MZ_GMM.LINEARIZATION": 3, "EST.USTAT.HOEFFDING": 2,
              "DEC.SUFFICIENCY_COMPLETE_RB_LS": 3, "DEC.CRAMER_RAO.REGULARITY": 2, "TEST.NEYMAN_PEARSON": 1,
              "TEST.UMP_UMPU_MLR": 2, "TEST.WILKS.REGULAR": 2, "TEST.LAN_CONTIGUITY_LECAM3": 2,
              "INFER.COVERAGE_UNIFORM_POSTSELECTION": 3, "RESAMPLE.BOOTSTRAP_SUBSAMPLING": 3,
              "EP.GC_DONSKER_ENTROPY": 3, "SEMI.IF_EFFICIENCY_CROSSFIT": 3, "DEP.MIXING_MARTINGALE_MARKOV": 4,
              "HD.SPARSE_ORACLE_DEBIASED": 3}
FORBIDDEN_NAME = "BD" + "FFM"


def local_pattern(pid, **over):
    rec = {
        "id": pid, "version": 1, "module": "local", "title": "Local test pattern", "stage_ids": ["L20_USEPOINT"],
        "triggers": {"keywords": ["widget estimator"], "latex_features": [], "negative_signals": []},
        "variants": [{"variant_id": "V_ONE", "theorem_family": "test family", "hypothesis_sets": [
            {"set_id": "S1", "all_of": [{"id": "S1.H1", "text": "the widget is smooth", "use_point_required": True,
                                         "probe": "boundary_scan"}]}]}],
        "failure_modes": [{"id": "FM_ONE", "description": "the widget is not smooth", "category": "UNMET_HYPOTHESIS",
                           "axis_a_candidates": ["UNJUSTIFIED"]}],
        "probes": ["boundary_scan"], "impact_questions": ["Is the widget smooth?"],
        "references": [{"file": "modules/local.md", "anchor": pid}],
    }
    rec.update(over)
    return rec


def write_overlay(root, namespace="ACME", patterns=None, extra_files=None, tamper=None, manifest_extra=None):
    """Write a valid overlay under root, then apply optional modifications. Returns the manifest dict."""
    root = Path(root)
    (root / "modules").mkdir(parents=True, exist_ok=True)
    pid = "LOCAL.%s.WIDGET" % namespace
    patterns = patterns if patterns is not None else [local_pattern(pid)]
    texts = {"patterns.json": json.dumps({"schema_version": 1, "patterns": patterns}, indent=2),
             "modules/local.md": "# Local\n\n## %s\n\nnotes\n" % pid}
    texts.update(extra_files or {})
    files = {}
    for rel, t in texts.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(t.encode("utf-8"))
        files[rel] = sha256_bytes(normalize_newlines(t).encode("utf-8"))
    manifest = {"schema_version": 1, "namespace": namespace, "files": files}
    manifest.update(manifest_extra or {})
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if tamper:
        tamper(root)
    return manifest


class ShippedRegistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = R.load_registry()

    def test_exactly_25_ids_and_no_errors(self):
        self.assertEqual(sorted(self.reg.patterns), sorted(EXPECTED_IDS))
        self.assertEqual(len(EXPECTED_IDS), 25)
        self.assertEqual(R.validate(self.reg), [])
        self.assertTrue(all(o == "shared" for o in self.reg.origins.values()))
        self.assertIsNone(self.reg.overlay_sha256)
        self.assertRegex(self.reg.registry_sha256, r"^sha256:[0-9a-f]{64}$")

    def test_hypothesis_set_counts(self):
        got = {pid: sum(len(v["hypothesis_sets"]) for v in p["variants"]) for pid, p in self.reg.patterns.items()}
        self.assertEqual(got, SET_COUNTS)

    def test_no_severity_and_every_reference_resolves(self):
        for pid, p in self.reg.patterns.items():
            self.assertNotIn("severity", json.dumps(p).lower().replace("axis_a", ""), pid)
            for ref in p["references"]:
                text = (DATA / ref["file"]).read_text(encoding="utf-8")
                self.assertIn("## " + ref["anchor"] + "\n", text)
        for f in (DATA / "modules").glob("*.md"):
            self.assertLessEqual(len(f.read_text(encoding="utf-8").splitlines()), 60, f.name)

    def test_failure_modes_use_known_categories(self):
        cats = set(ENUMS["issue_categories_known"])
        for p in self.reg.patterns.values():
            for fm in p["failure_modes"]:
                self.assertTrue(fm["category"] is None or fm["category"] in cats, fm)

    def test_stages_dag_and_claim_types(self):
        st = self.reg.stages
        for needed in ("L00_CONTRACT", "L10_DOMAIN", "L11_DEFINEDNESS", "L12_IDENTIFIABILITY", "L13_EXTERNAL_INPUTS",
                       "L20_USEPOINT", "L21_EXCHANGE", "L22_EVENT_BUDGET", "L23_MODE_QUANTIFIER", "L30_CONSISTENCY",
                       "L40_RATE", "L50_LIMIT_LAW", "L60_VARIANCE_INTERVAL", "L70_UNIFORMITY", "L80_OPTIMALITY",
                       "X_BOUNDARY", "X_SCALE", "X_EVENT"):
            self.assertIn(needed, st)
        for ct, lst in self.reg.claim_types.items():
            self.assertTrue(set(lst) <= set(st), ct)

    def test_no_project_names_in_shared_data(self):
        for f in DATA.rglob("*"):
            if f.is_file():
                self.assertNotIn(FORBIDDEN_NAME.lower(), f.read_text(encoding="utf-8").lower(), str(f))
        for f in Path(__file__).parent.glob("test_theory_*.py"):
            self.assertNotIn(FORBIDDEN_NAME.lower(), f.read_text(encoding="utf-8").lower(), str(f))

    def test_deterministic_reload(self):
        a, b = R.load_registry(), R.load_registry()
        self.assertEqual(a.registry_sha256, b.registry_sha256)
        self.assertEqual(json.dumps(a.patterns, sort_keys=True), json.dumps(b.patterns, sort_keys=True))

    def test_schema_file_matches_validator_enums(self):
        schema = json.loads((DATA / "patterns.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["definitions"]["probe_id"]["enum"], ENUMS["theory_probe_id"])
        self.assertIn("references", schema["definitions"]["pattern"]["required"])
        self.assertFalse(schema["definitions"]["pattern"]["additionalProperties"])


class ValidateMutations(unittest.TestCase):
    def setUp(self):
        self.reg = R.load_registry()
        self.reg.patterns = copy.deepcopy(self.reg.patterns)
        self.reg.stages = copy.deepcopy(self.reg.stages)

    def errs(self):
        return R.validate(self.reg)

    def test_duplicate_hypothesis_id(self):
        sets = self.reg.patterns["PROB.LLN"]["variants"][0]["hypothesis_sets"]
        sets[1]["all_of"][0]["id"] = sets[0]["all_of"][0]["id"]
        self.assertTrue(any("duplicate hypothesis id" in e for e in self.errs()))

    def test_unknown_probe_and_category_and_axis(self):
        p = self.reg.patterns["PROB.LLN"]
        p["probes"].append("made_up_probe")
        p["failure_modes"][0]["category"] = "NOT_A_CATEGORY"
        p["failure_modes"][0]["axis_a_candidates"] = ["BOGUS"]
        e = " | ".join(self.errs())
        self.assertIn("unknown probe", e)
        self.assertIn("unknown category", e)
        self.assertIn("unknown axis A", e)

    def test_lowercase_id_and_bad_anchor_and_missing_file(self):
        self.reg.patterns["PROB.LLN"]["references"] = [{"file": "modules/probability.md", "anchor": "NO.SUCH"}]
        self.reg.patterns["CORE.DOMAIN_BOUNDARY"]["references"] = [{"file": "modules/missing.md", "anchor": "x"}]
        self.reg.patterns["CORE.THEOREM_USEPOINT"]["references"] = [{"file": "../x.md", "anchor": "x"}]
        rec = self.reg.patterns.pop("PROB.CMT_SLUTSKY_DELTA")
        rec["id"] = "prob.cmt"
        self.reg.patterns["prob.cmt"] = rec
        e = " | ".join(self.errs())
        self.assertIn("is not a heading", e)
        self.assertIn("does not exist", e)
        self.assertIn("must be modules/<name>.md", e)
        self.assertIn("prob.cmt", e)

    def test_unknown_stage_hypothesis_probe_not_in_pattern_probes(self):
        p = self.reg.patterns["PROB.LLN"]
        p["stage_ids"].append("L99_NOPE")
        p["probes"] = ["quantifier_diff"]
        p["variants"][0]["hypothesis_sets"][0]["all_of"][0]["probe"] = "rate_ledger"
        e = " | ".join(self.errs())
        self.assertIn("unknown stage id", e)
        self.assertIn("not listed in the pattern's probes", e)

    def test_severity_field_rejected(self):
        self.reg.patterns["PROB.LLN"]["severity"] = "S1"
        self.assertTrue(any("unknown field 'severity'" in e for e in self.errs()))

    def test_stage_cycle_detected(self):
        self.reg.stages["L00_CONTRACT"]["depends_on"] = ["L80_OPTIMALITY"]
        self.assertTrue(any("cycle" in e for e in self.errs()))

    def test_cross_cutting_cannot_have_dependents(self):
        self.reg.stages["L40_RATE"]["depends_on"].append("X_SCALE")
        self.assertTrue(any("cross-cutting" in e for e in self.errs()))


class OverlayFailClosed(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="theory_overlay_")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.root = self.tmp / "ov"

    def load(self):
        return R.load_registry(None, str(self.root))

    def assertFails(self, needle):
        with self.assertRaises(R.TheoryRegistryError) as cm:
            self.load()
        text = " | ".join(cm.exception.errors) + " " + cm.exception.message
        self.assertIn(needle, text)
        return cm.exception

    def test_valid_overlay_loads_and_hashes(self):
        write_overlay(self.root)
        reg = self.load()
        self.assertIn("LOCAL.ACME.WIDGET", reg.patterns)
        self.assertEqual(reg.origins["LOCAL.ACME.WIDGET"], "local")
        self.assertRegex(reg.overlay_sha256, r"^sha256:[0-9a-f]{64}$")
        self.assertNotEqual(reg.registry_sha256, R.load_registry().registry_sha256)
        self.assertEqual(reg.registry_sha256, self.load().registry_sha256)
        self.assertEqual(len(R.load_registry().patterns) + 1, len(reg.patterns))

    def test_crlf_overlay_still_matches_manifest(self):
        write_overlay(self.root)
        p = self.root / "modules" / "local.md"
        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
        self.assertIn("LOCAL.ACME.WIDGET", self.load().patterns)

    def test_id_collision_with_shared(self):
        write_overlay(self.root, patterns=[local_pattern("PROB.LLN", references=[
            {"file": "modules/local.md", "anchor": "PROB.LLN"}])])
        self.assertFails("collides")

    def test_bad_prefix(self):
        write_overlay(self.root, patterns=[local_pattern("OTHER.WIDGET", references=[
            {"file": "modules/local.md", "anchor": "LOCAL.ACME.WIDGET"}])])
        self.assertFails("must start with LOCAL.ACME.")

    def test_wrong_namespace_prefix(self):
        write_overlay(self.root, namespace="ACME", patterns=[local_pattern("LOCAL.OTHER.WIDGET", references=[
            {"file": "modules/local.md", "anchor": "LOCAL.ACME.WIDGET"}])])
        self.assertFails("must start with LOCAL.ACME.")

    def test_traversal_in_manifest(self):
        write_overlay(self.root)
        man = json.loads((self.root / "manifest.json").read_text(encoding="utf-8"))
        man["files"]["../outside.md"] = "sha256:" + "0" * 64
        (self.root / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
        self.assertFails("disallowed path")

    def test_traversal_in_reference(self):
        write_overlay(self.root, patterns=[local_pattern("LOCAL.ACME.WIDGET", references=[
            {"file": "modules/../../patterns.json", "anchor": "x"}])])
        self.assertFails("must be modules/<name>.md")

    def test_absolute_reference_rejected(self):
        write_overlay(self.root, patterns=[local_pattern("LOCAL.ACME.WIDGET", references=[
            {"file": str(self.tmp / "x.md"), "anchor": "x"}])])
        self.assertFails("must be modules/<name>.md")

    def test_relative_overlay_path_rejected(self):
        write_overlay(self.root)
        with self.assertRaises(R.TheoryRegistryError):
            R.load_registry(None, "ov")

    def test_unknown_probe_fatal(self):
        bad = local_pattern("LOCAL.ACME.WIDGET", probes=["mi_pooling"])
        write_overlay(self.root, patterns=[bad])
        self.assertFails("unknown probe")

    def test_unknown_category_fatal(self):
        bad = local_pattern("LOCAL.ACME.WIDGET")
        bad["failure_modes"][0]["category"] = "NOT_A_CATEGORY"
        write_overlay(self.root, patterns=[bad])
        self.assertFails("unknown category")

    def test_unknown_stage_fatal(self):
        write_overlay(self.root, patterns=[local_pattern("LOCAL.ACME.WIDGET", stage_ids=["L99_NEW"])])
        self.assertFails("unknown stage id")

    def test_executable_file_rejected(self):
        write_overlay(self.root)
        (self.root / "evil.py").write_text("print(1)\n", encoding="utf-8")
        self.assertFails("not allowed")

    def test_executable_listed_in_manifest_rejected(self):
        write_overlay(self.root, extra_files={"modules/run.py": "print(1)\n"})
        self.assertFails("not allowed")

    def test_subdirectory_rejected(self):
        write_overlay(self.root)
        (self.root / "hooks").mkdir()
        (self.root / "hooks" / "a.md").write_text("x", encoding="utf-8")
        self.assertFails("not allowed")

    def test_unlisted_file_and_hash_mismatch(self):
        write_overlay(self.root)
        (self.root / "modules" / "extra.md").write_text("# extra\n", encoding="utf-8")
        self.assertFails("not listed")
        shutil.rmtree(self.root)
        write_overlay(self.root)
        (self.root / "modules" / "local.md").write_text("# changed\n", encoding="utf-8")
        self.assertFails("hash mismatch")

    def test_manifest_shape_and_namespace(self):
        write_overlay(self.root, namespace="acme")
        self.assertFails("namespace")

    def test_symlink_rejected(self):
        write_overlay(self.root)
        target = self.tmp / "t.md"
        target.write_text("# t\n", encoding="utf-8")
        try:
            os.symlink(str(target), str(self.root / "modules" / "link.md"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not permitted here")
        self.assertFails("symlink")

    def test_missing_anchor_in_overlay_reference(self):
        write_overlay(self.root, patterns=[local_pattern("LOCAL.ACME.WIDGET", references=[
            {"file": "modules/local.md", "anchor": "NOT.THERE"}])])
        self.assertFails("is not a heading")

    def test_duplicate_json_key_rejected(self):
        write_overlay(self.root)
        (self.root / "manifest.json").write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
        with self.assertRaises(R.TheoryRegistryError):
            self.load()


class DeriveBlockedBy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = R.load_registry()

    def test_nothing_blocked_when_all_pass(self):
        st = {s: "PASS" for s in ("L00_CONTRACT", "L10_DOMAIN", "L11_DEFINEDNESS", "L12_IDENTIFIABILITY",
                                  "L13_EXTERNAL_INPUTS", "L20_USEPOINT", "L21_EXCHANGE", "L30_CONSISTENCY")}
        self.assertTrue(all(v == [] for v in R.derive_blocked_by(st, self.reg).values()))

    def test_nearest_blocker_only_and_pass_through(self):
        st = {"L11_DEFINEDNESS": "FAIL", "L12_IDENTIFIABILITY": "PASS", "L20_USEPOINT": "BLOCKED",
              "L21_EXCHANGE": "PASS", "L30_CONSISTENCY": "PASS", "L40_RATE": "NOT_APPLICABLE"}
        got = R.derive_blocked_by(st, self.reg)
        self.assertEqual(got["L11_DEFINEDNESS"], [])
        self.assertEqual(got["L12_IDENTIFIABILITY"], ["L11_DEFINEDNESS"])
        self.assertEqual(got["L20_USEPOINT"], ["L11_DEFINEDNESS"])      # through passing L12
        self.assertEqual(got["L21_EXCHANGE"], ["L20_USEPOINT"])         # nearest, not L11
        self.assertEqual(got["L30_CONSISTENCY"], ["L20_USEPOINT"])      # through passing L21 (L22/L23 absent)
        self.assertEqual(got["L40_RATE"], ["L20_USEPOINT"])

    def test_conditional_and_unresolved_block(self):
        st = {"L20_USEPOINT": "CONDITIONAL", "L21_EXCHANGE": "UNRESOLVED", "L22_EVENT_BUDGET": "PASS",
              "L30_CONSISTENCY": "PASS"}
        got = R.derive_blocked_by(st, self.reg)
        self.assertEqual(got["L21_EXCHANGE"], ["L20_USEPOINT"])
        self.assertEqual(got["L22_EVENT_BUDGET"], ["L20_USEPOINT"])
        # L30 reaches L21 (UNRESOLVED) directly and L20 (CONDITIONAL) through the passing L22
        self.assertEqual(got["L30_CONSISTENCY"], ["L20_USEPOINT", "L21_EXCHANGE"])

    def test_skipped_stages_are_transparent(self):
        # finite-sample sub-graph without L30: L40 sees the L2x blockers directly
        st = {"L21_EXCHANGE": "FAIL", "L22_EVENT_BUDGET": "PASS", "L40_RATE": "PASS"}
        self.assertEqual(R.derive_blocked_by(st, self.reg)["L40_RATE"], ["L21_EXCHANGE"])

    def test_cross_cutting_neither_blocks_nor_is_blocked(self):
        st = {"X_BOUNDARY": "FAIL", "L20_USEPOINT": "PASS", "L11_DEFINEDNESS": "FAIL"}
        got = R.derive_blocked_by(st, self.reg)
        self.assertEqual(got["X_BOUNDARY"], [])
        self.assertEqual(got["L20_USEPOINT"], ["L11_DEFINEDNESS"])

    def test_joins_collect_several_blockers_sorted(self):
        st = {"L22_EVENT_BUDGET": "FAIL", "L23_MODE_QUANTIFIER": "UNRESOLVED", "L21_EXCHANGE": "PASS",
              "L30_CONSISTENCY": "PASS"}
        self.assertEqual(R.derive_blocked_by(st, self.reg)["L30_CONSISTENCY"],
                         ["L22_EVENT_BUDGET", "L23_MODE_QUANTIFIER"])

    def test_unknown_stage_or_status_rejected(self):
        with self.assertRaises(R.TheoryRegistryError):
            R.derive_blocked_by({"L99": "PASS"}, self.reg)
        with self.assertRaises(R.TheoryRegistryError):
            R.derive_blocked_by({"L20_USEPOINT": "MAYBE"}, self.reg)

    def test_deterministic(self):
        st = {"L11_DEFINEDNESS": "FAIL", "L20_USEPOINT": "BLOCKED"}
        self.assertEqual(json.dumps(R.derive_blocked_by(st, self.reg)), json.dumps(R.derive_blocked_by(st, self.reg)))


class RegistryCli(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_validate_ok_and_json(self):
        code, out, _ = self.run_cli(["theory-registry-validate", "--shared", str(DATA), "--json"])
        self.assertEqual(code, 0)
        doc = json.loads(out)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["pattern_count"], 25)

    def test_validate_fails_closed_on_bad_overlay(self):
        tmp = Path(tempfile.mkdtemp(prefix="theory_cli_")).resolve()
        self.addCleanup(shutil.rmtree, str(tmp), True)
        write_overlay(tmp / "ov")
        (tmp / "ov" / "evil.py").write_text("x", encoding="utf-8")
        code, out, _ = self.run_cli(["theory-registry-validate", "--shared", str(DATA), "--patterns-local",
                                     str(tmp / "ov"), "--json"])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_validate_missing_shared_dir(self):
        code, out, _ = self.run_cli(["theory-registry-validate", "--shared", str(DATA / "nope"), "--json"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
