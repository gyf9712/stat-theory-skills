"""Round-3 integration: recover / anchor subcommands, validate anchoring output, freeze --strict-crosscheck,
remark/example inventory kinds, reviewed_verbatim_sha256, registry cross-checks, migrate message."""
import json
import os
import unittest
from unittest import mock

try:
    import common
except ImportError:
    from . import common

from proofaudit import freeze as freeze_mod
from proofaudit import registry, schemas, store
from proofaudit.codec import canonical_json, sha256_bytes
from proofaudit.store import Workspace


class SimulatedCrash(BaseException):
    """BaseException so commit() cannot handle it: the journal stays behind like after a real crash."""


def one_commit(ws, label="t"):
    with ws.tx() as tx:
        i = tx.alloc("I")
        tx.write_text("check_plan", "plan %s %s" % (label, i))
        tx.commit("test_one", "issue", i)
    return i


class Base(common.WS):
    def setUp(self):
        super().setUp()
        store._FAULT = None
        self.anchor = self.tmp / "outside" / "anchor.jsonl"

    def tearDown(self):
        store._FAULT = None
        super().tearDown()

    def forge_chain(self, mutate):
        ep = self.ws / "audit/state/events.jsonl"
        events = [json.loads(x) for x in ep.read_bytes().decode().split("\n") if x.strip()]
        mutate(events)
        prev, out = store.GENESIS_HASH, []
        for i, ev in enumerate(events, 1):
            ev.pop("event_sha256", None)
            ev["seq"], ev["prev_event_sha256"] = i, prev
            ev["event_sha256"] = sha256_bytes(canonical_json(ev).encode("utf-8"))
            prev = ev["event_sha256"]
            out.append(canonical_json(ev))
        ep.write_bytes(("\n".join(out) + "\n").encode("utf-8"))


class RecoverCommandTests(Base):
    def test_recover_after_injected_crash(self):
        self.init()
        self.ok("freeze")
        ws = Workspace(str(self.ws))
        before = len(ws.read_events())

        def boom(p):
            if p == "after_append":
                raise SimulatedCrash(p)

        store._FAULT = boom
        with self.assertRaises(SimulatedCrash):
            one_commit(ws)
        store._FAULT = None
        self.assertTrue(Workspace(str(self.ws)).pending_journals())
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)                      # the pending journal is reported as an error
        out = self.ok("recover")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["recovered"]), 1)
        self.assertEqual(out["pending"], [])
        self.assertEqual(len(Workspace(str(self.ws)).read_events()), before + 1)
        self.ok("validate")

    def test_recover_on_clean_workspace_is_a_noop(self):
        self.init()
        out = self.ok("recover")
        self.assertEqual(out["recovered"], [])
        self.assertTrue(out["ok"])

    def test_recover_exits_1_while_errors_remain(self):
        self.init()
        self.ok("freeze")
        (self.ws / "audit/state/RESULTS.json").write_bytes(b'{"tampered": true}\n')
        code, out = self.run_cli("recover")
        self.assertEqual(code, 1)
        self.assertFalse(out["ok"])
        self.assertTrue(out["artifact_errors"])


class AnchorCommandTests(Base):
    def test_write_read_verify(self):
        self.init()
        a = self.ok("anchor", "write", "--anchor", str(self.anchor))
        self.assertTrue(a["appended"])
        self.assertFalse(self.ok("anchor", "write", "--anchor", str(self.anchor))["appended"])
        r = self.ok("anchor", "read", "--anchor", str(self.anchor))
        self.assertEqual(len(r["entries"]), 1)
        v = self.ok("anchor", "verify", "--anchor", str(self.anchor))
        self.assertTrue(v["anchored"])
        self.assertEqual(v["errors"], [])

    def test_env_var_supplies_the_anchor_and_commits_extend_it(self):
        self.init()
        with mock.patch.dict(os.environ, {store.ANCHOR_ENV: str(self.anchor)}):
            self.ok("anchor", "write")
            self.ok("freeze")                               # a commit auto-extends the anchor
            heads = [json.loads(x)["seq"] for x in self.anchor.read_bytes().decode().strip().split("\n")]
            self.assertEqual(heads[-1], len(Workspace(str(self.ws)).read_events()))
            self.ok("anchor", "verify")

    def test_verify_without_an_anchor_path_is_a_usage_error(self):
        self.init()
        with mock.patch.dict(os.environ):
            os.environ.pop(store.ANCHOR_ENV, None)
            self.fail("anchor", "verify", expect=2)

    def test_forged_chain_fails_verify_and_blocks_mutation(self):
        self.init()
        self.ok("anchor", "write", "--anchor", str(self.anchor))
        self.ok("freeze", "--anchor", str(self.anchor))
        self.forge_chain(lambda evs: evs[0]["detail"].update({"x": 1}))
        self.assertEqual(self.run_cli("validate")[0], 0)                # unanchored: the forgery is invisible
        out = self.fail("anchor", "verify", "--anchor", str(self.anchor))
        self.assertFalse(out["ok"])
        self.assertTrue(out["errors"])
        self.fail("snapshot", "--anchor", str(self.anchor))             # mutation refused on a forged chain
        code, v = self.run_cli("validate", "--anchor", str(self.anchor))
        self.assertEqual(code, 1)

    def test_anchor_inside_workspace_is_refused(self):
        self.init()
        inside = self.ws / "audit" / "anchor.jsonl"
        self.fail("anchor", "write", "--anchor", str(inside), expect=2)
        self.fail("validate", "--anchor", str(inside), expect=2)
        self.assertFalse(inside.exists())

    def test_relative_anchor_is_refused(self):
        self.init()
        self.fail("anchor", "write", "--anchor", "anchor.jsonl", expect=2)

    def test_anchor_failure_after_commit_is_surfaced(self):
        self.init()
        with mock.patch.object(Workspace, "write_anchor", side_effect=OSError("disk full")):
            out = self.ok("freeze", "--anchor", str(self.anchor))
        self.assertIn("disk full", out.get("anchor_error", ""))


class ValidateAnchoredTests(Base):
    def test_unanchored_validate_says_so(self):
        self.init()
        out = self.ok("validate")
        self.assertIs(out["anchored"], False)
        self.assertIn("accidental", out["assurance_note"])

    def test_anchored_validate(self):
        self.init()
        self.ok("anchor", "write", "--anchor", str(self.anchor))
        out = self.ok("validate", "--anchor", str(self.anchor))
        self.assertIs(out["anchored"], True)
        self.assertIsNone(out["assurance_note"])
        self.assertEqual(out["anchor_seq"], len(Workspace(str(self.ws)).read_events()))

    def test_anchor_configured_but_workspace_never_anchored_is_not_anchored(self):
        self.init()
        out = self.ok("validate", "--anchor", str(self.anchor))
        self.assertIs(out["anchored"], False)
        self.assertTrue(any("no entry" in w for w in out["warnings"]), out)


class FreezeOptionTests(Base):
    def test_strict_crosscheck_is_passed_through(self):
        self.init()
        with mock.patch.object(freeze_mod, "freeze", return_value=({"ok": True})) as m:
            self.ok("freeze", "--strict-crosscheck")
        self.assertTrue(m.call_args[0][3] is True or m.call_args[1].get("strict_crosscheck") is True)
        with mock.patch.object(freeze_mod, "freeze", return_value=({"ok": True})) as m:
            self.ok("freeze")
        self.assertFalse(m.call_args[0][3])

    def test_strict_crosscheck_on_clean_paper(self):
        self.init()
        self.ok("freeze", "--strict-crosscheck")

    def test_migrate_is_clearly_out_of_scope(self):
        code, out = self.run_cli("migrate", workspace=False)
        self.assertEqual(code, 2)
        self.assertIn("out of scope", out["error"])
        from proofaudit.cli import build_parser
        self.assertIn("OUT OF SCOPE", build_parser()._subparsers._group_actions[0].choices["migrate"].description)


REMARK_TEX = common.CLEAN_TEX.replace(r"\newtheorem{assumption}{Assumption}",
                                      "\\newtheorem{assumption}{Assumption}\n\\newtheorem{remark}{Remark}\n"
                                      "\\newtheorem{example}{Example}").replace(
    r"\begin{theorem}\label{thm:main}",
    "\\begin{remark}\\label{rem:r}\nThe bound is not sharp.\n\\end{remark}\n"
    "\\begin{example}\\label{ex:e}\nTake $X_i\\sim N(0,1)$.\n\\end{example}\n"
    "\\begin{theorem}\\label{thm:main}")


class InventoryKindTests(Base):
    TEX = REMARK_TEX

    def test_remark_and_example_rows_validate(self):
        self.init()
        self.ok("freeze")
        kinds = {r["label"]: (r["kind"], r["auditable"]) for r in self.units().values()}
        self.assertEqual(kinds["rem:r"], ("remark", False))
        self.assertEqual(kinds["ex:e"], ("example", False))
        self.assertTrue(kinds["thm:main"][1])
        self.ok("validate")
        st = self.statement(self.uid("rem:r"))
        self.assertEqual(schemas.validate_statement(st), [])
        st["kind"] = "banana"
        self.assertTrue(schemas.validate_statement(st))

    def test_enums_define_inventory_kinds(self):
        e = registry.ENUMS
        self.assertEqual(set(e["inventory_kinds"]) - set(e["theorem_kinds"]), {"remark", "example"})
        self.assertTrue(set(e["auditable_kinds"]) <= set(e["theorem_kinds"]))


class GateVerbatimHashTests(Base):
    def test_gate_records_verbatim_hash_and_formatting_edit_keeps_it(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        self.drive(lem)
        st1 = self.statement(lem)
        self.assertEqual(st1["gate"]["status"], "PASSED")
        self.assertEqual(st1["gate"]["reviewed_verbatim_sha256"], st1["verbatim_sha256"])
        self.paper.write_bytes(self.paper.read_bytes().replace(
            b"For all real $x$,", b"% note\nFor   all real $x$,"))
        r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["reformatted"], [lem])
        st2 = self.statement(lem)
        self.assertNotEqual(st2["verbatim_sha256"], st1["verbatim_sha256"])
        self.assertEqual(st2["gate"]["reviewed_verbatim_sha256"], st1["verbatim_sha256"])   # still the reviewed text
        self.assertEqual(st2["gate"]["reviewed_statement_sha256"], st2["canonical_sha256"])
        self.assertEqual(st2["gate"]["status"], "PASSED")
        self.assertEqual(schemas.validate_statement(st2), [])
        self.assertTrue(Workspace(str(self.ws)).integrity_report()["ok"])

    def test_reviewed_gate_without_verbatim_hash_is_rejected_by_schema(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        self.drive(lem, finalize=False)
        st = self.statement(lem)
        del st["gate"]["reviewed_verbatim_sha256"]
        self.assertTrue(any("reviewed_verbatim_sha256" in e for e in schemas.validate_statement(st)))


class RegistryCrossCheckTests(unittest.TestCase):
    def test_code_constants_exist_in_enums(self):
        self.assertEqual(registry.check_code_constants(), [])

    def test_round2_keys_are_required(self):
        for k in ("review_error_codes", "review_blocking_error_codes", "review_trace_status", "review_providers",
                  "prompt_forbidden_patterns", "dropped_term_disposition", "evidence_ref_types",
                  "paper_citation_max_verification", "claim_status", "unit_verification_status", "writer_result",
                  "inventory_kinds", "open_issue_states"):
            self.assertIn(k, registry._REQUIRED_LISTS)
        self.assertIn("waiver_receipt_kind", registry._REQUIRED_STRINGS)

    def test_validate_rejects_a_broken_enum(self):
        saved = registry.ENUMS["review_blocking_error_codes"]
        try:
            registry.ENUMS["review_blocking_error_codes"] = saved + ["NOT_A_CODE"]
            with self.assertRaises(registry.RegistryError):
                registry._validate()
            registry.ENUMS["review_blocking_error_codes"] = saved
            bad = registry.ENUMS.pop("writer_result")
            with self.assertRaises(registry.RegistryError):
                registry._validate()
            registry.ENUMS["writer_result"] = bad
        finally:
            registry.ENUMS["review_blocking_error_codes"] = saved
            registry.ENUMS.setdefault("writer_result", ["DRAFTED_COMPLETE", "BLOCKED"])
        registry._validate()

    def test_proof_gap_scan_reads_the_new_enums_without_warnings(self):
        import proof_gap_scan
        sh = proof_gap_scan.load_shared_enums()
        self.assertEqual(sh["warnings"], [])
        self.assertEqual(sh["unit"], registry.ENUMS["unit_verification_status"])
        self.assertEqual(sh["writer_results"], registry.ENUMS["writer_result"])


if __name__ == "__main__":
    unittest.main()
