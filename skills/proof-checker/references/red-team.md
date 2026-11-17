# Counterexample red team, closure and blind re-review, restatement regression

> Merged reference file: the parts below are the former `red-team.md`, `closure-and-blind-review.md`, `restatement-regression.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: red-team.md -->

### Phase 1.5: Counterexample Red Team

For **every INVALID / S0 candidate (FATAL included)**, for each S1 and S2 issue, and for every key lemma that introduces:
- a new inequality bound
- an identifiability/uniqueness claim
- a curvature/PSD/strong convexity assertion
- a uniform-in-parameter claim
- a convergence mode upgrade (pointwise → uniform, in prob → w.h.p.)

Systematically attempt to construct counterexamples using:

| Strategy | Description |
|----------|-------------|
| **Dimensional collapse** | Set d=1 or 2, K=2, n small |
| **Degeneracy** | Singular covariance, tiny weight, overlapping means, identical components |
| **Extremal distributions** | Two-point ±a, bounded non-subGaussian, heavy tails |
| **Adversarial parameter scaling** | Pick parameters making neglected terms dominate |
| **Numeric falsification** | Translate lemma to a function, brute-force optimize over small domain |

**Rule**: Label "counterexample found" ONLY if algebraically verified in exact arithmetic (run through `proofaudit evidence-run`, which stores script, hashes, timeout and `numeric_mode`). Floating-point or random-search findings and "numeric falsification" are `NUMERIC_CANDIDATE` evidence: they never confirm an INVALID/S0/S1 issue. Otherwise log as "candidate counterexample - needs verification."

Record all attempts (successful or not) as evidence records in the workspace.

---

<!-- PART: closure-and-blind-review.md -->

### Phase 2: Repair Suggestions (no in-place fixes)

The former in-place "Fix Implementation" phase is **deprecated and removed**: this skill does not edit
`.tex` files, choose STRENGTHEN_ASSUMPTION/WEAKEN_CLAIM and write it into a theorem, or record "fixes"
that bypass the repair ladder. Repair design, the Phase A/B ladder, change logs, patches, and the
literature gate belong to `/proof-repair`.

What this phase does instead, for each confirmed or candidate issue (ordered S0 -> S3):
- keep the reviewer's `minimal_fix` as an advisory field of the issue;
- when `--deep-fix` is set, emit the `deep_fix_plan` as a **repair-suggestion record** (`capture` ->
  `record`) addressed to `/proof-repair --from-review`; it is never applied here;
- state the ladder-relevant facts you can see (which Phase A branch seems relevant, whether the claim or
  assumptions would change) without choosing: choosing is the repairer's decision.

### Phase 3: Re-Check After the Paper Changed

When `/proof-repair` (or the author) has changed the paper and the workspace holds a newer freeze, re-run
the affected units. For the reviewer's **own earlier findings**, continue on the same thread with
`mcp__codex__codex-reply` (or `mcp__manual_review__review_reply`): the reply carries the **updated
artifact paths** (new statement object, updated source file, updated check record) and the reviewer's
own finding IDs, and asks it to re-check them. **Do not include fix summaries**, descriptions of what
was changed, or the executor's reasoning: the reviewer judges the artifact, not the executor's
narrative. Request the same mandatory checklist. At most `MAX_REVIEW_ROUNDS` replies per finding; then
escalate to the user with both positions.

### Phase 3.5: Global Closure & Independent Verification

#### Global closure checks
After any change, verify the proof as a whole:
- **Statement-conclusion match**: Does the proof end with EXACTLY what the theorem claims (quantifiers, constants, uniformity)?
- **All obligations discharged**: Every node in the obligation DAG is proven or explicitly assumed (and the theorem statement includes it).
- **Case analysis coverage**: Cases partition the domain AND include boundary/degenerate cases.
- **Induction correctness** (if applicable): Base case, inductive step, correct use of IH, induction measure strictly decreases.
- **WLOG reductions**: Each "without loss of generality" spawns a micro-claim proving the reduction is lossless.
- **No silent assumption strengthening**: Any change that strengthened assumptions has propagated to the main theorem statement.

#### Blind re-review (fresh thread) after a change
For every changed unit whose change is **semantic** (any non-empty statement, assumption, rate,
quantifier, probability-level, or dependency diff, at any severity) and for every repair of an
S0/S1 issue, start a **fresh** reviewer thread (`mcp__codex__codex`, never a reply tool) so the reviewer
has no exposure to the original critique or to the executor's account of the fix. The blind prompt is
script-rendered and path-only; its inputs are the **updated statement object, the assumptions registry,
the dependencies (predecessors and consumers), and the updated proof or proof package**, plus the original
issue's location path but not its description. It must not be "the fixed section alone": a reviewer
shown only a hand-chosen section cannot see a changed hypothesis or a broken consumer. The review covers
**every semantic change** in the diff, and each blind round counts against `MAX_REVIEW_ROUNDS`.

If the blind reviewer finds a new issue, record it (certificate rule applies) and hand it to
`/proof-repair`; this skill does not re-enter an edit phase.

#### Regression proof-audit
After changes, re-run:
- DAG acyclicity check (no new cycles introduced; `index`)
- Counterexample suite on all DOWNSTREAM lemmas of modified results
- Assumption-delta report: what became stronger/weaker (`diff`)

---

<!-- PART: restatement-regression.md -->

### Phase 3.6: Theorem Restatement Regression (opt-in)

**Default**: skipped. Existing callers see no change.

**Opt-in**: pass `--restatement-check` on invocation. The skill then runs a cross-location consistency pass after Phase 3.5 (Global Closure) and before Phase 3.9 (Unrecoverable Protocol).

This phase catches a specific class of bugs that Phase 3.5's "Statement-conclusion match" check does NOT catch: **drift between the canonical theorem statement and its restatements elsewhere in the paper** (summary tables, "Key Contributions" / "Summary" sections, abstract, discussion, captions). Common drift patterns observed in practice:

- Main theorem makes a partly-conditional claim (e.g., "regime A unconditional, regime B conditional on assumption X") but a later summary cites it as the fully unconditional version.
- Main theorem κ exponent is `O(d²K²)` but a constants table writes `O(K²)`.
- Main theorem regime condition is squared envelope, but a remark elsewhere still shows the first-order envelope.
- Restatement quietly drops a quantifier ("for $n \ge n_0$") that the proof relied on.

#### Algorithm

1. **Build canonical statement table.** Scan all `*.tex` files in the paper for `\begin{theorem}` / `\begin{lemma}` / `\begin{proposition}` / `\begin{corollary}` blocks with a `\label{...}`. For each: record `(label, full_statement_text, file:line_range)`.

2. **Collect restatement candidates.** For each canonical label `thm:foo`:
   - Every `\Cref{thm:foo}` / `\ref{thm:foo}` / `\cref{thm:foo}` invocation, with the surrounding 2 sentences as candidate restatement context.
   - Rows in tables (`\begin{tabular}` … `\end{tabular}`) that mention the label, the theorem's informal name, or its constants.
   - Bullets in "Key Contributions" / "Summary" / "Main Results" lists.
   - Sentences in the abstract and introduction that paraphrase the theorem.

3. **Normalized diff.** For each (canonical_statement, restatement_context) pair:
   - Strip `\,` `\;` `\!` `~`, normalize whitespace, normalize math-mode delimiters (`$..$`, `\(..\)`, display vs inline).
   - Detect drift signatures (one or more):
     - **conditional_loss** — canonical says "under \Cref{ass:X}" or "for w=1"; restatement omits the conditional.
     - **scope_change** — big-O exponent or rate differs (`O(K^2)` vs `O(d^2K^2)`; `√n` vs `n`).
     - **quantifier_loss** — quantifier present canonically (e.g. "for $n \ge n_0$", "for sufficiently small $\gamma$") absent in restatement.
     - **regime_envelope_change** — first-order leakage `Cγ/(1-Δγ)` vs squared envelope `(Cγ/(1-Δγ))²` (or analogous).
     - **constant_change** — different numeric constant or different parameter dependence stated.
     - **variable_rename** — same role in argument played by differently-named symbol with no explicit alias.

4. **Emit findings.** Each detected drift becomes an entry in `details.restatement_drift` (see "Submission Artifact Emission" below). Drift entries use the compatibility labels (MAJOR/MINOR/CRITICAL = S2/S3/S1 of the computed scale); severity defaults to **MAJOR** (UNDERSTATED/OVERSTATED); the reviewer may downgrade to MINOR if drift is purely cosmetic (e.g. `\,` placement) and upgrade to CRITICAL only if the restatement is used downstream as if it were the canonical (e.g. another proof cites the restated version).

#### What this phase does NOT do
- It does **not** fix drift. The output is advisory; `/proof-repair` designs any rewrite.
- It does **not** alter `details.issues`; restatement drift is reported as a sibling field, so existing consumers reading `issues[]` see no schema change.
- It does **not** alter the top-level `verdict` decision rule. A paper with non-empty `restatement_drift` may still emit `PASS` if all proof obligations are otherwise discharged; the drift is independent of proof correctness. (The reviewer may at its discretion mirror a **CRITICAL**-severity drift into the `issues` list as a regular issue — typically when the restated version is used downstream as if it were canonical — but that is a per-issue judgment, never an automatic rule. MAJOR or MINOR drift never mirrors into `issues`.)

#### Failure mode
If `--restatement-check` is set but the cross-location scan cannot complete, emit `details.restatement_drift: []` plus `details.restatement_check_status: "unavailable"` with a one-line note explaining why. Verifier gates and downstream skills MUST treat `"unavailable"` identically to the field being absent: not blocking. Phases 1 / 1.5 / 2 / 3 / 3.5 / 3.9 / 4 / 5 still run normally. Cases that trigger this fallback include:
- Unreadable `.tex` (parser / encoding error on a file that contains a theorem block).
- Ambiguous label resolution (e.g., the same `\label{thm:foo}` appears more than once with no clear canonical pick).
- **No labeled canonical theorem-like block found** (the algorithm only inspects `\begin{theorem|lemma|proposition|corollary}` blocks with an explicit `\label{...}`; if there is no such block, there is nothing to compare restatements against).
