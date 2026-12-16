# Submission artifact: `PROOF_AUDIT.json` as the real exporter writes it

> Rewritten in round 4 to match `stat-shared-references\scripts\proofaudit\reports.py` (`export_proof_audit`, `verify_contract`) and `proof-audit-schema.md` section 4. The superseded pre-2.0 description is archived verbatim in `legacy-submission-schema.md`.

## Rules

- `PROOF_AUDIT.json` is written only by `proofaudit export --format proof-audit-v1` (never hand-written). Default output is the workspace root; `--output` must stay inside the workspace. `--audit-skill` defaults to `proof-checker`; `--verify` checks the written file field by field.
- It is written even when the paper has no theorem-like result (verdict `NOT_APPLICABLE`, reason `no_theorem_like_results`); a silent skip is forbidden. `paper-writing` Phase 6 and the verifier rely on the file existing.
- Export needs a matching `FINAL_MANIFEST.json` (from a successful `finalize-audit`). A `draft` run exporting before that gets at most `WARN` / `not_finalized` and `acceptance_status: provisional`; a `submission` run refuses (gate error, exit code 1). Only `export` events may follow `finalize-audit`.
- Exit code: 0 for `PASS`, `WARN`, `NOT_APPLICABLE`; 1 for `FAIL`, `ERROR`, `BLOCKED`.
- `severity` in `details.issues` is the S-level (`S0`..`S3`) computed by the CLI; `legacy_severity` is its compatibility label (`FATAL`/`CRITICAL`/`MAJOR`/`MINOR`). The verdict mapping is mechanical, there is no reviewer-discretion band, and conditional results are `WARN`, never `PASS`.
- `formal_verification` is always `false`; the label is `non-formal`. `trust_model` states the cooperative, self-attested-trace model (and, for a run initialised with `--accept-no-anchor`, that no external anchor exists).
- `deep_fix_plans` and `restatement_drift` are not emitted by the exporter. Deep-fix suggestions and restatement checks live in the review/report records only; a consumer must treat their absence as the default.

## Example (key set = exporter output; values are placeholders)

```json
{
  "audit_skill": "proof-checker",
  "verdict": "PASS | WARN | FAIL | NOT_APPLICABLE | BLOCKED | ERROR",
  "reason_code": "all_audit_pass | conditional_inputs | open_s2_s3 | open_s0_s1 | unfinished_results | review_pending | review_timeout_or_error | no_theorem_like_results | not_finalized | not_frozen",
  "summary": "One-line summary with counts; non-formal audit.",
  "audited_input_hashes": {
    "main.tex": "sha256:<hex>",
    "audit/state/ISSUES.json": "sha256:<hex>"
  },
  "trace_path": "audit/state/reviews/",
  "thread_id": "<thread id of the cited review, or null>",
  "executor_model": "<recorded at init or null>",
  "executor_family": "anthropic",
  "reviewer_model": "gpt-6.3-astra",
  "reviewer_family": "openai",
  "review_independence": "cross-family | same-family | deterministic",
  "acceptance_status": "accepted | provisional",
  "reviewer_reasoning": "medium",
  "generated_at": "<UTC ISO-8601>",
  "details": {
    "formal_verification": false,
    "label": "non-formal",
    "engine": "proofaudit-2.0",
    "assurance": "draft | submission",
    "counts": {"total": 0, "finalized": 0, "audit_pass": 0, "conditional": 0, "issue_recorded": 0, "unfinished": 0, "pending": 0},
    "results": [
      {"unit_id": "U-0001", "label": "thm:main", "kind": "theorem", "state": "FINALIZED",
       "verdict": "AUDIT_PASS", "display": "AUDIT_PASS (non-formal)"}
    ],
    "issues": [
      {"issue_id": "I-0001", "unit_id": "U-0001", "severity": "S2", "legacy_severity": "MAJOR",
       "category": "QUANTIFIER_ORDER", "state": "CONFIRMED", "summary": "..."}
    ],
    "conditional_results": [],
    "warn_reason": null,
    "blocking_items": [],
    "event_head": 0,
    "finalized": true,
    "not_finalized_reasons": [],
    "anchor_waived": false,
    "trust_model": "cooperative: review traces are self-attested (SELF_ATTESTED_TRACE_BOUND)",
    "source_set_sha256": "<hex or null>",
    "reviewer_pins": ["gpt-6.3-astra/medium"]
  }
}
```

`counts` is `compute_summary` output. `thread_id`, `reviewer_model` and `reviewer_reasoning` come from the cited review (the last accepted unit-review call, else the last accepted call); `details.reviewer_pins` lists every `model/reasoning` pin of the accepted reviews, so an audit that spans a pin change shows more than one. The exact key set of this example is machine-checked against the exporter by the contract lint (`export_example_keys`): if you change one side, change the other.

## `audited_input_hashes`

Hashes (`sha256:<hex>`) of the frozen source set plus `ISSUES`, `INPUTS` and `REVIEW_CALLS` (RESULTS is excluded because export itself advances the event head). Keys of in-workspace files are workspace-relative (no `paper/` prefix, which would false-fail as STALE); files outside the workspace use absolute POSIX paths. The verifier rehashes these entries; any mismatch is `STALE`.

## Verdict decision table (applied by the exporter)

| Input state | Verdict | `reason_code` |
|---|---|---|
| No theorem-like results | `NOT_APPLICABLE` | `no_theorem_like_results` |
| Not frozen / source unreadable | `BLOCKED` | `not_frozen` / `unfinished_results` |
| A review call `PENDING` or an auditable result not finalized | `BLOCKED` | `review_pending` / `unfinished_results` |
| Any review call `TIMEOUT` or `ERROR` | `ERROR` | `review_timeout_or_error` |
| Any open S0/S1 issue or an `ISSUE_RECORDED` result | `FAIL` | `open_s0_s1` |
| Any `AUDIT_PASS_CONDITIONAL` result | `WARN` | `conditional_inputs` |
| Only S2/S3 issues open | `WARN` | `open_s2_s3` |
| Every result `AUDIT_PASS`, no open issue | `PASS` | `all_audit_pass` |
| Draft run exported before a matching `finalize-audit` | `WARN` (never `PASS`) | `not_finalized` |

## Thread independence

Every top-level `/proof-checker` invocation starts fresh reviewer threads (`mcp__codex__codex`; manual backend: `mcp__manual_review__review`). Never reuse a saved `threadId` across invocations. Within one invocation the reply tool is allowed only to re-check the reviewer's own finding with updated artifact paths. The blind re-review after a repair always starts a fresh thread and never receives the original critique or any executor account of the fix.

Do not accept prior audit outputs (`PAPER_CLAIM_AUDIT`, `CITATION_AUDIT`, `EXPERIMENT_LOG`, an earlier run's `PROOF_AUDIT_*.md`) as input across separate invocations: cross-run freshness is what preserves reviewer independence (`shared-references/reviewer-independence.md`).

This skill never blocks by itself; `paper-writing` Phase 6 and the verifier decide whether the verdict blocks, by `assurance` level.
