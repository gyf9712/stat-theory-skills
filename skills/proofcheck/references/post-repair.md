# Post-repair re-audit mode

> Merged reference file: the parts below are the former `post-repair.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: post-repair.md -->

## Post-Repair Re-Audit Mode (`--post-repair`)

Invoked as `/proofcheck --post-repair papers/<paper-name>/`. This is a **focused delta audit**, not a full 6-pass re-run. The goal is to verify that `/proof-repair`'s output actually converged: every originally flagged issue is closed, no new fatal/major issue was introduced by the patches, and the global consistency of assumptions and dependencies still holds.

### When to invoke

- Always after `/proof-repair` finishes a plan that touches any S0 or S1 issue. This is a **HARD GATE**: `/proof-repair` cannot mark `REPAIR_PLAN.md` complete until this mode has run and reports `CONVERGED`.
- On S2/S3-only plans: **required whenever the patches' semantic diff is non-empty** (statement, assumption, definition, rate, quantifier, probability level, or dependency changed); recommended otherwise. A patch with an empty semantic diff may close without re-audit, a patch with a non-empty one may not, whatever its severity.
- After any `proof-writer` output that arrives after a `CONVERGED` verdict (the plan is re-opened).
- After applying any human-authored patch to a paper that already has an `audit/` directory, to verify the manual edit did not break a downstream proof.
- After `stat-theory-polish --formal-statement-pass` produces an `EQUIVALENCE_LEDGER.md` row whose proofcheck status is "required (on main chain)". A formalized assumption or statement on the dependency path to a headline theorem, rate theorem, or main-chain lemma is a semantic edit and gets the same re-audit as a proof-repair semantic edit. The ledger row is the entry point: its "touched axis" and "downstream consumers" columns scope the affected sub-DAG. See `../../stat-shared-references/equivalence-ledger-protocol.md` for the proofcheck depth split (targeted dependency check for off-chain rewrites; full `--post-repair` for on-chain).

### Inputs

The mode reads, in order:

1. The original audit as frozen by the `audit-baseline` snapshot (`audit/01-06`, `issues.json`, ledgers, dependency graph, `FINAL_REPORT`); original issues and severities are immutable here.
2. `audit/07_repairs/repairs.json` (generated view `REPAIR_PLAN.md`) — the repair roadmap, including the **Repair Closure Matrix** (see `proof-repair` Step 7A).
3. `audit/07_repairs/patches.json` (generated view `PATCHES.md`) plus each per-issue `audit/07_repairs/<issue-id>/repair.json`. The **canonical home of the Weaken-Claim Change Log (L5) and the Assumption-Extension Change Log (L4)** is the per-issue repair file (schemas in `../../stat-shared-references/proof-closure-machinery.md`); `PATCHES.md` and `REPAIR_PLAN.md` only reference it per patch.
4. The patched paper itself (`papers/<paper-name>/paper.tex`, plus `supplement.tex` if Mode B).
5. The stress-test call records and table from `/proof-repair` Step 5C (the stress-test table inside each per-issue `repair` record) — the per-repair adversarial verdicts; a missing, `TIMEOUT`, or `NOT_RUN` row for an S0/S1 repair is itself a finding.
6. The per-issue repair files `audit/07_repairs/<issue-id>/repair.json` (view `repair.md`) — these hold the `Repair Ladder Defense` blocks and both change logs.
7. `papers/<paper-name>/EQUIVALENCE_LEDGER.md` (if it exists, from `stat-theory-polish --formal-statement-pass`) — semantic formalization rewrites. Rows whose `Touched axis` is non-empty are treated like semantic edits: the re-audit verifies the formalized statement against the original on the recorded axis, confirms the "possible silent strengthening / weakening" column was honest, and checks that downstream consumers were propagated. A formalized statement that silently strengthened an assumption is a `NEW-S0`, exactly as an undocumented Weaken-Claim or Add-Assumption edit is. See `../../stat-shared-references/equivalence-ledger-protocol.md`.

### What it does NOT do

This mode is a delta audit. It explicitly skips:

- The Pass 0 indexing of theorems and lemmas (already done; just reload).
- Step-by-step verification of proofs in units that the repair did not touch.
- Re-running the full hidden-assumption sweep across the whole paper.
- Re-running the proof-strategy classification across all units.
- Sketch detection on untouched units (already classified in the original audit).

If the user wants any of these, they should run full `/proofcheck` instead — but that should be rare for a normal repair cycle.

### What it DOES

#### P1. Classify every patch from the statement diff

Run `proofaudit diff --workspace ABS --from <baseline-snapshot> --to current` and for each patch in `patches.json` record what changed:

- Which unit was edited (lemma, theorem, assumption, definition)
- Whether the change is a **STRUCTURAL EDIT** (proof rewritten, new lemma inserted, missing step filled; empty statement diff) or a **SEMANTIC EDIT** (claim weakened, assumption added, rate revised, quantifier or constant changed; non-empty statement diff). The class is decided by the **diff**, not by the repair class name: Fix-Constants and Fix-Quantifiers patches that change a statement, rate, or quantifier are SEMANTIC (L5).
- For any SEMANTIC EDIT, read the change log in the **per-issue repair file** that the patch references (L5: `ORIGINAL CLAIM → REVISED CLAIM → REASON FOR WEAKENING → DOWNSTREAM IMPACT`; L4: the Assumption-Extension Change Log). If it is missing for a SEMANTIC EDIT, that itself is a fatal re-audit issue (`NEW-S0`: an undocumented or unpropagated semantic change is a defect even if the algebra is correct). Looking for the table in `PATCHES.md` is wrong: that file holds only a reference.

The audit is performed **against the REVISED claim**, not the ORIGINAL claim. A claim weakening is not a defect when documented; an undocumented or unpropagated weakening is.

#### P2. Per-issue closure verification

For every issue in the original `issues.json` (view `issue_log_md`), look up the matching row in the Repair Closure Matrix (`repairs.json`, view `REPAIR_PLAN.md`). Each row must have one of these terminal statuses:

- `CLOSED-VERIFIED`: the patch addresses the issue; re-audit confirms the unit now passes verification under the revised claim. The original S-level is gone.
- `CLOSED-WEAKENED`: the original claim was found unprovable; the patch weakened it; the weakening is documented in the per-issue repair file and propagated to downstream units that consumed the original claim.
- `CLOSED-BLOCKAGE`: the unit could not be repaired; a blockage report exists; the unit is downgraded to NOT CURRENTLY JUSTIFIED in the patched paper, with all downstream consequences propagated (corollaries downgraded, the abstract and introduction no longer cite the unprovable claim).
- `STILL-OPEN`: the patch did not actually close the issue. This is a re-audit failure. The issue carries its original S-level into the re-audit report.
- `WAIVED`: the user explicitly waived the issue with documented rationale (rare, allowed for S2/S3, almost never for S0/S1).

Before closing anything, the repaired sources must be final for this round: all patches applied and one `freeze --new-revision`, then every closing review and `issue-close` with no source edit in between (see `proof-audit-protocol.md`, closing order). An edit after a closing review voids it for `issue-close`; a unit that stayed `REVIEWED` with an issue `FIXED_PENDING_REAUDIT` then takes a fresh `review-begin --role unit-review` directly.

For each `CLOSED-VERIFIED` row, perform a **targeted re-verification** of the touched unit:

- Re-read the unit's `check.json` from `04_local_checks/<unit-id>/`
- Apply the verification methodology (Pass 1 + Pass 2 + Step Completeness Audit) only to this unit and its direct dependencies that were also touched
- Compare the verification verdict before and after the patch
- Record the result in the re-audit report

For each `CLOSED-WEAKENED` row, verify the **propagation**:

- Identify all downstream units that consumed the original claim (use the dependency graph)
- Check that each downstream unit was either (a) also patched to use the revised claim, (b) downgraded if it required the stronger original claim, or (c) verified to still work under the weaker claim
- Any downstream unit silently using the original strength is a `NEW-S0` propagation defect. The set to examine is the **transitive** consumer set from `invalidate` over changed statements, definitions, and assumptions (not "touched units plus direct dependencies"), plus prose consumers: abstract, introduction, tables, remarks, and hard-coded cross-file references such as "Lemma S.n" (checked against the hard-coded registry).

#### P3. New-issue scan on touched units

For every unit edited by a patch (per `patches.json`) and every unit in the invalidated set, run a **focused new-issue scan**. This is narrower than the full Pass 5 adversarial pass; it asks only: did the patch introduce a new issue that did not exist in the original audit?

Checks performed:

- New hidden assumption in the patched proof (proof now relies on a condition not in the assumption block)
- New quantifier mismatch (pointwise vs uniform, ∀∃ order, etc.) introduced by the patch
- New constant or rate dependence in the patched proof (e.g., the patched bound has a worse rate than the unit's role in the dependency chain requires)
- New circular dependency created by inserting a new lemma
- New notation drift between body and supplement caused by the patch
- New cross-file reference broken by Mode B numbering changes

Issues found in this step are labeled `NEW-S0`, `NEW-S1`, `NEW-S2`, `NEW-S3`. They are distinct from `STILL-OPEN` issues, which are original-audit issues the patch failed to close.

#### P3.5. Ladder-discipline check (semantic-edit audit)

This step audits the repair ladder discipline introduced in `/proof-repair` Step 3. It is a documentation-and-propagation check only. The re-audit does **not** try to re-solve whether a cleverer Phase A repair existed; that is not the job of the convergence test.

**For any repair with chosen ladder level `L4` (Add-Assumption):**

Verify all of the following:

1. The per-issue repair file contains a `## Repair Ladder Defense` block.
2. The `Phase A Exhaustion Record` is present and non-empty for the relevant lower-level branches.
3. The chosen repair is marked `Claim preserved: yes` and `Assumptions preserved: no`.
4. An `## Assumption-Extension Change Log` row exists for the issue.
5. The added assumption in the log matches the assumption actually inserted into the patched theorem / lemma / assumption block.
6. The `Scientific-scope impact` field is filled.
7. Every downstream unit listed in `Propagation to downstream theorems/lemmas` has a corresponding patch in `patches.json` or a documented re-verification.
8. The patched paper's assumption ledger reflects the new assumption consistently and without contradiction.

If any item fails, record a new re-audit issue:
- `NEW-S0` for missing log row, missing propagation, or silent assumption injection
- `NEW-S1` for incomplete scope-impact documentation or inconsistent assumption bookkeeping

**For any repair with chosen ladder level `L5` (Weaken-Claim):**

Verify all of the following:

1. The per-issue repair file contains a `## Repair Ladder Defense` block.
2. The `Phase A Exhaustion Record` is present and non-empty for the relevant lower-level branches.
3. The chosen repair is marked `Claim preserved: no`.
4. A `## Weaken-Claim Change Log` row exists for the issue / patch.
5. The revised claim in the log matches the claim actually inserted into the patched paper.
6. Every downstream consumer listed in the change log has a corresponding propagation patch or documented downgrade.
7. The abstract, introduction, corollaries, and applications no longer silently use the original stronger claim.

If any item fails, record a new re-audit issue:
- `NEW-S0` for missing change-log row, silent weakening, or missing downstream propagation
- `NEW-S1` for incomplete documentation of the weakening rationale

**For repairs at L1, L2, L3 (Phase A) or L6 (blockage):**

Verify that the Repair Ladder Defense block is present with the correct level recorded. No semantic-edit log is required for Phase A repairs **provided the patch's statement diff is empty**. A Phase A patch (including Fix-Constants and Fix-Quantifiers at L1) whose diff changes a statement, rate, constant dependence, quantifier, or assumption is a mis-leveled L5 or L4 repair: record `NEW-S0` for the missing change log and apply the L4/L5 checks above. This closes the silent Weaken-Claim path through L1.

**Scope limit of this check:**

This ladder-discipline check verifies:
- presence of the required escalation artifacts,
- propagation of semantic edits,
- consistency of the patched paper with those edits.

It does **not** require the re-audit to prove that no better Phase A repair existed. Disputing the choice of ladder level itself is out of scope; the re-audit's job is to verify the discipline, not to second-guess the design.

#### P3.7. Citation lock manifest consistency check (read-only)

Read `papers/<paper-name>/cited_results.lock.md` per `../../stat-shared-references/cited-results-lock-protocol.md`. The re-audit performs a read-only consistency check:

- Every row's `Reference` resolves to an existing cache entry (`paper:<bibkey>#<result_id>` is in `~/.claude/literature_cache/papers/<bibkey>.md`).
- Every row's `Entry hash at decision` matches the cache entry's current hash, OR the row is flagged STALE in the validation report.
- Every load-bearing row (purpose in `{load_bearing, benchmark_claim, comparative}`) is at `independently_checked` or higher; if not, the row is flagged GAP.
- Every `Axis or lineage bridge recorded` column for `partial` or `same_family` rows points to an existing artifact (Lemma A.4, `patches.json` Patch-7, etc.).
- Every patched-paper citation (recorded by the body's `\cite{<bibkey>}` calls intersected with the Closure Matrix's referenced units) has at least one row in the lock manifest.

The verification-floor sub-check is mechanical; run it by script rather than by reading:

```
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\cache_queue_lint.py" \
  --lock papers/<paper-name>/cited_results.lock.md \
  --json-out audit/08_post_repair/cache_queue_lint.json
```

The remaining sub-checks (cache-entry resolution, hash match, bridge-artifact existence, citation coverage) stay manual reads. Findings are written to `papers/<paper-name>/audit/08_post_repair/lock_manifest_validation.md`. STALE and GAP flags on other rows are warnings. On a load-bearing row, a STALE entry or a verification floor below `independently_checked` blocks `CONVERGED` in Step P6; `cache_queue_lint.py` checks the floor (it exits nonzero), and the executor records the STALE check.

The check is read-only; the re-audit does not edit `cited_results.lock.md`. Discrepancies are reported back to the user, who decides whether to re-run the originating skill (stat-paper-write, proof-repair, etc.) to upgrade or re-bind the row.

#### P4. Global consistency re-run (assumption ledger + dependency graph only)

Re-build the assumption ledger and the dependency graph from the patched paper. Compare against the originals:

- New assumptions introduced anywhere → must be consistent with the existing assumption set (no contradictions) and must be acknowledged in the relevant statement (no silent injection)
- Removed assumptions → must be justified (e.g., the patch tightened a lemma so the assumption is no longer used)
- New dependency edges → must not create circularity
- Notation ledger drift → must be reconciled across body and supplement

This step is the integration test. It catches the silent breakage that `Step 5C` adversarial per-repair tests cannot see, because per-repair tests do not have a global view of the post-patched paper.

#### P5. Assumption / Rate Diff Ledger

Generate `audit/08_post_repair/diff_ledger.json` (from `diff`; this Markdown shows its rendered view). It is a compact diff across the entire dimensional structure of the paper:

```markdown
# Assumption / Rate Diff Ledger

Generated by /proofcheck --post-repair on [date]. Compares the patched paper
against the pre-patch audit baseline.

## Assumption diff
| Assumption | Pre-patch scope | Post-patch scope | Change | Justified? |
|---|---|---|---|---|
| A1 (i.i.d.) | Global | Global | unchanged | n/a |
| A2 (strong convexity) | Global | Sec 3 only | NARROWED | yes (Patch 4 splits cases) |
| A9 (4th moment; registry ID assigned at the L4 step) | — | D.2 local | ADDED | yes (Patch 7, required by Lemma B.5 fix) |
| A3 (Hessian invertibility) | Global | — | DROPPED | yes (Patch 2 supplies it from C.3) |

## Rate / constant diff
| Object | Pre-patch | Post-patch | Change | Downstream impact |
|---|---|---|---|---|
| Thm 2.1 rate | $O(n^{-1/2})$ | $O(n^{-1/2})$ | unchanged | n/a |
| Cor 2.2 rate | $O(n^{-1/2})$ | $O(n^{-1/2} \log n)$ | DEGRADED by log | Sec 5 application paragraph now overstates; PATCH NEEDED |
| Lemma C.3 constant | universal | $\propto p^{1/2}$ | DIMENSION-DEPENDENT | review whether Thm 2.1 still holds uniformly in $p$ |

## Probability level diff
| Statement | Pre-patch | Post-patch | Change |
|---|---|---|---|
| Thm 3.1 high-prob | $1 - 2e^{-c n}$ | $1 - 2 e^{-c \log n}$ | WEAKER probability level |

## Norm / metric diff
| Object | Pre-patch norm | Post-patch norm | Change |
|---|---|---|---|

## Sample-size regime diff
| Statement | Pre-patch regime | Post-patch regime | Change |
|---|---|---|---|

## Dependency requirement diff
| Edge | Pre-patch direction | Post-patch direction | Change |
|---|---|---|---|

## Summary
Total diffs: N
Justified: M
Unjustified or unpropagated: K  ← K > 0 means re-audit is NOT CONVERGED
```

The diff ledger is the single most useful artifact for catching the failure mode Codex flagged: **most bad repairs are not algebraic errors; they are silent strengthening, silent rate degradation, or silent incompatibility across lemmas.** The ledger forces these into the open.

A row is `Unjustified or unpropagated` when:

- An assumption was added without an **Assumption-Extension Change Log** row in the per-issue repair file (L4 routing per `../../stat-shared-references/proof-closure-machinery.md`).
- A claim was weakened (or a constant, rate, or quantifier changed) without a **Weaken-Claim Change Log** row in the per-issue repair file (L5 routing per `proof-closure-machinery.md`).
- A rate degraded without the downstream consumers being updated.
- A probability level weakened without the corollaries being adjusted.
- A norm changed without the related statements being reconciled.

Any unjustified row triggers `NEW-S0` or `NEW-S1` in the convergence decision. L4 (Add-Assumption) and L5 (Weaken-Claim) route to different change logs; an L4 patch documented only in the Weaken-Claim log is still `Unjustified or unpropagated`.

#### P6. Convergence decision

The re-audit produces one of three terminal states.

- `CONVERGED`: every original S0/S1 issue is `CLOSED-VERIFIED`, `CLOSED-WEAKENED`, or `CLOSED-BLOCKAGE`; no `STILL-OPEN` S0/S1; no `NEW-S0` or `NEW-S1`; the diff ledger has zero unjustified rows; the lock manifest validation (Step P3.7) reports no load-bearing row below `independently_checked` and no STALE entry on a load-bearing row. The repair phase is complete; the user may advance to `/theory-sharpen` or submission.
- `NOT CONVERGED — RE-REPAIR REQUIRED`: at least one of `STILL-OPEN-S0`, `STILL-OPEN-S1`, `NEW-S0`, `NEW-S1`, or an unjustified diff row remains. The user invokes `/proof-repair --from-reaudit` to address only the residual issues. Auto-triggering is forbidden; the user must explicitly confirm.
- `NOT CONVERGED — HUMAN INTERVENTION REQUIRED`: the re-audit detected a change in theorem intent, paper-level claim, or dependency structure that exceeds what a re-repair cycle can handle. Examples: the patched paper's contribution is now meaningfully different from the abstract; a Weaken-Claim repair was not propagated to the introduction's stated rate; the new assumption changes the paper's empirical scope. The user must review and decide whether to revert, restate the paper's contribution, or change venue.

The decision is **not self-declared by the session that designed or audited the repair**, and it is never hand-written: the CLI derives it from fresh-thread `medium` convergence reviews (`proof-review-protocol.md` section 7, path-only, no executor conclusion). A `TIMEOUT`, `PENDING`, or `NOT_RUN` convergence review blocks `CONVERGED`. The CLI sequence:

1. Before the repair: `snapshot --kind pre-apply`. The first such snapshot after the last `CONVERGED` verdict is the round's baseline. After it: `freeze --new-revision`. A unit whose statement text and canonical object did not change, and that went `STALE` only for its proof or its dependencies, keeps its gate with `advance --to GATE_PASSED`; the CLI refuses the carry-over for a statement-level cause (a macro or definition used in the statement changed, the statement cites a label inside a proof that changed, or `stale_all`), and such a unit re-runs the statement gate. Unchanged statements get their source locator refreshed by the freeze, so reviewers are pointed at the current lines.
2. Close each repaired S0/S1 through the delta audit, in this order: move the issue to `FIXED_PENDING_REAUDIT` (`record --kind issue-state`) once the repair is made, then a fresh closing `unit-review` of the issue's unit begun after that move, then `diff-record --from SNAP-ID`, then `issue-close --diff-id D-NNNN`. The closing diff starts at a snapshot taken before that move and not before the round's baseline, and for a reopened issue not before the reopening; a repair closed before the round's first pre-apply snapshot blocks the verdict until it is reopened, repaired after the baseline and closed again (`proof-audit-schema.md` section 11). The closing review must have read the unit's statement file and every file of its proof and, for a closure by location, the file of the issue's location and of the repair site: add any of them it does not get by default with `--paths ABS`. An S0/S1 repaired before its certificate existed moves `CANDIDATE`/`SUSPECT` -> `FIXED_PENDING_REAUDIT` and closes the same way; an S0/S1 returns to `CONFIRMED` only through the evidence gate for its current statement, and reopens as `SUSPECT` when no validated evidence binds that statement. A repair made in prose or in another unit, outside the issue unit's statement and proof, closes by location: keep a copy of each file before the repair and pass it as `issue-close --baseline ABS`; the CLI accepts it only with the snapshot's hash and only if the change touches the issue's recorded location. A repair placed next to the defect rather than on it (a convention stated before the theorem) adds `--fix-location PATH:LO-HI`, in the pre-fix copy's line numbers; the change must touch that declared site, and the closure records it beside the issue's own location.
3. `review-begin --role convergence --diff-id D-NNNN [--paths ABS ...] [--context-paths ABS ...]`, with the cumulative diff of the round: `diff-record --from` the round's baseline (step 1). A closing diff of step 2 serves only its closure unless it starts at the baseline; record the cumulative diff again after any source change, which also voids the step-2 closing reviews. Re-running the verdict before a new pre-apply snapshot re-evaluates the same round, and a round whose latest verdict is `NOT CONVERGED` stays open across new pre-apply snapshots until it converges. The CLI passes the diff record, the dependency graph with its semantic edges, the scope files (the frozen sources named in `--paths`, which then replace the default; else every changed source) and a closure matrix it renders from the issues open now or closed since the snapshot that lie in the scope (id, severity, unit, pre-repair location, description; no state, disposition or review). An issue lies in a file through its unit's statement and proof, its recorded location, and the location and repair site of its closure; an issue whose files the repair removed is in every review's matrix, marked `removed` with the CLI's record of the removal (the reviewer gives the location `removed`). `--context-paths` adds frozen sources the reviewer reads only to check the scope against (the statements a changed proof cites): absolute paths of sources of the active freeze, disjoint from the scope, listed in the matrix as `context_files` but with no entry, and they do not count as covered. The CLI adds as context every other file a matrix issue lies in, so that the reviewer can judge each entry. A pre-repair copy given in `--paths` is accepted only when its normalized hash equals a changed source of the baseline snapshot. Reviews of different scopes of the same diff may run side by side. A second review of the same scope begins once the first has returned, or replaces a failed one with `--supersedes` (same diff and scope). The reviewer returns `convergence_check` with one entry per matrix row (`CLOSED`, `NO_DEFECT`, `STILL_OPEN`, `UNCLEAR`) and a finding for every introduced problem and every `STILL_OPEN`/`UNCLEAR` row.
4. Record a disposition for every finding of every returned convergence review, provisional ones included (`record --kind issue` with `finding_refs`; the verdict refuses without them), then run `convergence-verdict --diff-id D-NNNN (--lock-lint ABS | --no-lock-manifest)`, where `--lock-lint` is the `cache_queue_lint.py --json-out` file of Step P3.7. It writes `audit/08_post_repair/CONVERGENCE_VERDICT.json` (view `CONVERGENCE_VERDICT.md`). `CONVERGED` needs every changed source in the scope of a RETURNED, trace-bound review on the current source set, every S0/S1 closed or dismissed in this round in some review's closure matrix, every unit that a source change of this round invalidated after an audit (a refreeze, `invalidate` or failed local-check rebind made it `STALE`, also again, or gave it a new statement revision) and every auditable unit the round created audited: `REVIEWED` or `FINALIZED` after a fresh trace-bound unit review, with every finding of the unit disposed, no open S0/S1, no `STILL_OPEN`/`UNCLEAR` entry for an S0/S1 in any returned review of the current sources (a later review does not overrule it: it stands until another repair changes the sources, or until, after that review returned, the author reopens the issue as `SUSPECT` with `record --kind issue-state` and then waives it with `issue-waive` or dismisses it with a new user receipt signed after the review returned, under `HUMAN INTERVENTION REQUIRED`; only the move into the issue's current state counts). Reopening (also of a `WAIVED` issue) moves the closure or waiver into the issue history, sets the disposition back to `NONE`, re-derives the severity and makes a `FINALIZED` unit `STALE`; a reopened issue closes only with a diff from a snapshot taken after the reopening; a disposition for every convergence finding, and lock lint `FAIL` equal to the integer 0. S2/S3 `STILL_OPEN` entries are notes. The CLI verdict covers these mechanical conditions only: the diff-ledger condition (zero unjustified rows, Step P5) and the lock-manifest row conditions of Step P3.7 are checked by the executor and recorded in `RE-AUDIT_REPORT.md`, and the terminal state is `CONVERGED` only when both hold. The `HUMAN INTERVENTION REQUIRED` branch stays a judgment recorded there.

### Outputs

```
papers/<paper-name>/audit/08_post_repair/
  re_audit.json (+ RE-AUDIT_REPORT.md)        # Main delta-audit report
  diff_ledger.json (+ .md view)               # Assumption / rate / constant / probability / norm / regime diff
  CONVERGENCE_VERDICT.json (+ .md view)       # CONVERGED / NOT CONVERGED + reason
  per_issue_closure (view)                    # Per-original-issue closure verification
  new_issues.json (+ .md view)                # NEW-S0/S1/S2/S3 detected by patches
  lock_manifest_validation.md                 # Step P3.7 (the one location)
```

Every Markdown file in `08_post_repair/` begins with the Artifact Manifest Header (single schema: `../../stat-shared-references/proof-audit-schema.md` section 13). For these post-repair artifacts:
- `scope: dependency_expanded` (the touched units plus the transitive invalidation set)
- `theorem_ids` lists every unit whose patch is verified by this artifact
- `assumption_ids` lists every assumption referenced (original + new from patches)
- `issue_ids` lists every original issue verified for closure plus every NEW-S* issue created
- `commit` / `freeze_id` identify the post-patch source freeze (so downstream can detect staleness if a later patch lands)

### Interaction with Codex Step 5C

The per-repair Codex adversarial stress-test in `/proof-repair` Step 5C and this post-repair re-audit are **complementary, not redundant**:

- Step 5C asks: *"Can this individual repair be broken in isolation?"* — local adversarial test.
- `--post-repair` asks: *"Did the patched paper as a whole converge?"* — integration test.

Step 5C cannot detect:

- A repair to Lemma 3 that no longer correctly feeds Theorem 1
- A weakened rate in a lemma that breaks a corollary's rate
- A new assumption in Lemma 5 that contradicts an existing assumption in Lemma 8
- A silent change in the paper's headline claim that downstream sections do not reflect

`--post-repair` is the only mechanism that catches these. Both must exist; neither subsumes the other.

### When NOT to run

- The patches' semantic diff is empty (comments, typos, notation cosmetics that the diff ledger records as zero-impact) and the plan is S2/S3-only. A non-empty semantic diff always needs the re-audit.
- The original audit found zero S0/S1/S2 issues (paper was already verified) and no patches were applied. There is nothing to re-audit.
- The user is actively rewriting the paper's framework and the original audit no longer reflects the current paper structure. Re-run full `/proofcheck` instead.
