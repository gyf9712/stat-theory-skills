# Writer handoff (5B) and Codex stress test (5C)

> **MVP warning (read first, proposal-only).** The `PACKAGE_PATH` shown below under `audit/07_repairs/<issue-id>/` is the target layout once `repair-record` exists. Until then pass a path under `audit/inbox/repair-proposals/` (or the `REPAIR_PROPOSAL_<date>.md` directory); the package stays a non-authoritative proposal, `Verification: Not checked`. Do not invoke the writer into `audit/07_repairs/`. In `/proof-repair` this is Run order step 8 (legacy section 5B); 5C is Run order step 9.

> Merged reference file: the parts below are the former `writer-handoff.md`, `stress-test.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: writer-handoff.md -->

## 5B. Write Complete Repaired Proofs (the only place `/proof-writer` runs)

Any repair that introduces new proof content (Insert-Lemma, Strengthen-Proof, Replace-Technique,
Expand-Sketch-to-Proof) is written by **`/proof-writer`**, not here, and only from this step. Hand it:
the repaired claim (by statement-revision reference), the registry assumption IDs it may use, the
literature support selected in Step 4, and the **per-issue output path**
`audit/07_repairs/<issue-id>/proof_package.md` (never the project root, so parallel issues cannot
overwrite each other). Every package must satisfy these before the repair advances:

- Its obligations are typed (`CLOSED-LOCAL` / `CLOSED-CITED` / `BLOCKED`) and it passes the linter:

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proof_gap_scan.py" --proof "C:\abs\paper-root\audit\07_repairs\I-0007\proof_package.md"
```

- It carries `Verification: Not checked` and `Writer result: DRAFTED_COMPLETE | BLOCKED`. It cannot be called `Verified`; a clean lint means the
  package is structurally closed, not correct. The marking is replaced by a call reference only after a
  Codex pass accepts it (stress test 5C, or the blind re-review).
- It never edits `assumptions.lock.md`. A needed new assumption comes back as an
  `ASSUMPTION_CHANGE_REQUEST` (proposed row + L4 request); this step decides whether the L4 ladder
  conditions hold (Phase A exhaustion, Assumption-Extension Change Log) and, only then, appends the
  registry row through the CLI registry step. Otherwise the request is declined and the repair is
  re-planned (weaker claim at L5, or blockage).
- **Patch parity.** `patch-check` (not yet implemented in the CLI) is meant to prove that the inserted
  proof text equals the package's block byte for byte (`proof_package_sha256` bound to the patch). Until
  it exists, parity is unchecked: say so in the proposal and do not claim it.
- Any proof-writer output produced after the plan reached `CONVERGED` re-opens the plan and forces a new
  `--post-repair`.

Write inline only when the fix is genuinely local: a corrected constant that does not change the stated
rate, an inequality direction, a one-line justification of an already-stated step (statement diff
empty). Anything that needs a dependency map or a new lemma goes to `/proof-writer`.

**The quality gate.** A repair is complete when the full proof exists, its obligations are closed, and a
Codex pass has accepted it - not when a strategy is sketched. If the proof cannot be written honestly,
downgrade: extra conditions needed -> `PROVABLE AFTER WEAKENING`; a wall -> `NOT CURRENTLY JUSTIFIED`
plus a blockage record. A `BLOCKED` obligation returned by `/proof-writer` propagates to the repair
status; it is never absorbed silently.

---

<!-- PART: stress-test.md -->

### 5C. Codex Stress-Test of Repairs

Every P0 and P1 repair with a complete proof gets a per-repair stress test per
`../../stat-shared-references/proof-review-protocol.md` (section 7) and the dialogue discipline of
`../../stat-shared-references/codex-protocol.md`:

- model `gpt-6.3-astra`, reasoning `medium` (fixed; the scope is always a theorem, rate, or quantifier);
- one **fresh** thread per logically independent repair (2-3 only on one dependency edge); the prompt is
  script-rendered with the anti-anchor opening and **file paths only** - never the repair narrative, a
  fix summary, or other repairs' verdicts;
- a required falsification attempt with its outcome; verdict `PASS | FIXABLE | FAIL`; FIXABLE/FAIL
  iterate by `mcp__codex__codex-reply` on that thread, at most `MAX_REVIEW_ROUNDS = 3`, carrying only
  updated artifact paths;
- the call is `PENDING` before the MCP call, bound on return, and recorded with its thread id in the
  stress-test table inside the per-issue `repair` record - that record exists beforehand and
  is updated, not created afterwards;
- a call in state `TIMEOUT` or `ERROR` (error codes `QUOTA_WAIT`, `ORPHANED_PENDING`,
  `MALFORMED_RESPONSE`, `REVIEW_UNAVAILABLE`) blocks the repair; these are
  **not** passes and never trigger a lower effort or another model. `NOT_RUN` is legal only as an explicit user waiver
  under `--assurance draft`, printed in the plan; under submission assurance an S0/S1 repair without an
  `accepted` stress test is not patch-ready and the plan cannot complete. ("If Codex MCP is available" is
  not an exemption.)

---

<!-- PART: round-4 additions (new text, not moved) -->

## MVP branch (round 4)

The `PACKAGE_PATH` shown above under `audit/07_repairs/<issue-id>/` is the target layout once `repair-record` exists. Until then pass a path under `audit/inbox/repair-proposals/` (or the `REPAIR_PROPOSAL_<date>.md` directory); the package stays a non-authoritative proposal, `Verification: Not checked`. Do not invoke the writer into `audit/07_repairs/`.
