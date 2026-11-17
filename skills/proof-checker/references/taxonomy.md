# Issue taxonomy, severity axes, side-condition checklists

> Merged reference file: the parts below are the former `taxonomy.md`, `severity-axes.md`, `side-condition-checklists.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: taxonomy.md -->

## Issue Taxonomy

The authoritative category list is `../../stat-shared-references/proof-audit-schema.md` section 3 (mirror:
`enums.json`); the tables below add descriptions and examples. Do not state a category count anywhere;
`DOMAIN_AMBIGUITY` is part of the set.

### Group A: Logic & Proof Structure

| Category | Description | Example |
|----------|-------------|---------|
| **UNJUSTIFIED_ASSERTION** | Claim stated without proof or reference | "The Hessian splits into Gram blocks" |
| **UNPROVEN_SUBCLAIM** | "Clearly" / "it follows" hides a nontrivial lemma | "By symmetry, the cross-terms vanish" without checking |
| **QUANTIFIER_ORDER** | Wrong order ∀/∃, missing "for sufficiently small κ" | "For all π, there exists ε" vs "there exists ε for all π" |
| **IMPLICATION_REVERSAL** | Uses (A⇒B) as (B⇒A), or claims equivalence with only one direction | |
| **CASE_INCOMPLETE** | Misses boundary/degenerate cases | Singular covariance, zero weight, non-unique argmin |
| **CIRCULAR_DEPENDENCY** | Lemma uses theorem that depends on it | |
| **LOGICAL_GAP** | A step is not justified by what precedes it | B=Θ(1) → β_K=0 without analyzing W |

### Group B: Analysis & Measure Theory

| Category | Description | Example |
|----------|-------------|---------|
| **ILLEGAL_INTERCHANGE** | Swaps limit/expectation/derivative/integral without DCT/MCT/Fubini | Differentiating under E without domination |
| **NONUNIFORM_CONVERGENCE** | Pointwise convergence used as uniform | sup and limit swapped |
| **MISSING_DOMINATION** | DCT cited but no dominating function given | |
| **INTEGRABILITY_GAP** | Uses E|X|^p without proving/assuming finite moments | |
| **REGULARITY_GAP** | Differentiability/Lipschitz/convexity used but not established | |
| **STOCHASTIC_MODE_CONFUSION** | Mixes a.s./in prob./in L²/in expectation | |

### Group C: Model & Parameter Tracking

| Category | Description | Example |
|----------|-------------|---------|
| **MISSING_DERIVATION** | A quantity is used but never derived from the model | Risk functional with undefined B, W |
| **HIDDEN_ASSUMPTION** | Proof silently uses a condition not in the theorem | Gaussianity assumed but not stated |
| **INSUFFICIENT_ASSUMPTION** | Hypotheses too weak for proof (counterexample exists) | Moment conditions admitting 2-point distributions |
| **DIMENSION_TRACKING** | Parameter dependence (d, n, K, ...) not explicit | d enters only through κ |
| **NORMALIZATION_MISMATCH** | Coordinate/scaling conventions inconsistent | Rescaled vs raw coordinates |
| **CONSTANT_DEPENDENCE** | "C" depends on d,n,K but treated as universal | |

### Group D: Scope & Claims

| Category | Description | Example |
|----------|-------------|---------|
| **SCOPE_OVERCLAIM** | Conclusion stated more broadly than proof supports | "β_K=0" with only generic overlap |
| **CITATION_MISMATCH** | Cited theorem's hypotheses not verified at point of use | |

### Group E: Ambiguity

| Category | Description | Example |
|----------|-------------|---------|
| **DOMAIN_AMBIGUITY** | Domain, index range, or type of a symbol not determined by the statement; the proof's validity depends on the reading | "for all $\theta$" with $\Theta$ never fixed; $K$ integer or real? (display action: ask the author for a domain clarification) |

### Group F: Rates, levels, hypotheses, reconstruction, exposition

| Category | Description | Example |
|----------|-------------|---------|
| **UNMET_HYPOTHESIS** | An invoked theorem's hypothesis is not met by the local facts at the point of use | Concentration inequality applied to unbounded, non-sub-Gaussian summands |
| **RATE_ERROR** | A claimed rate, exponent or log factor does not follow from the bounds shown | Claimed $n^{-1/2}$ but the last display gives $n^{-1/3}$ |
| **PROBABILITY_LEVEL** | The probability level or the event is mis-tracked (a union bound lost, "w.h.p." never quantified) | $1-\delta$ in the lemma becomes $1-K\delta$ in the theorem without saying so |
| **UNRECONSTRUCTIBLE** | The step cannot be reconstructed from the text in a reasonable effort (a skip, not a shown error) | "The remaining terms are handled similarly" with different dependence |
| **SKETCH_ONLY** | The argument is a sketch that the paper presents as a proof | "Proof sketch" cited as the full proof of a main theorem |
| **NOTATION** | A symbol is reused or drifts so that the statement can be read two ways (no proof step is wrong) | $\lambda$ is a penalty in Section 2 and an eigenvalue in the proof |
| **OTHER** | A real issue that fits none of the categories above (state why in the summary) | |

The category names above are exactly `issue_categories_known` of `enums.json`; the CLI rejects any other
category, so map a finding onto the nearest name and describe the specifics in the summary.

---

<!-- PART: severity-axes.md -->

## Two-Axis Severity System

### Axis A — Proof Status (what is wrong)

| Status | Meaning |
|--------|---------|
| **INVALID** | Statement false as written (counterexample exists or contradiction) |
| **UNJUSTIFIED** | Could be true, but current proof does not establish it |
| **UNDERSTATED** | True only after strengthening assumptions |
| **OVERSTATED** | True only after weakening conclusion / adding qualifiers |
| **UNCLEAR** | Ambiguous notation / definition drift (not wrong per se) |

### Axis B — Impact (how much breaks)

| Impact | Meaning |
|--------|---------|
| **GLOBAL** | Breaks main theorem or core dependency chain |
| **LOCAL** | Affects a side result but not the main theorem |
| **COSMETIC** | Exposition only |

### Severity (computed)

Severity is S0-S3, **computed by the CLI** from Axis A x Axis B and the dependency graph; submit the axes,
not a level. The full Axis A x Axis B table (every combination defined, `INVALID + COSMETIC` rejected),
the legacy mapping (`FATAL -> S0`, `CRITICAL -> S0/S1` by critical path, `MAJOR -> S1/S2`,
`MINOR -> S3`; `proof_index` `CRITICAL/HIGH/MEDIUM/LOW -> S0..S3`), and the responsibility dimension
(the `responsibility` values in `enums.json`, listed in the generated table of `proof-audit-schema.md`
section 3) are in `proof-audit-schema.md` section 2-3. The legacy labels appear
only in the compatibility export.

**Failure certificate.** S0, S1, and every INVALID issue require one: an explicit counterexample, a
failing step (premise, claimed conclusion, invalid rule), an unmet theorem hypothesis, a cycle path, or a
statement diff. Without it the issue is `CANDIDATE`/`SUSPECT`. Floating-point and random-search evidence is
only ever a `CANDIDATE`. If you realize you misread the text, record disposition
`CHECKER_MISREAD` on a dismissed issue (not a paper issue, excluded from counts) instead of deleting the record.

---

<!-- PART: side-condition-checklists.md -->

## Side-Condition Checklists for Common Theorems

When the proof invokes any of the following, require explicit verification of ALL listed conditions:

| Theorem | Required Conditions |
|---------|-------------------|
| **DCT** (Dominated Convergence) | Pointwise a.e. convergence + integrable dominating function |
| **MCT** (Monotone Convergence) | Monotone increasing + non-negative |
| **Fubini/Tonelli** | Product measurability + integrability (Fubini) or non-negative (Tonelli) |
| **Leibniz integral rule** | Continuity of integrand + dominating function for derivative |
| **Implicit Function Theorem** | Continuous differentiability + non-singular Jacobian |
| **Taylor with remainder** | Sufficient differentiability + remainder form (Lagrange/integral) |
| **Jensen's inequality** | Convexity of function + integrability |
| **Cauchy-Schwarz** | Correct inner product space + integrability of both factors |
| **Weyl/Davis-Kahan** | Symmetry/Hermiticity + perturbation bound conditions |
| **Analytic continuation** | Domain connectivity + identity theorem conditions |
| **WLOG reduction** | Invariance under claimed symmetry + reduction is reversible |
