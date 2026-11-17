"""Theory routing: determinism, formatting insensitivity, negative signals, overflow, activations, route document."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from proofaudit import cli  # noqa: E402
from proofaudit.errors import UsageError  # noqa: E402
from proofaudit.theory import registry as R, routing as T  # noqa: E402

SHA_A = "sha256:" + "a" * 64
SHA_B = "sha256:" + "b" * 64

CLT_TEXT = r"""\begin{theorem}
Let $X_1,\dots,X_n$ be i.i.d. with $\mathbb{E}X_1=\mu$ and $0<\sigma^2<\infty$. Then
$\sqrt{n}(\bar X_n-\mu)/\sigma \xrightarrow{d} \mathcal{N}(0,1)$ by the central limit theorem, and by Slutsky's
theorem the studentized statistic with $\hat\sigma\xrightarrow{p}\sigma$ is asymptotically normal.
\end{theorem}"""
LLN_TEXT = r"By the law of large numbers, $\bar X_n \xrightarrow{a.s.} \mu$. This is the strong law."
MANY_TEXT = (CLT_TEXT + r" By the strong law, the maximum likelihood estimator is consistent and uniformly "
             r"integrable; the Lasso satisfies a restricted eigenvalue oracle inequality, the bootstrap is consistent, "
             r"the martingale and stopping time give optional stopping, the Glivenko-Cantelli and Donsker classes "
             r"have bracketing entropy, the U-statistic is degenerate, the Neyman-Pearson test is most powerful, "
             r"Wilks chi-square and cross-fitting with the influence function and mixing coefficients apply.")


def ids(route):
    return [c["pattern_id"] for c in route["candidates"]]


class RoutingBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = R.load_registry()


class RouteUnit(RoutingBase):
    def test_clt_text_routes_to_clt_slutsky_modes(self):
        r = T.route_unit(CLT_TEXT, self.reg)
        got = ids(r)
        for pid in ("PROB.CLT.LINDEBERG_LYAPUNOV", "PROB.CMT_SLUTSKY_DELTA", "PROB.CONVERGENCE_MODES_UI"):
            self.assertIn(pid, got)
        self.assertEqual(got[0], "PROB.CLT.LINDEBERG_LYAPUNOV")
        self.assertFalse(r["overflow"])
        self.assertLessEqual(len(got), T.MAX_CANDIDATES)

    def test_candidates_only_sorted_with_trigger_refs_and_int_scores(self):
        r = T.route_unit(CLT_TEXT, self.reg)
        keys = [(-c["score"], c["pattern_id"]) for c in r["candidates"]]
        self.assertEqual(keys, sorted(keys))
        for c in r["candidates"]:
            self.assertIsInstance(c["score"], int)
            self.assertTrue(c["trigger_refs"])
            self.assertEqual(c["trigger_refs"], sorted(c["trigger_refs"]))
            self.assertTrue(all(x.startswith(("kw:", "latex:")) for x in c["trigger_refs"]))
        json.dumps(r)  # serialisable, no floats needed

    def test_empty_and_irrelevant_text_has_no_candidates(self):
        self.assertEqual(T.route_unit("", self.reg)["candidates"], [])
        self.assertEqual(T.route_unit("The weather is mild today.", self.reg)["candidates"], [])

    def test_core_patterns_are_candidates_from_structure(self):
        r_text = (r"For all $\theta\in(0,1)$ there exists a constant $C$ such that, by Theorem~\ref{thm:a}, "
                  r"$\sup_\theta |f|\le C/\sqrt{n}$ uniformly.")
        r = T.route_unit(r_text, self.reg)
        got = ids(r)
        core = [c for c in r["candidates"] if c["cross_cutting"]]
        self.assertEqual(len(core), T.MAX_CORE_CANDIDATES)        # three CORE patterns qualify, two are listed
        self.assertEqual(r["features"]["core_candidates_dropped"], 1)
        self.assertTrue(all(c["pattern_id"].startswith("CORE.") for c in core))
        self.assertIsNone(r["primary"])                            # CORE patterns are never the primary
        old = T.MAX_CORE_CANDIDATES
        T.MAX_CORE_CANDIDATES = 3
        try:
            full = ids(T.route_unit(r_text, self.reg))
        finally:
            T.MAX_CORE_CANDIDATES = old
        for pid in ("CORE.QUANTIFIER_SCOPE", "CORE.DOMAIN_BOUNDARY", "CORE.THEOREM_USEPOINT"):
            self.assertIn(pid, full)
        self.assertTrue(set(got) <= set(full))

    def test_primary_is_best_non_core_and_core_scores_are_clamped(self):
        r = T.route_unit(CLT_TEXT + r" Assume $p\in(0,1)$ is an interior point; for all $n$ there exists $C$.", self.reg)
        self.assertIsNotNone(r["primary"])
        self.assertFalse(r["primary"].startswith("CORE."))
        by = {c["pattern_id"]: c for c in r["candidates"]}
        self.assertEqual(r["candidates"][0]["pattern_id"], r["primary"])   # score order starts at the primary
        for c in r["candidates"]:
            self.assertEqual(c["cross_cutting"], c["pattern_id"].startswith("CORE."))
            if c["cross_cutting"]:
                self.assertLess(c["score"], by[r["primary"]]["score"])
                self.assertLessEqual(c["score"], c["raw_score"])
            else:
                self.assertEqual(c["score"], c["raw_score"])

    def test_singleton_family_hit_is_not_a_candidate_but_core_may_rest_on_one(self):
        r = T.route_unit(r"The weather is mild, and a Lasso was mentioned once.", self.reg)
        self.assertNotIn("HD.SPARSE_ORACLE_DEBIASED", ids(r))
        r = T.route_unit("We take the interior of the set.", self.reg)
        self.assertIn("CORE.DOMAIN_BOUNDARY", ids(r))

    def test_notation_variants_and_latex_accents_route_alike(self):
        a = T.route_unit(r"\begin{theorem}[Cram\'er--Rao bound] Then $\mathrm{Var}(T)\geq 1/I(\theta)$ "
                         r"for any unbiased estimator, with the Fisher information $I$.\end{theorem}", self.reg)
        b = T.route_unit(r"\begin{theorem}[Cramér-Rao bound] Then $\operatorname{Var}(T)\ge 1/I(\theta)$ "
                         r"for any unbiased estimator, with the Fisher information $I$.\end{theorem}", self.reg)
        self.assertEqual(a["primary"], "DEC.CRAMER_RAO.REGULARITY")
        self.assertEqual(b["primary"], "DEC.CRAMER_RAO.REGULARITY")
        c = T.route_unit(r"$\sqrt n(\hat\theta_n-\theta_0)\Rightarrow N(0,V)$ maximum likelihood", self.reg)
        d = T.route_unit(r"$\sqrt{n}(\hat{\theta}_n-\theta_0)\Rightarrow N(0,V)$ maximum likelihood", self.reg)
        self.assertEqual(c["candidates"], d["candidates"])

    def test_statement_evidence_outweighs_proof_only_evidence(self):
        stmt = r"\begin{theorem} The bootstrap is consistent. \end{theorem}"
        proof_only = r"\begin{theorem} The estimator is nice. \end{theorem} \begin{proof} The bootstrap is consistent. \end{proof}"
        w = lambda t: {c["pattern_id"]: c["score"] for c in T.route_unit(t + " and resampling", self.reg)["candidates"]}
        self.assertGreater(w(stmt)["RESAMPLE.BOOTSTRAP_SUBSAMPLING"], w(proof_only)["RESAMPLE.BOOTSTRAP_SUBSAMPLING"])

    def test_theorem_title_is_strong_evidence(self):
        titled = T.route_unit(r"\begin{theorem}[Wilks' theorem] Then $\Lambda_n\Rightarrow\chi^2_d$. \end{theorem}", self.reg)
        self.assertEqual(titled["primary"], "TEST.WILKS.REGULAR")

    def test_determinism_byte_identical(self):
        a = json.dumps(T.route_unit(MANY_TEXT, self.reg), sort_keys=True)
        b = json.dumps(T.route_unit(MANY_TEXT, R.load_registry()), sort_keys=True)
        self.assertEqual(a, b)

    def test_whitespace_and_line_break_insensitive(self):
        base = T.route_unit(CLT_TEXT, self.reg)
        spaced = CLT_TEXT.replace(" ", "  ").replace(". ", ".\n\n").replace("\\xrightarrow{d}", "\\xrightarrow {d}")
        spaced = "\n\n  " + spaced.replace("by the central limit theorem", "by the central\nlimit   theorem") + "  \n"
        again = T.route_unit(spaced, self.reg)
        self.assertEqual(base["candidates"], again["candidates"])

    def test_comments_are_ignored(self):
        base = T.route_unit(LLN_TEXT, self.reg)
        commented = LLN_TEXT + "\n% by the central limit theorem, asymptotically normal, \\sqrt{n} bootstrap\n"
        commented += r"Also 100\% of cases, % trailing comment about the Lasso" + "\n"
        again = T.route_unit(commented, self.reg)
        self.assertEqual(ids(base), ids(again))
        self.assertEqual([c["score"] for c in base["candidates"]], [c["score"] for c in again["candidates"]])

    def test_escaped_percent_is_not_a_comment(self):
        r = T.route_unit(r"The 95\% interval. We use the central limit theorem and asymptotic normality.", self.reg)
        self.assertIn("PROB.CLT.LINDEBERG_LYAPUNOV", ids(r))

    def test_left_right_and_spacing_macros_do_not_matter(self):
        a = T.route_unit(r"$\mathbb{E}[X]\to\mu$ in probability, $\xrightarrow{p}$", self.reg)
        b = T.route_unit(r"$\mathbb{E}\left[ X \right]\,\to\,\mu$ in  probability, $\xrightarrow{ p }$", self.reg)
        self.assertEqual(a["candidates"], b["candidates"])

    def test_negative_signals_reduce_score(self):
        plain = T.route_unit(LLN_TEXT, self.reg)
        lln = {c["pattern_id"]: c for c in plain["candidates"]}["PROB.LLN"]
        mixed = T.route_unit(LLN_TEXT + r" The estimator is asymptotically normal by the central limit theorem "
                             r"with rate $\sqrt{n}$.", self.reg)
        got = {c["pattern_id"]: c for c in mixed["candidates"]}
        if "PROB.LLN" in got:
            self.assertLess(got["PROB.LLN"]["score"], lln["score"])
            self.assertTrue(got["PROB.LLN"]["negative_refs"])
        self.assertEqual(lln["negative_refs"], [])
        # a single negative signal subtracts exactly its weight
        one = T.route_unit(LLN_TEXT + " The limiting distribution is not needed here.", self.reg)
        c1 = {c["pattern_id"]: c for c in one["candidates"]}["PROB.LLN"]
        self.assertEqual(c1["score"], lln["score"] - T.W_NEGATIVE)
        self.assertEqual(c1["negative_refs"], ["neg:limiting distribution"])

    def test_claim_type_restricts_to_subgraph(self):
        full = ids(T.route_unit(CLT_TEXT, self.reg))
        bounded = CLT_TEXT + r" Assume $p\in(0,1)$ is an interior point."
        lower = T.route_unit(bounded, self.reg, claim_type="lower_bound")
        self.assertEqual(lower["features"]["claim_type"], "lower_bound")
        self.assertIn("B10_PACKING", lower["features"]["subgraph"])
        self.assertNotIn("PROB.CLT.LINDEBERG_LYAPUNOV", ids(lower))      # stages L23/L50 are not in this sub-graph
        self.assertIn("PROB.CLT.LINDEBERG_LYAPUNOV", full)
        self.assertIn("CORE.DOMAIN_BOUNDARY", ids(lower))                # cross-cutting stays
        cons = T.route_unit(CLT_TEXT, self.reg, claim_type="consistency")
        self.assertIn("PROB.CONVERGENCE_MODES_UI", ids(cons))

    def test_unknown_claim_type_rejected(self):
        with self.assertRaises(UsageError):
            T.route_unit(CLT_TEXT, self.reg, claim_type="vibes")

    def test_overflow_is_explicit_never_silent(self):
        full = T.route_unit(MANY_TEXT, self.reg, max_candidates=100)
        self.assertGreater(full["features"]["qualified_count"], 5)
        capped = T.route_unit(MANY_TEXT, self.reg, max_candidates=3)
        self.assertTrue(capped["overflow"])
        self.assertEqual(len(capped["candidates"]), 3)
        self.assertEqual(capped["features"]["flags"], ["ROUTE_OVERFLOW"])
        self.assertEqual(capped["features"]["qualified_count"], full["features"]["qualified_count"])
        self.assertEqual(ids(capped), ids(full)[:3])
        self.assertFalse(full["overflow"])
        self.assertEqual(full["features"]["flags"], [])

    def test_default_cap_flags_overflow_on_a_crowded_unit(self):
        r = T.route_unit(MANY_TEXT, self.reg)
        self.assertEqual(r["overflow"], r["features"]["qualified_count"] > T.MAX_CANDIDATES)
        self.assertLessEqual(len(r["candidates"]), T.MAX_CANDIDATES)

    def test_comments_do_not_change_feature_hash(self):
        a = T.route_unit(LLN_TEXT, self.reg)["features"]["text_sha256"]
        b = T.route_unit(LLN_TEXT + "\n% note\n", self.reg)["features"]["text_sha256"]
        self.assertEqual(a, b)


class Activations(RoutingBase):
    def setUp(self):
        self.route = T.route_unit(CLT_TEXT, self.reg)
        self.clt = {c["pattern_id"]: c for c in self.route["candidates"]}["PROB.CLT.LINDEBERG_LYAPUNOV"]

    def act(self, pid, activation="REQUIRED", refs=None):
        return {"pattern_id": pid, "activation": activation, "trigger_refs": refs if refs is not None else []}

    def test_valid_activation(self):
        a = [self.act("PROB.CLT.LINDEBERG_LYAPUNOV", "REQUIRED", self.clt["trigger_refs"][:2])]
        self.assertEqual(T.validate_activations(self.route, a, self.reg), [])

    def test_unknown_id_rejected(self):
        e = T.validate_activations(self.route, [self.act("PROB.MADE_UP", "REQUIRED", ["kw:x"])], self.reg)
        self.assertTrue(any("unknown pattern id" in x for x in e))

    def test_required_and_possible_need_existing_refs(self):
        for kind in ("REQUIRED", "POSSIBLE"):
            e = T.validate_activations(self.route, [self.act("PROB.CLT.LINDEBERG_LYAPUNOV", kind, [])], self.reg)
            self.assertTrue(any("needs trigger_refs" in x for x in e), kind)
            e = T.validate_activations(self.route, [self.act("PROB.CLT.LINDEBERG_LYAPUNOV", kind, ["kw:nope"])],
                                       self.reg)
            self.assertTrue(any("does not exist" in x for x in e), kind)

    def test_not_applicable_needs_no_refs(self):
        a = [self.act("PROB.CLT.LINDEBERG_LYAPUNOV", "NOT_APPLICABLE", [])]
        self.assertEqual(T.validate_activations(self.route, a, self.reg), [])

    def test_non_candidate_rejected_except_core_claim_structure(self):
        e = T.validate_activations(self.route, [self.act("EP.GC_DONSKER_ENTROPY", "POSSIBLE", ["kw:donsker"])],
                                   self.reg)
        self.assertTrue(any("not among the route candidates" in x for x in e))
        ok = T.validate_activations(self.route, [self.act("CORE.QUANTIFIER_SCOPE", "REQUIRED",
                                                          ["claim:uniform over theta"])], self.reg)
        self.assertEqual(ok, [])
        bad = T.validate_activations(self.route, [self.act("CORE.QUANTIFIER_SCOPE", "REQUIRED", ["kw:for all"])],
                                     self.reg)
        self.assertTrue(bad)

    def test_bad_enum_duplicate_and_shape(self):
        refs = self.clt["trigger_refs"][:1]
        e = T.validate_activations(self.route, [self.act("PROB.CLT.LINDEBERG_LYAPUNOV", "MAYBE", refs)], self.reg)
        self.assertTrue(any("not in" in x for x in e))
        dup = [self.act("PROB.CLT.LINDEBERG_LYAPUNOV", "REQUIRED", refs)] * 2
        self.assertTrue(any("duplicate" in x for x in T.validate_activations(self.route, dup, self.reg)))
        self.assertTrue(T.validate_activations(self.route, "x", self.reg))
        self.assertTrue(T.validate_activations(self.route, [{"pattern_id": "PROB.LLN", "severity": "S1"}], self.reg))

    def test_stale_registry_hash_rejected(self):
        doc = dict(self.route, registry_sha256=SHA_A)
        e = T.validate_activations(doc, [], self.reg)
        self.assertTrue(any("stale" in x for x in e))


class RouteDoc(RoutingBase):
    def build(self, text=CLT_TEXT, order=1):
        route = T.route_unit(text, self.reg)
        cl = {c["pattern_id"]: c for c in route["candidates"]}
        acts = [
            {"pattern_id": "PROB.CMT_SLUTSKY_DELTA", "activation": "POSSIBLE",
             "trigger_refs": cl["PROB.CMT_SLUTSKY_DELTA"]["trigger_refs"][:1]},
            {"pattern_id": "PROB.CLT.LINDEBERG_LYAPUNOV", "activation": "REQUIRED",
             "trigger_refs": cl["PROB.CLT.LINDEBERG_LYAPUNOV"]["trigger_refs"][::-1]},
            {"pattern_id": "CORE.QUANTIFIER_SCOPE", "activation": "REQUIRED", "trigger_refs": ["claim:uniform"]},
        ]
        if order == 2:
            acts.reverse()
        return T.build_route_doc("U-0001", SHA_A, SHA_B, self.reg, route, acts)

    def test_doc_fields_and_hash(self):
        d = self.build()
        self.assertEqual(d["schema_version"], 1)
        self.assertEqual(d["registry_sha256"], self.reg.registry_sha256)
        self.assertIsNone(d["overlay_sha256"])
        self.assertEqual(d["required_pattern_ids"], ["CORE.QUANTIFIER_SCOPE", "PROB.CLT.LINDEBERG_LYAPUNOV"])
        self.assertEqual([a["pattern_id"] for a in d["activations"]],
                         ["CORE.QUANTIFIER_SCOPE", "PROB.CLT.LINDEBERG_LYAPUNOV", "PROB.CMT_SLUTSKY_DELTA"])
        files = {(r["file"], r["anchor"]) for r in d["required_references"]}
        self.assertEqual(files, {("modules/core.md", "CORE.QUANTIFIER_SCOPE"),
                                 ("modules/probability.md", "PROB.CLT.LINDEBERG_LYAPUNOV")})
        body = {k: v for k, v in d.items() if k != "route_sha256"}
        from proofaudit.codec import canonical_sha256
        self.assertEqual(d["route_sha256"], canonical_sha256(body))

    def test_input_order_does_not_matter_and_reruns_identical(self):
        a, b = self.build(order=1), self.build(order=2)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))

    def test_formatting_only_change_keeps_route_sha(self):
        reformatted = CLT_TEXT.replace("\n", "\n\n").replace(" ", "  ") + "\n% reviewer note\n"
        self.assertEqual(self.build()["route_sha256"], self.build(reformatted)["route_sha256"])

    def test_bad_inputs_raise(self):
        route = T.route_unit(CLT_TEXT, self.reg)
        with self.assertRaises(R.TheoryRegistryError):
            T.build_route_doc("unit-1", SHA_A, SHA_B, self.reg, route, [])
        with self.assertRaises(R.TheoryRegistryError):
            T.build_route_doc("U-0001", "abc", SHA_B, self.reg, route, [])
        with self.assertRaises(R.TheoryRegistryError):
            T.build_route_doc("U-0001", SHA_A, SHA_B, self.reg, route,
                              [{"pattern_id": "NOPE.X", "activation": "REQUIRED", "trigger_refs": ["a"]}])


class RouteCli(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="theory_route_")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.f = self.tmp / "unit.tex"
        self.f.write_text(CLT_TEXT, encoding="utf-8")

    def test_route_prints_candidates_deterministically(self):
        argv = ["theory-route", "--unit", "U-0001", "--text-file", str(self.f), "--json"]
        c1, o1, _ = self.run_cli(argv)
        c2, o2, _ = self.run_cli(argv)
        self.assertEqual((c1, c2), (0, 0))
        self.assertEqual(o1, o2)
        doc = json.loads(o1)
        self.assertIn("PROB.CLT.LINDEBERG_LYAPUNOV", [c["pattern_id"] for c in doc["candidates"]])
        self.assertEqual(doc["unit_id"], "U-0001")
        self.assertIn("registry_sha256", doc)

    def test_route_claim_type_and_errors(self):
        code, out, _ = self.run_cli(["theory-route", "--unit", "U-0001", "--text-file", str(self.f),
                                     "--claim-type", "consistency", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["features"]["claim_type"], "consistency")
        code, _, _ = self.run_cli(["theory-route", "--unit", "U-0001", "--text-file", str(self.f),
                                   "--claim-type", "nope", "--json"])
        self.assertEqual(code, 2)
        code, _, _ = self.run_cli(["theory-route", "--unit", "bad", "--text-file", str(self.f), "--json"])
        self.assertEqual(code, 2)
        code, _, _ = self.run_cli(["theory-route", "--unit", "U-0001", "--text-file", "relative.tex", "--json"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
