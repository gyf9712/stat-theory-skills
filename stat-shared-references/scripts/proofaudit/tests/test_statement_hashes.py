"""Three statement hashes (verbatim / LF-normalized / semantic token) and formatting-vs-semantic revisions (#19)."""
import json
import unittest

try:
    import common
except ImportError:
    from . import common

from proofaudit import codec
from proofaudit.codec import (classify_text_change, semantic_normalize, semantic_token_sha256, sha256_text,
                              statement_hashes)
from proofaudit.store import Workspace


def sem(a, b):
    return semantic_normalize(a) == semantic_normalize(b)


class TokenAwareNormalizationTests(unittest.TestCase):
    def test_three_hashes_and_backward_compatible_field(self):
        h = statement_hashes("\\begin{lemma}\nA\n\\end{lemma}")
        self.assertEqual(set(h), {"verbatim_sha256", "lf_normalized_sha256", "semantic_token_sha256", "sha256"})
        self.assertEqual(h["sha256"], h["lf_normalized_sha256"])
        self.assertEqual(h["sha256"], sha256_text("\\begin{lemma}\nA\n\\end{lemma}"))

    def test_crlf_changes_verbatim_only(self):
        lf = "\\begin{lemma}\nA\n\\end{lemma}"
        crlf = lf.replace("\n", "\r\n")
        a, b = statement_hashes(lf), statement_hashes(crlf, raw_text=crlf)
        self.assertEqual(a["lf_normalized_sha256"], b["lf_normalized_sha256"])
        self.assertEqual(a["semantic_token_sha256"], b["semantic_token_sha256"])
        self.assertNotEqual(a["verbatim_sha256"], b["verbatim_sha256"])

    def test_comment_and_whitespace_are_formatting_only(self):
        base = "For all $x$, $x+1 = 1+x$ holds."
        self.assertEqual(classify_text_change(base, base + "   % new remark"), "FORMATTING_ONLY")
        self.assertEqual(classify_text_change(base, "For  all\n$x$,   $x+1 = 1+x$ holds.\n\n"), "FORMATTING_ONLY"
                         if "\n\n" not in "For  all\n$x$,   $x+1 = 1+x$ holds." else "SEMANTIC")
        self.assertEqual(classify_text_change(base, base), "IDENTICAL")
        self.assertEqual(classify_text_change(base, base.replace("holds", "fails")), "SEMANTIC")
        self.assertEqual(classify_text_change("A\r\nB", "A\nB"), "IDENTICAL")

    def test_escaped_percent_is_content_not_a_comment(self):
        self.assertFalse(sem(r"coverage is 95\% for all", r"coverage is 95\"" + r"for all"))
        self.assertFalse(sem(r"rate 5\% of cases", r"rate 5\"" + "\\" + r"of cases"))
        self.assertFalse(sem(r"50\% of $x$", r"50"))                    # dropping `\%` is a semantic change
        self.assertTrue(sem(r"50\% of $x$ % why", r"50\% of $x$"))       # but a real comment after it is not

    def test_double_backslash_then_percent_is_a_comment(self):
        self.assertTrue(sem("a \\\\% trailing comment\n  b", "a \\\\b"))
        self.assertFalse(sem("a \\% b", "a \\\\% b"))

    def test_percent_inside_verb_and_verbatim_is_kept(self):
        self.assertFalse(sem(r"use \verb|a%b| here", r"use \verb|a| here"))
        self.assertFalse(sem(r"use \verb+x%y+ here", r"use \verb+x+ here"))
        v1 = "\\begin{verbatim}\nx % keep\n\\end{verbatim}"
        v2 = "\\begin{verbatim}\nx\n\\end{verbatim}"
        self.assertFalse(sem(v1, v2))
        self.assertFalse(sem("\\begin{lstlisting}\na  b\n\\end{lstlisting}", "\\begin{lstlisting}\na b\n\\end{lstlisting}"))

    def test_comment_swallows_newline_and_next_line_indent(self):
        self.assertTrue(sem("a%\n   b", "ab"))
        self.assertTrue(sem("a %\n   b", "a b"))
        self.assertFalse(sem("a%\n   b", "a b"))

    def test_whitespace_is_collapsed_never_removed(self):
        self.assertTrue(sem(r"\alpha   x", r"\alpha x"))
        self.assertFalse(sem(r"\alpha x", r"\alphax"))
        self.assertFalse(sem("x y", "xy"))
        self.assertFalse(sem(r"a\ b", "a b"))                           # control space is a token
        self.assertTrue(sem("$a  +\n b$", "$a + b$"))

    def test_paragraph_break_is_semantic(self):
        self.assertFalse(sem("para one\n\npara two", "para one\npara two"))
        self.assertTrue(sem("para one\n \n\n para two", "para one\n\npara two"))

    def test_math_content_change_is_semantic(self):
        self.assertFalse(sem("$x^2$", "$x^3$"))
        self.assertFalse(sem(r"\begin{equation}a=b\end{equation}", r"\begin{equation}a=c\end{equation}"))

    def test_semantic_hash_function_matches_normal_form(self):
        a, b = "x % c\n+ y", "x + y"
        self.assertEqual(semantic_token_sha256(a), semantic_token_sha256(b))
        self.assertNotEqual(semantic_token_sha256(a), semantic_token_sha256("x - y"))


class RevisionLogicTests(common.WS):
    def lemma_file(self, rel):
        return json.loads((self.ws / "audit/01_index/statements/history" / rel).read_text(encoding="utf-8"))

    def test_new_statement_has_all_three_hashes(self):
        self.init()
        self.ok("freeze")
        lem = self.uid("lem:id")
        st = json.loads((self.ws / ("audit/01_index/statements/%s.json" % lem)).read_text(encoding="utf-8"))
        h = statement_hashes(st["verbatim_latex"])
        self.assertEqual(st["verbatim_sha256"], h["sha256"])               # legacy field unchanged
        self.assertEqual(st["lf_normalized_sha256"], h["lf_normalized_sha256"])
        self.assertEqual(st["semantic_token_sha256"], h["semantic_token_sha256"])
        self.assertEqual(st["change_class"], "INITIAL")
        self.assertEqual(self.run_cli("validate", "--scope", "state")[0], 0)

    def finalize_directly(self, uid):
        """Put a unit into FINALIZED/AUDIT_PASS through the store (the review lifecycle is not under test here)."""
        ws = Workspace(str(self.ws))
        with ws.tx() as tx:
            r = tx.results["results"][uid]
            r["workflow_state"], r["verdict"], r["reviewed"] = "FINALIZED", "AUDIT_PASS", True
            tx.commit("test_finalize", "result", uid)

    def test_comment_edit_inside_statement_is_a_formatting_revision(self):
        self.init()
        self.ok("freeze")
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        self.finalize_directly(lem)
        self.finalize_directly(thm)
        old = self.lemma_file("%s.r001.json" % lem)
        self.paper.write_bytes(self.paper.read_bytes().replace(
            b"For all real $x$,", b"% reviewer note: obvious\nFor   all real $x$,"))
        r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["revised"], [])
        self.assertEqual(r["reformatted"], [lem])
        self.assertEqual(r["stale"], [])
        self.assertEqual(self.state(lem), "FINALIZED")                  # verdict survives a formatting-only edit
        self.assertEqual(self.state(thm), "FINALIZED")
        self.assertEqual(self.units()[lem]["revision"], 2)
        new = self.lemma_file("%s.r002.json" % lem)
        self.assertEqual(new["change_class"], "FORMATTING_ONLY")
        self.assertEqual(new["previous_revision"], 1)
        self.assertNotEqual(new["verbatim_sha256"], old["verbatim_sha256"])
        self.assertEqual(new["semantic_token_sha256"], old["semantic_token_sha256"])
        self.assertEqual(self.lemma_file("%s.r001.json" % lem), old)    # immutable history
        self.assertTrue(Workspace(str(self.ws)).integrity_report()["ok"])
        from proofaudit import schemas
        self.assertEqual(schemas.validate_statement(new), [])

    def test_semantic_edit_is_a_real_revision_and_stales_consumers(self):
        self.init()
        self.ok("freeze")
        lem, thm = self.uid("lem:id"), self.uid("thm:main")
        self.finalize_directly(lem)
        self.finalize_directly(thm)
        self.paper.write_bytes(self.paper.read_bytes().replace(b"x^2+2x+1", b"x^2+2x+2"))
        r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["revised"], [lem])
        self.assertEqual(r["reformatted"], [])
        self.assertIn(thm, r["stale"])
        self.assertEqual(self.state(lem), "STATEMENT_FROZEN")
        self.assertEqual(self.lemma_file("%s.r002.json" % lem)["change_class"], "SEMANTIC")

    def test_escaped_percent_edit_is_semantic(self):
        self.TEX = self.TEX.replace("mean $\\mu$", "mean $\\mu$ at level 95\\%")
        self.paper.write_bytes(self.TEX.encode("utf-8"))
        self.init()
        self.ok("freeze")
        self.paper.write_bytes(self.TEX.replace("95\\%", "95").encode("utf-8"))
        r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["revised"], [self.uid("as:A")])
        self.assertEqual(r["reformatted"], [])

    def test_diff_separates_formatting_from_semantic(self):
        self.init()
        self.ok("freeze")
        snap = self.ok("snapshot")["snapshot_id"]
        lem = self.uid("lem:id")
        self.paper.write_bytes(self.paper.read_bytes().replace(b"For all real $x$,", b"For all real $x$, % c\n"))
        d = self.ok("diff", "--from", snap)
        self.assertEqual(d["statements_changed"], [])
        self.assertEqual([x["unit_id"] for x in d["statements_reformatted"]], [lem])
        self.assertFalse(d["empty"])                                    # sources changed
        out = self.ok("invalidate", "--diff", self.write_diff(d))
        self.assertEqual(out["marked_stale"], [])

    def write_diff(self, d, name="d.json"):
        p = self.scratch / name
        p.write_text(json.dumps(d), encoding="utf-8")
        return str(p)


if __name__ == "__main__":
    unittest.main()
