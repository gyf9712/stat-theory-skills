# Theory-logic in repair (obligation-level)

Used when an audited unit carries a `theory_logic` block or the issue category is a theory-pattern one (UNMET_HYPOTHESIS, NONUNIFORM_CONVERGENCE, QUANTIFIER_ORDER, RATE_ERROR, PROBABILITY_LEVEL, ...). Library: `stat-shared-references\theory-patterns\` (README, logic-validation-order.md, modules\*.md).

1. Read the unit's `audit/04_local_checks/<unit>/theory_route.json` (REQUIRED patterns, required references) and the failing stage(s) in `check.json.theory_logic`.
2. Name the obligation(s) the proposal repairs by pattern id + hypothesis id (e.g. `EST.MLE.ASYMPTOTIC_NORMALITY / INTERIOR_PARAMETER`). A proposal that does not say which hypothesis, stage or probe receipt it discharges is incomplete.
3. Four repair classes only: add the missing hypothesis (assumption extension, L4/L5 + Change Log), narrow the domain/scope, change the proof step (cite a theorem variant whose hypothesis set is established), or change the conclusion.
4. An unmet hypothesis of a cited theorem is a repair of the USE STEP, not evidence that the theorem is false; do not weaken a correct classical theorem.
5. After any repair, every stage downstream of a repaired stage in `stages.json` is invalid: list them in the impact analysis; they are re-run by `/proofcheck --post-repair` (route is stale after a semantic edit).
6. Proposals only: the proposal never records a route, probe bundle or `theory_logic`; the audit does.
