---
artifact: shared_reference
scope: proof_review_protocol
source_files: []
theorem_ids: []
assumption_ids: []
issue_ids: []
commit: pending
generated: 2026-10-29T00:00:00Z
generator: proofaudit v2 Codex call specification (single source for every proof-pipeline Codex call)
---

# Proof Review Protocol (Codex calls for the proof pipeline)

The single specification for every Codex call made by `proofcheck`, `proof-checker`, `proof-repair`
and the proof stages of other skills. `codex-protocol.md` keeps the dialogue discipline
(ACCEPT / PUSH BACK / REQUEST CLARIFICATION) and points here for parameters, prompts, and failure
handling. Vocabulary and object shapes: `proof-audit-schema.md` (section 10 for call states and error codes).
Commands below use the `proofaudit` abbreviation defined there (section 0).

## 1. Fixed parameters (no per-skill choice)

```text
mcp__codex__codex:
  model: gpt-6.3-astra
  config: {"model_reasoning_effort": "medium"}
  prompt: <the exact contents of audit/state/reviews/<call-id>/prompt.txt>
```

- Always pin both fields in the first call of a thread; never rely on `~/.codex/config.toml`.
- Every fresh proof-pipeline thread is `medium`. There is no `high`, `xhigh`, or `ultra` proof review:
  every fresh Codex thread in every skill runs the one pinned tier ("Retired pins" below covers calls
  begun earlier), so content classes (theorem, rate, quantifier,
  assumption, dependency edge, convergence verdict) get no separate escalation; the prompt names the
  failure classes to check (`reviewer-routing.md` lists `/proof-checker` as `medium`).
- **No model fallback.** A fresh thread uses `gpt-6.3-astra` at `medium`, nothing else (round 2 policy). If the
  model or `medium` is unavailable, or any error names the model as unknown, the call ends with
  `error_code REVIEW_UNAVAILABLE` and the gate stays blocked; the executor does not try another model
  or a lower effort. Timeout, rate limit, quota, transport, server, sandbox, context-length and parse
  errors likewise never trigger a model or effort change and never an automatic retry.
- **Model and reasoning come only from a provider receipt**, never from what the executor declares and
  never from a CLI default: `review-complete --receipt ABS` carries
  `{provider, tool_call_id, thread_id, model, reasoning, prompt_sha256, response_sha256,
  provider_trace_sha256?}` (required; `--trace ABS` supplies the trace file). A receipt whose model or reasoning
  differs from the pair its call was begun under gives `error_code CONFIG_MISMATCH`; a call without a
  verifiable receipt is provisional (`DECLARED`) and can never support a submission-assurance
  `AUDIT_PASS`.
- **Retired pins.** Every fresh thread begins at the pinned pair. A call begun under a retired pin that
  `enums.json` still accepts (`review_legacy_accepted_*`, for example `gpt-6.3-astra` at `xhigh`) stays
  valid, may complete, and its replies and corrections continue its thread under that same pin. Any
  other recorded pin cannot be accepted.
- **Upgrading with calls in flight.** A call is bound to the template bytes it was begun with, so a call
  still `PENDING` when an install changes its template cannot complete (`PROMPT_TAMPERED`,
  `template_changed_since_begin`). Finish the pending calls before installing, or afterwards fail each
  (`review-fail --call-id <id> --error-code NOT_RUN`) and reissue it with `review-begin --supersedes
  <id>`. A pending statement-gate call may be superseded directly; a pending unit review must be failed
  first.
- **Trust model.** There is no broker and no provider signature: the receipt and the trace file are produced
  by the executor. A trace that names the thread id, the tool call id and the prompt and response sha256 of
  the call makes the call `SELF_ATTESTED_TRACE_BOUND`; that is consistency evidence in a cooperative,
  honest-executor audit, not proof of origin. A submission-assurance `PASS` is not tamper-resistant and the
  report must not say so (`proof-audit-schema.md` section 1).
- Replies (`mcp__codex__codex-reply`) inherit the session's pair; pass only `threadId` and `prompt`.
- Backends: Codex MCP is the default. A manual-review backend is allowed only if it is a non-Claude
  model at `medium`, and the prompt must be byte-identical. There is no other reviewer backend for the
  proof pipeline (no oracle tier, no "difficulty" levels).
- When `medium` is unavailable the call ends `ERROR` with `error_code REVIEW_UNAVAILABLE`; that blocks
  every submission-assurance gate. A manual-review backend also needs a receipt naming backend, model
  and effort.

## 2. Prompts: path-only, script-rendered

The prompt is rendered by `proofaudit review-begin --workspace ABS --role ROLE --unit-id ID
--template TEMPLATE --paths ...` from a fixed template; the executor does not write or edit it. The
only template variables are absolute file paths, the role, an objective keyword, the output-schema
path, and structural metadata (for example "result U-0007 of 12"). A prompt hash that differs from the
rendering, or an `input_paths` hash that differs from the active freeze, rejects the call.

A reviewer reads, from paths: the frozen statement object, the source file(s), the unit's check
record, the inputs table, the dependency graph, the assumptions registry, and the output schema.

The prompt must never contain: a prior reviewer's or Claude's finding, severity or verdict;
"Another reviewer ...", "Claude claims/found ...", "we found", "our finding", "previous review",
"likely issue", "I think"; any executor narrative of what was changed or fixed; any pasted proof body.
The CLI lints these phrases, but the phrase blacklist is only a secondary defence: independence rests on the
fixed template, the mandatory paths and the receipt. A call starts with `prompt_independence = DECLARED`;
`review-complete` sets `VERIFIED` only when the stored `prompt.txt` is byte-identical to the fixed template
re-rendered over the mandatory paths (and passes the lint). A prompt that differs ends the call as `ERROR` +
`PROMPT_TAMPERED`. Submission gates need `VERIFIED`; nothing outside the stored prompt and the template plays a part.
`VERIFIED` additionally means the template itself is listed in the release-approved template manifest: `review-begin` and the contract lint compare
each template's sha256 with that manifest (`approved_template_sha256`, covering `proof_review.txt`, `proof_reply.txt`,
`proof_correction.txt` and the input-review template); a swapped template that still matches the hash recorded in its own call does not verify,
and changing a template requires the release step `templates --update-manifest --expect-bundle-sha256 HASH` (refused while `PROOFAUDIT_AUDIT_ACTIVE=1`; a cooperative guard, not human-only enforcement).

Roles accepted by `review-begin`: `statement-gate`, `unit-review`, `report-factcheck`, `convergence`,
`evidence-review` and `input-review` (the CLI owns the template files; `evidence-review` takes
`--evidence-id`, `input-review` takes `--input-id`, objective `INPUT_VALIDATION`). Conceptual uses: statement fidelity gate; unit deep
review; adversarial counterexample pass; repair stress test and blind re-review after a repair (both
`unit-review` over the repair/updated paths until dedicated roles exist); post-repair convergence;
report fact-check; benchmark scoring.

## 3. Thread rules

Fresh thread (`mcp__codex__codex`) for: the first review of each result or cluster; the first stress
test of each repair; every post-repair convergence review; every report fact-check; the blind
re-review. Never reuse a `threadId` across fresh calls.

`mcp__codex__codex-reply` only for a clarification or re-check of the **reviewer's own finding** on
the same thread; the reply carries the updated artifact **paths** and the reviewer's finding IDs,
never an executor "fix summary". A reply call is recorded with `review-reply --parent-call RV-...
--finding-id RV-...#N` (`review-begin` itself never reuses a thread). The reply response must state
`resolution_of_finding` (`STILL_HOLDS`, `WITHDRAWN` or `NARROWED`); a new finding in a reply enters the
disposition universe like any other. A `RETURNED` call is never superseded (`--supersedes` accepts only
`PENDING`, `TIMEOUT` or `ERROR` calls): its findings stay in force, and a changed mind is a fresh re-review.

Verdict and findings. `ACCEPT` means nothing remains at `INVALID`, `UNJUSTIFIED`, `UNDERSTATED`, `OVERSTATED` or
`UNCLEAR`; it may carry findings of axis `COSMETIC` only (wording, typesetting, notation taste), and a response that
lists any other axis under `ACCEPT` is `MALFORMED_RESPONSE`. A cosmetic remark does not block the closing review of a
repaired issue, but it is still a finding of a unit review and needs its disposition before the unit finalizes. Only
unit reviews and statement-gate replies are in that disposition universe. The findings of a call tied to no unit
(`convergence`, `report-factcheck`) are outside the finalize gate; `record --kind issue` accepts them in `finding_refs`
for an issue of any unit, while a call tied to a unit can be cited only by an issue of that unit. Convergence findings
still need that disposition: `convergence-verdict` refuses `CONVERGED` until every one is cited.

Cluster: one complex result per call, or at most 2-3 simple results on one dependency edge. Long
papers are sharded by result or cluster so one call finishes well inside the 1800-second MCP idle
abort (target about 20 minutes). Never paste a whole proof; pass paths.

## 4. Call lifecycle and failure handling

1. Before the MCP call: `review-begin` writes the call as `PENDING` with `thread_id = null`
   (a thread id cannot exist before the call returns).
2. The first action after the MCP returns is `proofaudit review-bind --call-id ID --thread-id T`;
   only then parse the content. For a reply the thread id is already known and recorded up front.
3. `review-complete --call-id ID --response ABS --receipt ABS [--trace ABS]` stores response, hash, and
   parsed verdict; model and effort are taken from the receipt only (section 1).
4. On any failure the call is never silently dropped. A call has one of four coarse states
   (`PENDING`, `RETURNED`, `TIMEOUT`, `ERROR`) plus a typed `error_code`; no other call state exists.
   The failure is recorded with `review-fail --call-id ID --error-code CODE` (or `review-timeout` for a
   plain timeout):

| Event | State + `error_code` | Behavior |
|---|---|---|
| 1800 s idle abort or tool timeout | `TIMEOUT` (`review-timeout`) | partial text is not a verdict; no model or effort change; no automatic retry; gate stays blocked; `resume` returns this call |
| usage limit / quota | `ERROR` + `QUOTA_WAIT` | stop the skill (exit code 5 semantics); never sleep inside MCP; re-invoke later with `--resume` |
| `threadId` lost (crash after the MCP returned, before bind) | `ERROR` + `ORPHANED_PENDING` | inspect the trace; if the thread cannot be confirmed, an explicit user-approved `--supersedes RV-...` on `review-begin` creates a new call; never reuse a guessed id |
| response not parseable against the output schema | `ERROR` + `MALFORMED_RESPONSE` | `review-correct-response --call-id RV-...` (atomic, same thread, template `proof_correction.txt`; at most 2 corrections per chain), then a fresh-thread retry with `review-begin --supersedes RV-...`; otherwise the call stays blocked |
| tool/transport error before any thread | `ERROR` + the matching typed code (`REVIEW_UNAVAILABLE`, `UNKNOWN`, ...) | no verdict; user decides retry |
| receipt or trace inconsistent with the call | `ERROR` + `RECEIPT_INVALID` | never accepted |
| prompt differs from the fixed rendering | `ERROR` + `PROMPT_TAMPERED` | never accepted |
| input files changed during the review | `ERROR` + `INPUT_CHANGED` | start a fresh review |
| `medium` or model unavailable (no fallback) | `ERROR` + `REVIEW_UNAVAILABLE` | blocks submission gate |
| receipt shows another model or effort | `ERROR` + `CONFIG_MISMATCH` | never accepted |
| mandatory review explicitly waived (draft only) | `ERROR` + `NOT_RUN` | legal only under `assurance = draft` |

All blocking states and codes block the gate (`review_blocking_states` in `enums.json`). After any
exception the user chooses: inspect the trace, explicitly retry (supersedes the old
call), shrink the shard, or mark the result `UNFINISHED`. A `TIMEOUT` / `PENDING` / `ERROR`
call blocks `finalize-result`, `finalize-audit`, the patch-ready gate, and a
`CONVERGED` verdict. Resume rule: on re-entry `proofaudit resume` returns the first non-terminal
phase; a call that is `RETURNED` but not `accepted` is re-reviewed, never assumed done.

`NOT_RUN` (an `error_code`; for example the repair stress test of an S0/S1 repair) is legal only as an explicit user
waiver recorded in the run state under `assurance = draft`; the final report prints it, and under
submission assurance a `NOT_RUN` mandatory review is a failed gate. "If Codex is available" is not an
exemption.

## 5. Coverage (deterministic, no random sampling)

- Statement gate: every numbered result.
- Deep review: 100% of the main chain (all units on the critical path of every `main_result_id`);
  for the remainder, clusters covering every remaining unit at least once under submission assurance;
  under `assurance = draft`, S0/S1 candidates plus every unit with a conditional or unfinished
  verdict. The coverage rule used is written into the run state and printed in the report; there is no
  "20-30% sample".
- A result that no Codex pass covered is reported `claude_only` and cannot be `AUDIT_PASS` at
  submission assurance.

## 6. Independent first, reconciliation second

Phase 1 (independent): Claude's check and Codex's review are produced from the same frozen artifacts
without seeing each other. Codex never receives Claude's finding, verdict, or "Verified" mark.

Phase 2 (reconciliation): only now are the two outputs compared. For each Codex finding Claude
records one of `ACCEPT`, `PUSH BACK`, `REQUEST CLARIFICATION` with reasons (the same markers in
`codex-protocol.md` and `stat-codex-dialogue.md`); push back and clarification go through
`mcp__codex__codex-reply` on that review's thread, carrying only artifact paths and finding IDs plus
the counter-argument text the executor authored for **that** finding. A finding Claude produced and
Codex missed is re-examined by Claude and, when it is S0/S1, sent to a fresh independent review of
that unit; Codex's silence is not confirmation.

| Outcome | Record |
|---|---|
| both find the issue | `confidence = HIGH`, source `claude+codex` |
| Claude only | re-examine, then independent confirmation or `DISMISSED`/downgrade |
| Codex only | add as CANDIDATE with source `codex`; certificate rule applies |
| both find none | `Verified (cross-confirmed)` allowed only for a unit covered by a Codex pass |

Rounds: at most 3 per finding (`MAX_REVIEW_ROUNDS = 3`, the same cap in every skill; "5-round" and
"2-4 rounds" wordings are obsolete). Beyond the cap the point is `UNFINISHED`/escalated to the user
with both positions; neither model wins by default. The discussion is rendered to
`codex_discussion` (logical key of `artifact-paths.json`) from call records; do not hand-write it.

## 7. Specific reviews

- **Repair stress test** (`proof-repair`): fresh `medium` thread per independent repair (cluster rule
  above); anti-anchor opening is part of the template; the reviewer must name a falsification
  attempt and its outcome; verdict `PASS | FIXABLE | FAIL`; FIXABLE/FAIL iterate by reply on the same
  thread. Verdicts, thread ids, and call states are rows in the stress-test table. An S0/S1 repair
  with no `accepted` stress test is not patch-ready.
- **Blind re-review after a repair**: fresh thread; input paths are the **updated** statement object,
  the assumptions registry, the dependency set (consumers and predecessors), and the updated proof
  or package, plus the original issue's location path but **not** its description or any critique.
  It covers every semantic change in the diff (statement, assumption, rate, quantifier, probability
  level), not a hand-picked section, and counts against `MAX_REVIEW_ROUNDS`.
- **Convergence review** (`proofcheck --post-repair`): fresh `medium` thread over the diff ledger,
  closure matrix, updated statements, and re-audited units; the executor's own conclusion is not an
  input.
- **Report fact-check**: fresh read-only thread over the candidate report, `REPORT_DATA.json`,
  statements, issues, inputs, evidence; no coordinator notes; bound to the candidate's sha256; shard
  by section plus one global coverage call.
- **Statement gate**: fresh thread, statement object plus source span only.

## 8. What Claude may do alone

Claude (the executor) performs structural extraction, per-unit checking, ledger building, and
reconstruction, but does not issue a pass verdict for a gate classified as correctness-bearing
(statement fidelity, deep review of S0/S1 candidates, repair stress test, convergence). Self-verifying
that a ledger is complete is allowed; self-verifying that a proof is correct is not.
