"""convergence_modes: exact implication table among modes of convergence, with named bridge facts.

Modes: AS, LP (needs "p" >= 1), PROB, DIST, MEAN (E X_n -> E X), TIGHT, and bootstrap modes
COND_PROB / COND_DIST (conditional on the data, in probability) and UNCOND_PROB / UNCOND_DIST (jointly over data
and resampling). Bridges: UI, CONSTANT_LIMIT, TIGHTNESS, JOINT_CONVERGENCE, BOUNDED, UNIQUE_LIMIT_POINT.
"""
from collections import deque
from fractions import Fraction

from ._common import (LABEL, check, check_keys, fail, qstr, require_dict, require_enum, require_list, require_str,
                      to_q)

MODES = ("AS", "LP", "PROB", "DIST", "MEAN", "TIGHT", "COND_PROB", "COND_DIST", "UNCOND_PROB", "UNCOND_DIST")
BRIDGES = ("UI", "CONSTANT_LIMIT", "TIGHTNESS", "JOINT_CONVERGENCE", "BOUNDED", "UNIQUE_LIMIT_POINT")

# (from, to, alternative bridge sets: any one set suffices). LP edges are handled in _next.
_EDGES = [
    ("AS", "PROB", [()]), ("PROB", "DIST", [()]), ("DIST", "TIGHT", [()]), ("PROB", "TIGHT", [()]),
    ("DIST", "PROB", [("CONSTANT_LIMIT",)]), ("TIGHT", "DIST", [("UNIQUE_LIMIT_POINT",)]),
    ("DIST", "MEAN", [("UI",)]), ("PROB", "MEAN", [("UI",), ("BOUNDED",)]),
    ("COND_PROB", "COND_DIST", [()]), ("COND_PROB", "UNCOND_PROB", [()]), ("UNCOND_PROB", "COND_PROB", [()]),
    ("COND_DIST", "UNCOND_DIST", [()]), ("COND_DIST", "COND_PROB", [("CONSTANT_LIMIT",)]),
    ("UNCOND_PROB", "UNCOND_DIST", [()]), ("UNCOND_DIST", "UNCOND_PROB", [("CONSTANT_LIMIT",)]),
]

_COUNTER = {
    ("PROB", "AS"): "typewriter sequence: indicators of shrinking dyadic intervals converge in probability to 0 but not almost surely",
    ("DIST", "PROB"): "X_n=(-1)^n Z with Z symmetric converges in distribution to Z but not in probability (no constant limit)",
    ("DIST", "MEAN"): "X_n=n w.p. 1/n else 0 converges in distribution to 0 while E X_n=1: needs uniform integrability",
    ("PROB", "MEAN"): "X_n=n w.p. 1/n else 0 converges in probability to 0 while E X_n=1: needs uniform integrability or boundedness",
    ("PROB", "LP"): "X_n=n^{1/p} w.p. 1/n else 0 converges in probability to 0 but not in L^p: needs uniform integrability of |X_n-X|^p",
    ("DIST", "LP"): "convergence in distribution neither couples X_n to X nor controls moments",
    ("TIGHT", "DIST"): "X_n=(-1)^n is tight but has two limit points",
    ("UNCOND_DIST", "COND_DIST"): "unconditional (joint) weak convergence does not imply conditional consistency: the conditional law may stay random",
    ("UNCOND_DIST", "COND_PROB"): "unconditional weak convergence says nothing about the conditional law given the data",
    ("COND_DIST", "AS"): "conditional-in-probability statements carry no almost-sure content",
    ("MEAN", "DIST"): "convergence of means does not identify the law",
    ("MEAN", "PROB"): "convergence of means does not control X_n-X",
    ("LP", "AS"): "L^p convergence does not give almost-sure convergence (typewriter sequence)",
}


def _state(d, where):
    if isinstance(d, tuple):
        return d
    if isinstance(d, str):
        if d.startswith("LP:"):
            d = {"mode": "LP", "p": d[3:]}
        else:
            d = {"mode": d}
    check_keys(d, ["mode"], ["p"], where)
    m = require_enum(d["mode"], MODES, where + ".mode")
    p = None
    if m == "LP":
        if "p" not in d:
            fail("%s: LP needs p" % where)
        p = to_q(d["p"], where + ".p")
        if p < 1:
            fail("%s: p must be >= 1" % where)
    elif "p" in d:
        fail("%s: p only allowed with LP" % where)
    return (m, p)


def _next(cur, dst, allowed):
    m, p = cur
    out = []
    if m == "LP":
        out += [("PROB", None), ("MEAN", None)]
        if dst[0] == "LP" and dst[1] <= p:
            out.append(dst)
        return out
    for a, b, alts in _EDGES:
        if a == m and any(set(alt) <= allowed for alt in alts):
            out.append((b, None))
    if m == "PROB" and dst[0] == "LP" and ("UI" in allowed or "BOUNDED" in allowed):
        out.append(dst)
    return out


def _reach(src, dst, allowed):
    if src == dst:
        return True
    seen = {src}
    dq = deque([src])
    while dq:
        cur = dq.popleft()
        for nxt in _next(cur, dst, allowed):
            if nxt == dst:
                return True
            if nxt not in seen:
                seen.add(nxt)
                dq.append(nxt)
    return False


def implies(have, need, bridges=()):
    """have/need: 'AS', 'LP:2', {'mode':..} ... Returns (ok, missing_bridges, reason)."""
    h, n = _state(have, "have"), _state(need, "need")
    allowed = set(bridges)
    if _reach(h, n, allowed):
        return True, [], ""
    if _reach(h, n, set(BRIDGES)):
        for b in BRIDGES:
            if b not in allowed and _reach(h, n, allowed | {b}):
                return False, [b], "needs bridge fact %s; without it: %s" % (
                    b, _COUNTER.get((h[0], n[0]), "the implication fails in general"))
        return False, ["several"], "implication needs several bridge facts"
    return False, [], _COUNTER.get((h[0], n[0]), "no implication from %s to %s in the table" % (h[0], n[0]))


def _lab(s):
    return s[0] + ("(p=%s)" % qstr(s[1]) if s[1] is not None else "")


def _bridges(lst, where):
    return {require_enum(b, BRIDGES, where + ".bridges[]") for b in require_list(lst, where + ".bridges")}


_STRONG = {"AS", "LP", "PROB", "COND_PROB", "UNCOND_PROB"}
_WEAK = {"DIST", "COND_DIST", "UNCOND_DIST"}


def run(payload):
    check_keys(payload, ["steps"], [], "payload")
    checks = []
    for i, st in enumerate(require_list(payload["steps"], "steps", allow_empty=False)):
        where = "steps[%d]" % i
        require_dict(st, where)
        kind = st.get("kind", "implication")
        sid = require_str(st.get("id"), where + ".id", LABEL)
        if kind == "implication":
            check_keys(st, ["id", "have", "need"], ["kind", "bridges", "note"], where)
            br = _bridges(st.get("bridges", []), where)
            h, n = _state(st["have"], where + ".have"), _state(st["need"], where + ".need")
            ok, missing, reason = implies(h, n, br)
            if ok:
                checks.append(check(sid, "PASS", "%s implies %s" % (_lab(h), _lab(n))))
            else:
                checks.append(check(sid, "EXACT_FAILURE",
                                    "%s does not imply %s with the declared bridges" % (_lab(h), _lab(n)),
                                    {"have": _lab(h), "need": _lab(n), "missing_bridges": missing, "reason": reason}))
        elif kind == "combine":
            check_keys(st, ["id", "kind", "have_a", "have_b", "need"], ["bridges", "note"], where)
            br = _bridges(st.get("bridges", []), where)
            a, b = _state(st["have_a"], where + ".have_a"), _state(st["have_b"], where + ".have_b")
            need = _state(st["need"], where + ".need")
            if a[0] in _STRONG and b[0] in _STRONG:
                ok, why = True, ""
            elif need[0] in _WEAK and "JOINT_CONVERGENCE" in br:
                ok, why = True, ""
            elif need[0] in _WEAK and "CONSTANT_LIMIT" in br and (a[0] in _STRONG or b[0] in _STRONG):
                ok, why = True, ""
            else:
                ok, why = False, ("marginal convergence of both components does not give convergence of the pair: "
                                  "needs JOINT_CONVERGENCE, or one component converging in probability to a constant")
            checks.append(check(sid, "PASS" if ok else "EXACT_FAILURE",
                                "combination " + ("justified" if ok else "not justified"),
                                None if ok else {"have_a": _lab(a), "have_b": _lab(b), "need": _lab(need), "reason": why}))
        else:
            fail("%s: unknown kind" % where)
    return {"arithmetic_mode": "STRUCTURAL", "checks": checks}
