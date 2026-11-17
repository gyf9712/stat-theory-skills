# Coverage and confidence sets

Routing-grade hypothesis bridges and failure modes; not theorem proofs. One heading per pattern id (the heading text is the reference anchor).

## INFER.COVERAGE_UNIFORM_POSTSELECTION

Confidence-set coverage: pointwise, uniform, post-selection.
Bridge: Pointwise to uniform and fixed to data-selected parameter: both change what the coverage statement means.
Variants (alternative hypothesis sets, 3): POINTWISE_WALD (1); UNIFORM_COVERAGE (1); POST_SELECTION_COVERAGE (1).
Failure modes: POINTWISE_AS_UNIFORM, ZERO_STANDARD_ERROR, SELECTION_IGNORED, SIMULTANEOUS_AS_MARGINAL, BOUNDARY_PARAMETER_INTERVAL, VARIANCE_ESTIMATOR_CONSISTENCY_MISSING, DATA_DEPENDENT_BANDWIDTH.
Ask at the use point: Does the claim name the exact class over which coverage holds?
