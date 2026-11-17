"""diff / invalidate fingerprints for macros, definitions, assumptions, preamble (R1 #12) and kind sets (#22)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import common
except ImportError:
    from . import common

from proofaudit import freeze as fz
from proofaudit import tex_index
from proofaudit.registry import ENUMS
from proofaudit.store import Workspace

RICH = r"""\documentclass{article}
\usepackage{amsthm}
\newtheorem{theorem}{Theorem}
\newtheorem{lemma}{Lemma}
\newtheorem{assumption}{Assumption}
\newtheorem{definition}{Definition}
\newcommand{\E}{\mathbb{E}}
\newcommand{\bound}{\E|X|}
\newcommand{\pf}{\mathrm{pf}}
\newcommand{\unused}{Z}
\begin{document}
\begin{assumption}\label{as:A}
Let $X_1,\dots,X_n$ be i.i.d. with $\E X=\mu$ and finite variance $\sigma^2$.
\end{assumption}
\begin{definition}\label{def:tight}
A family of laws is \emph{tight} if for every $\epsilon>0$ there is a compact set of mass at least $1-\epsilon$.
\end{definition}
\begin{lemma}\label{lem:id}
For all real $x$, $(x+1)^2 = x^2+2x+1$.
\end{lemma}
\begin{proof}
Expand the square.
\end{proof}
\begin{lemma}\label{lem:bd}
It holds that $\bound < \infty$.
\end{lemma}
\begin{proof}
By Jensen's inequality, $\E|X| \le \sqrt{\E X^2}$, see $\pf$.
\end{proof}
\begin{lemma}\label{lem:tt}
Every sequence converging in distribution is tight.
\end{lemma}
\begin{proof}
Standard.
\end{proof}
\begin{theorem}\label{thm:main}
Under Assumption~\ref{as:A}, $\bar X_n \to \mu$ in probability.
\end{theorem}
\begin{proof}
By Lemma~\ref{lem:id} and Chebyshev's inequality.
\end{proof}
\end{document}
"""

AUDITABLE = {"lem:id", "lem:bd", "lem:tt", "thm:main"}


class Fingerprints(common.WS):
    TEX = RICH
    n = 0

    def make(self):
        """Fresh frozen workspace + snapshot; returns snapshot id."""
        type(self).n += 1
        self.ws = self.tmp / ("w%d" % type(self).n)
        self.ws.mkdir()
        self.paper = self.ws / "paper.tex"
        self.paper.write_bytes(self.TEX.encode("utf-8"))
        self.init()
        self.ok("freeze")
        return self.ok("snapshot")["snapshot_id"]

    def affected(self):
        return {r["label"] for r in self.units().values()
                if r["workflow_state"] == "STALE"
                or any(h.get("event") == "new_statement_revision" for h in r["history"])}

    def case(self, old, new, via, tex=None, count=1):
        """Apply one textual mutation through `freeze --new-revision` or `diff` + `invalidate`."""
        self.TEX = tex or RICH
        snap = self.make()
        src = self.paper.read_text(encoding="utf-8")
        self.assertIn(old, src)
        self.paper.write_bytes(src.replace(old, new, count).encode("utf-8"))
        if via == "freeze":
            res = self.ok("freeze", "--new-revision")
            diff = None
        else:
            diff = self.ok("diff", "--from", snap)
            dp = self.scratch / ("d%d.json" % type(self).n)
            dp.write_text(json.dumps(diff), encoding="utf-8")
            res = self.ok("invalidate", "--diff", str(dp))
        return self.affected(), diff, res

    def both(self, old, new, expected, **kw):
        out = {}
        for via in ("freeze", "diff"):
            with self.subTest(via=via):
                aff, diff, res = self.case(old, new, via, **kw)
                self.assertEqual(aff, expected, (via, res))
                out[via] = (diff, res)
        return out

    # ---- macros -----------------------------------------------------------------------------------------
    def test_macro_change_stales_exactly_the_transitive_users(self):
        out = self.both(r"\newcommand{\E}{\mathbb{E}}", r"\newcommand{\E}{\mathbf{E}}",
                        {"as:A", "lem:bd", "thm:main"})            # \E -> \bound -> lem:bd; as:A -> thm:main
        d = out["diff"][0]
        self.assertEqual(d["macros_changed"], ["\\E"])
        self.assertEqual(set(d["macro_impacts"]), {"\\E", "\\bound"})
        self.assertFalse(d["empty"])
        self.assertFalse(d["stale_all"])

    def test_newcommand_change_of_a_single_macro(self):
        out = self.both(r"\newcommand{\bound}{\E|X|}", r"\newcommand{\bound}{\E|X|^2}", {"lem:bd"})
        self.assertEqual(out["diff"][0]["dependency_statement_units"], [self.uid("lem:bd")])

    def test_macro_used_only_in_a_proof_stales_that_unit_only(self):
        out = self.both(r"\newcommand{\pf}{\mathrm{pf}}", r"\newcommand{\pf}{\mathrm{proof}}", {"lem:bd"})
        d = out["diff"][0]
        self.assertEqual(d["dependency_statement_units"], [])
        self.assertEqual(d["dependency_proof_units"], [self.uid("lem:bd")])

    def test_unused_macro_change_makes_diff_nonempty_but_stales_nothing(self):
        out = self.both(r"\newcommand{\unused}{Z}", r"\newcommand{\unused}{W}", set())
        d = out["diff"][0]
        self.assertFalse(d["empty"])
        self.assertEqual(d["macros_changed"], ["\\unused"])
        self.assertEqual(d["sources_changed"], ["paper.tex"])

    def test_new_macro_definition_is_a_macro_change(self):
        out = self.both(r"\newcommand{\unused}{Z}", "\\newcommand{\\unused}{Z}\n\\DeclareMathOperator{\\argmax}{arg\\,max}",
                        set())
        self.assertEqual(out["diff"][0]["macros_changed"], ["\\argmax"])

    def test_newtheorem_change_stales_every_unit_of_that_environment(self):
        self.both(r"\newtheorem{lemma}{Lemma}", r"\newtheorem{lemma}{Lemma}[section]",
                  {"lem:id", "lem:bd", "lem:tt", "thm:main"})      # thm:main consumes lem:id

    def test_preamble_residue_change_is_unlocalizable_and_stales_all_auditable(self):
        out = self.both(r"\usepackage{amsthm}", "\\usepackage{amsthm}\n\\usepackage{amssymb}",
                        AUDITABLE)
        d = out["diff"][0]
        self.assertTrue(d["stale_all"])
        self.assertTrue(d["preamble_changed"])
        self.assertTrue(any(r.startswith("preamble_changed") for r in d["stale_all_reasons"]))

    def test_title_and_author_edits_do_not_count_as_preamble_change(self):
        tex = RICH.replace(r"\begin{document}", "\\title{A title}\n\\author{Someone}\n\\begin{document}")
        self.both(r"\title{A title}", r"\title{Another title}", set(), tex=tex)

    # ---- comments / whitespace -------------------------------------------------------------------------
    def test_comment_only_changes_stale_nothing_anywhere(self):
        for old, new in ((r"\newcommand{\unused}{Z}", "\\newcommand{\\unused}{Z} % scratch"),
                         ("Expand the square.", "Expand the square. % trivial"),
                         ("It holds that $\\bound < \\infty$.", "It holds % obvious\nthat $\\bound < \\infty$."),
                         (r"\usepackage{amsthm}", "% math packages\n\\usepackage{amsthm}")):
            with self.subTest(old=old):
                out = self.both(old, new, set())
                d = out["diff"][0]
                self.assertFalse(d["empty"])                       # the source did change
                self.assertEqual(d["statements_changed"], [])
                self.assertEqual(d["macros_changed"], [])
                self.assertFalse(d["preamble_changed"])
                self.assertFalse(d["stale_all"])

    def test_comment_inside_statement_is_reported_as_reformatted_not_changed(self):
        _, d, _ = self.case("It holds that $\\bound < \\infty$.", "It holds % obvious\nthat $\\bound < \\infty$.", "diff")
        self.assertEqual([x["unit_id"] for x in d["statements_reformatted"]], [self.uid("lem:bd")])
        self.assertEqual(d["statements_changed"], [])

    def test_whitespace_only_source_change_is_nonempty_but_harmless(self):
        out = self.both("\\begin{document}", "\\begin{document}\n\n\n", set())
        self.assertFalse(out["diff"][0]["empty"])

    def test_untouched_source_gives_an_empty_diff(self):
        snap = self.make()
        d = self.ok("diff", "--from", snap)
        self.assertTrue(d["empty"])
        self.assertEqual(d["sources_changed"], [])

    # ---- proofs ----------------------------------------------------------------------------------------
    def test_proof_only_change_stales_only_that_unit(self):
        out = self.both("Expand the square.", "Expand the square twice.", {"lem:id"})
        self.assertEqual(out["diff"][0]["proofs_changed"], [self.uid("lem:id")])

    # ---- assumptions / definitions ------------------------------------------------------------------------
    def test_global_assumption_text_change_is_localised_through_edges(self):
        out = self.both("finite variance $\\sigma^2$", "finite fourth moment $\\sigma^4$", {"as:A", "thm:main"})
        d = out["diff"][0]
        self.assertEqual(d["assumptions_changed"], [self.uid("as:A")])
        self.assertFalse(d["stale_all"])

    def test_assumption_change_with_an_unreferenced_dependent_stales_all_auditable(self):
        tex = RICH.replace("For all real $x$, $(x+1)^2", "Under the standing assumptions, for all real $x$, $(x+1)^2")
        out = self.both("finite variance $\\sigma^2$", "finite fourth moment $\\sigma^4$", AUDITABLE | {"as:A"},
                        tex=tex)
        d = out["diff"][0]
        self.assertTrue(d["stale_all"])
        self.assertTrue(any("mentions_assumptions_without_edge" in r for r in d["stale_all_reasons"]))

    def test_definition_change_reaches_units_using_the_defined_term(self):
        out = self.both("compact set of mass at least $1-\\epsilon$", "compact set of mass at least $1-\\epsilon/2$",
                        {"def:tight", "lem:tt"})
        self.assertFalse(out["diff"][0]["stale_all"])

    def test_definition_without_extractable_term_is_unlocalizable(self):
        tex = RICH.replace("\\emph{tight}", "tight")
        out = self.both("at least $1-\\epsilon$", "at least $1-\\epsilon/2$", AUDITABLE | {"def:tight"}, tex=tex)
        self.assertTrue(any("definition_without_extractable_term" in r for r in out["diff"][0]["stale_all_reasons"]))

    # ---- legacy / robustness --------------------------------------------------------------------------------
    def test_missing_fingerprints_with_changed_sources_stales_all(self):
        snap = self.make()
        ws = Workspace(str(self.ws))
        with ws.tx() as tx:
            m = tx.doc("frozen_manifest")
            m.pop("fingerprints")
            tx.set_doc("frozen_manifest", m)
            tx.commit("test_strip_fingerprints")
        self.paper.write_bytes(self.paper.read_bytes().replace(b"Standard.", b"Standard. % c"))
        res = self.ok("freeze", "--new-revision")
        self.assertTrue(any("fingerprints_unavailable" in r for r in res["stale_all_reasons"]))
        self.assertEqual({r["label"] for r in self.units().values() if r["workflow_state"] == "STALE"}, AUDITABLE)

    def test_tampered_diff_file_rejected(self):
        snap = self.make()
        self.paper.write_bytes(self.paper.read_bytes().replace(b"Standard.", b"Standard!"))
        d = self.ok("diff", "--from", snap)
        d["stale_all"] = True
        code, _ = self.run_cli("invalidate", "--diff", self.write(d))
        self.assertEqual(code, 1)

    def write(self, d):
        p = self.scratch / "tamper.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        return str(p)

    def test_macro_parser_handles_common_definition_forms(self):
        txt = ("\\newcommand*\\E[1]{\\mathbb{E}[#1]}\n\\def\\ab#1#2{#1+#2}\n\\DeclareMathOperator*{\\argmax}{arg\\,max}\n"
               "\\newtheorem{lem}[thm]{Lemma}\n\\newenvironment{pf}{\\begin{proof}}{\\end{proof}}\n"
               "\\let\\oldE\\E\n\\renewcommand{\\E}{\\mathbb{E}} % trailing\n")
        names = [d["name"] for d in tex_index.find_macro_defs(tex_index.mask_comments(txt))]
        self.assertEqual(names, ["\\E", "\\ab", "\\argmax", "env:lem", "env:pf", "\\oldE", "\\E"])


class KindSetTests(common.WS):
    """#22: inventory_kinds vs auditable_kinds, and agreement with scripts/proof_index.py."""

    def test_defaults_come_from_enums_and_missing_keys_are_reported(self):
        ks = tex_index.kind_sets()
        self.assertEqual(ks["auditable_kinds"], ENUMS["auditable_kinds"])
        if "inventory_kinds" in ENUMS:
            self.assertEqual(ks["inventory_kinds"], ENUMS["inventory_kinds"])
            self.assertTrue(ks["inventory_from_enums"])
        else:
            self.assertEqual(ks["inventory_kinds"], ENUMS["theorem_kinds"])
            self.assertIn("inventory_kinds", ks["missing_enum_keys"])
        self.assertTrue(set(ks["auditable_kinds"]) <= set(ks["inventory_kinds"]))

    def test_remark_and_example_are_inventoried_but_never_audited(self):
        tex = ("\\newtheorem{theorem}{Theorem}\n\\newtheorem{remark}{Remark}\n\\newtheorem{example}{Example}\n"
               "\\begin{theorem}\\label{t} T. \\end{theorem}\n\\begin{remark}\\label{r} R. \\end{remark}\n"
               "\\begin{example}\\label{e} E. \\end{example}\n\\begin{rem}\\label{r2} R2. \\end{rem}\n")
        self.paper.write_bytes(tex.encode("utf-8"))
        inv = list(ENUMS["theorem_kinds"]) + ["remark", "example"]
        with mock.patch.object(tex_index, "INVENTORY_KINDS", inv):
            self.init()
            self.ok("freeze")
            rows = {r["label"]: r for r in self.units().values()}
        self.assertEqual(set(rows), {"t", "r", "e", "r2"})
        self.assertTrue(rows["t"]["auditable"])
        self.assertFalse(rows["r"]["auditable"] or rows["e"]["auditable"] or rows["r2"]["auditable"])
        self.assertEqual({rows[k]["kind"] for k in ("r", "r2")}, {"remark"})

    def test_default_inventory_excludes_remark_when_enums_has_no_such_key(self):
        if "inventory_kinds" in ENUMS:
            self.skipTest("enums.json already defines inventory_kinds")
        tex = "\\newtheorem{remark}{Remark}\n\\begin{remark}\\label{r} R. \\end{remark}\n"
        self.paper.write_bytes(tex.encode("utf-8"))
        self.init()
        self.ok("freeze")
        self.assertEqual(self.units(), {})

    # -- agreement with proof_index.py ---------------------------------------------------------------------
    def proof_index_labels(self, main):
        import proof_index as pi
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "o.json"
            pi.main(["--main", str(main), "--json-out", str(out)])
            data = json.loads(out.read_text(encoding="utf-8"))
        return {u["label"] for u in data["inventory"] if u["label"]}, {u["label"]: u["env_type"] for u in data["inventory"]
                                                                       if u["label"]}

    def builtin_labels(self, main):
        scan = fz.scan_sources(Workspace(str(Path(main).parent)), {"main": str(main), "supplement": None})
        return {u["label"] for u in scan["units"] if u["label"]}

    def fixtures(self):
        root = common.SCRIPTS / "tests" / "fixtures" / "proof_index_v2"
        found = [root / "a" / "paper.tex", root / "b" / "paper.tex", root / "f" / "main.tex"]
        self.assertTrue(all(p.exists() for p in found), found)
        own = self.tmp / "own.tex"
        own.write_bytes(common.CLEAN_TEX.encode("utf-8"))
        return found + [own]

    def test_both_indexers_agree_on_labels_for_the_fixtures(self):
        sys.path.insert(0, str(common.SCRIPTS))
        inv = list(ENUMS.get("inventory_kinds") or ENUMS["theorem_kinds"]) + ["remark", "example"]
        for main in self.fixtures():
            with self.subTest(fixture=str(main.relative_to(common.SCRIPTS) if common.SCRIPTS in main.parents
                                          else main.name)):
                theirs_all, kinds = self.proof_index_labels(main)
                # 1) with the inventory aligned (remark/example inventoried) the label sets are identical
                with mock.patch.object(tex_index, "INVENTORY_KINDS", inv):
                    self.assertEqual(self.builtin_labels(main), theirs_all)
                # 2) with the default inventory they differ exactly by the remark/example labels
                if "inventory_kinds" not in ENUMS:
                    mine = self.builtin_labels(main)
                    self.assertEqual(theirs_all - mine, {l for l, k in kinds.items() if k in ("remark", "example")})
                    self.assertEqual(mine - theirs_all, set())


if __name__ == "__main__":
    unittest.main()
