# Constants and goal, termination rule, chat response and key rules

> Merged reference file: the parts below are the former `constants-and-goal.md`, `termination-rule.md`, `chat-response-and-key-rules.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: constants-and-goal.md -->

**The unit of completion is the closed obligation, not prose.** A proof is finished
when every nontrivial obligation it raises is discharged into a typed closure
object, not when it reads smoothly. This single idea drives the whole skill: it is
what stops the model from quitting early (an open obligation is visible and costly)
and from faking (you cannot prose your way into a typed closure).

## Constants

- PACKAGE_PATH = the **per-issue path passed by the caller** (inside `/proof-repair` step 5B:
  `audit/07_repairs/<issue-id>/proof_package.md`). Standalone use with no path given writes
  `PROOF_PACKAGE_<claim-slug>_<YYYYMMDD>.md` next to the user's notes and never overwrites or reuses an
  existing package (a default shared `PROOF_PACKAGE.md` in the project root is retired: it is clobbered
  across issues).
- STATUS = `PROVABLE AS STATED | PROVABLE AFTER WEAKENING / EXTRA ASSUMPTION | NOT CURRENTLY JUSTIFIED`
- WRITER_RESULT = `DRAFTED_COMPLETE | BLOCKED`, written as its own line `Writer result: ...` and **separate from** `Verification: Not checked`, which is always the verification value of a writer package. This skill **never self-declares `Verified`** (or "Conditionally verified", or any reviewed status): it has no reviewer tool, and a clean lint certifies closure only. `proof_gap_scan.py` accepts exactly this pair and reports `writer_self_verified` if the verification line says anything else. Verification levels (`../../stat-shared-references/proof-closure-machinery.md`, `proof-audit-schema.md` section 4) are set by the orchestrator after a Codex pass accepts the package.
- SCRIPT = `uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proof_gap_scan.py"` (absolute path; the system `python` is a Store stub; never a SKILL-relative path)
- ASSUMPTION_LOCK = `assumptions.lock.md` - the framework's shared assumption store (schema in `../../stat-shared-references/assumptions-lock-protocol.md`). **Strictly read-only for this skill.** Theorems invoke assumptions by registry ID; this skill never appends a row (see step 2).
- WRITE_BOUNDARY: by agreement (not an OS-enforced boundary: `Write`, `Edit` and `Bash` are available to this skill) it writes only PACKAGE_PATH. Never the paper `.tex`, `assumptions.lock.md`, `cited_results.lock.md`, or anything under `audit/state` or `audit/01-06`.


## Goal

Produce exactly one of three terminal outputs:
1. a complete proof of the original claim, every obligation closed;
2. a corrected (usually weaker) claim plus a complete proof of it;
3. a blockage record stating precisely why the claim is not currently justified.

There is no fourth option. A sketch, a partial expansion, or a proof with a residual
"open risk" footnote is not a terminal output.

---

<!-- PART: termination-rule.md -->

## Termination Rule (the one invariant)

This skill never emits a sketch, a partial expansion, or a "proof" that defers a step.
A **proof sketch** is a short narrative offered in lieu of verification; this skill
refuses it. A **proof outline** is a research-planning device — fine during design,
redirect to `/theory-design`, never output here as a proof.

Three banned outputs, no exceptions:
- a section labeled or used as "Proof Sketch" / "Outline of Proof" as the actual proof;
- a partial expansion that closes some obligations and leaves others narrated;
- a proof of a strictly weaker claim without relabeling the claim.

The phrases "clearly", "obviously", "it can be shown", "by standard arguments",
"similarly", "the rest is routine", "we omit the details" are gap-hiding tells. When
invoking another paper's result, write the adaptation explicitly. Define every symbol
before use; check quantifier order; handle or explicitly exclude boundary cases; use
`$...$` and `$$...$$`, never plain-text math.

When the only completable thing is a sketch, the output is a **Blockage Record** with
status `NOT CURRENTLY JUSTIFIED`, not a sketch. When asked to "just expand a bit",
refuse the middle ground: full closure of every obligation, or a Blockage Record.

**Length is a symptom, not a target.** Judge a short proof by its inference, not its
length. A substantive theorem (a rate, a limiting distribution, a coverage claim) whose
proof is ≤ 10 lines deserves a second look, but it is complete when it reduces to named
results with their prerequisites verified, or to earlier displays it cites.

---

<!-- PART: chat-response-and-key-rules.md -->

## Chat Response

After writing the file, respond briefly with: status, `Writer result`, `Verification: Not checked`, whether
the original claim survived unchanged, the count of obligations and how many are
`BLOCKED`, any assumption change request, the linter result, and the file path written.

## Key Rules

- Never fabricate a missing step; never close an obligation with prose.
- Prefer weakening the claim over overclaiming.
- An untyped or `BLOCKED` obligation under `PROVABLE AS STATED` is a contradiction the linter will catch.
- Never write `Verified`; never edit `assumptions.lock.md`; never write outside PACKAGE_PATH. Output produced after a plan reached `CONVERGED` re-opens the plan (the caller forces a new `--post-repair`).
- Preserve the user's original statement unless you explicitly mark a corrected claim or internal device.
- If the statement is false as written, say so with a counterexample or a repaired statement.
- Correctness matters more than brevity; closure matters more than smoothness.
