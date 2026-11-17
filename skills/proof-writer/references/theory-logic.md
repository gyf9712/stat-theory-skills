# Theory-logic when drafting a proof

Library: `stat-shared-references\theory-patterns\` (README, logic-validation-order.md, modules\*.md). Writer never self-passes; it only prepares what the audit will check.

1. Before step 5 (obligations): `theory-route --unit` is for audit workspaces; when writing standalone, scan `theory-patterns\patterns.json` triggers for the theorems you will cite and read the matching `modules\*.md` sections.
2. For every cited classical theorem choose ONE hypothesis set (variant) and write a use-point obligation per hypothesis: where in the proof it is established, with which step or verified input. Unestablished hypotheses make the obligation `BLOCKED`, never `CLOSED-CITED`.
3. Order obligations by the stage DAG (definedness -> identifiability -> use-point -> consistency/rate -> limit law -> variance/interval -> uniformity -> optimality). No asymptotic linearization before localization and remainder control; no Wald interval before limit law and variance consistency; no "minimax optimal" before same parameter space and loss.
4. Write boundaries (endpoints, zero variance, empty sets, weights 0/1), the rate/log-factor ledger and the failure-probability budget as explicit lines, not implicit.
5. Result stays `Verification: Not checked`; the audit later records route, probes and `theory_logic`.
