"""Path containment helpers: resolved relative_to checks, link/junction rejection, protected-output guard."""
import os
from pathlib import Path

from .errors import GateError, UsageError
from .registry import AUTHORITY_NAMES

REPARSE_POINT = 0x400


def is_link_or_junction(p):
    try:
        if os.path.islink(p):
            return True
        st = os.lstat(p)
        return bool(getattr(st, "st_file_attributes", 0) & REPARSE_POINT)
    except OSError:
        return False


def _lexical_link_walk(base, p):
    """If p lies lexically under base, reject any symlink/junction component between them."""
    try:
        rel = Path(os.path.abspath(p)).relative_to(Path(os.path.abspath(base)))
    except ValueError:
        return None
    cur = Path(os.path.abspath(base))
    for part in rel.parts:
        cur = cur / part
        if is_link_or_junction(cur):
            return str(cur)
    return None


def contained(base, p, what="path"):
    """Return the resolved path of p when it lies inside base (resolved relative_to, no link/junction
    component). Raises GateError otherwise. A str.startswith prefix test is never used (inbox_evil)."""
    base_r = Path(base).resolve()
    p = Path(p)
    if not p.is_absolute():
        raise UsageError("%s must be an absolute path: %s" % (what, p))
    try:
        rel = p.resolve().relative_to(base_r)
    except ValueError:
        raise GateError("%s is outside %s: %s" % (what, base_r, p))
    link = _lexical_link_walk(base, p)
    if link:
        raise GateError("%s passes through a symlink/junction (%s): %s" % (what, link, p))
    cur = base_r
    for part in rel.parts:
        cur = cur / part
        if is_link_or_junction(cur):
            raise GateError("%s passes through a symlink/junction (%s): %s" % (what, cur, p))
    return base_r / rel


def inbox_file(ws, path):
    """Resolve a file that must live under <workspace>/audit/inbox/ (the only LLM-writable zone)."""
    inbox = ws.p("inbox")
    if is_link_or_junction(inbox):
        raise GateError("audit/inbox is a symlink/junction; refusing")
    if not ws.is_inside(inbox):
        raise GateError("audit/inbox resolves outside the workspace; refusing")
    return contained(inbox, path, "inbox input")


def workspace_file(ws, path, what="path"):
    if is_link_or_junction(ws.root):
        pass  # the workspace root itself is user-chosen; only components below it are checked
    return contained(ws.root, path, what)


def protected_files(ws):
    """Resolved paths of files an output option must never overwrite."""
    prot = set()
    for name in AUTHORITY_NAMES + ["lock", "report_candidate", "report_claims", "frozen_manifest", "run"]:
        prot.add(str(ws.p(name).resolve()).lower())
    for d in ("reviews_dir", "statements_dir", "snapshots_dir", "index_dir"):
        prot.add(str(ws.p(d).resolve()).lower() + os.sep)
    prot.add(str((ws.root / "audit" / "05_adversarial").resolve()).lower() + os.sep)
    prot.add(str((ws.root / "audit" / "04_local_checks").resolve()).lower() + os.sep)
    m = ws.read_json("frozen_manifest")
    for f in (m or {}).get("source_files", []):
        prot.add(str(ws.abs_of(f["path"]).resolve()).lower())
    run = ws.read_json("run") or {}
    for key in ("main", "supplement"):
        if run.get(key):
            prot.add(str(ws.abs_of(run[key]).resolve()).lower())
    return prot


def is_protected(ws, out):
    t = str(Path(out).resolve()).lower()
    for pr in protected_files(ws):
        if pr.endswith(os.sep):
            if t.startswith(pr):
                return True
        elif t == pr:
            return True
    return False


def confine_diff_output(ws, out):
    """diff --json-out: must be a new/own .json file under <workspace>/audit/ outside state/inbox."""
    out = Path(out)
    if not out.is_absolute():
        raise UsageError("--json-out must be absolute")
    audit = ws.p("audit_root")
    res = contained(audit, out, "--json-out")
    for forbidden in (ws.p("state_dir"), ws.p("inbox")):
        try:
            res.relative_to(forbidden.resolve())
            raise GateError("--json-out may not write into %s" % forbidden.relative_to(ws.root).as_posix())
        except ValueError:
            pass
    if res.suffix != ".json":
        raise GateError("--json-out must be a .json file")
    if is_protected(ws, res):
        raise GateError("--json-out would overwrite a source/authority/lock/review file: %s" % res)
    if res.exists() and is_link_or_junction(res):
        raise GateError("--json-out is a symlink/junction")
    return res


def confine_export_output(ws, out):
    """export --output: only <workspace>/PROOF_AUDIT.json."""
    target = ws.p("paper_audit_export")
    if out is None:
        out = target
    out = Path(out)
    if not out.is_absolute():
        raise UsageError("--output must be absolute")
    if out.parent.resolve() != target.parent.resolve() or out.name.lower() != target.name.lower():
        raise GateError("export --output may only be %s" % target.as_posix())
    if target.exists() and is_link_or_junction(target):
        raise GateError("PROOF_AUDIT.json is a symlink/junction; refusing")
    return target
