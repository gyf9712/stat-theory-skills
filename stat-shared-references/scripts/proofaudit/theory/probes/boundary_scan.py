"""boundary_scan: is every expression defined (and, if requested, positive / non-zero) on its declared domain?

Payload: {"domains": {var: {"lo": q|null, "hi": q|null, "lo_open": bool?, "hi_open": bool?}},   # null = infinite
          "constraints": [{"lhs": E, "rel": ">="|">"|"<="|"<"|"=", "rhs": E}]?,                  # only restrict witnesses
          "expressions": [{"name": id, "expr": E, "require": "defined"|"positive"|"nonneg"|"nonzero"}
                          | {"name": id, "text_only": "free text"}]}
E := {"const": q} | {"var": id} | {"op": add|mul|sub|div|neg|inv|log|sqrt|abs|pow, "args": [E,...], "exp": int?}
Sound interval arithmetic proves PASS. A violation is EXACT_FAILURE only when an exact rational point of the
declared domain realises it (witness); an interval alarm without a witness is UNRESOLVED; text-only is CANDIDATE.
"""
import itertools
from fractions import Fraction
from math import isqrt

from ._common import (IDENT, check, check_keys, fail, qstr, require_dict, require_enum, require_list, require_str,
                      to_q)

OPS = {"add": (2, None), "mul": (2, None), "sub": (2, 2), "div": (2, 2), "neg": (1, 1), "inv": (1, 1),
       "log": (1, 1), "sqrt": (1, 1), "abs": (1, 1), "pow": (1, 1)}
INF, NINF = "+inf", "-inf"


class Undefined(Exception):
    pass


# ----------------------------------------------------------------------------- AST validation
def validate(node, where, vars_, consts):
    require_dict(node, where)
    if "const" in node:
        check_keys(node, ["const"], [], where)
        consts.add(to_q(node["const"], where))
    elif "var" in node:
        check_keys(node, ["var"], [], where)
        v = require_str(node["var"], where + ".var", IDENT)
        if v not in vars_:
            fail("%s: undeclared variable %s" % (where, v))
    else:
        check_keys(node, ["op", "args"], ["exp"], where)
        op = require_enum(node["op"], tuple(OPS), where + ".op")
        args = require_list(node["args"], where + ".args")
        lo, hi = OPS[op]
        if len(args) < lo or (hi is not None and len(args) > hi):
            fail("%s: wrong arity for %s" % (where, op))
        if (op == "pow") != ("exp" in node):
            fail("%s: exp is required exactly for pow" % where)
        if op == "pow":
            e = node["exp"]
            if isinstance(e, bool) or not isinstance(e, int):
                fail("%s: pow exponent must be an integer (use sqrt for 1/2)" % where)
            if abs(e) > 64:
                fail("%s: exponent too large" % where)
        for i, a in enumerate(args):
            validate(a, "%s.args[%d]" % (where, i), vars_, consts)


# ----------------------------------------------------------------------------- interval arithmetic
# interval = (lo, loc, hi, hic); lo/hi: Fraction | NINF | INF ; closedness only meaningful for finite ends
def _key(e):
    return (-1, 0) if e == NINF else (1, 0) if e == INF else (0, e)


def _sgn(e):
    if e == NINF:
        return -1
    if e == INF:
        return 1
    return (e > 0) - (e < 0)


def _neg_end(e):
    return INF if e == NINF else NINF if e == INF else -e


def _contains0(iv):
    lo, loc, hi, hic = iv
    return (_key(lo) < (0, 0) or (lo == 0 and loc)) and (_key(hi) > (0, 0) or (hi == 0 and hic))


def _positive(iv):
    lo, loc, _, _ = iv
    return lo not in (NINF,) and (_key(lo) > (0, 0) or (lo == 0 and not loc))


def _nonneg(iv):
    return iv[0] != NINF and _key(iv[0]) >= (0, 0)


def _add(a, b):
    def end(x, y):
        if x in (INF, NINF):
            return x
        if y in (INF, NINF):
            return y
        return x + y
    return (end(a[0], b[0]), a[1] and b[1], end(a[2], b[2]), a[3] and b[3])


def _neg(a):
    return (_neg_end(a[2]), a[3], _neg_end(a[0]), a[1])


def _mulend(x, y):
    if x == 0 or y == 0:
        return Fraction(0)
    if x in (INF, NINF) or y in (INF, NINF):
        return INF if _sgn(x) * _sgn(y) > 0 else NINF
    return x * y


def _mul(a, b):
    corners = []
    for x, xc in ((a[0], a[1]), (a[2], a[3])):
        for y, yc in ((b[0], b[1]), (b[2], b[3])):
            v = _mulend(x, y)
            if v in (INF, NINF):
                c = False
            elif x == 0 and y in (INF, NINF):
                c = xc
            elif y == 0 and x in (INF, NINF):
                c = yc
            else:
                c = xc and yc
            corners.append((v, c))
    lo = min(corners, key=lambda t: _key(t[0]))[0]
    hi = max(corners, key=lambda t: _key(t[0]))[0]
    loc = any(c for v, c in corners if v == lo and v not in (INF, NINF))
    hic = any(c for v, c in corners if v == hi and v not in (INF, NINF))
    return (lo, loc, hi, hic)


def _inv(a):
    """Interval for 1/x on an interval that does not contain 0."""
    if _positive(a):
        lo = Fraction(0) if a[2] == INF else 1 / a[2]
        hi = INF if a[0] == 0 else 1 / a[0]
        return (lo, a[3] if a[2] != INF else False, hi, a[1] if a[0] != 0 else False)
    n = _inv(_neg(a))
    return _neg(n)


def _abs(a):
    if _nonneg(a):
        return a
    if _key(a[2]) <= (0, 0):
        return _neg(a)
    m = _neg(a)
    top = a if _key(a[2]) >= _key(m[2]) else m
    return (Fraction(0), True, top[2], top[3])


def _pwend(e, n):
    if e in (INF, NINF):
        return INF if (e == INF or n % 2 == 0) else NINF
    return e ** n


def _pow(a, n):
    if n == 0:
        return (Fraction(1), True, Fraction(1), True)
    if n < 0:
        return _inv(_pow(a, -n))  # caller has checked 0 not in a
    if n % 2 == 1:
        return (_pwend(a[0], n), a[1], _pwend(a[2], n), a[3])
    b = _abs(a)
    return (_pwend(b[0], n), b[1], _pwend(b[2], n), b[3])


def _sqrt_end(e, up):
    if e == INF:
        return INF
    scaled = e * 10 ** 12
    num = scaled.numerator // scaled.denominator
    s = isqrt(num)
    if scaled.denominator == 1 and s * s == num:
        return Fraction(s, 10 ** 6)
    return Fraction(s + (1 if up else 0), 10 ** 6)


def _log(a):
    lo, loc, hi, hic = a
    one = Fraction(1)
    if lo != NINF and _key(lo) >= _key(one):
        return (Fraction(0), lo == one and loc, INF, False)
    if hi != INF and _key(hi) <= _key(one):
        return (NINF, False, Fraction(0), hi == one and hic)
    return (NINF, False, INF, False)


def analyze(node, dom, issues, path="expr"):
    """Return interval enclosing the values; append possible-undefinedness reasons to issues."""
    if "const" in node:
        c = to_q(node["const"])
        return (c, True, c, True)
    if "var" in node:
        return dom[node["var"]]
    op, args = node["op"], node["args"]
    iv = [analyze(a, dom, issues, "%s.%s[%d]" % (path, op, i)) for i, a in enumerate(args)]
    if op == "add":
        r = iv[0]
        for x in iv[1:]:
            r = _add(r, x)
        return r
    if op == "sub":
        return _add(iv[0], _neg(iv[1]))
    if op == "mul":
        r = iv[0]
        for x in iv[1:]:
            r = _mul(r, x)
        return r
    if op == "neg":
        return _neg(iv[0])
    if op == "abs":
        return _abs(iv[0])
    if op in ("inv", "div"):
        d = iv[0] if op == "inv" else iv[1]
        if _contains0(d):
            issues.append("%s: denominator range may contain 0" % path)
            d = (NINF, False, INF, False)
            inv = d
        else:
            inv = _inv(d)
        return inv if op == "inv" else _mul(iv[0], inv)
    if op == "pow":
        n = node["exp"]
        if n < 0 and _contains0(iv[0]):
            issues.append("%s: negative power of a range that may contain 0" % path)
            return (NINF, False, INF, False)
        return _pow(iv[0], n)
    if op == "log":
        if not _positive(iv[0]):
            issues.append("%s: log argument may be <= 0" % path)
        return _log(iv[0])
    if op == "sqrt":
        if not _nonneg(iv[0]):
            issues.append("%s: sqrt argument may be < 0" % path)
        src = iv[0]
        if _key(src[0]) <= (0, 0):
            lo, loc = Fraction(0), (src[0] != 0 or src[1])
        else:
            lo = _sqrt_end(src[0], False)
            loc = lo != 0
        hi = INF if src[2] == INF else (Fraction(0) if _key(src[2]) < (0, 0) else _sqrt_end(src[2], True))
        return (lo, loc, hi, hi != INF)
    fail("internal: unhandled op")


# ----------------------------------------------------------------------------- exact point evaluation
Q, NZ, UNK = "q", "nz", "unk"


def _vsign(v):
    if v[0] == Q:
        return (v[1] > 0) - (v[1] < 0)
    if v[0] == NZ:
        return v[1]
    return None


def _vmul(a, b):
    if a == (Q, 0) or b == (Q, 0):
        return (Q, Fraction(0))
    if a[0] == Q and b[0] == Q:
        return (Q, a[1] * b[1])
    sa, sb = _vsign(a), _vsign(b)
    if sa is not None and sb is not None:
        return (NZ, sa * sb)
    return (UNK,)


def _vadd(a, b):
    if a[0] == Q and b[0] == Q:
        return (Q, a[1] + b[1])
    if a == (Q, 0):
        return b
    if b == (Q, 0):
        return a
    sa, sb = _vsign(a), _vsign(b)
    if sa is not None and sa == sb:
        return (NZ, sa)
    return (UNK,)


def _vneg(a):
    return (Q, -a[1]) if a[0] == Q else (NZ, -a[1]) if a[0] == NZ else a


def evaluate(node, pt, path="expr"):
    if "const" in node:
        return (Q, to_q(node["const"]))
    if "var" in node:
        return (Q, pt[node["var"]])
    op = node["op"]
    a = [evaluate(x, pt, "%s.%s[%d]" % (path, op, i)) for i, x in enumerate(node["args"])]
    if op == "add":
        r = a[0]
        for x in a[1:]:
            r = _vadd(r, x)
        return r
    if op == "sub":
        return _vadd(a[0], _vneg(a[1]))
    if op == "mul":
        r = a[0]
        for x in a[1:]:
            r = _vmul(r, x)
        return r
    if op == "neg":
        return _vneg(a[0])
    if op in ("inv", "div", "pow"):
        if op == "pow":
            n = node["exp"]
            base = a[0]
            if n == 0:
                return (Q, Fraction(1))
            if n < 0:
                dv = _vpow(base, -n)
            else:
                return _vpow(base, n)
        else:
            dv = a[0] if op == "inv" else a[1]
        if dv == (Q, 0):
            raise Undefined("%s: division by zero" % path)
        inv = (Q, 1 / dv[1]) if dv[0] == Q else dv if dv[0] == NZ else (UNK,)
        if op == "div":
            return _vmul(a[0], inv)
        return inv
    if op == "abs":
        s = _vsign(a[0])
        if a[0][0] == Q:
            return (Q, abs(a[0][1]))
        return (NZ, 1) if s is not None else (UNK,)
    if op == "log":
        v = a[0]
        if v[0] == Q:
            if v[1] <= 0:
                raise Undefined("%s: log of non-positive value" % path)
            return (Q, Fraction(0)) if v[1] == 1 else (NZ, 1 if v[1] > 1 else -1)
        if v[0] == NZ and v[1] < 0:
            raise Undefined("%s: log of negative value" % path)
        return (UNK,)
    if op == "sqrt":
        v = a[0]
        if v[0] == Q:
            if v[1] < 0:
                raise Undefined("%s: sqrt of negative value" % path)
            n, d = v[1].numerator, v[1].denominator
            if isqrt(n) ** 2 == n and isqrt(d) ** 2 == d:
                return (Q, Fraction(isqrt(n), isqrt(d)))
            return (NZ, 1)
        if v[0] == NZ:
            if v[1] < 0:
                raise Undefined("%s: sqrt of negative value" % path)
            return (NZ, 1)
        return (UNK,)
    fail("internal: unhandled op")


def _vpow(v, n):
    if v[0] == Q:
        return (Q, v[1] ** n)
    s = _vsign(v)
    if s is None:
        return (UNK,)
    return (NZ, s ** n if n % 2 else 1)


def _violates(val, require):
    s = _vsign(val)
    if require == "positive":
        return s is not None and s <= 0
    if require == "nonneg":
        return s is not None and s < 0
    if require == "nonzero":
        return val == (Q, 0)
    return False


# ----------------------------------------------------------------------------- candidate points
def _candidates(d, consts):
    lo, loc, hi, hic = d
    pts = set()
    flo, fhi = lo != NINF, hi != INF
    if flo and loc:
        pts.add(lo)
    if fhi and hic:
        pts.add(hi)
    if flo and fhi:
        w = hi - lo
        pts.update({lo + w / 2, lo + w / 4, hi - w / 4, lo + w / 100, hi - w / 100})
    elif flo:
        pts.update({lo + 1, lo + 2, lo + Fraction(1, 100)})
    elif fhi:
        pts.update({hi - 1, hi - 2, hi - Fraction(1, 100)})
    else:
        pts.update({Fraction(0), Fraction(1), Fraction(-1), Fraction(2)})
    for c in consts | {Fraction(0)}:
        pts.add(c)
    ok = []
    for p in pts:
        above = (not flo) or p > lo or (p == lo and loc)
        below = (not fhi) or p < hi or (p == hi and hic)
        if above and below:
            ok.append(p)
    return sorted(ok)[:14]


def _dom(spec, name):
    check_keys(spec, [], ["lo", "hi", "lo_open", "hi_open"], "domains." + name)
    lo = NINF if spec.get("lo") is None else to_q(spec["lo"], name + ".lo")
    hi = INF if spec.get("hi") is None else to_q(spec["hi"], name + ".hi")
    lo_open = spec.get("lo_open", False)
    hi_open = spec.get("hi_open", False)
    if not isinstance(lo_open, bool) or not isinstance(hi_open, bool):
        fail("domains.%s: lo_open/hi_open must be boolean" % name)
    if lo != NINF and hi != INF and (lo > hi or (lo == hi and (lo_open or hi_open))):
        fail("domains.%s: empty domain" % name)
    return (lo, lo != NINF and not lo_open, hi, hi != INF and not hi_open)


def _fmt_pt(pt):
    return {k: qstr(v) for k, v in sorted(pt.items())}


def run(payload):
    check_keys(payload, ["domains", "expressions"], ["constraints"], "payload")
    doms_raw = require_dict(payload["domains"], "domains")
    doms = {}
    for name, spec in doms_raw.items():
        require_str(name, "domains key", IDENT)
        doms[name] = _dom(spec, name)
    consts = set()
    cons = []
    for i, c in enumerate(require_list(payload.get("constraints", []), "constraints")):
        w = "constraints[%d]" % i
        check_keys(c, ["lhs", "rel", "rhs"], [], w)
        require_enum(c["rel"], (">=", ">", "<=", "<", "="), w + ".rel")
        validate(c["lhs"], w + ".lhs", doms, consts)
        validate(c["rhs"], w + ".rhs", doms, consts)
        cons.append(c)
    checks = []
    text_only = False
    names = sorted(doms)
    for i, e in enumerate(require_list(payload["expressions"], "expressions", allow_empty=False)):
        w = "expressions[%d]" % i
        require_dict(e, w)
        name = require_str(e.get("name"), w + ".name", IDENT)
        if "text_only" in e:
            check_keys(e, ["name", "text_only"], [], w)
            require_str(e["text_only"], w + ".text_only")
            text_only = True
            checks.append(check(name, "CANDIDATE", "text-only expression; no structured AST to analyse"))
            continue
        check_keys(e, ["name", "expr"], ["require"], w)
        require = require_enum(e.get("require", "defined"), ("defined", "positive", "nonneg", "nonzero"), w + ".require")
        cs = set()
        validate(e["expr"], w + ".expr", doms, cs)
        issues = []
        iv = analyze(e["expr"], doms, issues)
        if require == "positive" and not _positive(iv):
            issues.append("value may be <= 0")
        elif require == "nonneg" and not _nonneg(iv):
            issues.append("value may be < 0")
        elif require == "nonzero" and _contains0(iv):
            issues.append("value may be 0")
        if not issues:
            checks.append(check(name, "PASS", "defined%s on the whole declared domain (interval proof)" %
                                ("" if require == "defined" else " and " + require)))
            continue
        used = [v for v in names if _uses(e["expr"], v)]
        grids = [_candidates(doms[v], consts | cs) for v in used]
        found = None
        tried = 0
        for combo in itertools.product(*grids):
            tried += 1
            if tried > 20000:
                break
            pt = dict(zip(used, combo))
            full = {v: pt.get(v, _any_point(doms[v])) for v in names}
            if not _satisfies(cons, full):
                continue
            try:
                val = evaluate(e["expr"], full)
            except Undefined as ex:
                found = (pt, str(ex))
                break
            if _violates(val, require):
                found = (pt, "value violates requirement '%s'" % require)
                break
        if found:
            checks.append(check(name, "EXACT_FAILURE", found[1],
                                {"point": _fmt_pt(found[0]), "expression": name, "possible_causes": issues}))
        else:
            checks.append(check(name, "UNRESOLVED", "interval arithmetic cannot exclude: %s; no exact witness found" % issues[0],
                                {"alarms": issues}))
    return {"arithmetic_mode": "SYMBOLIC" if text_only and all(c["status"] == "CANDIDATE" for c in checks) else "EXACT_RATIONAL",
            "checks": checks}


def _uses(node, v):
    if "var" in node:
        return node["var"] == v
    if "const" in node:
        return False
    return any(_uses(a, v) for a in node["args"])


def _any_point(d):
    c = _candidates(d, set())
    return c[0] if c else Fraction(0)


def _satisfies(cons, full):
    for c in cons:
        try:
            l, r = evaluate(c["lhs"], full), evaluate(c["rhs"], full)
        except Undefined:
            return False
        if l[0] != Q or r[0] != Q:
            return False
        a, b = l[1], r[1]
        ok = {">=": a >= b, ">": a > b, "<=": a <= b, "<": a < b, "=": a == b}[c["rel"]]
        if not ok:
            return False
    return True
