# Required file structure (package template)

> Merged reference file: the parts below are the former `package-template.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: package-template.md -->

## Required File Structure

Proof comes before any audit. The package ends with `Verification Checks` (if
provable) or `Blockage Record` (if not) — there is no `Open Risks` catch-all, because
a residual risk is a `BLOCKED` obligation, not a footnote.

```md
# Proof Package

## Claim
[exact statement]

## Status
PROVABLE AS STATED / PROVABLE AFTER WEAKENING / NOT CURRENTLY JUSTIFIED
Writer result: DRAFTED_COMPLETE / BLOCKED
Verification: Not checked   (raised only by the caller from a reviewer receipt; the writer never writes "Verified")
Statement revision proved: [frozen statement id/revision, or "user-supplied claim"]

## Invoked assumptions
- A1, A3, A7 (from assumptions.lock.md) — invoked subset, not restated here. The lock file is read-only.
- (If no lock file exists: list local assumptions and flag that theory-design should initialize one.)

## Assumption Change Requests   (only if a new assumption is needed)
- kind: ASSUMPTION_CHANGE_REQUEST; proposed_text: ...; needed_for_obligation: O3; reason: ...; natural weaker variant tried: ...  (premise written as `PROPOSED:<issue-id>:<n>` until the caller registers it)

## Notation
- ...

## Verification Target and Bottleneck
- Verification target: if [precise intermediate statement] holds, the claim follows by [named argument].
- Bottleneck: the first unresolved leaf is [specific statement].
- Resolution path: [new lemma / verify cited prerequisites / weaken claim].

## Anchors and Borrowing
- Relation to literature: [template adaptation / standard-result invocation / self-contained]
- Anchor 1: [reference], [theorem no.]. Borrowed: [...]. New: [...].
- If self-contained: fill the Implicit Machinery Disclosure (schema in proof-strategy.md).

## Proof Strategy
[chosen approach; follows from the verification target above]

## Dependency Map
1. Main claim depends on the verification target.
2. Verification target depends on O1, O2, ...
[Built backward from the claim, then forward-verified.]

## Obligation Ledger
- O1 [short label] — CLOSED-LOCAL. Closed at: step 3, eq. (4).
  - attribution-candidate: Bernstein inequality for β-mixing sequences   (only if O1 re-proves a known result)
  - source-hint: Merlevède, Peligrad and Rio (2009)   (author/year or UNKNOWN; no theorem number)
  - relation: variant   (exact | special-case | variant)
  - reuse-id: SI-1   (only if the caller's PROOF_ARCHITECTURE.md lists this step; copied, never minted)
- O2 [short label] — CLOSED-CITED.
  - clause used: ...
  - assumption map: (S1)←(A2); (S2)←L1
  - conclusion fit: weaker-with-bridge
  - bridge ref: B1
  - source-status: unverified-source
- O3 [short label] — BLOCKED.
  - statement: ...
  - bridge attempted: ...
  - failure reason: ...
  - alternative considered: ...
  - isolated as: Conjecture C1.

## Proof
1. ...
2. ...
[Bridge B1: ...]
Therefore the claim follows. ∎

## Corrections or Missing Assumptions
- [only if the claim was weakened or an assumption added]

## Verification Checks   (provable outputs only)
- One pass / NA line per Trap Catalogue item (the nine listed under Verify and lint above). Any fail is fixed, or the status is downgraded. A fail may not survive here.

## Blockage Record   (non-provable outputs only — replaces everything below Proof)
- Blocked obligation(s): O_k
- Exact blocker: missing lemma / invalid implication / hidden assumption / counterexample direction
- What would be needed to finish: [extra assumption, lemma, or derivation]
- Weaker claim that IS provable (if any), with its own complete proof above.
```
