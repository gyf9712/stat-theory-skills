"""rate_ledger: exact rational-exponent monomial bookkeeping for rates.

Payload: {"variables": {v: {"link": {"base": w, "exp": q}}   # v is exactly w^q (so log v = q log w)
                           | {"independent": true}           # varies freely against the other variables
                           | {}},                            # dependence unknown
          "rates": {name: R}?,
          "claims": [{"id": id, "relation": "equal"|"le", "claimed": R, "derived": R}   # le: derived = O(claimed)
                   | {"id": id, "relation": "o1", "expr": R}]}                          # expr -> 0
R := {"mono": {"coef": q?, "exp": {v: q}?, "log": {v: q}?}}   # coef * prod v^exp * prod (log v)^log, coef > 0
   | {"sum": [R,..]} | {"prod": [R,..]} | {"ratio": [R, R]}  # ratio denominator must be a single monomial
   | {"pow": R, "e": q} | {"ref": name}
All variables tend to infinity. Constants are ignored when comparing (Theta-level bookkeeping).
"""
from fractions import Fraction

from ._common import (IDENT, LABEL, check, check_keys, fail, qstr, require_dict, require_enum, require_list,
                      require_str, to_q)

MAX_TERMS = 200


# term = (coef Fraction, tuple(sorted (var, exp)), tuple(sorted (var, logpow)))
def _mk(coef, exps, logs):
    e = tuple(sorted((v, x) for v, x in exps.items() if x != 0))
    l = tuple(sorted((v, x) for v, x in logs.items() if x != 0))
    return (coef, e, l)


def _tmul(a, b):
    ex, lg = dict(a[1]), dict(a[2])
    for v, x in b[1]:
        ex[v] = ex.get(v, 0) + x
    for v, x in b[2]:
        lg[v] = lg.get(v, 0) + x
    return _mk(a[0] * b[0], ex, lg)


def _tpow(a, e):
    if a[0] <= 0:
        fail("coefficient must be positive")
    if e.denominator != 1 and a[0] != 1:
        # constants are irrelevant at the Theta level; keep coefficient symbolic-free
        c = Fraction(1)
    else:
        c = a[0] ** int(e) if e.denominator == 1 else Fraction(1)
    return _mk(c, {v: x * e for v, x in a[1]}, {v: x * e for v, x in a[2]})


def _tinv(a):
    return _tpow(a, Fraction(-1))


def _sum(terms):
    if len(terms) > MAX_TERMS:
        fail("rate expression too large")
    return terms


def _build(node, rates, where, depth=0):
    if depth > 40:
        fail("%s: rate expression too deep" % where)
    require_dict(node, where)
    keys = set(node)
    if keys == {"ref"}:
        n = require_str(node["ref"], where + ".ref", IDENT)
        if n not in rates:
            fail("%s: unknown rate ref %s" % (where, n))
        return rates[n]
    if "mono" in node:
        check_keys(node, ["mono"], [], where)
        m = check_keys(node["mono"], [], ["coef", "exp", "log"], where + ".mono")
        coef = to_q(m.get("coef", 1), where + ".coef")
        if coef <= 0:
            fail("%s: coef must be positive" % where)
        ex = {require_str(k, where, IDENT): to_q(v, where) for k, v in require_dict(m.get("exp", {}), where + ".exp").items()}
        lg = {require_str(k, where, IDENT): to_q(v, where) for k, v in require_dict(m.get("log", {}), where + ".log").items()}
        return [_mk(coef, ex, lg)]
    if "sum" in node:
        check_keys(node, ["sum"], [], where)
        out = []
        for i, x in enumerate(require_list(node["sum"], where + ".sum", allow_empty=False)):
            out += _build(x, rates, "%s.sum[%d]" % (where, i), depth + 1)
        return _sum(out)
    if "prod" in node:
        check_keys(node, ["prod"], [], where)
        acc = [_mk(Fraction(1), {}, {})]
        for i, x in enumerate(require_list(node["prod"], where + ".prod", allow_empty=False)):
            f = _build(x, rates, "%s.prod[%d]" % (where, i), depth + 1)
            acc = _sum([_tmul(a, b) for a in acc for b in f])
        return acc
    if "ratio" in node:
        check_keys(node, ["ratio"], [], where)
        r = require_list(node["ratio"], where + ".ratio")
        if len(r) != 2:
            fail("%s: ratio needs [numerator, denominator]" % where)
        num, den = _build(r[0], rates, where + ".ratio[0]", depth + 1), _build(r[1], rates, where + ".ratio[1]", depth + 1)
        if len(den) != 1:
            fail("%s: ratio by a sum of terms is not supported; use a single monomial denominator" % where)
        return _sum([_tmul(a, _tinv(den[0])) for a in num])
    if "pow" in node:
        check_keys(node, ["pow", "e"], [], where)
        e = to_q(node["e"], where + ".e")
        base = _build(node["pow"], rates, where + ".pow", depth + 1)
        if len(base) == 1:
            return [_tpow(base[0], e)]
        if e.denominator == 1 and e > 0 and e <= 6:
            acc = [_mk(Fraction(1), {}, {})]
            for _ in range(int(e)):
                acc = _sum([_tmul(a, b) for a in acc for b in base])
            return acc
        fail("%s: only integer powers 1..6 of a sum are supported" % where)
    fail("%s: unknown rate node" % where)


# ----------------------------------------------------------------------------- orders
def _subst(term, variables):
    """Replace linked variables by their base (iterated), return a new term."""
    coef, ex, lg = term[0], dict(term[1]), dict(term[2])
    for _ in range(10):
        changed = False
        for v in list(ex) + [x for x in lg if x not in ex]:
            link = variables.get(v, {}).get("link")
            if link and (v in ex or v in lg):
                q, b = link["exp"], link["base"]
                if v in ex:
                    ex[b] = ex.get(b, 0) + ex.pop(v) * q
                if v in lg:
                    c = lg.pop(v)
                    lg[b] = lg.get(b, 0) + c
                    if c.denominator == 1:
                        coef = coef * q ** int(c)
                changed = True
                break
        if not changed:
            break
    return _mk(coef, ex, lg)


def _vorder(e, l):
    if e != 0:
        return 1 if e > 0 else -1
    if l != 0:
        return 1 if l > 0 else -1
    return 0


def _ratio_orders(t, variables):
    """Per-variable growth sign of term t (coefficients ignored)."""
    ex, lg = dict(t[1]), dict(t[2])
    return {v: _vorder(ex.get(v, Fraction(0)), lg.get(v, Fraction(0))) for v in set(ex) | set(lg) if _vorder(ex.get(v, Fraction(0)), lg.get(v, Fraction(0))) != 0}


def _bounded(ratio, variables):
    """Is the monomial ratio O(1)? -> (True|False|None, orders)."""
    orders = _ratio_orders(ratio, variables)
    if not orders:
        return True, orders
    if all(s <= 0 for s in orders.values()):
        return True, orders
    if len(orders) == 1 or all(s > 0 for s in orders.values()):
        return False, orders
    if all(variables[v].get("independent") for v in orders):
        return False, orders
    # some growing variable against others whose dependence is not declared
    return None, orders


def _dominated(a, b, variables):
    """a = O(b) for single terms."""
    ratio = _tmul(_subst(a, variables), _tinv(_subst(b, variables)))
    return _bounded(ratio, variables)


def _le(lhs, rhs, variables):
    """sum(lhs) = O(sum(rhs)): every lhs term dominated by some rhs term."""
    worst = (True, None)
    for a in lhs:
        res = [(_dominated(a, b, variables), b) for b in rhs]
        if any(r[0][0] is True for r in res):
            continue
        if any(r[0][0] is None for r in res):
            worst = (None, {"term": _show(a), "reason": "dependence between variables not declared"}) if worst[0] is True else worst
            continue
        b = res[0][1]
        return False, {"term": _show(a), "not_dominated_by": [_show(r[1]) for r in res], "growth_of_ratio": res[0][0][1]}
    return worst


def _show(t):
    parts = [qstr(t[0])] if t[0] != 1 else []
    for v, x in t[1]:
        parts.append("%s^%s" % (v, qstr(x)))
    for v, x in t[2]:
        parts.append("(log %s)^%s" % (v, qstr(x)))
    return "*".join(parts) or "1"


def _show_sum(ts):
    return " + ".join(_show(t) for t in ts)


def _o1(terms, variables):
    for t in terms:
        s = _subst(t, variables)
        orders = _ratio_orders(s, variables)
        if not orders:
            return False, {"term": _show(t), "reason": "term is constant order, not o(1)"}
        if all(x < 0 for x in orders.values()):
            continue
        if any(x > 0 for x in orders.values()) and not any(x < 0 for x in orders.values()):
            return False, {"term": _show(t), "reason": "term diverges"}
        if all(x <= 0 for x in orders.values()):
            continue  # some variables constant-order, the rest decaying
        if all(variables[v].get("independent") for v in orders):
            return False, {"term": _show(t), "reason": "diverges along a path where the growing variable increases and the decaying one is held fixed"}
        return None, {"term": _show(t), "reason": "mixed growth/decay between variables with undeclared dependence"}
    return True, None


def run(payload):
    check_keys(payload, ["variables", "claims"], ["rates"], "payload")
    variables = {}
    for v, spec in require_dict(payload["variables"], "variables").items():
        require_str(v, "variable name", IDENT)
        check_keys(spec, [], ["link", "independent"], "variables." + v)
        if "link" in spec:
            check_keys(spec["link"], ["base", "exp"], [], "variables.%s.link" % v)
            variables[v] = {"link": {"base": require_str(spec["link"]["base"], "link.base", IDENT), "exp": to_q(spec["link"]["exp"])}}
            if variables[v]["link"]["exp"] <= 0:
                fail("variables.%s.link.exp must be positive" % v)
        else:
            variables[v] = {"independent": bool(spec.get("independent", False))}
    for v, spec in variables.items():
        if "link" in spec and spec["link"]["base"] not in variables:
            fail("variables.%s.link: base not declared" % v)
        if "link" in spec and "link" in variables[spec["link"]["base"]] and spec["link"]["base"] == v:
            fail("link cycle")
    rates = {}
    for name, node in require_dict(payload.get("rates", {}), "rates").items():
        require_str(name, "rate name", IDENT)
        rates[name] = _build(node, rates, "rates." + name)
    checks = []
    for i, c in enumerate(require_list(payload["claims"], "claims", allow_empty=False)):
        w = "claims[%d]" % i
        require_dict(c, w)
        cid = require_str(c.get("id"), w + ".id", LABEL)
        rel = require_enum(c.get("relation"), ("equal", "le", "o1"), w + ".relation")
        if rel == "o1":
            check_keys(c, ["id", "relation", "expr"], [], w)
            terms = _build(c["expr"], rates, w + ".expr")
            ok, wit = _o1(terms, variables)
            checks.append(_res(cid, ok, "o(1) condition on %s" % _show_sum(terms), wit))
            continue
        check_keys(c, ["id", "relation", "claimed", "derived"], [], w)
        claimed, derived = _build(c["claimed"], rates, w + ".claimed"), _build(c["derived"], rates, w + ".derived")
        ok, wit = _le(derived, claimed, variables)
        desc = "derived %s vs claimed %s" % (_show_sum(derived), _show_sum(claimed))
        if ok is True and rel == "equal":
            ok2, wit2 = _le(claimed, derived, variables)
            if ok2 is False:
                checks.append(check(cid, "STRUCTURAL_MISMATCH", desc + ": claimed rate is valid but strictly looser than derived (not tight)", wit2))
                continue
            if ok2 is None:
                checks.append(check(cid, "UNRESOLVED", desc + ": tightness undecided", wit2))
                continue
        checks.append(_res(cid, ok, desc, wit))
    return {"arithmetic_mode": "EXACT_RATIONAL", "checks": checks}


def _res(cid, ok, desc, wit):
    if ok is True:
        return check(cid, "PASS", desc)
    if ok is False:
        return check(cid, "EXACT_FAILURE", desc + ": claim not implied by derivation", wit)
    return check(cid, "UNRESOLVED", desc, wit)
