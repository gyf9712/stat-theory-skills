# Theory-logic check (route -> probes -> stage accounting)

Optional per-unit layer for theorems that invoke classical results (CLT/Slutsky, MLE, Wilks, UMP, bootstrap, empirical process,
mixing, Lasso ...). It adds pattern/stage accounting to the local check; it never selects a severity and never replaces
reading the proof. Library: `stat-shared-references\theory-patterns\` (README, logic-validation-order.md, modules\*.md).
A project may add a data-only overlay (`--patterns-local ABS`, ids `LOCAL.<NS>.*`); shared files are never edited for a project.

## Sequence (after the statement gate, while the unit is CHECKING)

1. Candidates (read-only): `theory-route --unit U-NNNN --text-file ABS [--claim-type T]`. Candidates are hints from keywords.
2. Decide activations yourself: each candidate is `REQUIRED`, `POSSIBLE` (must be resolved before recording) or `NOT_APPLICABLE`.
   Cross-cutting `CORE.QUANTIFIER_SCOPE / CORE.DOMAIN_BOUNDARY / CORE.THEOREM_USEPOINT` apply whenever the proof cites a theorem or has limits.
3. `capture` a JSON `{unit_id, claim_type?, activations:[{pattern_id, activation, trigger_refs}]}`, then `record --kind theory-route`.
   The CLI binds it to the statement and proof semantic hashes and prints `required_references`: **read each of them now**.
4. For every theorem application in the proof fill a use-point matrix: each hypothesis of the chosen set is
   `ESTABLISHED` (with support_refs to a step or a verified input) / `VIOLATED` / `UNSTATED` / `UNRESOLVED` / `NOT_APPLICABLE`.
5. Probes (exact, stdlib, optional): `record --kind theory-probes` with `{unit_id, specs:[{probe_id, version, binding_refs, payload}]}`;
   probes: quantifier_diff, boundary_scan, rate_ledger, probability_budget, convergence_modes, usepoint_matrix
   (payload grammars: `proofaudit\theory\probes\README.md`). `EXACT_FAILURE` is only relative to the structured input you encoded;
   you must state that the encoding is faithful. Float or sampled evidence is a `CANDIDATE`.
6. `record --kind local-check` with a `theory_logic` block: `{schema_version, registry_sha256, route_sha256, probe_bundle_sha256|null,
   pattern_ids (= REQUIRED ids of the route), stages:[{stage_id, status, blocked_by, precondition_results, probe_ids}]}`.
   `blocked_by` is derived by the CLI rule (nearest upstream FAIL/BLOCKED/UNRESOLVED/CONDITIONAL); a mismatch is rejected.

## Rules the CLI enforces

- Stage status: PASS / FAIL / CONDITIONAL / BLOCKED / UNRESOLVED / NOT_APPLICABLE. A downstream stage of a failed or conditional
  upstream is BLOCKED or CONDITIONAL, never an independent PASS.
- `VERIFIED` needs every stage PASS/NOT_APPLICABLE; `CONDITIONALLY_VERIFIED` needs >=1 CONDITIONAL and no FAIL/BLOCKED/UNRESOLVED;
  `GAP_FOUND` needs a FAIL; any BLOCKED/UNRESOLVED stage or unresolved POSSIBLE forces `NOT_CHECKED`.
- Editing the statement/proof (semantic change) or the registry makes the route stale: re-run steps 1-6.
- Five different outcomes, never conflated: hypothesis not established / hypothesis violated (the use step FAILs, the theorem may still be true) /
  proof reasoning error / conclusion false (needs a statement-level certificate for INVALID) / checker cannot decide (UNRESOLVED).
- Absence of `theory_logic` is still accepted (the layer is optional until the benchmark gate in `_plans\THEORY_PATTERNS_DESIGN_v2_DECISIONS.md` is met).
