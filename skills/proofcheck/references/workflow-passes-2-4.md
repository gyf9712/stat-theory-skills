# Passes 2-4: support lemmas, global consistency, adversarial review, Codex cross-review

> Merged reference file: the parts below are the former `workflow-passes-2-3.md`, `workflow-pass4-adversarial.md`, `codex-adversarial.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: workflow-passes-2-3.md -->

### 4. Pass 2 — Check Support Lemmas

After the critical path is confirmed, check the remaining lemmas, in parallel within each layer if useful.
Same per-unit record as Pass 1. Parallel sub-agents only **extract and propose**: each writes one
per-unit shard to `audit/inbox/` via `capture`; they do not append to shared ledgers, allocate IDs, or
adjudicate. The main thread merges shards with `record` (single writer, no lost updates).

Also maintain (CLI-recorded ledgers, logical keys `constants` and `events`):
- constants: which are universal vs problem-dependent
- probability events, their definitions, and how they compose

### 5. Pass 3 — Global Consistency

Cross-cutting checks after all local checks:

1. **No circular dependencies** — trace every chain to base assumptions
2. **Notation consistent** — no symbol drift between sections
3. **Assumptions propagate** — every cited assumption is in scope where used
3b. **Shared assumption store** (if `assumptions.lock.md` exists; schema in `../../stat-shared-references/assumptions-lock-protocol.md`) — resolve every theorem's invoked assumption IDs against the registry and run consistency triage, **not** satisfiability certification. Flag: (i) an assumption stated in a proof that is not a registry ID (unregistered — should be invoked or appended); (ii) two near-duplicate registry rows that are the same assumption under different short names (should be one ID); (iii) a theorem co-invoking IDs marked `incompatible-with` each other or two `variant-of` the same base; (iv) invoked-but-unused IDs (minimality — a theorem carrying an assumption its proof never consumes, which weakens its stated generality). Expand any profile alias (`P-base = {A1,A2,A3}`) before the unused check. Emit `PASS: no direct contradiction found` / `FLAG: axis tension` / `FAIL: direct contradiction` / `UNKNOWN: common model not certified` — never claim the full registry is jointly satisfiable (a framework may hold mutually exclusive regimes on purpose). Record findings as the `assumption_lock_triage` artifact (`03_dependencies`).
3c. **Statement-versus-proof assumption matrix** (every theorem; and again for each restatement in a supplement or a different section). Write `audit/03_dependencies/statement_proof_assumption_matrix.md` with these sets per theorem:
    - `stated`: assumptions in the theorem statement;
    - `inherited`: assumptions imported through "under the same assumptions as Theorem k" or a standing-assumption block, expanded to IDs; `available = stated ∪ inherited`;
    - `direct-used`: assumptions this proof consumes itself;
    - `transitive-required`: the union of what every lemma in the dependency chain requires, taken from the lemmas' own statements and proofs.

    Comparisons are made by **logical consequence under the same scopes and quantifiers**, not by comparing IDs. *Hidden or added*: for each element `r` of `direct-used ∪ transitive-required`, test whether `available ⊨ r`; any `r` that fails is an **added or hidden condition** (the theorem is stated under less than the proof needs; check whether the paper's own simulations or data analysis violate it; a lemma proved under a stronger condition than the theorem claims lands here, for example a plug-in assumed consistent while the theorem allows it to differ from the truth). *Unused*: test each assumption `a ∈ stated` by deletion, `a` is unused iff `(available \ {a}) ⊨ (direct-used ∪ transitive-required)`; testing the set `stated \ consequences(required)` is wrong because jointly sufficient assumptions (`A ∧ B ⇒ C`) would both be marked unused. An unused assumption means the theorem is more demanding than its proof requires (a weaker-hypothesis version may exist, or the proof silently needs something else, so look for the second case first). For a restatement, diff `stated` against the original theorem's `stated` term by term, including `≤` versus `<`, quantifiers, and the norm. A script may propose candidate IDs (`../stat-shared-references/scripts/proof_index.py`); the set differences, the implication judgments and their classification are not delegated to string matching. Any added or hidden condition on a PRIMARY theorem is at least S1.
4. **Theorems assemble** — each main theorem's transitive dependencies all proved
5. **Quantifier consistency** — check "for all ∃" vs "∃ for all", uniform vs pointwise, parameter-dependent vs universal constants
6. **Probability/event consistency** — events defined? Intersections handled? Failure probability accumulated correctly?
7. **Constants/rates consistency** — are `O(·)` terms hiding forbidden dependencies? Rates preserve all `n`, `d`, `δ`, `ε`?
8. **Asymptotic-order consistency / negligibility closure** — every disappearing term must have a recorded comparison scale and a recorded bridge. For each proof unit, build a local dropped-term ledger with columns `Term dropped | Needed scale | Support source | Bridge | Verdict`, where `Support source` is one of `local bound`, `earlier proved lemma`, or `audited citation`, and `Bridge` is the explicit calculation or one-line mode conversion that turns that support into the claimed `o(·)` / `o_p(·)` / negligible / dominated conclusion. Deterministic order arithmetic may pass trivially, but any uniformity, conditioning, dependence, Taylor-remainder, or parameter-dependent-constant claim requires an explicit derivation. If a unit drops a term without a filled bridge entry, proves only the wrong scale, or upgrades pointwise or on-event control to uniform or unconditional negligibility without justification, flag.

For the asymptotic-order check, each `check.json` carries the bridge in the mandatory `dropped_term_ledger` field (view):

```markdown
### Dropped-Term / Negligibility Ledger
| Term dropped | Needed scale | Support source | Bridge | Verdict |
|--------------|--------------|----------------|--------|---------|
```

A missing row, wrong comparison scale, unsupported dominance claim, or unjustified pointwise-to-uniform / on-event-to-unconditional upgrade is a Global Consistency flag. See the *Trap Catalogue* item #9 and the *Negligibility-Closure Trivial-Pass Tier* in `../../stat-shared-references/proof-strategy.md` for the discriminator between Tier-1 (deterministic order arithmetic, free pass), Tier-2 (stochastic mode conversion, one-line bridge), and Tier-3 (uniformity / conditioning / dependence / Taylor / parameter-dependent constants, explicit derivation required).

---

<!-- PART: workflow-pass4-adversarial.md -->

### 6. Pass 4 — Adversarial Review

Deliberately try to break the proof:

**Counterexample search**: What happens with d=1, n=1, zero variance, singular matrix, boundary of parameter space, heavy tails, equal parameters, probability-zero events, flat/non-smooth functions? The attempt is **mandatory for every INVALID / S0 candidate (FATAL included), not only for lower tiers**: either an exact counterexample / failing-step certificate, or an explicit record that the attempt failed. A counterexample script is run only through `evidence-run` (timeout, hashes, `numeric_mode`); exact-arithmetic output may support `CONFIRMED`, floating-point or random-search output is a `CANDIDATE` only.

**Hidden assumption search**: For each proof unit check:
- Division by zero? Matrix invertibility without proof?
- Limit/expectation/derivative/integral exchange without justification?
- Concentration without independence/tail checks?
- Compactness without compact domain?
- Minimizer existence assumed? Uniqueness used but not proved?
- High-probability statements used simultaneously without union bound?
- Uniform result claimed from pointwise proof?

**External theorem misuse**: Check exact prerequisites, finite-sample vs asymptotic, pointwise vs uniform, matching notation.

**Stress assumptions**: Remove each assumption → which step fails? Does proof use stronger version than stated? Are there unused assumptions?

**Assumption load-bearing audit**: For each **load-bearing** assumption (one a main theorem's critical chain actually consumes — skip unused/purely-technical conditions, which the "unused assumption" check above already covers), apply the four tests in `../../stat-shared-references/assumption-loadbearing-audit.md`: T1 Conclusion Restatement (`S0`, merges with the circularity gate), T2 Verification Target Assumed (`S1`), T3 Central Difficulty Pre-emption (`S1`, capped — escalates to `S0` only as a vacuous-class / `OVERSTATED` statement-scope / silent-downstream defect), T4 Comparative Axis Reversal (`S1` headline / `S2` local). This needs the introduction's claimed central difficulty and the Task 2A inventory, not just the local proof — that is why it lives in Pass 4, not Pass 2. Absence of a finding is the expected result for a clean conditional theorem; proof *length* is never evidence. For any flagged assumption, produce the Original Assumption Challenge Ledger from that reference and route by repair type (T1 → proof-repair; relaxable T2/T3/T4 → theory-sharpen; oversold-but-correct → stat-polishing).

Record findings through `capture`/`record` as `issues` (category `HIDDEN_ASSUMPTION` and so on) with `evidence` for counterexamples; the load-bearing-audit findings and the Challenge Ledger go into `codex_discussion` (logical keys; there is no separate hidden-assumptions, counterexamples or load-bearing artifact).

---

<!-- PART: codex-adversarial.md -->

#### Codex Cross-Review (required under submission assurance)

Follow `../../stat-shared-references/proof-review-protocol.md` for parameters, prompts, threads, and
failure handling, and `../../stat-shared-references/codex-protocol.md` for the dialogue discipline. In
short: model `gpt-6.3-astra`, reasoning `medium`, a **fresh thread per result or cluster**, prompts
rendered by the CLI from fixed templates and containing **file paths only**. Codex is an adversarial
reviewer to discuss with, not an oracle.

**Independent phase.** Codex reviews the same frozen artifacts Claude checked; it never receives
Claude's issue, severity, or a "Verified" mark. For each shard:

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" review-begin --workspace "C:\abs\paper-root" --role unit-review --unit-id U-0007 --paths "C:\abs\paper-root\audit\01_index\statements\U-0007.json" "C:\abs\paper-root\supplement.tex"
# call mcp__codex__codex with model gpt-6.3-astra, config {"model_reasoning_effort": "medium"}, prompt = the generated prompt.txt
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" review-bind --workspace "C:\abs\paper-root" --call-id RV-0012 --thread-id <threadId returned by the MCP>
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" review-complete --workspace "C:\abs\paper-root" --call-id RV-0012 --response "C:\abs\paper-root\audit\inbox\RV-0012.response.txt" --receipt "C:\abs\paper-root\audit\inbox\RV-0012.receipt.json" --trace "C:\abs\paper-root\audit\inbox\RV-0012.trace.json"
```

The reviewer's model and reasoning effort are never typed by the executor: they come only from a
provider receipt passed as `review-complete --receipt ABS` (required; `--trace ABS` supplies the provider
trace whose sha256 the receipt names). A call without a verifiable trace is `DECLARED` (provisional) and
cannot support a submission-assurance `AUDIT_PASS`.

(Roles are `statement-gate`, `unit-review`, `report-factcheck`, `convergence`, `evidence-review`, `input-review`; template and option spellings are the CLI's, see `review-begin --help`. The call is `PENDING` with a
null thread id until `review-bind`; bind first, parse second. On timeout run `review-timeout` and stop
that gate: a call in state `TIMEOUT` or `ERROR` makes the unit `UNFINISHED`. The reason is a typed
`error_code` (`QUOTA_WAIT`, `ORPHANED_PENDING`, `MALFORMED_RESPONSE`, `REVIEW_UNAVAILABLE`, `NOT_RUN`,
`CONFIG_MISMATCH`), recorded with `review-fail --call-id RV --error-code CODE` (`review-timeout` for the plain timeout).
A `MALFORMED_RESPONSE` call is recovered with `review-correct-response --call-id RV` (same thread, at most 2 corrections), else a fresh thread via `review-begin --supersedes RV`; `--supersedes` only retries a `PENDING`/`TIMEOUT`/`ERROR` call, a `RETURNED` call is never superseded. Never fall back to a
lower effort or another model, never silently retry, never count the partial text.)

**Deterministic coverage, no sampling.** 100% of the main chain is reviewed; the rest of the units are
covered by clusters (up to 2-3 simple results on one dependency edge, one call per complex result), so
every unit gets at least one Codex pass under submission assurance. Under `--assurance draft` the
minimum is every S0/S1 candidate plus every conditional or unfinished unit. The coverage rule used is
printed in the report; "20-30% of Verified units" is retired. A unit with no Codex pass is `claude_only`
and cannot be `AUDIT_PASS` at submission assurance. Any unit may instead be delegated whole to the
`/proof-checker` worker, which writes into the same workspace.

**Reconciliation phase (the only place the two reviews meet).** For every Codex finding record
`ACCEPT`, `PUSH BACK`, or `REQUEST CLARIFICATION` with reasons; push back and clarification go through
`mcp__codex__codex-reply` on that review's thread, carrying only artifact paths, the reviewer's finding
ID, and the counter-argument for that finding. At most 3 rounds per finding, then escalate to the user.

| Reconciliation | Meaning | Action |
|----------------|---------|--------|
| Both find the issue | High confidence | Keep; confidence HIGH; source `claude+codex` |
| Claude found, Codex did not | Possible false positive or Codex miss | Re-examine; independent confirmation by a fresh review before it stands at S0/S1, else downgrade or `DISMISSED` |
| Codex found, Claude missed | Possible blind spot | Add as CANDIDATE with source `codex`; certificate rule applies |
| Both find none | Cross-confirmed | `Verified (cross-confirmed)` only for a unit that had a Codex pass |

The discussion log (`codex_discussion`, the one canonical name) is generated from the call records.
