# Pass 5: final report, fact-check lifecycle, acceptance criteria

> Merged reference file: the parts below are the former `report-template.md`, `acceptance-criteria.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

## Complete per-command sequence (round 4; SKILL.md keeps only the phase-level commands)

Run these in order. The fact-check is a review call and goes through the same begin -> MCP call -> bind ->
complete lifecycle as any reviewer call, so stopping after `factcheck-begin` leaves a `PENDING` call and
`factcheck-record` fails on it. `TIMEOUT` / `ERROR` / `PENDING` calls block `finalize-audit`.

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" finalize-result --workspace "C:\abs\paper-root" --unit-id U-0007
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" report-data --workspace "C:\abs\paper-root"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" capture --workspace "C:\abs\paper-root" --kind report_narrative --stdin
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" report-record --workspace "C:\abs\paper-root" --input "C:\abs\paper-root\audit\inbox\report_narrative.json"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" factcheck-begin --workspace "C:\abs\paper-root"
```

Then call `mcp__codex__codex` once (`model: gpt-6.3-astra`, `config: {"model_reasoning_effort": "medium"}`, fresh thread) with the
prompt file that `factcheck-begin` reports, verbatim. The first action on return is `review-bind`, before parsing any content:

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" review-bind --workspace "C:\abs\paper-root" --call-id RV-0020 --thread-id <threadId>
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" review-complete --workspace "C:\abs\paper-root" --call-id RV-0020 --response "C:\abs\paper-root\audit\inbox\RV-0020.response.txt" --receipt "C:\abs\paper-root\audit\inbox\RV-0020.receipt.json" --trace "C:\abs\paper-root\audit\inbox\RV-0020.trace.json"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" factcheck-record --workspace "C:\abs\paper-root" --call-id RV-0020
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" finalize-audit --workspace "C:\abs\paper-root"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" export --workspace "C:\abs\paper-root" --format proof-audit-v1 --output "C:\abs\paper-root\PROOF_AUDIT.json"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" snapshot --workspace "C:\abs\paper-root" --kind audit-baseline
```

Notes: write the receipt (provider, tool_call_id, thread_id, model `gpt-6.3-astra`, reasoning `medium`, prompt and response sha256) and trace files from the MCP return before `review-complete`; a call without `--trace` is only `DECLARED` (provisional) and cannot support a submission PASS. An `UNSUPPORTED` or `CONTRADICTED` claim in `factcheck-record` sends you back to `report-record` (new candidate, new fact-check); never edit the candidate after the fact-check. `finalize-audit --assurance` may not exceed the run's own assurance: raise it first with `set-assurance --to submission` (see contract-and-principles.md).

---

<!-- PART: report-template.md -->

### 7. Pass 5 - Final Report

The report is produced in a fixed sequence; counts and tables are never typed.

1. `finalize-result` per unit: the verdict (`AUDIT_PASS`, `AUDIT_PASS_CONDITIONAL`, `ISSUE_RECORDED`,
   `UNFINISHED`) is derived by the CLI from issues, inputs, sketches, and review state.
2. `report-data` produces `REPORT_DATA.json`: every count (checked units X/Y, open issues by S-level,
   conditional results, sketches, review coverage, `NOT_RUN`/`TIMEOUT` calls), the status table, the
   issue table, and the unchecked scope. Generated blocks carry a hash comment and may not be edited.
3. Write **narrative slots only** (executive narrative, main dependency chain, recommended repairs,
   final judgment). Each sentence cites `unit_id` / `issue_id` / `input_id` / `evidence_id`. Submit with
   `capture` then `report-record`; this yields `FINAL_REPORT.candidate.md` and `REPORT_CLAIMS.json`.
4. Independent read-only fact-check bound to the candidate's sha256 (`factcheck-begin`, a fresh
   `medium` thread over the candidate, `REPORT_DATA.json`, statements, issues, inputs, evidence, no
   coordinator notes; then `factcheck-record`). Any `UNSUPPORTED` or `CONTRADICTED` claim sends you
   back to step 3; editing the candidate after the fact-check invalidates it.
5. `finalize-audit` verifies the gates and copies the identical bytes to `FINAL_REPORT.md`
   (logical name `final_report`); then `export --format proof-audit-v1` (it needs a current successful `finalize-audit`; before that the export is only `WARN` / `not_finalized`) writes the root
   `PROOF_AUDIT.json` (never hand-written, always produced, `NOT_APPLICABLE` if the paper has no
   theorem). Optional LaTeX/PDF rendering is non-authoritative; its failure is a WARN.
6. `snapshot --kind audit-baseline` freezes the audit for `/proof-repair`.

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" report-data --workspace "C:\abs\paper-root"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" finalize-audit --workspace "C:\abs\paper-root"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" export --workspace "C:\abs\paper-root" --format proof-audit-v1 --output "C:\abs\paper-root\PROOF_AUDIT.json"
```

Report structure (generated tables marked G, your narrative slots marked N):

```markdown
# Final Proof-Check Report: [Paper]            (audit id PA-..., engine, assurance, coverage rule)
## Executive Summary                           G counts: overall verdict, checked X/Y, open issues (S0/S1/S2/S3), conditional, sketches line, review coverage;  N narrative
## Checked Scope                               G sections/results checked; results NOT checked
## Main Dependency Chain                       N
## Results                                     G per-result verdict, shown as "AUDIT_PASS (non-formal)" etc.
## Open Issues (ranked by computed severity)   G
## Conditional Results and Inputs              G (load-bearing inputs below INDEPENDENTLY_CHECKED)
## Recommended Repairs                         N (hints only; /proof-repair decides)
## Final Judgment                              N  [Correct (audit pass, non-formal) / Correct modulo repairs / Incomplete / Incorrect]
```

Every generated Markdown artifact begins with the single manifest header of
`../../stat-shared-references/proof-audit-schema.md` section 13 (eleven fields, UTC timestamps, `commit`
filled). The per-issue log is a generated view of `issues.json` (stable CLI-allocated IDs `I-NNNN`,
which the repair Closure Matrix uses); per-unit check views carry `scope: local` and one `theorem_id`.
`audit/08_post_repair/` artifacts carry `scope: dependency_expanded`.

---

---

<!-- PART: acceptance-criteria.md -->

## Final Acceptance Criteria

A proof check is complete only when (and a passing result is labelled `AUDIT_PASS (non-formal)`, never "proved"):
- Every main theorem dependency identified
- Every critical dependency locally checked or marked conditional
- No unresolved S0 issues
- All S1 issues repaired, downgraded, or explicitly reported
- Assumption propagation checked
- Notation drift checked
- Constants/rates/probability/quantifiers checked for main chain
- Circular dependencies ruled out or reported
- Final report states checked AND unchecked scope honestly, generated counts fact-checked and hash-bound, and `PROOF_AUDIT.json` exported by the CLI
- Outstanding sketches are reported (J > 0 caps the judgment at Incomplete); every mandatory Codex review is `accepted` or an explicit draft-assurance `NOT_RUN` waiver

A repair cycle is complete only when, after `/proof-repair`:
- `/proofcheck --post-repair` has been invoked (HARD GATE if any S0 or S1 issue existed in the original audit)
- `CONVERGENCE_VERDICT` reports `CONVERGED` (reached by a fresh `medium` convergence review, not self-declared) and `RE-AUDIT_REPORT.md` records the terminal state `CONVERGED` (diff-ledger and lock-row checks included)
- Every original S0/S1 issue has a terminal closure status (`CLOSED-VERIFIED`, `CLOSED-WEAKENED`, or `CLOSED-BLOCKAGE`)
- The diff ledger has no unjustified rows
- No `NEW-S0` or `NEW-S1` issues introduced by patches remain open
