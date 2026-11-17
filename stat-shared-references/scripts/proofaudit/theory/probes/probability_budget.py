"""probability_budget: exact rational bookkeeping of failure-probability terms; no independence is ever inferred.

Payload: {"claimed_level": q,                      # the failure probability the theorem/step is claimed to be below
          "claimed_total": q?,                     # the total the argument states (must dominate the recomputed total)
          "events": [{"id": id, "prob": q, "per": "event"|"block"|"coordinate"|"fold"|"test"|"time",
                      "needed_count": int, "count_used": int}]?,
          "tests": {"m": int, "per_test_alpha": q, "correction": "none"|"bonferroni"|"holm"|"sidak",
                    "claim_scope": "per_test"|"family_wise", "level": q, "independence_ref": id?}?}
Union bound: total = sum prob * needed_count; the argument must have used count_used >= needed_count, and the
recomputed total must be <= claimed_level (and <= claimed_total if that is given and <= claimed_level).
Family-wise scope with an uncorrected per-test alpha is bounded by m*alpha only (union bound); the sidak
correction assumes independence and is UNRESOLVED unless independence_ref is cited (then still flagged assumed).
"""
from fractions import Fraction

from ._common import (LABEL, check, check_keys, fail, qstr, require_enum, require_int, require_list, require_str,
                      to_q)

PER = ("event", "block", "coordinate", "fold", "test", "time")


def run(payload):
    check_keys(payload, ["claimed_level"], ["claimed_total", "events", "tests"], "payload")
    level = to_q(payload["claimed_level"], "claimed_level")
    if not (0 <= level <= 1):
        fail("claimed_level must be in [0,1]")
    checks = []
    if "events" in payload:
        total_needed = Fraction(0)
        total_used = Fraction(0)
        undercount = []
        for i, e in enumerate(require_list(payload["events"], "events", allow_empty=False)):
            w = "events[%d]" % i
            check_keys(e, ["id", "prob", "per", "needed_count", "count_used"], [], w)
            eid = require_str(e["id"], w + ".id", LABEL)
            p = to_q(e["prob"], w + ".prob")
            if not (0 <= p <= 1):
                fail(w + ".prob must be in [0,1]")
            require_enum(e["per"], PER, w + ".per")
            need = require_int(e["needed_count"], w + ".needed_count", 1)
            used = require_int(e["count_used"], w + ".count_used", 0)
            total_needed += p * need
            total_used += p * used
            if used < need:
                undercount.append({"event": eid, "per": e["per"], "needed_count": need, "count_used": used})
        if undercount:
            checks.append(check("multiplicity", "EXACT_FAILURE",
                                "union bound uses fewer copies of a per-%s term than the argument has" % undercount[0]["per"],
                                {"undercounted": undercount, "stated_total": qstr(total_used),
                                 "recomputed_total": qstr(total_needed)}))
        else:
            checks.append(check("multiplicity", "PASS", "every per-unit term is multiplied by its number of units"))
        if total_needed <= level:
            checks.append(check("level", "PASS", "recomputed total %s <= claimed level %s" % (qstr(total_needed), qstr(level))))
        else:
            checks.append(check("level", "EXACT_FAILURE",
                                "recomputed total %s exceeds claimed level %s" % (qstr(total_needed), qstr(level)),
                                {"recomputed_total": qstr(total_needed), "claimed_level": qstr(level)}))
        if "claimed_total" in payload:
            ct = to_q(payload["claimed_total"], "claimed_total")
            if ct < total_needed:
                checks.append(check("claimed_total", "EXACT_FAILURE",
                                    "stated total %s is smaller than recomputed %s" % (qstr(ct), qstr(total_needed)),
                                    {"stated_total": qstr(ct), "recomputed_total": qstr(total_needed)}))
            else:
                checks.append(check("claimed_total", "PASS", "stated total dominates recomputed total"))
    if "tests" in payload:
        t = payload["tests"]
        check_keys(t, ["m", "per_test_alpha", "correction", "claim_scope", "level"], ["independence_ref"], "tests")
        m = require_int(t["m"], "tests.m", 1)
        a = to_q(t["per_test_alpha"], "tests.per_test_alpha")
        corr = require_enum(t["correction"], ("none", "bonferroni", "holm", "sidak"), "tests.correction")
        scope = require_enum(t["claim_scope"], ("per_test", "family_wise"), "tests.claim_scope")
        lv = to_q(t["level"], "tests.level")
        if scope == "per_test":
            ok = a <= lv
            checks.append(check("test_scope", "PASS" if ok else "EXACT_FAILURE",
                                "per-test alpha %s vs level %s" % (qstr(a), qstr(lv)),
                                None if ok else {"per_test_alpha": qstr(a), "level": qstr(lv)}))
        elif corr == "sidak":
            if "independence_ref" not in t:
                checks.append(check("test_scope", "UNRESOLVED",
                                    "sidak family-wise bound requires independence; none is cited or inferred"))
            else:
                fw = 1 - (1 - a) ** m
                ok = fw <= lv
                checks.append(check("test_scope", "PASS" if ok else "EXACT_FAILURE",
                                    "sidak family-wise %s vs level %s (independence assumed via %s, not verified)"
                                    % (qstr(fw), qstr(lv), t["independence_ref"]),
                                    None if ok else {"family_wise": qstr(fw), "level": qstr(lv)}))
        else:
            fw = min(Fraction(1), m * a)
            ok = fw <= lv
            checks.append(check("test_scope", "PASS" if ok else "EXACT_FAILURE",
                                "family-wise union bound m*alpha = %s vs level %s" % (qstr(fw), qstr(lv)),
                                None if ok else {"family_wise_bound": qstr(fw), "level": qstr(lv), "m": m,
                                                 "per_test_alpha": qstr(a), "correction": corr,
                                                 "kind": "per_test_as_family_wise"}))
    if not checks:
        fail("payload needs events and/or tests")
    return {"arithmetic_mode": "EXACT_RATIONAL", "checks": checks}
