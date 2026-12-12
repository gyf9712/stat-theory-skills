# Contract, principles, severity and triage, pipeline integration

> Merged reference file: the parts below are the former `contract-and-principles.md`, `severity-and-triage.md`, `pipeline-integration.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: contract-and-principles.md -->

## Core Objective

> Given the paper's stated assumptions, definitions, and cited results, does each claimed theorem follow with the stated constants, rates, quantifiers, probability levels, domains, and edge cases?

**Goal**: Find correctness issues — NOT summarize the proof. Never silently repair proofs.

---

## Operating Principles

1. **Evidence First**: Every conclusion cites exact page/section/equation/line numbers. No vague references.
2. **Small Proof Units**: One definition, one lemma, one proof at a time. Never verify 20+ pages at once.
3. **Separate Facts/Inferences/Suspicions**: Verified (checked + referenced), Inferred (likely but unchecked), Suspect (possible gap).
4. **No Silent Repairs**: If proof proves B but claims A, record the mismatch explicitly.
5. **Human Owns Final Judgment**: Agent indexes, cross-checks, and reconstructs. Human reviews all S0/S1 issues.

## Pipeline Contract (v2 engine)

This skill is the **sole orchestrator and owner of the final report**. `/proof-checker` is a read-only
cross-model deep-review worker you may call per result or cluster; `/proof-repair` and `/proof-writer`
run only after the audit is final. Vocabulary: `../../stat-shared-references/proof-audit-schema.md`;
workflow, roles, state: `../../stat-shared-references/proof-audit-protocol.md`; Codex calls:
`../../stat-shared-references/proof-review-protocol.md`. Those three files win over any wording below.

- **Authority.** This skill has no Write/Edit tool. By agreement, authority files (`audit/state/*`,
  `audit/01-08`, `PROOF_AUDIT.json`) and paper source are written only by the `proofaudit` CLI: that
  is an **agreed single entry point, not an OS-enforced boundary** (this skill's `Bash(*)` could still
  write a file, and a direct edit is detected afterwards by the event hash chain, not prevented).
  **Trust model.** This is a cooperative, honest-executor audit: there is no broker and no provider signature, `Bash(*)`/`Write`/`Edit` remain available, and the review receipt and trace are produced by the executor (status `SELF_ATTESTED_TRACE_BOUND`, not provider-verified). A submission `PASS` is therefore NOT tamper-resistant; it says every gate holds for an executor that follows the protocol. Never write otherwise in the report. Every mutating command runs an integrity preflight (event chain plus recorded authority-file hashes) and exits 3 on a mismatch; only a human runs the two-step `repair-integrity`.
  Any LLM output (your own structured proposals, sub-agent shards, Codex responses) goes to
  `audit/inbox/` through `capture --stdin` and enters the audit only through `record`. Nothing reads
  `audit/inbox/` downstream.
- **Commands.** `SKILLS_DIR = C:\Users\yguo12\.claude\skills`. In prose, `proofaudit <sub>` means the
  full line
  `uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" <sub>`;
  code blocks spell it out. Never use bare `python` (Microsoft Store stub) or script paths relative to
  this file. Every `--workspace` is an absolute path.
- **Flags.** There is no engine switch: `--engine` is not yet implemented in the CLI, so do not pass
  it (the legacy path cannot reach `AUDIT_PASS`, see protocol 2.1). `--assurance draft|submission` (the CLI default is `draft`; pass `submission`
  explicitly for a submission-grade audit, which also needs `--anchor ABS` or an explicit `--accept-no-anchor` at
  `init`; `draft` allows a recorded user waiver of a mandatory Codex review). `--online` opts in to DOI/Crossref lookups (default
  offline). `--auto-repair` is an explicit user opt-in; absent it the audit stops at the final report.
  `--resume` continues from `proofaudit resume`.
- **Final label.** A passing result is `AUDIT_PASS (non-formal)`; this pipeline never claims formal
  verification.

---

<!-- PART: severity-and-triage.md -->

## Severity, Verification Statuses, and Provability Triage

S0-S3 is the only severity scale. It is **computed** by the CLI from Axis A (proof status) and Axis B
(impact) and the dependency graph; you propose the axes, not the level. The Axis x Axis table, the legacy
mapping (`FATAL/CRITICAL/MAJOR/MINOR` and `proof_index` `CRITICAL/HIGH/MEDIUM/LOW`), the
responsibility dimension, the failure-certificate rule, the five verification statuses
(`Verified / Conditionally verified / Gap found / Incorrect / Not checked`, no "Unclear"), the sketch
class, and the provability triage are all in `../../stat-shared-references/proof-audit-schema.md`
(sections 2-4); the repair-side schemas are in `../../stat-shared-references/proof-closure-machinery.md`.

Operational notes for this skill:

- Propose axes when you record an issue (Pass 1-4). The CLI returns the severity; a submitted severity
  that disagrees is rejected.
- **S0, S1 and any INVALID issue need a failure certificate** (explicit counterexample, failing step
  with premise / claimed conclusion / invalid rule, unmet theorem hypothesis, cycle path, or statement
  diff). Without one the issue is `CANDIDATE` or `SUSPECT`, and the result stays `UNFINISHED`.
  Floating-point or random evidence is only ever a `CANDIDATE`.
- Apply the provability triage at the start of each unit's deep check (before Pass 1 step-by-step
  verification) and store it in the unit's `check.json`.
- The report's counts and tables are produced by `report-data`, not typed.

## Proof Strategy Classification (per unit)

Identify the proof technique BEFORE step-by-step checking — different strategies have
different failure modes:

| Strategy | Common failure modes to watch |
|----------|-------------------------------|
| Direct | Missing case, unjustified step, wrong inequality direction |
| Contradiction | Negation error, unconsidered third case, vacuous hypothesis |
| Induction | Missing base case, hypothesis used outside valid range, wrong induction variable |
| Construction | Object may not satisfy all requirements, uniqueness not checked |
| Reduction to known result | Cited result used outside its conditions, notation mismatch |
| Coupling / probabilistic | Independence assumed, coupling fails at boundary, measurability |
| Optimization / variational | Existence of minimizer, local vs global, compactness missing |
| Epsilon-delta / approximation | Quantifier order, uniformity, limit exchange |

---

---

<!-- PART: pipeline-integration.md -->

## Pipeline Integration

```
/proofcheck  ->  (explicit user request)  /proof-repair  ->  /proofcheck --post-repair
 Audit, final report,    designs repairs; calls /proof-writer     Delta audit + fresh medium
 baseline snapshot       in Run order step 8 (legacy section 5B); patch-apply via CLI  convergence review
```

- `/proof-writer` is **not** a pipeline step of its own: it runs only inside `/proof-repair` Run order step 8 (legacy section 5B). Any
  proof-writer output produced after a `CONVERGED` verdict forces a new `--post-repair`.
- Sketch units, blockage reports, `Candidate literature` hints, and the provability triage in the
  audit feed `/proof-repair` Step 1 as **hints**; the triage-to-repair-class mapping is not binding
  (the repair ladder decides, and a statement/rate/quantifier change is L5 whatever the class is
  called).
- `/proof-checker` may be called at any time on one result or cluster in the same workspace.
- After patches are applied, `--post-repair` is the convergence test (below).

```
/proofcheck C:\abs\paper-root\paper.tex                       # full audit + final report + PROOF_AUDIT.json
/proof-repair C:\abs\paper-root                               # explicit; may call /proof-writer internally
/proofcheck --post-repair C:\abs\paper-root                   # convergence test
```

---

<!-- PART: round-4 additions (new text, not moved) -->

## Round 4 gates: assurance, main labels, repair-integrity

- Assurance never rises ad hoc: `finalize-audit --assurance` cannot exceed the run's `assurance`. To go from `draft` to `submission` run `set-assurance --to submission --anchor ABS` or `set-assurance --to submission --accept-no-anchor`; it refuses unless every consumed `evidence-run` receipt was human-approved.
- Main labels (`init --main-label`) are frozen before any issue or review is recorded. If one is added later the CLI mechanically recomputes the impact of every open issue (`impact_basis_sha256`): an S0/S1 that loses its evidence gate drops to `SUSPECT`, the unit goes `STALE`, and the submission gate rejects stale impact bases. Do not re-grade by hand.
- `repair-integrity` never rebaselines semantic files (issues, inputs, RESULTS, statements, review calls, local checks, manifests). Allowed: restore the recorded bytes, confirm a quarantine with no artifact discrepancy, or `--invalidate-all --reviewed-diff-sha256 HASH` (every auditable unit becomes `STALE`, then refreeze and re-review).
- Reviewer prompt templates are pinned by the release-approved template manifest (`approved_template_sha256`); a changed template needs an explicit manifest update (`templates --update-manifest`, a release step, refused while `PROOFAUDIT_AUDIT_ACTIVE=1`; proofcheck sets nothing by itself, so during an audit nobody should refresh the manifest).
- Scope discipline: one lemma/result at a time; never verify 20+ pages in a single review. Mechanisms only: no Lean or formalization (project decision), the label stays `AUDIT_PASS (non-formal)`.

<!-- legacy wording kept verbatim for losslessness (superseded navigation: "step 5B" now reads "Run order step 8 (legacy section 5B)" above):
 baseline snapshot       inside its step 5B; patch-apply via CLI  convergence review
- `/proof-writer` is **not** a pipeline step of its own: it runs only inside `/proof-repair` step 5B. Any
-->
