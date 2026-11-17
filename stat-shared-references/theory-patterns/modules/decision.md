# Decision theory

Routing-grade hypothesis bridges and failure modes; not theorem proofs. One heading per pattern id (the heading text is the reference anchor).

## DEC.SUFFICIENCY_COMPLETE_RB_LS

Sufficiency, completeness, Rao-Blackwell and Lehmann-Scheffe.
Bridge: Theorem name to local fact: completeness is a property of the full family, not of one statistic's formula.
Variants (alternative hypothesis sets, 3): FACTORIZATION (1); RAO_BLACKWELL (1); LEHMANN_SCHEFFE (1).
Failure modes: LS_WITHOUT_COMPLETENESS, FACTORISATION_SUPPORT_DROPPED, SUFFICIENT_FOR_SUBFAMILY_ONLY, NONCONVEX_LOSS, COMPLETENESS_ON_RESTRICTED_PARAMETER_SET, UNBIASED_ESTIMATOR_DOES_NOT_EXIST.
Ask at the use point: Does the result require UMVUE or only an improvement of risk?

## DEC.CRAMER_RAO.REGULARITY

Cramer-Rao and information inequalities: regularity conditions.
Bridge: Interior to boundary and fixed to local: support dependence kills the bound before any other check.
Variants (alternative hypothesis sets, 2): SCALAR_UNBIASED_BOUND (1); VECTOR_INFORMATION_INEQUALITY (1).
Failure modes: SUPPORT_DEPENDS_ON_THETA, BIASED_ESTIMATOR_UNBIASED_BOUND, ASYMPTOTIC_BOUND_POINTWISE, INTERCHANGE_NOT_JUSTIFIED, SINGULAR_INFORMATION, ATTAINMENT_BEYOND_EXPFAM.
Ask at the use point: Does the claim need attainability or only the inequality?
