"""usepoint_matrix: hypothesis-by-hypothesis accounting for one application of a registered theorem.

Payload: {"theorem_id": id, "step_id": id,
          "hypothesis_sets": {set_id: [hypothesis_id, ...]},     # declared alternatives (all_of within a set)
          "chosen_set": set_id,
          "records": [{"hypothesis_id": id, "status": ESTABLISHED|VIOLATED|UNSTATED|UNRESOLVED|NOT_APPLICABLE,
                       "support_refs": [id, ...]}]}
Checks: chosen set declared; each hypothesis of the chosen set has exactly one record (missing => EXACT_FAILURE
relative to the submitted record); ESTABLISHED and NOT_APPLICABLE need support_refs; VIOLATED => EXACT_FAILURE
for this use step only (the theorem itself may still be true); UNSTATED => STRUCTURAL_MISMATCH;
UNRESOLVED => UNRESOLVED. Faithful encoding of the hypotheses is NOT verified (binding_status says so).
"""
from ._common import LABEL, check, check_keys, fail, require_dict, require_enum, require_list, require_str

STATUSES = ("ESTABLISHED", "VIOLATED", "UNSTATED", "UNRESOLVED", "NOT_APPLICABLE")


def run(payload):
    check_keys(payload, ["theorem_id", "step_id", "hypothesis_sets", "chosen_set", "records"], [], "payload")
    require_str(payload["theorem_id"], "theorem_id", LABEL)
    require_str(payload["step_id"], "step_id", LABEL)
    sets = {}
    for sid, hs in require_dict(payload["hypothesis_sets"], "hypothesis_sets").items():
        require_str(sid, "set id", LABEL)
        sets[sid] = [require_str(h, "hypothesis id", LABEL)
                     for h in require_list(hs, "hypothesis_sets." + sid, allow_empty=False)]
        if len(set(sets[sid])) != len(sets[sid]):
            fail("duplicate hypothesis in set " + sid)
    if not sets:
        fail("hypothesis_sets must be non-empty")
    chosen = require_str(payload["chosen_set"], "chosen_set", LABEL)
    recs = {}
    dup = []
    for i, r in enumerate(require_list(payload["records"], "records")):
        w = "records[%d]" % i
        check_keys(r, ["hypothesis_id", "status"], ["support_refs"], w)
        hid = require_str(r["hypothesis_id"], w + ".hypothesis_id", LABEL)
        st = require_enum(r["status"], STATUSES, w + ".status")
        refs = [require_str(x, w + ".support_refs[]", LABEL)
                for x in require_list(r.get("support_refs", []), w + ".support_refs")]
        if hid in recs:
            dup.append(hid)
        recs[hid] = (st, refs)
    checks = []
    if chosen not in sets:
        checks.append(check("chosen_set", "STRUCTURAL_MISMATCH",
                            "chosen set %s is not one of the declared alternatives" % chosen,
                            {"chosen_set": chosen, "declared": sorted(sets)}))
        return {"arithmetic_mode": "STRUCTURAL", "checks": checks}
    checks.append(check("chosen_set", "PASS", "chosen set is a declared alternative"))
    if dup:
        checks.append(check("duplicates", "STRUCTURAL_MISMATCH", "hypotheses recorded more than once",
                            {"hypotheses": sorted(set(dup))}))
    members = sets[chosen]
    foreign = sorted(h for h in recs if h not in members)
    if foreign:
        checks.append(check("foreign", "STRUCTURAL_MISMATCH", "records for hypotheses outside the chosen set",
                            {"hypotheses": foreign}))
    for h in members:
        if h not in recs:
            checks.append(check("hyp:" + h, "EXACT_FAILURE",
                                "hypothesis %s of the chosen set has no record at this use point" % h,
                                {"hypothesis_id": h, "kind": "unaccounted",
                                 "note": "relative to the submitted record only"}))
            continue
        st, refs = recs[h]
        if st == "ESTABLISHED":
            if refs:
                checks.append(check("hyp:" + h, "PASS", "established with support"))
            else:
                checks.append(check("hyp:" + h, "STRUCTURAL_MISMATCH", "ESTABLISHED without support_refs",
                                    {"hypothesis_id": h}))
        elif st == "NOT_APPLICABLE":
            if refs:
                checks.append(check("hyp:" + h, "PASS", "declared not applicable with justification"))
            else:
                checks.append(check("hyp:" + h, "STRUCTURAL_MISMATCH", "NOT_APPLICABLE without justification refs",
                                    {"hypothesis_id": h}))
        elif st == "VIOLATED":
            checks.append(check("hyp:" + h, "EXACT_FAILURE",
                                "hypothesis %s is violated at this use step (the theorem itself may still be true)" % h,
                                {"hypothesis_id": h, "kind": "violated", "support_refs": refs}))
        elif st == "UNSTATED":
            checks.append(check("hyp:" + h, "STRUCTURAL_MISMATCH",
                                "hypothesis %s is not stated/verified at this use point" % h, {"hypothesis_id": h}))
        else:
            checks.append(check("hyp:" + h, "UNRESOLVED", "hypothesis %s unresolved" % h, {"hypothesis_id": h}))
    return {"arithmetic_mode": "STRUCTURAL", "checks": checks}
