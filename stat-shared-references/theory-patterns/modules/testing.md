# Classical testing

Routing-grade hypothesis bridges and failure modes; not theorem proofs. One heading per pattern id (the heading text is the reference anchor).

## TEST.NEYMAN_PEARSON

Neyman-Pearson lemma for simple hypotheses.
Bridge: Simple to composite is the bridge to check: NP proves optimality only at the single alternative.
Variants (alternative hypothesis sets, 1): SIMPLE_VS_SIMPLE (1).
Failure modes: SIMPLE_USED_FOR_COMPOSITE, RANDOMISATION_OMITTED, DATA_DEPENDENT_THRESHOLD, NO_COMMON_DOMINATING_MEASURE, POWER_NOT_UNIFORM.
Ask at the use point: Is the claim about one alternative, or about all alternatives of a composite hypothesis?

## TEST.UMP_UMPU_MLR

UMP via monotone likelihood ratio and UMPU tests in exponential families.
Bridge: Simple to composite and one-sided to two-sided: the optimality class changes with each.
Variants (alternative hypothesis sets, 2): KARLIN_RUBIN (1); UMPU_EXPONENTIAL_FAMILY (1).
Failure modes: TWO_SIDED_UMP, MLR_NOT_VERIFIED, NUISANCE_NOT_CONDITIONED, UNBIASEDNESS_CONDITION_MISSING, SIZE_NOT_SUP_OVER_NULL.
Ask at the use point: Is optimality claimed among all level-alpha tests or only unbiased ones?

## TEST.WILKS.REGULAR

Wilks' theorem and the regular chi-square limit of likelihood ratios.
Bridge: Interior to boundary: a null on the edge of Theta changes the limit law, not just a constant.
Variants (alternative hypothesis sets, 2): WILKS_INTERIOR (1); WILKS_LOCAL_ALTERNATIVES (1).
Failure modes: BOUNDARY_NULL_CHI_SQUARE, NUISANCE_UNIDENTIFIED_UNDER_NULL, MISSPECIFIED_MODEL, DEGREES_OF_FREEDOM_MISCOUNT, SINGULAR_INFORMATION_UNDER_NULL, DIMENSION_GROWS_WITH_N.
Ask at the use point: Is the null interior in all applications (zero variance components, mixture weights at 0)?

## TEST.LAN_CONTIGUITY_LECAM3

Local asymptotic normality, contiguity and Le Cam's lemmas.
Bridge: Fixed to local: LAN is the formal bridge from a fixed-parameter limit to local power and uniform claims.
Variants (alternative hypothesis sets, 2): LAN_FROM_DQM (1); LE_CAM_LEMMAS (1).
Failure modes: CONTIGUITY_FROM_MARGINAL, JOINT_LIMIT_NOT_ESTABLISHED, NON_DQM_MODEL, WRONG_LOCAL_RATE, TUNING_PARAMETER_DEPENDS_ON_H, SINGULAR_INFORMATION_DIRECTION.
Ask at the use point: Does the local power claim need contiguity in both directions?
