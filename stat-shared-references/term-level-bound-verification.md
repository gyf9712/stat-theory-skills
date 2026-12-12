# Term-Level Bound Verification

Extracted from `theory-simulation` Step 1C′ and Step A2. The skill states the contract;
this file holds the protocol, the diagnostics, and the pitfalls. The mechanical half is
`scripts/bound_terms_check.py` (in the writing repo's `stat-shared-references/scripts/`, next to
`stat_consistency.py`, which it imports; cross-repo like `cache_queue_lint.py`).

A slope tells you a bound has the right *shape*. It does not tell you the bound has the
right *terms*. A bound `E‖θ̂−θ*‖² ≤ C₁σ²s log d/n + C₂ b_n² + C₃ r_n` can show slope −1
while the bias term is mis-specified, the variance term carries the wrong dependence on
`d`, or the explicit constant is violated at small `n`. This protocol makes the
simulation answer for each term separately.

---

## 1. Match levels

Every claim that states a bound, a rate, or an interval formula is assigned a **match
level** in the ledger. The level is what the evidence reaches, not what is hoped for.

| Level | Name | What is verified | Typical evidence |
|---|---|---|---|
| **T** | Trend | the exponent on the path variable | weighted log–log slope, local slopes, normalized-loss plot (Step 1C) |
| **E** | Envelope | the stated inequality `LHS ≤ RHS` holds, with explicit constants, at every cell | one-sided upper confidence limit of LHS below RHS; tightness ratio LHS/RHS reported |
| **TL** | Term-level | each term of the bound is matched in form, parameter dependence, and constant | per-term exponent vector, per-term ratio to its analytic value, dominance and crossover table |

Required level is set by what the theorem states:

| Theorem states | Required | Ceiling if lower |
|---|---|---|
| $O_P(\cdot)$ / $\Theta(\cdot)$ rate, implicit constants | `T` | none: `YES[strong]` is reachable at `T` if every dimension holds |
| one explicit inequality $L\le C\,r_n$, explicit $C$ | `E` | `PARTIAL[constant]` if $C$ is never checked |
| explicit multi-term bound (sum or max) or explicit interval / variance formula | `TL` | `PARTIAL[term]` |

Rules:

1. No `YES[*]` is reachable while the required level is unmet. Priority changes the
   severity of the gap, not the state.
2. Do not invent a term decomposition the theorem does not state. A claim with implicit
   constants has `T` as its required level and its ceiling.
3. A **violated** explicit inequality is `CONTRADICTED[constant]` or `CONTRADICTED[term]`
   only when a violation is *shown* (the lower confidence limit exceeds the bound),
   after the CONTRADICTED protocol (Step A2.5). Failing to certify the inequality is
   `PARTIAL[precision]`, never a contradiction. Check the strictness of the stated
   condition first: `c > m` and `c ≥ m` are different claims, and the test must be run at
   the condition as stated.
4. A pass at any level is a statement about the grid. It is never a proof (Step 5).

**Decision rule used by the checker.** `PASS` means the whole confidence interval lies
inside a *pre-declared* tolerance band (equivalence logic). `FAIL` means the interval lies
entirely outside the band, or a violation is shown. Everything in between is `WARN`: the
data cannot decide at this precision. A target inside the interval is *not* a pass,
because low precision would then pass every wrong constant.

---

## 2. Bound anatomy (declare before running)

For every TL claim, write the anatomy before any simulation is launched. It is the
term-level analogue of "declare the loss object".

```markdown
### Bound anatomy — Claim {id} ({theorem ref})
Bound: LHS ≤ T₁ + T₂ + … + T_K          (state sum vs max vs product)
LHS: [exact quantity, norm, expectation vs high-probability, loss object]
| Term | Formula in (n,d,s,…) | Constant | Mechanism | Isolating device | Measured proxy | Attainable? |
|------|----------------------|----------|-----------|------------------|----------------|-------------|
| T₁   | …                    | explicit c₁ / implicit | variance | oracle bias = 0 | Var(θ̂) | yes |
| T₂   | …                    | …        | approximation bias | noiseless run | ‖E θ̂ − θ*‖² | yes |
| T₃   | …                    | …        | remainder | large-n limit | R_n | n/a |
Regimes: [the region of the parameter space where each term dominates; predicted crossover points]
```

Column meanings:

- **Constant**: `explicit` if the theorem gives a numerical or closed-form constant,
  `implicit` if it hides it in `O(·)`.
- **Isolating device**: the design that makes this term the only one active (below).
- **Measured proxy**: a quantity the simulation can compute that equals the term's
  mechanism, using the known truth.
- **Attainable?**: whether some DGP in the assumption class makes the term tight. A
  bound is a worst case, so a term that no admissible DGP attains cannot be matched by
  any simulation. Record it as `upper-bound only`.

---

## 3. Isolation devices

A term cannot be matched from the total error alone, because the total mixes terms. Use at
least one of the following per term.

1. **Component decomposition with known truth.** The simulation knows θ*, so it can split
   the error into the pieces the proof splits it into: `θ̂ − θ* = (θ̂ − θ̄) + (θ̄ − θ*)`
   with `θ̄` the population-level or oracle-fitted version. Measure each piece. This is
   the strongest device because it tests the proof's own decomposition.
2. **Regime isolation.** Choose a path on which one term dominates by a stated factor
   (for example `s log d/n` fixed small and the bias knob large). Report the dominance
   ratio per cell. A regime counts as isolating only when the dominance ratio exceeds a
   stated threshold (default 10).
3. **Switch-off design.** Zero a nuisance, make noise vanish, use the oracle for the
   nuisance, or use the noiseless limit, so that all other terms are exactly or nearly
   zero.
4. **Multivariate exponent fit.** Vary all path variables on a factorial grid and fit
   `log(value) = a + Σ_j β_j log(p_j)`. Compare the vector `β̂` with the exponents the
   term claims, using a joint confidence region or per-coordinate intervals. This
   identifies dependence on `d`, `s`, signal strength, and not only on `n`.
5. **Crossover location.** If two terms cross at a predicted `n*` (or `d*`), check that
   the empirical error changes slope near it. A crossover that appears at a very
   different location than the formula predicts means a constant or exponent is wrong,
   even when each regime shows the right slope.

---

## 4. Diagnostics

All diagnostics use MCSE-weighted regression and report intervals. None uses a bare point
comparison. `scripts/bound_terms_check.py` implements 4.1 to 4.6. Its intervals treat each
cell's MCSE as known, re-evaluate the delta-method scale at the fitted value (weights built
from the observed value are correlated with the noise), and inflate by the Birge ratio. They
are approximate; confirm a final claim with a replicate-level bootstrap.

### 4.1 Envelope (level E) and reconciliation

For every cell, with a simultaneous level (the family-wise $\alpha$ split across cells):

- `PASS` if $\hat L + z\,\mathrm{MCSE} \le \mathrm{RHS}$;
- `FAIL` only if $\hat L - z\,\mathrm{MCSE} > \mathrm{RHS}$, a violation shown;
- `WARN` otherwise (not certified at this precision).

Report the tightness ratio $\hat L/\mathrm{RHS}$ (min, median, max) and the cell where it
peaks. A bound that holds with ratio $10^{-3}$ everywhere is valid and uninformative; it
supports the inequality, not the terms.

Two reconciliations are mandatory before any term is read:

- **RHS reconciliation**: $\mathrm{RHS} = \text{factor}\cdot\mathrm{AGG}(\text{analytic terms})$,
  with AGG the sum or the max the theorem uses. Otherwise the listed terms are not the
  stated bound.
- **LHS reconciliation**: $\mathrm{LHS} = \mathrm{AGG}(\text{measured components})$. The LHS and
  its components come from the same replicates and are strongly correlated, so an
  independent-sum MCSE is not valid and is not used. Either declare `lhs_identity` (an exact
  additive split on shared replicates, sum only) or supply `lhs_diff_mcse`, the replicate-level
  MCSE of $\mathrm{LHS}-\mathrm{AGG}(\text{components})$; for a max, bootstrap that difference.
  With neither the check is `NOT_CHECKED` and no `TL` is reachable. Overlapping, omitted or
  non-additive proxies (a cross term, for example) fail it and are measured as their own
  component.

### 4.2 Per-term ratio and form (level TL)

For term $T_k$ with an explicit constant, form $\rho_k = \text{measured}_k/\text{analytic}_k$ per
cell, on the log scale with the analytic term's own error included (`analytic_mcse`) or
declared exact (`analytic_exact`). An undeclared analytic error blocks a clean TL. Analytic error enters only the ratio regression (not the exponent regression), and is treated as independent of the measured error: when both are simulated jointly, supply replicate-level paired values instead.

- **Form**: regress $\log\rho_k$ on the centred log path variables. Each slope's interval must lie
  inside $\pm$ the slope tolerance (default 0.10). A drift means the term's dependence on that
  variable is not the stated one.
- **Level**: the intercept is the fitted ratio at the *centre of the grid*. It is not an
  asymptotic plateau. Use `fit_min` to restrict the fit to a pre-declared asymptotic window
  and say so in the report, and require the interval to lie within a factor $1+r$ of 1, that is in $[1/(1+r),\,1+r]$
  (default $r=0.10$).
- **Attained terms** (sharpness claim) must land inside the band; **upper terms** must stay
  below the stated value with the simultaneous one-sided limit, and the median ratio is the
  term's empirical tightness.
- **Implicit constants** are estimated: report the centre ratio with its interval as an
  estimate, never as verified, and check it is stable across path variables and DGP families.
- **Lack of fit** (residual scatter beyond the stated MCSE) is reported on its own as `WARN`.
  The Birge inflation widens the intervals, so a pass under lack of fit is weaker than it
  looks, and the form of the term should be re-examined.

### 4.3 Exponent vector

Weighted regression of $\log(\text{measured}_k)$ on $\log p_j$ for every path variable. Each
claimed exponent is compared by equivalence within an exponent tolerance (default 0.15),
with the family-wise level split over coordinates. A path variable that does not vary on
the grid cannot be fitted: `NOT_CHECKED[grid]`. Collinear path variables (for example
$d\propto n$) give a degenerate design and also `NOT_CHECKED[grid]`.

Log factors ($\log d$, $\log n$) are not separable from small power changes on a short grid.
State the grid range of the log factor, and either include the log in the regressors with its
claimed exponent, or declare that the log factor is untested.

### 4.4 Exercised and isolated

For each term the analytic share $T_k/\mathrm{AGG}$ and the dominance ratio
$T_k/\mathrm{AGG}(\text{others})$ per cell.

- **Exercised**: share $\ge$ `min_share` (default 5%) in some cell. Below that everywhere the
  term was never tested, and the check fails.
- **Isolated**: dominance ratio $\ge$ `isolation_ratio` (default 10) in some cell, or the term
  is isolated by design (component decomposition from the known truth, or a switch-off
  design, declared in `isolated_by`). A term that is exercised but neither dominant nor
  isolated by design is confounded with its neighbours: `WARN`.

### 4.5 High-probability bounds

For $P(\mathrm{LHS} > \mathrm{RHS}_\delta)\le\delta$, count exceedances $X$ of $B$ per cell
and use exact Clopper–Pearson limits at the simultaneous level:

- `PASS` if the upper limit is $\le\delta$;
- `FAIL` only if the lower limit exceeds $\delta$ (for example $X=15$, $B=100$, $\delta=.05$);
- `WARN` otherwise. $X=6$, $B=100$, $\delta=.05$ is a point estimate above $\delta$ with no
  evidence against the bound, so it is not a violation.

Choose $B$ so that the upper limit can fall below $\delta$ at all: the 95% upper limit at
$X=0$ is about $3/B$, so $\delta=0.01$ needs $B\gtrsim 300$.

### 4.6 Interval and variance formulas

For a CI half-width or variance formula $h(n,\cdot)$, compare the mean model-based value with
the empirical SD of the estimator (EmpSE vs ModSE) per cell with MCSE on both, and add the
coverage check. A half-width that matches in exponent but is off by a constant factor fails
TL even when coverage is nominal, because coverage can be nominal for the wrong reason
(conservative terms cancelling). Say which it is.

### 4.7 Lower bounds and minimax

A simulation cannot verify a minimax lower bound
$\inf_{\hat\theta}\sup_{P\in\mathcal P}R_P(\hat\theta)\ge L$. Finding a DGP at which one chosen
estimator has risk above $L$ proves nothing, since a poor estimator does that at any DGP. What
a simulation can do: (i) probe for a least-favourable DGP for the *specified* estimator and see
whether the upper bound's rate and the lower bound's rate can meet; (ii) show that a claimed
matching upper bound is attained there. Both are evidence about the upper bound's sharpness
and stay `HYPOTHESIS-ONLY` for the lower bound. A pass on a lower-bound claim comes from the
analytic proof, and the claim is `PARTIAL[identification-mismatch]` in this ledger until it is
cited to one.

---

## 5. Pitfalls

1. **Loose bounds cannot be matched.** If no admissible DGP attains a term, the
   simulation will show the empirical error below it with a different slope. That is
   not a contradiction. Record the term `upper-bound only` and say which DGP family was
   tried. A persistent gap points to a sharper theorem, which enters the ledger as
   `HYPOTHESIS-ONLY` (Step 5), never as a confirmed improvement.
2. **Remainder terms at small `n`.** Higher-order terms inflate the small-`n` cells.
   Report the remainder share, fit leading-term diagnostics on cells where the remainder
   share is below the stated bound, and show the excluded cells.
3. **Constants hidden in `O(·)` depend on the DGP.** Matching `C` across two DGPs is a
   statement about those DGPs.
4. **Strict vs non-strict conditions.** Test thresholds at the stated condition. A
   condition `c_k > m_k` is violated at `c_k = m_k`.
5. **Finite-grid claims.** TL on a grid supports "no term mismatch was detected at
   these cells, at this precision". It does not support "the bound is sharp".
6. **Truth error.** The analytic term is evaluated at the truth. Its own numerical
   error (quadrature, Monte Carlo evaluation of a population quantity) must be far
   below the MCSE of the measured proxy, or the comparison tests the quadrature.
7. **Sum versus max.** A bound written as a sum can be matched with `max` up to a factor
   2, which hides a constant. State which form the theorem uses and use the same.
8. **Norm and loss object.** The measured proxy must use the same norm, scaling and
   expectation as the term. A term stated for `‖·‖_∞` is not matched by an `ℓ₂` proxy.
9. **Selection.** Report every cell, including those excluded by the remainder rule.

---

## 6. Ledger entry

For every TL-eligible claim, the ledger row carries, in addition to priority and state,

```
required_level: T | E | TL      reached_level: T | E | TL-candidate | none
terms: T₁ [matched / upper-bound only / not isolated], …
constants: explicit [checked at k cells / not checked], implicit [estimated C_k = … ± …]
```

State rules are in Section 1. `bound_terms_check.py` produces the numbers for these lines
and a mechanical `match_level` check (`E` or `TL-candidate`; trend level `T` is assessed by
Step 1C); it does not assign the state. A state is a judgment on all adequacy dimensions, and
the script decides only the mechanical checks. Exit code 3 means no check failed but the
required level was not reached.

---

## 7. Codex gate

Term-level claims involve rates, constants and quantifiers, so the medium review in
`CODEX_PROTOCOL.md` applies: the anatomy table, the choice of isolating device, and every
`CONTRADICTED[term|constant]` go to Codex before the verdict is written. Codex is an
adversarial reviewer here, not a verifier. Record ACCEPT, PUSH BACK or CLARIFY.

---

## 8. Known limitations of the checker

- Intervals treat each cell's MCSE as known and inflate by the reduced chi-square when scatter
  exceeds it; they are approximate. The stage-1 fit that fixes the weights is unweighted OLS and
  is not robust to one extreme cell: inspect residuals, and confirm a final claim with a
  replicate-level bootstrap.
- `alpha` is per diagnostic. Cells and coordinates are Bonferroni-split within a diagnostic; there
  is no joint control across diagnostics, terms, or the drift and exponent families.
- Analytic and measured errors are treated as independent. No covariance input is supported.
- LHS reconciliation uses a fixed 3-MCSE rule on the replicate-level difference (or an exact
  identity on shared replicates, sum only). `max` aggregation needs the user's own bootstrap of
  the difference.
- Only the mechanical level (`E`, `TL-candidate`) is computed; trend level `T` and every ledger
  state remain judgments made in the skill.

