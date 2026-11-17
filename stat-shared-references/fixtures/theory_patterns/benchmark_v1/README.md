# Theory-pattern baseline benchmark v1

Twelve original statistics-theory theorem+proof templates (`templates/`), each with one declared
single-site mutation (`specs/`), giving 12 clean/mutated pairs = 24 blind units.
All templates are mathematically correct as written; each mutation introduces a genuine
mathematical defect (a false or unprovable statement), not a cosmetic change.

Layout
- `templates/tNN_*.tex`   clean LaTeX units (25-60 lines, LF).
- `specs/<case>.json`     mutation (exact find -> replace, expected_count = 1, type, description),
                          catching probe, gold routes (primary + secondary from the 25 MVP pattern ids),
                          expected outcomes (clean => no defect; mutated => defect class).
- `probe_inputs/<case>.clean.json` / `.mutated.json`   structured probe payloads.
- `manifest.json`         SHA-256 of every template, spec and probe input (LF-normalised).
                          Regenerate with `theory_benchmark.py build-manifest --suite <this dir>`.
- `kappa/`                placeholder: public KAPPA regression cases will be added by the lead (non-blind).
- `classical/`            unused for now.

Mutation table (two per probe, twelve distinct mutation types)

| case | probe | mutation type |
|---|---|---|
| t01_clt_delta | convergence_modes | a.s. premise -> in probability, a.s. conclusion kept |
| t02_optional_stopping | convergence_modes | drop uniform-integrability (moment) condition |
| t03_mle_ar1 | boundary_scan | [0,1) -> [0,1] |
| t04_gmm_efficiency | usepoint_matrix | population efficiency -> sample (realised) efficiency |
| t05_ustat_studentized | rate_ledger | nondegenerate -> degenerate kernel |
| t06_cramer_rao | boundary_scan | drop fixed-support (endpoint) condition |
| t07_neyman_pearson | probability_budget | fixed threshold -> data-selected threshold |
| t08_wilks | usepoint_matrix | interior null -> possibly boundary null |
| t09_uniform_coverage | quantifier_diff | drop "uniformly" |
| t10_empirical_process | quantifier_diff | swap forall/exists |
| t11_blocking | probability_budget | drop block count B in the union bound |
| t12_debiased_lasso | rate_ledger | (log p)^2 -> log p in the rate condition |

Probe inputs: each `probe_inputs/<case>.{clean,mutated}.json` is
`{"schema":"benchmark_probe_input.v1","probe":NAME,"payload":{...}}` with `payload` written in the real grammar of
`proofaudit.theory.probes.<NAME>`. `prepare` wraps it into a full `run_probe` spec at `<out>/probes/Uxx.json`
(`probe_id`, `version`, `unit_id`, `statement_sha256`/`proof_sha256` = sha256 of the emitted case text,
`binding_refs=[]`, `payload`). Clean payloads must give status PASS and mutated payloads EXACT_FAILURE.
Where a probe cannot express the defect exactly (t04, t05, t06, t07, t08) the payload is the closest faithful
encoding (an instance check or a use-point record).

Workflow
1. `uv run python theory_benchmark.py prepare --suite <this dir> --out <work>/bench --seed N`
   -> `<work>/bench/cases/U01.tex ...`, `<work>/bench/probes/`, key at `<work>/bench_key/key.json`
   (sibling directory; never expose it to the agent under test).
2. Report A: `run-tools --cases <work>/bench/cases --out <work>/res` then
   `score-tools --results <work>/res --key <work>/bench_key/key.json`.
3. Report B (blind LLM A/B, fresh thread per unit): collect verdicts
   `{unit, verdict: defect|clean|unsure, class, location}` and run `score-semantic`.
