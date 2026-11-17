# MOVED: proof-repair

Pre-slim original: `C:\Users\yguo12\.claude\skills\_plans\backup\proof-repair_SKILL_before_slim.md` (824 lines).
Moved text is verbatim except relative `../` links re-based to `../../` (references/ is one level deeper).

## Original heading -> new file

| Original line | Heading | New location |
|---|---|---|
| 16 | `# Proof-Repair — Literature-Backed Repair Plans for Mathematical Proofs` | references/pipeline-and-authority.md |
| 41 | `## Authority, Write Boundary, Commands` | references/pipeline-and-authority.md |
| 89 | `## Context: $ARGUMENTS` | references/pipeline-and-authority.md |
| 93 | `## 0. Locate Inputs` | references/pipeline-and-authority.md |
| 120 | `### 0B. Detect Reference Mode (HARD GATE before any LaTeX patch)` | references/pipeline-and-authority.md |
| 136 | `## 1. Issue Triage & Repair Classification` | references/triage-and-classes.md |
| 150 | `### Repair Classes (choose one per issue)` | references/triage-and-classes.md |
| 166 | `### Expand-Sketch-to-Proof (SKETCH-ONLY / PARTIAL-SKETCH units)` | references/triage-and-classes.md |
| 197 | `### Fill-Skipped-Steps repair workflow (special handling)` | references/triage-and-classes.md |
| 224 | `### Priority Rules` | references/triage-and-classes.md |
| 235 | `## 2. Dependency Impact Analysis` | references/impact-analysis.md |
| 261 | `## 3. Enforce the Repair Priority Ladder (HARD GATE)` | references/triage-and-classes.md |
| 278 | `## 3B. Generate Candidate Repairs (per issue)` | references/triage-and-classes.md |
| 299 | `### Repair Quality Criteria` | references/triage-and-classes.md |
| 308 | `### Feasibility Triage per Candidate (from /proof-writer methodology)` | references/triage-and-classes.md |
| 325 | `### Mandatory output blocks per candidate` | references/triage-and-classes.md |
| 335 | `### Proof Strategy Selection for Repairs` | references/triage-and-classes.md |
| 352 | `## 4. Literature Search for Repair Support` | references/literature.md |
| 389 | `## 5. Assemble Repair Plan` | references/repair-plan-template.md |
| 429 | `## 5B. Write Complete Repaired Proofs (the only place `/proof-writer` runs)` | references/writer-handoff.md |
| 468 | `### 5C. Codex Stress-Test of Repairs` | references/writer-handoff.md |
| 491 | `## 6. Cross-Repair Consistency Check` | references/impact-analysis.md |
| 495 | `### 6A: Assumption Consistency Matrix` | references/impact-analysis.md |
| 508 | `### 6B: Rate/Constant Propagation Check` | references/impact-analysis.md |
| 515 | `### 6C: New Reference Compatibility & Quality Gate` | references/impact-analysis.md |
| 535 | `## 7. Write Master Repair Plan + Bibliography` | references/repair-plan-template.md |
| 537 | `### 7A: REPAIR_PLAN.md` | references/repair-plan-template.md |

## Rewritten (deliberately replaced by the SKILL.md skeleton; original text kept in the backup)

Original lines (pre-slim numbering) whose exact text does not appear in the new SKILL.md or references:

## Round 4 merge (reference files reduced)

The pointers above were re-targeted to the merged files. Each merged file starts with a note and keeps every former file as a `<!-- PART: old-name.md -->` block, concatenated verbatim (part banners are the only added lines).

| Merged file | Former files (verbatim parts) |
|---|---|
| references\pipeline-and-authority.md | `pipeline-and-authority.md`, `locate-inputs.md`, `modes.md` |
| references\triage-and-classes.md | `triage-and-classes.md`, `expand-sketch.md`, `candidates.md` |
| references\impact-analysis.md | `impact-analysis.md`, `consistency-check.md` |
| references\literature.md | `literature.md` |
| references\repair-plan-template.md | `repair-plan-template.md`, `patches-and-apply.md`, `output-summary.md` |
| references\writer-handoff.md | `writer-handoff.md`, `stress-test.md` |
| references\post-repair.md | `post-repair.md` |

Added (new, not moved) text in round 4: the SKILL.md Hard rules / Run order `must-read:` skeleton; MVP branch notes appended to references\pipeline-and-authority.md and references\writer-handoff.md (proposal-only; no writer output into the repair-record directory), and a wording note that `diff-record` is the last source-sensitive step.

Lossless check (round 4): every non-blank line of the pre-slim backup is present in SKILL.md or a references file (0 missing; scratchpad lossless.py and slim.py check).

Final-fix note: the MVP proposal-only warning is now also at the TOP of references\writer-handoff.md (the round-4 tail section is kept). Navigation wording: "step 5B" in SKILL.md now reads "Run order step 8 (legacy section 5B)"; 5C is Run order step 9.
