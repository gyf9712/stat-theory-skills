"""2026-12-15 gap fix found on a real post-repair run (gap #7):

7a. the reviewer of a unit (unit-review, input-review, evidence-review) and of a convergence scope saw graph.json
    but not audit/03_dependencies/semantic_edges.json, so an issue about a recorded semantic dependency could never
    be checked. semantic_edges.json is now a mandatory input of those roles and on the --paths allowlist.
7b. a convergence review run per file cluster could not read the statements its scope cites without making those
    files scope (every frozen source in --paths is scope). review-begin --context-paths ABS... adds frozen sources
    the reviewer reads as context: they are listed in the prompt and the closure matrix, but they add no matrix
    entry and do not count as covered by the review.
"""
import json
import unittest
from pathlib import Path

try:
    import common
    import test_gapfix_20261208 as t08
except ImportError:
    from . import common
    from . import test_gapfix_20261208 as t08

NOTES = r"""\begin{lemma}\label{lem:note}
For all real $y$, $y^2 \ge 0$.
\end{lemma}
\begin{proof}
A square of a real number is nonnegative.
\end{proof}
"""


def _edge(t):
    """one recorded semantic edge, so audit/03_dependencies/semantic_edges.json exists (it is created on first use)"""
    t.ok("record", "--kind", "edge", "--input", t.inbox("edge.json", {"from": t.uid("thm:main"), "to": t.uid("as:A"),
                                                                    "type": "semantic_dependency"}))
    return str((t.ws / "audit/03_dependencies/semantic_edges.json").resolve())


class ContextPathTests(common.WS):
    TEX = common.ERROR_TEX.replace("\\end{document}", "\\input{notes}\n\\end{document}")

    def setUp(self):
        super().setUp()
        self.notes = self.ws / "notes.tex"
        self.notes.write_bytes(NOTES.encode("utf-8"))
        self.init()
        self.ok("freeze")
        self.sem = _edge(self)
        self.lem = self.uid("lem:id")
        self.iid = self.ok("record", "--kind", "issue", "--input",
                           self.inbox("a.json", common.issue_sub(self.lem)))["issue_id"]
        self.validated_evidence(self.lem, self.iid)
        self.confirm(self.iid)

    entry = t08.ConvergenceTests.entry

    def repaired(self, notes_too=False):
        snap = self.ok("snapshot", "--kind", "pre-apply")["snapshot_id"]
        self.assertEqual(t08._set_state(self, self.iid, "FIXED_PENDING_REAUDIT")[0], 0)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2 \\ge x", b"x^2 \\ge 0"))
        if notes_too:
            self.notes.write_bytes(self.notes.read_bytes().replace(b"nonnegative.", b"nonnegative, so the claim holds."))
        self.ok("freeze", "--new-revision")
        return self.ok("diff-record", "--from", snap)["diff_id"]

    def begin(self, did, scope, context=(), expect=0):
        args = ["review-begin", "--role", "convergence", "--diff-id", did, "--paths", str(self.ws / scope)]
        if context:
            args += ["--context-paths", *[str(self.ws / c) if not Path(c).is_absolute() else c for c in context]]
        if expect:
            return self.fail(*args, expect=expect)
        return self.ok(*args)

    def complete_accept(self, cid, did):
        self.ok("review-bind", "--call-id", cid, "--thread-id", "th-" + cid)
        call = self.calls()[cid]
        self.complete(cid, "th-" + cid, "ACCEPT", None, extra={"convergence_check": {
            "diff_id": did, "entries": [self.entry("CLOSED", i) for i in call["closure_issue_ids"]]}})

    def test_context_files_are_read_but_are_not_scope(self):
        did = self.repaired()
        r = self.begin(did, "paper.tex", ["notes.tex"])
        c = self.calls()[r["call_id"]]
        self.assertEqual(c["scope_files"], ["paper.tex"])
        self.assertEqual(c["context_files"], ["notes.tex"])
        self.assertEqual(c["closure_issue_ids"], [self.iid])
        self.assertIn(str(self.notes.resolve()), c["input_paths"])
        prompt = Path(r["prompt_path"]).read_text(encoding="utf-8")
        self.assertIn(str(self.notes.resolve()), prompt)
        matrix = json.loads(Path(next(p for p in c["input_paths"] if p.endswith(".closure_matrix.json")))
                            .read_text(encoding="utf-8"))
        self.assertEqual(matrix["context_files"], ["notes.tex"])
        self.assertEqual(matrix["scope_files"], ["paper.tex"])
        self.assertEqual(matrix["matrix_sha256"], c["closure_matrix_sha256"])
        self.assertIn(self.sem, c["mandatory_paths"])
        self.assertIn(self.sem, prompt)

    def test_context_paths_policy(self):
        did = self.repaired()
        junk = self.ws / "old" / "junk.tex"
        junk.parent.mkdir(exist_ok=True)
        junk.write_text("not a frozen source\n", encoding="utf-8")
        self.begin(did, "paper.tex", [str(junk)], expect=1)              # not a source of the active freeze
        self.begin(did, "paper.tex", ["paper.tex"], expect=1)            # already scope
        self.fail("review-begin", "--role", "convergence", "--diff-id", did, "--context-paths", "notes.tex",
                  expect=2)                                              # relative
        self.fail("review-begin", "--role", "unit-review", "--unit-id", self.lem, "--context-paths",
                  str(self.notes), expect=2)                             # convergence only
        self.assertEqual(self.begin(did, "paper.tex", ["notes.tex", "notes.tex"])["call_id"][:3], "RV-")

    def test_context_does_not_count_as_covered(self):
        did = self.repaired(notes_too=True)
        first = self.begin(did, "paper.tex", ["notes.tex"])["call_id"]
        self.complete_accept(first, did)
        out = self.ok("convergence-verdict", "--diff-id", did, "--no-lock-manifest")
        self.assertTrue(any("not in the scope of any convergence review" in b and "notes.tex" in b
                            for b in out["blockers"]), out["blockers"])
        md = (self.ws / "audit/08_post_repair/CONVERGENCE_VERDICT.md").read_text(encoding="utf-8")
        self.assertIn("scope: paper.tex; context: notes.tex", md)
        second = self.begin(did, "notes.tex", ["paper.tex"])["call_id"]
        self.assertEqual(self.calls()[second]["context_files"], ["paper.tex"])
        self.complete_accept(second, did)
        out = self.ok("convergence-verdict", "--diff-id", did, "--no-lock-manifest")
        self.assertFalse(any("not in the scope" in b for b in out["blockers"]), out["blockers"])
        self.assertEqual({c["call_id"]: c["context_files"] for c in out["convergence_calls"]},
                         {first: ["notes.tex"], second: ["paper.tex"]})


class UnitReviewSemanticEdgeTests(common.WS):
    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")

    def test_unit_review_reads_the_semantic_edges(self):
        sem = _edge(self)
        lem = self.uid("lem:id")
        self.ok("record", "--kind", "statement-gate", "--input",
                self.inbox("gate.json", {"unit_id": lem, "canonical": common.CANONICAL}))
        self.review("statement-gate", lem)
        self.ok("advance", "--unit-id", lem, "--to", "CHECKING")
        self.local_check(lem)
        self.ok("advance", "--unit-id", lem, "--to", "CHECKED")
        r = self.ok("review-begin", "--role", "unit-review", "--unit-id", lem)
        self.assertIn(sem, r["mandatory_paths"])
        self.assertIn(sem, Path(r["prompt_path"]).read_text(encoding="utf-8"))
        gate = next(c for c in self.calls().values() if c["role"] == "statement-gate")
        self.assertNotIn(sem, gate["input_paths"])                       # the statement gate reads no graph


if __name__ == "__main__":
    unittest.main()
