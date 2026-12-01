# Workflow steps 1-5: context, claim, triage, strategy, obligations

> Merged reference file: the parts below are the former `workflow-steps-1-3.md`, `strategy-selection.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: workflow-steps-1-3.md -->

## Workflow

### 1. Gather context
Determine the target by priority: (1) the package path and statement revision passed by the caller (`/proof-repair`), (2) a path the user specified, (3) a proof draft referenced in local notes or theorem files. A new package never replaces another issue's package.
Read the target if it exists, plus theorem notes and any files the user names, plus
`PROOF_ARCHITECTURE.md` in the project root if present (read-only; its shared-intermediate IDs feed `reuse-id`).
Extract the exact claim, assumptions, notation, any user sketch, and nearby lemmas
the draft depends on. If notation or assumptions are ambiguous, state the exact
interpretation you will use before proving anything.

### 2. Normalize the claim
Restate the exact claim, all assumptions separated from conclusions, and every
symbol. Identify hidden assumptions, undefined notation, scope ambiguities, and
whether the available sketch proves the full claim or only a weaker variant.

**Bind assumptions to the shared store (read-only).** If `assumptions.lock.md` exists, resolve each
assumption this theorem needs to a registry ID (`A1, A3, …`) instead of restating it; the theorem's
premises become an **invoked subset** of the registry, never a fresh local declaration. Read before
use (`../../stat-shared-references/assumptions-lock-protocol.md`): if the store already has the
assumption, invoke its ID. If it does not, or only a variant exists, **do not append a row**. Return an
`ASSUMPTION_CHANGE_REQUEST` in the package (proposed verbatim text, the obligation that needs it, why,
the natural weaker variant tried) and write the temporary premise as `PROPOSED:<issue-id>:<n>`; the
package is then at best `PROVABLE AFTER WEAKENING / EXTRA ASSUMPTION`. The caller (`/proof-repair`)
decides whether the L4 ladder conditions hold and, only then, registers the row through the registry
CLI step. A hidden assumption that survives as a premise is either requested this way or the package is
not `PROVABLE AS STATED`. Reserve `A_k` for registry assumptions only - proof-internal devices use
`E_k` (good events), `H_k` (temporary hypotheses), `B_k` (bridges), `O_k` (obligations), and are
**discharged** from registry assumptions, not assumed. Never invent `A_new1`-style names. If no lock file
exists yet, proceed with local assumptions but flag that `theory-design` should initialize one for a
multi-theorem framework. The package's claim must cite the frozen statement revision it proves; a weaker
claim or an added assumption never becomes the final claim by itself (it is a request to the caller).

Preserve the user's original statement. If a stronger internal formulation only
makes the proof easier, keep it as a labeled proof device, not a silent replacement.

### 3. Feasibility triage
Classify into exactly one STATUS. Check: does the conclusion follow from the listed
assumptions? Is any cited theorem used outside its conditions? Is the claim stronger
than the available argument supports? Is there an obvious counterexample or
quantifier failure? If not provable as stated, do not fabricate a proof and do not
silently strengthen assumptions to force one.

---

<!-- PART: strategy-selection.md -->

### 4. Locate the verification target and bottleneck
This is the senior-statistician move: work backward to the right verification target
before any forward algebra. Read `../../stat-shared-references/proof-strategy.md` —
the *Claim Families → Verification Targets* table, *Anchor Selection and Comparison*,
and the *Trap Catalogue*.

Decide and record three things under `## Verification Target and Bottleneck`:
- **Verification target** — the precise intermediate statement whose verification
  closes the claim under your chosen reduction. It must be theorem-specific: "use
  Fano" is a slogan; "construct a comparison family meeting Fano's separation and
  information conditions at scale $\delta_n$" is a target. Worked examples per claim
  family are in the *Claim Families → Verification Targets* table of the reference.
- **Bottleneck** — the first unresolved leaf, expressed as a statement: the specific
  inequality, localization claim, entropy bound, invertibility step, or citation
  prerequisite that currently lacks a verification.
- **Resolution path** — prove a new lemma, verify a cited theorem's prerequisites,
  weaken the claim, or downgrade if no path exists.

Declare the proof's relation to the literature per *Anchor Selection and Comparison*:
template adaptation (name 1-3 anchors, what is borrowed, what is new),
standard-result invocation (name the theorem, list prerequisites to verify), or
self-contained (defend via the *Implicit Machinery Disclosure* block; most claims of
self-containment are false). proof-writer has no web tools; anchor identification
draws on training and local notes. If the closest anchor is unclear, say so rather
than fabricate a citation.

### 5. Build the dependency map and raise obligations
Backward pass: from the claim, ask what would imply each subgoal until the leaves are
explicit assumptions, verified citation prerequisites, or isolated new lemmas.
Forward pass: from the leaves, verify the assumptions actually support each leaf — a
backward decomposition can produce plausible subgoals that do not hold.

Every nontrivial leaf or step becomes a numbered **obligation** `O1..Ok` in the
Obligation Ledger (see below). "Nontrivial" excludes primitive moves (Cauchy-Schwarz,
Fubini, a triangle inequality); it includes every inequality, localization, mode
conversion, invertibility, uniformity upgrade, or imported result that the proof
actually leans on. Give each obligation a canonical ID; give each isolated lemma `L1..`
and each bridge `B1..` an ID too. The linter needs these IDs to check the package.
