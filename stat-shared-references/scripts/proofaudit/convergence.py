"""Post-repair convergence (proofcheck --post-repair, step P6) inside the CLI.

A convergence review is bound to a diff authority object (diff-record). Its reviewer reads the diff record, a
closure matrix rendered by the CLI from the open issues (no executor states, dispositions or reviews), the current
files in scope and, optionally, pre-repair copies of those files whose normalized hash matches the baseline
snapshot. `convergence-verdict` then derives CONVERGED / NOT CONVERGED mechanically and writes
audit/08_post_repair/CONVERGENCE_VERDICT.json (+ .md view).
"""
from pathlib import Path

from .codec import canonical_sha256, read_source, sha256_bytes
from .errors import GateError, UsageError
from .registry import ENUMS
from .state import TRACE_BOUND, blocking_calls

ENTRY_VERDICTS = ["CLOSED", "NO_DEFECT", "STILL_OPEN", "UNCLEAR"]
OPEN_STATES = ("CANDIDATE", "SUSPECT", "CONFIRMED", "FIXED_PENDING_REAUDIT")
TERMINAL_STATES = ("CLOSED", "DISMISSED", "WAIVED")
HI = ("S0", "S1")


def current_diff(ws, diff_id):
    """The diff authority object, required to target the active freeze."""
    from .findings import _authority_diff
    diff = _authority_diff(ws, diff_id)
    m = ws.read_json("frozen_manifest")
    if not m or diff["to_source_set_sha256"] != m["source_set_sha256"]:
        raise GateError("stale diff %s: it does not target the current frozen source set; run diff-record again"
                        % diff_id)
    return diff, m


def changed_sources(diff, manifest):
    frozen = {f["path"] for f in manifest["source_files"]}
    return sorted(p for p in diff.get("sources_changed", []) if p in frozen)


def pre_repair_hashes(ws, diff):
    """normalized sha256 -> path, for the changed sources as they were in the baseline snapshot."""
    snap = ws.read_json("snapshot_manifest", snapshot_id=diff["from_snapshot_id"]) or {}
    src = snap.get("sources") or {}
    return {h: p for p, h in src.items() if p in set(diff.get("sources_changed", []))}


def is_pre_repair_copy(ws, diff, path):
    try:
        _, info = read_source(Path(path))
    except Exception:  # noqa: BLE001 - unreadable file is simply not a copy
        return None
    return pre_repair_hashes(ws, diff).get(info["normalized_sha256"])


def scope_files(ws, diff, manifest, extra_paths):
    """Frozen sources named in --paths form the scope; without any, the scope is every changed source."""
    frozen = {str(ws.abs_of(f["path"]).resolve()): f["path"] for f in manifest["source_files"]}
    named = sorted({frozen[str(Path(p).resolve())] for p in (extra_paths or []) if str(Path(p).resolve()) in frozen})
    return named or changed_sources(diff, manifest)


def context_files(ws, manifest, context_paths, scope):
    """--context-paths: frozen sources the reviewer reads to check the scope (the statements its proofs cite, the
    method a remark refers to). They are not scope: no closure-matrix entry is drawn from them and they do not count
    as covered by the review."""
    frozen = {str(ws.abs_of(f["path"]).resolve()): f["path"] for f in manifest["source_files"]}
    out = []
    for p in context_paths or []:
        p = Path(p)
        if not p.is_absolute():
            raise UsageError("--context-paths entries must be absolute: %s" % p)
        rel = frozen.get(str(p.resolve()))
        if rel is None:
            raise GateError("--context-paths entry is not a source of the active freeze: %s" % p)
        if rel in scope:
            raise GateError("--context-paths entry is already in the scope of this review: %s" % rel)
        if rel not in out:
            out.append(rel)
    return sorted(out)


def _in_closure(issue, snap_head):
    """Open now, or closed/dismissed/waived after the baseline snapshot: the convergence reviewer re-checks every
    closure the repair claims, not only what is still open."""
    if issue["state"] in OPEN_STATES:
        return True
    return any(h.get("to") in TERMINAL_STATES and (h.get("event_seq") or 0) > snap_head
               for h in issue.get("history", []))


def closure_matrix(ws, tx, diff, scope, context=()):
    """Issues open now or closed since the baseline snapshot whose unit or recorded location lies in the scope
    files. Only what a reviewer needs to check a claim: id, severity, unit label, pre-repair location and the
    recorded description (no state, disposition or review)."""
    results = tx.results["results"]
    snap = ws.read_json("snapshot_manifest", snapshot_id=diff["from_snapshot_id"]) or {}
    snap_head = snap.get("event_head") or 0
    rows = []
    for i in tx.issues["issues"]:
        if not _in_closure(i, snap_head):
            continue
        res = results.get(i["unit_id"]) or {}
        loc = i.get("location") or {}
        paths = {res.get("source_path"), loc.get("path")}
        if not paths & set(scope):
            continue
        rows.append({"issue_id": i["issue_id"], "severity": i["severity"], "unit_id": i["unit_id"],
                     "label": res.get("label") or "", "pre_repair_location": loc or None,
                     "description": i.get("summary") or ""})
    doc = {"schema_version": "1.0", "diff_id": diff["diff_id"], "from_snapshot_id": diff["from_snapshot_id"],
           "to_source_set_sha256": diff["to_source_set_sha256"], "scope_files": list(scope),
           "note": "Each description was written against the pre-repair text and its line numbers. It is a claim "
                   "to check, not a fact.",
           "entries": sorted(rows, key=lambda r: r["issue_id"])}
    if context:
        doc["context_files"] = list(context)
        doc["context_note"] = ("The context files are given to check the scope against. They are not in the "
                               "scope, and no entry is drawn from them.")
    doc["matrix_sha256"] = canonical_sha256({k: v for k, v in doc.items() if k != "matrix_sha256"})
    return doc


def validate_convergence_check(cc, call, verdict):
    from . import schemas
    errs = []
    k = schemas._Chk(cc, "convergence_check")
    if not k.ok_dict():
        return k.errs
    did = k.field("diff_id", (str,), pattern=schemas.ID_RE["diff"])
    if did is not None and did != call.get("diff_id"):
        k.err("diff_id %r is not the diff of this call (%s)" % (did, call.get("diff_id")))
    ents = cc.get("entries")
    if not isinstance(ents, list):
        k.err("entries must be a list with one object per closure-matrix entry")
        ents = []
    seen = []
    for n, e in enumerate(ents):
        ek = schemas._Chk(e, "convergence_check.entries[%d]" % n)
        if ek.ok_dict():
            seen.append(ek.field("issue_id", (str,), pattern=schemas.ID_RE["issue"]))
            ek.field("verdict", (str,), enum=ENTRY_VERDICTS)
            ek.field("location", (str,), nonempty=True)
            ek.unknown(["issue_id", "verdict", "location"])
        errs.extend(ek.errs)
    want = set(call.get("closure_issue_ids") or [])
    if len(set(seen)) != len(seen):
        k.err("duplicate issue ids in entries")
    if set(seen) != want:
        k.err("entries must cover exactly the closure matrix (missing %s, unknown %s)"
              % (sorted(want - set(seen))[:10], sorted(set(seen) - want)[:10]))
    if verdict == "ACCEPT" and any(isinstance(e, dict) and e.get("verdict") in ("STILL_OPEN", "UNCLEAR")
                                   for e in ents):
        k.err("verdict ACCEPT contradicts an entry STILL_OPEN or UNCLEAR (return it as a finding)")
    k.unknown(["diff_id", "entries"])
    return k.errs + errs


# ---------------------------------------------------------------- verdict
def _covering_calls(tx, diff_id, source_set):
    out = []
    for cid, c in sorted(tx.calls["calls"].items()):
        if (c.get("role") == "convergence" and c.get("kind") != "reply" and c.get("diff_id") == diff_id
                and c.get("state") == "RETURNED" and not c.get("superseded_by")
                and c.get("trace_status") == TRACE_BOUND and c.get("source_set_sha256") == source_set):
            out.append(c)
    return out


def convergence_verdict(ws, diff_id, lock_lint=None, no_lock_manifest=False):
    from .freeze import check_fresh
    from .reviews import returned_findings_of_call
    ws.require_initialized()
    check_fresh(ws)
    if lock_lint and no_lock_manifest:
        raise UsageError("pass --lock-lint or --no-lock-manifest, not both")
    with ws.tx() as tx:
        diff, m = current_diff(ws, diff_id)
        calls = _covering_calls(tx, diff_id, m["source_set_sha256"])
        blockers, notes = [], []
        if not calls:
            blockers.append("no RETURNED, trace-bound convergence review bound to %s on the current source set"
                            % diff_id)
        unreturned = [c["call_id"] for c in blocking_calls(tx.calls, roles=["convergence"])
                      if c.get("source_set_sha256") == m["source_set_sha256"]]
        if unreturned:
            blockers.append("convergence review(s) not returned (complete them, or supersede with a new one): %s"
                            % unreturned)
        covered = set()
        for c in calls:
            covered |= set(c.get("scope_files") or [])
        miss = sorted(set(changed_sources(diff, m)) - covered)
        if miss:
            blockers.append("changed source file(s) not in the scope of any convergence review: %s" % miss)
        # latest entry verdict per issue (later calls override earlier ones)
        entry = {}
        for c in sorted(calls, key=lambda x: x["created_event_seq"]):
            for e in (c.get("convergence_check") or {}).get("entries", []):
                entry[e["issue_id"]] = dict(e, call_id=c["call_id"])
        issues = {i["issue_id"]: i for i in tx.issues["issues"]}
        open_hi = sorted(i["issue_id"] for i in issues.values() if i["state"] in OPEN_STATES and i["severity"] in HI)
        if open_hi:
            blockers.append("open S0/S1 issue(s) (close with issue-close, dismiss or waive): %s" % open_hi)
        disputed = sorted(iid for iid, e in entry.items() if e["verdict"] in ("STILL_OPEN", "UNCLEAR")
                          and issues.get(iid, {}).get("severity") in HI)
        if disputed:
            blockers.append("convergence review says STILL_OPEN/UNCLEAR for S0/S1 issue(s): %s" % disputed)
        residual = sorted(iid for iid, e in entry.items() if e["verdict"] in ("STILL_OPEN", "UNCLEAR")
                          and issues.get(iid, {}).get("severity") not in HI)
        if residual:
            notes.append("S2/S3 entries still open: %s" % residual)
        refs = set()
        for i in issues.values():
            refs |= set(i.get("finding_refs", []))
        undisposed = sorted(f for c in calls for f in returned_findings_of_call(c) if f not in refs)
        if undisposed:
            blockers.append("convergence finding(s) without a disposition (record --kind issue with finding_refs): "
                            "%s" % undisposed[:20])
        lint = None
        if lock_lint:
            p = Path(lock_lint)
            if not p.is_absolute() or not p.is_file():
                raise UsageError("--lock-lint must be the absolute path of cache_queue_lint.py --json-out output")
            from .codec import parse_json_strict
            raw = p.read_bytes()
            doc = parse_json_strict(raw)
            summ = doc.get("summary") or {}
            lint = {"path": p.as_posix(), "sha256": sha256_bytes(raw), "FAIL": summ.get("FAIL"),
                    "WARN": summ.get("WARN")}
            if not isinstance(summ.get("FAIL"), int) or summ["FAIL"] > 0:
                blockers.append("lock manifest lint reports FAIL %s" % summ.get("FAIL"))
        elif no_lock_manifest:
            notes.append("no lock manifest (declared with --no-lock-manifest)")
        else:
            blockers.append("lock manifest lint not supplied (--lock-lint ABS, or --no-lock-manifest)")
        verdict = "CONVERGED" if not blockers else "NOT CONVERGED"
        out = {"schema_version": "1.0", "diff_id": diff_id, "from_snapshot_id": diff["from_snapshot_id"],
               "freeze_id": m["freeze_id"], "source_set_sha256": m["source_set_sha256"], "verdict": verdict,
               "label": "non-formal (SELF_ATTESTED_TRACE_BOUND reviews)",
               "convergence_calls": [{"call_id": c["call_id"], "scope_files": c.get("scope_files"),
                                      "context_files": c.get("context_files") or [],
                                      "reviewer_verdict": c.get("reviewer_verdict")} for c in calls],
               "entries": [entry[k] for k in sorted(entry)], "blockers": blockers, "notes": notes,
               "lock_lint": lint, "generated_event_seq": tx.results["event_head"] + 1}
        tx.write_json("convergence_verdict", out)
        tx.write_text("convergence_verdict_md", _render_md(out))
        ev = tx.commit("convergence_verdict", "diff", diff_id, detail={"verdict": verdict,
                                                                        "blockers": len(blockers)})
    out["event_head"] = ev["seq"]
    return out


def _render_md(v):
    L = ["# Convergence verdict", "", "Verdict: %s (%s)." % (v["verdict"], v["label"]), "",
         "Diff %s from %s to freeze %s." % (v["diff_id"], v["from_snapshot_id"], v["freeze_id"]), "",
         "## Reviews", ""]
    for c in v["convergence_calls"]:
        L.append("- %s, %s, scope: %s%s" % (c["call_id"], c["reviewer_verdict"], ", ".join(c["scope_files"] or []),
                                            "; context: " + ", ".join(c["context_files"])
                                            if c.get("context_files") else ""))
    L += ["", "## Entries", "", "| Issue | Verdict | Location | Call |", "|---|---|---|---|"]
    for e in v["entries"]:
        L.append("| %s | %s | %s | %s |" % (e["issue_id"], e["verdict"], e["location"].replace("|", "/"),
                                           e["call_id"]))
    L += ["", "## Blockers", ""] + (["- " + b for b in v["blockers"]] or ["None."])
    L += ["", "## Notes", ""] + (["- " + n for n in v["notes"]] or ["None."])
    return "\n".join(L) + "\n"
