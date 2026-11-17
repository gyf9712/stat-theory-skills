# Classical estimation

Routing-grade hypothesis bridges and failure modes; not theorem proofs. One heading per pattern id (the heading text is the reference anchor).

## EST.MLE.EXISTENCE_IDENTIFICATION

Existence, uniqueness and identification for likelihood maximisers.
Bridge: Population to sample and interior to boundary: existence and uniqueness are properties of the sample.
Variants (alternative hypothesis sets, 3): COMPACT_USC_EXISTENCE (1); CONCAVE_EXPFAM_EXISTENCE (1); KL_IDENTIFICATION (1).
Failure modes: BOUNDARY_MAXIMISER, UNBOUNDED_LIKELIHOOD, NON_UNIQUE_ARGMAX, MEASURABILITY_OF_ARGMAX, LOCAL_ONLY_IDENTIFIABILITY, SEPARATION_NONEXISTENCE.
Ask at the use point: Does the failure of existence occur with probability tending to zero, so that consistency still holds?

## EST.MLE.CONSISTENCY_WALD

Consistency of likelihood and M-estimators (Wald, argmax uniform convergence).
Bridge: Pointwise to uniform: the argmax needs the uniform law and a well-separated maximum.
Variants (alternative hypothesis sets, 2): WALD_COMPACT (1); ARGMAX_UNIFORM (1).
Failure modes: POINTWISE_LAW_ONLY, NOT_WELL_SEPARATED, NONCOMPACT_ESCAPE, MISSPECIFICATION_TARGET, ROOT_OF_SCORE_AS_MAXIMISER, DIMENSION_GROWS.
Ask at the use point: Is consistency needed with a rate downstream (localization), or only the weak version?

## EST.MLE.ASYMPTOTIC_NORMALITY

Asymptotic normality of the MLE and smooth M-estimators.
Bridge: Fixed to growing dimension and interior to boundary: check the remainder on a neighbourhood, not at a point.
Variants (alternative hypothesis sets, 2): CRAMER_REGULAR (1); SMOOTH_M_SANDWICH (1).
Failure modes: BOUNDARY_PARAMETER_NORMAL, SINGULAR_INFORMATION, INFORMATION_EQUALITY_UNDER_MISSPEC, SUPPORT_DEPENDS_ON_THETA, CONSISTENCY_ASSUMED, REMAINDER_NOT_UNIFORM_IN_NEIGHBOURHOOD.
Ask at the use point: Is theta0 interior in the intended application?

## EST.MZ_GMM.LINEARIZATION

Z-estimator, M-estimator and GMM linearization.
Bridge: Population to sample: derivative of the population map at theta0, plus equicontinuity for the remainder.
Variants (alternative hypothesis sets, 3): Z_ESTIMATOR_LINEARIZATION (1); SMOOTH_MEAN_VALUE (1); GMM_ASYMPTOTICS (1).
Failure modes: WEAK_OR_RANK_DEFICIENT_IDENTIFICATION, NO_EQUICONTINUITY, REMAINDER_RATE_MISTAKE, NONSMOOTH_MOMENT, DEGREES_OF_FREEDOM_MISCOUNT, EXPANSION_POINT_RANDOM.
Ask at the use point: Is the remainder rate the load-bearing assumption for the final interval?

## EST.USTAT.HOEFFDING

U-statistics: Hoeffding decomposition, nondegenerate and degenerate limits.
Bridge: Nondegenerate to degenerate kernel: test zeta_1 > 0 at every admitted parameter value.
Variants (alternative hypothesis sets, 2): NONDEGENERATE_U (1); DEGENERATE_U (1).
Failure modes: DEGENERATE_NORMAL_CLAIM, NONSYMMETRIC_KERNEL, INFINITE_SECOND_MOMENT, GROWING_ORDER_OR_KERNEL, DEPENDENT_OBSERVATIONS.
Ask at the use point: Is the null of the test exactly the degenerate case?
