# Role, constants, reviewer protocol, Phase 1 prompts, key rules

> Merged reference file: the parts below are the former `role-and-commands.md`, `reviewer-protocol.md`, `phase-1-review-prompts.md`, `key-rules.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: role-and-commands.md -->

# Proof Checker: Rigorous Mathematical Verification & Fixing

> 🔒 **Do not wrap this skill in `/loop`, `/schedule`, or `CronCreate`.** It is
> verdict-bearing — it judges proof validity across rounds, threading the
> reviewer's memory from Phase 1 → Phase 3 via `codex-reply` so the reviewer can
> check whether a fix actually closed the gap it flagged. An external timer
> re-enters from the top each tick, starting a fresh thread and losing that
> memory. Schedule the *external wait that precedes it*, not the verdict. See
> [`shared-references/external-cadence.md`](../../shared-references/external-cadence.md).

Systematically verify a mathematical proof via independent cross-model adversarial review and record
the findings, with proof-obligation accounting, in the shared `proofaudit` workspace.

**Role.** This skill is a **read-only deep-review worker**. It has no Write/Edit tool, never edits the
paper, never applies a fix, and does not own a final verdict or the final report: `/proofcheck` is the
orchestrator and report owner. It can be used standalone: if no workspace exists it creates one
(`init`, `index`, `freeze` through the CLI) and writes into that same workspace, so a later
`/proofcheck` run continues from it instead of duplicating it. Fixes are designed by `/proof-repair`.
By agreement, authority files are written only by the CLI (an **agreed single entry point, not an
OS-enforced boundary**: `Bash(*)` is allowed, and a direct edit is detected afterwards by the hash chain,
not prevented). The audit is cooperative and honest-executor (no broker, no provider signature, traces are
`SELF_ATTESTED_TRACE_BOUND`), so a submission `PASS` is not tamper-resistant. Your structured output goes to
`audit/inbox/` through `capture --stdin` and is entered with `record`.

**Commands.** `SKILLS_DIR = C:\Users\yguo12\.claude\skills`. In prose `proofaudit <sub>` means
`uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" <sub>`;
use the full line in code blocks, absolute `--workspace` paths, never bare `python` (Store stub) and
never SKILL-relative script paths. Specifications: `../../stat-shared-references/proof-audit-schema.md`
(vocabulary and objects), `proof-audit-protocol.md` (roles, state, repair flow),
`proof-review-protocol.md` (every Codex call: fixed `gpt-6.3-astra` + `medium`, fresh threads, path-only
prompts, failure handling). Those win over any wording below.

---

<!-- PART: reviewer-protocol.md -->

## Context: $ARGUMENTS

## Constants

- MAX_REVIEW_ROUNDS = 3 (per finding; the same cap in every proof skill; also counts blind re-reviews)
- REVIEWER_MODEL = `gpt-6.3-astra`, reasoning `medium`, fixed for every proof review (no `high`, `xhigh`, or `ultra` proof review). There is no model or effort fallback in the proof pipeline: if the pinned pair is unavailable the call is recorded with `error_code REVIEW_UNAVAILABLE` and blocks the gate. The model and effort of a call come only from a provider receipt (`review-complete --receipt`), never from what the executor declares. Manual backend uses a **non-Claude** model at `medium` (the executor is Claude, so a Claude reviewer voids the cross-model invariant).
- REVIEWER_BACKEND = `codex` by default; `— reviewer: manual` selects Manual Review MCP (if unavailable, stop and print the install command; do not fall back to Codex). There is no other backend and no "difficulty" level: `oracle-pro` and `nightmare` are not wired into the routing and are not accepted.
- Artifacts (logical names; paths come from `artifact-paths.json`): the shared workspace's `issues`, `local_check`, `evidence`, `codex_discussion`; `PROOF_SKELETON` is a generated view of the obligation records; `PROOF_AUDIT.json` is **exported by `proofaudit export`**, never hand-written; the Markdown audit log is a **dated per-run view** (`PROOF_AUDIT_<audit-id>.md`), not a cumulative file, and a previous run's log is archived and never given to a reviewer. State is CLI-managed (`RESULTS.json` + `events.jsonl`); `PROOF_CHECK_STATE.json` is retired.
- **RENDER_HTML = true** - When `true` (default), render the **final report view** to HTML at workflow end via `/render-html`. Non-blocking: if it fails the audit still counts as complete. Set `false` to skip, or pass `— render html: false`.

## Reviewer Calling Convention

Every call follows `../../stat-shared-references/proof-review-protocol.md`:

1. `proofaudit review-begin` renders the path-only prompt from a fixed template and writes the call as
   `PENDING` (thread id null).
2. `mcp__codex__codex` with `model: gpt-6.3-astra`, `config: {"model_reasoning_effort": "medium"}`, prompt =
   the generated `prompt.txt` verbatim. (Manual backend: `mcp__manual_review__review`, same prompt, a
   non-Claude model at `medium`; replies via `mcp__manual_review__review_reply`.)
3. First action on return: `proofaudit review-bind` with the thread id; then `review-complete`.
   Timeout, quota, lost thread id, and malformed output are handled by the call-state rules in the
   protocol (state `TIMEOUT` or `ERROR` with a typed `error_code`: `QUOTA_WAIT`, `ORPHANED_PENDING`,
   `MALFORMED_RESPONSE`, `REVIEW_UNAVAILABLE`, `NOT_RUN`, `CONFIG_MISMATCH`, `RECEIPT_INVALID`,
   `INPUT_CHANGED`, `PROMPT_TAMPERED`, `UNKNOWN`): they block the verdict, they never downgrade the model or
   effort, and they are never silently retried. A malformed response is corrected with
   `review-correct-response` (max 2 corrections), else a fresh-thread retry. Review roles are
   `statement-gate`, `unit-review`, `report-factcheck`, `convergence`, `evidence-review` (validates a
   counterexample witness, `evidence-validate`) and `input-review` (validates a used input, `input-check`).
4. A fresh thread starts every independent unit/cluster review. `codex-reply` is only for a
   clarification or re-check of the reviewer's **own** finding and carries updated artifact **paths**
   and the reviewer's finding IDs, never an executor summary of what changed.

### Acceptance Gate (mechanical; decided by the CLI, not by this skill)

A unit/cluster passes when `finalize-result` derives `AUDIT_PASS` (displayed `AUDIT_PASS (non-formal)`):
1. no open `CONFIRMED` issue at S0 or S1 for the unit (open S2/S3 counts are reported, not hidden; the
   issue state machine distinguishes open, fixed-pending-reaudit, closed, waived);
2. every theorem/lemma has explicit hypotheses (registry IDs), a proof with every interchange justified,
   and every application discharging its hypotheses against the ledger;
3. every big-O/Theta/o statement has a declared parameter dependence and uniformity scope;
4. the counterexample pass was executed for every key lemma (candidates logged even if none found) and
   for every INVALID/S0 candidate;
5. every load-bearing input is `INDEPENDENTLY_CHECKED` (otherwise the verdict is
   `AUDIT_PASS_CONDITIONAL`, exported as `WARN`), and no review call is `PENDING`/`TIMEOUT`.

---

<!-- PART: phase-1-review-prompts.md -->

### Phase 1: Independent First Review (reviewer backend, `medium`)

One call per complex result, or one call per cluster of 2-3 simple results on one dependency edge;
shard a long paper by result/cluster so each call stays well under the 1800-second idle abort. **Never
paste the proof**: the prompt lists absolute paths (frozen statement object, source file(s), the unit's
check record if any, inputs table, dependency graph, assumptions registry) and the output schema path. The
reviewer reads them itself. The prompt is rendered by `proofaudit review-begin`; do not add Claude's
findings, severities, or a previous verdict to it, and do not summarize the proof.

The fixed template body (checklist and output schema; not executor narrative) is:

```
    You are performing a rigorous mathematical proof review. For EVERY theorem,
    lemma, and proposition in the listed files, check ALL of the following:

    ## MANDATORY CHECKS

    A. DEFINITIONS: List any symbol whose meaning is ambiguous or changes.
    B. HYPOTHESIS DISCHARGE: For each lemma/theorem APPLICATION (not statement),
       list each hypothesis and whether it was verified, with location.
    C. INEQUALITY AUDIT: For each inequality chain, verify direction, missing
       absolute values, missing conditions (convexity, PSD, integrability).
    D. INTERCHANGE AUDIT: Flag every limit/derivative/expectation/integral
       interchange. State which theorem justifies it (DCT/MCT/Fubini/Leibniz)
       and which conditions are verified/missing.
    E. PROBABILITY MODE: Track whether claims are a.s./in prob./in expectation/
       w.h.p. Ensure transitions are justified.
    F. UNIFORMITY & CONSTANTS: For every O(·), o(·), Θ(·), ≲, state whether
       it is uniform over all parameters. List hidden parameter dependence.
    G. EDGE/DEGENERATE CASES: Attempt to break each key lemma with a 1D,
       low-rank, or extreme-parameter construction.
    H. DEPENDENCY CONSISTENCY: Detect cycles or forward references to unproven
       results.
    I. EXTERNAL INPUTS: For every imported result or unstated fact the proof
       consumes, give the exact clause used and whether its hypotheses hold.

    ## OUTPUT FORMAT (per issue; JSON per the schema file)
    - local_id: F1, F2, ... (the CLI allocates the real issue id)
    - axis_a: INVALID / UNJUSTIFIED / UNDERSTATED / OVERSTATED / UNCLEAR
    - axis_b: GLOBAL / LOCAL / COSMETIC
    - category: [from the taxonomy in the schema file]
    - location: section/equation/line
    - statement: what the proof claims
    - why_invalid: why this is wrong or unjustified
    - failure_certificate: counterexample (exact) / failing step (premise,
      claimed conclusion, invalid rule) / unmet hypothesis / cycle path /
      statement diff / NONE (then the issue is only a candidate)
    - counterexample: YES (describe) / NO / CANDIDATE (describe attempt)
    - affects: which downstream results break if this is wrong
    - minimal_fix: how to fix it (a suggestion; nobody applies it in this pass)
    Do not assign S0-S3; severity is computed from the axes.
```

Record the result with `review-bind` / `review-complete`, then enter each issue through `capture` ->
`record`. The CLI allocates IDs and computes severity; an issue lacking a certificate stays a
candidate. A second, differently-sharded read of an S0 candidate (fresh thread) is the independent
confirmation required before it is `CONFIRMED` when no exact certificate exists.

---

<!-- PART: key-rules.md -->

## Key Rules

### Mathematical rigor
- **Never accept a proof step on faith**. "Clearly" / "it follows" / "by standard arguments" are red flags — each must spawn a micro-claim.
- **Hypothesis discharge**: Every time a lemma is APPLIED, verify EACH of its hypotheses at that point. Use the side-condition checklists above.
- **Interchange discipline**: Every swap of limit/expectation/derivative/integral must cite a theorem (DCT/MCT/Fubini/Leibniz) and verify its conditions with explicit dominating function or integrability proof.
- **Uniformity discipline**: Every O(·)/Θ(·) must declare what parameters it is uniform over. "O(1)" that secretly depends on d,n,K is a CONSTANT_DEPENDENCE_HIDDEN issue.
- **Quantifier discipline**: Check ∀/∃ order. "For sufficiently small κ" must specify: does κ₀ depend on K? On π? On d?
- **Counterexample-first**: Before trying to fix a gap, first try to break it.
- **WLOG prohibition**: Every "without loss of generality" must have an explicit micro-claim proving the reduction. No free WLOGs.
- **No silent assumption strengthening**: any suggestion that adds conditions is flagged as an L4 candidate; it never edits the statement.

### Cross-model protocol
- **Executor extracts and records, reviewer critiques independently**: Claude reads the proof, builds ledgers, and records findings; the external reviewer provides adversarial review from the same frozen artifacts. Nobody in this skill implements fixes.
- **Reviewer reasoning is fixed at `medium`** (model `gpt-6.3-astra`) for every proof review; no other effort, and the model is never changed: an unavailable pair is `REVIEW_UNAVAILABLE` (see `proof-review-protocol.md` section 1). Model and effort are recorded from the provider receipt only.
- **Pass paths, not summaries**: the reviewer reads the actual artifacts; do not paste or paraphrase the proof, and do not tell the reviewer what you found.
- **Threads**: a fresh thread for every independent unit/cluster; `codex-reply` (or `review_reply`) only to re-check the reviewer's own finding, carrying updated artifact paths and finding IDs, never fix summaries. Across separate top-level invocations always start a fresh thread (see "Thread independence" below).

### Suggestion quality
- **Minimal suggestions**: suggest exactly what is broken, nothing more; mark which ladder branch looks relevant but do not choose it.
- **Full derivation in the suggestion** (for `--deep-fix`): complete mathematical argument, not a claim.
- **Explicit scope flags**: a suggestion that adds conditions or weakens the claim is labeled as such (ADD_DERIVATION / STRENGTHEN_ASSUMPTION / WEAKEN_CLAIM / ADD_REFERENCE) so `/proof-repair` routes it through L4/L5 with the required change log; this skill never writes the change into a statement.

### Scope honesty
- **Don't overclaim**: If a fix makes a result conditional, say so.
- **Separate "proven" from "assumed"**: The audit report has an explicit section for this.
- **Log open problems**: Issues requiring future work are listed, not hidden.

### Opt-in flag discipline
- **Deep-fix is opt-in only**: never auto-enable; never block on `deep_fix_plans` content; existing callers must observe identical reviewer output and identical JSON schema if they do not pass `--deep-fix`.
- **Reviewer prompt augmentation is additive**: the deep-fix block is appended to the Phase 1 prompt, not substituted for any part of it. The original mandatory checklist (A-H) and original per-issue OUTPUT FORMAT remain in place verbatim.
- **Restatement check is opt-in only**: Phase 3.6 runs only when `--restatement-check` is set; existing callers must observe identical reviewer output and identical JSON schema if they do not pass the flag.
- **No Phase reordering**: enabling Phase 3.6 inserts it strictly between 3.5 and 3.9; it does not skip any other phase or change their semantics.
- **No verdict crosstalk**: neither deep-fix output nor `restatement_drift` ever alters top-level `verdict` or `reason_code`. A paper with non-empty drift or with deep-fix plans may still pass; a paper with FAIL verdict stays FAIL whether or not either flag was set.
