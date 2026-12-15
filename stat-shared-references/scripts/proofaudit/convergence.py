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
from .state import TRACE_BOUND, blocking_calls, request_seq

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


def orphaned(tx, issue, frozen):
    """the issue lies in no file of the active freeze (its unit and its file were removed by the repair)"""
    return not issue_paths(tx, issue) & set(frozen)


def removal_seqs(ws):
    """unit -> seq of the last freeze event that lists it as removed (dates a removal recorded before history entries
    carried event_seq)"""
    out = {}
    for e in ws.read_events():
        if e.get("action") == "freeze":
            for u in (e.get("detail") or {}).get("removed") or []:
                out[u] = e.get("seq")
    return out


def removal_evidence(tx, issue, diff, removed_at=None):
    """The CLI's record that the issue's unit left the sources: the diff lists it as removed, or a freeze marked it
    removed_from_source (a unit the round added and removed again, absent from both ends of the diff), dated by its
    history entry or by the freeze event that lists it (`removed_at`). None without such a dated record."""
    uid = issue["unit_id"]
    if uid in (diff.get("statements_removed") or []):
        return {"statements_removed_in": diff.get("diff_id")}
    res = tx.results["results"].get(uid) or {}
    if res.get("workflow_state") == "SUPERSEDED":
        h = next((h for h in reversed(res.get("history", [])) if h.get("event") == "removed_from_source"), None)
        seq = h and (h.get("event_seq") or (removed_at or {}).get(uid))
        if seq:
            return {"removed_from_source_at_event": seq}
    return None


def _in_closure(issue, snap_head):
    """Open now, or closed/dismissed/waived after the baseline snapshot: the convergence reviewer re-checks every
    closure the repair claims, not only what is still open."""
    if issue["state"] in OPEN_STATES:
        return True
    return any(h.get("to") in TERMINAL_STATES and (h.get("event_seq") or 0) > snap_head
               for h in issue.get("history", []))


def issue_paths(tx, issue):
    """Source files an issue lies in: its unit's statement file and proof files, its recorded location, and the
    location and repair site of its closure (a repair placed in another file)."""
    res = tx.results["results"].get(issue["unit_id"]) or {}
    node = next((n for n in tx.doc("graph").get("nodes", []) if n["unit_id"] == issue["unit_id"]), {}) or {}
    cb = issue.get("closed_by") or {}
    out = {res.get("source_path"), (issue.get("location") or {}).get("path"),
           (cb.get("location") or {}).get("path"), (cb.get("repair_site") or {}).get("path")}
    out |= {s.get("path") for s in node.get("proof_spans") or []}
    return {x for x in out if x}


def matrix_context(ws, tx, diff, manifest, scope):
    """Frozen sources outside the scope that a closure-matrix issue lies in (issue_paths): the reviewer receives
    them as context so that it can judge every entry."""
    frozen = {f["path"] for f in manifest["source_files"]}
    snap_head = snapshot_head(ws, diff)
    out = set()
    for i in tx.issues["issues"]:
        if _in_closure(i, snap_head):
            p = issue_paths(tx, i)
            if p & set(scope):
                out |= p
    return sorted((out & frozen) - set(scope))


def round_baseline(ws):
    """The current round's baseline snapshot. A round whose latest verdict is NOT CONVERGED stays open with the
    baseline that verdict recorded. Otherwise: the first pre-apply snapshot after the last CONVERGED verdict; with none
    after it, that converged round is being re-evaluated and keeps its baseline (recorded in the verdict event; for an
    older verdict, the snapshot of its diff). None when no round was ever started."""
    events = ws.read_events()
    verdicts = [e for e in events if e.get("action") == "convergence_verdict"]
    if verdicts and (verdicts[-1].get("detail") or {}).get("verdict") != "CONVERGED" \
            and (verdicts[-1].get("detail") or {}).get("baseline"):
        return verdicts[-1]["detail"]["baseline"]
    last = None
    for e in verdicts:
        if (e.get("detail") or {}).get("verdict") == "CONVERGED":
            last = e
    after = (last or {}).get("seq") or 0
    for e in events:
        if (e.get("action") == "snapshot" and (e.get("seq") or 0) > after
                and (e.get("detail") or {}).get("kind") == "pre-apply"):
            return e.get("entity_id")
    if last is None:
        return None
    return ((last.get("detail") or {}).get("baseline")
            or (ws.read_json("diff_record", diff_id=last.get("entity_id")) or {}).get("from_snapshot_id"))


def _snap_head(ws, snapshot_id):
    return (ws.read_json("snapshot_manifest", snapshot_id=snapshot_id) or {}).get("event_head") or 0


def last_converged_seq(ws, before=None):
    """seq of the last CONVERGED verdict, or of the last one at or before event `before` (the round's baseline head:
    the start of the round that baseline opened, also when a converged round is re-evaluated)"""
    return max((e.get("seq") or 0 for e in ws.read_events() if e.get("action") == "convergence_verdict"
                and (e.get("detail") or {}).get("verdict") == "CONVERGED"
                and (before is None or (e.get("seq") or 0) <= before)), default=0)


def closed_before_baseline(ws, tx, snap_head, round_start):
    """CLOSED issues closed after the last CONVERGED verdict (event `round_start`) whose repair is not in the round's
    diff from its baseline (event head `snap_head`): closed before the baseline (a repair before the round's first
    pre-apply snapshot), or on a diff from an older snapshot. issue-close refuses the second kind once a baseline
    exists. Reopening, repairing within the round and closing again resolves both."""
    out = set()
    for i in tx.issues["issues"]:
        if i.get("state") != "CLOSED" or not i.get("closed_by"):
            continue
        seq = max((h.get("event_seq") or 0 for h in i.get("history", []) if h.get("to") == "CLOSED"), default=0)
        if seq <= round_start:
            continue
        d = ws.read_json("diff_record", diff_id=i["closed_by"].get("diff_id")) or {}
        if seq <= snap_head or (d.get("from_snapshot_id") and _snap_head(ws, d["from_snapshot_id"]) < snap_head):
            out.add(i["issue_id"])
    return sorted(out)


HISTORY_SEQ_VERSION = (2, 1, 0)        # from this version on, every invalidation entry of a unit history has event_seq


def _version(v):
    try:
        return tuple(int(x) for x in str(v).split(".")[:3])
    except ValueError:
        return ()


def migration_seq(events):
    """seq of the first event written by a proofaudit that dates its history entries; None when there is none yet"""
    return next((e.get("seq") for e in events if _version(e.get("tool_version")) >= HISTORY_SEQ_VERSION), None)


def _event_index(ws):
    """freeze_id -> seq; per kind of source invalidation, unit -> seqs of the events that list it; unit -> seq of the
    freeze that created it."""
    freeze_seqs, listed, created = {}, {"revision": {}, "invalidate": {}, "rebind": {}}, {}
    events = ws.read_events()
    for e in events:
        d, seq, act = e.get("detail") or {}, e.get("seq") or 0, e.get("action")
        if act == "freeze":
            freeze_seqs[d.get("freeze_id")] = seq
            for u in d.get("revised") or []:
                listed["revision"].setdefault(u, []).append(seq)
            for u in d.get("created") or []:
                created.setdefault(u, seq)
        elif act == "invalidate":
            for u in d.get("marked_stale") or []:
                listed["invalidate"].setdefault(u, []).append(seq)
        elif act == "local_check_rebind_failed":
            for u in d.get("stale") or []:
                listed["rebind"].setdefault(u, []).append(seq)
    mig = migration_seq(events)
    # an undated entry the events cannot date was written before the upgrade: date it just before the first event of
    # the upgraded tool (or the next event, before any), once and for all
    undatable = (mig if mig is not None else max((e.get("seq") or 0 for e in events), default=0) + 1) - 1
    return freeze_seqs, listed, created, undatable


def _invalidation_seqs(uid, res, freeze_seqs, listed, undatable):
    """Event seqs at which a source change invalidated the unit: STALE by a refreeze, invalidate or failed local-check
    rebind (also when it was STALE already), or a new statement revision. An entry written before history carried
    event_seq is dated through the event that lists it (the n-th undated entry of a kind is the n-th event of that kind
    listing the unit, a refreeze through its freeze id); one that cannot be dated gets `undatable`."""
    out, n = [], {"revision": 0, "invalidate": 0, "rebind": 0}
    for h in res.get("history", []):
        ev, seq = str(h.get("event", "")), h.get("event_seq")
        if ev == "new_statement_revision":
            kind = "revision"
        elif ev.startswith("stale:invalidate:"):
            kind = "invalidate"
        elif ev.startswith("stale:local_check_rebind"):
            kind = "rebind"
        elif ev.startswith("stale:refreeze:"):
            kind = "refreeze"
        else:
            continue
        if seq is None:
            if kind == "refreeze":
                seq = freeze_seqs.get(ev[len("stale:refreeze:"):])
            else:
                lst = listed[kind].get(uid, [])
                seq = lst[n[kind]] if n[kind] < len(lst) else None
                n[kind] += 1
            if seq is None:
                seq = undatable
        out.append(seq)
    return out


def reaudit_pending(ws, tx, snap_head):
    """Auditable units the round must audit: those a source change after `snap_head` invalidated while a unit review of
    them had already returned, and those a refreeze after `snap_head` created. Each is discharged only by REVIEWED or
    FINALIZED with a RETURNED, trace-bound, unsuperseded unit review begun after the last such event, and every finding
    of the unit disposed."""
    from .reviews import undisposed_findings
    freeze_seqs, listed, created, undatable = _event_index(ws)
    calls = tx.calls["calls"]
    reviews = {}
    for c in tx.calls["calls"].values():
        if c.get("role") == "unit-review" and c.get("kind") != "reply" and c.get("state") == "RETURNED":
            reviews.setdefault(c.get("unit_id"), []).append(c)
    out = []
    for u, r in sorted(tx.results["results"].items()):
        if not r.get("auditable") or r["workflow_state"] == "SUPERSEDED":
            continue
        revs = reviews.get(u, [])
        due = [s for s in _invalidation_seqs(u, r, freeze_seqs, listed, undatable)
               if s > snap_head and any(request_seq(calls, c) < s for c in revs)]
        if created.get(u, 0) > snap_head:
            due.append(created[u])
        if not due:
            continue
        fresh = [c for c in revs if request_seq(calls, c) > max(due) and not c.get("superseded_by")
                 and c.get("trace_status") == TRACE_BOUND]
        if not (r["workflow_state"] in ("REVIEWED", "FINALIZED") and fresh
                and not undisposed_findings(tx.calls, tx.issues, u)):
            out.append(u)
    return out


def _completed(ws):
    """call id -> (seq, timestamp) of its review_complete event"""
    return {e.get("entity_id"): (e.get("seq") or 0, e.get("timestamp")) for e in ws.read_events()
            if e.get("action") == "review_complete"}


def _later(stamp, than):
    """`stamp` lies in a later whole second than `than` (event times are kept to the second, so a time within the same
    second is not known to be later)"""
    from datetime import datetime, timezone

    def parse(x):
        d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    try:
        return int(parse(stamp).timestamp() // 1) > int(parse(than).timestamp() // 1)
    except (TypeError, ValueError):
        return False


def _decided_after(issue, seq, ts):
    """After an adverse review returned (event `seq` at time `ts`) the author decided on the issue: the move that put
    it in its current WAIVED or DISMISSED state carries a user receipt, recorded after that event and signed after
    that time."""
    st = issue.get("state")
    if st not in ("WAIVED", "DISMISSED"):
        return False
    h = next((h for h in reversed(issue.get("history", [])) if h.get("to") == st), {})
    return bool(h.get("user_receipt_sha256") and (h.get("event_seq") or 0) > seq
                and (ts is None or _later(h.get("user_receipt_signed_at"), ts)))


def snapshot_head(ws, diff):
    snap = ws.read_json("snapshot_manifest", snapshot_id=diff["from_snapshot_id"]) or {}
    return snap.get("event_head") or 0


def closure_matrix(ws, tx, diff, scope, context=()):
    """Issues open now or closed since the baseline snapshot that lie in the scope files (issue_paths). Only what a
    reviewer needs to check a claim: id, severity, unit label, pre-repair location and the recorded description (no
    state, disposition or review)."""
    results = tx.results["results"]
    snap_head = snapshot_head(ws, diff)
    frozen = {f["path"] for f in (ws.read_json("frozen_manifest") or {}).get("source_files", [])}
    removed_at = removal_seqs(ws)
    rows = []
    for i in tx.issues["issues"]:
        if not _in_closure(i, snap_head):
            continue
        res = results.get(i["unit_id"]) or {}
        loc = i.get("location") or {}
        # an issue whose files the repair removed lies in no scope: every convergence review checks it, with the
        # CLI's record of the removal (an orphan without one is never in a matrix and stays unchecked)
        removal = removal_evidence(tx, i, diff, removed_at) if orphaned(tx, i, frozen) else None
        if not issue_paths(tx, i) & set(scope) and not removal:
            continue
        row = {"issue_id": i["issue_id"], "severity": i["severity"], "unit_id": i["unit_id"],
               "label": res.get("label") or "", "pre_repair_location": loc or None,
               "description": i.get("summary") or ""}
        if removal:
            row["removed"] = removal
        rows.append(row)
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
            iid = ek.field("issue_id", (str,), pattern=schemas.ID_RE["issue"])
            if isinstance(iid, str):
                seen.append(iid)
            ek.field("verdict", (str,), enum=ENTRY_VERDICTS)
            loc = ek.field("location", (str,), nonempty=True)
            if isinstance(loc, str) and loc.strip().lower() == "removed" and iid not in (
                    call.get("removed_issue_ids") or []):
                ek.err("location \"removed\" is only for an entry the closure matrix marks as removed")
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
def _returned_calls(tx, source_set):
    """Every RETURNED, unsuperseded convergence review of the current source set, trace-bound or not and for any diff:
    their findings need a disposition, and their adverse entries stand. A superseded call is retired: it can no longer
    be bound or completed, and a return recorded before that rule existed is listed in the notes, not counted."""
    return [c for _, c in sorted(tx.calls["calls"].items())
            if c.get("role") == "convergence" and c.get("kind") != "reply" and c.get("state") == "RETURNED"
            and c.get("source_set_sha256") == source_set and not c.get("superseded_by")]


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
        returned = _returned_calls(tx, m["source_set_sha256"])
        late = sorted(cid for cid, c in tx.calls["calls"].items() if c.get("role") == "convergence"
                      and c.get("state") == "RETURNED" and c.get("superseded_by"))
        if late:
            notes.append("convergence review(s) returned after they were superseded, not counted: %s" % late)
        # latest entry verdict per issue, for the record; the blockers below read every entry
        entry = {}
        for c in sorted(calls, key=lambda x: x["created_event_seq"]):
            for e in (c.get("convergence_check") or {}).get("entries", []):
                entry[e["issue_id"]] = dict(e, call_id=c["call_id"])
        # an adverse entry is never overruled by a later review of the same sources: STILL_OPEN/UNCLEAR stands until
        # the sources change (another repair round) or the author decides (HUMAN INTERVENTION REQUIRED)
        adverse = {}
        for c in returned:
            for e in (c.get("convergence_check") or {}).get("entries", []):
                if e.get("verdict") in ("STILL_OPEN", "UNCLEAR"):
                    adverse.setdefault(e["issue_id"], []).append(c)
        issues = {i["issue_id"]: i for i in tx.issues["issues"]}
        open_hi = sorted(i["issue_id"] for i in issues.values() if i["state"] in OPEN_STATES and i["severity"] in HI)
        if open_hi:
            blockers.append("open S0/S1 issue(s) (close with issue-close, dismiss or waive): %s" % open_hi)
        done = _completed(ws)
        last_adverse = {iid: max((done.get(c["call_id"]) or (c.get("created_event_seq") or 0, None) for c in cs),
                                 key=lambda x: x[0]) for iid, cs in adverse.items()}
        decided = {iid for iid, (seq, ts) in last_adverse.items() if _decided_after(issues.get(iid, {}), seq, ts)}
        disputed = sorted(iid for iid in adverse if issues.get(iid, {}).get("severity") in HI and iid not in decided)
        if disputed:
            blockers.append("convergence review says STILL_OPEN/UNCLEAR for S0/S1 issue(s): %s (repair again, or "
                            "reopen as SUSPECT and waive with issue-waive or dismiss with a user receipt)"
                            % ["%s (%s)" % (i, ", ".join(c["call_id"] for c in adverse[i])) for i in disputed])
        if decided:
            notes.append("STILL_OPEN/UNCLEAR entries for issues the author then waived or dismissed: %s"
                         % sorted(decided))
        residual = sorted(iid for iid in adverse if issues.get(iid, {}).get("severity") not in HI
                          and iid not in decided)
        if residual:
            notes.append("S2/S3 entries still open: %s" % residual)
        # the diff starts at the round's baseline (the first pre-apply snapshot after the last CONVERGED verdict) and
        # before every repair closed in the round: a later snapshot would hide them from the scope and the matrix
        snap_head = snapshot_head(ws, diff)
        base = round_baseline(ws)
        if base is None:
            blockers.append("no pre-apply snapshot since the last CONVERGED verdict: the round has no baseline "
                            "(snapshot --kind pre-apply before the repair)")
        elif diff["from_snapshot_id"] != base:
            blockers.append("%s starts at %s, not at the round's baseline %s: record the diff from %s"
                            % (diff_id, diff["from_snapshot_id"], base, base))
        base_head = _snap_head(ws, base) if base else snap_head
        early = closed_before_baseline(ws, tx, base_head, last_converged_seq(ws, before=base_head))
        if early:
            blockers.append("issue(s) %s closed in this round before its baseline %s, or with a diff from before it: "
                            "that repair is not in the round's diff (reopen them, repair after the baseline and close "
                            "them from a snapshot of this round)" % (early, base or diff["from_snapshot_id"]))
        # every S0/S1 claim of this round (closed or dismissed since the baseline snapshot) must have been checked
        # an entry counts only when its review received every frozen file the issue lies in (a review begun before
        # the CLI added them as context may lack one)
        frozen = {str(ws.abs_of(f["path"]).resolve()): f["path"] for f in m["source_files"]}
        # ... and only when the review began after the issue's latest closure or dismissal (it saw that claim), or the
        # author decided on the issue after an adverse entry of it
        latest = {iid: max((h.get("event_seq") or 0 for h in i.get("history", [])
                            if h.get("to") in ("CLOSED", "DISMISSED")), default=0) for iid, i in issues.items()}
        checked, short = set(), []
        removed_at = removal_seqs(ws)
        for c in calls:
            got = {frozen[p] for p in (c.get("input_paths") or {}) if p in frozen}
            for iid in c.get("closure_issue_ids") or []:
                need = (issue_paths(tx, issues[iid]) & set(frozen.values())) if iid in issues else set()
                if iid in issues and not need and not removal_evidence(tx, issues[iid], diff, removed_at):
                    short.append("%s (lies in no current source and the CLI has no record of its removal)" % iid)
                elif not need <= got:
                    short.append("%s (%s lacks %s)" % (iid, c["call_id"], sorted(need - got)))
                elif request_seq(tx.calls["calls"], c) > latest.get(iid, 0) or iid in decided:
                    checked.add(iid)
        if short:
            notes.append("closure entries not counted, their review did not receive every file of the issue: %s"
                         % short[:10])
        unchecked = sorted(i["issue_id"] for i in issues.values()
                           if i["severity"] in HI and i["state"] in ("CLOSED", "DISMISSED")
                           and _in_closure(i, snap_head) and i["issue_id"] not in checked)
        if unchecked:
            blockers.append("S0/S1 issue(s) closed or dismissed in this round that no convergence review checked "
                            "(add their files to a review scope with --paths): %s" % unchecked)
        # audited work that a source change of this round invalidated must be re-audited before the round converges
        pending = reaudit_pending(ws, tx, snap_head)
        if pending:
            blockers.append("unit(s) that a source change of this round invalidated after an audit, or that the round "
                            "created, and that are not re-audited (REVIEWED or FINALIZED after a fresh trace-bound "
                            "unit review, every finding disposed): %s" % pending)
        refs = set()
        for i in issues.values():
            refs |= set(i.get("finding_refs", []))
        # findings of every returned review count, provisional (not trace-bound) ones included
        undisposed = sorted(f for c in returned for f in returned_findings_of_call(c) if f not in refs)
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
            try:
                doc = parse_json_strict(raw)
            except ValueError as exc:
                raise UsageError("--lock-lint is not strict JSON: %s" % exc)
            summ = doc.get("summary") if isinstance(doc, dict) else None
            if not isinstance(summ, dict):
                raise UsageError("--lock-lint has no summary object (expected cache_queue_lint.py --json-out output)")
            fail, warn = summ.get("FAIL"), summ.get("WARN")
            lint = {"path": p.as_posix(), "sha256": sha256_bytes(raw),
                    "FAIL": fail if type(fail) is int else repr(fail), "WARN": warn if type(warn) is int else repr(warn)}
            if type(fail) is not int or fail != 0:
                blockers.append("lock manifest lint reports FAIL %r" % (fail,))
        elif no_lock_manifest:
            notes.append("no lock manifest (declared with --no-lock-manifest)")
        else:
            blockers.append("lock manifest lint not supplied (--lock-lint ABS, or --no-lock-manifest)")
        verdict = "CONVERGED" if not blockers else "NOT CONVERGED"
        out = {"schema_version": "1.0", "diff_id": diff_id, "from_snapshot_id": diff["from_snapshot_id"],
               "baseline_snapshot_id": base,
               "freeze_id": m["freeze_id"], "source_set_sha256": m["source_set_sha256"], "verdict": verdict,
               "label": "non-formal (SELF_ATTESTED_TRACE_BOUND reviews)",
               "convergence_calls": [{"call_id": c["call_id"], "scope_files": c.get("scope_files"),
                                      "context_files": c.get("context_files") or [],
                                      "reviewer_verdict": c.get("reviewer_verdict")} for c in calls],
               "entries": [entry[k] for k in sorted(entry)], "blockers": blockers, "notes": notes,
               "lock_lint": lint, "generated_event_seq": tx.results["event_head"] + 1}
        tx.write_json("convergence_verdict", out)
        tx.write_text("convergence_verdict_md", _render_md(out))
        ev = tx.commit("convergence_verdict", "diff", diff_id, detail={"verdict": verdict, "blockers": len(blockers),
                                                                        "baseline": base})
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
