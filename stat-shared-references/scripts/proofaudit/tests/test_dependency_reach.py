"""Which units a refreeze reaches: removed and newly resolved dependencies, and labels inside proofs.

A unit's review rests on the statements it cites. Three ways that basis can change without the unit's own text
changing are covered here: a cited unit is removed, a dangling reference starts resolving to a new unit, and the
cited label sits inside another unit's proof (an equation or step), so that proof's text is what the unit uses.
"""
import json
import unittest

try:
    import common
except ImportError:  # pragma: no cover
    from . import common

LEM = (b"\\begin{lemma}\\label{lem:id}\nFor all real $x$, $(x+1)^2 = x^2+2x+1$.\n\\end{lemma}\n"
       b"\\begin{proof}\nExpand the square.\n\\end{proof}\n")

PROOF_LABEL_TEX = r"""\documentclass{article}
\usepackage{amsthm}
\newtheorem{theorem}{Theorem}
\newtheorem{lemma}{Lemma}
\begin{document}
\begin{lemma}\label{lem:x}
For all real $a$, $a^2 \ge 0$.
\end{lemma}
\begin{proof}
\begin{equation}\label{eq:bound}
a^2 = |a|^2 \ge 0.
\end{equation}
\end{proof}
\begin{theorem}\label{thm:u}
For all real $b$, $b^4 \ge 0$.
\begin{equation}\label{eq:claim}
b^4 = (b^2)^2.
\end{equation}
\end{theorem}
\begin{proof}
Apply \eqref{eq:bound} with $a = b^2$.
\end{proof}
\begin{theorem}\label{thm:v}
For all real $c$, $c^8 \ge 0$.
\end{theorem}
\begin{proof}
By Theorem~\ref{thm:u} and \eqref{eq:claim} with $b = c^2$.
\end{proof}
\end{document}
"""

DANGLING_TEX = common.CLEAN_TEX.replace(
    "By Lemma~\\ref{lem:id} and Chebyshev's inequality.",
    "By Lemma~\\ref{lem:id}, Lemma~\\ref{lem:var} and Chebyshev's inequality.")

VAR_LEMMA = (b"\\begin{lemma}\\label{lem:var}\nThe variance of $\\bar X_n$ is $\\sigma^2/n$.\n\\end{lemma}\n"
             b"\\begin{proof}\nIndependence.\n\\end{proof}\n")


def graph(ws):
    return json.loads((ws / "audit/03_dependencies/graph.json").read_text(encoding="utf-8"))


class RemovedDependencyTests(common.WS):

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem, self.thm = self.uid("lem:id"), self.uid("thm:main")

    def test_removing_a_cited_lemma_stales_its_finalized_consumer(self):
        self.drive(self.lem)
        self.drive(self.thm)
        self.assertEqual(self.state(self.thm), "FINALIZED")
        text = self.paper.read_bytes()
        self.assertIn(LEM, text)
        self.paper.write_bytes(text.replace(LEM, b""))
        out = self.ok("freeze", "--new-revision")
        self.assertIn(self.thm, out["stale"])
        self.assertEqual(self.state(self.lem), "SUPERSEDED")
        self.assertEqual(self.state(self.thm), "STALE")
        reason = self.units()[self.thm]["stale_reason"]
        self.assertIn("depends_on_a_removed_unit", reason)
        self.assertIn("dependency_set_changed", reason)

    def test_an_edit_that_keeps_the_dependencies_leaves_the_consumer(self):
        self.drive(self.lem)
        self.drive(self.thm)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"Expand the square.", b"Expand the square twice."))
        out = self.ok("freeze", "--new-revision")
        self.assertEqual(out["stale"], [self.lem])                     # proof-only change: the lemma alone
        self.assertEqual(self.state(self.thm), "FINALIZED")


class ResolvedDependencyTests(common.WS):
    TEX = DANGLING_TEX

    def test_a_new_unit_that_resolves_a_dangling_reference_stales_the_citing_unit(self):
        self.init()
        self.ok("freeze")
        thm = self.uid("thm:main")
        before = self.units()[thm]["dependency_ids"]
        text = self.paper.read_bytes()
        anchor = b"\\begin{theorem}\\label{thm:main}"
        self.assertIn(anchor, text)
        self.paper.write_bytes(text.replace(anchor, VAR_LEMMA + anchor))
        self.ok("freeze", "--new-revision")
        new = self.uid("lem:var")
        self.assertIn(new, self.units()[thm]["dependency_ids"])
        self.assertNotIn(new, before)
        self.assertEqual(self.state(thm), "STALE")
        self.assertIn("dependency_set_changed", self.units()[thm]["stale_reason"])
        self.assertEqual(self.state(new), "STATEMENT_FROZEN")         # a created unit is new, not stale


class ProofLabelTests(common.WS):
    TEX = PROOF_LABEL_TEX

    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.x, self.u, self.v = self.uid("lem:x"), self.uid("thm:u"), self.uid("thm:v")

    def edges(self):
        return {(e["from"], e["to"], e["type"]) for e in graph(self.ws)["edges"]}

    def test_a_label_inside_a_proof_resolves_to_the_proof_owner(self):
        self.assertIn((self.u, self.x, "proof_ref"), self.edges())
        self.assertIn(self.x, self.units()[self.u]["dependency_ids"])

    def test_a_label_inside_a_statement_is_an_ordinary_dependency(self):
        self.assertIn((self.v, self.u, "syntactic_ref"), self.edges())
        self.assertNotIn((self.v, self.u, "proof_ref"), self.edges())

    def test_a_proof_change_reaches_the_unit_that_cites_a_label_inside_it(self):
        self.paper.write_bytes(self.paper.read_bytes().replace(b"a^2 = |a|^2 \\ge 0.", b"a^2 = a \\cdot a \\ge 0."))
        out = self.ok("freeze", "--new-revision")
        self.assertIn(self.x, out["stale"])
        self.assertIn(self.u, out["stale"])
        self.assertIn("cites_a_label_inside_a_changed_proof", self.units()[self.u]["stale_reason"])
        self.assertNotIn(self.v, out["stale"])                        # v uses u's statement only

    def test_a_proof_change_of_the_citing_unit_does_not_reach_the_cited_unit(self):
        self.paper.write_bytes(self.paper.read_bytes().replace(b"Apply \\eqref{eq:bound} with $a = b^2$.",
                                                               b"Apply \\eqref{eq:bound} once, with $a = b^2$."))
        out = self.ok("freeze", "--new-revision")
        self.assertEqual(out["stale"], [self.u])


if __name__ == "__main__":
    unittest.main()
