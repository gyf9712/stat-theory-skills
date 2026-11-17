# Logic validation order

Validation order is a DAG (`stages.json`), not a line. Pick the sub-graph by claim type (`claim_types`); stages not in
the sub-graph are skipped, and dependencies pass through skipped stages.

## DAG
L00 contract -> L10 domain -> L11 definedness -> L12 identifiability -> L20 use-point (also needs L13 external inputs)
-> L21 exchange, L22 event budget, L23 mode/quantifier (parallel) -> L30 consistency -> L40 rate -> L50 limit law
-> L60 variance/interval/test -> L70 uniformity/post-selection -> L80 optimality.
Lower bounds: L10 -> B10 packing -> B20 divergence reduction -> L80. A direct O_p(r_n) result may discharge L30.
Cross-cutting at every stage, not last: X_BOUNDARY, X_SCALE, X_EVENT (not part of propagation).

## Serial and parallel rules
Serial: no "by Theorem X" before its use-point check; no linearization before localization and remainder; no Wald
interval before limit law and variance consistency; no uniform or post-selection claim before the pointwise one; no
"minimax optimal" before the same space and loss. Parallel: boundary candidates, per-application hypothesis matrices,
rate ledgers and probability budgets per branch, independent-region probes, upper vs lower bound branches.

## Statuses
Stage: PASS, FAIL (exact certificate; dependents BLOCKED), CONDITIONAL (named input; dependents inherit), BLOCKED
(upstream not passed), UNRESOLVED (checker cannot decide), NOT_APPLICABLE.
Precondition: ESTABLISHED, VIOLATED, UNSTATED, UNRESOLVED, NOT_APPLICABLE.
`blocked_by` of a stage = nearest upstream stages (in the selected sub-graph) whose status is FAIL, BLOCKED,
UNRESOLVED or CONDITIONAL; PASS / NOT_APPLICABLE stages are traversed. A downstream stage is never an independent PASS.

## Five distinct outcomes (never conflate)
1. hypothesis not established (UNSTATED / UNRESOLVED), 2. hypothesis violated (VIOLATED at the use point),
3. proof reasoning error, 4. conclusion false (needs a statement-level counterexample), 5. checker cannot decide
(UNRESOLVED; blocks a pass but is not a paper issue). A cited theorem whose hypotheses are contradicted locally makes
that use step FAIL; the theorem itself may be true.
