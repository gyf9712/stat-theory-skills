# Setup, bootstrap, quick start, session resume

> Merged reference file: the parts below are the former `workflow-setup-index.md`, `quick-start.md`, `session-resume.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: workflow-setup-index.md -->

## Workflow

### 0. Setup Workspace

Parse `$ARGUMENTS`: a `.tex` file, a directory (look for `paper.tex` inside it), or a paper name.
Resolve every path to an **absolute** path first (PowerShell `Resolve-Path`); do not derive names with
`basename`, and do not depend on the working directory.

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" init --workspace "C:\abs\paper-root" --main "C:\abs\paper-root\paper.tex" --supplement "C:\abs\paper-root\supplement.tex" --supplement-mode separate-self-contained --assurance submission --anchor "C:\abs\anchors\paper-anchor.jsonl" --main-label thm:main
```

`--assurance submission` demands an external anchor file OUTSIDE the workspace (`--anchor ABS` or env
`PROOFAUDIT_ANCHOR`): it is recorded as `anchor_required`, every later mutating command must pass the same
`--anchor`, and the submission gates need the anchor at the current event head (re-run `anchor write` after
`finalize-audit` / `export`). Without an anchor `init` fails unless the user accepts the weaker audit with
`--accept-no-anchor`, which records `anchor_waived: true` and prints "no external anchor; detects
accidental/naive edits only" in `FINAL_MANIFEST.json` and `PROOF_AUDIT.json`. `--main-label LABEL`
(repeatable, also on `freeze`) registers a headline lemma or proposition as a main result; it must name an
auditable unit. `freeze` is strict about the `proof_index.py` cross-check under submission
(`--no-strict-crosscheck` turns that off).

`init` creates only the directories listed in `dirs_created_by_init` of `artifact-paths.json`
(`inbox`, `state_dir`, `reviews_dir`, `snapshots_dir`, `index_dir`, `statements_dir`), the run record
and an empty state; the other `audit/` directories (`02_ledgers` ... `08_post_repair`) are created on
demand by the first command that writes into them. Omit `--supplement` for a single-file paper. `--supplement-mode` is one of
`separate-self-contained`, `linked-appendix`, `none`; set it from the user's submission format (do not
default to the two-file value for a single-file paper). Re-entering an existing workspace: run
`proofaudit resume --workspace ABS` and continue from the phase it returns.

#### Reference mode (one-file vs two-file submission)

- **Mode A: single-file** - one .tex compiles to one PDF (arXiv, NeurIPS/ICML).
- **Mode B: two-file** - `paper.tex` + `supplement.tex` compile separately (typical for JASA, AoS,
  JRSS-B, Biometrika, Econometrica, JBES, JOE).

Detection and the cross-file `\ref` rule live in
`../../stat-shared-references/reference-mode-protocol.md`. The `index` step below reports the mode;
confirm it with the user when the files are ambiguous. It is recorded in the generated `CHECK_PLAN`
(logical name) as `Mode`, `Files`, and, for Mode B, "hard-coded numbers (for example Lemma S.3), not
`\ref` across files". The mode drives the cross-reference audit in Pass 0.

### 1. Bootstrap - Architecture, Index, Freeze

Read the paper and extract the proof architecture. Do NOT check any proofs yet — only map the terrain.

#### 1A. Extract Proof Architecture (narrative slot of the generated CHECK_PLAN, Part A)

Read these sections of the LaTeX source:
1. **Introduction** — contributions subsection, look for TikZ dependency diagrams
2. **Proof strategy section** — "Proof Strategy", "Proof Outline", "Overview of Proofs"
3. **Appendix structure section** — the appendix's own roadmap
4. **Main theorem statements**

Produce:
- **Core Proof Strategy** (≤5 sentences): the fundamental challenge, the solution, the key innovation
- **Dependency Diagram** (ASCII art): reconstruct from paper's figures or theorem statements
- **Critical Proof Chains** (3-5 chains): base lemmas → main theorems
- **Key Definitions Table**: notation appearing across multiple sections

#### 1B + 1C. Index and freeze (CLI)

The mechanical parts of Step 1B/1C and of Pass 0 Task 2B are done by the CLI, not by hand-run grep or
a manual topological sort. `index` is a dry-run listing (it writes nothing); `freeze` writes the source manifest, the verbatim statements, and the generated index views:

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" index --workspace "C:\abs\paper-root"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" freeze --workspace "C:\abs\paper-root"
```

The index/freeze pair yields (under logical names, see `proof-audit-schema.md` section 14):

- **Proof unit inventory**: every theorem-like environment (theorem, lemma, proposition, corollary,
  definition, assumption, condition, remark, claim, fact, plus any `\newtheorem` alias) with type,
  label, source span, and statement; proof blocks are attributed by `Proof of ...\ref{X}` first, else
  by the nearest unproved theorem-like environment, else flagged `attribution: ambiguous`.
- **Dependency graph** with edges classified as depends-on versus mention, topological layers (a valid
  check order), and cycle detection (a `dependency_cycle` is a structural finding, not yet an issue
  until it has a located cycle path).
- **Cross-reference integrity**: `\ref`/`\cref` targets with no `\label`, and cross-file leaks under
  `separate-self-contained`.
- **Reference mode**, `CHECK_PLAN` and `EXECUTION_ORDER` (both generated from the DAG).
- Provenance in the report header: tool version, rule digests, normalization profile.

`freeze` records the source manifest (raw and normalized sha256 per file, encoding, line endings) and
extracts each result's **verbatim statement** with its span and hash. Exit code `1` from `index` means a
structural finding (undefined ref or cycle) to settle before deep-checking; exit code `3` means the
source changed since the freeze (STALE). The old `proof_index.py` stays as a compatibility wrapper
only (the `--engine` switch is not yet implemented in the CLI); do not call it directly from this
workflow.

What the CLI does NOT produce, and you supply by judgment (as proposals through `capture`):
- The **core proof strategy narrative** (1A): the fundamental challenge, the key innovation. Read the
  introduction and proof-strategy section.
- **Critical proof chains** and the frozen `main_result_ids`: the topological layers are the raw
  material; deciding the critical path is judgment, and it is fixed at freeze time so GLOBAL/LOCAL
  impact is computed, not argued later.
- Per-unit **assumption strength** and **regime** (Task 2A judgment columns below).

---

<!-- PART: quick-start.md -->

## Quick-Start Mode

If time is limited, do the minimal version. A quick-start run is `--assurance draft`: its report says so,
it cannot export `PASS`, and any skipped mandatory Codex review is recorded as an explicit `NOT_RUN`
waiver, never silently omitted:

1. Build theorem/lemma inventory
2. Identify main theorem's dependency chain
3. Check final theorem proof
4. Check each direct dependency
5. Track assumptions + notation while checking
6. Run hidden-assumption search on main chain
7. Run constants/rates check on main chain
8. Produce issue log with severity
9. State final confidence + unchecked scope

---

---

<!-- PART: session-resume.md -->

## Session Management and Resume

- **State is CLI-managed.** `RESULTS.json` (current state), `events.jsonl` (append-only, hash-chained),
  `run.json` (phase), and `review_calls.json` are updated after every phase and every review call. The
  old "write PROOF_CHECK_STATE.json at the end" and hand-maintained `PROGRESS.md` are retired.
- **Status and resume.** `proofaudit status --workspace ABS` prints the progress table;
  `proofaudit resume --workspace ABS` returns the first phase that is not terminal and accepted. A
  phase marked done but not accepted is redone; a review call that `RETURNED` but is not `accepted` is
  re-reviewed. Re-entry after a crash starts there, not from a prose note.
- **Staleness.** Each result carries hashes of its statement, source span, and dependency closure.
  `validate` and `resume` detect a changed source (exit code 3, result `STALE`); stale results are
  re-frozen (`freeze --new-revision`) and re-checked, never carried forward. Only the statement gate may
  carry over: a `STALE` unit whose statement text and canonical object are unchanged, and whose stale cause
  is its proof or a dependency, returns to `GATE_PASSED` with `advance --to GATE_PASSED` and is then
  re-checked from `CHECKING`.
- **Parallel shards.** Sub-agents write only per-unit shards to `audit/inbox/`; the main thread merges
  them through the CLI. No two writers touch a shared ledger.
- **One run, one dated report.** A new run writes new dated artifacts; the previous run's artifacts are
  archived read-only and are never fed to a reviewer as context (cross-run freshness). There is no
  cumulative `PROOF_AUDIT.md`.
