# Proof construction, obligation ledger, verification checks

> Merged reference file: the parts below are the former `proof-construction.md`, `obligation-ledger.md`, `verification-checks.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: proof-construction.md -->

### 6. Construct the proof, closing every obligation
Write the proof to PACKAGE_PATH (read and update it first if it exists; do not
duplicate prior content; never write into paper `.tex` files, the assumptions lock, or audit authority files). Justify
every nontrivial implication. Each obligation must terminate in exactly one typed
state — `CLOSED-LOCAL`, `CLOSED-CITED`, or `BLOCKED` — with the fields the Obligation
Ledger requires. An obligation left untyped is an incomplete proof.

**Write in Big Four register.** Before drafting the `## Proof`, follow the sections
"Mathematical Register and Readability (Big Four)", "Human proof structure" and "Concise
proofs" in `../../stat-shared-references/stat-theory-writing.md` (the one style standard for
theory, shared with paper drafting and polishing). One difference: the package keeps every
calculation, because the paper compresses it later ("a direct calculation gives" in the paper
is allowed only for a calculation the package holds). Everything else applies here too: open
with the first mathematical move, no roadmap paragraph and no closing recap, and a whitelisted
tool applied by name with its prerequisites checked, never re-proved. Proofs are dense-but-navigable paragraphs
carried by displays — not bullet lists and not generic `Step 1 / Step 2` scaffolding.
Closed obligations are an audit device, not a licence to write the proof as a list:
map each obligation to a paragraph or display in flowing prose, use one logical unit
per display, number only displays referred to later, and prefer semantic prose
transitions over staged labels (staged proofs only when genuinely long and
venue-appropriate). Two at-a-glance requirements from that section apply here: (1)
when you restate the claim (`## Claim`), lay it out so conditions and conclusion are
visible at a glance — load-bearing conditions on their own display line, the
conclusion displayed, registered assumptions by label (never restated); (2) in the
proof body, keep the reasoning logic visible — key steps on display lines and each
connective naming the logical move, so a reader skimming the displays and their
one-line justifications recovers the argument skeleton. If that reference is
unavailable (theory-only install), still avoid walls of undisplayed algebra and
bullet-list proofs.

---

<!-- PART: obligation-ledger.md -->

## The Obligation Ledger (core mechanism)

Every nontrivial obligation terminates in exactly one typed state. This is what makes
finishing cheaper than quitting without making fabrication cheap: closure is a typed
object the linter can check, and `BLOCKED` carries a full attack record.

- **`CLOSED-LOCAL`** — discharged by an explicit local derivation. Field: the step or
  equation transition that closes it.
  - **Attribution candidate (optional, only on `CLOSED-LOCAL`).** If the local derivation
    re-proves a standard or published result, which is common because uncheckable citations are
    inadmissible, add the three fields below. Do not add them for a graduate-core fact that is
    only *applied* (the whitelist in `../../stat-shared-references/proof-strategy.md`, e.g. the
    Borel–Cantelli lemma or a union bound): applying a named tool is not re-proving it. The fields:
    `attribution-candidate` (the result's name), `source-hint` (author/year, or `UNKNOWN`), and
    `relation` (`exact` | `special-case` | `variant`). Every value is recalled, because
    proof-writer cannot inspect sources. So `source-hint` never states a theorem number, and the
    field never affects closure. A borrowed proof *template* is not attribution: record it under
    Anchors and Borrowing. Paper assembly resolves each candidate in `PROOF_ARCHITECTURE.md`
    (`../../stat-shared-references/proof-architecture-register.md`), so the paper credits the
    owner instead of silently re-deriving.
  - **`reuse-id` (optional).** If the caller passed `PROOF_ARCHITECTURE.md` and this obligation
    is one of its shared-intermediate rows, copy that row's ID (e.g. `reuse-id: SI-1`). Never mint
    an ID.
- **`CLOSED-CITED`** — discharged by a load-bearing imported result. Requires an inline
  **applicability block** (only load-bearing imports get one; background and anchor
  citations do not):
  - `clause used` — the exact clause of the cited result actually consumed;
  - `assumption map` — each source assumption mapped to a local item (`A_k` / `Lm` /
    verified prerequisite / local derivation);
  - `conclusion fit` — `exact` | `stronger than needed` | `weaker-with-bridge`;
  - `bridge ref` — the `Bk` ID of the bridge derivation, required iff fit is
    `weaker-with-bridge`;
  - `source-status` — `checked-now` (source inspected this session) | `local-excerpt`
    (verified against a local excerpt) | `unverified-source` (recalled, not inspected).
    This is a **claim**, not a verification: it is recorded as `claimed_source_status` and only the
    CLI upgrades a source (quote receipt: verbatim span + locator + source hash). Crosswalk to the
    shared vocabulary: `checked-now` ~ `EXACT_STATEMENT_CHECKED`, `local-excerpt` ~
    `LOCAL_EXCERPT_ONLY`, `unverified-source` ~ `NOT_CHECKED` (`proof-audit-schema.md` section 6).
    proof-writer has no web tools, so `unverified-source` is honest and common.
- **`BLOCKED`** — could not be closed. Requires an attack record:
  - the exact statement of the obligation;
  - the best bridge attempted;
  - the concrete reason it failed;
  - one alternative reduction considered (and why it also failed or was not pursued).
  Then isolate the obligation as a named conjectural lemma.

**Provability vs verification.** `PROVABLE AS STATED` requires every obligation
`CLOSED-LOCAL` or `CLOSED-CITED` and a clean structural lint. That is a statement about closure, not about
correctness: the package header always reads `Verification: Not checked` until a Codex pass
(the repair stress test or the blind re-review) accepts it and the caller records the call. Whatever the
review concludes, a load-bearing `CLOSED-CITED` obligation with `source-status: unverified-source` caps
the package at `AUDIT_PASS_CONDITIONAL` territory (correct *if* the cited statement is as recalled);
`proofcheck` upgrades source verification and `proof-repair` retrieves sources. Any `BLOCKED` obligation
forbids `PROVABLE AS STATED`: the status is `PROVABLE AFTER WEAKENING` (if the weaker claim closes) or
`NOT CURRENTLY JUSTIFIED`.

Full provenance (version crosswalk, errata, lock-manifest, cache verification-states,
retrieval handoff) is **not** proof-writer's job — it lives in
`../../stat-shared-references/cited-results-lock-protocol.md` and is operated by
proof-repair and proofcheck. proof-writer keeps only the inline applicability block,
because "cited outside its conditions" is a correctness failure that must be caught
where the proof is written.

---

<!-- PART: verification-checks.md -->

### 7. Verify and lint
Apply the diagnostic tests from the *Trap Catalogue* in `proof-strategy.md` and
record each result in `## Verification Checks`:
localization-before-expansion, wrong norm/mode, good-event bookkeeping, rate leakage,
quantifier inflation, citation identity, imported-result applicability, negligibility
closure (see also the *Negligibility-Closure Trivial-Pass Tier*), boundary/singularity.
Then run the linter (absolute paths, `uv run python`):

```powershell
uv run python "C:\Users\yguo12\.claude\skills\stat-shared-references\scripts\proof_gap_scan.py" --proof "<PACKAGE_PATH>"
```

Resolve every `STRUCTURAL-INCOMPLETE` finding (these are mechanical and block a
`PROVABLE AS STATED` status). Review every `CANDIDATE` finding (advisory hedge-phrase
hits) and either discharge or justify it. The linter checks closure, not correctness;
a clean lint does not certify the mathematics, only that the package is closed.
The linter accepts `Verification: Not checked` together with `Writer result:`; if it reports
`STRUCTURAL-INCOMPLETE` on those two lines, the package is malformed (fix the line), there is no
deadlock to wait out and no way to resolve it by writing `Verified`.
