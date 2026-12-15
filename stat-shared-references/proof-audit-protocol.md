---
artifact: shared_reference
scope: proof_audit_protocol
source_files: []
theorem_ids: []
assumption_ids: []
issue_ids: []
commit: pending
generated: 2026-10-29T00:00:00Z
generator: proofaudit v2 workflow protocol (orchestration, roles, state, repair flow)
---

# Proof Audit Protocol (workflow, roles, state, repair flow)

How the four proof skills cooperate on one workspace. Vocabulary and object shapes:
`proof-audit-schema.md`. Codex calls: `proof-review-protocol.md`. Command convention: the
`proofaudit` abbreviation of schema section 0 (always `uv run python` with an absolute script path).

## 1. Roles and write boundary

"Written only via the CLI" below is an **agreed single entry point, not an OS-enforced boundary**: the
skills' tool permissions still allow `Bash`, `Write` or `Edit` in places, and a direct edit is detected
afterwards by the event hash chain (accidental or naive edits only), not prevented. A technically
enforced boundary needs restricted permissions or a broker, which is the user's decision and is open.

**Trust model.** The audit is cooperative and assumes an honest executor: there is no broker and no provider
signature, review receipts and traces are produced by the executor (`SELF_ATTESTED_TRACE_BOUND`), and
`Bash(*)`/`Write`/`Edit` remain. A submission-assurance `PASS` is therefore not tamper-resistant and no report,
skill or message may describe it as such. The machinery detects accidental or naive edits: every mutating
command first verifies the event chain and the recorded hash of every authority file (exit 3 on a mismatch;
only a human runs `recover` or the two-step `repair-integrity`), crash journals are validated strictly and
quarantined if they are not exactly what the CLI would have written, and `init --assurance submission` needs
`--anchor ABS` (outside the workspace) or an explicit `--accept-no-anchor` (`anchor_waived`, with the
`trust_model` text "no external anchor; detects accidental/naive edits only" in `FINAL_MANIFEST.json` and
`PROOF_AUDIT.json`). `assurance` defaults to `draft` in the CLI; `submission` is always an explicit choice.
Details: `proof-audit-schema.md` sections 1 and 11.

**Assurance, impact and integrity gates (round 4).** Names below are the agreed CLI surface; the contract lint
reports any that the parser does not yet accept.
- *Assurance only goes up through one door.* `finalize-audit --assurance` may check against a stricter level but may
  never exceed `run.assurance`. A draft workspace becomes a submission one only with
  `set-assurance --to submission (--anchor ABS | --accept-no-anchor)`: a transactional command that scans every
  historical `evidence-run` receipt and refuses unless each consumed receipt was human-approved. The submission gate then
  needs (`anchor_required` and a fresh anchor) or `anchor_waived == true`, unconditionally.
- *Main labels are frozen before any issue or review.* Adding a main label later does not retro-grade by hand: the
  CLI recomputes every open issue against `impact_basis_sha256` (main ids plus dependency graph). An S0/S1 upgrade that
  lacks its evidence gate drops from `CONFIRMED` to `SUSPECT` (or `IMPACT_REVIEW_REQUIRED`), the unit becomes `STALE`,
  and a submission gate rejects a stale `impact_basis_sha256`. Freeze, main-label and semantic-edge changes trigger the same recompute.
  The recompute covers all non-mechanical open issues; mechanical issues (`mechanical_origin`) keep their fixed axes
  and only get a current basis hash. Inside a freeze the evidence gate reads the transaction's NEW statements (never
  the stale on-disk object), so a freeze that changes both a statement and the impact demotes a `CONFIRMED` S0/S1 at once.
- *`repair-integrity` cannot launder semantic files.* It never rebaselines `issues`, `inputs`, `RESULTS`, statements,
  `review_calls`, local checks or manifests, and never rewrites the event chain. Allowed: confirm a quarantine that has no
  artifact discrepancy; restore the recorded bytes; or `--invalidate-all --reviewed-diff-sha256 HASH`, which marks every auditable
  unit `STALE`. The dry run prints a normalized per-file diff, not only hashes; a submission gate requires the full
  invalidate, refreeze and re-review chain after any semantic `repair_integrity` event.
- *Prompt templates are pinned.* `review-begin` and the contract lint check the template hashes against the
  release-approved template manifest (`approved_template_sha256`: `proof_review.txt`, `proof_reply.txt`, `proof_correction.txt`, input-review, ...);
  updating a template is a release step (`templates` lists the hashes, `templates --update-manifest --expect-bundle-sha256 HASH` refreshes the manifest after the templates were read). `--update-manifest` is refused while the environment variable `PROOFAUDIT_AUDIT_ACTIVE=1` is set; proofcheck sets nothing by itself, so this is a cooperative note (during an audit nobody should refresh the manifest), not human-only enforcement. `prompt_independence = VERIFIED` means "matches the release-approved template manifest".

| Skill | Role | May write | Must not |
|---|---|---|---|
| `proofcheck` | sole orchestrator; owns the final report; runs the audit and `--post-repair` | only via the CLI (`capture` -> `record`) | edit paper source; edit authority files directly; call `proof-writer` |
| `proof-checker` | cross-model deep-review worker for one result or cluster; standalone allowed | only via the CLI, into the same workspace | edit paper source (no Write/Edit tools); own a final verdict; apply fixes |
| `proof-repair` | consumes a **frozen audit snapshot**; designs repairs; `patch-apply` through the CLI (not yet implemented: today a non-authoritative proposal only) | `audit/07_repairs/` (append-only), `audit/inbox/`, new `.bib` entries through the literature gate | re-grade severity; edit `audit/01-06`; edit `assumptions.lock.md` outside the L4 registry step; declare convergence |
| `proof-writer` | writes one proof package to the per-issue path `proof-repair` passes | that single package path | write `assumptions.lock.md`; self-declare `Verified`; write to the project root by default |

`proof-writer` runs **only inside `proof-repair` step 5B**. Any proof-writer output produced after the
plan reached `CONVERGED` forces a new `--post-repair` before the plan can be called complete.

## 2. Phases (v2 engine)

```text
init -> index -> freeze -> statement gate -> provenance (inputs) -> unit checks (Pass 1-3)
  -> adversarial (Pass 4) -> deep review (Codex, deterministic coverage) -> reconciliation
  -> finalize-result per unit -> report-data -> narrative -> fact-check -> finalize-audit -> export
  -> audit-baseline snapshot
  --- user explicitly starts repair ---
  proof-repair: triage -> ladder -> candidates -> literature gate -> proof-writer (5B)
      -> stress test (5C) -> proposal           [patch-check, patch-apply, snapshot-restore: not yet implemented]
      -> (when they exist: patch-check -> patch-apply --dry-run -> pre-apply snapshot -> apply -> diff + invalidate)
  proofcheck --post-repair: re-audit invalidated set -> fresh convergence review -> verdict
```

The audit reaches its final report **before** any repair begins. Repair is never started
automatically; it needs the user's explicit invocation (`--auto-repair` is an explicit opt-in flag of
the user, not a default).

### 2.1 Engine flag and the legacy path

The `--engine` option is not yet implemented in the CLI: there is no switch to pass. This protocol
(CLI-managed state) is the only engine of the CLI. Anything a skill produces without the CLI (for
example `proof-repair` today, because its repair-side commands do not exist) is the **legacy path**:
hand-maintained, a **non-authoritative proposal**, headed as such, never claiming PASS, `AUDIT_PASS`,
CONVERGED or any submission assurance, and never writing into the authority files. The checking
guidance in each skill (what to look for in a proof) is the same on both paths; only state, ledgers and
report production differ.

## 3. Statement gate and external-input provenance

- No unit is deep-checked before its statement object is frozen and the gate is `PASSED`
  (schema section 7).
- Every external fact a proof consumes becomes an input row with one of the six provenances
  (schema section 6). Top-down checking records a not-yet-checked predecessor's clause as
  `PENDING_PREDECESSOR_CLAUSE`; a consumer with an open pending input cannot be `Verified`.
- A load-bearing input below `INDEPENDENTLY_CHECKED` caps the unit at `AUDIT_PASS_CONDITIONAL`.
  Citations: offline by default; `--online` is an explicit opt-in that stores the response body, hash
  and timestamp; a network failure leaves `NOT_CHECKED`, never "false".

## 4. Sketch handling (no deadlock)

A unit classified `SKETCH-ONLY` or `PARTIAL-SKETCH` is recorded with `Expansion status: REQUIRED`
and its gap issues, and the audit **continues**. The final report is produced with an honest line:

```text
Sketches detected: N
  Expanded to complete proof: M
  Determined unprovable as stated (blockage report): K
  Outstanding sketches: J      <- J > 0 caps the final judgment at "Incomplete"
```

Expansion is a repair (`Expand-Sketch-to-Proof`) executed by `proof-repair` -> `proof-writer`, and is
re-audited by `proofcheck --post-repair`. The audit never stalls waiting for expansion, and the user
may decline repair: the report then simply stays `Incomplete`.

## 5. State, resume, staleness, parallel shards

- Authoritative state: `RESULTS.json` and `events.jsonl` (hash-chained), `run.json` (phase),
  `review_calls.json`. They are written after every phase and every review call, not "at the end".
- Resume: `proofaudit resume --workspace ABS` returns the first phase that is not terminal-and-accepted.
  A phase marked done but not accepted is redone. Re-entry never trusts a Markdown progress note.
- Staleness: each unit records the hash of its statement, source span, and dependency closure. A
  source change makes the affected results `STALE` (exit code 3) and `invalidate` computes the
  transitive consumers; a `STALE` result cannot be finalized or exported as passing. A statement change reaches
  every transitive consumer; a proof-only change reaches the unit and every unit that cites a label inside that
  proof (an equation or step labelled there: edge type `proof_ref`). A unit whose resolved dependencies change
  goes `STALE` although its own text did not change: a cited unit was removed (its former consumers are found
  over the old and the new graph), a dangling reference now resolves, or a label points elsewhere. A label inside
  a unit's statement (an equation in a theorem) resolves to that unit.
- Parallel sub-agents (Agent tool) only **extract and propose**: each writes one per-unit shard to
  `audit/inbox/` through `capture`; they never append to shared ledgers, never allocate IDs, never
  adjudicate. The main thread merges shards with `record`.
- `PROGRESS.md` and `CHECK_PLAN.md` are generated views (`status`); do not hand-maintain them.
- One run, one dated report: each run writes new dated files (`FINAL_REPORT` for audit id
  `PA-YYYYMMDD-NNN`); the previous run's artifacts are archived read-only. A cumulative
  `PROOF_AUDIT.md` is never given to a reviewer across runs (cross-run freshness; see
  `reviewer-independence.md`).

## 6. Deep review, coverage, reconciliation

Codex deep review follows `proof-review-protocol.md`: deterministic coverage (100% main chain, then
clusters), independent first, reconciliation second, `MAX_REVIEW_ROUNDS = 3`. The reconciliation
record uses `ACCEPT` / `PUSH BACK` / `REQUEST CLARIFICATION`. A `claude_only` result cannot be
`AUDIT_PASS` at submission assurance.

## 7. Report production and finalization

1. `proofaudit report-data` produces counts and tables (`REPORT_DATA.json`).
2. The skill writes narrative slots only; each sentence cites IDs; `report-record` stores them.
3. Independent read-only fact-check bound to the candidate sha256 (`factcheck-begin` ->
   `factcheck-record`).
4. `finalize-audit` checks: no `UNSUPPORTED`/`CONTRADICTED`, generated blocks intact, no PENDING or
   TIMEOUT review, no `STALE` result; then writes `FINAL_REPORT.md` as byte-identical copy and
   `FINAL_MANIFEST.json`.
5. `export --format proof-audit-v1` writes the root `PROOF_AUDIT.json`; it can only report `PASS` against a
   current successful `finalize-audit` (the manifest must still match issues, inputs, results, calls, report,
   fact-check and event head). PDF/LaTeX rendering of the
   report is optional and non-authoritative; its failure is a WARN and never blocks steps 1-5.

Labels: a passing result is `AUDIT_PASS (non-formal)`. No document in this pipeline says "proved",
"verified" without the non-formal qualifier at the result or report level.

## 8. Repair flow

1. `snapshot --kind audit-baseline` freezes the audit; `proof-repair` requires its ID. Original issues
   and severities are immutable; repair state lives in `repairs.json`/`patches.json`.
2. Triage -> ladder (L1-L6, `proof-closure-machinery.md`) -> candidates -> literature gate
   (`repair-literature-protocol.md`) -> step 5B `proof-writer` writes
   `audit/07_repairs/<issue-id>/proof_package.md`.
3. `patch-check` (not yet implemented in the CLI) is meant to prove that the proof text inserted by
   the patch equals the package block byte for byte (`proof_package_sha256` bound to the patch). The
   package says `Verification: Not checked` until a Codex pass accepts it (stress test or blind
   re-review).
4. Stress test (`proof-review-protocol.md` section 7) for P0/P1; `NOT_RUN` only by explicit draft-assurance
   waiver.
5. `patch-apply` (not yet implemented in the CLI; `--apply` therefore fails fast in `proof-repair`)
   would do the anchor and preimage hash check, pre-apply snapshot, atomic write and post hash, followed
   by `diff` and `invalidate`. Until then the author applies a proposed patch by hand and `freeze
   --new-revision`, `diff` and `invalidate` pick up the change.
   Closing a repaired `CONFIRMED` S0/S1 issue: take a `snapshot` before the repair, apply the repair by hand,
   `freeze --new-revision`, run the blind re-review (a fresh `unit-review` begun after the fix), then
   `diff-record --from SNAP-ID` as the **last source-sensitive** step (no `freeze`/`index`/source change may follow it), then `issue-close --issue-id I --review-call RV --diff-id D-NNNN`.
   The CLI recomputes the diff from the recorded snapshot; a stale or hand-made diff is refused.
   A repair outside the unit's statement and proof adds `--baseline ABS`, the pre-fix copy of the file of the
   issue's recorded location (hash-checked against the snapshot); the change must touch that location. An
   explicit `--baseline` is never bypassed by an unrelated statement or proof change of the same unit. A repair
   placed next to the defect, not on it, adds `--fix-location PATH:LO-HI` (pre-fix line numbers of PATH, whose
   pre-fix copy is then the `--baseline`); the change must touch that site, and the closure records both places.
   **Closing order.** The closing review binds the whole source set, so any source change after it (even a
   comment) makes it unusable for `issue-close`. In a repair round, finish every source edit of the round and
   `freeze --new-revision` first; then run all closing reviews, `diff-record` and `issue-close`, and touch the
   sources only after the last issue of the round is closed. If an edit slips in, refreeze and run a fresh
   closing review: a unit that stayed `REVIEWED` while one of its issues is `FIXED_PENDING_REAUDIT` takes a new
   `review-begin --role unit-review` directly (no `CHECKING` / local check / `CHECKED` again); a unit the edit made
   `STALE` goes the normal way.
6. **Re-audit trigger.** Any source-changing patch records a semantic diff. If the semantic diff
   (statement, assumption, definition, rate, quantifier, probability level, dependency) is non-empty,
   the invalidated set is re-audited by `proofcheck --post-repair`. S2/S3-only patches with an empty
   semantic diff need no re-audit; a non-empty diff always does, whatever the severity.
7. Change-log location: the **canonical home of a change log** (Weaken-Claim, Assumption-Extension)
   is the per-issue `repair` record, `audit/07_repairs/<issue-id>/repair.json` (rendered
   `repair.md`). `REPAIR_PLAN.md` and `PATCHES.md` are generated views that reference it per patch;
   they hold no independent copy.
8. Fix-Constants and Fix-Quantifiers repairs that change a statement, rate, or quantifier are **L5**
   (semantic edits): they need a Weaken-Claim Change Log and trigger re-audit. Whether a patch is
   claim-preserving is decided by the statement diff, not by the repair class name. The
   triage-to-repair-class mapping in the audit output is a hint only; `proof-repair` decides.

## 9. Pipeline order

```text
/proofcheck <paper>            full audit, final report, baseline snapshot, PROOF_AUDIT.json
/proof-repair <workspace>      (explicit) designs repairs; calls /proof-writer inside step 5B
/proofcheck --post-repair <workspace>    fresh convergence review
```

`/proof-checker` is available at any time as a worker for one result or cluster, in the same
workspace; its `--deep-fix` emits a repair **suggestion** record that `proof-repair --from-review`
may consume. Nothing in the chain edits the paper; the intended future writer is `patch-apply` (not
yet implemented in the CLI), and until then the author edits the paper.
