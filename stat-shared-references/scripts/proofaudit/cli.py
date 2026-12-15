"""proofaudit command line. Every command takes an absolute --workspace; --json prints machine output.

Exit codes: 0 ok / pass, 1 deterministic finding or gate not passed, 2 usage/schema/runtime error,
3 workspace stale, 4 lock conflict, 5 waiting on an external reviewer or user decision.
"""
import argparse
import json
import re
import sys
import traceback
from pathlib import Path

from . import __version__, core, diffing, findings, freeze, reports, reviews, safepaths
from .codec import dumps_human, read_source
from .errors import GateError, ProofAuditError, UsageError
from .registry import ENUMS
from .store import Workspace

EPILOG = """exit codes: 0 ok | 1 finding/gate failed | 2 usage/schema error | 3 workspace stale | 4 lock busy |
5 waiting on external reviewer/user.
LLM output goes ONLY to <workspace>\\audit\\inbox\\ (use `capture`); authority files are written only by this CLI.
Run as: uv run python <skills>\\stat-shared-references\\scripts\\proofaudit_cli.py <subcommand> --workspace ABS ..."""


DEFAULT_HELP = {
    "unit_id": "unit id U-NNNN as listed in RESULTS.json", "to": "target workflow state",
    "call_id": "review call id RV-NNNN", "thread_id": "threadId returned by the first MCP call",
    "issue_id": "issue id I-NNNN", "input": "absolute path of a JSON file under audit/inbox/",
    "kind": "kind selector (see the command description)", "role": "review role",
    "response": "absolute path of the reviewer reply file", "script": "absolute path of the script",
    "diff": "absolute path of a diff JSON", "from_snap": "snapshot id to compare from",
    "skills_root": "absolute path of the skills directory", "file": "absolute path of the file",
    "scope": "validation scope", "main": "absolute path of the main .tex file",
    "receipt": "absolute path of the reviewer receipt JSON", "trace": "absolute path of the provider trace file",
    "evidence_id": "evidence id E-NNNN", "review_call": "review call id RV-NNNN",
    "user_receipt": "absolute path of the user-signed receipt JSON", "error_code": "typed review error code",
    "input_id": "input id IN-NNNN", "diff_id": "diff id D-NNNN produced by diff-record",
}

# commands that change workspace state (and so refuse to run without an anchor when run.anchor_required is set)
MUTATING = {"repair-integrity", "set-assurance", "freeze", "record", "advance", "review-begin", "review-reply", "review-correct-response", "review-bind",
            "review-complete", "review-timeout", "review-fail", "evidence-record", "evidence-validate",
            "evidence-run", "issue-close", "issue-waive", "input-check", "snapshot", "diff-record", "invalidate",
            "convergence-verdict",
            "report-data", "report-record", "factcheck-begin", "factcheck-record", "finalize-result",
            "finalize-audit", "export"}


def build_parser():
    p = argparse.ArgumentParser(prog="proofaudit_cli.py", description="Single-writer proof-audit state CLI "
                                "(non-formal audit; formal_verification is always false).",
                                epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version="proofaudit " + __version__)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="SUBCOMMAND")

    def add(name, help_, ws=True):
        sp = sub.add_parser(name, help=help_, description=help_, epilog=EPILOG,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
        if ws:
            sp.add_argument("--workspace", required=True, metavar="ABS", help="absolute path of the paper workspace")
        sp.add_argument("--json", action="store_true", help="print machine-readable JSON on stdout")
        if ws:
            sp.add_argument("--anchor", metavar="ABS",
                            help="absolute path of an external anchor file OUTSIDE the workspace (default: env "
                                 "PROOFAUDIT_ANCHOR); with it every commit appends the event head and every "
                                 "mutation refuses a chain that does not extend it")
        return sp

    s = add("init", "create audit/ directories, run.json, empty RESULTS.json and the genesis event")
    s.add_argument("--main", required=True, metavar="ABS", help="absolute path of the main .tex file")
    s.add_argument("--supplement", metavar="ABS", help="absolute path of the supplement .tex (optional)")
    s.add_argument("--supplement-mode", default="none", help="none | separate-self-contained | linked-appendix")
    s.add_argument("--assurance", default="draft",
                   help="draft | submission. The DEFAULT is draft (no submission-grade gates); pass "
                        "`--assurance submission` explicitly to demand a fact-checked report, self-attested-trace-"
                        "bound reviews and the other submission gates")
    s.add_argument("--anchor-required", action="store_true",
                   help="record in run.json that an external anchor is mandatory: every mutating command then "
                        "refuses without --anchor / PROOFAUDIT_ANCHOR and submission needs a current anchor "
                        "(needs --anchor now)")
    s.add_argument("--main-label", action="append", metavar="LABEL",
                   help="register an explicit main (headline) result by its label, repeatable; in addition to "
                        "the automatic theorem environments of the main file")
    s.add_argument("--accept-no-anchor", action="store_true",
                   help="assurance=submission needs --anchor (or PROOFAUDIT_ANCHOR) and records anchor_required; "
                        "this flag explicitly accepts running WITHOUT one: run.json gets anchor_waived=true and "
                        "FINAL_MANIFEST/export state 'no external anchor; detects accidental/naive edits only'")
    s.add_argument("--reference-mode", default="single-file", help="recorded in RESULTS.json (single-file | two-file)")
    s.add_argument("--executor-model", default="claude-sonnet-5-5", help="executor model id exported to PROOF_AUDIT.json")
    s.add_argument("--audit-id", help="override the generated audit id (PA-YYYYMMDD-001)")

    s = add("set-assurance", "raise a draft run to assurance=submission in ONE transaction: scans every evidence-run "
                             "receipt of the history (each must be human-approved) and records the anchor policy "
                             "(--anchor ABS / PROOFAUDIT_ANCHOR => anchor_required, or --accept-no-anchor => "
                             "anchor_waived). finalize-audit --assurance can never raise the level")
    s.add_argument("--to", required=True, help="submission (the only target; assurance is never lowered)")
    s.add_argument("--accept-no-anchor", action="store_true",
                   help="explicitly accept running WITHOUT an external anchor (recorded as anchor_waived; the audit "
                        "then detects accidental/naive edits only). Mutually exclusive with --anchor")

    s = add("index", "dry-run: list theorem-like units, labels, ambiguities and dependency graph (writes nothing)")
    s = add("freeze", "freeze source manifest and verbatim statements (hash over UTF-8 after CRLF->LF)")
    s.add_argument("--new-revision", action="store_true",
                   help="increment the freeze revision; changed statements get a new immutable revision, "
                        "consumers are marked STALE; old revisions are never overwritten")
    s.add_argument("--allow-ambiguous", action="store_true", help="proceed despite INDEX_AMBIGUOUS findings")
    s.add_argument("--strict-crosscheck", action="store_true",
                   help="treat a label mismatch against the proof_index.py cross-check as a blocking error "
                        "(already the default under assurance=submission)")
    s.add_argument("--no-strict-crosscheck", action="store_true",
                   help="under assurance=submission, turn the default strict cross-check OFF (mismatches are then "
                        "only reported)")
    s.add_argument("--main-label", action="append", metavar="LABEL",
                   help="register an explicit main (headline) result by its label, repeatable (must name an "
                        "auditable unit in the sources, otherwise freeze is refused)")

    s = add("capture", "store raw LLM JSON from stdin (or --input-file) into audit/inbox/ (non-authoritative)")
    s.add_argument("--kind", required=True, help="label used in the inbox file name")
    s.add_argument("--stdin", action="store_true", help="read JSON from stdin (default)")
    s.add_argument("--input-file", metavar="ABS", help="read JSON from this file instead of stdin")

    s = add("record", "validate an inbox file and write the authority object (CLI allocates IDs, computes severity)")
    s.add_argument("--kind", required=True,
                   help="issue | issue-state | input | input-state | input-check | statement-gate | edge | "
                        "mechanical-finding | local-check | theory-route | theory-probes")
    s.add_argument("--input", required=True, metavar="ABS", help="absolute path of a file under audit/inbox/")

    s = add("advance", "request a legal state transition (CHECKING, CHECKED, UNFINISHED, STATEMENT_FROZEN, STALE; GATE_PASSED only from STALE as a gate carry-over)")
    s.add_argument("--unit-id", required=True)
    s.add_argument("--to", required=True)

    s = add("review-begin", "create a PENDING review call (thread_id=null, always a fresh thread) and render "
                            "the path-only prompt; the role's mandatory files are fixed and --paths adds to them "
                            "(for role convergence the frozen sources named in --paths are the scope, replacing "
                            "the default of every changed source). A unit-review needs state CHECKED, or REVIEWED "
                            "while an issue of the unit is FIXED_PENDING_REAUDIT (a fresh closing review after a "
                            "later source edit; the local check is re-validated, not redone)")
    s.add_argument("--role", required=True,
                   help="statement-gate | unit-review | report-factcheck | convergence | evidence-review | "
                        "input-review")
    s.add_argument("--unit-id")
    s.add_argument("--template", default="proof_review.txt", help="template file name in proofaudit/templates/")
    s.add_argument("--paths", nargs="*", metavar="ABS",
                   help="EXTRA absolute files (inside the workspace, on the role allowlist); mandatory files "
                        "are always included and cannot be omitted")
    s.add_argument("--supersedes", metavar="RV-ID",
                   help="explicit retry of a PENDING/TIMEOUT/ERROR call; a RETURNED call is never superseded (its "
                        "findings stay in force) - start a fresh re-review instead")
    s.add_argument("--evidence-id", metavar="E-ID", help="evidence under review (role evidence-review only)")
    s.add_argument("--input-id", metavar="IN-ID", help="input under review (role input-review only)")
    s.add_argument("--diff-id", metavar="D-ID",
                   help="role convergence only: the diff authority object (diff-record) the review checks; frozen "
                        "sources in --paths set the scope (default: every changed source), and --paths may add "
                        "pre-repair copies whose hash matches the baseline snapshot")
    s.add_argument("--context-paths", nargs="*", metavar="ABS",
                   help="role convergence only: frozen sources the reviewer reads as context (the statements the "
                        "scope cites); they are not scope, add no closure-matrix entry and do not count as covered")
    s = add("review-reply", "follow-up question to the reviewer about ITS OWN finding, in the parent's thread")
    s.add_argument("--parent-call", required=True, metavar="RV-ID")
    s.add_argument("--finding-id", required=True, metavar="RV-ID#N", help="finding of the parent call, e.g. RV-0003#2")
    s.add_argument("--supersedes", metavar="RV-ID", help="retry of a PENDING/TIMEOUT/ERROR reply to the same finding")
    s = add("review-correct-response", "atomically replace an ERROR/MALFORMED_RESPONSE call by a same-thread "
                                       "correction call that, once valid, performs the original transition")
    s.add_argument("--call-id", required=True, metavar="RV-ID", help="the malformed ERROR call to correct")
    s = add("review-bind", "bind the threadId returned by the first MCP call (do this BEFORE parsing content)")
    s.add_argument("--call-id", required=True)
    s.add_argument("--thread-id", required=True)
    s = add("review-complete", "record the reviewer response with its receipt; verifies hashes, full response "
                               "schema (incl. coverage), advances state")
    s.add_argument("--call-id", required=True)
    s.add_argument("--response", required=True, metavar="ABS", help="file containing the reviewer's JSON reply")
    s.add_argument("--receipt", required=True, metavar="ABS",
                   help="JSON {provider, tool_call_id, thread_id, model, reasoning, prompt_sha256, response_sha256, "
                        "provider_trace_sha256?}; model must be gpt-6.3-astra, reasoning medium (no defaults)")
    s.add_argument("--trace", metavar="ABS",
                   help="trace file whose sha256 equals receipt.provider_trace_sha256 and which names the thread id, "
                        "tool_call_id and the prompt/response sha256 of the call; it is SELF-ATTESTED by the "
                        "executor (SELF_ATTESTED_TRACE_BOUND, not forgery resistant); without it the call is "
                        "DECLARED (provisional) and cannot support a submission PASS")
    s = add("review-timeout", "mark a PENDING call TIMEOUT; blocks finalize, no automatic retry")
    s.add_argument("--call-id", required=True)
    s.add_argument("--reason", default="timeout")
    s.add_argument("--error-code", default="TIMEOUT", help="TIMEOUT | QUOTA_WAIT")
    s = add("review-fail", "mark a PENDING call ERROR with a typed error_code (blocks finalize)")
    s.add_argument("--call-id", required=True)
    s.add_argument("--error-code", required=True,
                   help="QUOTA_WAIT | ORPHANED_PENDING | MALFORMED_RESPONSE | REVIEW_UNAVAILABLE | NOT_RUN | "
                        "CONFIG_MISMATCH | RECEIPT_INVALID | INPUT_CHANGED | PROMPT_TAMPERED | UNKNOWN | TIMEOUT")
    s.add_argument("--reason", default="")

    s = add("evidence-record", "record a failure certificate for an issue (always CANDIDATE)")
    s.add_argument("--issue-id", required=True)
    s.add_argument("--input", required=True, metavar="ABS")
    s = add("evidence-validate", "VALIDATE exact evidence with an independent evidence-review receipt")
    s.add_argument("--evidence-id", required=True)
    s.add_argument("--review-call", required=True, metavar="RV-ID")
    s = add("issue-close", "repair-close: FIXED_PENDING_REAUDIT -> CLOSED with a blind re-audit receipt and a "
                           "non-empty statement/proof diff, or a change at the issue's recorded location "
                           "(--baseline) or at a declared repair site (--fix-location). The closing review must have "
                           "read the unit's statement and proof files and the files of the location and repair site")
    s.add_argument("--issue-id", required=True)
    s.add_argument("--review-call", required=True, metavar="RV-ID",
                   help="fresh self-attested-trace-bound ACCEPT unit-review begun after the fix on the repaired "
                        "source set")
    s.add_argument("--diff-id", required=True, metavar="D-ID",
                   help="diff authority object created by `diff-record --from SNAP-ID` (the CLI recomputes it "
                        "from the recorded snapshot; a hand-made diff file is not accepted)")
    s.add_argument("--baseline", metavar="ABS",
                   help="for a repair outside the unit's statement and proof: the pre-fix copy of the file of the "
                        "issue's recorded location. It must have the normalized hash the baseline snapshot recorded, "
                        "and the change from it must touch that location")
    s.add_argument("--fix-location", metavar="PATH:LO-HI",
                   help="with --baseline: the declared repair site when the repair sits next to the defect rather "
                        "than on the recorded location; LO-HI in the line numbers of the pre-fix copy, which is then "
                        "the copy of PATH. The closure records both the issue location and the repair site")
    s = add("convergence-verdict", "post-repair P6: derive the mechanical CONVERGED / NOT CONVERGED from the "
                                   "returned convergence reviews of the current sources, the issue and unit states "
                                   "and the lock lint; writes CONVERGENCE_VERDICT.json/.md")
    s.add_argument("--diff-id", required=True, metavar="D-ID")
    s.add_argument("--lock-lint", metavar="ABS", help="JSON output of cache_queue_lint.py --json-out (FAIL must be 0)")
    s.add_argument("--no-lock-manifest", action="store_true", help="the paper has no cited-results lock manifest")
    s = add("issue-waive", "waive an open issue; the ONLY path for S0/S1; needs a user-signed receipt file")
    s.add_argument("--issue-id", required=True)
    s.add_argument("--user-receipt", required=True, metavar="ABS")
    s.add_argument("--disposition", default="ACCEPTED_BY_AUTHOR", help="ACCEPTED_BY_AUTHOR | WONT_FIX")
    s = add("evidence-run", "execute a counterexample script in an isolated temp dir (hash-compared, no OS "
                            "sandbox) with timeout and write a hashed receipt")
    s.add_argument("--issue-id", required=True)
    s.add_argument("--script", required=True, metavar="ABS")
    s.add_argument("--timeout-seconds", type=int, default=60)
    s.add_argument("--numeric-mode", default="FLOAT", help="RATIONAL_EXACT | SYMBOLIC | FLOAT | RANDOM "
                   "(only exact modes can be VALIDATED)")
    s.add_argument("--kind", default="COUNTEREXAMPLE_EXACT")
    s.add_argument("--claim", default="counterexample script")
    s.add_argument("--approved-script-sha256", metavar="HASH",
                   help="sha256 of the script a human has read; REQUIRED under assurance=submission (the script "
                        "runs without an OS sandbox, the hash is an approval attestation, not isolation)")

    s = add("snapshot", "hash sources + statements + authority files into a frozen manifest")
    s.add_argument("--kind", default="manual", help="audit-baseline | pre-apply | post-apply | manual")
    s = add("diff", "report changed statements/definitions/assumptions/proofs between snapshots or current")
    s.add_argument("--from", dest="from_snap", required=True, metavar="SNAP-ID")
    s.add_argument("--to", default="current", metavar="SNAP-ID|current")
    s.add_argument("--json-out", metavar="ABS",
                   help="absolute .json path under <workspace>\\audit (not state/inbox)")
    s = add("diff-record", "record a diff AUTHORITY object (D-NNNN) from a recorded snapshot to the current frozen "
                           "sources: from_snapshot_id, to_source_set_sha256, generated_event_seq")
    s.add_argument("--from", dest="from_snap", required=True, metavar="SNAP-ID")
    s = add("input-check", "attach an input-check receipt from a RETURNED input-review call (the only way to "
                           "EXACT_STATEMENT_CHECKED / INDEPENDENTLY_CHECKED)")
    s.add_argument("--input-id", required=True, metavar="IN-ID")
    s.add_argument("--review-call", required=True, metavar="RV-ID")
    s = add("invalidate", "mark changed units and transitive consumers (syntactic+semantic edges, plus the "
                          "baseline snapshot's edges so that consumers of a removed unit are found) STALE; a "
                          "proof-only change also reaches the units with a proof_ref edge to it")
    s.add_argument("--diff", required=True, metavar="ABS", help="JSON written by `diff --json-out`")

    s = add("report-data", "generate REPORT_DATA.json (all counts/tables/blocks) from RESULTS/issues/inputs")
    s = add("report-record", "accept the candidate report (from inbox); generated blocks must be unaltered")
    s.add_argument("--input", required=True, metavar="ABS")
    s = add("factcheck-begin", "begin a report-factcheck review call bound to the candidate report hash")
    s.add_argument("--paths", nargs="*", metavar="ABS")
    s.add_argument("--supersedes", metavar="RV-ID")
    s = add("factcheck-record", "consume the stored reviewer response of a report-factcheck call (covers every "
                                "generated claim id; bound to candidate/claims/prompt/response hashes)")
    s.add_argument("--call-id", required=True)

    s = add("finalize-result", "derive the result verdict from issues/inputs/calls (never LLM-set)")
    s.add_argument("--unit-id", required=True)
    s.add_argument("--as-unfinished", action="store_true")
    s.add_argument("--allow-pending-deps", action="store_true")
    s = add("finalize-audit", "global gate: all results final, no blocking calls, fact-check hash matches; "
                              "--assurance submission lists every unmet gate and exits 1")
    s.add_argument("--assurance", choices=["draft", "submission"],
                   help="check against this assurance level; it may NOT exceed the run's level (raise the run with "
                        "`set-assurance --to submission`); on a submission run the submission gates always apply")
    s = add("export", "write PROOF_AUDIT.json (assurance-contract compatible; conditional results => WARN)")
    s.add_argument("--format", default="proof-audit-v1")
    s.add_argument("--output", metavar="ABS", help="only <workspace>\\PROOF_AUDIT.json is accepted")
    s.add_argument("--audit-skill", default="proof-checker")
    s.add_argument("--verify", action="store_true", help="also check the export field-by-field against the contract")

    s = add("validate", "all mechanical validation (schemas, event chain, artifact hashes, LF/UTF-8, drift)")
    s.add_argument("--scope", default="all", choices=["all", "state", "reports", "repairs"])
    s = add("status", "state table")
    s = add("resume", "first non-terminal step; exit 5 when waiting on reviewer/user")
    s = add("replay", "re-verify evidence receipts by hash and run validate")
    s = add("recover", "finish or roll back an interrupted commit (journal), then report chain/artifact errors; "
                       "exit 1 if any remain")
    s = add("repair-integrity", "deliberate two-step recovery from a hand edit / quarantined journal: --dry-run "
                                "prints the discrepancy digest; applying needs --expected-digest and --reason "
                                "and appends one chained repair_integrity event (exit 3 if the chain or anchor "
                                "is itself broken)")
    s.add_argument("--dry-run", action="store_true", help="only list the discrepancies and print the digest")
    s.add_argument("--expected-digest", metavar="HASH", help="digest printed by the dry run (required to apply)")
    s.add_argument("--reason", help="why the discrepancy is acceptable (at least 8 characters; required to apply)")
    s.add_argument("--operator", help="name recorded in the event (default: the OS user)")
    s.add_argument("--invalidate-all", action="store_true",
                   help="REQUIRED to re-baseline a SEMANTIC authority file (issues, inputs, RESULTS, statements, "
                        "review calls, local checks, manifests ...): every auditable unit goes STALE and the "
                        "submission gate then demands a refreeze + full re-review chain")
    s.add_argument("--reviewed-diff-sha256", metavar="HASH",
                   help="with --invalidate-all: the diff_sha256 printed by --dry-run (the hash of the normalized "
                        "recorded->actual diff you read)")
    s = add("anchor", "write/read/verify the external anchor (append-only copy of the event head kept OUTSIDE the "
                      "workspace; without it the hash chain detects accidental edits only)")
    s.add_argument("action", choices=["write", "read", "verify"],
                   help="write: append the current event head | read: list anchored heads | verify: check the "
                        "chain against them (exit 1 on mismatch)")

    s = add("templates", "list the review templates with their sha256 and whether enums.json "
                         "approved_template_sha256 (the release-approved template manifest) lists exactly those bytes; "
                         "--update-manifest is a release step that refreshes the manifest (refused while "
                         "PROOFAUDIT_AUDIT_ACTIVE=1)", ws=False)
    s.add_argument("--update-manifest", action="store_true",
                   help="rewrite enums.json approved_template_sha256 with the CURRENT template hashes (release step: "
                        "read the templates first; refused while PROOFAUDIT_AUDIT_ACTIVE=1)")
    s.add_argument("--expect-bundle-sha256", metavar="HASH",
                   help="the bundle_sha256 printed by `templates` (required with --update-manifest; proves the "
                        "current files were listed)")
    s = add("lint-prompt", "independence lint for a review prompt file", ws=False)
    s.add_argument("--file", required=True, metavar="ABS")
    s = add("lint-skills", "thin wrapper around skill_lint.py", ws=False)
    s.add_argument("--skills-root", required=True, metavar="ABS")
    s.add_argument("extra", nargs="*", help="extra args passed to skill_lint.py (after --)")
    s = add("theory-registry-validate", "validate the theory-pattern registry (shared dir plus an optional data-only "
                                        "local overlay); exit 0 valid, 1 with the error list", ws=False)
    s.add_argument("--shared", required=True, metavar="DIR", help="the shared theory-patterns directory")
    s.add_argument("--patterns-local", metavar="ABS", help="absolute path of a local pattern overlay directory")
    s = add("theory-route", "read-only: list candidate theory patterns for a unit text (keyword and LaTeX features; "
                            "candidates only, activations are recorded separately)", ws=False)
    s.add_argument("--unit", required=True, metavar="U-NNNN", help="unit id U-NNNN the text belongs to")
    s.add_argument("--text-file", required=True, metavar="ABS", help="absolute path of the unit text (UTF-8)")
    s.add_argument("--claim-type", metavar="T", help="claim type from stages.json claim_types (selects the sub-graph)")
    s.add_argument("--shared", metavar="DIR", help="shared theory-patterns directory (default: the installed one)")
    s.add_argument("--patterns-local", metavar="ABS", help="absolute path of a local pattern overlay directory")
    s = add("migrate", "OUT OF SCOPE for the MVP: importing a v1 audit is not implemented; always exits 2", ws=False)
    s.add_argument("--from-version", default="1", help="ignored (command is out of scope for the MVP)")
    for sp in sub.choices.values():
        for act in sp._actions:
            if act.option_strings and not act.help:
                act.help = DEFAULT_HELP.get(act.dest, act.dest.replace("_", " "))
    return p


def _emit(args, payload):
    if args.json:
        sys.stdout.write(dumps_human(payload))
    else:
        for k, v in payload.items():
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False, sort_keys=True)
            sys.stdout.write("%s: %s\n" % (k, v))


def _status_text(st):
    lines = ["audit %s  phase=%s  freeze=%s  assurance=%s" % (st["audit_id"], st["phase"], st["freeze_id"],
                                                             st["assurance"]),
             "summary: " + json.dumps(st["summary"], sort_keys=True),
             "open issues: %d  blocking calls: %s  stale sources: %s" % (
                 st["open_issues"], [c["call_id"] for c in st["blocking_calls"]], st["stale_sources"] or "no")]
    lines.append("%-8s %-20s %-12s %-16s %s" % ("UNIT", "LABEL", "KIND", "STATE", "VERDICT"))
    for r in st["results"]:
        lines.append("%-8s %-20s %-12s %-16s %s" % (r["unit_id"], r["label"], r["kind"], r["state"],
                                                    r["verdict"] or "-"))
    return "\n".join(lines) + "\n"


def run(args):
    c = args.cmd
    if c == "lint-prompt":
        p = Path(args.file)
        if not p.is_absolute() or not p.is_file():
            raise UsageError("--file must be an existing absolute path")
        viol = reviews.lint_prompt_text(read_source(p)[0])
        return {"ok": not viol, "violations": viol}, (1 if viol else 0)
    if c == "lint-skills":
        return core.lint_skills(args.skills_root, args.extra)
    if c == "templates":
        if args.update_manifest:
            if not args.expect_bundle_sha256:
                raise UsageError("--update-manifest needs --expect-bundle-sha256 (run `templates` first, read the "
                                 "templates, then pass the printed bundle_sha256)")
            return reviews.update_template_manifest(args.expect_bundle_sha256), 0
        st = reviews.template_manifest_status()
        return st, (0 if st["all_approved"] else 1)
    if c == "theory-registry-validate":
        from .theory import registry as _tr
        try:
            reg = _tr.load_registry(args.shared, args.patterns_local)
        except _tr.TheoryRegistryError as exc:
            return {"ok": False, "errors": exc.errors or [exc.message]}, 1
        return {"ok": True, "errors": [], "pattern_count": len(reg.patterns),
                "registry_sha256": reg.registry_sha256, "overlay_sha256": reg.overlay_sha256}, 0
    if c == "theory-route":
        from .theory import registry as _tr, routing as _rt
        if not re.match(r"^U-\d{4,}$", args.unit):
            raise UsageError("--unit must look like U-0001")
        tp = Path(args.text_file)
        if not tp.is_absolute() or not tp.is_file():
            raise UsageError("--text-file must be an existing absolute path")
        try:
            reg = _tr.load_registry(args.shared, args.patterns_local)
        except _tr.TheoryRegistryError as exc:
            raise GateError("theory registry is invalid", errors=exc.errors or [exc.message])
        route = _rt.route_unit(read_source(tp)[0], reg, args.claim_type)
        return dict(route, unit_id=args.unit, registry_sha256=reg.registry_sha256,
                    overlay_sha256=reg.overlay_sha256), 0
    if c == "migrate":
        raise UsageError("migrate is out of scope for the MVP and is not implemented: start a new audit with "
                         "`init` + `freeze` instead of importing a v1 audit")
    ws = Workspace(args.workspace, anchor=getattr(args, "anchor", None))
    args._ws = ws
    args._anchor_required = False
    if ws.anchor:
        ap = Path(str(ws.anchor))
        if not ap.is_absolute():
            raise UsageError("--anchor / PROOFAUDIT_ANCHOR must be an absolute path: %s" % ws.anchor)
        if ws.is_inside(ap):
            raise UsageError("the anchor must live outside the workspace (an anchor next to the chain protects "
                             "nothing): %s" % ws.anchor)
    if c in MUTATING and ws.initialized():
        args._anchor_required = bool((ws.read_json("run") or {}).get("anchor_required"))
        if args._anchor_required and not ws.anchor:
            raise UsageError("this workspace was initialized with --anchor-required: pass --anchor ABS or set "
                             "PROOFAUDIT_ANCHOR (mutating commands refuse without an external anchor)")
    if c == "init":
        submission = args.assurance == "submission"
        if args.anchor_required and not ws.anchor:
            raise UsageError("--anchor-required needs --anchor ABS or PROOFAUDIT_ANCHOR")
        if args.accept_no_anchor and ws.anchor:
            raise UsageError("--accept-no-anchor contradicts --anchor / PROOFAUDIT_ANCHOR: drop one of them")
        if submission and not ws.anchor and not args.accept_no_anchor:
            raise UsageError("--assurance submission needs an external anchor: pass --anchor ABS (a file OUTSIDE "
                             "the workspace) or set PROOFAUDIT_ANCHOR; to run without one pass --accept-no-anchor "
                             "(recorded as anchor_waived; the audit then detects accidental/naive edits only)")
        anchor_required = bool(args.anchor_required or (submission and ws.anchor))
        anchor_waived = bool(submission and args.accept_no_anchor)
        out = freeze.init_workspace(ws, args.main, args.supplement, args.supplement_mode, args.assurance,
                                    args.reference_mode, args.executor_model, args.audit_id,
                                    anchor_required=anchor_required, anchor_waived=anchor_waived,
                                    main_labels=args.main_label)
        return out, 0
    if c == "set-assurance":
        return core.set_assurance(ws, args.to, args.accept_no_anchor), 0
    if c == "index":
        return freeze.index_preview(ws), 0
    if c == "freeze":
        if args.main_label:
            ws.require_initialized()
            known = {u["label"] for u in freeze.index_preview(ws)["units"] if u["kind"] in ENUMS["auditable_kinds"]}
            bad = sorted(set(args.main_label) - known)
            if bad:
                raise GateError("--main-label %s does not name an auditable (theorem-like) unit in the sources "
                                "(nothing frozen)" % bad, unresolved=bad)
        if args.strict_crosscheck and args.no_strict_crosscheck:
            raise UsageError("--strict-crosscheck and --no-strict-crosscheck contradict each other")
        out = freeze.freeze(ws, args.new_revision, args.allow_ambiguous, args.strict_crosscheck,
                            args.no_strict_crosscheck)
        if args.main_label or (ws.read_json("run") or {}).get("main_labels"):
            m = core.apply_main_labels(ws, args.main_label)
            out.update({"main_labels": m["main_labels"], "main_result_ids": m["main_result_ids"],
                        "main_labels_unresolved": m["unresolved"]})
            if m.get("event_head"):
                out["event_head"] = m["event_head"]
        return out, 0
    if c == "capture":
        if args.input_file:
            data = Path(args.input_file).read_bytes()
        else:
            data = sys.stdin.buffer.read()
        return findings.capture(ws, args.kind, data), 0
    if c == "record":
        return findings.record(ws, args.kind, args.input), 0
    if c == "advance":
        return core.advance(ws, args.unit_id, args.to), 0
    if c == "review-begin":
        return reviews.review_begin(ws, args.role, args.unit_id, args.template, args.paths, args.supersedes,
                                    args.evidence_id, args.input_id, args.diff_id, args.context_paths), 0
    if c == "convergence-verdict":
        from . import convergence
        out = convergence.convergence_verdict(ws, args.diff_id, args.lock_lint, args.no_lock_manifest)
        return out, 0
    if c == "review-reply":
        return reviews.review_reply(ws, args.parent_call, args.finding_id, args.supersedes), 0
    if c == "review-correct-response":
        return reviews.review_correct_response(ws, args.call_id), 0
    if c == "review-bind":
        return reviews.review_bind(ws, args.call_id, args.thread_id), 0
    if c == "review-complete":
        return reviews.review_complete(ws, args.call_id, args.response, args.receipt, args.trace), 0
    if c == "review-timeout":
        return reviews.review_timeout(ws, args.call_id, args.reason, args.error_code), 0
    if c == "review-fail":
        return reviews.review_fail(ws, args.call_id, args.error_code, args.reason), 0
    if c == "evidence-validate":
        return findings.evidence_validate(ws, args.evidence_id, args.review_call), 0
    if c == "issue-close":
        return findings.issue_close(ws, args.issue_id, args.review_call, args.diff_id, args.baseline,
                                    args.fix_location), 0
    if c == "input-check":
        return findings.input_check(ws, args.input_id, args.review_call), 0
    if c == "diff-record":
        return findings.diff_record(ws, args.from_snap), 0
    if c == "issue-waive":
        return findings.issue_waive(ws, args.issue_id, args.user_receipt, args.disposition), 0
    if c == "evidence-record":
        return findings.evidence_record(ws, args.issue_id, args.input), 0
    if c == "evidence-run":
        return findings.evidence_run(ws, args.issue_id, args.script, args.timeout_seconds, args.numeric_mode,
                                     args.kind, args.claim, args.approved_script_sha256), 0
    if c == "snapshot":
        return diffing.snapshot(ws, args.kind), 0
    if c == "diff":
        out = safepaths.confine_diff_output(ws, args.json_out) if args.json_out else None
        d = diffing.diff(ws, args.from_snap, args.to)
        if out is not None:
            from .store import atomic_write_bytes
            atomic_write_bytes(out, dumps_human(d).encode("utf-8"))
        return d, 0
    if c == "invalidate":
        from .codec import parse_json_strict
        return diffing.invalidate(ws, parse_json_strict(Path(args.diff).read_bytes())), 0
    if c == "report-data":
        return reports.report_data(ws), 0
    if c == "report-record":
        return reports.report_record(ws, args.input), 0
    if c == "factcheck-begin":
        return reviews.review_begin(ws, "report-factcheck", None, "proof_review.txt", args.paths,
                                    args.supersedes), 0
    if c == "factcheck-record":
        return reports.factcheck_record(ws, args.call_id), 0
    if c == "finalize-result":
        out = reports.finalize_result(ws, args.unit_id, args.as_unfinished, args.allow_pending_deps)
        return out, (1 if out["verdict"] == "UNFINISHED" else 0)
    if c == "finalize-audit":
        return reports.finalize_audit(ws, args.assurance)
    if c == "export":
        if args.format != "proof-audit-v1":
            raise UsageError("only --format proof-audit-v1 is supported")
        payload, code = reports.export_proof_audit(ws, args.output, args.audit_skill)
        if args.verify:
            errs = reports.verify_contract(ws, payload["output"])
            payload["contract_errors"] = errs
            if errs:
                code = 1
        return payload, code
    if c == "validate":
        out = core.validate(ws, args.scope)
        return out, (0 if out["ok"] else 1)
    if c == "status":
        st = core.status(ws)
        return st, 0
    if c == "resume":
        return core.resume(ws)
    if c == "replay":
        out = core.replay(ws)
        return out, (0 if out["ok"] else 1)
    if c == "recover":
        out = ws.recover()
        out["ok"] = not (out["chain_errors"] or out["artifact_errors"])
        return out, (0 if out["ok"] else 1)
    if c == "repair-integrity":
        if not args.dry_run and not (args.expected_digest and args.reason):
            raise UsageError("repair-integrity is two-step: first `--dry-run` (prints the digest), then re-run with "
                             "--expected-digest HASH --reason TEXT to apply")
        if args.reviewed_diff_sha256 and not args.invalidate_all:
            raise UsageError("--reviewed-diff-sha256 is only meaningful together with --invalidate-all")
        out = ws.repair_integrity(args.reason or "dry run (no reason required)", args.expected_digest,
                                  args.dry_run, args.operator, args.invalidate_all, args.reviewed_diff_sha256)
        return out, 0
    if c == "anchor":
        if args.action == "write":
            ws.require_initialized()
            return ws.write_anchor(), 0
        if not ws.anchor:
            raise UsageError("no anchor path: pass --anchor ABS or set PROOFAUDIT_ANCHOR")
        if args.action == "read":
            entries = ws.read_anchor()
            mine = [e for e in entries if e.get("workspace") == ws._identity()]
            return {"anchor_path": str(ws.anchor), "entries_total": len(entries), "entries": mine}, 0
        out = ws.verify_anchor()
        out["ok"] = not out["errors"]
        return out, (0 if out["ok"] else 1)
    raise UsageError("unhandled subcommand %s" % c)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except Exception:  # noqa: BLE001
            pass
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if exc.code is not None else 0
    try:
        payload, code = run(args)
        lae = getattr(getattr(args, "_ws", None), "last_anchor_error", None)
        if lae:       # the commit is durable; the anchor append failed, so the head is NOT externally anchored
            payload = dict(payload, anchor_error=lae)
            sys.stderr.write("warning: the commit succeeded but anchoring failed: %s\n" % lae)
            if getattr(args, "_anchor_required", False):
                code = max(code, 1)           # an anchor-required workspace must not look healthy
        if args.cmd == "status" and not args.json:
            sys.stdout.write(_status_text(payload))
        else:
            _emit(args, payload)
        return code
    except ProofAuditError as exc:
        body = {"ok": False, "error": exc.message, "exit_code": exc.exit_code}
        body.update({k: v for k, v in exc.detail.items() if v not in (None, [], {})})
        if getattr(args, "json", False):
            sys.stdout.write(dumps_human(body))
        else:
            sys.stderr.write("error: %s\n" % exc.message)
            for k, v in body.items():
                if k not in ("ok", "error"):
                    sys.stderr.write("  %s: %s\n" % (k, json.dumps(v, ensure_ascii=False, sort_keys=True)))
        return exc.exit_code
    except Exception:  # noqa: BLE001
        sys.stderr.write(traceback.format_exc())
        return 2
