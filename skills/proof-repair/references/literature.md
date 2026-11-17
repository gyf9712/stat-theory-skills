# Literature search for repair support

> Merged reference file: the parts below are the former `literature.md` concatenated verbatim (part banners and this note are the only added lines). Links re-based to `../../stat-shared-references` as before.

---

<!-- PART: literature.md -->

## 4. Literature Search for Repair Support

For each candidate repair that needs literature support, run a targeted multi-source
search. A repair is only as credible as its references.

Full procedure — cache-consult, query formulation, the three parallel venue-aware
searches, the credibility-weighted ranking table, tier-proportional verification, cache
write-back, lock-manifest append, and the no-good-reference fallback:
`../../stat-shared-references/repair-literature-protocol.md`. Venue tier lists are rule data
in `stat-shared-references\scripts\venue_tiers.py` (under `SKILLS_DIR`).

Hard gates for this step:

- **Cache before web.** Consult `~/.claude/literature_cache/` before invoking any web
  tool; write every new fetch back to the inbox.
- **Tier every result** (T1 gold / T2 strong / T3 supplementary / T4 reject) before
  recommending it. Prefer the higher tier; always cite the published version over a
  preprint.
- **Verify proportional to tier.** T1: our assumptions satisfy their prerequisites and
  their conclusion is what we need. T2: plus errata check and one T1 cross-reference.
  T3: plus read the cited proof itself. An unverified citation cannot support a repair.
- **T4 is never citable.** If nothing at T1/T2 supports the repair, take the fallback
  (new lemma, authoritative textbook, or self-prove and mark "self-proved — review
  recommended") and record the reduced confidence in the repair plan.
- **Quotes are receipts, not summaries.** The "exact theorem statement" of a load-bearing source is a
  verbatim span with locator and source hash. `quote-record` (which would make the CLI re-find it in the
  source) is not yet implemented, so today a quote is a lead, not a receipt, and the cited input stays
  below `INDEPENDENTLY_CHECKED`. Sub-agent paraphrases are leads, not evidence. A textbook cited without a located theorem is
  `unverified-locator` and caps the repair at `CONDITIONAL`.
- **New `.bib` entries must resolve**: DOI/Crossref/arXiv resolution (offline format and cache checks by
  default, `--online` as explicit opt-in) and a `/citation-audit` pass before the entry is admitted.
- **Cache bootstrap**: if `~/.claude/literature_cache/` is missing, bootstrap it (protocol section A)
  before relying on cache-first; with a load-bearing citation and no cache the step is `BLOCKED`, not
  "checked from memory".

---
