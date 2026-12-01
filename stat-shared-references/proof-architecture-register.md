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
- **theory-design** initializes it from the framework's lemma scaffold.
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
| known-result | `IMPORT` | The citation replaces the local proof | Lock site with purpose `load_bearing` (full applicability gate) |
| known-result | `REPROVE_ATTRIBUTED` | Keep the local proof and credit the owner ("a version of X; proof included for completeness") | Lock site with purpose `attribution` |
| known-result | `NOT_SAME` | On inspection, not the recalled result | Reason |
| shared-intermediate | `EXTRACT` | Becomes a named lemma that every consumer cites | Location |
| shared-intermediate | `INLINE` | Stays inside one proof | Reason (e.g. one-line fact, exposition) |
| either | `PENDING` | Not yet decided | Allowed at `--stage plan` only |

## Where rows come from

- **Known results.** Each proof-writer `attribution-candidate` (proof-writer
  `references/proof-construction.md`) gives one row. Add any re-proved result that the planner
  recognises.
- **Shared intermediates.** These are planned in theory-design, or found at reconciliation when two
  packages prove the same step. A row found late lists its Sources; the packages need no rewrite.
- **Deciding.** Cite when a checked source exists and its hypotheses fit. Re-prove with attribution
  when the local proof is short or the hypotheses differ. Extract when two or more results use the
  step. Keep it inline only with a reason.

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

The parser treats a pipe as cell content in three places: when escaped as `\|`, inside a code span,
and inside `$…$` math. So statements like `$\max_j |X_j|$` parse correctly.

The checker confirms that every decision exists and matches the packages. It does not judge
whether a decision is good.

## Not in scope

The checker gives no "looks human" score and runs no structural detector. The target is credit to
prior work and modular, reusable lemmas, for their own sake.
