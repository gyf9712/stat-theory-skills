import json
import unittest

try:
    import common
except ImportError:
    from . import common

from proofaudit import state, tex_index
from proofaudit.errors import GateError


class FreezeTests(common.WS):
    def test_clean_freeze_units_and_graph(self):
        self.init()
        out = self.ok("freeze")
        self.assertEqual(out["units"], 3)           # assumption, lemma, theorem (commented env ignored)
        kinds = {r["label"]: r["kind"] for r in self.units().values()}
        self.assertEqual(kinds, {"as:A": "assumption", "lem:id": "lemma", "thm:main": "theorem"})
        g = json.loads((self.ws / "audit/03_dependencies/graph.json").read_text())
        thm, lem, ass = self.uid("thm:main"), self.uid("lem:id"), self.uid("as:A")
        edges = {(e["from"], e["to"], e["type"]) for e in g["edges"]}
        self.assertIn((thm, lem, "syntactic_ref"), edges)
        self.assertIn((thm, ass, "assumption_dependency"), edges)
        self.assertEqual(g["cycles"], [])
        self.assertFalse(self.units()[ass]["auditable"])
        self.assertEqual(sorted(self.units()[thm]["dependency_ids"]), sorted([lem, ass]))
        st = json.loads((self.ws / "audit/01_index/statements/{}.json".format(thm)).read_text())
        self.assertEqual(st["source"]["path"], "paper.tex")
        self.assertTrue(st["verbatim_latex"].startswith("\\begin{theorem}"))
        self.assertGreater(st["source"]["line_end"], st["source"]["line_start"] - 1)

    def test_freeze_twice_requires_new_revision(self):
        self.init()
        self.ok("freeze")
        code, out = self.run_cli("freeze")
        self.assertEqual(code, 2)

    def test_new_revision_never_overwrites_and_marks_consumers_stale(self):
        self.init()
        self.ok("freeze")
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        # finalize the theorem and lemma first so we can see them go stale
        for u in (lem, thm):
            self.drive(u)
        self.assertEqual(self.state(thm), "FINALIZED")
        old = (self.ws / "audit/01_index/statements/history/{}.r001.json".format(lem)).read_bytes()
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2+2x+1", b"x^2+2x+2"))
        code, out = self.run_cli("validate", "--scope", "state")      # stale does not break validation
        self.assertEqual(code, 0)
        code, out = self.run_cli("record", "--kind", "issue", "--input", self.inbox("a.json", {}))
        self.assertEqual(code, 3)                                      # mutating command on stale workspace
        r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["revised"], [lem])
        self.assertEqual(r["revision"], 2)
        self.assertIn(thm, r["stale"])                                 # transitive consumer
        self.assertEqual(self.state(lem), "STATEMENT_FROZEN")
        self.assertEqual(self.units()[lem]["revision"], 2)
        self.assertEqual(self.state(thm), "STALE")
        self.assertEqual(old, (self.ws / "audit/01_index/statements/history/{}.r001.json".format(lem)).read_bytes())
        self.assertTrue((self.ws / "audit/01_index/statements/history/{}.r002.json".format(lem)).exists())
        self.assertTrue((self.ws / "audit/state/freezes/FRZ-0001.json").exists())
        self.assertTrue((self.ws / "audit/state/freezes/FRZ-0002.json").exists())
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_whitespace_move_does_not_invalidate(self):
        self.init()
        self.ok("freeze")
        self.paper.write_bytes(b"\n\n\n" + self.paper.read_bytes())
        r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["revised"], [])
        self.assertEqual(r["stale"], [])

    def test_invalidate_via_snapshot_diff(self):
        self.init()
        self.ok("freeze")
        snap = self.ok("snapshot", "--kind", "audit-baseline")["snapshot_id"]
        ass, thm = self.uid("as:A"), self.uid("thm:main")
        self.paper.write_bytes(self.paper.read_bytes().replace(b"finite variance", b"finite fourth moment"))
        diff_path = self.ws / "audit" / "08_post_repair" / "diff.json"
        d = self.ok("diff", "--from", snap, "--to", "current", "--json-out", str(diff_path))
        self.assertEqual([c["unit_id"] for c in d["statements_changed"]], [ass])
        self.assertEqual(d["assumptions_changed"], [ass])
        out = self.ok("invalidate", "--diff", str(diff_path))
        self.assertIn(thm, out["transitive_consumers"])
        self.assertEqual(self.state(thm), "STALE")
        self.assertEqual(self.state(self.uid("lem:id")), "STATEMENT_FROZEN")   # unrelated unit untouched

    def test_semantic_edge_extends_invalidation(self):
        self.init()
        self.ok("freeze")
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        self.ok("record", "--kind", "edge", "--input",
                self.inbox("e.json", {"from": lem, "to": self.uid("as:A"), "type": "semantic_dependency"}))
        snap = self.ok("snapshot")["snapshot_id"]
        self.paper.write_bytes(self.paper.read_bytes().replace(b"finite variance", b"finite fourth moment"))
        diff_path = self.ws / "audit" / "08_post_repair" / "d2.json"
        self.ok("diff", "--from", snap, "--json-out", str(diff_path))
        out = self.ok("invalidate", "--diff", str(diff_path))
        self.assertIn(lem, out["transitive_consumers"])            # only reachable through the semantic edge

    def test_proof_only_change_stales_unit_only(self):
        self.init()
        self.ok("freeze")
        snap = self.ok("snapshot")["snapshot_id"]
        self.paper.write_bytes(self.paper.read_bytes().replace(b"Expand the square.", b"Expand the square twice."))
        diff_path = self.ws / "audit" / "08_post_repair" / "d3.json"
        d = self.ok("diff", "--from", snap, "--json-out", str(diff_path))
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        self.assertEqual(d["proofs_changed"], [lem])
        out = self.ok("invalidate", "--diff", str(diff_path))
        self.assertEqual(out["marked_stale"], [lem])
        self.assertNotEqual(self.state(thm), "STALE")

    def test_nested_theorem_env_is_ambiguous_fail_closed(self):
        self.TEX = "\\begin{theorem}\\label{a} A \\begin{lemma}\\label{b} B \\end{lemma} \\end{theorem}\n"
        self.paper.write_bytes(self.TEX.encode())
        self.init()
        code, out = self.run_cli("freeze")
        self.assertEqual(code, 1)
        self.assertIn("ambiguities", out)
        self.assertEqual(self.run_cli("freeze", "--allow-ambiguous")[0], 0)

    def test_duplicate_label_blocks(self):
        self.paper.write_bytes(("\\begin{lemma}\\label{x} A \\end{lemma}\n\\begin{lemma}\\label{x} B \\end{lemma}\n").encode())
        self.init()
        code, out = self.run_cli("freeze")
        self.assertEqual(code, 1)

    def test_aliases_and_nested_equation_label(self):
        tex = (r"\newtheorem{thm}{Theorem}\newtheorem{lem}[thm]{Lemma}" "\n"
               r"\begin{lem}" "\nText\n" r"\begin{equation}\label{eq:inner} a=b \end{equation}" "\n"
               r"\label{lem:own}" "\n" r"\end{lem}" "\n"
               r"\begin{thm*} unlabeled \end{thm*}" "\n")
        self.paper.write_bytes(tex.encode())
        self.init()
        self.ok("freeze")
        labels = sorted(r["label"] for r in self.units().values())
        self.assertEqual(labels, ["", "lem:own"])           # label owned by env, not nested equation
        self.assertEqual(len(self.units()), 2)


class InputsClosureTests(common.WS):
    def test_input_closure_and_supplement(self):
        (self.ws / "sec.tex").write_text("\\begin{lemma}\\label{lem:s} S \\end{lemma}\n", encoding="utf-8")
        self.paper.write_bytes(b"\\input{sec}\n\\begin{theorem}\\label{t} T uses \\ref{lem:s} \\end{theorem}\n"
                               b"\\begin{proof} By \\ref{lem:s}. \\end{proof}\n")
        self.init()
        r = self.ok("freeze")
        self.assertEqual(r["units"], 2)
        m = json.loads((self.ws / "audit/state/frozen_manifest.json").read_text())
        self.assertEqual(sorted(f["path"] for f in m["source_files"]), ["paper.tex", "sec.tex"])


class StateMachineTests(common.WS):
    def test_transition_table_rejects_illegal(self):
        for frm, to in [("STATEMENT_FROZEN", "CHECKING"), ("GATE_PASSED", "FINALIZED"), ("CHECKED", "REVIEWED"),
                        ("FINALIZED", "CHECKING"), ("SUPERSEDED", "STALE"), ("REVIEW_TIMEOUT", "FINALIZED")]:
            with self.assertRaises(GateError, msg="%s->%s" % (frm, to)):
                state.check_transition(frm, to)
        state.check_transition("FINALIZED", "STALE")
        state.check_transition("STALE", "STATEMENT_FROZEN")

    def test_cannot_check_before_gate(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        code, out = self.run_cli("advance", "--unit-id", lem, "--to", "CHECKING")
        self.assertEqual(code, 1)
        self.assertIn("illegal transition", out["error"])

    def test_protected_states_not_requestable(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        for target in ("GATE_PASSED", "REVIEWED", "FINALIZED", "REVIEW_PENDING"):
            code, out = self.run_cli("advance", "--unit-id", lem, "--to", target)
            self.assertEqual(code, 1, target)

    def test_review_requires_checked_state(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        code, out = self.run_cli("review-begin", "--role", "unit-review", "--unit-id", lem)
        self.assertEqual(code, 1)

    def test_resume_walks_states(self):
        self.init()
        self.ok("freeze")
        code, out = self.run_cli("resume")
        self.assertEqual(code, 0)
        self.assertIn("statement-gate", out["next"]["command"])

    def test_global_verdict_rules(self):
        res = {"results": {"U-0001": {"auditable": True, "workflow_state": "FINALIZED", "verdict": "AUDIT_PASS"}}}
        iss, calls = {"issues": []}, {"calls": {}}
        self.assertEqual(state.derive_global_verdict(res, iss, calls)[0], "PASS")
        res["results"]["U-0001"]["verdict"] = "AUDIT_PASS_CONDITIONAL"
        self.assertEqual(state.derive_global_verdict(res, iss, calls)[0], "WARN")
        res["results"]["U-0001"]["verdict"] = "ISSUE_RECORDED"
        self.assertEqual(state.derive_global_verdict(res, iss, calls)[0], "FAIL")
        res["results"]["U-0001"]["verdict"] = "AUDIT_PASS"
        iss["issues"].append({"issue_id": "I-0001", "state": "CONFIRMED", "severity": "S3"})
        self.assertEqual(state.derive_global_verdict(res, iss, calls)[0], "WARN")
        iss["issues"][0]["severity"] = "S1"
        self.assertEqual(state.derive_global_verdict(res, iss, calls)[0], "FAIL")
        iss["issues"].clear()
        calls["calls"]["RV-0001"] = {"call_id": "RV-0001", "state": "TIMEOUT"}
        self.assertEqual(state.derive_global_verdict(res, iss, calls)[0], "ERROR")
        calls["calls"]["RV-0001"]["state"] = "PENDING"
        self.assertEqual(state.derive_global_verdict(res, iss, calls)[0], "BLOCKED")
        self.assertEqual(state.derive_global_verdict({"results": {}}, iss, {"calls": {}})[0], "NOT_APPLICABLE")


if __name__ == "__main__":
    unittest.main()
