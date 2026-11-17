"""Held-out routing check: six original textbook-style theorem snippets, written BEFORE any trigger tuning.

Gold = the one registry pattern a statistician would name as the theorem family. Primary = highest-scoring
non-CORE candidate (CORE.* are cross-cutting). The set is fixed; do not add snippets after tuning to hide a miss.
"""
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from proofaudit.theory import registry as R, routing as T  # noqa: E402

HELDOUT = {
    "h1_cramer_rao_expfam": ("DEC.CRAMER_RAO.REGULARITY", r"""
\begin{theorem}
Let $X_1,\dots,X_n$ be an i.i.d. sample from the exponential family
$p_\theta(x)=h(x)\exp\{\theta T(x)-A(\theta)\}$ with $\theta$ in an open interval. If $W(X)$ is an unbiased
estimator of $g(\theta)$ with finite variance, then
\[ \operatorname{Var}_\theta(W)\ \ge\ \frac{g'(\theta)^2}{n\,I(\theta)},\qquad I(\theta)=A''(\theta), \]
where $I(\theta)$ is the Fisher information; differentiation under the integral sign is justified because the
support does not depend on $\theta$.
\end{theorem}
\begin{proof}
Apply the Cauchy--Schwarz inequality to $W$ and the score $\partial_\theta\log p_\theta(X)$, whose mean is zero
and whose variance is $nI(\theta)$.
\end{proof}"""),
    "h2_slln_martingale_differences": ("PROB.LLN", r"""
\begin{theorem}
Let $(\xi_k)_{k\ge1}$ be a martingale difference sequence with respect to a filtration $(\mathcal F_k)$ and
suppose $\sum_{k\ge1} k^{-2}\,\mathbb{E}\,\xi_k^2<\infty$. Then the strong law of large numbers holds:
$n^{-1}\sum_{k=1}^n \xi_k \to 0$ almost surely.
\end{theorem}
\begin{proof}
The process $M_n=\sum_{k\le n}\xi_k/k$ is an $L^2$-bounded martingale, hence converges almost surely.
Kronecker's lemma gives $n^{-1}\sum_{k\le n}\xi_k\to0$ almost surely.
\end{proof}"""),
    "h3_bootstrap_mean": ("RESAMPLE.BOOTSTRAP_SUBSAMPLING", r"""
\begin{theorem}
Let $X_1,\dots,X_n$ be i.i.d. with mean $\mu$ and variance $\sigma^2\in(0,\infty)$, and let
$X_1^*,\dots,X_n^*$ be drawn with replacement from the empirical distribution $\hat F_n$. Then
\[ \sup_{t\in\mathbb{R}}\Big|\,\mathbb{P}^*\big(\sqrt n(\bar X_n^*-\bar X_n)\le t\big)-\mathbb{P}\big(\sqrt n(\bar X_n-\mu)\le t\big)\Big|\to 0 \]
in probability, so the nonparametric bootstrap percentile interval is asymptotically valid.
\end{theorem}
\begin{proof}
Conditionally on the sample, the bootstrap observations are i.i.d. from $\hat F_n$; check the Lindeberg condition
for the triangular array and use P\'olya's theorem to upgrade weak convergence to uniform convergence.
\end{proof}"""),
    "h4_lasso_oracle": ("HD.SPARSE_ORACLE_DEBIASED", r"""
\begin{theorem}
Let $y=X\beta^0+\varepsilon$ with $\varepsilon\sim N(0,\sigma^2 I_n)$, $\|\beta^0\|_0=s$, and suppose the design
satisfies the restricted eigenvalue condition with constant $\kappa>0$. For $\lambda=4\sigma\sqrt{\log p/n}$, the
Lasso estimator $\hat\beta$ satisfies, with probability at least $1-p^{-1}$,
\[ \frac1n\|X(\hat\beta-\beta^0)\|_2^2\le \frac{16\,\sigma^2}{\kappa^2}\,\frac{s\log p}{n},
\qquad \|\hat\beta-\beta^0\|_1\le \frac{16\sigma}{\kappa^2}\,s\sqrt{\frac{\log p}{n}}. \]
\end{theorem}
\begin{proof}
By optimality of $\hat\beta$ and the sparsity of $\beta^0$, the error vector lies in the cone
$\|\delta_{S^c}\|_1\le3\|\delta_S\|_1$; the claim follows from the basic inequality and the restricted eigenvalue condition.
\end{proof}"""),
    "h5_ump_expfam": ("TEST.UMP_UMPU_MLR", r"""
\begin{theorem}
Let $X$ have density $p_\theta(x)=h(x)\exp\{\theta T(x)-A(\theta)\}$ with $\theta\in\mathbb{R}$. For testing
$H_0:\theta\le\theta_0$ against $H_1:\theta>\theta_0$ at level $\alpha$, the test
$\phi(x)=\mathbf 1\{T(x)>c\}+\gamma\,\mathbf 1\{T(x)=c\}$ with $\mathbb{E}_{\theta_0}\phi(X)=\alpha$ is uniformly
most powerful, and its power function is nondecreasing in $\theta$.
\end{theorem}
\begin{proof}
The family has a monotone likelihood ratio in $T$. Apply the Neyman--Pearson lemma to each simple pair
$\theta_0<\theta_1$ and note the critical region does not depend on $\theta_1$.
\end{proof}"""),
    "h6_ustat_clt": ("EST.USTAT.HOEFFDING", r"""
\begin{theorem}
Let $X_1,\dots,X_n$ be i.i.d. and $U_n=\binom n2^{-1}\sum_{i<j}h(X_i,X_j)$ a U-statistic with symmetric kernel $h$,
$\mathbb{E}h(X_1,X_2)=\theta$ and $\mathbb{E}h^2<\infty$. Put $h_1(x)=\mathbb{E}[h(x,X_2)]-\theta$ and
$\zeta_1=\operatorname{Var}(h_1(X_1))>0$. Then $\sqrt n\,(U_n-\theta)\xrightarrow{d}N(0,4\zeta_1)$.
\end{theorem}
\begin{proof}
Use the Hoeffding decomposition $U_n-\theta=\frac2n\sum_i h_1(X_i)+R_n$, where $R_n$ is a degenerate U-statistic
with $\mathbb{E}R_n^2=O(n^{-2})$, then apply the classical central limit theorem to the linear term.
\end{proof}"""),
}

MIN_HELDOUT_PRIMARY = 5


def primary_of(route):
    """Highest-scoring non-CORE candidate (the router's own definition when it exposes one)."""
    if "primary" in route:
        return route["primary"]
    cs = [c for c in route["candidates"] if not c["pattern_id"].startswith("CORE.")]
    return cs[0]["pattern_id"] if cs else None


class HeldoutRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = R.load_registry()

    def results(self):
        out = {}
        for name, (gold, text) in sorted(HELDOUT.items()):
            r = T.route_unit(text, self.reg)
            out[name] = (gold, primary_of(r), [c["pattern_id"] for c in r["candidates"]])
        return out

    def test_gold_ids_are_registered(self):
        for gold, _ in HELDOUT.values():
            self.assertIn(gold, self.reg.patterns)

    def test_heldout_primary_recall(self):
        res = self.results()
        hits = sum(g == p for g, p, _ in res.values())
        for n, (g, p, c) in res.items():
            print("  %s gold=%s primary=%s %s" % (n, g, p, "OK" if g == p else "MISS"), file=sys.stderr)
        self.assertGreaterEqual(hits, MIN_HELDOUT_PRIMARY, "held-out primary recall %d/6" % hits)

    def test_heldout_gold_is_candidate(self):
        res = self.results()
        missing = [n for n, (g, _, c) in res.items() if g not in c]
        self.assertLessEqual(len(missing), 1, missing)


if __name__ == "__main__":
    unittest.main()
