# Cross-cutting core checks

Routing-grade hypothesis bridges and failure modes; not theorem proofs. One heading per pattern id (the heading text is the reference anchor).

## CORE.QUANTIFIER_SCOPE

Quantifier order, uniformity and constant dependence.
Bridge: Quantifier order, 'uniformly over' sets and constant dependence must match between statement and proof.
Variants (alternative hypothesis sets, 1): SCOPE_ORDER (1).
Failure modes: EXISTS_FORALL_SWAP, FIXED_PARAMETER_AS_UNIFORM, HIDDEN_CONSTANT_DEPENDENCE, AS_VS_IN_PROBABILITY_ORDER, PROOF_COVERS_SMALLER_SCOPE.
Ask at the use point: Does the corrected quantifier order still support the downstream use of this result?

## CORE.DOMAIN_BOUNDARY

Parameter-space endpoints, degenerate laws and domain of every expression.
Bridge: Interior to boundary is the classic bridge: list every endpoint and degenerate parameter value and check each.
Variants (alternative hypothesis sets, 1): ENDPOINT_DEGENERACY (1).
Failure modes: DIVISION_BY_ZERO_AT_ENDPOINT, CLOSED_FOR_HALF_OPEN, ZERO_VARIANCE_STUDENTIZED, EMPTY_SET_EXTREMUM, ROOT_OF_SIGNED_QUANTITY.
Ask at the use point: Is the excluded or degenerate case reachable in the intended application of the theorem?

## CORE.THEOREM_USEPOINT

Hypotheses of a cited theorem verified at the point of use.
Bridge: Theorem statement to use-point local fact: build one row per hypothesis per application.
Variants (alternative hypothesis sets, 1): CITED_THEOREM_APPLICATION (1).
Failure modes: HYPOTHESIS_NOT_CHECKED, WRONG_VERSION, CONCLUSION_STRONGER_THAN_THEOREM, CIRCULAR_USE, SAME_NAME_DIFFERENT_RESULT.
Ask at the use point: If an unmet hypothesis is repaired by an added assumption, which results inherit it?
