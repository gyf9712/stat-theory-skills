# Repair plan, patches/BibTeX/apply, output summary

> Merged reference file: the parts below are the former `repair-plan-template.md`, `patches-and-apply.md`, `output-summary.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: repair-plan-template.md -->

## 5. Assemble Repair Plan

For each issue, select the best candidate and write the repair specification as a legacy proposal
(`repair-record`, which would store it as the `repair` record, is not yet implemented in the CLI).
Contract of the proposal:

```markdown
## Repair: {ID} — {unit and issue}

### Selected Strategy: Candidate {X} ({repair class}, ladder level L{n})
### Reason for Selection
[why this candidate over the others, in ladder terms]
### Mathematical Fix
[the new lemma or corrected step, stated precisely]
### Literature Support
| # | Reference | Venue/Tier | Credibility | What it provides | BibTeX key |
### LaTeX Patch
Reference mode: [A / B]; location: [file, anchor]
[the patch, respecting the recorded reference mode]
### Repair Provability Status
[PROVABLE AS STATED / PROVABLE AFTER WEAKENING / NOT CURRENTLY JUSTIFIED]
### Proof Strategy for New Content
### Downstream Verification Checklist
- [ ] [each dependent unit: what changes, or "no change needed"]
### Residual Obligations
[Anything this repair does not close is an OPEN obligation with an owner and one of
three dispositions: a blockage, a propagation task, or a claim downgrade. This is not
a catch-all notes field — an unresolved point recorded without one of those three
dispositions is an incomplete repair.]
```

A worked, filled specimen in both reference modes:
`../../stat-shared-references/examples/repair-specification-example.md`.

Patch rule of thumb: a patch referencing only its own file uses `\ref{}`; a patch
crossing main ↔ supplement uses a hard-coded number, and a new supplement lemma gets an
S-prefixed label whose assigned number is recorded for later main-text patches.

---


<!-- Moved verbatim from SKILL.md (pre-slim) lines 535-626; relative ../ links re-based for references/ -->
## 7. Write Master Repair Plan + Bibliography

### 7A: REPAIR_PLAN.md

Generate `REPAIR_PLAN.md` as a **view** of `audit/07_repairs/repairs.json` (counts and tables come from the CLI, not from typing; the per-issue repair files remain canonical):

```markdown
# Repair Plan: [Paper Title]

Generated from /proofcheck audit on [date].

## Executive Summary
- Total issues found: N
- Repairable issues: M
- Repairs requiring new literature: K
- New references needed: R
- Main theorem status after repair: [Preserved / Weakened to ...]
- Convergence status: [NOT YET RE-AUDITED / CONVERGED / NOT CONVERGED]

## Repair Priority Order

Execute repairs in this order (respects dependency DAG):

### Phase 1: Foundation Repairs (do first)
| Issue | Unit | Repair Class | Strategy | New refs needed |
|-------|------|-------------|----------|-----------------|

### Phase 2: Critical Path Repairs
| ... |

### Phase 3: Support Repairs
| ... |

## Repair Ladder Summary

Insert the `## Repair Ladder Summary` table per the schema in `../../stat-shared-references/proof-closure-machinery.md`. One row per issue with columns: Issue ID, Unit, Chosen repair class, Chosen ladder level, Claim preserved?, Assumptions preserved?, Escalation justified?, Pointer to per-issue defense.

## Per-Issue Repair Specifications

Link to each `audit/07_repairs/<issue-id>/repair.json` (view `repair.md`) file. Each repair file contains a `Repair Ladder Defense` block per the schema in `proof-closure-machinery.md`.

## Repair Closure Matrix

Insert the `## Repair Closure Matrix` table per the schema in `proof-closure-machinery.md`. Every issue from `issues.json` (view `issue_log_md`) must have a row (closure-matrix completeness rule).

## Weaken-Claim Change Log

The canonical Weaken-Claim Change Log row lives in the per-issue repair file (schema in `../../stat-shared-references/proof-closure-machinery.md`). This view lists each row's pointer (issue ID, patch ID) and repeats nothing independently. **MANDATORY** if any repair is class `Weaken-Claim` or any Fix-Constants / Fix-Quantifiers patch changes a statement, rate, or quantifier (L5). A row is required even when there is exactly one such repair.

## Assumption-Extension Change Log

The per-issue repair file (not the master REPAIR_PLAN.md) holds the canonical Assumption-Extension Change Log block per the schema in `proof-closure-machinery.md`. **MANDATORY** if any repair is class `Add-Assumption` (ladder L4). The master plan's Repair Ladder Summary row points to the per-issue file's Change Log entry.

## New References Summary

| # | Key | Full citation | Venue | Tier | Credibility | Supports repair of | Verified? | Cache reference |
|---|-----|--------------|-------|------|-------------|-------------------|-----------|----------------|

Each row's `Cache reference` resolves to a `paper:<bibkey>#<result_id>` entry per `literature-cache-protocol.md`. The lock manifest at `papers/<project>/cited_results.lock.md` records the citation purpose and verification level used at decision time.

## Reference Quality Summary

- T1 (Gold Standard) references: X / Y total
- T2 (Strong) references: _
- T3 (Supplementary / preprint): _ ← flag each with ⚠ if used
- Self-proved lemmas (no external ref): _

## Consistency Verification

- [ ] Assumption matrix: no contradictions
- [ ] Rate propagation: main theorem rate preserved (or, if not, documented in Weaken-Claim Change Log)
- [ ] New references: mutually compatible
- [ ] New references: all T1/T2 venue verified (no predatory journals)
- [ ] T3 preprint references: cited theorems independently verified
- [ ] Downstream units: all re-verified after repair (via post-repair audit)
- [ ] Repair Closure Matrix is complete (every original issue has a row)
- [ ] Weaken-Claim Change Log is complete (every L5 repair, including statement-changing Fix-Constants / Fix-Quantifiers, has a row in its per-issue file + propagation patches)
- [ ] Assumption-Extension Change Log is complete (every Add-Assumption repair has a row in its per-issue file)
- [ ] Every per-issue repair file has a Repair Ladder Defense block (L4/L5 include Phase A Exhaustion Record + Phase B Justification + Semantic-Edit Log Pointer)

## Residual Issues (cannot repair without major rework)

| Issue | Why unrepairable | Impact |

## Hard-Gate Completion Rule

The full Hard-Gate Completion Rule (9 conditions) lives in `../../stat-shared-references/proof-closure-machinery.md`. Headline conditions:

- Every issue has a terminal closure row; no S0/S1 repair has a `TIMEOUT`, `PENDING` or `ERROR` stress test (any `error_code`) or (under submission assurance) a `NOT_RUN` one; every Weaken-Claim and Add-Assumption repair has its mandatory Change Log entry; outstanding sketches = 0; every P0/P1 repair passed the per-repair Codex stress-test (per `../../stat-shared-references/codex-protocol.md`); the Consistency Verification checklist is fully checked.
- **If the original audit contained any S0 or S1 issue**: `/proofcheck --post-repair` has been invoked AND `audit/08_post_repair/CONVERGENCE_VERDICT` (json, view md) reports `CONVERGED` after a fresh `medium` convergence review AND `RE-AUDIT_REPORT.md` records the terminal state `CONVERGED` (the diff-ledger and lock-row checks hold too). HARD GATE.
- **If the original audit contained only S2 and S3 issues**: `--post-repair` is strongly recommended; the executive summary states `Convergence status: NOT YET RE-AUDITED (S2/S3-only)`.

---

<!-- PART: patches-and-apply.md -->

### 7B: Generate BibTeX Entries

Propose new references in `audit/07_repairs/repair_references.bib` (a proposal file; merged into the
paper's `.bib` only after the gate below). Every entry must pass DOI/Crossref/arXiv resolution
(offline format and cache checks by default, `--online` as explicit opt-in, results cached with hash and
timestamp; a network failure leaves the entry `NOT_CHECKED`, not "false") and a `/citation-audit` pass.
The entry below is purely illustrative of the format; it carries no verification claim:

```bibtex
% References added to support proof repairs
% Generated by /proof-repair on [date]

@book{boyd2004convex,
  title={Convex Optimization},
  author={Boyd, Stephen and Vandenberghe, Lieven},
  year={2004},
  publisher={Cambridge University Press}
}
```

### 7C: Generate LaTeX Patch Summary

`audit/07_repairs/patches.json` is canonical; `PATCHES.md` is its generated view: the recorded reference
mode, then one entry per patch in apply order. Per patch: patch ID, issue ID, target file, insertion
anchor and preimage hash, any new label and its assigned display number (record it - later patches cite
that number), the cross-file references it contains, the `proof_package_sha256` it is bound to, the
`semantic_change` class (decided by the statement diff), a **pointer to the change log row in the
per-issue repair file** (L4/L5 patches), the downstream units to re-audit, and the LaTeX block itself.
`PATCHES.md` carries no change-log table of its own; the re-audit reads the per-issue file.

**Pre-patch validation (all four must hold before the patch is final):**

1. Every `\ref{}` / `\eqref{}` / `\cref{}` inside a patch resolves to a `\label{}` in the
   *same* file. Otherwise convert it to a hard-coded reference.
2. Every cross-file reference is a hard-coded number, never a `\ref{}`.
3. Supplement numbering stays consistent: new supplement objects get S-prefixed display
   numbers, and assigned numbers are tracked across patches so the master plan agrees
   with itself.
4. `\cite{}` needs no special handling - the `.bib` is shared, so citations work in both
   files; only mathematical-object references are mode-sensitive. New `.bib` entries must have passed the 7B gate.

Renumbering discipline when a patch shifts later numbers:
`../../stat-shared-references/reference-mode-protocol.md`. Re-run `proofaudit index` after
patching; a new `cross_file_ref_leak` is a patch defect.

### 7D: Applying patches (`--apply`) - not available

`--apply` fails fast: this release cannot apply a patch, because `patch-check`, `patch-apply` and
`snapshot-restore` are not yet implemented in the CLI. Respond to `--apply` (or `--auto-repair`) with
that message and stop; do not edit the paper by hand, do not run an emulation, and do not print a
command line for it. The author applies the proposed LaTeX blocks manually, after which
`/proofcheck` re-freezes the sources (`freeze --new-revision`), `diff` and `invalidate` give the semantic
diff and the transitive invalidation set, and `/proofcheck --post-repair` is required for any non-empty
semantic diff. When the commands exist, this section will be rewritten from their `--help`.

---

---

<!-- PART: output-summary.md -->

## Output Summary

When complete, report to user:

```
Repair plan generated for [Paper].

Issues addressed: X / Y total
├── P0 (critical): A repaired, B residual
├── P1 (important): C repaired
└── P2 (minor): D repaired

New literature found: N papers
├── T1 Gold (AoS/JASA/Biometrika/JRSS-B/Econometrica/NeurIPS/ICML/JMLR/textbooks): K
├── T2 Strong (EJS/Bernoulli/AAAI/KDD/IEEE-IT): M
├── T3 Supplementary (arXiv preprints): J ← ⚠ if any
└── Self-proved (no external ref): L

Files created (CLI-written; the Markdown files are generated views):
├── audit/07_repairs/repairs.json (+ REPAIR_PLAN.md) — master repair roadmap
├── audit/07_repairs/patches.json (+ PATCHES.md) — ordered LaTeX modifications, bound to proof packages
├── audit/07_repairs/<issue-id>/ — repair.json, proof_package.md, patch.diff per issue
├── audit/07_repairs/repair_references.bib — proposed BibTeX entries (after the 7B gate)
└── stress-test call table (thread ids, states) — a section of each per-issue repair proposal

Next steps:
  1. Review REPAIR_PLAN.md — accept/reject each repair, verify the
     Repair Closure Matrix and the per-issue change logs are complete
  2. Apply the proposed patches by hand (this release has no apply command; see 7D),
     then re-freeze and run the diff/invalidate steps of /proofcheck
  3. Convergence test (REQUIRED if any S0/S1 issue existed, or any patch has a
     non-empty semantic diff): /proofcheck --post-repair <workspace>
     -> produces audit/08_post_repair/CONVERGENCE_VERDICT (fresh medium review)
     -> REPAIR_PLAN.md cannot be marked complete until the verdict is CONVERGED
  4. If re-audit reports NOT CONVERGED — RE-REPAIR REQUIRED:
     /proof-repair --from-reaudit <workspace>
     then re-run step 3. Max 2 cycles; after that, downgrade affected
     theorems to NOT CURRENTLY JUSTIFIED.
```
