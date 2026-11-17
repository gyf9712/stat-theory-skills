# Theory probes (stdlib only, deterministic, no eval)

Entry points (`runner.py`): `run_probe(spec) -> receipt`, `build_bundle(receipts) -> bundle`, `PROBES`.

spec = {probe_id, version ("1.0.0"), unit_id, statement_sha256, proof_sha256, binding_refs[], payload}.
Unknown or missing fields raise `ProbeInputError`. Payloads are inert JSON walked by hand-written
interpreters; identifiers must match `[A-Za-z][A-Za-z0-9_]*`; nothing in a payload is evaluated or imported.
Any payload may carry `"evidence_kind": "exact" | "sampled"`.

Receipt: receipt_id (hash of probe_id+version+input), input_sha256, probe_id, version, status, arithmetic_mode,
checks[{check_id,status,detail,witness?}], witness, binding_status = NEEDS_SEMANTIC_VALIDATION, plus the
unit/statement/proof hashes and binding_refs. Status = worst check: EXACT_FAILURE > STRUCTURAL_MISMATCH >
UNRESOLVED > CANDIDATE > PASS. A float anywhere in the payload, or `sampled` evidence, forces
arithmetic_mode FLOAT_CANDIDATE and caps every PASS/EXACT_FAILURE/STRUCTURAL_MISMATCH at CANDIDATE.
EXACT_FAILURE is relative to the submitted structured input only; it never claims the paper is wrong.
The bundle (`probe_bundle_sha256` over the sorted receipts) is returned, never written, by this package.

Numbers: ints, "a/b" strings or decimal strings (exact `Fraction`).

## Expression AST (boundary_scan)
E := {"const": q} | {"var": id} | {"op": add|mul|sub|div|neg|inv|log|sqrt|abs|pow, "args": [E..], "exp": int}
(`exp` only for pow; arity: add/mul >=2, sub/div 2, others 1.) Domains: {"lo","hi","lo_open","hi_open"}, null = infinite.
Interval arithmetic proves PASS; a violation is EXACT_FAILURE only with an exact rational witness point
in the domain; otherwise UNRESOLVED. `{"name","text_only"}` entries are CANDIDATE.

## Rate AST (rate_ledger)
R := {"mono": {"coef","exp":{v:q},"log":{v:q}}} | {"sum":[R..]} | {"prod":[R..]} | {"ratio":[R,R]}
   | {"pow": R, "e": q} | {"ref": name}.  Variables: {"link":{"base","exp"}} | {"independent":true} | {}.
Comparison of variables with undeclared dependence yields UNRESOLVED.

## Payloads per probe
- quantifier_diff: {provided: Sig, needed: Sig, domain_inclusions?}; Sig = {binders[{quantifier,var,domain}],
  uniform_over[], limit_order[], dimension, dimension_rate, convergence_mode}.
- boundary_scan: {domains, constraints?, expressions[{name,expr,require}]}.
- rate_ledger: {variables, rates?, claims[{id,relation: equal|le|o1,...}]}.
- probability_budget: {claimed_level, claimed_total?, events[{id,prob,per,needed_count,count_used}]?, tests?}.
- convergence_modes: {steps[{id, have, need, bridges[]} | {id, kind:"combine", have_a, have_b, need, bridges[]}]};
  modes AS LP(p) PROB DIST MEAN TIGHT COND_PROB COND_DIST UNCOND_PROB UNCOND_DIST; bridges UI CONSTANT_LIMIT
  TIGHTNESS JOINT_CONVERGENCE BOUNDED UNIQUE_LIMIT_POINT.
- usepoint_matrix: {theorem_id, step_id, hypothesis_sets{id:[hyp]}, chosen_set, records[{hypothesis_id,status,support_refs}]}.
