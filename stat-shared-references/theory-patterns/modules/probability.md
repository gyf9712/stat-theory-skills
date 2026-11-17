# Probability and convergence

Routing-grade hypothesis bridges and failure modes; not theorem proofs. One heading per pattern id (the heading text is the reference anchor).

## PROB.CONVERGENCE_MODES_UI

Modes of convergence, uniform integrability and domination.
Bridge: In-distribution to in-probability, in-probability to expectation, marginal to joint: each needs its own condition.
Variants (alternative hypothesis sets, 3): MODE_HIERARCHY (1); EXPECTATION_CONVERGENCE (2).
Failure modes: DISTRIBUTION_USED_AS_PROBABILITY, EXPECTATION_WITHOUT_UI, MARGINAL_AS_JOINT, PROBABILITY_TO_AS, DOMINATION_DEPENDS_ON_N, BOUNDED_MOMENT_AS_UI.
Ask at the use point: Is the weaker mode enough for the later step that consumes it?

## PROB.LLN

Weak and strong laws of large numbers.
Bridge: Pointwise to uniform and fixed sequence to triangular array are the two silent upgrades.
Variants (alternative hypothesis sets, 3): WEAK_LLN (2); STRONG_LLN (1).
Failure modes: SLLN_FROM_WEAK_CONDITIONS, INFINITE_MEAN, TRIANGULAR_ARRAY_AS_SEQUENCE, DEPENDENCE_WITHOUT_ERGODICITY, POINTWISE_AS_UNIFORM_LLN, RANDOM_SAMPLE_SIZE.
Ask at the use point: Is convergence in probability enough for the consistency step that uses this law?

## PROB.CLT.LINDEBERG_LYAPUNOV

Central limit theorems: iid, Lindeberg-Feller, Lyapunov.
Bridge: Fixed to local/uniform and iid to triangular: Lindeberg must be computed for the actual array.
Variants (alternative hypothesis sets, 3): IID_CLT (1); LINDEBERG_FELLER (1); LYAPUNOV (1).
Failure modes: ZERO_OR_VANISHING_VARIANCE, FIXED_PARAMETER_CLT_UNIFORM, INFINITE_VARIANCE, DEPENDENT_SUMMANDS_AS_INDEPENDENT, LINDEBERG_NOT_VERIFIED, RANDOM_NORMALISATION.
Ask at the use point: Does the limit law enter a variance estimator or interval downstream?

## PROB.CMT_SLUTSKY_DELTA

Continuous mapping, Slutsky and the delta method.
Bridge: Slutsky needs a constant limit; the delta method needs a nonzero derivative at the true parameter.
Variants (alternative hypothesis sets, 3): CONTINUOUS_MAPPING_SLUTSKY (2); DELTA_METHOD (1).
Failure modes: SLUTSKY_NONCONSTANT_LIMIT, DELTA_AT_ZERO_DERIVATIVE, DISCONTINUITY_IN_SUPPORT, DIVISION_BY_VANISHING_LIMIT, DELTA_UNIFORM_CLAIMED, CONSISTENCY_OF_NORMALISER_ASSUMED.
Ask at the use point: Does the plug-in variance appear in a confidence interval that needs uniformity?

## PROB.CONDITIONAL_EXPECTATION_STOPPING

Conditional expectation calculus, optional stopping and random indices.
Bridge: Deterministic to random index: check adaptedness, filtration identity and integrability before any identity.
Variants (alternative hypothesis sets, 3): CONDEXP_CALCULUS (1); OPTIONAL_STOPPING (2).
Failure modes: NOT_A_STOPPING_TIME, FILTRATION_MISMATCH, OPTIONAL_STOPPING_WITHOUT_UI, PULL_OUT_WITHOUT_INTEGRABILITY, OFF_BY_ONE_ADAPTEDNESS, RANDOM_SUM_WALD.
Ask at the use point: Does a counterexample with a small bounded horizon refute the claimed identity?
