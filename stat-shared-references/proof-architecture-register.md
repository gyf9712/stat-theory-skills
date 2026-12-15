# Proof Architecture Register (`PROOF_ARCHITECTURE.md`)

Decides, before drafting, how a paper's proofs are put together: which known results the paper
cites, which it re-proves with credit to their owner, and which steps shared by several results
become named lemmas. The checker is `scripts/proof_architecture_check.py`.

**Why.** Our correctness rules make re-deriving cheaper than citing. A citation that has not been
checked is inadmissible (`proof-strategy.md`), and proof-writer has no web tools. That is right for
a proof package. Copied into a paper unchanged, it gives a long proof that credits no one, with
every intermediate step inline: the structure arXiv 2611.08412 measured in AI-written papers. That
study's papers went through outline → write → audit-and-revise and kept the structure, so audit
loops do not fix it. It has to be decided at plan time and checked before drafting.

## Location and owners

- File: `PROOF_ARCHITECTURE.md` in the project root, next to `FRAMEWORK_DESIGN.md`.
- **theory-design** initializes it from the framework's lemma scaffold. It also fills Main
  Results and the follow-through decisions: T7 in a theory paper, the guarantees in a methodology
  paper.
- **stat-theory-polish** checks the polished manuscript against the Main Results labels and the
  `INCLUDE` Locations (`theory_polish_check.py --register`).
- **proof-writer** reads it if the caller passes it. It copies a shared-intermediate ID into
  `reuse-id` and never mints an ID.
- **stat-paper-plan** reconciles it against all proof packages (`--stage plan`).
- **stat-paper-write** gates drafting on it (`--stage draft`).

## Table

| ID | Kind | Statement | Sources | Consumers | Disposition | Reason | Lock site | Location |
|---|---|---|---|---|---|---|---|---|
| KR-1 | known-result | Bernstein inequality for β-mixing sequences | PROOF_PACKAGE_thm2_20261201.md#O1 | Thm 2 | REPROVE_ATTRIBUTED | | supp:bernstein | Supplement S.2 |
| SI-1 | shared-intermediate | uniform deviation bound on the good event | PROOF_PACKAGE_thm2_20261201.md#O2, audit/07_repairs/I-03/proof_package.md#O1 | Thm 2, Thm 3 | EXTRACT | | | Supplement Lemma S.4 |

- **ID**: `KR-<n>` for a known result, `SI-<n>` for a shared intermediate. IDs are minted only here.
- **Sources**: one or more `<package path relative to this file>#O<k>`. These entries define the
  row. Each package obligation belongs to at most one row.
- **Disposition** values are atomic. Free text goes in **Reason**.

| Kind | Disposition | Meaning | Needs |
|---|---|---|---|
| known-result | `IMPORT` | The citation replaces the local re-derivation only. Every verification that its hypotheses hold in the paper's setting, and every step from its conclusion to the consequence used, stays at the use point or by reference | Lock site with purpose `standard_tool` (a whitelisted tool in canonical form, `proof-strategy.md`) or `load_bearing` (full applicability gate) |
| known-result | `REPROVE_ATTRIBUTED` | Keep the local proof and credit the owner at the first use ("a version of X; proof included for completeness"), so the proof still opens with its first move | Lock site with purpose `attribution` |
| known-result | `NOT_SAME` | On inspection, not the recalled result | Reason |
| shared-intermediate | `EXTRACT` | Becomes a named lemma that every consumer cites | Location |
| shared-intermediate | `INLINE` | Stays inside one proof | Reason (e.g. one-line fact, exposition) |
| either | `PENDING` | Not yet decided | Allowed at `--stage plan` only |

## Result follow-through (the consequence pass)

Human papers carry side results that AI-written papers lack: corollaries, recovery of known results,
boundary cases, and explicit links to prior work. Each one is a decision made per main result.
Which results count as main is never inferred from the TeX; list them explicitly.

| ID | Main result | Planned role | TeX label |
|---|---|---|---|
| MR-1 | uniform deviation rate | headline theorem | thm:main |

| Result | Kind | Claim | Disposition | Reason | Location |
|---|---|---|---|---|---|
| MR-1 | corollary | expectation bound $E\|\hat\theta-\theta\| \lesssim n^{-1/2}$ | INCLUDE | | cor:rate |
| MR-1 | recovers-known | Hoeffding's rate when $p=1$ | INCLUDE | | rem:hoeffding |
| MR-1 | boundary-case | | NONE | no natural degenerate regime | |
| MR-1 | prior-work-link | | NONE | the introduction's rate table already compares | |

- Each main result gets exactly one row for each **Kind**: `corollary`, `recovers-known`,
  `boundary-case` and `prior-work-link`.
- **Disposition** is `INCLUDE` (needs a Claim, and a Location by draft time), `NONE` (needs a
  Reason) or `PENDING` (allowed at plan time only).
- Use a TeX label as the Location (`cor:rate`). `theory_polish_check.py --register` then checks
  that the label exists in the manuscript.
- The default is `NONE`, with a reason. Choose `INCLUDE` only for a main-text remark of one to
  three sentences, or for a corollary that the main line uses. A follow-through result never goes
  into the supplement, because side branches there blur the main line.

## Where rows come from

- **Known results.** Each proof-writer `attribution-candidate` (proof-writer
  `references/proof-construction.md`) gives one row. Add any re-proved result that the planner
  recognises.
- **Shared intermediates.** These are planned in theory-design, or found at reconciliation when two
  packages prove the same step. A row found late lists its Sources; the packages need no rewrite.
- **Deciding.** Prefer the shorter paper.
  - Cite (`IMPORT`) when a checked source exists and its hypotheses fit. A standard tool in its
    canonical form is always cited, never re-proved. Citing removes the tool's proof, not the
    check that the paper's setting meets its hypotheses.
  - Re-prove with attribution only when the paper needs a variant the source cannot supply.
  - Extract a step when it saves repetition or isolates the new idea. A one-line shared fact stays
    `INLINE`.

## Commands

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proof_architecture_check.py" --register PROOF_ARCHITECTURE.md --stage plan
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proof_architecture_check.py" --register PROOF_ARCHITECTURE.md --stage draft --lock papers/<project>/cited_results.lock.md
```

Packages are discovered recursively under the register's directory: any `proof_package*.md`, in
any letter case. Pass `--packages-root` if they live elsewhere.

**FAIL** in both stages:
- a malformed register:
  - zero register tables, or more than one;
  - a bad or duplicate ID;
  - a `KR-`/`SI-` prefix that does not match the Kind;
  - a Disposition outside its Kind;
  - a missing Reason or Lock site;
- a Sources entry that disagrees with the packages;
- an attribution-candidate owned by a non-`known-result` row;
- a `reuse-id` that names no shared-intermediate row, or whose row's Sources omit that obligation;
- with `--lock`, a Lock site missing from the lock file or carrying the wrong purpose.

**FAIL at `--stage draft` (INFO at `--stage plan`):**
- `PENDING` rows;
- rows without Sources;
- a missing Location;
- an attribution-candidate that no row resolves;
- malformed attribution metadata.

**Follow-through tables:**
- FAIL in both stages:
  - a bad or duplicate `MR-` ID;
  - an unknown Result;
  - a Kind or Disposition outside its list;
  - a duplicate (result, kind) pair;
  - `NONE` without a Reason;
  - `INCLUDE` without a Claim.
- FAIL at draft only:
  - no Main Results table;
  - a missing (result, kind) decision;
  - `PENDING`;
  - `INCLUDE` without a Location;
  - a main result without a TeX label.

The parser treats a pipe as cell content in three places: when escaped as `\|`, inside a code span,
and inside `$…$` math. So statements like `$\max_j |X_j|$` parse correctly.

The checker confirms that every decision exists and matches the packages. It does not judge
whether a decision is good.

## Not in scope

The checker gives no "looks human" score and runs no structural detector. The target is credit to
prior work and modular, reusable lemmas, for their own sake.
