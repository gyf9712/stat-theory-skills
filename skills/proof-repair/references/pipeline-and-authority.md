# Pipeline, authority, locating inputs, modes

> Merged reference file: the parts below are the former `pipeline-and-authority.md`, `locate-inputs.md`, `modes.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: pipeline-and-authority.md -->

# Proof-Repair — Literature-Backed Repair Plans for Mathematical Proofs

> 🔬 **Model Recommendation**: Run this skill on **Claude Opus** for best results.
> Repair design + literature verification requires deep reasoning. If your session is
> not on Opus, run `/model opus` before invoking. Heavy reasoning (literature search,
> verification, full proof writing) will use Opus sub-agents.

Takes a `/proofcheck` audit (or a raw .tex file with known issues) and produces
self-consistent repair plans with new literature references for every fixable issue.

**Pipeline position**:
```
/proofcheck -> (explicit user request) -> [THIS SKILL] -> /proof-writer (inside step 5B only) -> /proofcheck --post-repair
  Audit + final       Repair design + literature      One proof package per        Delta audit + fresh
  report + baseline   + proposal only (no patch)      issue, not self-verified     medium convergence review
  snapshot
```

**Upstream**: a finished `/proofcheck` audit (final report plus an `audit-baseline` snapshot ID).
**This skill**: frozen audit snapshot -> per-issue repair records under `audit/07_repairs/` (append-only),
generated `REPAIR_PLAN.md` / `PATCHES.md` views and vetted `.bib` proposals. **Applying a patch is not
available in this release**: `patch-apply` is not yet implemented in the CLI (see Implementation status
below), so this skill never edits the paper.
**Downstream**: `/proof-writer` (called only from step 5B), then `/proofcheck --post-repair`.

## Authority, Write Boundary, Commands

- **Frozen input.** This skill consumes only the frozen `audit-baseline` snapshot. Original issues,
  their axes, and their computed S-levels are **immutable**: this skill never re-grades severity or
  priority of an original issue (priority P0-P2 below is a repair-scheduling label derived from the
  frozen S-level and the GLOBAL/LOCAL axis, not a new severity). It never edits `audit/01-06`.
- **Write boundary.** By agreement (an agreed single entry point, not an OS-enforced boundary: this
  skill's `Bash(*)`, `Write` and `Edit` can technically write anywhere) it writes only legacy proposal
  files: `audit/inbox/` via `capture`, or `REPAIR_PROPOSAL_<date>.md` next to the user's notes when no
  workspace exists. It does not write `audit/07_repairs/` (that directory is CLI-written once
  `repair-record` exists) and never changes the paper source. The audit is cooperative and honest-executor
  (no broker; traces are `SELF_ATTESTED_TRACE_BOUND`), so nothing here may be described as tamper-resistant.
  Closing a repaired S0/S1 issue later uses `diff-record --from SNAP-ID` (last step) and
  `issue-close --issue-id I --review-call RV --diff-id D-NNNN`, never a hand-made diff.
  Wording note (round 4): "last step" above means the last **source-sensitive** step; the CLI only requires that the source set and diff are still consistent when `issue-close` runs.
  Closing order: all source edits of a round first, then one `freeze --new-revision`, then every closing review,
  `diff-record` and `issue-close`. The closing review binds the whole source set, so an edit after it (even a
  comment) means a fresh closing review; a unit that stayed `REVIEWED` with an issue `FIXED_PENDING_REAUDIT` takes
  it directly through `review-begin`.
  `assumptions.lock.md` is changed only by the L4 registry step below, never by `/proof-writer`.
- **Implementation status (fail fast).** `repair-record`, `patch-check`, `patch-apply`,
  `snapshot-restore` and `quote-record` are not yet implemented in the CLI, and there is no runnable
  example of them in this skill. Consequences, all mandatory:
  1. Every step that needs one of those commands stops at that point with the message "needs
     `<command>`, which is not yet implemented in the CLI"; do not emulate it by hand and do not
     fabricate a CLI receipt.
  2. `--apply` (and `--auto-repair`, which would apply) fail fast on entry with that message; nothing
     in the paper changes.
  3. The whole output of this skill is a **legacy, non-authoritative repair proposal**. It is headed
     `NON-AUTHORITATIVE PROPOSAL`, never states or implies PASS, `AUDIT_PASS`, CONVERGED or any
     submission assurance, and `/proofcheck --post-repair` treats it as a lead, not as a record.
  4. A `PAPER_CITATION` input cannot reach independent verification until `quote-record` exists: it
     stays `LOCAL_EXCERPT_ONLY` or `NOT_CHECKED`, and a repair that depends on it is conditional.
  5. `--engine` is not yet implemented in the CLI; do not pass or mention a switch.
- **Commands.** `SKILLS_DIR = C:\Users\yguo12\.claude\skills`. In prose `proofaudit <sub>` means
  `uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" <sub>`;
  code blocks spell it out. Never bare `python` (Store stub), never script paths relative to this file,
  every `--workspace` absolute. The repair-side commands are not yet implemented in the CLI; see the Implementation status bullet above and `proof-audit-schema.md` section 11. Vocabulary: `../../stat-shared-references/proof-audit-schema.md`; roles and
  repair flow: `proof-audit-protocol.md`; Codex calls: `proof-review-protocol.md`.
- **Resume.** Repair progress (per-issue phase, call states, patch states) is written through the CLI
  after every step, so `proofaudit resume --workspace ABS` returns the first unfinished repair step; a
  per-issue repair file exists as soon as the issue is triaged and is updated, not created after the
  stress test.

**Register for any proof text this skill writes.** Full-proof creation delegates to
`/proof-writer`, which carries the register. But LaTeX patches this skill writes
directly (Fill-Skipped-Steps, Insert-Lemma, inserted derivations) must follow the same
Big Four register: key steps on display lines, connectives naming the logical move
(displays carry the *what*, connectives the *why*), no walls of undisplayed algebra, no
`Step 1 / Step 2` bulletization. Single source of truth: the sections "Mathematical Register
and Readability (Big Four)", "Human proof structure", "Concise proofs" and "One main line" of
`../../stat-shared-references/stat-theory-writing.md`. A patch adds the least text that closes
the gap, cites a standard tool instead of re-proving it, and puts a new lemma where the main line
uses it. A repair must not fix correctness while regressing readability.

---

<!-- PART: locate-inputs.md -->

## Context: $ARGUMENTS

---

## 0. Locate Inputs

Parse `$ARGUMENTS` to find the workspace (an absolute path to the paper root that holds `audit/`).

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" status --workspace "C:\abs\paper-root" --json
```

Require: a finalized audit (`FINAL_REPORT`) and an `audit-baseline` snapshot ID (`/proofcheck` creates it
after `finalize-audit`). Record the snapshot ID in the repair run. Read from the frozen snapshot, in this
order (logical names):

1. `final_report` - executive summary, all open issues, the sketch line
2. `issues` (view `issue_log_md`) - original issues with axes, computed severity, responsibility, certificate refs
3. `graph` and `invalidation` data
4. `assumptions` and the registry `assumptions.lock.md` (read-only here)
5. `check_plan` - proof architecture understanding
6. each unit's `local_check`

If there is no finalized audit, tell the user to run `/proofcheck` first (a sketch no longer blocks the
final report, so this cannot deadlock), or offer a lightweight inline check of one unit labeled
`unaudited` that cannot feed `--post-repair` closure.

Hints from the audit (**hints only, never binding**): provability triage, blockage reports, `Candidate
literature`, and the audit's triage-to-repair-class suggestion. They seed Step 1 and Step 4; the repair
ladder (Step 3) and the statement diff decide the class and level.

### 0B. Detect Reference Mode (HARD GATE before any LaTeX patch)

Read the `reference_mode` the index step recorded (`proofaudit index` wraps `proof_index.py`; run
`proofaudit index --workspace ABS` again if the source has changed since the freeze) and record it in
the repair run and in the generated `REPAIR_PLAN.md`. In Mode B (two-file main + supplement, standard at
JASA / AoS / Biometrika / JRSS-B) `\ref{}` does not resolve across files, so every cross-file
citation must be a hard-coded number ("Lemma S.3", "Theorem 2.1 of the main text").

Modes, detection, the record format, and patch-renumbering discipline:
`../../stat-shared-references/reference-mode-protocol.md`.

No LaTeX patch may be written before the mode is recorded. Every patch in Step 7 must respect it, and a
post-patch `cross_file_ref_leak` is a patch defect.

---

---

<!-- PART: modes.md -->

## Quick Mode

If user only wants to repair a SINGLE unit (not full audit):

```
/proof-repair papers/my-paper/ --unit "Lemma C.3"
```

1. Read just that unit's check file from `04_local_checks/`
2. Read dependency graph for context
3. Generate repair candidates
4. Search literature
5. Output single repair file


<!-- Moved verbatim from SKILL.md (pre-slim) lines 777-784; relative ../ links re-based for references/ -->
## From-Review Mode (`--from-review`)

`/proof-repair <workspace> --from-review <suggestion-record>` ingests a repair **suggestion** emitted by
`/proof-checker --deep-fix`. The suggestion is a candidate only: it enters Step 3 (ladder, Phase A
exhaustion), Step 4 (literature gate), 5B (parity, `Verification: Not checked`), and 5C like any other
candidate; its anchors cannot be machine-validated until `patch-check` exists (not yet implemented in
the CLI), and nothing is applied on the suggestion's authority.

---

<!-- PART: round-4 additions (new text, not moved) -->

## MVP branch (round 4): what runs today

Every `audit/07_repairs/...` path in these references describes the **target** layout that exists only once `repair-record` is implemented. In this release the skill is proposal-only:
- Write only `REPAIR_PROPOSAL_<date>.md` (headed `NON-AUTHORITATIVE PROPOSAL`) or files under `audit/inbox/repair-proposals/` (via `capture`).
- Never call `/proof-writer` with a `PACKAGE_PATH` inside `audit/07_repairs/`; a draft proof for a proposal goes under `audit/inbox/repair-proposals/` and stays `Verification: Not checked`.
- Stop at the first step that needs `repair-record` or an authority proof package, with "needs `repair-record`, which is not yet implemented in the CLI".
- `proofaudit resume` reads only the audit results; there is no repair state machine, so it never returns a repair step. Re-enter by re-reading the proposal file.
