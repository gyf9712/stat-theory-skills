"""
Stdlib unittest for proof_gap_scan.py v1.1.0 (review findings S3, S4, S5, S6, S12, S13).

Run:
    uv run python -m unittest discover -s <scripts>/tests -p "test_proof_gap_scan_v2.py"
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))

import proof_gap_scan as pgs  # noqa: E402

FIX = HERE / "fixtures" / "gap_scan_v2"


def scan(path):
    ns = argparse.Namespace(proof=str(path), json_out=None, md_out=None)
    findings, ctx = pgs.run_scan(ns)
    return findings, ctx, [f.id for f in findings]


def scan_text(text, encoding="utf-8", newline="\n"):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "pkg.md"
        p.write_bytes(text.replace("\n", newline).encode(encoding))
        return scan(p)


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = pgs.main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class Pkg1Test(unittest.TestCase):
    """S3 + S4: bold ids, wrapped fields, prose-form enum phrasings."""

    @classmethod
    def setUpClass(cls):
        cls.findings, cls.ctx, cls.ids = scan(FIX / "pkg1.md")

    def test_five_obligations(self):
        self.assertEqual(self.ctx["obligation_count"], 5)

    def test_no_false_undefined_o1(self):
        refs = [f.evidence["obligation"] for f in self.findings if f.id == "undefined_obligation_ref"]
        self.assertEqual(refs, ["O7"])

    def test_no_false_missing_closure_field(self):
        self.assertNotIn("missing_closure_field", self.ids)

    def test_prose_weaker_with_bridge_needs_bridge(self):
        b = [f for f in self.findings if f.id == "bridge_missing"]
        self.assertEqual([f.evidence["obligation"] for f in b], ["O2"])

    def test_verified_with_unverified_source_overclaims(self):
        self.assertIn("verification_overclaim", self.ids)

    def test_no_invalid_field_values(self):
        self.assertNotIn("invalid_field_value", self.ids)

    def test_exit_code(self):
        self.assertEqual(run_main(["--proof", str(FIX / "pkg1.md")])[0], 1)


class FormatsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.findings, cls.ctx, cls.ids = scan(FIX / "pkg5_formats.md")

    def test_status_parsed_with_bold_and_long_form(self):
        self.assertEqual(self.ctx["status"], pgs.rules.STATUS_WEAKEN)
        self.assertEqual(self.ctx["verification"], pgs.rules.VERIFICATION_CONDITIONAL)

    def test_all_bullet_styles_parsed(self):
        self.assertEqual(self.ctx["obligation_count"], 4)
        self.assertEqual(self.ctx["blocked_count"], 1)

    def test_wrapped_value_and_case_insensitive_enums(self):
        self.assertNotIn("missing_closure_field", self.ids)
        bad = [f for f in self.findings if f.id == "invalid_field_value"]
        self.assertEqual([(f.evidence["obligation"], f.evidence["field"]) for f in bad],
                         [("O4", "conclusion fit")])

    def test_dependency_map_bold_ref(self):
        refs = [f.evidence["obligation"] for f in self.findings if f.id == "undefined_obligation_ref"]
        self.assertEqual(refs, ["O10"])

    def test_bridge_defined_in_proof(self):
        self.assertNotIn("bridge_undefined", self.ids)
        self.assertNotIn("bridge_missing", self.ids)

    def test_crlf_and_bom_equivalent(self):
        text = (FIX / "pkg5_formats.md").read_text(encoding="utf-8")
        _, ctx, ids = scan_text(text, encoding="utf-8-sig", newline="\r\n")
        self.assertEqual(ctx["obligation_count"], 4)
        self.assertEqual(ids, self.ids)


class LedgerUnparsedTest(unittest.TestCase):
    def test_text_but_zero_obligations_is_structural(self):
        findings, ctx, ids = scan(FIX / "pkg6_unparsed_ledger.md")
        self.assertEqual(ctx["obligation_count"], 0)
        f = [x for x in findings if x.id == "ledger_unparsed"]
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].status, "STRUCTURAL-INCOMPLETE")
        self.assertNotIn("ledger_empty", ids)
        self.assertEqual(run_main(["--proof", str(FIX / "pkg6_unparsed_ledger.md")])[0], 1)

    def test_blank_ledger_stays_candidate(self):
        text = ("## Status\nPROVABLE AS STATED\nVerification: Verified\n\n"
                "## Obligation Ledger\n\n## Proof\nx\n\n## Verification Checks\n- pass\n")
        findings, _, ids = scan_text(text)
        self.assertIn("ledger_empty", ids)
        self.assertEqual([f.status for f in findings if f.id == "ledger_empty"], ["CANDIDATE"])


class StatusParsingTest(unittest.TestCase):
    """S5."""

    def test_pkg2_unfilled_template_fails(self):
        findings, ctx, ids = scan(FIX / "pkg2.md")
        self.assertEqual(ctx["status"], "(unparsed)")
        self.assertIn("status_ambiguous", ids)
        self.assertIn("verification_ambiguous", ids)
        self.assertEqual(run_main(["--proof", str(FIX / "pkg2.md")])[0], 1)

    def test_pkg3_lowercase_status_parses_and_is_judged(self):
        findings, ctx, ids = scan(FIX / "pkg3.md")
        self.assertEqual(ctx["status"], pgs.rules.STATUS_PROVABLE)
        self.assertEqual(ctx["verification"], pgs.rules.VERIFICATION_VERIFIED)
        self.assertIn("blocked_under_provable", ids)       # judged on content
        self.assertNotIn("status_unparsed", ids)

    def test_pkg4_bom_section_found_then_template_fails(self):
        # The BOM no longer hides '## Status'; the unfilled template is then caught.
        findings, ctx, ids = scan(FIX / "pkg4.md")
        self.assertIn("status_ambiguous", ids)
        self.assertNotIn("status_unparsed", ids)
        self.assertEqual(run_main(["--proof", str(FIX / "pkg4.md")])[0], 1)

    def test_bom_with_filled_status_parses(self):
        text = "## Status\nPROVABLE AS STATED\nVerification: Conditionally verified\n"
        _, ctx, ids = scan_text(text, encoding="utf-8-sig")
        self.assertEqual(ctx["status"], pgs.rules.STATUS_PROVABLE)
        self.assertEqual(ctx["verification"], pgs.rules.VERIFICATION_CONDITIONAL)
        self.assertNotIn("status_unparsed", ids)

    def test_conditionally_verified_is_not_also_verified(self):
        _, ctx, _ = scan_text("## Status\nNOT CURRENTLY JUSTIFIED\nVerification: conditionally   VERIFIED\n")
        self.assertEqual(ctx["verification"], pgs.rules.VERIFICATION_CONDITIONAL)

    def test_missing_status_section(self):
        _, ctx, ids = scan_text("## Claim\nx\n")
        self.assertIn("status_unparsed", ids)
        self.assertIn("verification_unparsed", ids)

    def test_missing_verification_line(self):
        _, _, ids = scan_text("## Status\nPROVABLE AS STATED\n")
        self.assertIn("verification_unparsed", ids)
        self.assertNotIn("status_unparsed", ids)

    def test_garbage_verification(self):
        _, ctx, ids = scan_text("## Status\nPROVABLE AS STATED\nVerification: probably fine\n")
        self.assertIn("verification_unparsed", ids)
        self.assertEqual(ctx["verification"], "(unparsed)")


class EnumValidationTest(unittest.TestCase):
    """S3."""

    @staticmethod
    def _pkg(fit, src, bridge="B1"):
        return ("## Status\nPROVABLE AFTER WEAKENING\nVerification: Conditionally verified\n\n"
                "## Obligation Ledger\n- O1 cited — CLOSED-CITED\n  - clause used: c\n  - assumption map: m\n"
                f"  - conclusion fit: {fit}\n  - bridge ref: {bridge}\n  - source-status: {src}\n\n"
                "## Proof\nB1 derived.\n")

    def test_invalid_values_flagged(self):
        _, _, ids = scan_text(self._pkg("roughly the same", "trust me"))
        self.assertEqual(ids.count("invalid_field_value"), 2)

    def test_template_slash_value_flagged(self):
        _, _, ids = scan_text(self._pkg("exact / stronger than needed / weaker-with-bridge",
                                         "checked-now / local-excerpt / unverified-source"))
        self.assertEqual(ids.count("invalid_field_value"), 2)

    def test_variants_accepted(self):
        for fit in ("exact", "Stronger-Than-Needed", "weaker than needed with explicit bridge",
                    "weaker-with-bridge", "Weaker With Bridge"):
            for src in ("checked-now", "checked now", "local excerpt", "unverified source"):
                _, _, ids = scan_text(self._pkg(fit, src))
                self.assertNotIn("invalid_field_value", ids, (fit, src))

    def test_bare_weaker_without_bridge_is_invalid(self):
        _, _, ids = scan_text(self._pkg("weaker than needed", "checked-now"))
        self.assertIn("invalid_field_value", ids)

    def test_bridge_missing_for_prose_variant(self):
        _, _, ids = scan_text(self._pkg("weaker than needed with explicit bridge", "checked-now", bridge="none"))
        self.assertIn("bridge_missing", ids)

    def test_unverified_source_phrase_caps_verified(self):
        text = self._pkg("exact", "unverified source").replace("Conditionally verified", "Verified")
        _, _, ids = scan_text(text)
        self.assertIn("verification_overclaim", ids)

    def test_constants_in_use(self):
        self.assertTrue(set(pgs.rules.CONCLUSION_FITS) <= set(pgs.FIT_MAP.values()))
        self.assertTrue(set(pgs.rules.SOURCE_STATUSES) <= set(pgs.SOURCE_MAP.values()))
        self.assertFalse(hasattr(pgs.rules, "ID_LEMMA"))


class HedgeTest(unittest.TestCase):
    """S12."""

    def _hedges(self, proof):
        text = ("## Status\nNOT CURRENTLY JUSTIFIED\nVerification: Gap found\n\n"
                "## Proof\n" + proof + "\n")
        findings, _, _ = scan_text(text)
        return [f for f in findings if f.id == "hedge_phrase"]

    def test_all_occurrences_with_line_numbers(self):
        h = self._hedges("Clearly a.\nfine\nobviously b and clearly c.")
        self.assertEqual([(f.evidence["phrase"], f.evidence["line"]) for f in h],
                         [("clearly", 6), ("obviously", 8), ("clearly", 8)])
        self.assertTrue(all(f.status == "CANDIDATE" for f in h))

    def test_new_phrases(self):
        cases = ["By similar arguments, done.", "This is straightforward.", "It is well known that",
                 "a well-known fact", "One can easily check this.", "One can verify it.",
                 "The case is analogous.", "analogously for B", "left to the reader",
                 "Without loss of generality assume", "WLOG assume", "It is easy to see that",
                 "by a similar argument"]
        for c in cases:
            self.assertTrue(self._hedges(c), c)

    def test_word_boundaries(self):
        for c in ("an unclearly-specified step", "nontrivially hard", "non-trivially hard",
                  "Brownian motion with drift", "clearlyX"):
            self.assertEqual(self._hedges(c), [], c)

    def test_hedge_never_structural(self):
        for f in self._hedges("Clearly."):
            self.assertEqual(f.status, "CANDIDATE")


class RunnerTest(unittest.TestCase):
    """S6 + S13."""

    def test_exit_codes(self):
        self.assertEqual(run_main(["--proof", str(FIX / "pkg1.md")])[0], 1)
        clean = ("## Status\nPROVABLE AS STATED\nVerification: Conditionally verified\n\n"
                 "## Obligation Ledger\n- O1 step — CLOSED-LOCAL. Closed at: Step 1.\n\n"
                 "## Proof\nStep 1.\n\n## Verification Checks\n- pass\n")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.md"
            p.write_text(clean, encoding="utf-8")
            self.assertEqual(run_main(["--proof", str(p)])[0], 0)
        code, _, err = run_main(["--proof", str(FIX / "does_not_exist.md")])
        self.assertEqual(code, 2)
        self.assertIn("ERROR", err)
        self.assertEqual(run_main([])[0], 2)         # usage error

    def test_render_crash_is_exit_2(self):
        orig = pgs.render_markdown

        def boom(*a, **k):
            raise UnicodeEncodeError("charmap", "x", 0, 1, "boom")

        pgs.render_markdown = boom
        try:
            code, _, err = run_main(["--proof", str(FIX / "pkg1.md")])
        finally:
            pgs.render_markdown = orig
        self.assertEqual(code, 2)
        self.assertIn("UnicodeEncodeError", err)

    def test_non_ascii_output_files_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            md = Path(d) / "o.md"
            js = Path(d) / "o.json"
            code, _, _ = run_main(["--proof", str(FIX / "pkg1.md"), "--md-out", str(md), "--json-out", str(js)])
            self.assertEqual(code, 1)
            self.assertIn("Proof Gap Scan", md.read_text(encoding="utf-8"))
            json.loads(js.read_text(encoding="utf-8"))

    def test_versions(self):
        self.assertEqual(pgs.SCRIPT_VERSION, "1.3.1")
        self.assertEqual(pgs.rules.RULES_VERSION, "1.3.1")

    def test_digest_covers_script_and_rules_and_ignores_crlf(self):
        d1 = pgs.compute_rules_digest()
        self.assertRegex(d1, r"^[0-9a-f]{16}$")
        h = hashlib.sha256()
        for p in (SCRIPTS / "proof_gap_scan.py", SCRIPTS / "proof_gap_scan_rules.py"):
            h.update(p.read_bytes().replace(b"\r\n", b"\n"))
            h.update(b"\0")
        self.assertEqual(d1, h.hexdigest()[:16])
        rules_only = hashlib.sha256((SCRIPTS / "proof_gap_scan_rules.py").read_bytes()).hexdigest()[:16]
        self.assertNotEqual(d1, rules_only)


WRITER_PKG = (
    "# Proof Package\n\n## Claim\nx\n\n"
    "## Status\nPROVABLE AS STATED\nWriter result: DRAFTED_COMPLETE\n"
    "Verification: Not checked\nStatement revision proved: user-supplied claim\n\n"
    "## Obligation Ledger\n- O1 [step] - CLOSED-LOCAL. Closed at: step 2.\n\n"
    "## Proof\n1. Step.\nTherefore the claim follows.\n\n"
    "## Verification Checks\n- pass\n"
)


class WriterPackageTest(unittest.TestCase):
    """Round 2 (#18): default proof-writer package passes lint and stays Not checked."""

    def test_default_writer_package_is_structurally_clean(self):
        findings, ctx, ids = scan_text(WRITER_PKG)
        self.assertEqual([f.id for f in findings if f.status == "STRUCTURAL-INCOMPLETE"], [])
        self.assertEqual(ctx["verification"], "NOT_CHECKED")
        self.assertEqual(ctx["writer_result"], "DRAFTED_COMPLETE")

    def test_legacy_round1_wording_still_parses_as_not_checked(self):
        text = WRITER_PKG.replace("Verification: Not checked", "Verification: NOT INDEPENDENTLY REVIEWED")
        _, ctx, ids = scan_text(text)
        self.assertEqual(ctx["verification"], "NOT_CHECKED")
        self.assertNotIn("verification_unparsed", ids)

    def test_cli_exit_zero_for_writer_package(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pkg.md"
            p.write_text(WRITER_PKG, encoding="utf-8")
            code, _, _ = run_main(["--proof", str(p), "--json-out", str(Path(d) / "o.json")])
            self.assertEqual(code, 0)

    def test_writer_cannot_self_verify(self):
        for bad in ("Verified", "INDEPENDENTLY_CHECKED", "Conditionally verified"):
            _, _, ids = scan_text(WRITER_PKG.replace("Not checked", bad))
            self.assertIn("writer_self_verified", ids, bad)

    def test_blocked_writer_package(self):
        text = ("## Status\nNOT CURRENTLY JUSTIFIED\nWriter result: BLOCKED\nVerification: Not checked\n\n"
                "## Obligation Ledger\n- O1 [x] - BLOCKED.\n  - statement: s\n  - bridge attempted: b\n"
                "  - failure reason: f\n  - alternative considered: a\n\n## Blockage Record\n- x\n")
        _, ctx, ids = scan_text(text)
        self.assertEqual(ctx["writer_result"], "BLOCKED")
        self.assertNotIn("writer_result_contradiction", ids)
        self.assertNotIn("writer_self_verified", ids)

    def test_contradictory_writer_result(self):
        _, _, ids = scan_text(WRITER_PKG.replace("DRAFTED_COMPLETE", "BLOCKED"))
        self.assertIn("writer_result_contradiction", ids)
        text = WRITER_PKG.replace("CLOSED-LOCAL. Closed at: step 2.", "BLOCKED.")
        _, _, ids = scan_text(text)
        self.assertIn("writer_result_contradiction", ids)

    def test_invalid_writer_result(self):
        _, _, ids = scan_text(WRITER_PKG.replace("DRAFTED_COMPLETE", "DONE"))
        self.assertIn("writer_result_invalid", ids)
        _, _, ids = scan_text(WRITER_PKG.replace("DRAFTED_COMPLETE", "DRAFTED_COMPLETE / BLOCKED"))
        self.assertIn("writer_result_invalid", ids)

    def test_enum_statuses_accepted_and_overclaim_applies(self):
        text = ("## Status\nPROVABLE AFTER WEAKENING\nVerification: INDEPENDENTLY_CHECKED\n\n"
                "## Obligation Ledger\n- O1 [c] - CLOSED-CITED.\n  - clause used: c\n"
                "  - assumption map: m\n  - conclusion fit: exact\n  - source-status: unverified-source\n\n"
                "## Proof\nx\n")
        _, ctx, ids = scan_text(text)
        self.assertEqual(ctx["verification"], "INDEPENDENTLY_CHECKED")
        self.assertIn("verification_overclaim", ids)

    def test_enums_json_is_the_source_and_fallback_warns(self):
        with tempfile.TemporaryDirectory() as d:
            ok = Path(d) / "e.json"
            ok.write_text(json.dumps({"verification_status": ["A", "NOT_CHECKED"],
                                      "verification_satisfying_pass": ["A"]}), encoding="utf-8")
            got = pgs.load_shared_enums(ok)
            self.assertEqual(got["verification"], ["A", "NOT_CHECKED"])
            self.assertEqual(got["warnings"], [])
            bad = Path(d) / "b.json"
            bad.write_text(json.dumps({"severity": []}), encoding="utf-8")
            got = pgs.load_shared_enums(bad)
            self.assertEqual(got["verification"], pgs.rules.BUILTIN_VERIFICATION_ENUM)
            self.assertEqual(len(got["warnings"]), 2)
            got = pgs.load_shared_enums(Path(d) / "missing.json")
            self.assertTrue(got["warnings"])
            self.assertEqual(got["passing"], pgs.rules.BUILTIN_VERIFICATION_SATISFYING_PASS)

    def test_five_unit_statuses_parse(self):
        for word in ("Verified", "Conditionally verified", "Gap found", "Incorrect"):
            _, ctx, ids = scan_text("## Status\nNOT CURRENTLY JUSTIFIED\nVerification: " + word + "\n")
            self.assertEqual(ctx["verification"], word)
            self.assertNotIn("verification_unparsed", ids)
        _, ctx, _ = scan_text("## Status\nNOT CURRENTLY JUSTIFIED\nVerification: Not checked\n")
        self.assertEqual(ctx["verification"], "NOT_CHECKED")

    def test_live_enums_json_covers_builtins(self):
        live = pgs.load_shared_enums()
        self.assertEqual(live["warnings"], [])
        self.assertIn(pgs.rules.VERIFICATION_NOT_CHECKED, live["verification"])


ATTR_PKG = """# Proof Package

## Claim
The estimator satisfies the stated bound.

## Status
PROVABLE AS STATED
Writer result: DRAFTED_COMPLETE
Verification: Not checked

## Dependency Map
1. Claim depends on O1 and O2.

## Obligation Ledger
{ledger}

## Proof
By the blocking construction we obtain display (3); combining it with (5) gives the claim.

## Verification Checks
- citation identity: pass
"""

GOOD_O1 = """- O1 [Bernstein for blocks] — CLOSED-LOCAL. Closed at: step 2, eq. (3).
  - attribution-candidate: Bernstein inequality for beta-mixing sequences
  - source-hint: Merlevede, Peligrad and Rio (2009)
  - relation: variant
  - reuse-id: SI-1"""
PLAIN_O2 = "- O2 [rate assembly] — CLOSED-LOCAL. Closed at: step 3, eq. (5)."


def attr_scan(o1=GOOD_O1, o2=PLAIN_O2):
    return scan_text(ATTR_PKG.format(ledger=o1 + "\n" + o2))


class AttributionWarnTest(unittest.TestCase):
    """attribution-candidate / reuse-id metadata: WARN tier, never blocks closure."""

    def _warns(self, findings):
        return [f.id for f in findings if f.status == "WARN"]

    def test_well_formed_block_is_clean_and_parsed(self):
        findings, ctx, _ = attr_scan()
        self.assertEqual(self._warns(findings), [])
        self.assertFalse([f for f in findings if f.status == "STRUCTURAL-INCOMPLETE"])
        obs, _, _ = pgs.parse_obligations(pgs.split_sections(ATTR_PKG.format(ledger=GOOD_O1)))
        self.assertEqual(obs[0].fields["relation"], "variant")
        self.assertEqual(obs[0].fields["reuse id"], "SI-1")
        self.assertEqual(obs[0].fields["closed at"], "step 2, eq. (3).")

    def test_unbulleted_keys_are_not_swallowed_into_closed_at(self):
        o1 = ("- O1 [Bernstein] — CLOSED-LOCAL. Closed at: step 2.\n"
              "    attribution-candidate: Bernstein inequality\n"
              "    source-hint: UNKNOWN\n"
              "    relation: exact")
        obs, _, _ = pgs.parse_obligations(pgs.split_sections(ATTR_PKG.format(ledger=o1)))
        self.assertEqual(obs[0].fields["closed at"], "step 2.")
        self.assertEqual(obs[0].fields["source hint"], "UNKNOWN")

    def test_misplaced_on_cited(self):
        o1 = ("- O1 [import] — CLOSED-CITED.\n  - clause used: c\n  - assumption map: (S1)<-(A1)\n"
              "  - conclusion fit: exact\n  - source-status: checked-now\n"
              "  - attribution-candidate: X\n  - source-hint: Y (2001)\n  - relation: exact")
        findings, _, _ = attr_scan(o1)
        self.assertIn("attribution_misplaced", self._warns(findings))

    def test_incomplete_trio(self):
        o1 = "- O1 [b] — CLOSED-LOCAL. Closed at: step 2.\n  - attribution-candidate: Bernstein"
        findings, _, _ = attr_scan(o1)
        self.assertIn("attribution_incomplete", self._warns(findings))

    def test_proof_template_relation_is_redirected(self):
        o1 = GOOD_O1.replace("relation: variant", "relation: proof-template")
        findings, _, _ = attr_scan(o1)
        hit = [f for f in findings if f.id == "attribution_relation_invalid"]
        self.assertTrue(hit)
        self.assertIn("technique_inheritance", hit[0].fix_hint)

    def test_trailing_ledger_line_folded_into_relation_is_not_flagged(self):
        # Acceptance run 2: a stray unindented note after the last obligation is folded
        # into its last field by the parser; the relation's leading value is still valid.
        o2 = PLAIN_O2 + "\nLemmas/Bridges: L1 proves O1; no bridges."
        findings, _, _ = attr_scan(GOOD_O1, o2)
        self.assertEqual(self._warns(findings), [])
        o1 = GOOD_O1.replace("  - reuse-id: SI-1", "") + "\nLemmas/Bridges: L1 proves O1."
        findings, _, _ = attr_scan(o1)
        self.assertNotIn("attribution_relation_invalid", self._warns(findings))
        findings, _, _ = attr_scan(GOOD_O1.replace("relation: variant", "relation: exact-ish"))
        self.assertIn("attribution_relation_invalid", self._warns(findings))

    def test_recalled_theorem_number(self):
        o1 = GOOD_O1.replace("(2009)", "(2009), Theorem 2")
        findings, _, _ = attr_scan(o1)
        self.assertIn("attribution_recalled_number", self._warns(findings))
        o1 = GOOD_O1.replace("(2009)", "(2009), a Lemma-type bound")
        findings, _, _ = attr_scan(o1)
        self.assertNotIn("attribution_recalled_number", self._warns(findings))
        rx = pgs._RECALLED_NUMBER_RE
        for hit in ("theorem 2", "Theorem~2", "Lemma A.3", "Thm. 3.1", "Prop-4", "Theorem II", "lemma iv"):
            self.assertTrue(rx.search("Smith (2001), " + hit), hit)
        for miss in ("Smith (2001)", "a Lemma-type bound", "the correct 2009 version",
                     "Theorem of Hoeffding", "UNKNOWN", "Bernstein-type proposition in"):
            self.assertFalse(rx.search(miss), miss)

    def test_malformed_reuse_id(self):
        findings, _, _ = attr_scan(GOOD_O1.replace("SI-1", "rl3"))
        self.assertIn("reuse_id_malformed", self._warns(findings))

    def test_warn_never_changes_exit_code(self):
        o1 = GOOD_O1.replace("relation: variant", "relation: bogus")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pkg.md"
            p.write_text(ATTR_PKG.format(ledger=o1 + "\n" + PLAIN_O2), encoding="utf-8")
            code, out, _ = run_main(["--proof", str(p)])
        self.assertEqual(code, 0)
        self.assertIn("attribution_relation_invalid", out)
        self.assertIn("WARN (malformed attribution metadata", out)


if __name__ == "__main__":
    unittest.main()
