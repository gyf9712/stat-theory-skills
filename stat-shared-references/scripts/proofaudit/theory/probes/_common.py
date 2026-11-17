"""Shared helpers for theory probes: strict payload validation and exact rational parsing.

Nothing here evaluates payload content: payloads are inert JSON that is walked by hand-written interpreters.
"""
import re
from fractions import Fraction

from ...errors import UsageError

IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}$")
MAX_NODES = 5000
MAX_DEPTH = 60


class ProbeInputError(UsageError):
    """The submitted payload is malformed (unknown field, wrong type, unsupported construct)."""


def fail(msg):
    raise ProbeInputError(msg)


def require_dict(obj, where):
    if not isinstance(obj, dict):
        fail("%s: expected object" % where)
    return obj


def check_keys(obj, required, optional, where):
    require_dict(obj, where)
    keys = set(obj)
    missing = sorted(set(required) - keys)
    unknown = sorted(keys - set(required) - set(optional))
    if missing:
        fail("%s: missing field(s) %s" % (where, missing))
    if unknown:
        fail("%s: unknown field(s) %s" % (where, unknown))
    return obj


def require_list(obj, where, allow_empty=True):
    if not isinstance(obj, list):
        fail("%s: expected array" % where)
    if not obj and not allow_empty:
        fail("%s: must be non-empty" % where)
    return obj


def require_str(obj, where, pattern=None):
    if not isinstance(obj, str) or not obj:
        fail("%s: expected non-empty string" % where)
    if pattern is not None and not pattern.match(obj):
        fail("%s: invalid identifier %r" % (where, obj[:40]))
    return obj


def require_enum(obj, allowed, where):
    if obj not in allowed:
        fail("%s: expected one of %s" % (where, sorted(allowed)))
    return obj


def require_int(obj, where, minimum=None):
    if isinstance(obj, bool) or not isinstance(obj, int):
        fail("%s: expected integer" % where)
    if minimum is not None and obj < minimum:
        fail("%s: must be >= %d" % (where, minimum))
    return obj


_DEC = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def to_q(x, where="value"):
    """Exact rational from int, 'a/b' string or decimal string. A float is accepted via its repr (the runner
    has already downgraded the receipt to FLOAT_CANDIDATE); bool is rejected."""
    if isinstance(x, bool):
        fail("%s: boolean is not a number" % where)
    if isinstance(x, int):
        return Fraction(x)
    if isinstance(x, float):
        return Fraction(repr(x))
    if isinstance(x, str):
        s = x.strip()
        if "/" in s:
            a, _, b = s.partition("/")
            try:
                num, den = int(a), int(b)
            except ValueError:
                fail("%s: bad rational %r" % (where, x[:40]))
            if den == 0:
                fail("%s: zero denominator" % where)
            return Fraction(num, den)
        if _DEC.match(s):
            return Fraction(s)
    fail("%s: not an exact rational: %r" % (where, x if not isinstance(x, str) else x[:40]))


def qstr(q):
    q = Fraction(q)
    return str(q.numerator) if q.denominator == 1 else "%d/%d" % (q.numerator, q.denominator)


def count_nodes(obj, depth=0):
    if depth > MAX_DEPTH:
        fail("payload nesting too deep")
    n = 1
    if isinstance(obj, dict):
        for v in obj.values():
            n += count_nodes(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            n += count_nodes(v, depth + 1)
    if n > MAX_NODES:
        fail("payload too large")
    return n


def has_float(obj):
    if isinstance(obj, float):
        return True
    if isinstance(obj, dict):
        return any(has_float(v) for v in obj.values())
    if isinstance(obj, list):
        return any(has_float(v) for v in obj)
    return False


def check(check_id, status, detail, witness=None):
    c = {"check_id": check_id, "status": status, "detail": detail}
    if witness is not None:
        c["witness"] = witness
    return c
