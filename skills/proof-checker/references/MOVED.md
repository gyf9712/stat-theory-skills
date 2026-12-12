# MOVED: proof-checker

Pre-slim original: `C:\Users\yguo12\.claude\skills\_plans\backup\proof-checker_SKILL_before_slim.md` (893 lines).
Moved text is verbatim except relative `../` links re-based to `../../` (references/ is one level deeper).

## Original heading -> new file

| Original line | Heading | New location |
|---|---|---|
| 8 | `# Proof Checker: Rigorous Mathematical Verification & Fixing` | references/role-and-commands.md |
| 40 | `## Context: $ARGUMENTS` | references/role-and-commands.md |
| 42 | `## Constants` | references/role-and-commands.md |
| 50 | `## Reviewer Calling Convention` | references/role-and-commands.md |
| 72 | `### Acceptance Gate (mechanical; decided by the CLI, not by this skill)` | references/role-and-commands.md |
| 85 | `## Issue Taxonomy` | references/taxonomy.md |
| 91 | `### Group A: Logic & Proof Structure` | references/taxonomy.md |
| 103 | `### Group B: Analysis & Measure Theory` | references/taxonomy.md |
| 114 | `### Group C: Model & Parameter Tracking` | references/taxonomy.md |
| 125 | `### Group D: Scope & Claims` | references/taxonomy.md |
| 132 | `### Group E: Ambiguity` | references/taxonomy.md |
| 138 | `### Group F: Rates, levels, hypotheses, reconstruction, exposition` | references/taxonomy.md |
| 153 | `## Two-Axis Severity System` | references/taxonomy.md |
| 155 | `### Axis A — Proof Status (what is wrong)` | references/taxonomy.md |
| 165 | `### Axis B — Impact (how much breaks)` | references/taxonomy.md |
| 173 | `### Severity (computed)` | references/taxonomy.md |
| 189 | `## Side-Condition Checklists for Common Theorems` | references/taxonomy.md |
| 207 | `## Workflow` | references/phase-0-5-obligation-ledger.md |
| 209 | `### Phase 0: Preparation` | references/phase-0-5-obligation-ledger.md |
| 227 | `### Phase 0.5: Proof-Obligation Ledger` | references/phase-0-5-obligation-ledger.md |
| 273 | `#### 1. Dependency DAG` | references/phase-0-5-obligation-ledger.md |
| 276 | `#### 2. Assumption Ledger` | references/phase-0-5-obligation-ledger.md |
| 279 | `#### 3. Typed Symbol Table` | references/phase-0-5-obligation-ledger.md |
| 289 | `#### 4. Canonical Quantified Statements` | references/phase-0-5-obligation-ledger.md |
| 297 | `#### 5. Micro-Claim Inventory` | references/phase-0-5-obligation-ledger.md |
| 307 | `#### 6. Limit-Order Map` | references/phase-0-5-obligation-ledger.md |
| 315 | `### Phase 1: Independent First Review (reviewer backend, `medium`)` | references/role-and-commands.md |
| 373 | `#### Phase 1 addendum — `--deep-fix` opt-in` | references/deep-fix-mode.md |
| 432 | `### Phase 1.5: Counterexample Red Team` | references/red-team.md |
| 455 | `### Phase 2: Repair Suggestions (no in-place fixes)` | references/red-team.md |
| 469 | `### Phase 3: Re-Check After the Paper Changed` | references/red-team.md |
| 480 | `### Phase 3.5: Global Closure & Independent Verification` | references/red-team.md |
| 482 | `#### Global closure checks` | references/red-team.md |
| 491 | `#### Blind re-review (fresh thread) after a change` | references/red-team.md |
| 505 | `#### Regression proof-audit` | references/red-team.md |
| 511 | `### Phase 3.6: Theorem Restatement Regression (opt-in)` | references/red-team.md |
| 524 | `#### Algorithm` | references/red-team.md |
| 546 | `#### What this phase does NOT do` | references/red-team.md |
| 551 | `#### Failure mode` | references/red-team.md |
| 557 | `### Phase 3.9: Unrecoverable Proof Protocol` | references/report-and-state.md |
| 567 | `### Phase 4: Report (counts from the CLI, independent fact-check)` | references/report-and-state.md |
| 587 | `### Phase 5: State Persistence (CLI-managed)` | references/report-and-state.md |
| 595 | `### Phase 5.5: Research Wiki Claim Ledger (additive; only if a wiki is active)` | references/phase-0-5-obligation-ledger.md |
| 646 | `## Deep-Fix Mode (opt-in)` | references/deep-fix-mode.md |
| 652 | `### Why opt-in` | references/deep-fix-mode.md |
| 655 | `### Effect when enabled` | references/deep-fix-mode.md |
| 661 | `### When opt-in is appropriate` | references/deep-fix-mode.md |
| 666 | `### Failure modes` | references/deep-fix-mode.md |
| 678 | `## Key Rules` | references/role-and-commands.md |
| 680 | `### Mathematical rigor` | references/role-and-commands.md |
| 690 | `### Cross-model protocol` | references/role-and-commands.md |
| 696 | `### Suggestion quality` | references/role-and-commands.md |
| 701 | `### Scope honesty` | references/role-and-commands.md |
| 706 | `### Opt-in flag discipline` | references/role-and-commands.md |
| 713 | `## Output Files` | references/report-and-state.md |
| 733 | `## Submission Artifact Emission` | references/submission-artifact.md |
| 776 | `### Optional: `details.deep_fix_plans` (only when `--deep-fix` is set)` | references/submission-artifact.md |
| 817 | `### Optional: `details.restatement_drift` (only when `--restatement-check` is set)` | references/submission-artifact.md |
| 846 | `### `audited_input_hashes` scope` | references/submission-artifact.md |
| 859 | `### Verdict decision table` | references/submission-artifact.md |
| 873 | `### Thread independence` | references/submission-artifact.md |
| 883 | `## Example Invocations` | references/deep-fix-mode.md |

## Rewritten (deliberately replaced by the SKILL.md skeleton; original text kept in the backup)

Original lines (pre-slim numbering) whose exact text does not appear in the new SKILL.md or references:

## Round 4 merge (reference files reduced)

The pointers above were re-targeted to the merged files. Each merged file starts with a note and keeps every former file as a `<!-- PART: old-name.md -->` block, concatenated verbatim (part banners are the only added lines).

| Merged file | Former files (verbatim parts) |
|---|---|
| references\role-and-commands.md | `role-and-commands.md`, `reviewer-protocol.md`, `phase-1-review-prompts.md`, `key-rules.md` |
| references\taxonomy.md | `taxonomy.md`, `severity-axes.md`, `side-condition-checklists.md` |
| references\report-and-state.md | `report-and-state.md`, `output-files.md` |
| references\phase-0-5-obligation-ledger.md | `phase-0-5-obligation-ledger.md`, `wiki-claim-ledger.md` |
| references\red-team.md | `red-team.md`, `closure-and-blind-review.md`, `restatement-regression.md` |
| references\deep-fix-mode.md | `deep-fix-mode.md`, `examples.md` |
| references\submission-artifact.md | REWRITTEN to match the real exporter (key set machine-checked by the contract lint rule `export_example_keys`) |
| references\legacy-submission-schema.md | the previous submission-artifact text, verbatim, marked SUPERSEDED (kept only for losslessness) |

Added (new, not moved) text in round 4: the SKILL.md Hard rules / Run order `must-read:` skeleton; the rewritten references\submission-artifact.md.

Lossless check (round 4): every non-blank line of the pre-slim backup is present in SKILL.md or a references file (0 missing; scratchpad lossless.py and slim.py check).
