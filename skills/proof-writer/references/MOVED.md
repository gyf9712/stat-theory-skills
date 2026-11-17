# MOVED: where every original `proof-writer\SKILL.md` section went

Original backup: `_plans\backup\proof-writer_SKILL_before_slim.md` (343 lines).

| Original heading (line) | New location |
|---|---|
| `# Proof Write: Rigorous Theorem / Lemma Drafting` (9) | SKILL.md (kept in place) |
| `## Constants` (24) | references\constants-and-goal.md |
| `## Context: $ARGUMENTS` (37) | SKILL.md (kept in place) |
| `## Goal` (39) | references\constants-and-goal.md |
| `## Workflow` (49) | references\workflow-steps.md |
| `### 1. Gather context` (51) | references\workflow-steps.md |
| `### 2. Normalize the claim` (58) | references\workflow-steps.md |
| `### 3. Feasibility triage` (83) | references\workflow-steps.md |
| `### 4. Locate the verification target and bottleneck` (90) | references\workflow-steps.md |
| `### 5. Build the dependency map and raise obligations` (116) | references\workflow-steps.md |
| `### 6. Construct the proof, closing every obligation` (129) | references\proof-construction.md |
| `### 7. Verify and lint` (155) | references\proof-construction.md |
| `## Termination Rule (the one invariant)` (175) | references\constants-and-goal.md |
| `## The Obligation Ledger (core mechanism)` (201) | references\proof-construction.md |
| `## Required File Structure` (249) | references\package-template.md |
| `## Chat Response` (329) | references\constants-and-goal.md |
| `## Key Rules` (335) | references\constants-and-goal.md |

## Part files

| File | Original lines | Content |
|---|---|---|
| references\constants-and-goal.md | 17-48 | Unit of completion, constants, goal |
| references\workflow-steps.md | 49-89 | Workflow steps 1-3: gather context, normalize claim, feasibility triage |
| references\workflow-steps.md | 90-128 | Workflow steps 4-5: verification target/bottleneck, dependency map and obligations |
| references\proof-construction.md | 129-154 | Workflow step 6: construct the proof, Big Four register |
| references\proof-construction.md | 155-174 | Workflow step 7: verify and lint |
| references\constants-and-goal.md | 175-200 | Termination rule |
| references\proof-construction.md | 201-248 | The obligation ledger |
| references\package-template.md | 249-328 | Required file structure (package template) |
| references\constants-and-goal.md | 329-343 | Chat response and key rules |

## Rewritten

None. Every non-blank line of the original SKILL.md is present verbatim (whitespace-normalized) in the new SKILL.md or a references file. The only edit is that `../stat-shared-references/` links inside references\*.md were re-based to `../../stat-shared-references/` so they still resolve. The new SKILL.md skeleton (Hard rules, Run order, Read on demand, Stop conditions) is additive condensation of the moved text.

Verified by `scratchpad\slim.py check proof-writer` (0 missing).

## Round 4 merge (reference files reduced)

The pointers above were re-targeted to the merged files. Each merged file starts with a note and keeps every former file as a `<!-- PART: old-name.md -->` block, concatenated verbatim (part banners are the only added lines).

| Merged file | Former files (verbatim parts) |
|---|---|
| references\constants-and-goal.md | `constants-and-goal.md`, `termination-rule.md`, `chat-response-and-key-rules.md` |
| references\workflow-steps.md | `workflow-steps-1-3.md`, `strategy-selection.md` |
| references\proof-construction.md | `proof-construction.md`, `obligation-ledger.md`, `verification-checks.md` |
| references\package-template.md | `package-template.md` |

Added (new, not moved) text in round 4: the SKILL.md Hard rules / Run order `must-read:` skeleton.

Lossless check (round 4): every non-blank line of the pre-slim backup is present in SKILL.md or a references file (0 missing; scratchpad lossless.py and slim.py check).
