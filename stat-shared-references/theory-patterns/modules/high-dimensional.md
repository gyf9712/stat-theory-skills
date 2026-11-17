# High-dimensional statistics

Routing-grade hypothesis bridges and failure modes; not theorem proofs. One heading per pattern id (the heading text is the reference anchor).

## HD.SPARSE_ORACLE_DEBIASED

Sparse oracle inequalities, debiased estimators, Gaussian approximation.
Bridge: Fixed to growing dimension and population to sample: sample RE and the log p factor are the usual drops.
Variants (alternative hypothesis sets, 3): LASSO_ORACLE (1); DEBIASED_NORMALITY (1); GAUSSIAN_APPROXIMATION_MAX (1).
Failure modes: LOGP_LOST_IN_UNION_BOUND, POPULATION_RE_AS_SAMPLE_RE, COORDINATEWISE_AS_SIMULTANEOUS, SPARSITY_TOO_WEAK_FOR_DEBIASING, SELECTION_THEN_NORMAL, TUNING_PARAMETER_BREAKS_EVENT, PROBABILITY_BUDGET_NOT_SUMMED.
Ask at the use point: Which events are intersected, and does the total failure probability stay below the claimed level?
