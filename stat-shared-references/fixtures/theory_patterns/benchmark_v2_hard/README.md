# Theory-pattern hard benchmark v2 (semantic only)

Ten original statistics-theory units (`templates/`, 70-140 lines of LaTeX each): a theorem, two to four supporting
lemmas, and a multi-step proof that chains them. Each template is mathematically correct as written. Each has one
declared mutation (`specs/`): one exact find -> replace (occurrence count 1) that introduces a genuine defect in a
middle or late step or in a lemma statement/use. 10 clean + 10 mutated = 20 blind units.

v1 was too easy (25-60 line excerpts, one obvious change; both an unaided checklist reviewer and a theory-layer
reviewer scored 12/12). v2 is meant to separate reviewers: long chained proofs, defects that need re-derivation
(constants, a block inverse, a sigma-field inclusion, a union-bound index set, a sign constraint), and every clean
template carries 1-3 hard-negative steps that look suspicious but are justified in the text.

Layout
- `templates/hNN_*.tex`  clean LaTeX units (LF). No comments or labels distinguish clean from mutated.
- `specs/<case>.json`    `mutation{id,find,replace,type,expected_count=1,lines_hint}`, `expected_class` (free text),
                         `rationale` (why the defect is real and the clean text correct), `difficulty_notes`,
                         `hard_negative_features` (what in the clean text looks wrong but is right).
- `manifest.json`        SHA-256 of templates and specs, with `"semantic_only": true`.
                         Regenerate: `uv run python theory_benchmark.py build-manifest --suite <this dir>`.
- No `probe_inputs/`, no gold routes: the suite is for the blind semantic A/B only. `score-tools` refuses its key.

Cases

| case | topic | defect type (see spec for details) |
|---|---|---|
| h01_mestimator_argmax | M-estimator consistency, uniform LLN | error-budget constant in the sandwich chain |
| h02_delta_studentized | multivariate delta method, Wald studentisation | full row rank weakened to nonzero Jacobian |
| h03_rb_ls_cr | Rao-Blackwell / Lehmann-Scheffe / Cramer-Rao | sigma-field inclusion reversed in tower step |
| h04_wilks_nuisance | Wilks with nuisance parameters | block of inverse used for inverse of block |
| h05_bootstrap_hadamard | bootstrap for Hadamard-differentiable functional | linear derivative weakened to directional |
| h06_ustat_hoeffding | U-statistic variance and CLT | conditional independence replaced by independence |
| h07_beta_mixing_bernstein | blocking + Bernstein for beta-mixing | block-length constant: coupling term not O(1/n) |
| h08_lasso_oracle | Lasso oracle inequality, RE | union bound over S instead of all p columns |
| h09_crossfit_dml | cross-fitted orthogonal score | o(1) product rate weakened to O(1) |
| h10_eprocess_stopping | betting e-process, optional stopping | sign constraint on bet dropped for one-sided null |

Workflow (same as v1, without the probe steps)
1. `uv run python theory_benchmark.py prepare --suite <this dir> --out <work>/bench --seed N`
   -> `<work>/bench/cases/U01.tex ... U20.tex`, `index.json`; key at `<work>/bench_key/key.json` (sibling dir; never
   expose it to the agent under test). No `probes/` directory is written.
2. Blind LLM review, fresh thread per unit; verdicts `{unit, verdict: defect|clean|unsure, class, location}`.
3. `score-semantic --verdicts V.json --key <work>/bench_key/key.json [--baseline B.json]`.

Notes for graders
- `class` matching in `score-semantic` compares normalised labels against `expected_class` / `mutation_type`; both are
  free text here, so treat class match as informational and use `location` plus manual reading of the rationale.
- Several mutations leave the headline theorem true and break one step or lemma (h01, h03, h04, h06, h07, h08);
  these are proof defects, not false theorems. h02, h05, h09, h10 make the stated theorem itself false.
