# Unrecoverable-proof protocol, report and state, output files

> Merged reference file: the parts below are the former `report-and-state.md`, `output-files.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: report-and-state.md -->

### Phase 3.9: Unrecoverable Proof Protocol

If the acceptance gate is not met after MAX_REVIEW_ROUNDS (or a gate is stuck on a `TIMEOUT`), the result stays `UNFINISHED` and the skill outputs a **Proof Unrecoverable Report**:
1. Minimal set of blocking S0/S1 issues that could not be resolved
2. Salvage options ranked: (a) weaken claim, (b) strengthen assumptions, (c) add missing lemmas, (d) restructure argument
3. Which parts of the proof are likely still reusable
4. Recommended next steps for the author

Do NOT silently declare success. The report must be honest.

### Phase 4: Report (counts from the CLI, independent fact-check)

Under `/proofcheck` the final report is `/proofcheck`'s; this worker only supplies unit records. Run
standalone, produce the report with the same sequence (full detail in `/proofcheck` Pass 5):

1. `proofaudit finalize-result` per reviewed unit (verdicts are derived, never LLM-set; display
   `AUDIT_PASS (non-formal)`).
2. `proofaudit report-data`: every count, status table, issue table, and unchecked scope comes from
   `REPORT_DATA.json`; generated blocks are not editable.
3. Write **narrative slots only** (summary, what remains open, suggested repairs), each sentence citing
   unit/issue/input/evidence IDs; submit through `capture` -> `report-record`.
4. Independent read-only fact-check of the candidate (fresh `medium` thread over candidate, data,
   statements, issues, evidence; bound to the candidate's sha256): `factcheck-begin` /
   `factcheck-record`. Any `UNSUPPORTED`/`CONTRADICTED` claim returns you to step 3.
5. `finalize-audit`, then `export`.

The former before/after "fix report" no longer applies because this skill makes no fixes. An optional
LaTeX/PDF rendering (`proof_audit_report.tex`) is non-authoritative; a `pdflatex` failure is a WARN and
**never blocks state persistence or the JSON export**.

### Phase 5: State Persistence (CLI-managed)

There is no end-of-run state file. `RESULTS.json`, `events.jsonl` (hash-chained), `run.json` and
`review_calls.json` are updated after every phase and every review call, so a crash resumes from
`proofaudit resume --workspace ABS` (a `PENDING` call is bound or superseded, a `RETURNED`-but-unaccepted
call is re-reviewed). `PROOF_CHECK_STATE.json` is retired. Source changes are detected by hash
(`STALE`, exit code 3).

---

<!-- PART: output-files.md -->

## Output Files

All entries are logical names in the shared workspace (`artifact-paths.json`); the CLI writes authority
files, you write only through `capture`/`record`.

| Artifact | Content | When |
|------|---------|------|
| `issues` (view `issue_log_md`) | CLI-allocated issues with axes, computed severity, certificate refs | Phase 1-3 |
| `local_check` per unit | Unit check record incl. dropped-term ledger, sketch class, inputs | Phase 0.5-1 |
| `evidence` | Failure certificates, counterexample receipts | Phase 1.5 |
| `codex_discussion` | Round-by-round dialogue, generated from review-call records | Phases 1-3 |
| `PROOF_SKELETON.md` | Generated view of dependency DAG + assumption ledger + micro-claims | Phase 0.5 |
| `PROOF_AUDIT_<audit-id>.md` | Dated per-run audit log (view); old runs archived, never reused as reviewer input | Each run |
| `PROOF_AUDIT.json` | **Exported** machine-readable submission verdict | Always (via `export`) |
| `repair suggestions` (only with `--deep-fix`) | `deep_fix_plans` for `/proof-repair --from-review` | Phase 2 |
| `proof_audit_report.tex/.pdf` | Optional non-authoritative rendering; failure is a WARN | Phase 4 |
| `PROOF_AUDIT.html` (+ `.review.json` sidecar) | Single-file HTML view of the final report auto-rendered via `/render-html`. **Non-blocking.** | Workflow end (when `RENDER_HTML = true`, default) |

When `--restatement-check` is set, `PROOF_AUDIT.json` additionally carries `details.restatement_drift` and `details.restatement_check_status`; both fields are omitted when the flag is unset. See "Submission Artifact Emission" below.
