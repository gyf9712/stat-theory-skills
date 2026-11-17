"""
Tests for skill_lint.py v2 (reference resolution, control chars, mangled escapes, nested
skills, fenced code, markdown links, --only/--profile, --baseline, exit codes).

Run:
    uv run python -m unittest discover -s <scripts>/tests -p "test_skill_lint_v2.py"

Fixtures in tests/fixtures/skill_lint_v2 are copied to a temp dir; nothing is ever
written into the fixtures directory.
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import skill_lint  # noqa: E402

FIXTURES = HERE / "fixtures" / "skill_lint_v2"


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = skill_lint.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class FixtureCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "skills"
        shutil.copytree(FIXTURES, self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def lint(self, *extra):
        code, out, err = run_main("--skills-dir", str(self.root), *extra)
        return code, (json.loads(out) if out.strip().startswith("{") else None), err

    def findings(self, *extra):
        return self.lint(*extra)[1]["findings"]


class ResolutionTests(FixtureCase):
    def test_valid_refs_in_three_roots_are_clean(self):
        f = self.findings()
        lines = {x["evidence"].get("line") for x in f if x["evidence"].get("path") == "demo"}
        # line 3 = ../stat-shared-references/foo.md + ../shared-references/bar.md
        # line 4 = ARIS-style shared-references/bar.md (skills-root relative)
        # line 5 = own.md / ./own.md (skill dir)
        self.assertFalse(lines & {3, 4, 5}, msg=f)

    def test_broken_backtick_ref_fails(self):
        f = self.findings()
        hit = [x for x in f if x["id"] == "unresolvable_reference"
               and x["evidence"]["ref"].endswith("nonexist2.md")]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["status"], "FAIL")
        self.assertEqual(hit[0]["evidence"]["line"], 7)
        self.assertNotIn("suggested", hit[0]["evidence"])

    def test_broken_markdown_link_fails(self):
        f = self.findings()
        hit = [x for x in f if x["id"] == "md_link_broken"]
        self.assertEqual([(x["status"], x["evidence"]["line"]) for x in hit], [("FAIL", 6)])

    def test_runtime_dirs_and_unresolved_bare_relative_are_warn(self):
        f = self.findings()
        rel = [x for x in f if x["id"] == "unresolved_relative"]
        self.assertEqual([x["evidence"]["ref"] for x in rel], ["references/own.md"])
        self.assertTrue(all(x["status"] == "WARN" for x in rel))
        # audit/..., papers/..., PROOF_PACKAGE.md are output artifacts: no finding at all
        self.assertFalse([x for x in f if "PROOF" in str(x["evidence"].get("ref"))])

    def test_ignore_dirs_silences_warning(self):
        f = self.findings("--ignore-dirs", "references")
        self.assertFalse([x for x in f if x["id"] == "unresolved_relative"])

    def test_fenced_code_ref_is_warn_not_fail(self):
        f = self.findings()
        hit = [x for x in f if x["evidence"].get("ref", "").endswith("in_code_fence_missing.md")]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["status"], "WARN")
        self.assertTrue(hit[0]["evidence"]["in_code_fence"])

    def test_nested_skill_is_scanned(self):
        f = self.findings()
        hit = [x for x in f if x["evidence"].get("path") == "nested/inner"]
        self.assertEqual([x["id"] for x in hit], ["unresolvable_reference"])

    def test_suggested_only_if_exists(self):
        # shared-dir-only resolution -> missing_parent_prefix with an existing suggestion
        demo = self.root / "demo" / "SKILL.md"
        demo.write_text("see `foo.md` and `stat-shared-references/foo.md`\n", encoding="utf-8")
        # move shared dir out of skills root so only the shared-dir root resolves it
        shared = Path(self.tmp.name) / "stat-shared-references"
        shutil.move(str(self.root / "stat-shared-references"), str(shared))
        code, data, _ = self.lint("--shared-dir", str(shared))
        mp = [x for x in data["findings"] if x["id"] == "missing_parent_prefix"]
        self.assertEqual(len(mp), 1)
        self.assertEqual(mp[0]["evidence"]["suggested"], "../stat-shared-references/foo.md")
        self.assertTrue((self.root / "demo" / mp[0]["evidence"]["suggested"]).resolve().exists()
                        or (Path(self.tmp.name) / "stat-shared-references" / "foo.md").exists())

    def test_known_shared_prefix_missing_everywhere_fails_without_suggestion(self):
        demo = self.root / "demo" / "SKILL.md"
        demo.write_text("see `shared-references/ghost.md`\n", encoding="utf-8")
        f = self.findings()
        hit = [x for x in f if x["evidence"].get("ref") == "shared-references/ghost.md"]
        self.assertEqual([(x["id"], x["status"]) for x in hit], [("unresolvable_reference", "FAIL")])
        self.assertNotIn("suggested", hit[0]["evidence"])


class ControlCharTests(FixtureCase):
    def test_formfeed_and_tab_with_correct_line_numbers(self):
        f = [x for x in self.findings() if x["id"] == "control_character"]
        got = sorted((x["evidence"]["line"], x["evidence"]["char"]) for x in f)
        self.assertEqual(got, [(10, "FORMFEED"), (11, "TAB")])

    def test_line_numbers_do_not_shift_after_formfeed(self):
        skill = self.root / "demo" / "SKILL.md"
        skill.write_bytes(b"a\x0cb\nc\n`../stat-shared-references/gone.md`\n")
        hit = [x for x in self.findings() if x["id"] == "unresolvable_reference"
               and x["evidence"]["path"] == "demo"]
        self.assertEqual(hit[0]["evidence"]["line"], 3)

    def test_bel_nul_vt_detected(self):
        skill = self.root / "demo" / "SKILL.md"
        skill.write_bytes(b"$\x07lpha$\nx\x00y\nx\x0by\n")
        f = [x for x in self.findings() if x["id"] == "control_character"
             and x["evidence"]["path"] == "demo"]
        self.assertEqual(sorted((x["evidence"]["line"], x["evidence"]["char"]) for x in f),
                         [(1, "BEL"), (2, "NUL"), (3, "VT")])

    def test_crlf_terminator_is_not_a_control_char(self):
        skill = self.root / "demo" / "SKILL.md"
        skill.write_bytes(b"plain\r\nlines\r\n")
        self.assertEqual([x for x in self.findings() if x["evidence"]["path"] == "demo"], [])

    def test_mangled_escape_start_of_line(self):
        skill = self.root / "demo" / "SKILL.md"
        skill.write_bytes(b"Mode B: `\r\nef{}` fails\r\nand \r\nabel{x}\r\nplain\r\n")
        f = [x for x in self.findings() if x["id"] == "mangled_escape"]
        self.assertEqual(sorted(x["evidence"]["line"] for x in f), [2, 4])
        self.assertTrue(all(x["status"] == "FAIL" for x in f))

    def test_ordinary_lines_are_not_mangled(self):
        skill = self.root / "demo" / "SKILL.md"
        skill.write_text("right here\nlight\nreference\n", encoding="utf-8")
        self.assertFalse([x for x in self.findings() if x["id"] == "mangled_escape"])


class CliTests(FixtureCase):
    def test_exit_codes(self):
        self.assertEqual(self.lint()[0], 1)
        self.assertEqual(run_main("--skills-dir", str(self.root / "nope"))[0], 2)
        self.assertEqual(run_main("--skills-dir", str(self.root), "--baseline",
                                  str(self.root / "missing.json"))[0], 2)
        clean = Path(self.tmp.name) / "clean"
        (clean / "a").mkdir(parents=True)
        (clean / "a" / "SKILL.md").write_text("hello\n", encoding="utf-8")
        self.assertEqual(run_main("--skills-dir", str(clean))[0], 0)

    def test_only_filter_and_profile(self):
        code, data, _ = self.lint("--only", "nested*")
        self.assertEqual(data["provenance"]["skills_checked"], 1)
        code, data, _ = self.lint("--only", "zzz*")
        self.assertEqual((code, data["provenance"]["skills_checked"]), (0, 0))
        (self.root / "stat-foo").mkdir()
        (self.root / "stat-foo" / "SKILL.md").write_text("ok\n", encoding="utf-8")
        code, data, _ = self.lint("--profile", "stat")
        self.assertEqual(data["provenance"]["skills_checked"], 1)

    def test_baseline_roundtrip(self):
        bl = Path(self.tmp.name) / "base.json"
        code, _, _ = run_main("--skills-dir", str(self.root), "--write-baseline", str(bl),
                              "--json-out", str(Path(self.tmp.name) / "o.json"))
        self.assertEqual(code, 1)
        ids = json.loads(bl.read_text(encoding="utf-8"))["fail_ids"]
        self.assertTrue(ids)
        # same tree + baseline -> no new FAIL
        self.assertEqual(run_main("--skills-dir", str(self.root), "--baseline", str(bl),
                                  "--json-out", str(Path(self.tmp.name) / "o.json"))[0], 0)
        # introduce a new FAIL -> exit 1 and it is reported
        (self.root / "nested" / "inner" / "SKILL.md").write_text(
            "`../stat-shared-references/zzz.md` `../stat-shared-references/new.md`\n",
            encoding="utf-8")
        out_json = Path(self.tmp.name) / "o2.json"
        code, _, _ = run_main("--skills-dir", str(self.root), "--baseline", str(bl),
                              "--json-out", str(out_json))
        self.assertEqual(code, 1)
        new = json.loads(out_json.read_text(encoding="utf-8"))["baseline"]["new_fail"]
        self.assertEqual(len(new), 1)
        self.assertIn("new.md", new[0])

    def test_fixtures_dir_untouched(self):
        before = sorted(p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*"))
        self.lint()
        after = sorted(p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*"))
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
