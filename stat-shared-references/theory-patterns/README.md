# theory-patterns

General (project-free) registry of classical statistics-theory patterns used by the proof-audit toolkit to route a
theorem/proof unit to the hypotheses and failure modes that must be checked at the use point.

Files
- `patterns.json` - authoritative registry (25 shared patterns). Each pattern: triggers, `variants[]`, each variant
  with ALTERNATIVE `hypothesis_sets[]` (all_of lists of sufficient conditions), failure modes mapped onto existing
  issue categories, probes, impact questions, references. Patterns carry NO severity: severity always comes from the
  audit's own Axis A x Axis B matrix.
- `patterns.schema.json` - structural schema checked by `proofaudit.theory.registry`.
- `stages.json` - authoritative stage DAG, cross-cutting stages, claim-type to sub-graph map.
- `logic-validation-order.md` - how stages are ordered, propagated and reported.
- `modules/*.md` - short hypothesis-bridge notes; every pattern reference is `{file, anchor}` and the anchor is a
  heading in that file (validated).

Use
- `proofaudit_cli.py theory-registry-validate --shared <this dir> [--patterns-local <abs dir>]`
- `proofaudit_cli.py theory-route --unit U-0001 --text-file F [--claim-type T] [--patterns-local <abs dir>]`

Routing only proposes CANDIDATES from keywords and LaTeX structure. A pattern becomes REQUIRED only through a
validated activation with trigger references. Patterns and probes never decide a verdict; a loaded pattern is not
evidence.

Project overlay (optional, data only): `<dir>/{manifest.json, patterns.json, modules/*.md}` with ids
`LOCAL.<NAMESPACE>.*`; manifest lists `sha256:` of every file; JSON and Markdown only; no override of shared ids,
stages, enums or probes; path traversal, links, unknown probe or category, collisions are fatal.
