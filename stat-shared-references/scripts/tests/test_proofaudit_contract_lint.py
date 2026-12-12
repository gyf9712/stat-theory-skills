"""
Stdlib unittest for proofaudit_contract_lint.py and gen_schema_tables.py.

Run:
    uv run python -m unittest discover -s <scripts>/tests -p "test_proofaudit_contract_lint.py"
"""

from __future__ import annotations

import io
import json
from unittest import mock
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
SHARED = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import proofaudit_contract_lint as lint  # noqa: E402
import gen_schema_tables as gen  # noqa: E402

ENUMS = json.loads((SHARED / "enums.json").read_text(encoding="utf-8"))
PATHS = json.loads((SHARED / "artifact-paths.json").read_text(encoding="utf-8"))

FAKE_CLI = lint.CliInfo(subcommands={
    "init": {"flags": {"--workspace", "--json", "--main", "--supplement", "--supplement-mode", "--assurance"},
             "choices": {}},
    "review-begin": {"flags": {"--workspace", "--json", "--role", "--unit-id", "--paths", "--supersedes"},
                     "choices": {}},
    "review-complete": {"flags": {"--workspace", "--json", "--call-id", "--response"}, "choices": {}},
    "record": {"flags": {"--workspace", "--json", "--kind", "--input"},
               "choices": {"--kind": {"issue", "input", "edge"}}},
    "advance": {"flags": {"--workspace", "--json", "--unit-id", "--to"}, "choices": {}},
    "diff": {"flags": {"--workspace", "--json", "--from", "--to", "--json-out"}, "choices": {}},
    "snapshot": {"flags": {"--workspace", "--json", "--kind"}, "choices": {}},
})
UV = 'uv run python "C:\\Users\\yguo12\\.claude\\skills\\stat-shared-references\\scripts\\proofaudit_cli.py"'


def run_docs(text, name="proofcheck/SKILL.md", cli=FAKE_CLI, newline="\n", enums=ENUMS, paths=PATHS):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "SKILL.md"
        p.write_bytes(text.replace("\n", newline).encode("utf-8"))
        doc = lint.load_doc(p, name)
        return lint.lint_docs([doc], cli, enums, paths)


def rules(findings, severity=None):
    return [f.rule for f in findings if severity is None or f.severity == severity]


class SubcommandTest(unittest.TestCase):
    def test_known_command_and_flags_clean(self):
        f = run_docs(f"```powershell\n{UV} init --workspace X --main Y --assurance draft\n```\n")
        self.assertEqual(rules(f, "FAIL"), [])

    def test_unknown_subcommand_fails_with_hint(self):
        f = run_docs(f"```powershell\n{UV} review-begn --workspace X\n```\n")
        self.assertIn("unknown_subcommand", rules(f, "FAIL"))
        self.assertIn("review-begin", f[0].message)

    def test_unknown_flag_fails(self):
        f = run_docs(f"```powershell\n{UV} init --workspace X --bogus 1\n```\n")
        self.assertIn("unknown_flag", rules(f, "FAIL"))

    def test_abbreviation_in_inline_code(self):
        f = run_docs("Run `proofaudit review-begin --workspace ABS --nope` first.\n")
        self.assertIn("unknown_flag", rules(f, "FAIL"))
        f = run_docs("The proofaudit state machine is fine in prose.\n")
        self.assertEqual(f, [])

    def test_continuation_lines_are_joined(self):
        f = run_docs(f"```powershell\n{UV} init `\n  --workspace X `\n  --bogus 1\n```\n")
        self.assertIn("unknown_flag", rules(f, "FAIL"))

    def test_required_flag_missing_in_runnable_example(self):
        cli = lint.CliInfo(subcommands={"review-complete": {
            "flags": {"--workspace", "--call-id", "--response", "--receipt"}, "choices": {},
            "required": {"--workspace", "--call-id", "--response", "--receipt"}}})
        bad = run_docs(f"```powershell\n{UV} review-complete --workspace X --call-id R --response Y\n```\n", cli=cli)
        self.assertEqual(rules(bad, "FAIL"), ["missing_required_flag"])
        self.assertIn("--receipt", bad[0].message)
        ok = run_docs(f"```powershell\n{UV} review-complete --workspace X --call-id R --response Y --receipt Z\n```\n",
                      cli=cli)
        self.assertEqual(rules(ok, "FAIL"), [])
        # inline fragments are not runnable examples
        frag = run_docs("Run `proofaudit review-complete --call-id R` later.\n", cli=cli)
        self.assertEqual(rules(frag, "FAIL"), [])

    def test_planned_command_warns_and_is_info_when_marked(self):
        f = run_docs("Use `repair-close --call-id RV` on failure.\n")
        self.assertEqual(rules(f, "WARN"), ["planned_subcommand"])
        f = run_docs("`repair-close --call-id RV` is planned in round 2 and not yet implemented.\n")
        self.assertEqual(rules(f, "WARN"), [])
        self.assertEqual(rules(f, "INFO"), ["planned_subcommand"])

    def test_implemented_commands_are_no_longer_planned(self):
        for sub in ("review-fail", "review-reply", "issue-close", "evidence-validate"):
            self.assertNotIn(sub, lint.PLANNED_SUBCOMMANDS)
        self.assertEqual(lint.PLANNED_FLAGS, set())
        self.assertEqual(lint.PLANNED_RECORD_KINDS, set())
        # an implemented command is judged against the parser, never reported as "planned"
        f = run_docs("Use `review-fail --call-id RV --error-code QUOTA_WAIT` on failure.\n")
        self.assertNotIn("planned_subcommand", rules(f))

    @mock.patch.object(lint, "PLANNED_FLAGS", {("review-complete", "--receipt"), ("record", "--kind=local-check")})
    @mock.patch.object(lint, "PLANNED_RECORD_KINDS", {"local-check"})
    def test_planned_flag_and_record_kind(self):
        f = run_docs(f"```powershell\n{UV} review-complete --workspace X --call-id R --response Y --receipt Z\n```\n")
        self.assertEqual(rules(f, "FAIL"), [])
        self.assertEqual(rules(f, "WARN"), ["planned_subcommand"])
        f = run_docs("`record --kind local-check --input ABS`\n")
        self.assertEqual(rules(f, "FAIL"), [])
        self.assertIn("planned_subcommand", rules(f, "WARN"))
        f = run_docs("`record --kind nonsense --input ABS`\n")
        self.assertIn("enum_value", rules(f, "FAIL"))

    def test_unimplemented_runnable_example_fails_but_prose_does_not(self):
        f = run_docs(f"```powershell\n{UV} patch-apply --workspace X --patch-id P-0003\n```\n")
        self.assertIn("unimplemented_runnable", rules(f, "FAIL"))
        f = run_docs("`patch-apply` is not yet implemented in the CLI, so `/proof-repair --apply` fails fast.\n")
        self.assertEqual(rules(f, "FAIL"), [])
        f = run_docs("```\n/proof-repair C:\\ws --apply\n```\n")
        self.assertIn("unimplemented_runnable", rules(f, "FAIL"))

    def test_engine_flag_only_as_not_implemented(self):
        self.assertIn("engine_flag", rules(run_docs("Pass `--engine v2` for the new path.\n"), "FAIL"))
        self.assertEqual(rules(run_docs("`--engine` is not yet implemented in the CLI.\n"), "FAIL"), [])


class EnumTest(unittest.TestCase):
    def test_role_value(self):
        ok = run_docs(f"```powershell\n{UV} review-begin --workspace X --role unit-review\n```\n")
        bad = run_docs(f"```powershell\n{UV} review-begin --workspace X --role oracle\n```\n")
        self.assertEqual(rules(ok, "FAIL"), [])
        self.assertIn("enum_value", rules(bad, "FAIL"))

    def test_advance_state_but_not_diff_to(self):
        bad = run_docs(f"```powershell\n{UV} advance --workspace X --unit-id U-0001 --to DONE\n```\n")
        self.assertIn("enum_value", rules(bad, "FAIL"))
        ok = run_docs(f"```powershell\n{UV} advance --workspace X --unit-id U-0001 --to CHECKED\n```\n")
        self.assertEqual(rules(ok, "FAIL"), [])
        ok = run_docs(f"```powershell\n{UV} diff --workspace X --from SNAP-1 --to current\n```\n")
        self.assertEqual(rules(ok, "FAIL"), [])

    def test_snapshot_kind_and_assurance(self):
        bad = run_docs(f"```powershell\n{UV} snapshot --workspace X --kind nightly\n```\n")
        self.assertIn("enum_value", rules(bad, "FAIL"))
        bad = run_docs(f"```powershell\n{UV} init --workspace X --main Y --assurance strict\n```\n")
        self.assertIn("enum_value", rules(bad, "FAIL"))

    def test_retired_call_states(self):
        f = run_docs("A call moves CREATED -> THREAD_BOUND -> PARSED -> ACCEPTED.\n")
        toks = " ".join(x.message for x in f)
        for t in ("CREATED", "THREAD_BOUND", "PARSED", "ACCEPTED"):
            self.assertIn(t, toks)
        self.assertEqual(set(rules(f, "FAIL")), {"retired_token"})

    def test_retired_token_exempt_when_explaining_retirement(self):
        f = run_docs("The state `WAITING_QUOTA` is retired; use error_code QUOTA_WAIT.\n")
        self.assertEqual(rules(f, "FAIL"), [])

    def test_valid_tokens_not_flagged(self):
        f = run_docs("States are PENDING, RETURNED, TIMEOUT, ERROR; ACCEPTED_BY_AUTHOR and GATE_REJECTED stay.\n")
        self.assertEqual(rules(f, "FAIL"), [])

    def test_retired_token_allowed_once_enums_adopt_it(self):
        enums = dict(ENUMS, issue_state=ENUMS["issue_state"] + ["DISPROVED"])
        self.assertEqual(rules(run_docs("Issue state DISPROVED.\n", enums=enums), "FAIL"), [])
        self.assertEqual(rules(run_docs("Issue state DISPROVED.\n"), "FAIL"), ["retired_token"])


class ArtifactTest(unittest.TestCase):
    def test_retired_logical_names_fail(self):
        f = run_docs("The `results_state` and `assumption_ledger` files are read.\n")
        self.assertEqual(rules(f, "FAIL"), ["retired_artifact_key", "retired_artifact_key"])
        self.assertIn("`results`", f[0].message)

    def test_real_keys_pass(self):
        f = run_docs("Read `results`, `assumptions`, `issue_log_md` and `local_check` (logical keys).\n")
        self.assertEqual(rules(f, "FAIL"), [])

    def test_logical_name_list_checked_against_keys(self):
        f = run_docs("In logical names `issues`, `bogus_artifact`.\n")
        self.assertEqual(rules(f, "FAIL"), ["retired_artifact_key"])

    def test_retired_names_listed_in_a_retirement_paragraph_are_ok(self):
        f = run_docs("Retired spellings such as `results_state` must not be used.\n")
        self.assertEqual(rules(f, "FAIL"), [])

    def test_json_location_claim(self):
        f = run_docs("The mirror is `scripts/artifact-paths.json` and `scripts\\enums.json`.\n")
        self.assertEqual(rules(f, "FAIL"), ["wrong_json_location"])

    def test_init_claims(self):
        bad = run_docs("`init` creates the whole `audit/` tree (`inbox`, `01_index` ... `08_post_repair`).\n")
        self.assertIn("init_claim", rules(bad, "FAIL"))
        ok = run_docs("`init` creates only the directories in dirs_created_by_init; the rest on demand.\n")
        self.assertEqual(rules(ok, "FAIL"), [])
        keys = "`" + "`, `".join(PATHS["dirs_created_by_init"]) + "`"
        ok = run_docs(f"The list is dirs_created_by_init ({keys}) in the JSON.\n")
        self.assertEqual(rules(ok, "FAIL"), [])
        stale = run_docs("The list is dirs_created_by_init (`inbox`, `state_dir`) in the JSON.\n")
        self.assertIn("init_claim", rules(stale, "FAIL"))


class ReviewerConfigAndPythonTest(unittest.TestCase):
    def test_forbidden_reasoning_values(self):
        for bad in ('config: {"model_reasoning_effort": "high"}', "reasoning: ultra", "--reasoning xhigh",
                    "set reasoning `high` for the proof"):
            self.assertIn("forbidden_reviewer_config", rules(run_docs(bad + "\n"), "FAIL"), bad)

    def test_pinned_effort_and_negations_ok(self):
        for ok in ('config: {"model_reasoning_effort": "medium"}', "reasoning `medium`, fixed",
                   "There is no `high`, `xhigh`, or `ultra` proof review."):
            self.assertEqual(rules(run_docs(ok + "\n"), "FAIL"), [], ok)

    def test_model_fallback_forbidden(self):
        self.assertIn("forbidden_reviewer_config", rules(run_docs("Fall back to gpt-5.5 on error.\n"), "FAIL"))
        self.assertEqual(rules(run_docs("There is no fallback to gpt-5.5.\n"), "FAIL"), [])

    def test_bare_python(self):
        self.assertIn("bare_python", rules(run_docs("```\npython C:\\x\\script.py --a\n```\n"), "FAIL"))
        self.assertIn("bare_python", rules(run_docs("Run `python -m unittest` now.\n"), "FAIL"))
        self.assertEqual(rules(run_docs("```\nuv run python C:\\x\\script.py --a\n```\n"), "FAIL"), [])
        self.assertEqual(rules(run_docs("Never use bare `python` (Store stub) here.\n"), "FAIL"), [])


class AuthorityClaimTest(unittest.TestCase):
    def doc(self, tools, body):
        return f"---\nname: x\nallowed-tools: {tools}\n---\n\n{body}\n"

    def test_warn_with_exact_line_when_bash_unrestricted(self):
        f = run_docs(self.doc("Bash(*), Read", "Authority files are written only by the CLI."))
        w = [x for x in f if x.rule == "authority_claim"]
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0].severity, "WARN")
        self.assertEqual(w[0].line, 6)
        self.assertIn("written only by the CLI", w[0].text)
        self.assertIn("line 3", w[0].message)

    def test_hedged_claim_is_clean(self):
        f = run_docs(self.doc("Write, Edit", "Files are written only by the CLI: an agreed single entry point,\nnot an OS-enforced boundary."))
        self.assertEqual([x for x in f if x.rule == "authority_claim"], [])

    def test_no_warn_without_broad_tools(self):
        f = run_docs(self.doc("Read, Grep, Glob", "Authority files are written only by the CLI."))
        self.assertEqual([x for x in f if x.rule == "authority_claim"], [])

    def test_no_write_edit_claim_with_bash(self):
        f = run_docs(self.doc("Bash(*), Read", "This skill has no Write/Edit tool."))
        self.assertEqual(len([x for x in f if x.rule == "authority_claim"]), 1)


class LineEndingTest(unittest.TestCase):
    def test_crlf_input_same_findings_and_line_numbers(self):
        text = f"# T\n\n```\n{UV} init --workspace X --bogus 1\n```\n"
        a = run_docs(text, newline="\n")
        b = run_docs(text, newline="\r\n")
        self.assertEqual([(x.rule, x.line) for x in a], [(x.rule, x.line) for x in b])
        self.assertEqual(a[0].line, 4)


class CliImportTest(unittest.TestCase):
    def test_real_cli_enumerated_read_only(self):
        info = lint.load_cli_info()
        for sub in ("init", "review-begin", "review-complete", "finalize-audit", "export"):
            self.assertIn(sub, info.subcommands)
        self.assertIn("--role", info.subcommands["review-begin"]["flags"])
        self.assertIn("--workspace", info.subcommands["init"]["flags"])


class MainAndExitCodesTest(unittest.TestCase):
    def make_root(self, body, enums=True):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        sr = d / "stat-shared-references"
        sr.mkdir()
        if enums:
            shutil.copy(SHARED / "enums.json", sr / "enums.json")
        shutil.copy(SHARED / "artifact-paths.json", sr / "artifact-paths.json")
        (d / "proofcheck").mkdir()
        (d / "proofcheck" / "references").mkdir()
        (d / "proofcheck" / "references" / "x.md").write_text("# x\n", encoding="utf-8")
        (d / "proofcheck" / "SKILL.md").write_text(
            body + "\n## Hard rules (never skip)\n\n## Run order\n\n"
            "1. Do the thing. must-read: references\\x.md BEFORE this step\n\n"
            "## Read on demand\n\n| Situation | File |\n|---|---|\n| any | references\\x.md |\n",
            encoding="utf-8")
        return d

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = lint.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes_and_json(self):
        clean = self.make_root("# ok\n\nNothing to see.\n")
        code, out, _ = self.run_main(["--skills-root", str(clean), "--files", "proofcheck/SKILL.md", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["summary"]["FAIL"], 0)
        dirty = self.make_root(f"```powershell\n{UV} nosuchcmd --workspace X\n```\n")
        code, out, _ = self.run_main(["--skills-root", str(dirty), "--files", "proofcheck/SKILL.md", "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertEqual(data["findings"][0]["rule"], "unknown_subcommand")
        code, out, _ = self.run_main(["--skills-root", str(dirty), "--files", "proofcheck/SKILL.md"])
        self.assertEqual(code, 1)
        self.assertIn("unknown_subcommand", out)

    def test_runtime_error_exit_2(self):
        broken = self.make_root("x\n", enums=False)
        code, _, err = self.run_main(["--skills-root", str(broken), "--files", "proofcheck/SKILL.md"])
        self.assertEqual(code, 2)
        self.assertIn("ERROR", err)

    def test_strict_makes_warn_fail(self):
        root = self.make_root("---\nname: x\nallowed-tools: Bash(*)\n---\n\nFiles are written only by the CLI.\n")
        code, out, _ = self.run_main(["--skills-root", str(root), "--files", "proofcheck/SKILL.md"])
        self.assertEqual(code, 0)
        self.assertIn("authority_claim", out)
        code, _, _ = self.run_main(["--skills-root", str(root), "--files", "proofcheck/SKILL.md", "--strict"])
        self.assertEqual(code, 1)


REAL_CLI = lint.load_cli_info()


class SemanticRulesTest(unittest.TestCase):
    """Parser defaults, complete value sets, trust-model wording (round-2 acceptance #13)."""

    ALL_ROLES = ", ".join(f"`{r}`" for r in ENUMS["review_role"])

    def fail_rules(self, text, name="proofcheck/SKILL.md", cli=REAL_CLI):
        return rules(run_docs(text, name=name, cli=cli), "FAIL")

    # --- parser defaults ---
    def test_assurance_default_must_match_the_parser(self):
        self.assertEqual(REAL_CLI.subcommands["init"]["defaults"]["--assurance"], "draft")
        self.assertIn("default_mismatch", self.fail_rules("`--assurance draft|submission` (default `submission`).\n"))
        self.assertIn("default_mismatch", self.fail_rules("The assurance level defaults to submission.\n"))
        self.assertIn("default_mismatch", self.fail_rules("Default assurance is submission for papers.\n"))
        self.assertEqual(self.fail_rules("The assurance level defaults to draft; submission is explicit.\n"), [])
        self.assertEqual(self.fail_rules("`--assurance` (default `draft`) selects the level.\n"), [])
        self.assertEqual(self.fail_rules("assurance does not default to submission.\n"), [])

    def test_flag_default_must_match_the_parser(self):
        self.assertIn("default_mismatch", self.fail_rules("`--timeout-seconds` defaults to 600.\n"))
        self.assertEqual(self.fail_rules("`--timeout-seconds` defaults to 60.\n"), [])
        self.assertIn("default_mismatch", self.fail_rules("`--numeric-mode` default RATIONAL_EXACT.\n"))

    def test_anchor_is_never_on_by_default(self):
        self.assertIn("default_mismatch", self.fail_rules("The external anchor is required by default.\n"))
        self.assertEqual(self.fail_rules("The external anchor is not required by default.\n"), [])

    def test_runnable_submission_init_must_decide_the_anchor(self):
        bad = f"```powershell\n{UV} init --workspace X --main Y --assurance submission\n```\n"
        self.assertIn("init_submission_anchor", self.fail_rules(bad))
        for extra in ("--anchor Z", "--accept-no-anchor"):
            ok = f"```powershell\n{UV} init --workspace X --main Y --assurance submission {extra}\n```\n"
            self.assertEqual(self.fail_rules(ok), [], extra)
        draft = f"```powershell\n{UV} init --workspace X --main Y --assurance draft\n```\n"
        self.assertEqual(self.fail_rules(draft), [])

    # --- Roles lists ---
    def test_role_list_must_equal_review_role(self):
        self.assertEqual(self.fail_rules(f"Roles are {self.ALL_ROLES}.\n"), [])
        short = "Roles are `statement-gate`, `unit-review`, `report-factcheck`, `convergence`.\n"
        self.assertIn("roles_set", self.fail_rules(short))
        only_new = "Roles are `statement-gate`, `unit-review`, `report-factcheck`, `convergence`, `evidence-review`.\n"
        f = run_docs(only_new, cli=REAL_CLI)
        self.assertIn("input-review", " ".join(x.message for x in f if x.rule == "roles_set"))
        pipe = "`--role statement-gate|unit-review|report-factcheck|convergence`\n"
        self.assertIn("roles_set", self.fail_rules(pipe))
        # a clearly partial list is allowed when it says so
        self.assertEqual(self.fail_rules("State-changing roles are `statement-gate`, `unit-review`, "
                                         "`evidence-review`.\n"), [])

    # --- categories ---
    def test_categories_must_be_known(self):
        self.assertIn("category_unknown", self.fail_rules('{"category": "QUANTIFIER_ERROR"}\n'))
        self.assertEqual(self.fail_rules('{"category": "QUANTIFIER_ORDER"}\n'), [])
        table = "| Category | Description |\n|---|---|\n| **SCOPE_OVERCLAIMED** | x |\n"
        self.assertIn("category_unknown", self.fail_rules(table))

    def test_taxonomy_table_must_cover_the_whole_set(self):
        cats = ENUMS["issue_categories_known"]
        full = "| Category | D |\n|---|---|\n" + "\n".join(f"| **{c}** | d |" for c in cats) + "\n"
        self.assertEqual(self.fail_rules(full), [])
        partial = "| Category | D |\n|---|---|\n" + "\n".join(f"| **{c}** | d |" for c in cats[:-2]) + "\n"
        self.assertIn("category_set", self.fail_rules(partial))

    # --- review vocabulary ---
    def test_trace_bound_leftover(self):
        self.assertIn("trace_bound_leftover", self.fail_rules("Status `TRACE_BOUND` means verified.\n"))
        self.assertEqual(self.fail_rules("Status `SELF_ATTESTED_TRACE_BOUND` means consistent.\n"), [])
        self.assertEqual(self.fail_rules("`TRACE_BOUND` was renamed `SELF_ATTESTED_TRACE_BOUND`.\n"), [])

    def test_prompt_independence_and_error_without_code(self):
        self.assertIn("prompt_independence_claim", self.fail_rules(
            "`prompt_independence` is VERIFIED only if the MCP tool-input transcript is available.\n"))
        self.assertEqual(self.fail_rules("`prompt_independence` is VERIFIED when the stored prompt equals the "
                                         "template rendering; else PROMPT_TAMPERED.\n"), [])
        self.assertIn("error_without_code", self.fail_rules("| failure | `ERROR` (no code, or the matching one) |\n"))
        self.assertEqual(self.fail_rules("| failure | `ERROR` + `UNKNOWN` |\n"), [])

    def test_unknown_error_code_and_call_state(self):
        self.assertIn("unknown_review_token", self.fail_rules("The error_code `QUOTAWAIT` blocks.\n"))
        self.assertEqual(self.fail_rules("The error_code `QUOTA_WAIT` blocks.\n"), [])
        self.assertIn("unknown_review_token", self.fail_rules("The call states are `PENDING` and `HALFWAY`.\n"))

    # --- forbidden claims ---
    def test_forbidden_claims(self):
        for claim in ("The audit chain is tamper-proof.", "The boundary cannot be bypassed.",
                      "Receipts are forgery resistant.", "The export is tamper-resistant."):
            self.assertIn("forbidden_claim", self.fail_rules(claim + "\n"), claim)
        for ok in ("The audit is not tamper-proof.", "Never claim the boundary cannot be bypassed.",
                   "A submission PASS is NOT tamper-resistant."):
            self.assertEqual(self.fail_rules(ok + "\n"), [], ok)

    # --- parser coverage of the schema file ---
    def test_every_subcommand_documented_in_the_schema(self):
        cli = lint.CliInfo(subcommands={"init": {"flags": {"--workspace", "--main"}, "choices": {}},
                                        "repair-integrity": {"flags": {"--workspace", "--dry-run"}, "choices": {}}})
        body = ("honest-executor `--accept-no-anchor` SELF_ATTESTED_TRACE_BOUND repair-integrity `--dry-run`"
                " `init --main`\n")
        self.assertEqual(rules(run_docs(body, name="proof-audit-schema.md", cli=cli), "FAIL"), [])
        f = run_docs("honest-executor `--accept-no-anchor` SELF_ATTESTED_TRACE_BOUND `init --main`\n",
                     name="proof-audit-schema.md", cli=cli)
        self.assertIn("undocumented_subcommand", rules(f, "FAIL"))
        self.assertIn("trust_model_missing", rules(f, "FAIL"))      # repair-integrity two-step not mentioned
        f = run_docs("honest-executor `--accept-no-anchor` SELF_ATTESTED_TRACE_BOUND repair-integrity `init`\n",
                     name="proof-audit-schema.md", cli=cli)
        self.assertIn("undocumented_flag", rules(f, "WARN"))


# The live-doc checks need the installed layout (skills/ directories beside stat-shared-references/);
# in the source repo the skills live under skills/, so these are skipped there.
@unittest.skipUnless((SHARED.parent / "proofcheck" / "SKILL.md").exists(), "installed layout required")
class LiveDocsTest(unittest.TestCase):
    """Doc-only rules must stay clean on the real files (CLI-dependent rules may move while the CLI changes)."""

    DOC_ONLY = {"retired_token", "retired_artifact_key", "wrong_json_location", "forbidden_reviewer_config",
                "bare_python", "engine_flag", "unimplemented_runnable", "authority_claim", "schema_tables_stale"}

    def test_live_docs(self):
        findings, meta = lint.run_lint(SHARED.parent)
        self.assertGreaterEqual(len(meta["files"]), 8)
        bad = [f for f in findings if f.rule in self.DOC_ONLY and f.severity in ("FAIL", "WARN")]
        self.assertEqual([], [(f.rule, f.file, f.line, f.message) for f in bad])

    def test_live_docs_pass_every_rule_including_semantic_ones(self):
        findings, _ = lint.run_lint(SHARED.parent)
        bad = [f for f in findings if f.severity in ("FAIL", "WARN")]
        self.assertEqual([], [(f.rule, f.file, f.line, f.message) for f in bad])


class GenSchemaTablesTest(unittest.TestCase):
    DOC = ("# t\n\n<!-- BEGIN GENERATED:exit_codes -->\nold\n<!-- END GENERATED:exit_codes -->\n\n"
           "text\n<!-- BEGIN GENERATED:artifact_paths -->\n<!-- END GENERATED:artifact_paths -->\n")

    def test_regenerates_and_is_idempotent(self):
        new, changed, blocks = gen.regenerate(self.DOC, ENUMS, PATHS)
        self.assertEqual(changed, ["exit_codes", "artifact_paths"])
        self.assertEqual(blocks, ["exit_codes", "artifact_paths"])
        self.assertIn("| `finding` | `1` |", new)
        self.assertIn("`results` | `audit/state/RESULTS.json`", new)
        again, changed2, _ = gen.regenerate(new, ENUMS, PATHS)
        self.assertEqual(changed2, [])
        self.assertEqual(again, new)

    def test_artifact_table_covers_every_key_and_marks_authority(self):
        table = gen.render_block("artifact_paths", ENUMS, PATHS)
        for k in PATHS["paths"]:
            self.assertIn(f"| `{k}` |", table)
        row = [r for r in table.splitlines() if r.startswith("| `results` |")][0]
        self.assertIn("| yes |", row)
        row = [r for r in table.splitlines() if r.startswith("| `inbox` |")][0]
        self.assertIn("dir", row)

    def test_every_enum_key_appears_somewhere(self):
        text = "\n".join(gen.render_block(b, ENUMS, PATHS) for b in gen.ALL_BLOCKS)
        for k, v in ENUMS.items():
            if k in gen.SKIP_KEYS or k.startswith("_") or k in ("severity_matrix", "legacy_severity_export", "mechanical_severity_to_s",
                                           "exit_codes"):
                continue
            self.assertIn(f"`{k}`", text, k)

    def test_unknown_or_unbalanced_markers_raise(self):
        with self.assertRaises(ValueError):
            gen.regenerate("<!-- BEGIN GENERATED:nope -->\n<!-- END GENERATED:nope -->\n", ENUMS, PATHS)
        with self.assertRaises(ValueError):
            gen.regenerate("<!-- BEGIN GENERATED:exit_codes -->\nno end\n", ENUMS, PATHS)

    def test_cli_check_write_and_line_endings(self):
        with tempfile.TemporaryDirectory() as d:
            for nl in ("\n", "\r\n"):
                p = Path(d) / "s.md"
                p.write_bytes(self.DOC.replace("\n", nl).encode("utf-8"))
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(gen.main(["--target", str(p), "--check"]), 1)
                self.assertEqual(p.read_bytes(), self.DOC.replace("\n", nl).encode("utf-8"))   # --check writes nothing
                with redirect_stdout(out):
                    self.assertEqual(gen.main(["--target", str(p)]), 0)
                    self.assertEqual(gen.main(["--target", str(p), "--check"]), 0)
                raw = p.read_bytes()
                if nl == "\r\n":
                    self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))
                else:
                    self.assertNotIn(b"\r", raw)

    def test_runtime_error_exit_2(self):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(gen.main(["--target", str(HERE / "does_not_exist.md")]), 2)

    def test_live_schema_document_is_current(self):
        text = (SHARED / "proof-audit-schema.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        _, changed, blocks = gen.regenerate(text, ENUMS, PATHS)
        self.assertEqual(changed, [])
        self.assertIn("artifact_paths", blocks)


BS = chr(92)
GOOD_SKILL = ("---\nname: x\n---\n\n# X\n\n## Hard rules (never skip)\n\n- a\n\n## Run order\n\n"
              "1. step. must-read: references" + BS + "a.md BEFORE this step\n\n## Read on demand\n\n| s | references/b.md |\n")


def make_root(root, skill_text=GOOD_SKILL, refs=None, moved="", skill="proofcheck"):
    sd = Path(root) / skill
    (sd / "references").mkdir(parents=True)
    (sd / "SKILL.md").write_bytes(skill_text.replace("\n", "\r\n").encode("utf-8"))
    for name, body in (refs if refs is not None else {"a.md": "# a\n", "b.md": "# b\n"}).items():
        (sd / "references" / name).write_text(body, encoding="utf-8", newline="\n")
    if moved:
        (sd / "references" / "MOVED.md").write_text(moved, encoding="utf-8", newline="\n")
    return Path(root)


def run_struct(root, skill="proofcheck"):
    return lint.structure_checks(Path(root), [skill])


class StructureRulesTest(unittest.TestCase):
    def test_clean_skill_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_struct(make_root(d)), [])

    def test_size_warn_and_fail(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, GOOD_SKILL + "filler\n" * 195)            # ~210 lines: WARN
            f = run_struct(d)
            self.assertEqual([(x.rule, x.severity) for x in f], [("skill_size", "WARN")])
        with tempfile.TemporaryDirectory() as d:
            make_root(d, GOOD_SKILL + "filler\n" * 260)
            f = run_struct(d)
            self.assertEqual([(x.rule, x.severity) for x in f], [("skill_size", "FAIL")])
        with tempfile.TemporaryDirectory() as d:
            make_root(d, GOOD_SKILL + "filler\n" * (200 - GOOD_SKILL.count("\n")))   # exactly 200: ok
            self.assertEqual(run_struct(d), [])

    def test_missing_headings(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, "---\nname: x\n---\n\n## Run order\nreferences/a.md references/b.md\n")
            f = [x for x in run_struct(d) if x.rule == "hard_rules_present"]
            self.assertEqual(len(f), 2)
            self.assertTrue(any("Hard rules" in x.message for x in f))
            self.assertTrue(any("Read on demand" in x.message for x in f))

    def test_pointer_to_missing_reference_fails(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, GOOD_SKILL + "-> read references" + BS + "nope.md#x\n")
            f = run_struct(d)
            self.assertEqual(rules(f, "FAIL"), ["reference_pointer_missing"])
            self.assertIn("nope.md", f[0].message)

    def test_unreferenced_reference_fails_unless_in_moved(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, refs={"a.md": "x\n", "b.md": "x\n", "c.md": "x\n"})
            f = run_struct(d)
            self.assertEqual(rules(f), ["reference_unreferenced"])
            self.assertIn("c.md", f[0].file)
        with tempfile.TemporaryDirectory() as d:
            make_root(d, refs={"a.md": "x\n", "b.md": "x\n", "c.md": "x\n"}, moved="| h | references" + BS + "c.md |\n")
            self.assertEqual(run_struct(d), [])

    def test_shared_references_path_is_not_a_pointer(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, GOOD_SKILL + "see ../stat-shared-references/proof-strategy.md\n")
            self.assertEqual(run_struct(d), [])

    def test_moved_pointer_must_exist(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, moved="| h | references" + BS + "ghost.md |\n")
            f = run_struct(d)
            self.assertEqual(rules(f), ["reference_pointer_missing"])

    def test_missing_skill_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(lint.structure_checks(Path(d), ["proofcheck"]), [])


class OnlyAndReferencesScanTest(unittest.TestCase):
    def run_root(self, root, **kw):
        return lint.run_lint(Path(root), cli=FAKE_CLI, enums_path=SHARED / "enums.json",
                             paths_path=SHARED / "artifact-paths.json", **kw)

    def test_references_are_scanned_with_same_rules(self):
        bad = "# a\n\n```powershell\npython foo.py\n```\n"
        with tempfile.TemporaryDirectory() as d:
            make_root(d, refs={"a.md": bad, "b.md": "# b\n"})
            findings, meta = self.run_root(d, only=["proofcheck"])
            self.assertIn("proofcheck/references/a.md", meta["files"])
            hit = [f for f in findings if f.rule == "bare_python"]
            self.assertEqual([f.file for f in hit], ["proofcheck/references/a.md"])

    def test_only_excludes_other_skills_and_shared_files(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d)
            make_root(d, skill="proof-repair", skill_text=GOOD_SKILL + "filler\n" * 300)
            findings, meta = self.run_root(d, only=["proofcheck"])
            self.assertEqual(rules(findings, "FAIL"), [])
            self.assertTrue(all(n.startswith("proofcheck/") for n in meta["files"]))

    def test_without_only_all_four_are_checked_and_size_fails(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d)
            make_root(d, skill="proof-repair", skill_text=GOOD_SKILL + "filler\n" * 300)
            findings, _ = self.run_root(d)
            self.assertIn(("skill_size", "proof-repair/SKILL.md"), [(f.rule, f.file) for f in findings if f.severity == "FAIL"])

    def test_cli_only_option(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = lint.main(["--only", "proofcheck", "proof-writer"])
        self.assertEqual(code, 0, out.getvalue())

    def test_live_proofcheck_and_proof_writer_are_slim(self):
        findings, _ = lint.run_lint(lint.SKILLS, only=["proofcheck", "proof-writer"])
        self.assertEqual([f for f in findings if f.severity == "FAIL"], [])


def make_skill_text(run_order, extra=""):
    return ("---\nname: x\n---\n\n# X\n\n## Hard rules (never skip)\n\n- a\n\n## Run order\n\n" + run_order +
            "\n## Read on demand\n\n| s | references/a.md references/b.md |\n" + extra)


def run_phase(root, skill="proofcheck"):
    return lint.phase_reference_checks(Path(root), [skill])


class PhaseReferenceCoverageTest(unittest.TestCase):
    def test_every_step_with_existing_must_read_passes(self):
        run = ("1. first. must-read: references" + BS + "a.md BEFORE this step\n"
               "2. second, long\n   continuation. must-read: references/b.md BEFORE this step (part)\n")
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text(run))
            self.assertEqual(run_phase(d), [])

    def test_step_without_must_read_fails_with_line(self):
        run = "1. first. must-read: references" + BS + "a.md\n2. second -> read references" + BS + "b.md\n"
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text(run))
            f = run_phase(d)
            self.assertEqual([(x.rule, x.severity) for x in f], [("phase_reference_coverage", "FAIL")])
            self.assertIn("2. second", f[0].text)

    def test_must_read_target_must_exist(self):
        run = "1. first. must-read: references" + BS + "ghost.md BEFORE this step\n"
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text(run))
            f = run_phase(d)
            self.assertEqual(rules(f, "FAIL"), ["phase_reference_coverage"])
            self.assertIn("ghost.md", f[0].message)

    def test_numbered_line_inside_a_fence_is_not_a_step(self):
        run = ("1. first. must-read: references" + BS + "a.md BEFORE this step\n\n```text\n2. not a step\n```\n")
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text(run))
            self.assertEqual(run_phase(d), [])

    def test_empty_run_order_fails(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text("no steps here\n"))
            self.assertEqual(rules(run_phase(d), "FAIL"), ["phase_reference_coverage"])

    def test_run_lint_reports_it(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text("1. no pointer\n"))
            findings, _ = lint.run_lint(Path(d), cli=FAKE_CLI, enums_path=SHARED / "enums.json",
                                        paths_path=SHARED / "artifact-paths.json", only=["proofcheck"])
            self.assertIn("phase_reference_coverage", rules(findings, "FAIL"))

    def test_live_run_orders_all_have_must_read(self):
        self.assertEqual(lint.phase_reference_checks(lint.SKILLS, lint.PROOF_SKILLS), [])


MVP_OK = ("1. locate. must-read: references" + BS + "a.md BEFORE this step\n"
          "2. MVP branch (proposal-only): draft under audit" + BS + "inbox" + BS + "repair-proposals" + BS +
          ", never call the writer into audit/07_repairs; stop where repair-record is needed. "
          "must-read: references" + BS + "a.md BEFORE this step\n")


def make_repair_root(root, run_order):
    return make_root(root, make_skill_text(run_order), skill="proof-repair")


class MvpRepairBranchTest(unittest.TestCase):
    def run_mvp(self, run_order):
        with tempfile.TemporaryDirectory() as d:
            make_repair_root(d, run_order)
            return lint.mvp_repair_branch_checks(Path(d))

    def test_proposal_only_run_order_passes(self):
        self.assertEqual(self.run_mvp(MVP_OK), [])

    def test_missing_mvp_branch_fails(self):
        f = self.run_mvp("1. locate. must-read: references" + BS + "a.md\n")
        self.assertEqual(rules(f, "FAIL"), ["mvp_repair_branch"])

    def test_runnable_writer_lint_into_07_repairs_fails(self):
        run = MVP_OK + ("3. old step 5B. must-read: references" + BS + "a.md\n\n```powershell\nuv run python proof_gap_scan.py "
                        "--proof \"C:" + BS + "abs" + BS + "audit" + BS + "07_repairs" + BS + "I-0007" + BS + "proof_package.md\"\n```\n")
        f = self.run_mvp(run)
        self.assertIn("mvp_repair_branch", rules(f, "FAIL"))
        self.assertTrue(any("07_repairs" in x.text for x in f))

    def test_prose_write_step_into_07_repairs_fails(self):
        run = MVP_OK + "3. /proof-writer writes audit/07_repairs/I-0007/proof_package.md. must-read: references" + BS + "a.md\n"
        self.assertIn("mvp_repair_branch", rules(self.run_mvp(run), "FAIL"))

    def test_resume_returns_repair_step_claim_fails(self):
        run = MVP_OK + "3. Resume: `proofaudit resume` returns the first unfinished repair step. must-read: references" + BS + "a.md\n"
        f = self.run_mvp(run)
        self.assertTrue(any("resume" in x.message for x in f))

    def test_negated_resume_note_is_ok(self):
        run = MVP_OK + "3. `resume` does not return a repair step (it reads only audit results). must-read: references" + BS + "a.md\n"
        self.assertEqual(self.run_mvp(run), [])

    def test_hard_rules_mentioning_07_repairs_are_not_scanned(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text(MVP_OK).replace("- a\n", "- records live under audit/07_repairs/ (CLI-written)\n"),
                      skill="proof-repair")
            self.assertEqual(lint.mvp_repair_branch_checks(Path(d)), [])

    def test_other_skills_are_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            make_root(d, make_skill_text("1. x\n"))
            self.assertEqual(lint.mvp_repair_branch_checks(Path(d)), [])

    def test_live_proof_repair_passes(self):
        self.assertEqual(lint.mvp_repair_branch_checks(lint.SKILLS), [])


REPORTS_FIXTURE = '''
def export_proof_audit(ws):
    summary = {}
    doc = {
        "audit_skill": "x", "verdict": "PASS", "summary": "s",
        "details": {
            "counts": summary,
            "results": [{"unit_id": u, "label": 1} for u in []],
            "flag": True,
        },
    }
    return doc
'''
EXAMPLE_TMPL = ('# t\n\n```json\n{"audit_skill": "x", "verdict": "PASS", "summary": "s", '
                '"details": {"counts": {"a": 1}, "results": [{"unit_id": "U", "label": 1}], "flag": true}}\n```\n')


class ExportExampleKeysTest(unittest.TestCase):
    def check(self, example_text, reports_text=REPORTS_FIXTURE):
        with tempfile.TemporaryDirectory() as d:
            rp, ep = Path(d) / "reports.py", Path(d) / "submission-artifact.md"
            rp.write_text(reports_text, encoding="utf-8")
            ep.write_text(example_text, encoding="utf-8")
            return lint.export_example_key_checks(Path(d), reports_path=rp, example_path=ep)

    def test_shape_reads_nested_keys_from_the_source(self):
        with tempfile.TemporaryDirectory() as d:
            rp = Path(d) / "reports.py"
            rp.write_text(REPORTS_FIXTURE, encoding="utf-8")
            shape = lint.exporter_key_shape(rp)
        self.assertEqual(set(shape), {"audit_skill", "verdict", "summary", "details"})
        self.assertEqual(set(shape["details"]), {"counts", "results", "flag"})
        self.assertEqual(set(shape["details"]["results"][0]), {"unit_id", "label"})
        self.assertIsNone(shape["details"]["counts"])

    def test_matching_example_passes(self):
        self.assertEqual(self.check(EXAMPLE_TMPL), [])

    def test_missing_top_level_key_fails(self):
        f = self.check(EXAMPLE_TMPL.replace('"verdict": "PASS", ', ""))
        self.assertEqual(rules(f, "FAIL"), ["export_example_keys"])
        self.assertIn("verdict: emitted by the exporter", f[0].message)

    def test_extra_documented_key_fails(self):
        f = self.check(EXAMPLE_TMPL.replace('"flag": true', '"flag": true, "theorems_audited": 3'))
        self.assertEqual(rules(f, "FAIL"), ["export_example_keys"])
        self.assertIn("details.theorems_audited: documented", f[0].message)

    def test_missing_nested_list_item_key_fails(self):
        f = self.check(EXAMPLE_TMPL.replace('{"unit_id": "U", "label": 1}', '{"unit_id": "U"}'))
        self.assertTrue(any("details.results.label" in x.message for x in f))

    def test_exporter_gaining_a_key_is_caught(self):
        f = self.check(EXAMPLE_TMPL, REPORTS_FIXTURE.replace('"flag": True,', '"flag": True, "extra": 1,'))
        self.assertTrue(any("details.extra" in x.message for x in f))

    def test_no_example_block_fails(self):
        self.assertEqual(rules(self.check("# nothing\n"), "FAIL"), ["export_example_keys"])

    def test_invalid_json_example_fails(self):
        self.assertEqual(rules(self.check("```json\n{\"audit_skill\": [}\n```\n"), "FAIL"), ["export_example_keys"])

    def test_missing_reference_file_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(lint.export_example_key_checks(Path(d)), [])

    def test_live_example_matches_the_live_exporter(self):
        self.assertEqual(lint.export_example_key_checks(lint.SKILLS), [])

    def test_legacy_schema_would_fail(self):
        legacy = lint.SKILLS / "proof-checker" / "references" / "legacy-submission-schema.md"
        if not legacy.exists():
            self.skipTest("no legacy archive")
        with tempfile.TemporaryDirectory() as d:
            ep = Path(d) / "x.md"
            ep.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
            f = lint.export_example_key_checks(lint.SKILLS, example_path=ep)
        self.assertTrue(any(x.rule == "export_example_keys" for x in f))


if __name__ == "__main__":
    unittest.main()
