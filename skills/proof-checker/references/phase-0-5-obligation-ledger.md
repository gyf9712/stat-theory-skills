# Phase 0-0.5 preparation and obligation ledger; research wiki claim ledger

> Merged reference file: the parts below are the former `phase-0-5-obligation-ledger.md`, `wiki-claim-ledger.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: phase-0-5-obligation-ledger.md -->

## Workflow

### Phase 0: Preparation

1. **Resolve the workspace.** With `--workspace ABS`, or when `audit/state/RESULTS.json` exists next to
   the paper, use it (`proofaudit status`, `proofaudit resume`). Otherwise create it:

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" init --workspace "C:\abs\paper-root" --main "C:\abs\paper-root\paper.tex"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" index --workspace "C:\abs\paper-root"
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proofaudit_cli.py" freeze --workspace "C:\abs\paper-root"
```

   (add `--supplement ABS --supplement-mode ...` for a two-file paper; paths are absolute).
2. **Read the canonical index** (units, labels, dependency graph, frozen statements); do not re-parse the
   paper into a private inventory. Identify the main result(s) and the target unit or cluster.
3. **Statement gate.** Every target unit needs `gate.status = PASSED` before deep review. If it is not,
   run the statement-gate review (fresh thread, template for the gate, path-only) first.
4. **Read reference materials** (cited papers, prior results) from their local paths.

### Phase 0.5: Proof-Obligation Ledger

> **Fan-out (Tier-aware) — build the ledger in parallel; never judge in
> parallel.** For a large multi-theorem paper, ledger *construction* is breadth
> over independent sections. **Tier 1** (Workflow): spawn one Claude subagent
> per section/theorem to extract that unit's symbols, assumptions, micro-claims,
> and local quantified statements, each returning a structured ledger fragment.
> **Tier 2**: the same subagents via the Agent tool. **Tier 3**: walk the
> sections sequentially. This follows
> [`shared-references/fan-out-pattern.md`](../../shared-references/fan-out-pattern.md).
>
> Two hard rules:
> 1. **The shards EXTRACT, they do not ADJUDICATE.** Building the ledger
>    (inventorying obligations, typing symbols, restating with explicit
>    quantifiers) is structural extraction. Whether a proof step is *valid* —
>    whether an obligation is actually discharged — is a Type-B correctness
>    verdict reserved for the cross-model jury in Phase 1 / Phase 3 (codex or
>    manual, `medium`). A Claude shard MUST NOT mark a micro-claim "proved" or
>    "sound"; it only records the obligation and where the paper claims to
>    discharge it. See [`acceptance-gate.md`](../../shared-references/acceptance-gate.md)
>    — the loop may self-verify *that the ledger is complete*, never *that the
>    proofs are correct*.
>    - **This governs the ledger spec wording below.** Where the artifacts say
>      "WHERE each is verified", "or mark UNVERIFIED", or "where conditions are
>      proven", a shard records a **location pointer** (`file:line` the paper
>      claims discharge) — never its own judgment that the discharge is
>      mathematically valid. A shard's `UNVERIFIED` means *"the paper cites no
>      discharge location"*, NOT *"the shard checked the math and it fails"*.
>      Soundness is the jury's verdict, not the shard's.
>
> **Shard output** (extraction schema, per
> [`fan-out-pattern.md`](../../shared-references/fan-out-pattern.md)): each shard
> returns `{shard_id: "<section/theorem id>", entries: [...]}` — the typed
> ledger items (symbols, assumptions, micro-claims, canonical statements,
> limit-order facts) for that unit, each carrying its canonical id (e.g.
> `MC-17`, the symbol name) as `dedup_key`. Never prose-only; never a validity
> verdict field.
> 2. **Global artifacts are a barrier, computed on the merged ledger, not
>    per-shard.** The Dependency DAG and its cycle detection (incl. semantic
>    circularity), and cross-section symbol-type consistency, require the whole
>    paper in view. Merge all shard fragments first, then compute these on the
>    union — a per-shard DAG would miss exactly the cross-section cycles this
>    phase exists to catch.

Build the accounting artifacts as records in the shared workspace (the `PROOF_SKELETON.md` file is a generated view). When `/proofcheck` already produced a ledger, **read it instead of rebuilding a second one**; build only what is missing:

#### 1. Dependency DAG
Nodes = Definitions / Assumptions / Lemmas / Theorems. Edges = "uses". **Detect cycles** (including semantic circularity where Lemma A uses a corollary that quietly depends on A).

#### 2. Assumption Ledger
For each theorem/lemma, list every hypothesis with WHERE each is verified — i.e. the **location pointer** the paper claims discharges it (`file:line`), not a judgment that the discharge is valid; mark "UNVERIFIED" when the paper cites no discharge location (not when you believe the math fails — that is the jury's call). Track **usage-minimal assumption sets** — which assumptions were actually used vs merely stated.

#### 3. Typed Symbol Table
Each symbol must have a **type signature**:
```
κ : scalar ∈ (0,1), depends on (d, α_t, Σ, μ)
u* : vector ∈ ℝ^d, u* = C^{-1}m
B^even : matrix ∈ ℝ^{(L+1)×(L+1)}, symmetric PSD
Ψ_v : function ℝ → ℝ, analytic in (ζ,κ), parity determined by v
```
Flag any symbol whose meaning changes or whose type is inconsistent across uses.

#### 4. Canonical Quantified Statements
For each theorem/lemma, rewrite the statement with **explicit quantifiers, domains, and limit order**:
```
∀K ≥ 3, ∀π ∈ Π_K^{ms,∘} \ E_K, ∃κ_0 > 0 such that ∀κ ∈ (0, κ_0):
  h_act^{(K,π)} = Θ(κ^{α_K^act})  [uniform in π on compact subsets]
```
If you cannot restate a theorem this precisely, mark it **UNCLEAR — needs disambiguation**.

#### 5. Micro-Claim Inventory
Every nontrivial step becomes a numbered micro-claim in **sequent form**:
```
MC-17: Context: [Lemma 3.1, κ < κ_0, Z_κ has bounded moments up to order 2m+2]
       ⊢ Goal: P̂_0 is positive definite
       Rule: monomials linearly independent on support of continuous distribution
       Side-conditions: positive density near origin — claimed discharge: §B.2 (paper argues via GMM weak convergence; validity is the jury's call, not the shard's)
```
Each micro-claim has: justification rule name + required conditions + where conditions are proven (a location pointer to where the paper claims to discharge them, not a validity judgment).

#### 6. Limit-Order Map
Track every asymptotic statement's **limit order and uniformity scope**:
```
h_act = Θ(κ^α)  [as κ→0, uniform in π on compact subsets of Π_K, for fixed K]
τ_act ~ (b/a)n   [as n→∞, for fixed κ,K,π with x_K ≪ 1]
```
Flag any statement where limit order is ambiguous or uniformity is unclear.

---

<!-- PART: wiki-claim-ledger.md -->

### Phase 5.5: Research Wiki Claim Ledger (additive; only if a wiki is active)

If — and only if — a `research-wiki/` exists, persist each top-level
theorem/headline as a **claim node** so the wiki's PROVE/JUDGE ledger records what
was proven and with what honesty. This is the **birth point** for wiki claim nodes
(`claims/<slug>.md`). It is a **detect-only record, never a verdict**: it never
changes the audit's `verdict`/`reason_code`, never blocks, and is skipped entirely
when `verdict == NOT_APPLICABLE` (no theorems) or no wiki is found.

> The claim's `status` is the **PROOF axis only** (`verified` / `sound-modulo-imports`
> / `refuted` / `unproven` / `drafted` / `retracted`). Empirical experiment support is
> a **separate axis** carried by `supports` / `invalidates` *edges* from
> `/result-to-claim` — those words are NEVER written into this `status` field (the
> `research_wiki.py` validator rejects them).

Resolve the helper via the **canonical resolver** (integration-contract §2) from PowerShell, never from
a POSIX snippet. Check `NOT_APPLICABLE` first, then look for `research-wiki\` at the project root and the
helper at `.aris\tools\research_wiki.py`, `tools\research_wiki.py`, or `$env:ARIS_REPO\tools\research_wiki.py`
(in that order). If any step fails, print a one-line WARN and skip the claim ledger: the audit is already
complete and is never affected. Run the helper as `uv run python "<resolved path>" add_claim ...` (the
system `python`/`python3` is a Store stub).

For each top-level theorem/headline in `PROOF_SKELETON.md` (the main theorem + the
key lemmas the headline depends on — NOT every micro-claim), map the audit outcome
to an **honest** claim status:

| Audit outcome (`PROOF_AUDIT.json` verdict + Phase 1.5 counterexamples) | `--status` |
|---|---|
| `verdict=PASS` / `all_proofs_complete`, no flagged imports (conditional results are `WARN`, never `verified`) | `verified` |
| proof closes but rests on a flagged `[unverified-axiom]` / imported result | `sound-modulo-imports` |
| counterexample found (Phase 1.5) **or** reviewer judged the statement false | `refuted` |
| open gap (unresolved S0/S1 / UNJUSTIFIED, no counterexample) | `unproven` |

Never invent a status: a plain proof gap is `unproven` — never `refuted` (which
asserts falsity) and never `verified`/`drafted`. Then record (idempotent):

```powershell
uv run python "<resolved research_wiki.py>" add_claim research-wiki/ `
  --slug "<stable-theorem-id, e.g. thm-main-ub>" --name "<theorem headline>" `
  --status "<mapped status>" --provenance "<trace_path from PROOF_AUDIT.json>" `
  --statement "<canonical theorem statement>" `
  --scope "<what it does NOT say; any flagged imports>" `
  --evidence "<PROOF_AUDIT.json verdict + counterexample / obligation pointers>" `
  --update-on-exist
# on failure: print "WARN: add_claim failed for <slug> (audit unaffected)" and continue
```

`--update-on-exist` lets a re-audit refresh a claim's status (an `unproven` claim
becomes `verified` once the gap closes). `--provenance` is the honesty receipt (the
`trace_path`); never omit it.
