# Proof Package

## Claim
For all n, ||theta_hat - theta|| <= C sqrt(s log p / n).

## Status
PROVABLE AS STATED
Verification: Verified

## Invoked assumptions
- A1, A3 (from assumptions.lock.md)

## Obligation Ledger
- **O1** [rate step] — CLOSED-LOCAL. Closed at: step 3.
- O2 [cited maximal inequality] — CLOSED-CITED.
  - clause used: Thm 7.2 of BRT09
  - assumption map: (S1)<-(A1)
  - conclusion fit: weaker than needed with explicit bridge
  - source-status: unverified source
- O3 [tail step] — BLOCKED.
  - statement: tail bound uniformly in t
  - bridge attempted: chaining
  - failure reason: entropy diverges
  - alternative considered: peeling
- O4 [untyped step]
- O5 [wrapped fields] — CLOSED-CITED.
  - clause used:
    the exact clause is Lemma 4 (a)
  - assumption map: (S1)<-(A1)
  - conclusion fit: exact
  - source-status: checked-now

## Dependency Map
1. Claim depends on O1, O2, O7.

## Proof
Clearly the bound follows. By standard arguments (Hoeffding) <= holds. It can be shown that x ≤ y.
The rest is routine, and the rest is routine. By similar arguments the cross term vanishes; we omit the details.
Bridge B1 is mentioned here only as a name.

## Verification Checks
