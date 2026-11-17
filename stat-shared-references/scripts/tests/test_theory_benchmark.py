"""
Tests for theory_benchmark.py (prepare determinism, mutation hygiene, key placement,
opacity of units, scoring arithmetic, graceful exit when theory modules are missing, probe inputs
validated against the real probe runner).

Run:
    uv run python -m unittest discover -s <scripts>/tests -p "test_theory_benchmark.py"
or, from <scripts>:
    uv run python -m unittest tests.test_theory_benchmark

Nothing is written into the fixtures directory; everything goes to temp dirs.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))
import theory_benchmark as tb  # noqa: E402

SUITE = SCRIPTS.parent / "fixtures" / "theory_patterns" / "benchmark_v1"

MVP_IDS = set("""CORE.QUANTIFIER_SCOPE CORE.DOMAIN_BOUNDARY CORE.THEOREM_USEPOINT PROB.CONVERGENCE_MODES_UI PROB.LLN
PROB.CLT.LINDEBERG_LYAPUNOV PROB.CMT_SLUTSKY_DELTA PROB.CONDITIONAL_EXPECTATION_STOPPING EST.MLE.EXISTENCE_IDENTIFICATION
EST.MLE.CONSISTENCY_WALD EST.MLE.ASYMPTOTIC_NORMALITY EST.MZ_GMM.LINEARIZATION EST.USTAT.HOEFFDING DEC.SUFFICIENCY_COMPLETE_RB_LS
DEC.CRAMER_RAO.REGULARITY TEST.NEYMAN_PEARSON TEST.UMP_UMPU_MLR TEST.WILKS.REGULAR TEST.LAN_CONTIGUITY_LECAM3
INFER.COVERAGE_UNIFORM_POSTSELECTION RESAMPLE.BOOTSTRAP_SUBSAMPLING EP.GC_DONSKER_ENTROPY SEMI.IF_EFFICIENCY_CROSSFIT
DEP.MIXING_MARTINGALE_MARKOV HD.SPARSE_ORACLE_DEBIASED""".split())


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = tb.main(list(argv))
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def tree_bytes(root: Path):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class SuiteTests(unittest.TestCase):
    def test_suite_shape(self):
        specs = [tb.read_json(p) for p in sorted((SUITE / "specs").glob("*.json"))]
        self.assertEqual(len(specs), 12)
        probes = [s["probe"] for s in specs]
        self.assertEqual(set(probes), set(tb.PROBES))
        for pr in tb.PROBES:
            self.assertEqual(probes.count(pr), 2, pr)
        self.assertEqual(len({s["mutation"]["type"] for s in specs}), 12)
        for s in specs:
            self.assertIn(s["gold"]["primary"], MVP_IDS)
            self.assertTrue(set(s["gold"]["secondary"]) <= MVP_IDS)
            self.assertNotIn(s["gold"]["primary"], s["gold"]["secondary"])
            n = len(tb.read_norm(SUITE / s["template"]).splitlines())
            self.assertTrue(25 <= n <= 60, (s["case"], n))
            self.assertEqual(s["expected"]["clean"]["defect"], False)
            self.assertEqual(s["expected"]["mutated"]["defect"], True)

    def test_manifest_current(self):
        self.assertEqual(tb.read_json(SUITE / "manifest.json"), tb.build_manifest(SUITE))

    def test_each_mutation_applies_exactly_once_and_changes_hash(self):
        for p in sorted((SUITE / "specs").glob("*.json")):
            spec = tb.read_json(p)
            text = tb.read_norm(SUITE / spec["template"])
            self.assertNotIn("\r", text)
            mut = spec["mutation"]
            self.assertEqual(mut["expected_count"], 1)
            self.assertEqual(text.count(mut["find"]), 1, spec["case"])
            new = tb.apply_mutation(text, mut)
            self.assertNotEqual(tb.sha_text(new), tb.sha_text(text))
            self.assertEqual(new.count(mut["replace"]) >= (1 if mut["replace"] else 0), True)

    def test_mutation_with_wrong_count_is_rejected(self):
        with self.assertRaises(ValueError):
            tb.apply_mutation("a b a", {"id": "X", "find": "a", "replace": "c", "expected_count": 1})
        with self.assertRaises(ValueError):
            tb.apply_mutation("a b", {"id": "X", "find": "zzz", "replace": "c", "expected_count": 1})


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def prep(self, name, seed):
        out = self.tmp / name
        code, _, err = run_main("prepare", "--suite", str(SUITE), "--out", str(out), "--seed", str(seed))
        self.assertEqual(code, 0, err)
        return out

    def test_deterministic_and_seed_reproducible(self):
        a, b = self.prep("a", 11), self.prep("b", 11)
        self.assertEqual(tree_bytes(a), tree_bytes(b))
        self.assertEqual(tree_bytes(tb.key_dir_for(a)).keys(), tree_bytes(tb.key_dir_for(b)).keys())
        ka = tb.read_json(tb.key_dir_for(a) / "key.json")
        kb = tb.read_json(tb.key_dir_for(b) / "key.json")
        self.assertEqual(ka, kb)
        c = self.prep("c", 12)
        kc = tb.read_json(tb.key_dir_for(c) / "key.json")
        order = lambda k: [(u, v["case"], v["kind"]) for u, v in sorted(k["units"].items())]
        self.assertNotEqual(order(ka), order(kc))

    def test_key_not_inside_cases_dir_and_sibling(self):
        out = self.prep("o", 3)
        keydir = tb.key_dir_for(out)
        self.assertEqual(keydir.parent, out.parent)
        self.assertTrue((keydir / "key.json").exists())
        self.assertFalse(list(out.rglob("key.json")))
        with self.assertRaises(ValueError):
            keydir.resolve().relative_to(out.resolve())

    def test_units_are_opaque_and_complete(self):
        out = self.prep("o", 5)
        names = sorted(p.name for p in (out / "cases").iterdir())
        self.assertEqual(names, ["U%02d.tex" % i for i in range(1, 25)])
        self.assertEqual(sorted(p.name for p in (out / "probes").iterdir()), ["U%02d.json" % i for i in range(1, 25)])
        key = tb.read_json(tb.key_dir_for(out) / "key.json")
        self.assertEqual(sum(1 for u in key["units"].values() if u["kind"] == "clean"), 12)
        self.assertEqual(sum(1 for u in key["units"].values() if u["kind"] == "mutated"), 12)
        case_ids = {u["case"] for u in key["units"].values()}
        blob = "".join(p.read_text(encoding="utf-8") for p in (out / "cases").iterdir())
        blob += "".join(p.read_text(encoding="utf-8") for p in (out / "probes").iterdir())
        blob += (out / "index.json").read_text(encoding="utf-8")
        for token in list(case_ids) + ["mutated", "clean", "expected_defect", "mutation_id", "gold_primary"]:
            self.assertNotIn(token, blob)
        # each case contributes exactly two units, one of each kind, with different hashes
        for cid in case_ids:
            us = [u for u in key["units"].values() if u["case"] == cid]
            self.assertEqual(sorted(u["kind"] for u in us), ["clean", "mutated"])
            self.assertNotEqual(us[0]["unit_sha256"], us[1]["unit_sha256"])
        # unit files hash to the key
        for uid, u in key["units"].items():
            self.assertEqual(tb.sha_text(tb.read_norm(out / "cases" / (uid + ".tex"))), u["unit_sha256"])

    def test_shuffle_leaks_no_kind_or_pair_order(self):
        mixes, adjacent_pairs = [], 0
        for seed in (1, 2, 3, 4):
            out = self.prep("s%d" % seed, seed)
            key = tb.read_json(tb.key_dir_for(out) / "key.json")
            seq = [key["units"]["U%02d" % i] for i in range(1, 25)]
            mixes.append(sum(1 for u in seq[:12] if u["kind"] == "mutated"))
            adjacent_pairs += sum(1 for a, b in zip(seq[::2], seq[1::2]) if a["case"] == b["case"])
            self.assertNotEqual([u["case"] for u in seq], sorted(u["case"] for u in seq))
            # byte size order must not separate kinds perfectly
            sized = sorted(seq, key=lambda u: len(tb.read_norm(out / "cases" / ("U%02d.tex" % (seq.index(u) + 1)))))
            self.assertNotEqual([u["kind"] for u in sized[:12]], ["clean"] * 12)
        self.assertTrue(any(0 < m < 12 for m in mixes))
        self.assertLess(adjacent_pairs, 4 * 12)

    def test_tampered_template_is_rejected(self):
        suite = self.tmp / "suite"
        shutil.copytree(SUITE, suite)
        t = next((suite / "templates").glob("*.tex"))
        t.write_text(t.read_text(encoding="utf-8") + "% tampered\n", encoding="utf-8")
        code, _, err = run_main("prepare", "--suite", str(suite), "--out", str(self.tmp / "o"), "--seed", "1")
        self.assertNotEqual(code, 0)
        self.assertIn("hash mismatch", err)

    def test_crlf_templates_hash_identically(self):
        suite = self.tmp / "suite"
        shutil.copytree(SUITE, suite)
        for t in (suite / "templates").glob("*.tex"):
            t.write_bytes(t.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        code, _, err = run_main("prepare", "--suite", str(suite), "--out", str(self.tmp / "o"), "--seed", "1")
        self.assertEqual(code, 0, err)
        for p in (self.tmp / "o" / "cases").iterdir():
            self.assertNotIn(b"\r", p.read_bytes())


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        out = self.tmp / "o"
        code, _, err = run_main("prepare", "--suite", str(SUITE), "--out", str(out), "--seed", "9")
        self.assertEqual(code, 0, err)
        self.keyfile = tb.key_dir_for(out) / "key.json"
        self.key = tb.read_json(self.keyfile)
        self.mut = sorted(u for u, k in self.key["units"].items() if k["kind"] == "mutated")
        self.cln = sorted(u for u, k in self.key["units"].items() if k["kind"] == "clean")

    def verdict_file(self, name, detect, fp):
        rows = []
        for u in self.mut:
            k = self.key["units"][u]
            rows.append({"unit": u, "verdict": "defect" if u in detect else "unsure",
                         "class": k["expected_class"], "location": "line %d" % k["mutation_lines"][0]})
        for u in self.cln:
            rows.append({"unit": u, "verdict": "defect" if u in fp else "clean", "class": "x", "location": ""})
        p = self.tmp / name
        tb.write_json(p, {"verdicts": rows})
        return p

    def test_semantic_arithmetic(self):
        v = self.verdict_file("v.json", set(self.mut[:9]), set(self.cln[:2]))
        base = self.verdict_file("b.json", set(self.mut[:6]), set(self.cln[:1]))
        st = tb.semantic_stats(tb.load_verdicts(v), self.key)
        self.assertEqual((st["tp"], st["fn"], st["tn"], st["fp"]), (9, 3, 10, 2))
        self.assertAlmostEqual(st["balanced_accuracy"], (9 / 12 + 10 / 12) / 2)
        self.assertEqual(st["class_match_among_detected"], 9)
        self.assertEqual(st["location_hit_among_detected"], 9)
        rep = self.tmp / "rep.json"
        code, out, err = run_main("score-semantic", "--verdicts", str(v), "--baseline", str(base),
                                  "--key", str(self.keyfile), "--json-out", str(rep))
        self.assertEqual(code, 0, err)
        r = tb.read_json(rep)
        self.assertEqual(r["extra_mutations_detected"], 3)
        self.assertEqual(r["lost_mutations"], 0)
        self.assertEqual(r["clean_fp_delta"], 1)
        self.assertAlmostEqual(r["balanced_accuracy_delta"], (9 / 12 + 10 / 12) / 2 - (6 / 12 + 11 / 12) / 2)

    def test_semantic_unsure_and_missing_are_not_correct(self):
        st = tb.semantic_stats({}, self.key)
        self.assertEqual((st["tp"], st["tn"], st["fp"]), (0, 0, 0))
        self.assertEqual(st["balanced_accuracy"], 0.0)
        with self.assertRaises(ValueError):
            p = self.tmp / "bad.json"
            tb.write_json(p, [{"unit": "U01", "verdict": "maybe"}])
            tb.load_verdicts(p)

    def perfect_results(self, flip_clean_fp=False, nondeterministic=False):
        units = {}
        for uid, k in self.key["units"].items():
            defect = k["expected_defect"] or (flip_clean_fp and uid == self.cln[0])
            ids = [k["gold_primary"]] + k["gold_secondary"]
            units[uid] = {"route": {"candidates": [{"pattern_id": i, "score": 10 - n, "trigger_refs": []} for n, i in enumerate(ids)],
                                    "features": {}, "overflow": False},
                          "probe": {"probe_id": k["probe"], "status": "EXACT_FAILURE" if defect else "PASS",
                                    "arithmetic_mode": "EXACT_RATIONAL", "checks": []},
                          "deterministic": not nondeterministic}
        return {"schema": tb.SCHEMA_RESULTS, "deterministic": not nondeterministic, "units": units}

    def test_score_tools_pass_and_threshold_failures(self):
        good = self.tmp / "good"
        tb.write_json(good / "tool_results.json", self.perfect_results())
        code, out, _ = run_main("score-tools", "--results", str(good), "--key", str(self.keyfile))
        self.assertEqual(code, 0, out)
        self.assertIn("OVERALL: PASS", out)
        for name, kw in (("fp", {"flip_clean_fp": True}), ("nd", {"nondeterministic": True})):
            d = self.tmp / name
            tb.write_json(d / "tool_results.json", self.perfect_results(**kw))
            code, out, _ = run_main("score-tools", "--results", str(d), "--key", str(self.keyfile))
            self.assertEqual(code, 1, out)
        # primary route miss and too many candidates also fail
        bad = self.perfect_results()
        uid = self.cln[0]
        bad["units"][uid]["route"] = {"candidates": [{"pattern_id": "CORE.QUANTIFIER_SCOPE", "score": 5}]}
        d = self.tmp / "pm"
        tb.write_json(d / "tool_results.json", bad)
        self.assertEqual(run_main("score-tools", "--results", str(d), "--key", str(self.keyfile))[0], 1)
        many = self.perfect_results()
        for r in many["units"].values():
            r["route"]["candidates"] += [{"pattern_id": "X.%d" % i, "score": 1} for i in range(8)]
        d = self.tmp / "many"
        tb.write_json(d / "tool_results.json", many)
        self.assertEqual(run_main("score-tools", "--results", str(d), "--key", str(self.keyfile))[0], 1)

    def test_float_mc_above_candidate_fails(self):
        res = self.perfect_results()
        res["units"][self.cln[0]]["probe"].update({"arithmetic_mode": "FLOAT_CANDIDATE", "status": "EXACT_FAILURE"})
        d = self.tmp / "fm"
        tb.write_json(d / "tool_results.json", res)
        self.assertEqual(run_main("score-tools", "--results", str(d), "--key", str(self.keyfile))[0], 1)
        # a float receipt capped at CANDIDATE is fine
        ok = self.perfect_results()
        ok["units"][self.cln[0]]["probe"].update({"arithmetic_mode": "FLOAT_CANDIDATE", "status": "CANDIDATE"})
        d = self.tmp / "fok"
        tb.write_json(d / "tool_results.json", ok)
        self.assertEqual(run_main("score-tools", "--results", str(d), "--key", str(self.keyfile))[0], 0)

    def test_route_primary_is_highest_score_ties_by_id(self):
        route = {"candidates": [{"pattern_id": "B.X", "score": 5}, {"pattern_id": "A.X", "score": 5},
                                {"pattern_id": "C.X", "score": 9}]}
        self.assertEqual(tb.route_view(route), ("C.X", {"A.X", "B.X", "C.X"}))
        route["candidates"].pop()
        self.assertEqual(tb.route_view(route)[0], "A.X")
        self.assertEqual(tb.route_view({"candidates": []}), (None, set()))

    def test_probe_view_statuses(self):
        def mk(st, mode="EXACT_RATIONAL"):
            return {"probe_id": "boundary_scan", "status": st, "arithmetic_mode": mode}
        self.assertEqual(tb.probe_view(mk("EXACT_FAILURE")), (True, "boundary_violation", []))
        for st in ("PASS", "STRUCTURAL_MISMATCH", "CANDIDATE", "UNRESOLVED", "NOT_APPLICABLE"):
            self.assertEqual(tb.probe_view(mk(st))[:2], (False, None), st)
        self.assertEqual(tb.probe_view(mk("CANDIDATE", "FLOAT_CANDIDATE"))[2], [])
        self.assertEqual(tb.probe_view(mk("UNRESOLVED", "FLOAT_CANDIDATE"))[2], [])
        self.assertEqual(len(tb.probe_view(mk("EXACT_FAILURE", "FLOAT_CANDIDATE"))[2]), 1)


class RunToolsTests(unittest.TestCase):
    def test_exits_2_when_theory_modules_missing(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        code, _, _ = run_main("prepare", "--suite", str(SUITE), "--out", str(tmp / "o"), "--seed", "1")
        self.assertEqual(code, 0)
        blocked = {"proofaudit.theory": None, "proofaudit.theory.routing": None, "proofaudit.theory.registry": None,
                   "proofaudit.theory.probes": None, "proofaudit.theory.probes.runner": None}
        with mock.patch.dict(sys.modules, blocked):
            code, out, err = run_main("run-tools", "--cases", str(tmp / "o" / "cases"), "--out", str(tmp / "res"))
        self.assertEqual(code, 2)
        self.assertIn("theory modules unavailable", err)
        self.assertFalse((tmp / "res" / "tool_results.json").exists())

    def test_runs_with_stub_modules_and_scores(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        run_main("prepare", "--suite", str(SUITE), "--out", str(tmp / "o"), "--seed", "1")
        import types
        routing = types.ModuleType("proofaudit.theory.routing")
        routing.route_unit = lambda text, registry: {"candidates": [{"pattern_id": "CORE.QUANTIFIER_SCOPE", "score": 5,
                                                                      "trigger_refs": []}], "features": {}, "overflow": False}
        runner = types.ModuleType("proofaudit.theory.probes.runner")
        seen = []
        runner.run_probe = lambda spec: seen.append(spec) or {"probe_id": spec["probe_id"], "status": "PASS",
                                                              "arithmetic_mode": "STRUCTURAL", "checks": []}
        registry = types.ModuleType("proofaudit.theory.registry")
        registry.load_registry = lambda *a, **k: object()
        pkgs = {n: types.ModuleType(n) for n in ("proofaudit.theory", "proofaudit.theory.probes")}
        mods = dict(pkgs, **{"proofaudit.theory.routing": routing, "proofaudit.theory.probes.runner": runner,
                             "proofaudit.theory.registry": registry})
        with mock.patch.dict(sys.modules, mods):
            code, out, err = run_main("run-tools", "--cases", str(tmp / "o" / "cases"), "--out", str(tmp / "res"))
        self.assertEqual(code, 0, err)
        res = tb.read_json(tmp / "res" / "tool_results.json")
        self.assertEqual(len(res["units"]), 24)
        self.assertTrue(res["deterministic"])
        self.assertEqual(len(seen), 48)  # specs are passed through unchanged, twice per unit
        code, out, _ = run_main("score-tools", "--results", str(tmp / "res"), "--key", str(tb.key_dir_for(tmp / "o") / "key.json"))
        self.assertEqual(code, 1)  # stub tools miss almost everything


PROBE_SPEC_KEYS = ["binding_refs", "payload", "probe_id", "proof_sha256", "statement_sha256", "unit_id", "version"]


class ProbeInputTests(unittest.TestCase):
    """Probe inputs and emitted specs are validated against the REAL probe runner."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPTS))
        from proofaudit.theory.probes import runner
        cls.runner = runner

    def spec_for(self, case, kind):
        data = tb.read_json(SUITE / "probe_inputs" / ("%s.%s.json" % (case, kind)))
        self.assertEqual(data["schema"], "benchmark_probe_input.v1")
        self.assertEqual(sorted(data), ["payload", "probe", "schema"])
        return {"probe_id": data["probe"], "version": self.runner.PROBE_VERSION, "unit_id": "U00",
                "statement_sha256": "0" * 64, "proof_sha256": "0" * 64, "binding_refs": [], "payload": data["payload"]}

    def test_clean_inputs_pass_and_mutated_are_exact_failures(self):
        for p in sorted((SUITE / "specs").glob("*.json")):
            spec = tb.read_json(p)
            for kind, want in (("clean", "PASS"), ("mutated", "EXACT_FAILURE")):
                s = self.spec_for(spec["case"], kind)
                self.assertEqual(s["probe_id"], spec["probe"])
                r = self.runner.run_probe(s)
                self.assertEqual(r["status"], want, (spec["case"], kind, r["checks"]))
                self.assertNotEqual(r["arithmetic_mode"], "FLOAT_CANDIDATE", (spec["case"], kind))
                view = tb.probe_view(r)
                self.assertEqual(view[0], kind == "mutated")
                self.assertEqual(view[1], spec["expected"][kind]["class"])
                if kind == "mutated":
                    self.assertIsNotNone(r["witness"], spec["case"])

    def test_emitted_probe_specs_are_run_probe_specs(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        code, _, err = run_main("prepare", "--suite", str(SUITE), "--out", str(tmp / "o"), "--seed", "4")
        self.assertEqual(code, 0, err)
        key = tb.read_json(tb.key_dir_for(tmp / "o") / "key.json")
        for uid, k in key["units"].items():
            spec = tb.read_json(tmp / "o" / "probes" / (uid + ".json"))
            self.assertEqual(sorted(spec), PROBE_SPEC_KEYS)
            self.assertEqual(spec["unit_id"], uid)
            self.assertEqual(spec["version"], self.runner.PROBE_VERSION)
            self.assertEqual(spec["probe_id"], k["probe"])
            self.assertEqual(spec["binding_refs"], [])
            self.assertEqual(spec["statement_sha256"], k["unit_sha256"])
            self.assertEqual(spec["proof_sha256"], k["unit_sha256"])
            r = self.runner.run_probe(spec)
            self.assertEqual(r["status"], "EXACT_FAILURE" if k["kind"] == "mutated" else "PASS", uid)

    def test_version_falls_back_without_probe_package(self):
        blocked = {"proofaudit.theory": None, "proofaudit.theory.probes": None, "proofaudit.theory.probes.runner": None}
        with mock.patch.dict(sys.modules, blocked):
            self.assertEqual(tb._probe_version(), tb.DEFAULT_PROBE_VERSION)

    def test_full_cycle_with_real_tools(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        out = tmp / "o"
        self.assertEqual(run_main("prepare", "--suite", str(SUITE), "--out", str(out), "--seed", "2")[0], 0)
        code, so, err = run_main("run-tools", "--cases", str(out / "cases"), "--out", str(tmp / "res"))
        self.assertEqual(code, 0, err)
        res = tb.read_json(tmp / "res" / "tool_results.json")
        self.assertTrue(res["deterministic"])
        key = tb.read_json(tb.key_dir_for(out) / "key.json")
        rep = tb.score_tools(res, key)
        by = {c["name"]: c for c in rep["checks"]}
        for name in ("probe_recall", "clean_exact_failure_fp", "byte_identical_reruns", "float_mc_not_above_candidate"):
            self.assertTrue(by[name]["pass"], by[name])


if __name__ == "__main__":
    unittest.main()


SUITE_V2 = SCRIPTS.parent / "fixtures" / "theory_patterns" / "benchmark_v2_hard"


class SemanticOnlySuiteTests(unittest.TestCase):
    """benchmark_v2_hard: semantic_only suite (no probes, no gold routes)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def prep(self, seed=5, name="o"):
        out = self.tmp / name
        code, _, err = run_main("prepare", "--suite", str(SUITE_V2), "--out", str(out), "--seed", str(seed))
        self.assertEqual(code, 0, err)
        return out

    def test_suite_shape_and_manifest(self):
        manifest = tb.read_json(SUITE_V2 / "manifest.json")
        self.assertTrue(manifest.get("semantic_only"))
        self.assertEqual(manifest, tb.build_manifest(SUITE_V2))
        specs = [tb.read_json(p) for p in sorted((SUITE_V2 / "specs").glob("*.json"))]
        self.assertEqual(len(specs), 10)
        self.assertEqual(len({s["mutation"]["type"] for s in specs}), 10)
        for s in specs:
            self.assertNotIn("probe_inputs", s)
            for field in ("rationale", "difficulty_notes", "expected_class"):
                self.assertTrue(s[field].strip(), (s["case"], field))
            self.assertEqual(s["mutation"]["expected_count"], 1)
            text = tb.read_norm(SUITE_V2 / s["template"])
            n = len(text.splitlines())
            self.assertTrue(70 <= n <= 140, (s["case"], n))
            self.assertEqual(text.count(s["mutation"]["find"]), 1, s["case"])
            low = text.lower()
            for word in ("clean", "mutat", "defect", "hint"):
                self.assertNotIn(word, low, (s["case"], word))
            mutated = tb.apply_mutation(text, s["mutation"])
            self.assertNotEqual(mutated, text)

    def test_prepare_emits_20_units_without_probes_and_key_outside(self):
        out = self.prep()
        names = sorted(p.name for p in (out / "cases").iterdir())
        self.assertEqual(names, ["U%02d.tex" % i for i in range(1, 21)])
        self.assertFalse((out / "probes").exists())
        keydir = tb.key_dir_for(out)
        self.assertTrue((keydir / "key.json").exists())
        self.assertFalse(list(out.rglob("key.json")))
        with self.assertRaises(ValueError):
            keydir.resolve().relative_to(out.resolve())
        key = tb.read_json(keydir / "key.json")
        self.assertTrue(key.get("semantic_only"))
        self.assertEqual(key["n_units"], 20)
        kinds = [u["kind"] for u in key["units"].values()]
        self.assertEqual((kinds.count("clean"), kinds.count("mutated")), (10, 10))
        for uid, u in key["units"].items():
            self.assertIsNone(u["gold_primary"])
            self.assertIsNone(u["probe"])
            self.assertEqual(tb.sha_text(tb.read_norm(out / "cases" / (uid + ".tex"))), u["unit_sha256"])
            if u["kind"] == "mutated":
                self.assertTrue(u["expected_class"])
                self.assertEqual(len(u["mutation_lines"]), 2)

    def test_units_are_opaque_and_seed_reproducible(self):
        a, b = self.prep(3, "a"), self.prep(3, "b")
        self.assertEqual(tree_bytes(a), tree_bytes(b))
        self.assertEqual(tb.read_json(tb.key_dir_for(a) / "key.json"), tb.read_json(tb.key_dir_for(b) / "key.json"))
        blob = "".join(p.read_text(encoding="utf-8") for p in (a / "cases").iterdir())
        blob += (a / "index.json").read_text(encoding="utf-8")
        for token in ["h%02d_" % i for i in range(1, 11)] + ["mutated", "expected_defect", "mutation_id", "rationale"]:
            self.assertNotIn(token, blob)
        # mutated units differ from their base by one contiguous hunk only
        key = tb.read_json(tb.key_dir_for(a) / "key.json")
        for uid, u in key["units"].items():
            if u["kind"] != "mutated":
                continue
            spec = tb.read_json(SUITE_V2 / "specs" / (u["case"] + ".json"))
            base = tb.read_norm(SUITE_V2 / spec["template"])
            self.assertEqual(tb.sha_text(base), u["base_sha256"])
            self.assertEqual(tb.read_norm(a / "cases" / (uid + ".tex")), base.replace(spec["mutation"]["find"], spec["mutation"]["replace"], 1))

    def test_score_semantic_works_and_score_tools_is_refused(self):
        out = self.prep()
        keyfile = tb.key_dir_for(out) / "key.json"
        key = tb.read_json(keyfile)
        rows = []
        for uid, u in sorted(key["units"].items()):
            if u["kind"] == "mutated":
                rows.append({"unit": uid, "verdict": "defect", "class": u["expected_class"],
                             "location": "line %d" % u["mutation_lines"][0]})
            else:
                rows.append({"unit": uid, "verdict": "clean"})
        v = self.tmp / "v.json"
        tb.write_json(v, {"verdicts": rows})
        st = tb.semantic_stats(tb.load_verdicts(v), key)
        self.assertEqual((st["tp"], st["tn"], st["fp"], st["fn"]), (10, 10, 0, 0))
        self.assertEqual(st["location_hit_among_detected"], 10)
        self.assertEqual(st["class_match_among_detected"], 10)
        # a verdict without a class never counts as a class match
        next(r for r in rows if r["verdict"] == "defect").pop("class")
        tb.write_json(v, {"verdicts": rows})
        st2 = tb.semantic_stats(tb.load_verdicts(v), key)
        self.assertEqual(st2["class_match_among_detected"], 9)
        code, _, err = run_main("score-tools", "--results", str(self.tmp), "--key", str(keyfile))
        self.assertNotEqual(code, 0)
        self.assertIn("semantic_only", err)

    def test_mixed_suite_is_rejected(self):
        suite = self.tmp / "mixed"
        shutil.copytree(SUITE_V2, suite)
        spec_path = next((suite / "specs").glob("*.json"))
        spec = tb.read_json(spec_path)
        spec["probe_inputs"] = {"clean": "x", "mutated": "y"}
        tb.write_json(spec_path, spec)
        code, _, err = run_main("build-manifest", "--suite", str(suite))
        self.assertNotEqual(code, 0)
        self.assertIn("mixes", err)
