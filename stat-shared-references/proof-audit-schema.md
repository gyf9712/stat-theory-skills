---
artifact: shared_reference
scope: proof_audit_schema
source_files: []
theorem_ids: []
assumption_ids: []
issue_ids: []
commit: pending
generated: 2026-10-29T00:00:00Z
generator: proofaudit v2 schema (proofcheck / proof-checker / proof-repair / proof-writer)
---

# Proof Audit Schema (single source of truth for the proof pipeline vocabulary)

Every proof-pipeline skill (`proofcheck`, `proof-checker`, `proof-repair`, `proof-writer`) and every
shared protocol file cites this file for vocabularies, object shapes, and artifact names. Where a
skill and this file disagree, this file wins, **except** for enumerations and artifact names. Those
live in two JSON files that sit in the `stat-shared-references\` directory itself (not in `scripts\`):
`enums.json` (enumerations) and `artifact-paths.json` (logical artifact name -> path). The JSON files are
the single source of truth. Every table below that mirrors them sits between
HTML marker comments (`BEGIN GENERATED:<name>` ... `END GENERATED:<name>`) and is rewritten by
`scripts\gen_schema_tables.py` (never edit it by hand; `--check` reports a stale block). If prose and a
generated table or the JSON disagree, the JSON wins and the prose is a bug. Skills must not copy tables
from here; they link to the section and use only the keys and values that appear in these tables.
`scripts\proofaudit_contract_lint.py` checks every proof skill and protocol file against the CLI parser,
`enums.json` and `artifact-paths.json`.

## 0. Command convention (Windows)

System `python` is a Microsoft Store stub. Every documented command uses `uv run python` and an
absolute script path.

```text
SKILLS_DIR = C:\Users\yguo12\.claude\skills
PROOFAUDIT = uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py"
```

In prose, `proofaudit <subcommand>` abbreviates the `PROOFAUDIT` command line above. In a code block,
write the full line. Never write `python ...` or a script path relative to a SKILL.md (`../`), and
always pass `--workspace` as an absolute path. Subcommand list and exit codes: section 11.

## 1. Authority and write boundary

- `audit/state/`, `audit/01_index` ... `audit/08_post_repair`, `PROOF_AUDIT.json`, and every paper
  source file are written **only** by the CLI: this is the **agreed single entry point**, not an
  OS-enforced boundary. The skills' `allowed-tools` still include unrestricted `Bash`/`Write`/`Edit`
  in places, so nothing but the agreement and detection prevents a direct write.
- **Trust model (plain statement).** The audit is a **cooperative, honest-executor** audit. There is no
  broker and no provider signature: the executor supplies the review receipt and the trace, so the
  trace status is `SELF_ATTESTED_TRACE_BOUND`, never "verified by the provider". A submission-assurance
  `PASS` therefore means "every submission gate holds for an executor that follows the protocol"; it
  is **not** tamper-resistant and must not be described as proof against a malicious or compromised
  executor. What the machinery does provide against accidents and naive edits: every command runs a
  mandatory integrity preflight (event hash chain plus the recorded hash of every authority file) before
  it mutates anything, and a mismatch exits 3 until a human runs `recover` or `repair-integrity`
  (section 11); a journal that fails strict validation is quarantined, never executed; with an external
  anchor (a file outside the workspace) a truncated or rewritten chain is also detected. The anchor
  policy is: `init --assurance submission` requires `--anchor ABS` (recorded as `anchor_required`, so every
  later mutating command needs the anchor and the submission gates need an anchor at the current event
  head) or an explicit `--accept-no-anchor` (recorded as `anchor_waived = true`, and `FINAL_MANIFEST.json`
  and `PROOF_AUDIT.json` then carry `trust_model` text "no external anchor; detects accidental/naive
  edits only"). `--assurance draft` (the default) needs neither. A technically enforced boundary needs
  restricted tool permissions or an out-of-process broker; that choice belongs to the user and is open.
  Do not write that this boundary cannot be bypassed, or that a submission `PASS` is tamper-proof,
  anywhere.
- LLM and MCP output is non-authoritative until recorded: write it to `audit/inbox/` (via
  `capture --stdin`) and then `record` it. Downstream stages never read `audit/inbox/`.
- `*.json` files are authoritative. Markdown is a generated view or a hash-bound narrative slot.
- Roles: `proofcheck` orchestrates and owns the final report; `proof-checker` is a read-only
  deep-review worker; `proof-repair` consumes a frozen audit snapshot and appends only to
  `audit/07_repairs/`; `proof-writer` returns a proof package to a path passed by `proof-repair`.
  Detail: `proof-audit-protocol.md`.

## 2. Severity: S0-S3 is canonical

Severity is **computed** by the CLI from Axis A (proof status) and Axis B (impact). A reviewer may
propose axes; it may not submit a severity that differs from the computed value (the record is
rejected).

Severity matrix (generated from `enums.json` `severity_matrix`; `COSMETIC` is an Axis A value, not an
Axis B column):

<!-- BEGIN GENERATED:severity_matrix -->
| Axis A \ Axis B | `GLOBAL` | `LOCAL` |
|---|---|---|
| `INVALID` | `S0` | `S1` |
| `UNJUSTIFIED` | `S1` | `S2` |
| `UNDERSTATED` | `S1` | `S2` |
| `OVERSTATED` | `S1` | `S2` |
| `UNCLEAR` | `S1` | `S2` |
| `COSMETIC` | `S3` | `S3` |
<!-- END GENERATED:severity_matrix -->

`GLOBAL` is decided from the dependency graph and the frozen `main_result_ids`, not by reviewer
opinion.

### Failure-certificate rule (evidence gate)

An issue is `CONFIRMED` at S0, at S1, or with Axis A = INVALID only with a **failure certificate**,
one of:

1. an explicit counterexample (exact arithmetic; see Evidence below);
2. a failing step: the premise, the claimed conclusion, and the inference rule that does not apply;
3. an unmet theorem hypothesis: the invoked theorem, the clause, and the local fact that violates it;
4. a cycle path (dependency cycle with every edge located);
5. a statement diff (frozen statement versus restated/proved statement).

Without a certificate the issue stays `CANDIDATE` (or `SUSPECT`), is excluded from S0/S1 counts, and
blocks a pass verdict as `UNFINISHED` until resolved. Floating-point and random-search evidence is
only ever `CANDIDATE`. `UNRECONSTRUCTIBLE` skips are `SUSPECT` at S1; they reach S0 only with a
certificate or after critical-path confirmation by a second, independent reviewer.

### Legacy labels (import and export only)

Export mapping (generated):

<!-- BEGIN GENERATED:severity_legacy -->
| Canonical | Legacy proof-checker label | Legacy proof_index label |
|---|---|---|
| `S0` | `FATAL` | `CRITICAL` |
| `S1` | `CRITICAL` | `HIGH` |
| `S2` | `MAJOR` | `MEDIUM` |
| `S3` | `MINOR` | `LOW` |
<!-- END GENERATED:severity_legacy -->

On **import** of a legacy label the CLI maps `FATAL -> S0`, `CRITICAL -> S0 or S1` (S0 only when the
issue is INVALID+GLOBAL, otherwise S1), `MAJOR -> S1 or S2` (S1 when GLOBAL), `MINOR -> S3`, and
`proof_index` `CRITICAL/HIGH/MEDIUM/LOW -> S0/S1/S2/S3`; the severity is then re-derived from the
axes and imported issues carry `legacy_unverified_evidence = true`. New artifacts never use the
legacy labels except in the compatibility export.

## 3. Responsibility, category, state, disposition

`responsibility` never affects severity. The tables below are generated from `enums.json`; they are
the only legal values: a word that appears only in older prose (for example the responsibilities
`PAPER_ASSUMPTION`, `CHECKER`, `TOOLING`, or the issue state `DISPROVED`) is not legal. A checker
misread is the **disposition** `CHECKER_MISREAD` of a dismissed issue: the record stays for the audit
trail and is excluded from every issue count.

<!-- BEGIN GENERATED:enum_classification -->
| enum key | values |
|---|---|
| `severity` | `S0`, `S1`, `S2`, `S3` |
| `axis_a` | `INVALID`, `UNJUSTIFIED`, `UNDERSTATED`, `OVERSTATED`, `UNCLEAR`, `COSMETIC` |
| `axis_b` | `GLOBAL`, `LOCAL` |
| `responsibility` | `PAPER_ARGUMENT`, `PAPER_STATEMENT`, `PAPER_EXPOSITION`, `EXTERNAL_SOURCE`, `UPSTREAM_RESULT`, `UNDETERMINED` |
| `issue_state` | `CANDIDATE`, `SUSPECT`, `CONFIRMED`, `DISMISSED`, `FIXED_PENDING_REAUDIT`, `CLOSED`, `WAIVED` |
| `open_issue_states` | `CANDIDATE`, `SUSPECT`, `CONFIRMED`, `FIXED_PENDING_REAUDIT` |
| `disposition` | `NONE`, `CHECKER_MISREAD`, `DUPLICATE`, `ACCEPTED_BY_AUTHOR`, `WONT_FIX`, `REPAIRED` |
| `confidence` | `HIGH`, `MEDIUM`, `LOW` |
| `issue_categories_known` | `DOMAIN_AMBIGUITY`, `NONUNIFORM_CONVERGENCE`, `HIDDEN_ASSUMPTION`, `UNRECONSTRUCTIBLE`, `QUANTIFIER_ORDER`, `RATE_ERROR`, `PROBABILITY_LEVEL`, `CONSTANT_DEPENDENCE`, `UNMET_HYPOTHESIS`, `CITATION_MISMATCH`, `CIRCULAR_DEPENDENCY`, `SKETCH_ONLY`, `NOTATION`, `OTHER`, `UNJUSTIFIED_ASSERTION`, `UNPROVEN_SUBCLAIM`, `IMPLICATION_REVERSAL`, `CASE_INCOMPLETE`, `LOGICAL_GAP`, `ILLEGAL_INTERCHANGE`, `MISSING_DOMINATION`, `INTEGRABILITY_GAP`, `REGULARITY_GAP`, `STOCHASTIC_MODE_CONFUSION`, `MISSING_DERIVATION`, `INSUFFICIENT_ASSUMPTION`, `DIMENSION_TRACKING`, `NORMALIZATION_MISMATCH`, `SCOPE_OVERCLAIM` |
<!-- END GENERATED:enum_classification -->

Rules that do not fit a table:

- `category` is validated against `issue_categories_known`; a category outside the list is rejected,
  not accepted by shape. Mechanical findings (`record --kind mechanical-finding`) use their own
  `MECHANICAL_*` namespace and never reuse a reviewer category.
- `issue_state` values in `open_issue_states` block a pass verdict; the others do not.
- `WAIVED` needs a user-authored rationale. A `CONFIRMED` S0 is never waived by `record --kind issue-state`;
  only the user waives it, through `issue-waive` with a user-signed receipt.
- Closing an S0/S1 is a repair-side operation, not an ordinary state edit: `issue-close`
  takes `FIXED_PENDING_REAUDIT` to `CLOSED` only with a blind re-audit receipt and a non-empty diff
  (section 11). A waiver of an S0/S1 goes only through `issue-waive` with a user-signed receipt.
- An S0/S1 repaired before its failure certificate existed may move `CANDIDATE`/`SUSPECT` ->
  `FIXED_PENDING_REAUDIT` without the evidence gate; the issue records `fixed_from`. From there it closes
  through `issue-close` or reopens. An S0/S1 enters `CONFIRMED` only through the evidence gate for its current
  statement, also on reopening, and reopens as `SUSPECT` exactly when no validated evidence binds that statement.
  An S2/S3 that was `CONFIRMED` before the fix reopens as `CONFIRMED`.
- A `CLOSED`, `DISMISSED` or `WAIVED` issue that turns out to be still open (a convergence review says `STILL_OPEN` or
  `UNCLEAR`) is reopened as `SUSPECT` with `record --kind issue-state`; it is then repaired again, confirmed,
  dismissed or waived. Reopening moves `closed_by` or `waived_by` into the history entry (`previous_closed_by`,
  `previous_waived_by`), resets the disposition to `NONE` and `repair_status` to `NOT_STARTED`, re-derives the
  severity, and makes a `FINALIZED` unit `STALE`. A reopened issue closes only with a diff from a snapshot taken
  after the reopening, and any repair closes from a snapshot no older than the round's baseline. A user receipt
  (waiver or dismissal) is accepted once: the CLI records its file hash, the hash of its canonical content and
  its `signed_at`, which must be an ISO-8601 time with a time zone, not later than the recording. `issue-waive` follows
  the moves above (no waiver from `FIXED_PENDING_REAUDIT`). A dismissal by a
  second review needs a unit-review ACCEPT of the current sources begun after the latest reopening, other
  than a closing review. A correction (`review-correct-response`) keeps the original call's
  `created_event_seq`, and every "begun after" check measures the root request of a correction chain. A
  superseded call can no longer be bound or completed. An issue whose files the repair removed enters the
  closure matrix of every convergence review, marked `removed` with the CLI's record of the removal (the
  diff's removed statements, or the freeze that marked the unit `removed_from_source`); without that record
  it stays unchecked. The reviewer gives the location `removed` for such an entry and only for it (the call
  records `removed_issue_ids`). Receipt and review-return times are compared to the whole second.
- Display action for `DOMAIN_AMBIGUITY`: ask the author for a domain clarification.

## 4. Verification statuses, sketch class, verdicts

Per-unit verification status (exactly five strings; there is no `Unclear`; defined by
`unit_verification_status` in `enums.json` when that key exists, otherwise these five):
`Verified`, `Conditionally verified`, `Gap found`, `Incorrect`, `Not checked`.
Ambiguity is recorded as a `DOMAIN_AMBIGUITY` or `UNCLEAR`-axis issue with status `Not checked` or
`Conditionally verified`, never as a sixth status. Inputs and the CLI use the separate
`verification_status` enum below; `Not checked` (unit) and `NOT_CHECKED` (input) are the same word
in two spellings, and `proof_gap_scan.py` accepts both.

**Proof-writer packages never carry a pass.** A proof-writer package writes `Verification: Not checked`
and, as a separate line, `Writer result: DRAFTED_COMPLETE | BLOCKED` (`writer_result` in `enums.json`
if present, otherwise those two values). `proof_gap_scan.py` accepts that package, and flags
`writer_self_verified` if a writer package claims anything other than `Not checked`. The verification
status is raised only by the CLI from an independent reviewer receipt (section 10), never by the writer.
The old header `NOT INDEPENDENTLY REVIEWED` is accepted as an alias of `Not checked` and should not be
written any more.

<!-- BEGIN GENERATED:enum_verification -->
| enum key | values |
|---|---|
| `local_check_status` | `VERIFIED`, `CONDITIONALLY_VERIFIED`, `GAP_FOUND`, `NOT_CHECKED` |
| `local_check_passing_status` | `VERIFIED`, `CONDITIONALLY_VERIFIED` |
| `local_check_sketch_class` | `FULL_PROOF`, `SKETCH_CLOSED`, `SKETCH_OPEN`, `NO_PROOF` |
| `local_check_step_status` | `OK`, `CONDITIONAL`, `GAP` |
| `dropped_term_disposition` | `BOUNDED`, `NEGLIGIBLE_PROVED`, `OPEN` |
| `unit_verification_status` | `Verified`, `Conditionally verified`, `Gap found`, `Incorrect`, `Not checked` |
| `writer_result` | `DRAFTED_COMPLETE`, `BLOCKED` |
| `verification_status` | `INDEPENDENTLY_CHECKED`, `EXACT_STATEMENT_CHECKED`, `LOCAL_EXCERPT_ONLY`, `NOT_CHECKED`, `REFUTED`, `PENDING` |
| `verification_satisfying_pass` | `INDEPENDENTLY_CHECKED`, `EXACT_STATEMENT_CHECKED` |
| `paper_citation_max_verification` | `LOCAL_EXCERPT_ONLY`, `NOT_CHECKED`, `PENDING`, `REFUTED` |
| `evidence_ref_types` | `review`, `evidence`, `quote` |
| `evidence_ref_types_available` | `review`, `evidence` |
| `waiver_receipt_kind` | `USER_WAIVER` |
| `claim_status` | `SUPPORTED`, `UNSUPPORTED`, `CONTRADICTED` |
| `verification_requires_evidence` | `INDEPENDENTLY_CHECKED`, `EXACT_STATEMENT_CHECKED` |
| `input_provenance` | `PAPER_CITATION`, `PAPER_ASSERTED_UNPROVED`, `UNSTATED_USED`, `UPSTREAM_ISSUE_CLAUSE`, `STANDARD_NAMED_FACT`, `PENDING_PREDECESSOR_CLAUSE` |
| `result_verdict` | `AUDIT_PASS`, `AUDIT_PASS_CONDITIONAL`, `ISSUE_RECORDED`, `UNFINISHED` |
| `global_verdict` | `PASS`, `WARN`, `FAIL`, `NOT_APPLICABLE`, `BLOCKED`, `ERROR` |
| `factcheck_verdict` | `PASS`, `FAIL` |
| `assurance` | `draft`, `submission` |
| `supplement_mode` | `none`, `separate-self-contained`, `linked-appendix` |
<!-- END GENERATED:enum_verification -->

`sketch_class` is a separate field: `COMPLETE`, `PARTIAL-SKETCH`, `SKETCH-ONLY`. A `SKETCH-ONLY`
unit has status `Gap found` and may never be `Verified`; the rendered text "SKETCH-ONLY - NO PROOF
PROVIDED" is a display of the class, not a status.

Provability triage (unchanged): `PROVABLE AS STATED`, `PROVABLE AFTER WEAKENING`,
`NOT CURRENTLY JUSTIFIED`.

Per-result verdict (derived by `finalize-result`, never set by an LLM): `AUDIT_PASS`,
`AUDIT_PASS_CONDITIONAL`, `ISSUE_RECORDED`, `UNFINISHED`. Display label always carries the
disclaimer: `AUDIT_PASS (non-formal)`. Rules:

- any `CONFIRMED` S0/S1 or a statement judged false -> `ISSUE_RECORDED`;
- no confirmed issue and every load-bearing input `INDEPENDENTLY_CHECKED` and sketch_class COMPLETE
  -> `AUDIT_PASS`;
- no confirmed issue but a load-bearing input below `INDEPENDENTLY_CHECKED`, or an open
  `UPSTREAM_ISSUE_CLAUSE`/`PENDING_PREDECESSOR_CLAUSE` input -> `AUDIT_PASS_CONDITIONAL`;
- any PENDING/TIMEOUT review, missing source, unfinished stage, or outstanding sketch ->
  `UNFINISHED`.

Global `PROOF_AUDIT.json` verdict (assurance contract; exported by the CLI, never hand-written):
`NOT_APPLICABLE` (no theorem-like result), `ERROR` (review timeout/parse failure), `BLOCKED`
(required source or input missing), `FAIL` (any open S0/S1), `WARN` (only S2/S3, or any
conditional result), `PASS` (every result `AUDIT_PASS`). Conditional results are `WARN`.
`formal_verification` is always `false`.

Final-report judgment for the human reader: `Correct (audit pass, non-formal)`,
`Correct modulo repairs`, `Incomplete`, `Incorrect`. An outstanding sketch caps the judgment at
`Incomplete`.

## 5. Closure namespaces (two different `CLOSED-` families; never mix)

- **Issue closure** (repair side, set by the post-repair re-audit): `CLOSED-VERIFIED`,
  `CLOSED-WEAKENED`, `CLOSED-BLOCKAGE`, `STILL-OPEN`, `WAIVED`. Before re-audit the repair side uses
  `DESIGNED`, `DEFERRED`, `BLOCKAGE`.
- **Obligation closure** (proof-writer packages only): `CLOSED-LOCAL`, `CLOSED-CITED`, `BLOCKED`.
  In any cross-skill table the column is titled `Obligation state`, never `Closure status`.

A rename of the obligation family to a non-`CLOSED-` prefix is deferred because `proof_gap_scan.py`
parses the current strings; until that script changes, the column-title rule above is the
disambiguation.

## 6. External-input provenance (inputs object)

Every external fact a proof consumes is one row of `inputs.json` (`02_ledgers`):

| Field | Meaning |
|---|---|
| `input_id` | CLI-allocated (`IN-0001`) |
| `consumer_unit_id`, `used_at_step` | where it is consumed |
| `provenance` | `PAPER_CITATION`, `PAPER_ASSERTED_UNPROVED`, `UNSTATED_USED`, `UPSTREAM_ISSUE_CLAUSE`, `STANDARD_NAMED_FACT`, `PENDING_PREDECESSOR_CLAUSE` |
| `statement`, `required_form` | exact clause consumed; the form the local step needs (uniform, finite-sample, ...) |
| `load_bearing` | true if removing it breaks the conclusion |
| `verification_status` | `INDEPENDENTLY_CHECKED`, `EXACT_STATEMENT_CHECKED`, `LOCAL_EXCERPT_ONLY`, `NOT_CHECKED`, `REFUTED`, `PENDING` |
| `source_ref` | bibkey, result locator, quote id (verbatim span + locator + source hash) |
| `upstream_issue_id` | required for `UPSTREAM_ISSUE_CLAUSE` |

Rules: `UNSTATED_USED` auto-generates a `HIDDEN_ASSUMPTION` issue; `UPSTREAM_ISSUE_CLAUSE` forbids an
unconditional pass downstream; `PENDING_PREDECESSOR_CLAUSE` is used when top-down order checks a
consumer before its predecessor is finished (the consumer cannot be `Verified` until it resolves);
a load-bearing input below `INDEPENDENTLY_CHECKED` caps the unit at `AUDIT_PASS_CONDITIONAL`; a
`REFUTED` input is an issue.

### Source-status crosswalk (one vocabulary, three legacy spellings)

| Canonical `verification_status` | cache level (`cache-verification-states.md`) | proof-writer `source-status` | proof-strategy direct-inspection |
|---|---|---|---|
| INDEPENDENTLY_CHECKED | independently_checked, human_signed | (set only by the CLI after an independent check) | - |
| EXACT_STATEMENT_CHECKED | source_checked | checked-now | checked-now-source-of-record; checked-now-alternate-source (crosswalk required) |
| LOCAL_EXCERPT_ONLY | - | local-excerpt | - |
| NOT_CHECKED | unverified_extract | unverified-source | previously-checked-no-current-access; never-checked (inadmissible) |

A skill may only **claim** a source status in its own output (`claimed_source_status`); an upgrade
is real only when the CLI holds a quote receipt (section 9). The `## Cited Results Audit` block
referred to in `proof-strategy.md` is the inputs table rendered per unit.

## 7. Statement object and statement gate

For every numbered result the CLI stores, from the frozen source, a **verbatim** LaTeX statement with
its source span and `verbatim_sha256`. The LLM submits only the **canonical** object: binders in
order with domains and constraints, hypothesis IDs (registry IDs), conclusion, constants with
`may_depend_on`, probability mode, asymptotic regime, uniformity scope. `canonical_sha256` is
computed by the CLI. **Gate**: a fresh independent reviewer judges canonical-versus-verbatim
fidelity; `gate.status = PASSED` bound to the reviewed hash. No deep check starts before `PASSED`; a
`GATE_REJECTED` statement is re-canonicalized (new revision), never patched silently. A source change
to the statement makes the object `STALE` and forces a new revision.

The canonical object names hypotheses, displays and results by label (`eq:...`, `lem:...`), never by
source line: `record --kind statement-gate` rejects a canonical field that cites `file.tex:N` or `line N`,
because line numbers move with every edit. `freeze --new-revision` refreshes the source locator (path,
lines, offsets, file hash) of every unchanged statement and lists those units under `relocated`; the
immutable revision file keeps the original locator. A unit that went `STALE` while its statement text and
canonical object stayed the same keeps its gate through `advance --to GATE_PASSED` (gate carry-over): the
gate must be `PASSED` on exactly the current verbatim and canonical hashes through a returned, trace-bound,
unsuperseded ACCEPT; the statement context the gate recorded (`context_sha256`: all assumptions and
definitions, the units the statement points to, the macros these use, the preamble) must be unchanged, so a
gate reviewed before this field existed is never carried over; and the stale cause must not be statement-level
(`macro_or_definition_used_in_statement_changed`, `stale_all`). Otherwise the unit goes back to
`STATEMENT_FROZEN` and re-runs the gate.

## 8. Unit check record (`04_local_checks/<unit-id>/check.json`)

Required fields; the Markdown view is generated from them.

- identity: `unit_id`, `statement_ref` (+ hash), `sketch_class`, `sketch_indicators`,
  `expansion_status` (`NONE | REQUIRED | IN-PROGRESS | COMPLETED | BLOCKAGE-REPORT-WRITTEN`),
  `expanded_proof_ref`;
- method: `strategy`, `provability`, `verification_status`, `confidence`;
- normalization: `claim_normalization` (original, normalized, interpretation notes),
  `explicit_assumptions` and `implicit_assumptions` (registry IDs only, see section 12);
- `dependencies[]` (location, required form, available, verified, notes) and `input_ids[]`;
- `steps[]` (location, claim, justification, verdict, notes);
- `step_completeness[]` (skip location, indicator, input state, output state, reconstruction,
  class `TRIVIAL | VERIFIABLE | NONTRIVIAL | UNRECONSTRUCTIBLE`, proposed severity);
- **`dropped_term_ledger[]`** (term dropped, needed scale, support source `local bound | earlier
  proved lemma | audited citation`, bridge, verdict) - mandatory, may be empty only with an explicit
  `"no dropped terms"` note;
- `edge_cases[]`, `issue_ids[]` (CLI-allocated), `blockage_report` (when `Gap found`).

## 9. Evidence objects

Evidence kinds, exactness and status (generated; `s0s1_allowed_evidence_kind` is the subset that may
support a `CONFIRMED` S0/S1):

<!-- BEGIN GENERATED:enum_evidence -->
| enum key | values |
|---|---|
| `evidence_kind` | `UNMET_HYPOTHESIS`, `COUNTEREXAMPLE_EXACT`, `FAILED_STEP_CERTIFICATE`, `QUANTIFIER_MISMATCH`, `UNIFORMITY_GAP`, `COUNTEREXAMPLE_NUMERIC`, `SEARCH_RANDOM`, `EXTERNAL_SOURCE_QUOTE` |
| `s0s1_allowed_evidence_kind` | `UNMET_HYPOTHESIS`, `COUNTEREXAMPLE_EXACT`, `FAILED_STEP_CERTIFICATE`, `QUANTIFIER_MISMATCH`, `UNIFORMITY_GAP`, `EXTERNAL_SOURCE_QUOTE` |
| `evidence_exactness` | `EXACT`, `NUMERIC`, `RANDOM` |
| `evidence_status` | `CANDIDATE`, `VALIDATED`, `REJECTED` |
| `numeric_mode` | `RATIONAL_EXACT`, `SYMBOLIC`, `FLOAT`, `RANDOM` |
| `exact_numeric_modes` | `RATIONAL_EXACT`, `SYMBOLIC` |
<!-- END GENERATED:enum_evidence -->

A script counterexample is run only by `evidence-run` (timeout, stdout/stderr/script hashes,
`numeric_mode`). `evidence-record` stores evidence as `CANDIDATE`; only exact evidence that an
independent reviewer validated (`evidence-validate --review-call RV-...`, section 11) may
support `CONFIRMED` at S0/S1. Floating-point or random output never confirms. The hypotheses of the
statement must still be shown to hold for the witness; that judgment is a reviewer's.

Quote receipts (`quote-record`): local source path, locator, verbatim quote, source file hash,
normalized quote hash; the CLI re-finds the quote in the source and rejects it otherwise. PDF/OCR text
that cannot be re-found exactly is `LOCAL_EXCERPT_ONLY` at best.

## 10. Review call object, states and receipt

Fields: `call_id` (`RV-0001`), `role`, `template`, `unit_id`/cluster, `input_paths` + hashes,
`thread_id` (null until bound), `parent_call_id` (replies), `prompt_sha256` (equal to the template
rendering), `state`, `error_code` (null unless the call failed), `result_ref`, `receipt`,
`kind` (`review` | `reply` | `correction`), `superseded_by` / `correction_of`, `trace_status`
(`DECLARED` | `SELF_ATTESTED_TRACE_BOUND`), `prompt_independence` (`DECLARED` at `review-begin`; `VERIFIED` at
`review-complete` when the stored `prompt.txt` equals the fixed template re-rendered over the mandatory
paths and passes the phrase lint; otherwise the call ends `ERROR` + `PROMPT_TAMPERED`; the phrase
blacklist is only a secondary defence, independence rests on the fixed template, the mandatory paths and
the receipt).

Call states are **four coarse states** plus a typed `error_code`; the protocol text must not use any
other state name for a call (generated from `enums.json`):

<!-- BEGIN GENERATED:enum_review -->
| enum key | values |
|---|---|
| `review_role` | `statement-gate`, `unit-review`, `report-factcheck`, `convergence`, `evidence-review`, `input-review` |
| `role_objective` | `statement-gate` = `STATEMENT_FIDELITY`; `unit-review` = `UNIT_PROOF_REVIEW`; `report-factcheck` = `REPORT_FACTCHECK`; `convergence` = `CONVERGENCE`; `input-review` = `INPUT_VALIDATION`; `evidence-review` = `EVIDENCE_VALIDATION` |
| `review_call_state` | `PENDING`, `RETURNED`, `TIMEOUT`, `ERROR` |
| `review_blocking_states` | `PENDING`, `TIMEOUT`, `ERROR` |
| `review_error_codes` | `TIMEOUT`, `QUOTA_WAIT`, `ORPHANED_PENDING`, `MALFORMED_RESPONSE`, `REVIEW_UNAVAILABLE`, `NOT_RUN`, `CONFIG_MISMATCH`, `RECEIPT_INVALID`, `INPUT_CHANGED`, `PROMPT_TAMPERED`, `UNKNOWN` |
| `review_blocking_error_codes` | `TIMEOUT`, `QUOTA_WAIT`, `ORPHANED_PENDING`, `MALFORMED_RESPONSE`, `REVIEW_UNAVAILABLE`, `NOT_RUN`, `CONFIG_MISMATCH`, `RECEIPT_INVALID`, `INPUT_CHANGED`, `PROMPT_TAMPERED`, `UNKNOWN` |
| `review_trace_status` | `DECLARED`, `SELF_ATTESTED_TRACE_BOUND` |
| `review_providers` | `codex-mcp` |
| `review_state_changing_roles` | `statement-gate`, `unit-review` |
| `review_unit_roles` | `statement-gate`, `unit-review`, `evidence-review`, `input-review` |
| `review_reviewer_verdict` | `ACCEPT`, `REJECT`, `FINDINGS` |
| `review_acceptance` | `accepted`, `provisional`, `rejected`, `pending` |
| `review_fixed` | `model` = `gpt-6.3-astra`; `reasoning` = `medium`; `family` = `openai` |
| `review_legacy_accepted_models` | `gpt-6.2-sol`, `gpt-5.6-sol` |
| `review_legacy_accepted_reasoning` | `xhigh` |
| `review_legacy_accepted_pins` | `['gpt-6.3-astra', 'xhigh']` |
| `workflow_state` | `DISCOVERED`, `STATEMENT_FROZEN`, `GATE_PENDING`, `GATE_PASSED`, `GATE_REJECTED`, `CHECKING`, `CHECKED`, `REVIEW_PENDING`, `REVIEWED`, `REVIEW_TIMEOUT`, `FINALIZED`, `UNFINISHED`, `STALE`, `SUPERSEDED` |
<!-- END GENERATED:enum_review -->

`error_code` explains why a call is `TIMEOUT` or `ERROR` (or why a `RETURNED` call was not usable):

| `error_code` | Meaning | Gate effect |
|---|---|---|
| `QUOTA_WAIT` | usage limit or quota; the skill stops with exit code 5 | blocks, re-invoke later with `--resume` |
| `ORPHANED_PENDING` | the MCP call returned (or crashed) but no thread id was ever bound | blocks, user-approved supersede only |
| `MALFORMED_RESPONSE` | response does not conform to the output schema | blocks; recover with `review-correct-response` (same thread, at most 2 corrections per chain), else a fresh-thread retry with `review-begin --supersedes` |
| `REVIEW_UNAVAILABLE` | the pinned model or `medium` is not available (no fallback model) | blocks every submission gate |
| `NOT_RUN` | mandatory review explicitly waived by the user under `assurance = draft` | allowed under draft only; failed gate under submission |
| `CONFIG_MISMATCH` | provider receipt shows a model or reasoning other than the pinned pair | call can never be accepted |
| `TIMEOUT` | 1800 s idle abort or tool timeout (also the state `TIMEOUT`) | blocks, no automatic retry |
| `RECEIPT_INVALID` | receipt or trace does not match the call (hashes, thread id, tool call id) | blocks, call can never be accepted |
| `INPUT_CHANGED` | an input file changed between `review-begin` and completion | blocks, start a fresh review |
| `PROMPT_TAMPERED` | stored prompt differs from the fixed-template rendering, or fails the phrase lint | blocks, call can never be accepted |
| `UNKNOWN` | any other typed failure the executor cannot classify | blocks |

Every blocking state or code goes into `review_blocking_states` (state level) and the call record
(code level). Historic names (`CREATED`, `THREAD_BOUND`, `PARSED`, `ACCEPTED`, `REJECTED`,
`NEEDS_REVISION`, `WAITING_QUOTA`, `ORPHANED_PENDING` as a state) are retired as call states;
acceptance is the separate `review_acceptance` field (`accepted | provisional | rejected | pending`).

**Reviewer receipt.** The model and reasoning effort of a call come **only** from a provider receipt,
never from an executor declaration or a CLI default:
`{provider, tool_call_id, thread_id, model, reasoning, prompt_sha256, response_sha256,
provider_trace_sha256}` supplied through `review-complete --receipt` (section 11). The trace file
(`--trace`) must name the thread id, the tool call id and the prompt and response sha256 of the call; it is
written by the executor, so a call that passes is `SELF_ATTESTED_TRACE_BOUND` (cooperative model, section 1),
not provider-authenticated. A call without a trace is `DECLARED`/provisional and can never produce a
submission-assurance `AUDIT_PASS`. A manual-review backend also needs a backend/model/effort receipt; there is no model
fallback.

Workflow state of a result: see `workflow_state` above; side paths `GATE_REJECTED`, `UNFINISHED`,
`REVIEW_TIMEOUT`, `STALE`, `SUPERSEDED`. Full call rules: `proof-review-protocol.md`.

## 11. CLI subcommands and exit codes

The CLI's `--help` (`uv run python ...\proofaudit_cli.py --help`) is authoritative for spelling and
options; `scripts\proofaudit_contract_lint.py` compares every skill and protocol file with it. This
section records intent and status; a command is **implemented** only if `--help` lists it.

Every subcommand of the parser is implemented and listed in the generated reference below (rewritten from
`--help` by `gen_schema_tables.py`, so it cannot drift); the prose after it records intent and the rules the
help text cannot carry. The only commands that do **not** exist are listed under "Not implemented".

<!-- BEGIN GENERATED:cli_reference -->
| subcommand | options (`*` required; default in parentheses) | purpose |
|---|---|---|
| `init` | `--main`*, `--supplement`, `--supplement-mode` (`none`), `--assurance` (`draft`), `--anchor-required`, `--main-label`, `--accept-no-anchor`, `--reference-mode` (`single-file`), `--executor-model` (`claude-sonnet-5-5`), `--audit-id` | create audit/ directories, run.json, empty RESULTS.json and the genesis event |
| `set-assurance` | `--to`*, `--accept-no-anchor` | raise a draft run to assurance=submission in ONE transaction: scans every evidence-run receipt of the history (each must be human-approved) and records the anchor policy (--anchor ABS / PROOFAUDIT_ANCHOR => anchor_required, or --accept-no-anchor => anchor_waived). finalize-audit --assurance can never raise the level |
| `index` | - | dry-run: list theorem-like units, labels, ambiguities and dependency graph (writes nothing) |
| `freeze` | `--new-revision`, `--allow-ambiguous`, `--strict-crosscheck`, `--no-strict-crosscheck`, `--main-label` | freeze source manifest and verbatim statements (hash over UTF-8 after CRLF->LF) |
| `capture` | `--kind`*, `--stdin`, `--input-file` | store raw LLM JSON from stdin (or --input-file) into audit/inbox/ (non-authoritative) |
| `record` | `--kind`*, `--input`* | validate an inbox file and write the authority object (CLI allocates IDs, computes severity) |
| `advance` | `--unit-id`*, `--to`* | request a legal state transition (CHECKING, CHECKED, UNFINISHED, STATEMENT_FROZEN, STALE; GATE_PASSED only from STALE as a gate carry-over) |
| `review-begin` | `--role`*, `--unit-id`, `--template` (`proof_review.txt`), `--paths`, `--supersedes`, `--evidence-id`, `--input-id`, `--diff-id`, `--context-paths` | create a PENDING review call (thread_id=null, always a fresh thread) and render the path-only prompt; the role's mandatory files are fixed and --paths adds to them (for role convergence the frozen sources named in --paths are the scope, replacing the default of every changed source). A unit-review needs state CHECKED, or REVIEWED while an issue of the unit is FIXED_PENDING_REAUDIT (a fresh closing review after a later source edit; the local check is re-validated, not redone) |
| `review-reply` | `--parent-call`*, `--finding-id`*, `--supersedes` | follow-up question to the reviewer about ITS OWN finding, in the parent's thread |
| `review-correct-response` | `--call-id`* | atomically replace an ERROR/MALFORMED_RESPONSE call by a same-thread correction call that, once valid, performs the original transition |
| `review-bind` | `--call-id`*, `--thread-id`* | bind the threadId returned by the first MCP call (do this BEFORE parsing content) |
| `review-complete` | `--call-id`*, `--response`*, `--receipt`*, `--trace` | record the reviewer response with its receipt; verifies hashes, full response schema (incl. coverage), advances state |
| `review-timeout` | `--call-id`*, `--reason` (`timeout`), `--error-code` (`TIMEOUT`) | mark a PENDING call TIMEOUT; blocks finalize, no automatic retry |
| `review-fail` | `--call-id`*, `--error-code`*, `--reason` | mark a PENDING call ERROR with a typed error_code (blocks finalize) |
| `evidence-record` | `--issue-id`*, `--input`* | record a failure certificate for an issue (always CANDIDATE) |
| `evidence-validate` | `--evidence-id`*, `--review-call`* | VALIDATE exact evidence with an independent evidence-review receipt |
| `issue-close` | `--issue-id`*, `--review-call`*, `--diff-id`*, `--baseline`, `--fix-location` | repair-close: FIXED_PENDING_REAUDIT -> CLOSED with a blind re-audit receipt and a non-empty statement/proof diff, or a change at the issue's recorded location (--baseline) or at a declared repair site (--fix-location). The closing review must have read the unit's statement and proof files and the files of the location and repair site |
| `convergence-verdict` | `--diff-id`*, `--lock-lint`, `--no-lock-manifest` | post-repair P6: derive the mechanical CONVERGED / NOT CONVERGED from the returned convergence reviews of the current sources, the issue and unit states and the lock lint; writes CONVERGENCE_VERDICT.json/.md |
| `issue-waive` | `--issue-id`*, `--user-receipt`*, `--disposition` (`ACCEPTED_BY_AUTHOR`) | waive an open issue; the ONLY path for S0/S1; needs a user-signed receipt file |
| `evidence-run` | `--issue-id`*, `--script`*, `--timeout-seconds` (`60`), `--numeric-mode` (`FLOAT`), `--kind` (`COUNTEREXAMPLE_EXACT`), `--claim` (`counterexample script`), `--approved-script-sha256` | execute a counterexample script in an isolated temp dir (hash-compared, no OS sandbox) with timeout and write a hashed receipt |
| `snapshot` | `--kind` (`manual`) | hash sources + statements + authority files into a frozen manifest |
| `diff` | `--from`*, `--to` (`current`), `--json-out` | report changed statements/definitions/assumptions/proofs between snapshots or current |
| `diff-record` | `--from`* | record a diff AUTHORITY object (D-NNNN) from a recorded snapshot to the current frozen sources: from_snapshot_id, to_source_set_sha256, generated_event_seq |
| `input-check` | `--input-id`*, `--review-call`* | attach an input-check receipt from a RETURNED input-review call (the only way to EXACT_STATEMENT_CHECKED / INDEPENDENTLY_CHECKED) |
| `invalidate` | `--diff`* | mark changed units and transitive consumers (syntactic+semantic edges, plus the baseline snapshot's edges so that consumers of a removed unit are found) STALE; a proof-only change also reaches the units with a proof_ref edge to it |
| `report-data` | - | generate REPORT_DATA.json (all counts/tables/blocks) from RESULTS/issues/inputs |
| `report-record` | `--input`* | accept the candidate report (from inbox); generated blocks must be unaltered |
| `factcheck-begin` | `--paths`, `--supersedes` | begin a report-factcheck review call bound to the candidate report hash |
| `factcheck-record` | `--call-id`* | consume the stored reviewer response of a report-factcheck call (covers every generated claim id; bound to candidate/claims/prompt/response hashes) |
| `finalize-result` | `--unit-id`*, `--as-unfinished`, `--allow-pending-deps` | derive the result verdict from issues/inputs/calls (never LLM-set) |
| `finalize-audit` | `--assurance` | global gate: all results final, no blocking calls, fact-check hash matches; --assurance submission lists every unmet gate and exits 1 |
| `export` | `--format` (`proof-audit-v1`), `--output`, `--audit-skill` (`proof-checker`), `--verify` | write PROOF_AUDIT.json (assurance-contract compatible; conditional results => WARN) |
| `validate` | `--scope` (`all`) | all mechanical validation (schemas, event chain, artifact hashes, LF/UTF-8, drift) |
| `status` | - | state table |
| `resume` | - | first non-terminal step; exit 5 when waiting on reviewer/user |
| `replay` | - | re-verify evidence receipts by hash and run validate |
| `recover` | - | finish or roll back an interrupted commit (journal), then report chain/artifact errors; exit 1 if any remain |
| `repair-integrity` | `--dry-run`, `--expected-digest`, `--reason`, `--operator`, `--invalidate-all`, `--reviewed-diff-sha256` | deliberate two-step recovery from a hand edit / quarantined journal: --dry-run prints the discrepancy digest; applying needs --expected-digest and --reason and appends one chained repair_integrity event (exit 3 if the chain or anchor is itself broken) |
| `anchor` | `action` (write|read|verify) | write/read/verify the external anchor (append-only copy of the event head kept OUTSIDE the workspace; without it the hash chain detects accidental edits only) |
| `templates` | `--update-manifest`, `--expect-bundle-sha256` | list the review templates with their sha256 and whether enums.json approved_template_sha256 (the release-approved template manifest) lists exactly those bytes; --update-manifest is a release step that refreshes the manifest (refused while PROOFAUDIT_AUDIT_ACTIVE=1) |
| `lint-prompt` | `--file`* | independence lint for a review prompt file |
| `lint-skills` | `--skills-root`*, `extra` | thin wrapper around skill_lint.py |
| `theory-registry-validate` | `--shared`*, `--patterns-local` | validate the theory-pattern registry (shared dir plus an optional data-only local overlay); exit 0 valid, 1 with the error list |
| `theory-route` | `--unit`*, `--text-file`*, `--claim-type`, `--shared`, `--patterns-local` | read-only: list candidate theory patterns for a unit text (keyword and LaTeX features; candidates only, activations are recorded separately) |
| `migrate` | `--from-version` (`1`) | OUT OF SCOPE for the MVP: importing a v1 audit is not implemented; always exits 2 |

Every workspace subcommand also takes `--workspace ABS` (required), `--json` and `--anchor ABS` (or env `PROOFAUDIT_ANCHOR`).
<!-- END GENERATED:cli_reference -->

Rules that go beyond `--help`:

| Command / option | Rule |
|---|---|
| `init --assurance` | values `draft` and `submission`; the **default is `draft`**; `submission` is always explicit. `submission` also needs `--anchor ABS` (outside the workspace; sets `anchor_required` automatically) or `--accept-no-anchor` (records `anchor_waived: true`; `FINAL_MANIFEST.json` and `PROOF_AUDIT.json` `trust_model` then say "no external anchor; detects accidental/naive edits only"); without either the command exits 2. `--anchor-required` makes the anchor mandatory for a draft run too. |
| `init --main-label LABEL`, `freeze --main-label LABEL` | explicit main (headline) results, repeatable; a label must name an auditable unit (theorem, lemma, proposition, ...) or the command fails and persists nothing. `main_result_ids` is the union of these labels and the main-file theorem environments; an empty set makes every issue `GLOBAL` and `validate` warns. |
| `freeze --strict-crosscheck` / `--no-strict-crosscheck` | a label mismatch against the `proof_index.py` cross-check blocks the freeze; **strict is already the default under `assurance = submission`**, `--no-strict-crosscheck` turns it off there. |
| `record --kind local-check` | store `check.json` bound to the current statement hash and proof-span hash; required for `CHECKING -> CHECKED` and re-verified by `finalize-result`. A formatting-only revision (semantic hash and proof hash unchanged) is rebound mechanically by `freeze`; any other change makes the unit `STALE` and `resume` prints `results[uid].stale_reason` (cleared when the unit is finalized again). |
| `record --kind input-check` / `input-check --input-id IN --review-call RV` | the only way an input reaches `EXACT_STATEMENT_CHECKED` or `INDEPENDENTLY_CHECKED`: a RETURNED `input-review` call (role objective `INPUT_VALIDATION`, begun with `review-begin --role input-review --input-id IN`) whose receipt `{consumer_unit_id, input_id, statement_sha256, source_locator, status VALIDATED, check_level, review_call_id}` is bound to the consumer unit and the current statement hash. Failure evidence never doubles as input evidence. |
| `review-fail --call-id RV --error-code CODE` | record a failed call with a typed `error_code` (section 10); every `ERROR` call carries a code. |
| `review-reply --parent-call RV --finding-id RV-NNNN#N [--supersedes RV]` | reply in the parent's bound thread, about the reviewer's own finding only; the reply must carry `resolution_of_finding` (`STILL_HOLDS`, `WITHDRAWN` or `NARROWED`) and any new finding it raises enters the disposition universe. `--supersedes` retries a `PENDING`/`TIMEOUT`/`ERROR` reply only. |
| `review-begin --supersedes RV` | explicit retry of a `PENDING`/`TIMEOUT`/`ERROR` call (`supersedable_call_states`); a `RETURNED` call is never superseded (its findings stay in force), start a fresh re-review instead. |
| `review-correct-response --call-id RV` | malformed-response recovery: atomically supersedes an `ERROR` + `MALFORMED_RESPONSE` call with a same-thread correction call (`kind = correction`, template `proof_correction.txt`) that, once valid, performs the original transition. At most 2 corrections per chain, then a fresh-thread retry with `review-begin --supersedes`. |
| `review-complete --receipt ABS [--trace ABS]` | provider receipt (model, reasoning, trace hashes) instead of executor-declared values; without a trace the call is `DECLARED`; with a trace that names the thread, tool call and prompt/response hashes it is `SELF_ATTESTED_TRACE_BOUND`. |
| `evidence-validate --evidence-id E --review-call RV` | independent `evidence-review` validates a witness; only then may evidence support S0/S1 `CONFIRMED`. The evidence-review verdict judges the witness, not the paper: `ACCEPT` with empty findings and `witness_satisfies_hypotheses: true` for a valid witness, `REJECT` with findings for an invalid one; `FINDINGS` is a malformed response for this role. |
| `advance --unit-id U --to GATE_PASSED` | gate carry-over from `STALE` only (section 7); refused unless the passed gate still binds the current statement and its context (which includes the proof text of any label the statement cites inside another unit's proof) and the stale cause is not statement-level. |
| `review-begin --role convergence --diff-id D-NNNN [--paths ABS ...]` | `--diff-id` is required for, and only for, the convergence role; the diff must target the active freeze. The call gets the diff record, a CLI-rendered closure matrix (`audit/state/convergence/<call-id>.closure_matrix.json`: issues open now or closed since the baseline snapshot, without state, disposition or review), the graph and the semantic edges, the inputs and the scope files (frozen sources named in `--paths`, else every changed source); an issue lies in a scope through its unit's statement and proof files, its recorded location and its closure's location and repair site. `--context-paths ABS ...` adds sources of the active freeze outside the scope that the reviewer reads as context; they are listed in the prompt and in the matrix (`context_files`), add no matrix entry and do not count as covered. Every other file a matrix issue lies in is added as context by the CLI. An extra path that is not on the allowlist is accepted only as a verified pre-repair copy (its normalized hash equals a changed source of the baseline). Calls with different scopes of the same diff may be live together; `--supersedes` keeps the diff and the scope of a call on the current sources; a call on older sources (or one without a diff) is retired by any new convergence call. The response carries `convergence_check` `{diff_id, entries: [{issue_id, verdict, location}]}` covering exactly the matrix (`CLOSED`, `NO_DEFECT`, `STILL_OPEN`, `UNCLEAR`); `ACCEPT` with a `STILL_OPEN`/`UNCLEAR` entry is malformed. |
| `convergence-verdict --diff-id D-NNNN (--lock-lint ABS \| --no-lock-manifest)` | post-repair P6. `CONVERGED` needs: every changed source in the scope of a RETURNED, trace-bound, unsuperseded convergence review of that diff on the current source set; no convergence review on that source set left `PENDING`/`TIMEOUT`/`ERROR` (supersede it); a diff from the round's baseline (the baseline of a round whose latest verdict is `NOT CONVERGED`; else the first `pre-apply` snapshot after the last `CONVERGED` verdict; without one, the baseline of that converged round, which is then re-evaluated) and no `issue-close` after the baseline from an older snapshot; every S0/S1 closed or dismissed since the diff's snapshot in the closure matrix of some covering review that received every frozen file the issue lies in and began after the issue's latest closure or dismissal (or before an author decision on it); every auditable unit that a refreeze, `invalidate` or failed local-check rebind after the baseline made `STALE` (also again) or gave a new statement revision, while a unit review of it had returned, and every auditable unit such a refreeze created, `REVIEWED` or `FINALIZED` with a trace-bound unit review begun after that change and every finding of the unit disposed; no open S0/S1; no `STILL_OPEN`/`UNCLEAR` entry for an S0/S1 in any RETURNED convergence review of the current source set unless, after that review returned, the author waived the issue or dismissed it with a user receipt signed after that time (later reviews do not overrule it); every finding of every RETURNED convergence review of the current source set, provisional ones included, cited by some issue's `finding_refs`; and the lock-lint JSON (`cache_queue_lint.py --json-out`) with `summary.FAIL` the integer 0. The diff-ledger and lock-row conditions of P6 stay with the executor. S2/S3 `STILL_OPEN` entries are notes. Writes `CONVERGENCE_VERDICT.json` and `.md` and always exits 0 (the verdict is in the output). |
| `factcheck-record` refs | a claim's `refs` are ids of the data files: `U-`, `I-`, `IN-`, `E-`, `RV-`, `FRZ-`, `SNAP-` or `D-` followed by at least four digits. |
| `evidence-run --approved-script-sha256 HASH` | under `assurance = submission` the script hash must be one a human approved (the script runs without an OS sandbox; the hash is an approval attestation, not isolation). |
| `diff-record --from SNAP-ID` | records the diff **authority object** `D-NNNN` (`from_snapshot_id`, `to_source_set_sha256`, `generated_event_seq`) from a snapshot taken BEFORE the repair to the current frozen sources. **diff-record is the last source-sensitive step before issue-close** (only non-source commands such as `issue-close` itself may follow): record it only after the repair is frozen and the blind re-review has bound the repaired source set, because any later source change (or a re-freeze) makes the diff stale and `issue-close` refuses it. |
| `issue-close --issue-id I --review-call RV --diff-id D-NNNN` | the only way to close an S0/S1, confirmed or repaired before confirmation (`FIXED_PENDING_REAUDIT` -> `CLOSED`): a fresh `SELF_ATTESTED_TRACE_BOUND` ACCEPT unit-review begun after the fix and bound to the same `to_source_set_sha256` as the diff, plus a non-empty diff that the CLI recomputes from the recorded snapshot. A hand-made diff file is not accepted (the old `--diff ABS` option is gone). A repair made outside the unit's statement and proof (prose next to it, a remark, the text of another unit) closes by location with `--baseline ABS`: the pre-fix copy of the file of the issue's recorded location, accepted only when its normalized hash equals the hash the baseline snapshot recorded; the change from it to the frozen current file must touch the recorded location, read in the baseline's line numbers. An explicit `--baseline` always closes by location, even when the unit's statement or proof also changed. A repair placed next to the defect rather than on it, for example a convention stated before the theorem, declares its site with `--fix-location PATH:LO-HI` (or `PATH:LINE`) together with `--baseline`, which is then the pre-fix copy of PATH; LO-HI is read in that copy's line numbers, PATH must be a frozen source, and the change must touch the declared site. The issue's recorded location is never moved: the closure records it next to the repair site. `closed_by.basis` is `unit`, `location` or `repair_site`; a location or repair-site closure keeps the overlapping hunks, and a repair-site closure also keeps `closed_by.repair_site` and the issue location in `closed_by.location`. |
| `issue-waive --issue-id I --user-receipt ABS` | the only path for waiving an open S0/S1; needs a user-signed receipt. |
| `export` | needs a current successful `finalize-audit`: `PROOF_AUDIT.json` is only a `PASS` when `FINAL_MANIFEST.json` exists, is `FINALIZED` at the run's assurance and still matches issues, inputs, results, review calls, candidate report, fact-check and event head (only `export` events may follow it). Export before `finalize-audit` yields `WARN` / `not_finalized`; a submission run refuses. |
| `recover` | finish or roll back an interrupted commit (journal); prints `recovered`, `pending`, `quarantined` and the chain/artifact errors, and exits 1 while any remain. |
| `repair-integrity` | **two-step**, human-run recovery from a hand edit of an authority file or a quarantined journal: `repair-integrity --dry-run` lists every discrepancy and prints a `digest`; `repair-integrity --expected-digest DIGEST --reason TEXT [--operator NAME]` then appends ONE chained `repair_integrity` event that re-baselines the changed files and acknowledges the quarantined journals. It exits 3 (`IntegrityError`) when the event chain itself is broken or does not extend the external anchor, because there is nothing safe to re-baseline onto. A wrong or missing digest only reports. |
| `anchor write\|read\|verify [--anchor ABS]` | external anchor (append-only copy of the event head, kept outside the workspace; also env `PROOFAUDIT_ANCHOR`, and `--anchor` on every workspace command); `validate` prints `anchored` and, when false, the assurance note (the chain then detects accidental edits only). A submission gate needs the anchor sequence to equal the current event head. |
| `validate` | all mechanical checks; also reports `quarantined` (journals that failed strict validation and are not yet acknowledged by `repair-integrity`). |

**Integrity preflight and journal quarantine.** Every mutating command first verifies the event chain and the
recorded hash of each authority file; a mismatch (a hand edit, an unrecovered journal, an unacknowledged
quarantine) refuses the mutation with exit 3 (`IntegrityError`) so a hand edit can never be laundered into a
fresh, validly hashed event. A crash journal is replayed only if its schema, transaction id, target paths
(workspace-relative, on the closed artifact allowlist, no `..`/absolute/ADS components), staged and previous
hashes and event line all check out; anything else is moved to `audit/state/journal_quarantine/` and blocks until
a human inspects it and runs `repair-integrity`. Event actions are registered in `enums.json` `event_actions`
(including `rebind_local_check`, `rebind_local_check_proof`, `local_check_rebind_failed`, `repair_integrity`).

**Not implemented** (specified, no runnable example anywhere): `repair-record`, `patch-check`,
`patch-apply [--dry-run]`, `snapshot-restore`, `quote-record`, bib/DOI verification, `migrate`
(out of scope for the MVP: accepted by the parser, always exits 2), and the `--engine` option of `proofcheck`
(not yet implemented in the CLI). Until they exist, `proof-repair` produces only a
**non-authoritative proposal** under the legacy path: no patch is applied, no CLI receipt is
simulated by hand, no PASS or submission claim is made, and `PAPER_CITATION` inputs cannot reach
`INDEPENDENTLY_CHECKED` (they are capped at `LOCAL_EXCERPT_ONLY` / `NOT_CHECKED`).

Review roles accepted by `review-begin` are exactly the `review_role` values of section 10: `statement-gate`,
`unit-review`, `report-factcheck`, `convergence`, `evidence-review` and `input-review` (repair stress tests and
blind re-reviews use `unit-review` with the repair/updated paths until dedicated roles exist).
Review input paths are the role's mandatory paths plus optional extra paths; extra paths must lie
inside the workspace.

Exit codes (generated). Code `3` covers both a stale workspace (sources changed since the freeze) and an
integrity failure (`IntegrityError`: hand-edited authority file, broken chain, unacknowledged quarantine, anchor
not extended):

<!-- BEGIN GENERATED:exit_codes -->
| name | code |
|---|---|
| `ok` | `0` |
| `finding` | `1` |
| `usage` | `2` |
| `stale` | `3` |
| `lock` | `4` |
| `waiting` | `5` |
<!-- END GENERATED:exit_codes -->

## 12. Identifier rules

- Issue, input, evidence, review, patch, snapshot IDs are allocated by the CLI inside the lock
  (`I-0007`, `IN-0003`, `E-0012`, `RV-0018`, `P-0003`, `SNAP-0008`). An LLM never invents one; an
  unallocated ID in a submitted record is rejected.
- Assumption IDs are the registry IDs of `assumptions.lock.md` (`A1`, `A2`, ...). A proposed new
  assumption is written as `PROPOSED:<issue-id>:<n>` until the repair CLI step registers it; the
  strings `A_new1`, `A_old3` and any other local `A_*` spelling are not valid identifiers. Local
  proof devices keep their own letters (`E_k` events, `H_k`, `B_k`, `O_k`) and are never `A_k`.
- Obligations `O1..`, bridges `B1..`, lemmas `L1..` are package-local.

## 13. Artifact manifest header (one schema)

Every generated Markdown artifact begins with this header; the CLI fills the hash and ID fields.

```markdown
---
artifact: <value from enums.json artifact list>
scope: local | dependency_expanded | global
source_files: [paper.tex, supplement.tex]
theorem_ids: []
assumption_ids: []
issue_ids: []
audit_id: PA-YYYYMMDD-NNN
freeze_id: FRZ-NNNN
commit: <git short SHA or source_set_sha256>
generated: YYYY-MM-DDTHH:MM:SSZ
generator: <skill name + version>
---
```

Eleven fields; "six-line header" wording is obsolete. Domain-specific optional extensions (for example `sections_covered`, `venue`, `claim_ids` for stat writing skills, see `stat-codex-dialogue.md`) are additions to this list, never replacements of it. Timestamps are UTC ISO-8601 with `Z`. The
`artifact` value must come from `enums.json` (add new values there first). `commit` is mandatory and
is filled; `pending` is only legal in shared reference files.

## 14. Artifact names (logical keys of `artifact-paths.json`)

Skills refer to artifacts by the logical **key** exactly as it appears in the table below (the file is
`stat-shared-references\artifact-paths.json`, not `scripts\`). A name that is not a key here does not
exist: retired spellings such as `results_state`, `events_log`, `run_state`, `assumption_ledger`,
`constants_ledger`, `notation_ledger`, `dependency_graph`, `final_report_candidate`, `repair_file`,
`proof_audit_json`, `issue_log` and `codex_stress_test` must not be used. Placeholders use
`str.format` fields. The only discussion log is `codex_discussion` (`codex_cross_review.md` is
retired). `lock_manifest_validation.md` lives at `audit/08_post_repair/lock_manifest_validation.md` and
nowhere else (it is not a logical key).

<!-- BEGIN GENERATED:artifact_paths -->
| logical key | path (relative to the paper workspace) | CLI-only authority | created by `init` |
|---|---|---|---|
| `paper_audit_export` | `PROOF_AUDIT.json` | yes |  |
| `audit_root` | `audit` |  |  |
| `inbox` | `audit/inbox` |  | dir |
| `state_dir` | `audit/state` |  | dir |
| `lock` | `audit/state/.proofaudit.lock` |  |  |
| `results` | `audit/state/RESULTS.json` | yes |  |
| `events` | `audit/state/events.jsonl` | yes |  |
| `frozen_manifest` | `audit/state/frozen_manifest.json` | yes |  |
| `freeze_archive` | `audit/state/freezes/{freeze_id}.json` |  |  |
| `review_calls` | `audit/state/review_calls.json` | yes |  |
| `run` | `audit/state/run.json` | yes |  |
| `reviews_dir` | `audit/state/reviews` |  | dir |
| `review_dir` | `audit/state/reviews/{call_id}` |  |  |
| `review_request` | `audit/state/reviews/{call_id}/request.json` |  |  |
| `review_prompt` | `audit/state/reviews/{call_id}/prompt.txt` |  |  |
| `review_response` | `audit/state/reviews/{call_id}/response.txt` |  |  |
| `review_result` | `audit/state/reviews/{call_id}/result.json` |  |  |
| `snapshots_dir` | `audit/state/snapshots` |  | dir |
| `snapshot_manifest` | `audit/state/snapshots/{snapshot_id}/manifest.json` |  |  |
| `diff_record` | `audit/state/diffs/{diff_id}.json` |  |  |
| `index_dir` | `audit/01_index` |  | dir |
| `proof_index` | `audit/01_index/proof_index.json` |  |  |
| `proof_index_md` | `audit/01_index/PROOF_INDEX.md` |  |  |
| `check_plan` | `audit/01_index/CHECK_PLAN.md` |  |  |
| `execution_order` | `audit/01_index/EXECUTION_ORDER.md` |  |  |
| `statements_dir` | `audit/01_index/statements` |  | dir |
| `statement` | `audit/01_index/statements/{unit_id}.json` |  |  |
| `statement_revision` | `audit/01_index/statements/history/{unit_id}.r{revision:03d}.json` |  |  |
| `inputs` | `audit/02_ledgers/inputs.json` | yes |  |
| `inputs_md` | `audit/02_ledgers/inputs.md` |  |  |
| `assumptions` | `audit/02_ledgers/assumptions.json` |  |  |
| `constants` | `audit/02_ledgers/constants.json` |  |  |
| `notation` | `audit/02_ledgers/notation.json` |  |  |
| `graph` | `audit/03_dependencies/graph.json` | yes |  |
| `semantic_edges` | `audit/03_dependencies/semantic_edges.json` | yes |  |
| `invalidation` | `audit/03_dependencies/invalidation.json` |  |  |
| `dependency_graph_md` | `audit/03_dependencies/dependency_graph.md` |  |  |
| `local_check` | `audit/04_local_checks/{unit_id}/check.json` |  |  |
| `local_check_md` | `audit/04_local_checks/{unit_id}/check.md` |  |  |
| `raw_review_refs` | `audit/04_local_checks/{unit_id}/raw_review_refs.json` |  |  |
| `theory_route` | `audit/04_local_checks/{unit_id}/theory_route.json` |  |  |
| `theory_probe_bundle` | `audit/04_local_checks/{unit_id}/theory_probes.json` |  |  |
| `evidence` | `audit/05_adversarial/evidence/{evidence_id}/evidence.json` |  |  |
| `evidence_script` | `audit/05_adversarial/evidence/{evidence_id}/counterexample.py` |  |  |
| `evidence_stdout` | `audit/05_adversarial/evidence/{evidence_id}/stdout.txt` |  |  |
| `evidence_stderr` | `audit/05_adversarial/evidence/{evidence_id}/stderr.txt` |  |  |
| `evidence_receipt` | `audit/05_adversarial/evidence/{evidence_id}/receipt.json` |  |  |
| `codex_discussion` | `audit/05_adversarial/codex_discussion.md` |  |  |
| `issues` | `audit/06_reports/issues.json` | yes |  |
| `issue_log_md` | `audit/06_reports/issue_log.md` |  |  |
| `report_data` | `audit/06_reports/REPORT_DATA.json` | yes |  |
| `report_claims` | `audit/06_reports/REPORT_CLAIMS.json` |  |  |
| `report_candidate` | `audit/06_reports/FINAL_REPORT.candidate.md` |  |  |
| `report_factcheck` | `audit/06_reports/REPORT_FACTCHECK.json` | yes |  |
| `final_report` | `audit/06_reports/FINAL_REPORT.md` | yes |  |
| `final_manifest` | `audit/06_reports/FINAL_MANIFEST.json` | yes |  |
| `repairs` | `audit/07_repairs/repairs.json` |  |  |
| `patches` | `audit/07_repairs/patches.json` |  |  |
| `repair_dir` | `audit/07_repairs/{issue_id}` |  |  |
| `repair` | `audit/07_repairs/{issue_id}/repair.json` |  |  |
| `proof_package` | `audit/07_repairs/{issue_id}/proof_package.md` |  |  |
| `patch_diff` | `audit/07_repairs/{issue_id}/patch.diff` |  |  |
| `re_audit` | `audit/08_post_repair/re_audit.json` |  |  |
| `diff_ledger` | `audit/08_post_repair/diff_ledger.json` |  |  |
| `new_issues` | `audit/08_post_repair/new_issues.json` |  |  |
| `convergence_verdict` | `audit/08_post_repair/CONVERGENCE_VERDICT.json` |  |  |
| `convergence_verdict_md` | `audit/08_post_repair/CONVERGENCE_VERDICT.md` |  |  |
| `closure_matrix` | `audit/state/convergence/{call_id}.closure_matrix.json` |  |  |
<!-- END GENERATED:artifact_paths -->

<!-- BEGIN GENERATED:artifact_authority -->
Authority keys (written only through the CLI): `results`, `events`, `frozen_manifest`, `review_calls`, `run`, `inputs`, `graph`, `semantic_edges`, `issues`, `report_data`, `report_factcheck`, `final_report`, `final_manifest`, `paper_audit_export`
<!-- END GENERATED:artifact_authority -->

**What `init` creates.** <!-- BEGIN GENERATED:init_dirs -->
`init` creates exactly these directory keys: `inbox`, `state_dir`, `reviews_dir`, `snapshots_dir`, `index_dir`, `statements_dir`. Every other directory is created on demand by the command that first writes into it.
<!-- END GENERATED:init_dirs -->
Directories such as `02_ledgers`, `03_dependencies`, `04_local_checks`, `05_adversarial`, `06_reports`,
`07_repairs` and `08_post_repair` are created on demand by the first command that writes there; a skill
must not assume they exist right after `init`.

`assumptions.lock.md` and `cited_results.lock.md` live at the paper root and are written only by the
repair/registry CLI steps (`assumptions-lock-protocol.md`, `cited-results-lock-protocol.md`).

## 15. Report data (counts and tables come from the CLI)

Counts, status tables, issue tables, unchecked scope, and the sketch line come from `report-data`
(`REPORT_DATA.json`); generated blocks carry a hash comment and may not be edited. The LLM fills only
narrative slots, each sentence citing `unit_id` / `issue_id` / `input_id` / `evidence_id`.
`REPORT_CLAIMS.json` lists every factual sentence and table row with its supporting IDs; an
independent read-only fact-check bound to the candidate's sha256 must return no
`UNSUPPORTED`/`CONTRADICTED` claim before `finalize-audit` copies the identical bytes to
`FINAL_REPORT.md`. Any edit after the fact-check invalidates it.

## 16. Enumeration appendix (generated)

Unit kinds, graph edge types, snapshot kinds and every other `enums.json` key not shown above.

<!-- BEGIN GENERATED:enum_units -->
| enum key | values |
|---|---|
| `theorem_kinds` | `theorem`, `lemma`, `proposition`, `corollary`, `claim`, `definition`, `assumption`, `conjecture`, `hypothesis`, `condition`, `property`, `fact` |
| `auditable_kinds` | `theorem`, `lemma`, `proposition`, `corollary`, `claim`, `conjecture`, `property`, `fact` |
| `main_result_kinds` | `theorem` |
| `inventory_kinds` | `theorem`, `lemma`, `proposition`, `corollary`, `claim`, `definition`, `assumption`, `conjecture`, `hypothesis`, `condition`, `property`, `fact`, `remark`, `example` |
| `dependency_edge_type` | `syntactic_ref`, `semantic_dependency`, `assumption_dependency`, `definition_dependency`, `restatement_consumer`, `hardcoded_reference`, `proof_ref` |
| `snapshot_kind` | `audit-baseline`, `pre-apply`, `post-apply`, `manual` |
<!-- END GENERATED:enum_units -->

<!-- BEGIN GENERATED:enum_other -->
| enum key | values |
|---|---|
| `review_kinds` | `review`, `reply`, `correction` |
| `supersedable_call_states` | `PENDING`, `TIMEOUT`, `ERROR` |
| `reply_resolution` | `STILL_HOLDS`, `WITHDRAWN`, `NARROWED` |
| `input_check_status` | `VALIDATED`, `NOT_VALIDATED` |
| `input_check_level` | `EXACT_STATEMENT`, `INDEPENDENT` |
| `prompt_max_chars` | `6000` |
| `approved_template_sha256` | `proof_correction.txt` = `sha256:bf98d7da623dc543276750a0c71000bbb4855eb48144b6833b962a6b08adc7ae`; `proof_reply.txt` = `sha256:aaf99b8c6b465f126a49f495776e9f02677cc31d4f1d7f871875c5d4d7a2426f`; `proof_review.txt` = `sha256:7d7b710826826638fd09059a4e05c2cf2db57729fd51e1988de8fe92e8872100` |
| `env_alias_prefixes` | `theorem`, `lemma`, `proposition`, `corollary`, `conjecture`, `definition`, `assumption`, `hypothesis`, `remark`, `thm`, `lem` |
| `env_alias_prefix_remainder` | `^(?:[A-Za-z]\|\d+\|app\|main\|supp\|bis\|prime)?$` |
| `event_actions` | `init`, `set_run_options`, `set_main_labels`, `freeze`, `advance`, `invalidate`, `snapshot`, `diff_record`, `convergence_verdict`, `rebind_local_check`, `rebind_local_check_proof`, `local_check_rebind_failed`, `repair_integrity`, `record_issue`, `record_issue_state`, `record_input`, `record_input_state`, `record_input_check`, `record_statement_canonical`, `record_edge`, `record_mechanical_finding`, `record_local_check`, `record_theory_route`, `record_theory_probes`, `review_begin`, `review_bind`, `review_complete`, `review_complete_error`, `review_correct_response`, `review_reply`, `review_timeout`, `evidence_record`, `evidence_run`, `evidence_validate`, `issue_close`, `issue_waive`, `report_data`, `report_record`, `factcheck_record`, `finalize_result`, `finalize_result_unfinished`, `finalize_audit`, `export`, `set_assurance` |
| `theory_pattern_activation` | `REQUIRED`, `POSSIBLE`, `NOT_APPLICABLE` |
| `theory_stage_status` | `PASS`, `FAIL`, `CONDITIONAL`, `BLOCKED`, `UNRESOLVED`, `NOT_APPLICABLE` |
| `theory_precondition_status` | `ESTABLISHED`, `VIOLATED`, `UNSTATED`, `UNRESOLVED`, `NOT_APPLICABLE` |
| `theory_probe_status` | `PASS`, `EXACT_FAILURE`, `STRUCTURAL_MISMATCH`, `CANDIDATE`, `UNRESOLVED`, `NOT_APPLICABLE` |
| `theory_probe_id` | `quantifier_diff`, `boundary_scan`, `rate_ledger`, `probability_budget`, `convergence_modes`, `usepoint_matrix` |
<!-- END GENERATED:enum_other -->
