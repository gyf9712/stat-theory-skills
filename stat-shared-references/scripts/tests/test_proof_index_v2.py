"""
Regression tests for proof_index.py v1.1.0 (review items S1, S2, S7-S11, S13).

Run:
    uv run python -m unittest discover -s <scripts>\\tests -p "test_proof_index_v2.py"

Fixtures in tests/fixtures/proof_index_v2/ are copies of the synthetic repro
files from the review (a, b, d, e, f). Other cases are generated on the fly in
temp dirs so line endings / encodings are explicit.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
FIX = HERE / "fixtures" / "proof_index_v2"
sys.path.insert(0, str(SCRIPTS))

import proof_index as pi  # noqa: E402


def run(main, supplement=None, mode=None, extra=()):
    """In-process CLI run; returns (exit_code, parsed_json)."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "o.json"
        argv = ["--main", str(main), "--json-out", str(out)]
        if supplement is not None:
            argv += ["--supplement", str(supplement)]
        if mode is not None:
            argv += ["--supplement-mode", mode]
        argv += list(extra)
        rc = pi.main(argv)
        data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    return rc, data


def by_label(data):
    return {u["label"]: u for u in data["inventory"] if u["label"]}


def fids(data):
    return [f["id"] for f in data["findings"]]


def findings(data, fid):
    return [f for f in data["findings"] if f["id"] == fid]


def write(path: Path, text: str, newline="\n", encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", newline).encode(encoding))
    return path


class S1Attribution(unittest.TestCase):
    def test_b_no_dependency_cycle(self):
        rc, d = run(FIX / "b" / "paper.tex")
        self.assertNotIn("dependency_cycle", fids(d))
        self.assertEqual(rc, 0)
        u = by_label(d)
        self.assertEqual(u["thm:main"]["depends_on"], ["lem:a"])
        self.assertEqual(u["lem:a"]["depends_on"], [])
        self.assertIn("thm:main", u["lem:a"]["mentions"])

    def test_e_two_file_edge_not_reversed(self):
        rc, d = run(FIX / "e" / "main.tex", FIX / "e" / "supp.tex")
        u = by_label(d)
        self.assertIn("lem:s1", u["thm:main"]["depends_on"])
        self.assertNotIn("thm:main", u["lem:s1"]["depends_on"])
        self.assertNotIn("dependency_cycle", fids(d))
        self.assertEqual(d["reference_mode"], "two-file")
        self.assertIn("attribution_inferred", fids(d))

    def test_explicit_title_and_title_refs_not_dependencies(self):
        rc, d = run(FIX / "a" / "paper.tex")
        u = by_label(d)
        # Proof of Theorem~\ref{thm:main} sits after lemma/remark yet binds to the theorem.
        self.assertEqual(u["thm:main"]["proof_attribution"], ["explicit-title"])
        self.assertIn("lem:a", u["thm:main"]["depends_on"])
        self.assertNotIn("thm:main", u["thm:main"]["depends_on"])
        # lem:a's proof says "we do not use it" about thm:main -> mention, no cycle
        self.assertNotIn("thm:main", u["lem:a"]["depends_on"])
        self.assertIn("thm:main", u["lem:a"]["mentions"])
        self.assertNotIn("dependency_cycle", fids(d))
        # remark is never a proof target
        self.assertEqual(u["rem:r"]["proof_attribution"], [])

    def test_remark_and_definition_do_not_capture_proof(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "p.tex", r"""\newtheorem{lemma}{Lemma}
\newtheorem{remark}{Remark}
\newtheorem{definition}{Definition}
\begin{lemma}\label{lem:x}X\end{lemma}
\begin{definition}\label{def:d}D\end{definition}
\begin{remark}\label{rem:r}R\end{remark}
\begin{proof}Uses Definition~\ref{def:d}.\end{proof}
""")
            rc, d = run(m)
        u = by_label(d)
        self.assertEqual(u["lem:x"]["depends_on"], ["def:d"])
        self.assertEqual(u["rem:r"]["depends_on"], [])

    def test_ambiguity_emits_warn_not_guess(self):
        rc, d = run(FIX / "f" / "main.tex")
        amb = findings(d, "attribution_ambiguous")
        self.assertEqual(len(amb), 1)
        self.assertEqual(amb[0]["status"], "WARN")
        self.assertEqual(sorted(amb[0]["evidence"]["candidates"]), ["lem:s1", "lem:s2"])
        for u in d["inventory"]:
            self.assertEqual(u["depends_on"], [])

    def test_explicit_title_resolves_ambiguity(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "p.tex", r"""\begin{lemma}\label{lem:1}A\end{lemma}
\begin{lemma}\label{lem:2}B\end{lemma}
\begin{proof}[Proof of Lemma~\ref{lem:1}] By Lemma~\ref{lem:2}.\end{proof}
""")
            rc, d = run(m)
        self.assertNotIn("attribution_ambiguous", fids(d))
        self.assertEqual(by_label(d)["lem:1"]["depends_on"], ["lem:2"])

    def test_true_cycle_still_detected(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "c.tex", r"""\begin{lemma}\label{lem:a}A\end{lemma}
\begin{proof}By Lemma~\ref{lem:b}.\end{proof}
\begin{lemma}\label{lem:b}B\end{lemma}
\begin{proof}By Lemma~\ref{lem:a}.\end{proof}
""")
            rc, d = run(m)
        self.assertIn("dependency_cycle", fids(d))
        self.assertEqual(rc, 1)

    def test_sketch_is_attributed_but_leaves_the_result_unproved(self):
        # A "Proof sketch" after the theorem must not take the full proof's owner.
        tex = (r"\documentclass{article}\newtheorem{theorem}{Theorem}\begin{document}"
               "\n" r"\begin{theorem}\label{thm:m}$a \le b$.\end{theorem}"
               "\n" r"\begin{proof}[Proof sketch]Idea.\end{proof}"
               "\n" r"\appendix\section{Proofs}"
               "\n" r"\begin{proof}Full argument.\end{proof}" "\n" r"\end{document}" "\n")
        with tempfile.TemporaryDirectory() as td:
            rc, d = run(write(Path(td) / "p.tex", tex))
        self.assertEqual(by_label(d)["thm:m"]["proof_attribution"],
                         ["nearest-unproved (sketch)", "nearest-unproved"])
        self.assertNotIn("proof_without_statement", fids(d))


class S2Environments(unittest.TestCase):
    def test_a_aliases_starred_and_owned_label(self):
        rc, d = run(FIX / "a" / "paper.tex")
        u = by_label(d)
        self.assertEqual(u["thm:alias"]["env_type"], "theorem")
        self.assertEqual(u["thm:alias"]["env_name"], "thm")
        # the theorem's own label, not the nested equation's
        self.assertIn("thm:main", u)
        self.assertNotIn("eq:inner", u)
        starred = [x for x in d["inventory"] if x["env_name"] == "theorem*"]
        self.assertEqual(len(starred), 1)
        self.assertTrue(starred[0]["starred"])
        self.assertEqual(starred[0]["env_type"], "theorem")

    def test_first_label_is_owned_not_nested(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "p.tex", r"""\begin{theorem}
\begin{align}\label{eq:one} a&=b \end{align}
Text.\label{thm:real}
\end{theorem}
""")
            rc, d = run(m)
        self.assertEqual(d["inventory"][0]["label"], "thm:real")

    def test_newtheorem_defn_conj_declaretheorem(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "p.tex", r"""\newtheorem{defn}{Definition}
\newtheorem{conj}[defn]{Conjecture}
\newtheorem*{mainthm}{Main Theorem}
\newtheorem{ex}{Example}
\declaretheorem[name=Lemma]{mylem}
\newtheorem{obs}{Observation}
\begin{defn}\label{d1}D\end{defn}
\begin{conj}\label{c1}C\end{conj}
\begin{mainthm}\label{m1}M\end{mainthm}
\begin{ex}\label{e1}E\end{ex}
\begin{mylem}\label{l1}L\end{mylem}
\begin{obs}\label{o1}O\end{obs}
\begin{hypothesis}\label{h1}H\end{hypothesis}
\begin{property}\label{p1}P\end{property}
""")
            rc, d = run(m)
        kinds = {u["label"]: u["env_type"] for u in d["inventory"]}
        self.assertEqual(kinds, {"d1": "definition", "c1": "conjecture", "m1": "theorem",
                                 "e1": "example", "l1": "lemma", "h1": "hypothesis",
                                 "p1": "property"})
        unk = findings(d, "unknown_theorem_env")
        self.assertEqual([f["evidence"]["env_name"] for f in unk], ["obs"])
        self.assertEqual(unk[0]["status"], "WARN")


class S7Input(unittest.TestCase):
    def test_f_nested_input_reports_true_file_and_line(self):
        rc, d = run(FIX / "f" / "main.tex")
        u = by_label(d)
        self.assertEqual(u["lem:s1"]["file"], "sections/s1.tex")
        self.assertEqual(u["lem:s2"]["file"], "sections/s2.tex")
        self.assertEqual(u["lem:s2"]["line"], 1)
        und = findings(d, "undefined_ref")
        self.assertEqual(len(und), 1)
        self.assertEqual(und[0]["evidence"]["file"], "sections/s2.tex")
        self.assertEqual(und[0]["evidence"]["line"], 2)
        self.assertEqual(und[0]["evidence"]["target"], "lem:nonexistent")

    def test_main_dir_resolution_wins_then_including_dir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            write(root / "main.tex", "\\input{sections/a}\n")
            write(root / "sections" / "a.tex", "\\input{b}\n")
            write(root / "b.tex", "\\begin{lemma}\\label{lem:root}R\\end{lemma}\n")
            write(root / "sections" / "b.tex", "\\begin{lemma}\\label{lem:sec}S\\end{lemma}\n")
            rc, d = run(root / "main.tex")
            self.assertEqual([u["label"] for u in d["inventory"]], ["lem:root"])
            self.assertEqual(d["inventory"][0]["file"], "b.tex")
            (root / "b.tex").unlink()
            rc, d = run(root / "main.tex")
            self.assertEqual([u["label"] for u in d["inventory"]], ["lem:sec"])
            self.assertNotIn("input_not_found", fids(d))

    def test_missing_input_warns(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "main.tex", "x\n\\input{nope}\n\\begin{lemma}\\label{l}L\\end{lemma}\n")
            rc, d = run(m)
        w = findings(d, "input_not_found")
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["status"], "WARN")
        self.assertEqual(w[0]["evidence"]["line"], 2)
        self.assertEqual(w[0]["evidence"]["name"], "nope")
        # line numbers after the missing input are still true source lines
        self.assertEqual(d["inventory"][0]["line"], 3)


class S8Supplement(unittest.TestCase):
    def test_missing_explicit_supplement_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            cp = subprocess.run(
                [sys.executable, str(SCRIPTS / "proof_index.py"), "--main",
                 str(FIX / "b" / "paper.tex"), "--supplement", str(Path(td) / "typo.tex")],
                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(cp.returncode, 2)
        self.assertIn("Supplement file not found", cp.stderr)

    def test_missing_main_exit_2(self):
        self.assertEqual(pi.main(["--main", str(FIX / "nope.tex")]), 2)


class S9RefLists(unittest.TestCase):
    def test_comma_lists_hyperref_crefrange(self):
        rc, d = run(FIX / "a" / "paper.tex")
        targets = {f["evidence"]["target"] for f in findings(d, "undefined_ref")}
        self.assertIn("lem:missing", targets)   # \cref{lem:a,lem:missing}
        self.assertIn("lem:nope", targets)      # \hyperref[lem:nope]
        self.assertNotIn("lem:a", targets)
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "p.tex",
                      "\\label{x1}\\label{x3}\n\\crefrange{x1}{x9} \\Cref{x1, x3} \\labelcref{x1,zz} "
                      "\\eqref{x1}\\autoref{x7}\n")
            rc, d = run(m)
        targets = sorted(f["evidence"]["target"] for f in findings(d, "undefined_ref"))
        self.assertEqual(targets, ["x7", "x9", "zz"])

    def test_cross_file_leak_per_target(self):
        rc, d = run(FIX / "e" / "main.tex", FIX / "e" / "supp.tex", mode="separate-self-contained")
        leaks = findings(d, "cross_file_ref_leak")
        # main.tex has a ref to lem:s1 plus a cref list of thm:main and lem:s1: only lem:s1 leaks.
        main_targets = [f["evidence"]["target"] for f in leaks if f["evidence"]["file"] == "main.tex"]
        self.assertEqual(sorted(main_targets), ["lem:s1"])  # same line+target deduplicated
        supp_targets = [f["evidence"]["target"] for f in leaks if f["evidence"]["file"] == "supp.tex"]
        self.assertEqual(supp_targets, ["thm:main"])
        self.assertEqual(rc, 1)


class S10ReferenceMode(unittest.TestCase):
    def test_heuristic_false_positives_stay_silent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            m = write(root / "main.tex", "\\begin{lemma}\\label{l}L\\end{lemma}\n\\input{appendix_inline}\n")
            for n in ("simulation_tables", "sigma_defs", "support_macros", "appendix_inline", "SI_tables"):
                write(root / f"{n}.tex", "x\n")
            rc, d = run(m)
        self.assertEqual(d["reference_mode"], "single-file")
        self.assertNotIn("supplement_hint", fids(d))

    def test_hint_is_info_only_and_does_not_set_mode(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            m = write(root / "main.tex", "\\begin{lemma}\\label{l}L\\end{lemma}\n")
            write(root / "supplement_proofs.tex", "x\n")
            rc, d = run(m)
        self.assertEqual(d["reference_mode"], "single-file")
        h = findings(d, "supplement_hint")
        self.assertEqual(len(h), 1)
        self.assertEqual(h[0]["status"], "INFO")
        self.assertEqual(h[0]["evidence"]["files"], ["supplement_proofs.tex"])
        self.assertEqual(rc, 0)

    def test_explicit_supplement_drives_mode_and_flags_stay_valid(self):
        main, supp = FIX / "e" / "main.tex", FIX / "e" / "supp.tex"
        rc, d = run(main, supp)  # default -> separate-self-contained
        self.assertEqual(d["reference_mode"], "two-file")
        self.assertEqual(d["provenance"]["supplement_mode"], "separate-self-contained")
        self.assertIn("cross_file_ref_leak", fids(d))
        rc, d = run(main, supp, mode="linked-appendix")
        self.assertNotIn("cross_file_ref_leak", fids(d))
        self.assertEqual(rc, 0)
        rc, d = run(main, supp, mode="none")
        self.assertNotIn("cross_file_ref_leak", fids(d))
        self.assertEqual(d["provenance"]["supplement_mode"], "none")
        rc, d = run(FIX / "b" / "paper.tex")
        self.assertEqual(d["provenance"]["supplement_mode"], "none")


class S11Encoding(unittest.TestCase):
    def test_gbk_falls_back_with_warn(self):
        rc, d = run(FIX / "d" / "gbk.tex")
        w = findings(d, "encoding_fallback")
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["status"], "WARN")
        self.assertEqual(w[0]["evidence"]["encoding"], "gb18030")
        self.assertEqual(by_label(d)["thm:cn"]["env_type"], "theorem")
        self.assertNotIn("replacement_chars", fids(d))

    def test_utf8_and_bom_are_clean_and_crlf_is_harmless(self):
        for name in ("u8.tex", "u8bom.tex"):
            rc, d = run(FIX / "d" / name)
            self.assertNotIn("encoding_fallback", fids(d))
            self.assertNotIn("replacement_chars", fids(d))
            u = by_label(d)["thm:cn"]
            self.assertEqual(u["line"], 2)   # the file is CRLF; comment on line 1
        a = run(FIX / "d" / "u8.tex")[1]
        b = run(FIX / "d" / "u8bom.tex")[1]
        self.assertEqual(a["statements"][0]["sha256"], b["statements"][0]["sha256"])

    def test_replacement_char_counted(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "p.tex", "\\begin{lemma}\\label{l}a\ufffdb\ufffd\\end{lemma}\n")
            rc, d = run(m)
        w = findings(d, "replacement_chars")
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["evidence"]["count"], 2)

    def test_crlf_does_not_change_results(self):
        with tempfile.TemporaryDirectory() as td:
            for case in ("a", "b"):
                src = (FIX / case / "paper.tex").read_bytes().replace(b"\r\n", b"\n")
                lf = Path(td) / f"{case}_lf" / "paper.tex"
                crlf = Path(td) / f"{case}_crlf" / "paper.tex"
                lf.parent.mkdir(parents=True); crlf.parent.mkdir(parents=True)
                lf.write_bytes(src)
                crlf.write_bytes(src.replace(b"\n", b"\r\n"))
                r1, d1 = run(lf)
                r2, d2 = run(crlf)
                self.assertEqual(r1, r2)
                strip = lambda d: ([{k: v for k, v in u.items()} for u in d["inventory"]],
                                   d["topological_layers"], d["statements"],
                                   [(f["id"], f["status"], {k: v for k, v in f["evidence"].items()})
                                    for f in d["findings"]])
                self.assertEqual(strip(d1), strip(d2))

    def test_crlf_two_file_edge(self):
        with tempfile.TemporaryDirectory() as td:
            m = write(Path(td) / "main.tex", (FIX / "e" / "main.tex").read_text(encoding="utf-8"), "\r\n")
            s = write(Path(td) / "supp.tex", (FIX / "e" / "supp.tex").read_text(encoding="utf-8"), "\r\n")
            rc, d = run(m, s)
        self.assertIn("lem:s1", by_label(d)["thm:main"]["depends_on"])


class ExitCodesAndConsole(unittest.TestCase):
    def test_exit_codes(self):
        self.assertEqual(run(FIX / "b" / "paper.tex")[0], 0)
        self.assertEqual(run(FIX / "a" / "paper.tex")[0], 1)
        self.assertEqual(pi.main(["--main", str(FIX / "nope.tex")]), 2)
        self.assertEqual(pi.main([]), 2)  # usage error

    def test_cp1252_console_does_not_crash(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252")
        cp = subprocess.run(
            [sys.executable, str(SCRIPTS / "proof_index.py"), "--main", str(FIX / "d" / "u8.tex")],
            capture_output=True, env=env)
        self.assertIn(cp.returncode, (0, 1), cp.stderr.decode("utf-8", "replace"))
        self.assertIn("中文".encode("utf-8"), cp.stdout)


class S13Digest(unittest.TestCase):
    def test_version_and_digest_shape(self):
        self.assertEqual(pi.SCRIPT_VERSION, "1.2.0")
        rc, d = run(FIX / "b" / "paper.tex")
        self.assertEqual(d["provenance"]["script_version"], "1.2.0")
        self.assertRegex(d["provenance"]["rules_digest"], r"^[0-9a-f]{16}$")

    def _digest_of_copy(self, td: Path, newline: bytes, tweak: bool = False) -> str:
        td.mkdir(parents=True, exist_ok=True)
        for n in ("proof_index.py", "proof_index_rules.py"):
            data = (SCRIPTS / n).read_bytes().replace(b"\r\n", b"\n")
            if tweak and n == "proof_index.py":
                data += b"\n# tweak\n"
            (td / n).write_bytes(data.replace(b"\n", newline))
        out = td / "o.json"
        cp = subprocess.run([sys.executable, str(td / "proof_index.py"), "--main",
                             str(FIX / "b" / "paper.tex"), "--json-out", str(out)],
                            capture_output=True)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        return json.loads(out.read_text(encoding="utf-8"))["provenance"]["rules_digest"]

    def test_digest_crlf_invariant_and_covers_script_body(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            lf = self._digest_of_copy(td / "lf", b"\n")
            crlf = self._digest_of_copy(td / "crlf", b"\r\n")
            tw = self._digest_of_copy(td / "tw", b"\n", tweak=True)
        self.assertEqual(lf, crlf)
        self.assertNotEqual(lf, tw)
        self.assertEqual(lf, pi.compute_rules_digest())


class FreezeStatements(unittest.TestCase):
    def test_schema_hash_and_lines(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "fz.json"
            rc = pi.main(["--main", str(FIX / "e" / "main.tex"), "--supplement",
                          str(FIX / "e" / "supp.tex"), "--freeze-statements", str(out)])
            self.assertEqual(rc, 1)  # default separate-self-contained leak
            fz = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(fz["schema"], "proof_index.statements/1")
        st = {s["result_id"]: s for s in fz["statements"]}
        self.assertEqual(set(st), {"thm:main", "lem:s1"})
        t = st["thm:main"]
        self.assertEqual(t["kind"], "theorem")
        self.assertEqual(t["file"], "main.tex")
        self.assertEqual((t["line_start"], t["line_end"]), (1, 1))
        self.assertEqual(t["body"], "\\label{thm:main} Main result (proof in Supplement).")
        self.assertEqual(t["sha256"], hashlib.sha256(t["body"].encode("utf-8")).hexdigest())
        l = st["lem:s1"]
        self.assertEqual((l["file"], l["source"], l["line_start"]), ("supp.tex", "supplement", 2))
        for s in fz["statements"]:
            for k in ("result_id", "kind", "file", "line_start", "line_end", "body", "sha256"):
                self.assertIn(k, s)

    def test_hash_is_crlf_invariant_and_multiline(self):
        text = "\\begin{theorem}\\label{t}\nLine one $x$.\n\nLine \u4e2d\u6587 two.\n\\end{theorem}\n"
        with tempfile.TemporaryDirectory() as td:
            a = write(Path(td) / "lf.tex", text, "\n")
            b = write(Path(td) / "crlf.tex", text, "\r\n")
            sa = run(a)[1]["statements"][0]
            sb = run(b)[1]["statements"][0]
        self.assertEqual(sa["sha256"], sb["sha256"])
        self.assertEqual((sa["line_start"], sa["line_end"]), (1, 5))
        self.assertEqual(sa["body"], "\\label{t}\nLine one $x$.\n\nLine \u4e2d\u6587 two.\n")
        self.assertEqual(sa["sha256"], hashlib.sha256(sa["body"].encode("utf-8")).hexdigest())


if __name__ == "__main__":
    unittest.main()
