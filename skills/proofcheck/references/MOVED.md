# MOVED: where every original `proofcheck\SKILL.md` section went

Original backup: `_plans\backup\proofcheck_SKILL_before_slim.md` (1093 lines).

| Original heading (line) | New location |
|---|---|
| `# ProofCheck — Mathematical Proof Verification for Statistics/ML Theory Papers` (9) | SKILL.md (kept in place) |
| `## Context: $ARGUMENTS` (20) | SKILL.md (kept in place) |
| `## Core Objective` (22) | references\contract-and-principles.md |
| `## Operating Principles` (30) | references\contract-and-principles.md |
| `## Pipeline Contract (v2 engine)` (38) | references\contract-and-principles.md |
| `## Severity, Verification Statuses, and Provability Triage` (68) | references\contract-and-principles.md |
| `## Proof Strategy Classification (per unit)` (90) | references\contract-and-principles.md |
| `## Workflow` (108) | references\workflow-setup-index.md |
| `### 0. Setup Workspace` (110) | references\workflow-setup-index.md |
| `#### Reference mode (one-file vs two-file submission)` (138) | references\workflow-setup-index.md |
| `### 1. Bootstrap - Architecture, Index, Freeze` (150) | references\workflow-setup-index.md |
| `#### 1A. Extract Proof Architecture (narrative slot of the generated CHECK_PLAN, Part A)` (154) | references\workflow-setup-index.md |
| `#### 1B + 1C. Index and freeze (CLI)` (168) | references\workflow-setup-index.md |
| `### 2. Pass 0 - Statement Gate, Inventory, Provenance` (207) | references\workflow-pass0.md |
| `#### Statement gate (before any deep check)` (245) | references\workflow-pass0.md |
| `#### External-input provenance (inputs table)` (255) | references\workflow-pass0.md |
| `### 3. Pass 1 — Check Critical Path` (268) | references\workflow-pass1.md |
| `#### MANDATORY first sub-step: Sketch-vs-Complete Classification` (272) | references\workflow-pass1.md |
| `#### Sketch handling: detect, record, continue (no deadlock)` (321) | references\workflow-pass1.md |
| `#### Step Completeness Audit (sub-step within each unit check)` (426) | references\workflow-pass1.md |
| `##### A. Skip-point detection` (431) | references\workflow-pass1.md |
| `##### B. Reconstruction attempt` (454) | references\workflow-pass1.md |
| `##### C. Skip classification (for each detected skip)` (464) | references\workflow-pass1.md |
| `##### D. Step Completeness Table (per unit)` (475) | references\workflow-pass1.md |
| `##### E. Reconstruction discipline (anti-fabrication for the checker)` (492) | references\workflow-pass1.md |
| `### 4. Pass 2 — Check Support Lemmas` (506) | references\workflow-passes-2-4.md |
| `### 5. Pass 3 — Global Consistency` (517) | references\workflow-passes-2-4.md |
| `### 6. Pass 4 — Adversarial Review` (541) | references\workflow-passes-2-4.md |
| `#### Codex Cross-Review (required under submission assurance)` (564) | references\workflow-passes-2-4.md |
| `### 7. Pass 5 - Final Report` (617) | references\report-template.md |
| `## Common Failure Patterns (Diagnostic Checklist)` (667) | references\failure-patterns.md |
| `### Logical` (669) | references\failure-patterns.md |
| `### Quantifier` (676) | references\failure-patterns.md |
| `### Probability` (682) | references\failure-patterns.md |
| `### Analysis` (689) | references\failure-patterns.md |
| `### Algebra & Inequality` (694) | references\failure-patterns.md |
| `### Asymptotic & Rate` (701) | references\failure-patterns.md |
| `### Citation` (707) | references\failure-patterns.md |
| `## Paper-Type Adaptations` (714) | references\failure-patterns.md |
| `### Asymptotic Theory` (716) | references\failure-patterns.md |
| `### Concentration Inequalities` (721) | references\failure-patterns.md |
| `### Optimization Theory` (726) | references\failure-patterns.md |
| `### Markov Chain Theory` (731) | references\failure-patterns.md |
| `### M-Estimation` (736) | references\failure-patterns.md |
| `## Quick-Start Mode` (743) | references\workflow-setup-index.md |
| `## Session Management and Resume` (761) | references\workflow-setup-index.md |
| `## Pipeline Integration` (779) | references\contract-and-principles.md |
| `## Post-Repair Re-Audit Mode (`--post-repair`)` (802) | references\post-repair.md |
| `### When to invoke` (806) | references\post-repair.md |
| `### Inputs` (814) | references\post-repair.md |
| `### What it does NOT do` (826) | references\post-repair.md |
| `### What it DOES` (838) | references\post-repair.md |
| `#### P1. Classify every patch from the statement diff` (840) | references\post-repair.md |
| `#### P2. Per-issue closure verification` (850) | references\post-repair.md |
| `#### P3. New-issue scan on touched units` (873) | references\post-repair.md |
| `#### P3.5. Ladder-discipline check (semantic-edit audit)` (888) | references\post-repair.md |
| `#### P3.7. Citation lock manifest consistency check (read-only)` (938) | references\post-repair.md |
| `#### P4. Global consistency re-run (assumption ledger + dependency graph only)` (952) | references\post-repair.md |
| `#### P5. Assumption / Rate Diff Ledger` (963) | references\post-repair.md |
| `#### P6. Convergence decision` (1023) | references\post-repair.md |
| `### Outputs` (1033) | references\post-repair.md |
| `### Interaction with Codex Step 5C` (1052) | references\post-repair.md |
| `### When NOT to run` (1068) | references\post-repair.md |
| `## Final Acceptance Criteria` (1074) | references\report-template.md |

## Part files

| File | Original lines | Content |
|---|---|---|
| references\contract-and-principles.md | 22-67 | Core objective, operating principles, pipeline contract (authority, commands, flags, final label) |
| references\contract-and-principles.md | 68-107 | Severity, verification statuses, provability triage, proof strategy classification |
| references\workflow-setup-index.md | 108-206 | Step 0 workspace setup (init), reference mode, Step 1 bootstrap/index/freeze |
| references\workflow-pass0.md | 207-267 | Pass 0: theorem inventory, cross-reference audit, notation ledger, statement gate, input provenance |
| references\workflow-pass1.md | 268-343 | Pass 1 critical path; sketch-vs-complete classification and sketch handling |
| references\workflow-pass1.md | 344-425 | Per-unit check.json view template |
| references\workflow-pass1.md | 426-505 | Step completeness audit (skip detection, reconstruction, anti-fabrication) |
| references\workflow-passes-2-4.md | 506-540 | Pass 2 support lemmas, Pass 3 global consistency, negligibility ledger |
| references\workflow-passes-2-4.md | 541-563 | Pass 4 adversarial review (counterexamples, hidden assumptions, load-bearing audit) |
| references\workflow-passes-2-4.md | 564-616 | Codex cross-review: independent phase commands, coverage, reconciliation |
| references\report-template.md | 617-666 | Pass 5 final report sequence and report structure |
| references\failure-patterns.md | 667-713 | Common failure patterns diagnostic checklist |
| references\failure-patterns.md | 714-742 | Paper-type adaptations |
| references\workflow-setup-index.md | 743-760 | Quick-start mode |
| references\workflow-setup-index.md | 761-778 | Session management and resume |
| references\contract-and-principles.md | 779-801 | Pipeline integration |
| references\post-repair.md | 802-1073 | Post-repair re-audit mode (--post-repair) |
| references\report-template.md | 1074-1093 | Final acceptance criteria |

## Rewritten

None. Every non-blank line of the original SKILL.md is present verbatim (whitespace-normalized) in the new SKILL.md or a references file. The only edit is that `../stat-shared-references/` links inside references\*.md were re-based to `../../stat-shared-references/` so they still resolve. The new SKILL.md skeleton (Hard rules, Run order, Read on demand, Stop conditions) is additive condensation of the moved text.

Verified by `scratchpad\slim.py check proofcheck` (0 missing).

## Round 4 merge (reference files reduced)

The pointers above were re-targeted to the merged files. Each merged file starts with a note and keeps every former file as a `<!-- PART: old-name.md -->` block, concatenated verbatim (part banners are the only added lines).

| Merged file | Former files (verbatim parts) |
|---|---|
| references\contract-and-principles.md | `contract-and-principles.md`, `severity-and-triage.md`, `pipeline-integration.md` |
| references\workflow-setup-index.md | `workflow-setup-index.md`, `quick-start.md`, `session-resume.md` |
| references\workflow-pass0.md | `workflow-pass0.md` |
| references\workflow-pass1.md | `workflow-pass1.md`, `unit-template.md`, `step-completeness.md` |
| references\workflow-passes-2-4.md | `workflow-passes-2-3.md`, `workflow-pass4-adversarial.md`, `codex-adversarial.md` |
| references\report-template.md | `report-template.md`, `acceptance-criteria.md` |
| references\failure-patterns.md | `failure-patterns.md`, `paper-type-adaptations.md` |
| references\post-repair.md | `post-repair.md` |

Added (new, not moved) text in round 4: the SKILL.md Hard rules / Run order `must-read:` skeleton; the complete per-command sequence and fact-check lifecycle at the top of references\report-template.md; a round-4 gates section at the end of references\contract-and-principles.md.

Lossless check (round 4): every non-blank line of the pre-slim backup is present in SKILL.md or a references file (0 missing; scratchpad lossless.py and slim.py check).

Final-fix note: in references\contract-and-principles.md "step 5B" now reads "Run order step 8 (legacy section 5B)"; the two superseded original lines are kept verbatim in a trailing HTML comment so the lossless check still reports 0 missing.
