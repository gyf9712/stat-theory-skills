"""quantifier_diff: compare structured binder/scope signatures of what is PROVIDED against what is NEEDED.

Payload: {"provided": Sig, "needed": Sig, "domain_inclusions": [[bigger, smaller], ...]?}
Sig: {"binders": [{"quantifier": "forall"|"exists", "var": id, "domain": id}, ...]   # list order = scope order
      "uniform_over": [var, ...]?, "limit_order": [var, ...]?, "dimension": "fixed"|"growing"?,
      "dimension_rate": str?, "convergence_mode": "AS"|"LP:2"|"PROB"|"DIST"|...?}
For a cited theorem's conclusion: provided = theorem conclusion, needed = what the use point demands.
For a theorem's hypotheses: provided = what the use point verifies, needed = what the theorem requires.
For statement vs proof: provided = what the proof establishes, needed = what the statement claims.
"""
from . import convergence_modes as cm
from ._common import IDENT, check, check_keys, fail, require_enum, require_list, require_str

_SIG_OPT = ["binders", "uniform_over", "limit_order", "dimension", "dimension_rate", "convergence_mode", "label"]


def _sig(sig, where):
    check_keys(sig, [], _SIG_OPT, where)
    binders = []
    seen = set()
    for i, b in enumerate(require_list(sig.get("binders", []), where + ".binders")):
        w = "%s.binders[%d]" % (where, i)
        check_keys(b, ["quantifier", "var"], ["domain"], w)
        q = require_enum(b["quantifier"], ("forall", "exists"), w + ".quantifier")
        v = require_str(b["var"], w + ".var", IDENT)
        if v in seen:
            fail("%s: duplicate binder %s" % (w, v))
        seen.add(v)
        binders.append((q, v, b.get("domain")))
    out = {"binders": binders}
    for k in ("uniform_over", "limit_order"):
        if k in sig:
            out[k] = [require_str(x, "%s.%s[]" % (where, k), IDENT) for x in require_list(sig[k], where + "." + k)]
    if "dimension" in sig:
        out["dimension"] = require_enum(sig["dimension"], ("fixed", "growing"), where + ".dimension")
    if "dimension_rate" in sig:
        out["dimension_rate"] = require_str(sig["dimension_rate"], where + ".dimension_rate")
    if "convergence_mode" in sig:
        out["convergence_mode"] = sig["convergence_mode"]
        cm._state(sig["convergence_mode"], where + ".convergence_mode")
    return out


def run(payload):
    check_keys(payload, ["provided", "needed"], ["domain_inclusions"], "payload")
    prov, need = _sig(payload["provided"], "provided"), _sig(payload["needed"], "needed")
    incl = set()
    for j, pair in enumerate(require_list(payload.get("domain_inclusions", []), "domain_inclusions")):
        if not isinstance(pair, list) or len(pair) != 2:
            fail("domain_inclusions[%d]: expected [bigger, smaller]" % j)
        incl.add((str(pair[0]), str(pair[1])))
    checks = []
    pb = {v: (q, d, i) for i, (q, v, d) in enumerate(prov["binders"])}
    nb = {v: (q, d, i) for i, (q, v, d) in enumerate(need["binders"])}

    # binder-by-binder quantifier / domain comparison
    for v in sorted(nb):
        nq, nd, _ = nb[v]
        if v not in pb:
            checks.append(check("binder:" + v, "STRUCTURAL_MISMATCH",
                                "needed binder %s is not bound in the provided signature" % v, {"var": v}))
            continue
        pq, pd, _ = pb[v]
        if nq == "forall" and pq == "exists":
            checks.append(check("quantifier:" + v, "EXACT_FAILURE",
                                "forall needed for %s but only exists provided" % v,
                                {"var": v, "provided": "exists", "needed": "forall", "kind": "forall_to_exists"}))
        else:
            checks.append(check("quantifier:" + v, "PASS", "quantifier on %s compatible" % v))
        if nd is not None and pd is not None and nd != pd:
            big, small = (nd, pd) if (nq == "exists" and pq == "exists") else (pd, nd)
            if (big, small) in incl:
                checks.append(check("domain:" + v, "PASS", "domain inclusion declared"))
            else:
                checks.append(check("domain:" + v, "STRUCTURAL_MISMATCH",
                                    "domain of %s differs (%s vs %s) with no declared inclusion" % (v, pd, nd),
                                    {"var": v, "provided_domain": pd, "needed_domain": nd}))
    # order of scope: a pair of common binders in a different relative order matters only if quantifiers differ
    common = [v for v in nb if v in pb]
    swapped = []
    for i, u in enumerate(common):
        for v in common[i + 1:]:
            if (pb[u][2] < pb[v][2]) != (nb[u][2] < nb[v][2]) and pb[u][0] != pb[v][0]:
                swapped.append([u, v])
    if swapped:
        checks.append(check("order", "EXACT_FAILURE", "quantifier order differs for %s" % swapped,
                            {"swapped_pairs": swapped, "kind": "order_swap"}))
    elif len(common) > 1:
        checks.append(check("order", "PASS", "scope order compatible"))
    # uniformity
    nu = need.get("uniform_over")
    if nu is not None:
        pu = set(prov.get("uniform_over", []))
        miss = sorted(set(nu) - pu)
        if miss:
            checks.append(check("uniformity", "EXACT_FAILURE", "needed uniformity over %s but provided is pointwise there" % miss,
                                {"missing_uniform_over": miss, "kind": "pointwise_vs_uniform"}))
        else:
            checks.append(check("uniformity", "PASS", "uniformity covered"))
    # dimension
    if "dimension" in need:
        if "dimension" not in prov:
            checks.append(check("dimension", "STRUCTURAL_MISMATCH", "provided signature does not declare dimension regime"))
        elif need["dimension"] == "growing" and prov["dimension"] == "fixed":
            checks.append(check("dimension", "EXACT_FAILURE", "growing dimension needed but only fixed dimension provided",
                                {"provided": "fixed", "needed": "growing", "kind": "fixed_vs_growing_dimension"}))
        elif (need["dimension"] == "growing" and prov["dimension"] == "growing"
              and "dimension_rate" in need and prov.get("dimension_rate") != need["dimension_rate"]):
            checks.append(check("dimension", "UNRESOLVED", "growth rates of dimension differ textually; not compared here",
                                {"provided_rate": prov.get("dimension_rate"), "needed_rate": need["dimension_rate"]}))
        else:
            checks.append(check("dimension", "PASS", "dimension regime compatible"))
    # order of limits
    if "limit_order" in need and len(need["limit_order"]) > 1:
        if "limit_order" not in prov:
            checks.append(check("limit_order", "STRUCTURAL_MISMATCH", "provided signature does not declare limit order"))
        elif prov["limit_order"] != need["limit_order"]:
            checks.append(check("limit_order", "EXACT_FAILURE", "order of limits differs",
                                {"provided": prov["limit_order"], "needed": need["limit_order"], "kind": "limit_order_swap"}))
        else:
            checks.append(check("limit_order", "PASS", "same order of limits"))
    # convergence mode
    if "convergence_mode" in need:
        if "convergence_mode" not in prov:
            checks.append(check("convergence_mode", "STRUCTURAL_MISMATCH", "provided signature does not declare convergence mode"))
        else:
            ok, missing, reason = cm.implies(prov["convergence_mode"], need["convergence_mode"], ())
            if ok:
                checks.append(check("convergence_mode", "PASS", "provided mode implies needed mode"))
            else:
                checks.append(check("convergence_mode", "EXACT_FAILURE", "convergence mode mismatch",
                                    {"provided": str(prov["convergence_mode"]), "needed": str(need["convergence_mode"]),
                                     "missing_bridges": missing, "reason": reason, "kind": "mode_mismatch"}))
    return {"arithmetic_mode": "STRUCTURAL", "checks": checks}
