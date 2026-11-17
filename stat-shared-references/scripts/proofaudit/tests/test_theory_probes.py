"""Tests for the six deterministic theory probes and the runner."""
import builtins
import copy
import json
import re
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from proofaudit.theory.probes import runner  # noqa: E402
from proofaudit.theory.probes._common import ProbeInputError  # noqa: E402

H = "sha256:" + "0" * 64


def spec(pid, payload):
    return {"probe_id": pid, "version": runner.PROBE_VERSION, "unit_id": "u1", "statement_sha256": H,
            "proof_sha256": H, "binding_refs": ["ref1"], "payload": payload}


def run(pid, payload):
    return runner.run_probe(spec(pid, copy.deepcopy(payload)))


# ------------------------------------------------------------------ builders
def V(n):
    return {"var": n}


def C(q):
    return {"const": q}


def op(o, *args, **kw):
    d = {"op": o, "args": list(args)}
    d.update(kw)
    return d


def dom(lo, hi, lo_open=False, hi_open=False):
    return {"lo": lo, "hi": hi, "lo_open": lo_open, "hi_open": hi_open}


def bscan(domains, expr, require="defined", name="e1"):
    return {"domains": domains, "expressions": [{"name": name, "expr": expr, "require": require}]}


def mono(coef=1, exp=None, log=None):
    m = {"coef": coef}
    if exp:
        m["exp"] = exp
    if log:
        m["log"] = log
    return {"mono": m}


def claim(cid, rel, claimed, derived):
    return {"id": cid, "relation": rel, "claimed": claimed, "derived": derived}


def Q(quant, var, domain="D"):
    return {"quantifier": quant, "var": var, "domain": domain}


def conv(have, need, bridges=(), sid="s1"):
    return {"steps": [{"id": sid, "have": have, "need": need, "bridges": list(bridges)}]}


def ev(eid, prob, per, need, used):
    return {"id": eid, "prob": prob, "per": per, "needed_count": need, "count_used": used}


def usepoint(records, chosen="A", sets=None):
    return {"theorem_id": "thm1", "step_id": "st1",
            "hypothesis_sets": sets or {"A": ["h1", "h2", "h3"], "B": ["h1", "h4"]},
            "chosen_set": chosen,
            "records": [{"hypothesis_id": h, "status": s, "support_refs": r} for h, s, r in records]}


ALL_OK = [("h1", "ESTABLISHED", ["r1"]), ("h2", "ESTABLISHED", ["r2"]), ("h3", "ESTABLISHED", ["r3"])]


class Base(unittest.TestCase):
    def assertStatus(self, pid, payload, status):
        r = run(pid, payload)
        self.assertEqual(r["status"], status, json.dumps(r["checks"], indent=1))
        return r


class TestBoundaryScan(Base):
    P = "boundary_scan"

    def test_positive(self):
        cases = [
            bscan({"x": dom("0", "1")}, op("div", C(1), op("add", V("x"), C(1)))),
            bscan({"x": dom("0", "1", lo_open=True)}, op("log", V("x"))),
            bscan({"x": dom("0", "1")}, op("sqrt", V("x"))),
            bscan({"x": dom("1/2", "2")}, op("inv", V("x"))),
            bscan({"s": dom("1", "2")}, op("pow", V("s"), exp=2), require="positive"),
            bscan({"x": dom("0", None, lo_open=True)}, op("log", op("add", V("x"), C(1))), require="defined"),
            bscan({"w": dom("0", "1", True, True)}, op("mul", V("w"), op("log", V("w")))),
        ]
        for c in cases:
            self.assertStatus(self.P, c, "PASS")

    def test_negative_with_witness(self):
        r = self.assertStatus(self.P, bscan({"x": dom("0", "1")}, op("div", C(1), V("x"))), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["point"], {"x": "0"})
        r = self.assertStatus(self.P, bscan({"x": dom("0", "1")}, op("log", V("x"))), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["point"], {"x": "0"})
        r = self.assertStatus(self.P, bscan({"x": dom("0", "1")}, op("inv", op("sub", C(1), V("x")))), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["point"], {"x": "1"})
        r = self.assertStatus(self.P, bscan({"x": dom("0", "1")}, op("sqrt", op("sub", V("x"), C("1/2")))), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["point"], {"x": "0"})
        r = self.assertStatus(self.P, bscan({"s": dom("0", "1")}, op("pow", V("s"), exp=2), require="positive"), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["point"], {"s": "0"})
        r = self.assertStatus(self.P, bscan({"x": dom("-1", "1")}, op("inv", V("x"))), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["point"], {"x": "0"})
        self.assertEqual(r["arithmetic_mode"], "EXACT_RATIONAL")

    def test_interior_zero_found(self):
        r = self.assertStatus(self.P, bscan({"x": dom("0", "1")}, op("inv", op("sub", V("x"), C("1/2")))), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["point"], {"x": "1/2"})

    def test_unresolved_dependency_problem(self):
        e = op("div", C(1), op("add", op("sub", V("x"), V("x")), C(1)))
        r = self.assertStatus(self.P, bscan({"x": dom("0", "1")}, e), "UNRESOLVED")
        self.assertIsNotNone(r["witness"] or r["checks"][0].get("witness"))

    def test_text_only_is_candidate(self):
        p = {"domains": {"x": dom("0", "1")}, "expressions": [{"name": "t", "text_only": "1/x on [0,1]"}]}
        r = self.assertStatus(self.P, p, "CANDIDATE")
        self.assertEqual(r["arithmetic_mode"], "SYMBOLIC")

    def test_constraint_filters_witness(self):
        p = bscan({"x": dom("0", "1")}, op("inv", V("x")))
        p["constraints"] = [{"lhs": V("x"), "rel": ">", "rhs": C(0)}]
        self.assertStatus(self.P, p, "UNRESOLVED")  # alarm remains, no admissible witness

    def test_rejects_bad_input(self):
        for bad in (bscan({"x": dom("0", "1")}, {"op": "exp", "args": [V("x")]}),
                    bscan({"x": dom("0", "1")}, V("y")),
                    bscan({"x": dom("1", "0")}, V("x")),
                    bscan({"x": dom("0", "1")}, op("pow", V("x"), exp="1/2"))):
            with self.assertRaises(ProbeInputError):
                run(self.P, bad)


class TestRateLedger(Base):
    P = "rate_ledger"
    VARS = {"n": {"independent": True}, "K": {"independent": True}}

    def pl(self, claims, variables=None, rates=None):
        d = {"variables": variables or self.VARS, "claims": claims}
        if rates:
            d["rates"] = rates
        return d

    def test_positive(self):
        n12 = mono(exp={"n": "-1/2"})
        cases = [
            self.pl([claim("c", "equal", n12, n12)]),
            self.pl([claim("c", "le", mono(exp={"n": "-1/3"}), n12)]),
            self.pl([claim("c", "equal", mono(2, {"n": "-1/2"}, {"n": "1/2"}), mono(5, {"n": "-1/2"}, {"n": "1/2"}))]),
            self.pl([claim("c", "equal", n12, {"ratio": [mono(exp={"n": 1}), mono(exp={"n": "3/2"})]})]),
            self.pl([claim("c", "le", {"sum": [n12, mono(exp={"n": -1})]}, {"prod": [n12, mono(1)]})]),
            self.pl([{"id": "o", "relation": "o1", "expr": {"sum": [mono(exp={"n": -1}), mono(exp={"n": "-1/2"}, log={"n": 3})]}}]),
            self.pl([claim("c", "equal", mono(exp={"n": "-1/2"}, log={"p": "1/2"}), mono(exp={"n": "-1/2"}, log={"n": "1/2"}))],
                    variables={"n": {"independent": True}, "p": {"link": {"base": "n", "exp": 2}}}),
        ]
        for c in cases:
            self.assertStatus(self.P, c, "PASS")

    def test_negative_with_witness(self):
        n12 = mono(exp={"n": "-1/2"})
        r = self.assertStatus(self.P, self.pl([claim("wrongpow", "le", n12, mono(exp={"n": "-1/3"}))]), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["term"], "n^-1/3")
        r = self.assertStatus(self.P, self.pl([claim("lostlog", "le", n12, mono(exp={"n": "-1/2"}, log={"n": 1}))]), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["term"], "n^-1/2*(log n)^1")
        r = self.assertStatus(self.P, self.pl([claim("lostblocks", "le", n12, mono(exp={"n": "-1/2", "K": 1}))]), "EXACT_FAILURE")
        self.assertIn("K^1", r["witness"]["term"])
        r = self.assertStatus(self.P, self.pl([{"id": "o", "relation": "o1", "expr": mono(exp={"n": "-1/2", "K": 1})}]), "EXACT_FAILURE")
        self.assertIn("K", r["witness"]["term"])
        self.assertStatus(self.P, self.pl([{"id": "o", "relation": "o1", "expr": mono(1)}]), "EXACT_FAILURE")

    def test_unresolved_unknown_dependence(self):
        v = {"n": {}, "p": {}}
        self.assertStatus(self.P, self.pl([{"id": "o", "relation": "o1", "expr": mono(exp={"p": 1, "n": -1})}], variables=v), "UNRESOLVED")
        self.assertStatus(self.P, self.pl([claim("c", "le", mono(exp={"n": "-1/2"}), mono(exp={"p": 1, "n": -1}))], variables=v), "UNRESOLVED")

    def test_linked_variable_resolves(self):
        v = {"n": {"independent": True}, "p": {"link": {"base": "n", "exp": "1/2"}}}
        self.assertStatus(self.P, self.pl([{"id": "o", "relation": "o1", "expr": mono(exp={"p": 1, "n": -1})}], variables=v), "PASS")
        v2 = {"n": {"independent": True}, "p": {"link": {"base": "n", "exp": 2}}}
        self.assertStatus(self.P, self.pl([{"id": "o", "relation": "o1", "expr": mono(exp={"p": 1, "n": -1})}], variables=v2), "EXACT_FAILURE")

    def test_not_tight_is_structural(self):
        self.assertStatus(self.P, self.pl([claim("c", "equal", mono(exp={"n": "-1/3"}), mono(exp={"n": "-1/2"}))]), "STRUCTURAL_MISMATCH")

    def test_float_candidate(self):
        c = self.pl([claim("c", "le", mono(exp={"n": -0.5}), mono(exp={"n": "-1/3"}))])
        r = self.assertStatus(self.P, c, "CANDIDATE")
        self.assertEqual(r["arithmetic_mode"], "FLOAT_CANDIDATE")


class TestProbabilityBudget(Base):
    P = "probability_budget"

    def test_positive(self):
        cases = [
            {"claimed_level": "1/10", "events": [ev("e", "1/100", "block", 5, 5)]},
            {"claimed_level": "1/10", "claimed_total": "1/10", "events": [ev("a", "1/50", "event", 1, 1), ev("b", "1/100", "coordinate", 4, 4)]},
            {"claimed_level": "1/20", "tests": {"m": 5, "per_test_alpha": "1/100", "correction": "bonferroni", "claim_scope": "family_wise", "level": "1/20"}},
            {"claimed_level": "1/20", "tests": {"m": 5, "per_test_alpha": "1/20", "correction": "none", "claim_scope": "per_test", "level": "1/20"}},
            {"claimed_level": "1/10", "tests": {"m": 2, "per_test_alpha": "1/25", "correction": "sidak", "claim_scope": "family_wise", "level": "1/10", "independence_ref": "A3"}},
        ]
        for c in cases:
            self.assertStatus(self.P, c, "PASS")

    def test_negative_with_witness(self):
        r = self.assertStatus(self.P, {"claimed_level": "1/10", "events": [ev("e", "1/100", "block", 5, 1)]}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["undercounted"][0]["needed_count"], 5)
        r = self.assertStatus(self.P, {"claimed_level": "1/10", "events": [ev("e", "1/10", "fold", 5, 5)]}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["recomputed_total"], "1/2")
        r = self.assertStatus(self.P, {"claimed_level": "1/10", "claimed_total": "1/20", "events": [ev("e", "1/10", "event", 1, 1)]}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["recomputed_total"], "1/10")
        r = self.assertStatus(self.P, {"claimed_level": "1/20", "tests": {"m": 5, "per_test_alpha": "1/20", "correction": "none", "claim_scope": "family_wise", "level": "1/20"}}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["family_wise_bound"], "1/4")

    def test_unresolved_independence_not_inferred(self):
        t = {"m": 3, "per_test_alpha": "1/100", "correction": "sidak", "claim_scope": "family_wise", "level": "1/10"}
        self.assertStatus(self.P, {"claimed_level": "1/10", "tests": t}, "UNRESOLVED")

    def test_float_candidate(self):
        r = self.assertStatus(self.P, {"claimed_level": 0.1, "events": [ev("e", 0.5, "event", 1, 1)]}, "CANDIDATE")
        self.assertEqual(r["arithmetic_mode"], "FLOAT_CANDIDATE")

    def test_sampled_candidate(self):
        p = {"claimed_level": "1/10", "events": [ev("e", "1/100", "block", 5, 1)], "evidence_kind": "sampled"}
        self.assertStatus(self.P, p, "CANDIDATE")


class TestConvergenceModes(Base):
    P = "convergence_modes"

    def test_positive(self):
        cases = [
            conv("AS", "PROB"), conv("PROB", "DIST"), conv("AS", "DIST"), conv("LP:2", "PROB"), conv("LP:2", "LP:1"),
            conv("LP:2", "MEAN"), conv("DIST", "MEAN", ["UI"]), conv("PROB", "LP:2", ["UI"]),
            conv("DIST", "PROB", ["CONSTANT_LIMIT"]), conv("COND_DIST", "UNCOND_DIST"), conv("COND_PROB", "COND_DIST"),
            conv("TIGHT", "DIST", ["UNIQUE_LIMIT_POINT"]),
            {"steps": [{"id": "c", "kind": "combine", "have_a": "DIST", "have_b": "PROB", "need": "DIST", "bridges": ["CONSTANT_LIMIT"]}]},
        ]
        for c in cases:
            self.assertStatus(self.P, c, "PASS")

    def test_negative_with_witness(self):
        r = self.assertStatus(self.P, conv("DIST", "MEAN"), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["missing_bridges"], ["UI"])
        self.assertIn("uniform integrability", r["witness"]["reason"])
        r = self.assertStatus(self.P, conv("PROB", "AS"), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["missing_bridges"], [])
        self.assertStatus(self.P, conv("UNCOND_DIST", "COND_DIST", ["UI", "BOUNDED", "TIGHTNESS"]), "EXACT_FAILURE")
        self.assertStatus(self.P, conv("LP:1", "LP:2"), "EXACT_FAILURE")
        r = self.assertStatus(self.P, conv("DIST", "PROB"), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["missing_bridges"], ["CONSTANT_LIMIT"])
        r = self.assertStatus(self.P, {"steps": [{"id": "c", "kind": "combine", "have_a": "DIST", "have_b": "DIST", "need": "DIST"}]}, "EXACT_FAILURE")
        self.assertIn("JOINT_CONVERGENCE", r["witness"]["reason"])

    def test_candidate_cases(self):
        r = self.assertStatus(self.P, conv({"mode": "LP", "p": 2.0}, "PROB"), "CANDIDATE")
        self.assertEqual(r["arithmetic_mode"], "FLOAT_CANDIDATE")
        p = conv("DIST", "MEAN")
        p["evidence_kind"] = "sampled"
        self.assertStatus(self.P, p, "CANDIDATE")

    def test_rejects_unknown_mode_and_bridge(self):
        for bad in (conv("WEAK", "PROB"), conv("AS", "PROB", ["MAGIC"]), conv({"mode": "AS", "p": 2}, "PROB")):
            with self.assertRaises(ProbeInputError):
                run(self.P, bad)


class TestQuantifierDiff(Base):
    P = "quantifier_diff"

    def sig(self, binders, **kw):
        d = {"binders": binders}
        d.update(kw)
        return d

    def test_positive(self):
        b = [Q("forall", "eps"), Q("exists", "N"), Q("forall", "n")]
        cases = [
            {"provided": self.sig(b), "needed": self.sig(b)},
            {"provided": self.sig([Q("forall", "a"), Q("forall", "b")]), "needed": self.sig([Q("forall", "b"), Q("forall", "a")])},
            {"provided": self.sig([Q("forall", "t")]), "needed": self.sig([Q("exists", "t")])},
            {"provided": self.sig(b, uniform_over=["theta", "h"], dimension="growing"), "needed": self.sig(b, uniform_over=["theta"], dimension="fixed")},
            {"provided": self.sig([Q("forall", "t", "R")]), "needed": self.sig([Q("forall", "t", "Q")]), "domain_inclusions": [["R", "Q"]]},
            {"provided": self.sig(b, convergence_mode="AS", limit_order=["n", "p"]), "needed": self.sig(b, convergence_mode="DIST", limit_order=["n", "p"])},
        ]
        for c in cases:
            self.assertStatus(self.P, c, "PASS")

    def test_negative_with_witness(self):
        r = self.assertStatus(self.P, {"provided": self.sig([Q("exists", "N"), Q("forall", "eps")]),
                                       "needed": self.sig([Q("forall", "eps"), Q("exists", "N")])}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["kind"], "order_swap")
        r = self.assertStatus(self.P, {"provided": self.sig([Q("exists", "t")]), "needed": self.sig([Q("forall", "t")])}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["kind"], "forall_to_exists")
        r = self.assertStatus(self.P, {"provided": self.sig([], uniform_over=[]), "needed": self.sig([], uniform_over=["theta"])}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["missing_uniform_over"], ["theta"])
        r = self.assertStatus(self.P, {"provided": self.sig([], dimension="fixed"), "needed": self.sig([], dimension="growing")}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["kind"], "fixed_vs_growing_dimension")
        r = self.assertStatus(self.P, {"provided": self.sig([], limit_order=["p", "n"]), "needed": self.sig([], limit_order=["n", "p"])}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["kind"], "limit_order_swap")
        r = self.assertStatus(self.P, {"provided": self.sig([], convergence_mode="DIST"), "needed": self.sig([], convergence_mode="PROB")}, "EXACT_FAILURE")
        self.assertEqual(r["witness"]["kind"], "mode_mismatch")

    def test_structural_and_unresolved(self):
        self.assertStatus(self.P, {"provided": self.sig([Q("forall", "t", "R")]), "needed": self.sig([Q("forall", "t", "Q")])}, "STRUCTURAL_MISMATCH")
        self.assertStatus(self.P, {"provided": self.sig([]), "needed": self.sig([Q("forall", "t")])}, "STRUCTURAL_MISMATCH")
        self.assertStatus(self.P, {"provided": self.sig([], dimension="growing", dimension_rate="p=n^2"),
                                   "needed": self.sig([], dimension="growing", dimension_rate="p=n")}, "UNRESOLVED")
        p = {"provided": self.sig([Q("exists", "t")]), "needed": self.sig([Q("forall", "t")]), "evidence_kind": "sampled"}
        self.assertStatus(self.P, p, "CANDIDATE")


class TestUsepointMatrix(Base):
    P = "usepoint_matrix"

    def test_positive(self):
        cases = [
            usepoint(ALL_OK),
            usepoint([("h1", "ESTABLISHED", ["r"]), ("h4", "ESTABLISHED", ["r"])], chosen="B"),
            usepoint([("h1", "ESTABLISHED", ["r"]), ("h2", "NOT_APPLICABLE", ["why"]), ("h3", "ESTABLISHED", ["r"])]),
            usepoint(ALL_OK + [("h4", "VIOLATED", [])], chosen="A") if False else usepoint(ALL_OK, sets={"A": ["h1", "h2", "h3"]}),
        ]
        for c in cases:
            r = self.assertStatus(self.P, c, "PASS")
            self.assertEqual(r["binding_status"], "NEEDS_SEMANTIC_VALIDATION")

    def test_negative_with_witness(self):
        r = self.assertStatus(self.P, usepoint([("h1", "ESTABLISHED", ["r"]), ("h2", "VIOLATED", ["c"]), ("h3", "ESTABLISHED", ["r"])]), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["hypothesis_id"], "h2")
        self.assertEqual(r["witness"]["kind"], "violated")
        r = self.assertStatus(self.P, usepoint([("h1", "ESTABLISHED", ["r"]), ("h2", "ESTABLISHED", ["r"])]), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["hypothesis_id"], "h3")
        self.assertEqual(r["witness"]["kind"], "unaccounted")
        r = self.assertStatus(self.P, usepoint([]), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["kind"], "unaccounted")
        r = self.assertStatus(self.P, usepoint([("h1", "VIOLATED", []), ("h4", "ESTABLISHED", ["r"])], chosen="B"), "EXACT_FAILURE")
        self.assertEqual(r["witness"]["hypothesis_id"], "h1")

    def test_structural_and_unresolved(self):
        self.assertStatus(self.P, usepoint([("h1", "ESTABLISHED", ["r"]), ("h2", "UNSTATED", []), ("h3", "ESTABLISHED", ["r"])]), "STRUCTURAL_MISMATCH")
        self.assertStatus(self.P, usepoint([("h1", "ESTABLISHED", []), ("h2", "ESTABLISHED", ["r"]), ("h3", "ESTABLISHED", ["r"])]), "STRUCTURAL_MISMATCH")
        self.assertStatus(self.P, usepoint(ALL_OK, chosen="Z"), "STRUCTURAL_MISMATCH")
        self.assertStatus(self.P, usepoint([("h1", "ESTABLISHED", ["r"]), ("h2", "UNRESOLVED", []), ("h3", "ESTABLISHED", ["r"])]), "UNRESOLVED")
        p = usepoint(ALL_OK)
        p["evidence_kind"] = "sampled"
        self.assertStatus(self.P, p, "CANDIDATE")


class TestMutations(Base):
    """The 12 benchmark mutation types: clean input PASSes, mutated input is an EXACT_FAILURE."""

    def pair(self, pid, clean, mutated, key=None):
        rc = run(pid, clean)
        self.assertEqual(rc["status"], "PASS", json.dumps(rc["checks"]))
        rm = run(pid, mutated)
        self.assertEqual(rm["status"], "EXACT_FAILURE", json.dumps(rm["checks"]))
        if key:
            self.assertTrue(key(rm["witness"]), rm["witness"])

    def test_01_pointwise_to_uniform(self):
        b = [Q("forall", "eps")]
        self.pair("quantifier_diff", {"provided": {"binders": b, "uniform_over": ["theta"]}, "needed": {"binders": b, "uniform_over": ["theta"]}},
                  {"provided": {"binders": b}, "needed": {"binders": b, "uniform_over": ["theta"]}},
                  lambda w: w["kind"] == "pointwise_vs_uniform")

    def test_02_fixed_to_growing_dimension(self):
        self.pair("quantifier_diff", {"provided": {"binders": [], "dimension": "growing"}, "needed": {"binders": [], "dimension": "growing"}},
                  {"provided": {"binders": [], "dimension": "fixed"}, "needed": {"binders": [], "dimension": "growing"}},
                  lambda w: w["kind"] == "fixed_vs_growing_dimension")

    def test_03_interior_to_boundary(self):
        e = op("inv", V("x"))
        self.pair("boundary_scan", bscan({"x": dom("0", "1", lo_open=True)}, e), bscan({"x": dom("0", "1")}, e),
                  lambda w: w["point"] == {"x": "0"})

    def test_04_positive_variance_allows_zero(self):
        e = op("pow", V("s"), exp=2)
        self.pair("boundary_scan", bscan({"s": dom("1/10", "1")}, e, "positive"), bscan({"s": dom("0", "1")}, e, "positive"),
                  lambda w: w["point"] == {"s": "0"})

    def test_05_wrong_power_of_n(self):
        V_ = {"n": {"independent": True}}
        derived = mono(exp={"n": "-1/2"})
        self.pair("rate_ledger", {"variables": V_, "claims": [claim("c", "equal", mono(exp={"n": "-1/2"}), derived)]},
                  {"variables": V_, "claims": [claim("c", "equal", mono(exp={"n": "-2/3"}), derived)]})

    def test_06_remove_log_p_block_factor(self):
        V_ = {"n": {"independent": True}, "p": {"link": {"base": "n", "exp": "3/2"}}}
        derived = mono(exp={"n": "-1/2"}, log={"p": "1/2"})
        self.pair("rate_ledger", {"variables": V_, "claims": [claim("c", "equal", mono(exp={"n": "-1/2"}, log={"p": "1/2"}), derived)]},
                  {"variables": V_, "claims": [claim("c", "equal", mono(exp={"n": "-1/2"}), derived)]})

    def test_07_omit_number_of_blocks(self):
        self.pair("probability_budget", {"claimed_level": "1/10", "events": [ev("e", "1/50", "block", 4, 4)]},
                  {"claimed_level": "1/10", "events": [ev("e", "1/50", "block", 4, 1)]},
                  lambda w: w["undercounted"][0]["per"] == "block")

    def test_08_per_test_alpha_as_family_wise(self):
        t = {"m": 4, "per_test_alpha": "1/40", "correction": "bonferroni", "claim_scope": "family_wise", "level": "1/10"}
        self.pair("probability_budget", {"claimed_level": "1/10", "tests": t},
                  {"claimed_level": "1/10", "tests": dict(t, per_test_alpha="1/10", correction="none")},
                  lambda w: w["kind"] == "per_test_as_family_wise")

    def test_09_weak_convergence_to_expectation_without_ui(self):
        self.pair("convergence_modes", conv("DIST", "MEAN", ["UI"]), conv("DIST", "MEAN", []),
                  lambda w: w["missing_bridges"] == ["UI"])

    def test_10_conditional_bootstrap_to_unconditional(self):
        self.pair("convergence_modes", conv("COND_DIST", "COND_DIST"), conv("UNCOND_DIST", "COND_DIST"),
                  lambda w: "conditional" in w["reason"])

    def test_11_omit_nonsingular_jacobian(self):
        sets = {"A": ["moment_cond", "identification", "jacobian_nonsingular"]}
        clean = usepoint([("moment_cond", "ESTABLISHED", ["r"]), ("identification", "ESTABLISHED", ["r"]),
                          ("jacobian_nonsingular", "ESTABLISHED", ["r"])], sets=sets)
        mut = usepoint([("moment_cond", "ESTABLISHED", ["r"]), ("identification", "ESTABLISHED", ["r"])], sets=sets)
        self.pair("usepoint_matrix", clean, mut, lambda w: w["hypothesis_id"] == "jacobian_nonsingular")

    def test_12_omit_positivity_nuisance_rate_premise(self):
        sets = {"A": ["overlap_positivity", "nuisance_rate", "cross_fit"]}
        clean = usepoint([("overlap_positivity", "ESTABLISHED", ["r"]), ("nuisance_rate", "ESTABLISHED", ["r"]),
                          ("cross_fit", "ESTABLISHED", ["r"])], sets=sets)
        mut = usepoint([("overlap_positivity", "ESTABLISHED", ["r"]), ("cross_fit", "ESTABLISHED", ["r"]),
                        ("nuisance_rate", "VIOLATED", ["r"])], sets=sets)
        self.pair("usepoint_matrix", clean, mut, lambda w: w["hypothesis_id"] == "nuisance_rate")


class TestRunner(Base):
    def example_specs(self):
        return [spec("boundary_scan", bscan({"x": dom("0", "1")}, op("inv", V("x")))),
                spec("convergence_modes", conv("DIST", "MEAN", ["UI"])),
                spec("usepoint_matrix", usepoint(ALL_OK))]

    def test_determinism(self):
        a = [runner.run_probe(copy.deepcopy(s)) for s in self.example_specs()]
        b = [runner.run_probe(copy.deepcopy(s)) for s in self.example_specs()]
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        ba, bb = runner.build_bundle(a), runner.build_bundle(list(reversed(b)))
        self.assertEqual(json.dumps(ba, sort_keys=True), json.dumps(bb, sort_keys=True))
        self.assertTrue(ba["probe_bundle_sha256"].startswith("sha256:"))
        self.assertEqual(len(ba["receipts"]), 3)
        self.assertEqual(runner.build_bundle(a + a)["probe_bundle_sha256"], ba["probe_bundle_sha256"])

    def test_receipt_shape(self):
        r = runner.run_probe(self.example_specs()[0])
        for k in ("receipt_id", "input_sha256", "probe_id", "version", "status", "arithmetic_mode", "checks", "witness", "binding_status"):
            self.assertIn(k, r)
        self.assertTrue(r["receipt_id"].startswith("rcpt_"))
        self.assertEqual(r["binding_status"], "NEEDS_SEMANTIC_VALIDATION")

    def test_receipt_id_depends_on_input(self):
        s1 = self.example_specs()[0]
        s2 = copy.deepcopy(s1)
        s2["payload"]["domains"]["x"]["hi"] = "2"
        self.assertNotEqual(runner.run_probe(s1)["receipt_id"], runner.run_probe(s2)["receipt_id"])

    def test_unknown_fields_rejected(self):
        s = self.example_specs()[0]
        s["extra"] = 1
        with self.assertRaises(ProbeInputError):
            runner.run_probe(s)
        s = self.example_specs()[0]
        s["payload"]["surprise"] = 1
        with self.assertRaises(ProbeInputError):
            runner.run_probe(s)
        s = self.example_specs()[0]
        s["payload"]["expressions"][0]["expr"]["note"] = "x"
        with self.assertRaises(ProbeInputError):
            runner.run_probe(s)
        s = self.example_specs()[1]
        s["payload"]["steps"][0]["oops"] = 1
        with self.assertRaises(ProbeInputError):
            runner.run_probe(s)
        s = self.example_specs()[2]
        s["payload"]["records"][0]["colour"] = "red"
        with self.assertRaises(ProbeInputError):
            runner.run_probe(s)

    def test_bad_spec_rejected(self):
        for mutate in (lambda s: s.pop("proof_sha256"), lambda s: s.update(probe_id="nope"), lambda s: s.update(version="9"),
                       lambda s: s.update(payload=[])):
            s = self.example_specs()[0]
            mutate(s)
            with self.assertRaises(ProbeInputError):
                runner.run_probe(s)

    def test_float_never_exceeds_candidate(self):
        floats = [spec("boundary_scan", bscan({"x": dom(0.0, 1.0)}, op("inv", V("x")))),
                  spec("boundary_scan", bscan({"x": dom("1/2", "1")}, op("inv", op("add", V("x"), C(0.25))))),
                  spec("probability_budget", {"claimed_level": 0.1, "events": [ev("e", 0.5, "block", 3, 1)]})]
        for s in floats:
            r = runner.run_probe(s)
            self.assertEqual(r["arithmetic_mode"], "FLOAT_CANDIDATE")
            self.assertIn(r["status"], ("CANDIDATE", "UNRESOLVED"), r["checks"])
            for c in r["checks"]:
                self.assertNotIn(c["status"], ("PASS", "EXACT_FAILURE", "STRUCTURAL_MISMATCH"))

    def test_no_input_triggers_eval(self):
        boom = RuntimeError("code evaluation attempted")

        def trap(*a, **k):
            raise boom

        evil = "__import__('os').system('echo pwned')"
        saved = (builtins.eval, builtins.exec, builtins.compile)
        builtins.eval, builtins.exec, builtins.compile = trap, trap, trap
        try:
            # inert free text is accepted
            p = {"domains": {"x": dom("0", "1")}, "expressions": [{"name": "t", "text_only": evil}]}
            self.assertEqual(run("boundary_scan", p)["status"], "CANDIDATE")
            # code-looking names/ids are rejected as malformed, never executed
            bad = [("boundary_scan", {"domains": {evil: dom("0", "1")}, "expressions": [{"name": "t", "text_only": "x"}]}),
                   ("boundary_scan", bscan({"x": dom("0", "1")}, {"var": evil})),
                   ("boundary_scan", bscan({"x": dom(evil, "1")}, V("x"))),
                   ("rate_ledger", {"variables": {evil: {}}, "claims": [{"id": "c", "relation": "o1", "expr": mono(1)}]}),
                   ("rate_ledger", {"variables": {"n": {}}, "claims": [{"id": evil, "relation": "o1", "expr": mono(1)}]}),
                   ("convergence_modes", conv(evil, "PROB")),
                   ("convergence_modes", conv("AS", "PROB", [evil])),
                   ("usepoint_matrix", usepoint(ALL_OK, chosen=evil)),
                   ("probability_budget", {"claimed_level": evil}),
                   ("quantifier_diff", {"provided": {"binders": [Q("forall", evil)]}, "needed": {"binders": []}})]
            for pid, payload in bad:
                with self.assertRaises(ProbeInputError):
                    run(pid, payload)
        finally:
            builtins.eval, builtins.exec, builtins.compile = saved

    def test_source_has_no_dynamic_execution_or_io(self):
        root = Path(runner.__file__).parent
        pat = re.compile(r"\b(eval|exec|open|__import__|import_module|getattr|setattr|pickle|subprocess)\s*\(|(?<!re\.)\bcompile\s*\(|\bimportlib\b|\bos\.|\bsys\.|\bshutil\b|write_text|write_bytes")
        for f in sorted(root.glob("*.py")):
            txt = f.read_text(encoding="utf-8")
            m = pat.search(txt)
            self.assertIsNone(m, "%s: %s" % (f.name, m and m.group(0)))

    def test_size_limits(self):
        big = {"steps": [{"id": "s%d" % i, "have": "AS", "need": "PROB"} for i in range(2600)]}
        with self.assertRaises(ProbeInputError):
            run("convergence_modes", big)

    def test_bundle_rejects_malformed_receipts(self):
        with self.assertRaises(ProbeInputError):
            runner.build_bundle([{"receipt_id": "x"}])


if __name__ == "__main__":
    unittest.main()
