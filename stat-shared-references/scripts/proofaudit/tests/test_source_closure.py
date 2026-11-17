r"""R2 #12 (source closure): workspace-local .sty/.cls reached through \usepackage, \RequirePackage, \documentclass
and \LoadClass are part of the audited source manifest and fingerprints."""
import unittest
from pathlib import Path

try:
    import common
except ImportError:
    from . import common

from proofaudit import freeze as fz
from proofaudit import tex_index
from proofaudit.errors import StaleError
from proofaudit.store import Workspace

PAPER = r"""\documentclass{mycls}
\usepackage{amsmath,mymacros}
% \usepackage{commented_out}
\begin{document}
\begin{mylem}\label{lem:e}
It holds that $\E X < \infty$.
\end{mylem}
\begin{proof}
Obvious.
\end{proof}
\begin{mylem}\label{lem:plain}
For all real $x$, $x + 0 = x$.
\end{mylem}
\begin{proof}
Trivial.
\end{proof}
\end{document}
"""

MYCLS = r"""\ProvidesClass{mycls}
\LoadClass{article}
\RequirePackage{inner}
\RequirePackage{amsthm}
"""

INNER = r"""\ProvidesPackage{inner}
\newcommand{\Var}{\operatorname{Var}}
"""

MYMACROS = r"""\ProvidesPackage{mymacros}
\newtheorem{mylem}{Lemma}
\newcommand{\E}{\mathbb{E}}
\newcommand{\bal}{\begin{align}}
\newcommand{\eal}{\end{align}}
"""


class ClosureBase(common.WS):
    TEX = PAPER

    def setUp(self):
        super().setUp()
        (self.ws / "mycls.cls").write_bytes(MYCLS.encode("utf-8"))
        (self.ws / "inner.sty").write_bytes(INNER.encode("utf-8"))
        (self.ws / "mymacros.sty").write_bytes(MYMACROS.encode("utf-8"))

    def frozen(self):
        self.init()
        return self.ok("freeze")

    def manifest(self):
        import json
        return json.loads((self.ws / "audit/state/frozen_manifest.json").read_text(encoding="utf-8"))

    def stale_labels(self):
        return {r["label"] for r in self.units().values() if r["workflow_state"] == "STALE"}

    def edit(self, name, old, new):
        p = self.ws / name
        t = p.read_text(encoding="utf-8")
        self.assertIn(old, t)
        p.write_bytes(t.replace(old, new, 1).encode("utf-8"))


class ClosureManifestTests(ClosureBase):
    def test_local_style_and_class_files_enter_the_manifest(self):
        res = self.frozen()
        paths = {f["path"] for f in self.manifest()["source_files"]}
        self.assertEqual(paths, {"paper.tex", "mycls.cls", "mymacros.sty", "inner.sty"})
        roles = {f["path"]: f.get("role") for f in self.manifest()["source_files"]}
        self.assertEqual(roles["mymacros.sty"], "style")
        self.assertIsNone(roles["paper.tex"])
        # begin/end inside macro bodies of the .sty must not become an ambiguity
        self.assertEqual(res["ambiguities"], [])

    def test_theorem_environment_declared_in_a_sty_is_indexed(self):
        self.frozen()
        self.assertEqual({r["label"] for r in self.units().values()}, {"lem:e", "lem:plain"})
        self.assertTrue(all(r["kind"] == "lemma" for r in self.units().values()))

    def test_system_packages_and_comments_are_skipped_quietly(self):
        res = self.frozen()
        names = {f["path"] for f in self.manifest()["source_files"]}
        self.assertNotIn("amsmath.sty", names)
        self.assertNotIn("commented_out.sty", names)
        self.assertFalse([w for w in res["warnings"] if w.get("code") in ("input_not_found", "closure_path_rejected")])

    def test_fingerprints_record_style_macros(self):
        self.frozen()
        fp = self.manifest()["fingerprints"]
        self.assertIn("\\E", fp["macros"])
        self.assertIn("\\Var", fp["macros"])
        self.assertIn("mymacros.sty", fp["residue"]["files"])
        self.assertIn("mycls.cls", fp["residue"]["files"])

    def test_discover_inputs_without_root_keeps_the_old_behaviour(self):
        order, _ = tex_index.discover_inputs(self.paper, lambda p: Path(p).read_text(encoding="utf-8"))
        self.assertEqual([p.name for p in order], ["paper.tex"])
        order, _ = tex_index.discover_inputs(self.paper, lambda p: Path(p).read_text(encoding="utf-8"),
                                             root=self.ws)
        self.assertEqual({p.name for p in order}, {"paper.tex", "mycls.cls", "mymacros.sty", "inner.sty"})


class ClosureStalenessTests(ClosureBase):
    def test_changing_a_local_sty_macro_stales_exactly_the_dependent_unit(self):
        self.frozen()
        self.edit("mymacros.sty", r"\newcommand{\E}{\mathbb{E}}", r"\newcommand{\E}{\mathbb{E}^{*}}")
        res = self.ok("freeze", "--new-revision")
        self.assertEqual(res["macros_changed"], ["\\E"])
        self.assertEqual(self.stale_labels() | {r["label"] for r in self.units().values()
                                                if any(h.get("event") == "new_statement_revision"
                                                       for h in r["history"])}, {"lem:e"})

    def test_macro_defined_two_levels_down_in_a_required_package(self):
        self.TEX = PAPER.replace(r"$\E X < \infty$", r"$\Var(X) < \infty$")
        self.paper.write_bytes(self.TEX.encode("utf-8"))
        self.frozen()
        self.edit("inner.sty", r"\operatorname{Var}", r"\operatorname{Variance}")
        self.ok("freeze", "--new-revision")
        self.assertEqual(self.stale_labels(), {"lem:e"})

    def test_non_macro_change_in_a_sty_stales_everything(self):
        self.frozen()
        self.edit("mymacros.sty", r"\ProvidesPackage{mymacros}", "\\ProvidesPackage{mymacros}\n\\theoremstyle{remark}")
        res = self.ok("freeze", "--new-revision")
        self.assertTrue(res["stale_all_reasons"], res)
        self.assertEqual(self.stale_labels(), {"lem:e", "lem:plain"})
        stale = self.units()
        for u in stale.values():
            self.assertTrue(u.get("stale_reason"), "resume must be able to say why: %s" % u)

    def test_unrelated_macro_in_a_sty_stales_nothing(self):
        self.frozen()
        self.edit("mymacros.sty", r"\newcommand{\bal}{\begin{align}}", r"\newcommand{\bal}{\begin{align*}}")
        self.ok("freeze", "--new-revision")
        self.assertEqual(self.stale_labels(), set())

    def test_edit_of_a_sty_makes_the_freeze_stale(self):
        self.frozen()
        ws = Workspace(str(self.ws))
        self.assertIsNotNone(fz.check_fresh(ws))
        self.edit("mymacros.sty", r"\mathbb{E}", r"\mathrm{E}")
        with self.assertRaises(StaleError) as cm:
            fz.check_fresh(Workspace(str(self.ws)))
        self.assertEqual([c["path"] for c in cm.exception.detail["changed"]], ["mymacros.sty"])

    def test_diff_sees_a_sty_change(self):
        self.frozen()
        snap = self.ok("snapshot")["snapshot_id"]
        self.edit("mymacros.sty", r"\newcommand{\E}{\mathbb{E}}", r"\newcommand{\E}{\mathbb{E}^{*}}")
        d = self.ok("diff", "--from", snap)
        self.assertEqual(d["macros_changed"], ["\\E"])
        self.assertFalse(d["empty"])


class ClosureContainmentTests(ClosureBase):
    def test_package_outside_the_workspace_is_not_followed(self):
        outside = self.tmp / "elsewhere"
        outside.mkdir()
        (outside / "evil.sty").write_bytes(b"\\newcommand{\\E}{pwn}\n")
        self.TEX = PAPER.replace(r"\usepackage{amsmath,mymacros}", r"\usepackage{../elsewhere/evil}")
        self.paper.write_bytes(self.TEX.encode("utf-8"))
        res = self.frozen()
        self.assertNotIn("evil.sty", {Path(f["path"]).name for f in self.manifest()["source_files"]})
        self.assertTrue([w for w in res["warnings"] if w.get("code") == "closure_path_rejected"], res["warnings"])

    def test_package_reached_through_a_junction_is_not_followed(self):
        import subprocess
        real = self.tmp / "realdir"
        real.mkdir()
        (real / "jpkg.sty").write_bytes(b"\\newcommand{\\E}{pwn}\n")
        link = self.ws / "sub"
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True)
        if r.returncode != 0:
            self.skipTest("cannot create a junction here")
        try:
            self.TEX = PAPER.replace(r"\usepackage{amsmath,mymacros}", r"\usepackage{sub/jpkg}")
            self.paper.write_bytes(self.TEX.encode("utf-8"))
            res = self.frozen()
            self.assertNotIn("jpkg.sty", {Path(f["path"]).name for f in self.manifest()["source_files"]})
            self.assertTrue([w for w in res["warnings"] if w.get("code") == "closure_path_rejected"])
        finally:
            subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True)


if __name__ == "__main__":
    unittest.main()
