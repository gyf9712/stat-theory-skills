"""capture / record: the only path from LLM-produced JSON (audit/inbox/) to authority files.

Issues (axis_b derived by the CLI), inputs (typed evidence refs), local checks, statement gates, semantic edges,
evidence (always CANDIDATE until an independent evidence-review receipt validates it), issue closure and waivers.
"""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import safepaths, schemas
from .codec import canonical_sha256, parse_json_strict, read_source, sha256_bytes, sha256_text
from .errors import GateError, SchemaError, UsageError
from .freeze import check_fresh
from .registry import ENUMS
from .state import check_transition, input_receipt_ok, is_hi, main_ids, request_seq
from .store import now_iso

SEMANTIC_EDGE_TYPES = ["semantic_dependency", "assumption_dependency", "definition_dependency",
                       "restatement_consumer", "hardcoded_reference"]
ISSUE_STATE_MOVES = {
    # CANDIDATE/SUSPECT -> FIXED_PENDING_REAUDIT: the author repaired the text before the issue was confirmed.
    # Closing still needs issue-close (diff + fresh ACCEPT unit-review); reopening goes back to SUSPECT, or to
    # CONFIRMED only through the evidence gate (fixed_from records which).
    "CANDIDATE": {"SUSPECT", "CONFIRMED", "DISMISSED", "WAIVED", "FIXED_PENDING_REAUDIT"},
    "SUSPECT": {"CONFIRMED", "DISMISSED", "WAIVED", "FIXED_PENDING_REAUDIT"},
    "CONFIRMED": {"FIXED_PENDING_REAUDIT", "WAIVED", "DISMISSED"},
    "FIXED_PENDING_REAUDIT": {"CONFIRMED", "SUSPECT", "CLOSED"},
    # reopening: a closed, dismissed or waived issue that a convergence review (or the author) finds still open
    "DISMISSED": {"SUSPECT"}, "CLOSED": {"SUSPECT"}, "WAIVED": {"SUSPECT"},
}
USER_ATTESTATION = "I, the user, personally authorize this action."
SNAPSHOT_RESTORE_CAP = 200 * 1024 * 1024


# ---------------------------------------------------------------- capture
def capture(ws, kind, data):
    """Store raw LLM JSON under audit/inbox/ (non-authoritative)."""
    ws.require_initialized()
    try:
        obj = parse_json_strict(data)
    except ValueError as exc:
        raise SchemaError("captured text is not strict JSON: %s" % exc, errors=[str(exc)])
    raw = (schemas_dump(obj)).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:10]
    if not kind or not all(c.isalnum() or c in "-_" for c in kind):
        raise UsageError("--kind may contain only letters, digits, '-' and '_'")
    name = "%s-%s.json" % (kind, digest)
    path = ws.p("inbox") / name
    with ws.lock():
        if safepaths.is_link_or_junction(ws.p("inbox")):
            raise GateError("audit/inbox is a symlink/junction; refusing")
        path.parent.mkdir(parents=True, exist_ok=True)
        from .store import atomic_write_bytes
        atomic_write_bytes(path, raw)
    return {"inbox_path": path.as_posix(), "sha256": sha256_bytes(raw), "authoritative": False}


def schemas_dump(obj):
    from .codec import dumps_human
    return dumps_human(obj)


def _read_inbox(ws, path):
    p = Path(path)
    if not p.is_absolute():
        raise UsageError("--input must be an absolute path")
    try:
        p = safepaths.inbox_file(ws, p)
    except GateError as exc:
        raise GateError("record only accepts files under audit/inbox/ (LLM output is non-authoritative until "
                        "the CLI validates it): %s" % exc.message)
    if not p.is_file():
        raise UsageError("input file not found: %s" % p)
    try:
        return parse_json_strict(p.read_bytes())
    except ValueError as exc:
        raise SchemaError("input is not strict JSON: %s" % exc, errors=[str(exc)])


def _unit(tx, unit_id):
    res = tx.results["results"].get(unit_id)
    if res is None:
        raise GateError("unknown unit %s" % unit_id)
    if res["workflow_state"] == "SUPERSEDED":
        raise GateError("unit %s is SUPERSEDED" % unit_id)
    return res


def record(ws, kind, input_path):
    ws.require_initialized()
    check_fresh(ws)
    obj = _read_inbox(ws, input_path)
    handlers = {"issue": _rec_issue, "issue-state": _rec_issue_state, "input": _rec_input,
                "input-state": _rec_input_state, "statement-gate": _rec_statement_gate, "edge": _rec_edge,
                "mechanical-finding": _rec_mechanical, "local-check": _rec_local_check,
                "input-check": _rec_input_check_kind, "theory-route": _rec_theory_route,
                "theory-probes": _rec_theory_probes}
    if kind not in handlers:
        raise UsageError("unknown record kind %r (choose from %s)" % (kind, sorted(handlers)))
    with ws.tx() as tx:
        return handlers[kind](ws, tx, obj)


# ---------------------------------------------------------------- axis B (derived, never submitted)
def derive_axis_b(tx, unit_ids):
    """GLOBAL when the unit is a main result, has a transitive consumer that is a main result, or anything is
    unknown (no main results recorded, unit not in the graph, non-unit claim id). LOCAL otherwise."""
    from . import tex_index
    results = tx.results
    main = set(main_ids(results, tx.run))
    if not main:
        return "GLOBAL", "no main_result_ids recorded (unknown -> GLOBAL)"
    graph, sem = tx.doc("graph"), tx.doc("semantic_edges")
    nodes = {n["unit_id"] for n in graph.get("nodes", [])}
    for u in unit_ids:
        if u not in results["results"] or u not in nodes:
            return "GLOBAL", "%s unknown to RESULTS/graph (unknown -> GLOBAL)" % u
        if u in main:
            return "GLOBAL", "%s is a main result" % u
        hit = tex_index.transitive_consumers(graph, sem, {u}) & main
        if hit:
            return "GLOBAL", "%s is used by main result(s) %s" % (u, sorted(hit))
    return "LOCAL", "no main result depends on %s" % sorted(unit_ids)


class _View:
    """Read-only stand-in for a Tx (results / run / doc) so impact checks can run outside a transaction."""

    def __init__(self, ws, results, run):
        self.ws, self.results, self.run = ws, results, run

    def doc(self, name):
        return self.ws.load(name)


def issue_claim_units(issue):
    return [issue["unit_id"]] + [x for x in issue.get("affected_claim_ids") or [] if x != issue["unit_id"]]


def impact_basis_sha256(tx, claim_units):
    """R4 #2: hash of everything axis_b is derived from for these claim units: the main-result set, the dependency
    graph (syntactic + semantic edges, node set) and the claim units themselves. Any change to one of them changes
    the hash, so a stored axis_b is only trusted while its basis hash is current."""
    graph, sem = tx.doc("graph"), tx.doc("semantic_edges")
    edges = sorted({(e["from"], e["to"]) for e in graph.get("edges", [])}
                   | {(e["from"], e["to"]) for e in sem.get("edges", [])})
    return canonical_sha256({"main": main_ids(tx.results, tx.run), "claim_units": sorted(claim_units),
                             "nodes": sorted(n["unit_id"] for n in graph.get("nodes", [])), "edges": edges})


def impact_problems(view, issue):
    """Why this OPEN issue's stored axis_b / severity can no longer be trusted (empty list = current)."""
    if issue["state"] not in ENUMS["open_issue_states"]:
        return []
    units = issue_claim_units(issue)
    out = []
    if issue.get("impact_basis_sha256") != impact_basis_sha256(view, units):
        out.append("%s: impact_basis_sha256 is %s (main results / dependency graph changed since the severity was "
                   "derived)" % (issue["issue_id"], "missing" if not issue.get("impact_basis_sha256") else "stale"))
    if not issue.get("mechanical_origin"):
        axis_b, why = derive_axis_b(view, units)
        if axis_b != issue["axis_b"]:
            out.append("%s: stored axis_b %s but the current main set / graph derive %s (%s)"
                       % (issue["issue_id"], issue["axis_b"], axis_b, why))
    return out


def recompute_impacts(tx, reason):
    """Transactionally re-derive axis_b / severity of every OPEN issue (mechanical issues keep their fixed axes but
    get a current basis hash). Called inside freeze, main-label application and semantic-edge recording. A CONFIRMED
    issue that becomes S0/S1 without a valid evidence gate drops to SUSPECT and its unit goes STALE; a verdict-bearing
    (FINALIZED) unit whose open issue changed severity goes STALE too. Returns the list of changes."""
    from . import diffing
    changes = []
    seq = tx.results["event_head"] + 1
    for issue in tx.issues["issues"]:
        if issue["state"] not in ENUMS["open_issue_states"]:
            continue
        units = issue_claim_units(issue)
        basis = impact_basis_sha256(tx, units)
        if not issue.get("mechanical_origin"):
            axis_b, why = derive_axis_b(tx, units)
            if axis_b != issue["axis_b"]:
                old_axis, old_sev = issue["axis_b"], issue["severity"]
                new_sev = schemas.compute_severity(issue["axis_a"], axis_b)
                issue["axis_b"], issue["axis_b_basis"], issue["severity"] = axis_b, why, new_sev
                note = "impact_recompute (%s): axis_b %s -> %s, severity %s -> %s" % (reason, old_axis, axis_b,
                                                                                    old_sev, new_sev)
                ch = {"issue_id": issue["issue_id"], "unit_id": issue["unit_id"], "axis_b": [old_axis, axis_b],
                      "severity": [old_sev, new_sev], "demoted": False}
                res = tx.results["results"].get(issue["unit_id"])
                if issue["state"] == "CONFIRMED" and new_sev in ("S0", "S1") and not evidence_gate(tx, issue):
                    issue["history"].append({"from": "CONFIRMED", "to": "SUSPECT", "event_seq": seq, "note": note +
                                             "; S0/S1 without a validated evidence gate -> SUSPECT"})
                    issue["state"] = "SUSPECT"
                    ch["demoted"] = True
                    if res is not None and res["workflow_state"] not in ("DISCOVERED", "STATEMENT_FROZEN", "STALE",
                                                                         "SUPERSEDED"):
                        diffing.mark_stale(tx.results, [issue["unit_id"]], "impact_recompute:" + issue["issue_id"],
                                           why={issue["unit_id"]: ["impact_recompute: %s is now %s (%s) and has no "
                                                                    "evidence gate" % (issue["issue_id"], new_sev,
                                                                                       axis_b)]})
                else:
                    issue["history"].append({"from": issue["state"], "to": issue["state"], "event_seq": seq,
                                             "note": note})
                    if new_sev != old_sev and res is not None and res["workflow_state"] == "FINALIZED":
                        diffing.mark_stale(tx.results, [issue["unit_id"]], "impact_recompute:" + issue["issue_id"],
                                           why={issue["unit_id"]: ["impact_recompute: severity of %s changed %s -> %s"
                                                                   % (issue["issue_id"], old_sev, new_sev)]})
                changes.append(ch)
        if issue.get("impact_basis_sha256") != basis:
            issue["impact_basis_sha256"] = basis
        tx.touch("issues")
    return changes


# ---------------------------------------------------------------- issues
def _check_finding_refs(tx, sub):
    """A finding ref must name a RETURNED call and one of its findings. A call tied to a unit (unit-review,
    statement-gate, evidence-review, input-review and their replies) can only be cited by an issue of that unit.
    A call tied to no unit (convergence, report-factcheck) examined the whole audit, so any unit's issue may
    cite it."""
    refs = sub.get("finding_refs", [])
    for ref in refs:
        m = schemas.FINDING_REF_RE.match(ref)
        c = tx.calls["calls"].get(m.group(1))
        if c is None or c["state"] != "RETURNED" or c.get("unit_id") not in (None, sub["unit_id"]):
            raise GateError("finding ref %s does not name a RETURNED review of unit %s (or a unit-less review such "
                            "as convergence or report-factcheck)" % (ref, sub["unit_id"]))
        if not 1 <= int(m.group(2)) <= int(c.get("finding_count", 0)):
            raise GateError("finding ref %s: that call returned %s finding(s)" % (ref, c.get("finding_count", 0)))
    return sorted({schemas.FINDING_REF_RE.match(r).group(1) for r in refs})


def _new_issue(tx, sub, extra=None, derive=True):
    schemas.raise_if(schemas.validate_issue_submission(sub, allow_mechanical=not derive), "issue")
    res = _unit(tx, sub["unit_id"])
    if sub["state"] not in ENUMS["open_issue_states"] or sub["state"] == "FIXED_PENDING_REAUDIT":
        raise GateError("new issues must start in CANDIDATE/SUSPECT/CONFIRMED")
    axis_b, axis_why = sub.get("axis_b"), "mechanical severity mapping"
    if derive:
        claim_units = [sub["unit_id"]] + [x for x in sub.get("affected_claim_ids", []) if x != sub["unit_id"]]
        axis_b, axis_why = derive_axis_b(tx, claim_units)
        if sub.get("axis_b") not in (None, axis_b):
            msg = "axis_b is derived by the CLI (%s: %s); the submitted %s disagrees. Omit axis_b." % (
                axis_b, axis_why, sub["axis_b"])
            raise SchemaError(msg, errors=[msg])
    sev = schemas.compute_severity(sub["axis_a"], axis_b)
    if "severity" in sub:
        sv = ENUMS["mechanical_severity_to_s"].get(sub["severity"], sub["severity"])
        if sv != sev:
            msg = "supplied severity %r disagrees with computed %s for (%s, %s)" % (
                sub["severity"], sev, sub["axis_a"], axis_b)
            raise SchemaError(msg, errors=[msg])
    if sub["state"] == "CONFIRMED" and sev in ("S0", "S1"):
        raise GateError("S0/S1 cannot be created CONFIRMED: record it CANDIDATE/SUSPECT, attach evidence with "
                        "evidence-record/evidence-run, get an evidence-review receipt (evidence-validate), then "
                        "record issue-state CONFIRMED")
    if sub.get("evidence_ids"):
        raise GateError("evidence_ids cannot be supplied at creation; evidence is bound to an existing issue")
    for cid in sub.get("review_call_ids", []):
        if cid not in tx.calls["calls"]:
            raise GateError("unknown review call %s" % cid)
    call_ids = sorted(set(sub.get("review_call_ids", [])) | set(_check_finding_refs(tx, sub)))
    iid = tx.alloc("I")
    rec = {
        "issue_id": iid, "unit_id": sub["unit_id"], "category": sub["category"], "axis_a": sub["axis_a"],
        "axis_b": axis_b, "axis_b_basis": axis_why, "responsibility": sub["responsibility"], "severity": sev,
        "state": sub["state"], "confidence": sub.get("confidence", "MEDIUM"),
        "statement_ref": res["source_statement_id"], "location": sub.get("location"),
        "affected_claim_ids": sub.get("affected_claim_ids", [sub["unit_id"]]), "evidence_ids": [],
        "review_call_ids": call_ids, "finding_refs": sorted(set(sub.get("finding_refs", []))),
        "summary": sub["summary"],
        "disposition": sub.get("disposition", "NONE"), "repair_status": "NOT_STARTED",
        "created_event_seq": tx.results["event_head"] + 1, "history": [],
        "impact_basis_sha256": impact_basis_sha256(
            tx, [sub["unit_id"]] + [x for x in sub.get("affected_claim_ids", []) if x != sub["unit_id"]]),
    }
    if extra:
        rec.update(extra)
    tx.issues["issues"].append(rec)
    tx.touch("issues")
    res["issue_ids"].append(iid)
    if res["workflow_state"] == "FINALIZED":
        from . import diffing
        diffing.mark_stale(tx.results, [sub["unit_id"]], "new_issue:" + iid)
    return rec


def _rec_issue(ws, tx, sub):
    rec = _new_issue(tx, sub)
    ev = tx.commit("record_issue", "issue", rec["issue_id"], detail={"unit_id": rec["unit_id"],
                                                                      "severity": rec["severity"]})
    return {"issue_id": rec["issue_id"], "severity": rec["severity"], "axis_b": rec["axis_b"],
            "axis_b_basis": rec["axis_b_basis"], "state": rec["state"], "severity_computed_by": "cli",
            "event_head": ev["seq"]}


def _rec_mechanical(ws, tx, sub):
    """proof_index/skill findings: CRITICAL->S0, HIGH->S1, MEDIUM->S2, LOW->S3 via enums.json."""
    k = schemas._Chk(sub, "mechanical-finding")
    if not k.ok_dict():
        raise SchemaError("bad mechanical finding", errors=k.errs)
    k.field("tool", (str,), nonempty=True)
    k.field("code", (str,), nonempty=True)
    k.field("mechanical_severity", (str,), enum=list(ENUMS["mechanical_severity_to_s"]))
    k.field("summary", (str,), nonempty=True)
    k.field("unit_id", (str,), required=False)
    k.field("label", (str,), required=False)
    schemas.raise_if(k.errs, "mechanical-finding")
    uid = sub.get("unit_id")
    if not uid and sub.get("label"):
        uid = next((u for u, r in tx.results["results"].items() if r.get("label") == sub["label"]), None)
    if not uid:
        raise GateError("mechanical finding needs unit_id or a label that resolves to a unit")
    s = schemas.mechanical_to_s(sub["mechanical_severity"])
    axes = {"S0": ("INVALID", "GLOBAL"), "S1": ("UNJUSTIFIED", "GLOBAL"), "S2": ("UNJUSTIFIED", "LOCAL"),
            "S3": ("COSMETIC", "LOCAL")}[s]
    assert schemas.compute_severity(*axes) == s
    rec = _new_issue(tx, {"unit_id": uid, "category": "MECHANICAL_" + "".join(
        c if c.isalnum() else "_" for c in sub["code"].upper()), "axis_a": axes[0], "axis_b": axes[1],
        "responsibility": "UNDETERMINED", "state": "CANDIDATE", "confidence": "LOW",
        "summary": "[%s %s] %s" % (sub["tool"], sub["mechanical_severity"], sub["summary"])},
        extra={"mechanical_origin": {"tool": sub["tool"], "code": sub["code"],
                                     "level": sub["mechanical_severity"]}}, derive=False)
    ev = tx.commit("record_mechanical_finding", "issue", rec["issue_id"])
    return {"issue_id": rec["issue_id"], "severity": s, "event_head": ev["seq"]}


def _calls_doc(tx_or_ws):
    return tx_or_ws.calls if hasattr(tx_or_ws, "calls") else tx_or_ws.load("review_calls")


def evidence_gate(tx_or_ws, issue):
    """Return the evidence docs bound to this issue that are VALIDATED by an independent, trace-bound
    evidence-review receipt that still matches the current statement and evidence bytes."""
    ws = tx_or_ws.ws if hasattr(tx_or_ws, "ws") else tx_or_ws
    # inside a transaction (freeze -> recompute_impacts) read the transaction's CURRENT objects, never the stale
    # on-disk statement that the same transaction is about to replace
    rd = tx_or_ws if hasattr(tx_or_ws, "_files") else ws
    calls = _calls_doc(tx_or_ws)["calls"]
    ok = []
    for eid in issue["evidence_ids"]:
        ev = rd.read_json("evidence", evidence_id=eid)
        if not ev or ev["issue_id"] != issue["issue_id"] or ev["status"] != "VALIDATED":
            continue
        if ev["kind"] not in ENUMS["s0s1_allowed_evidence_kind"] or ev["exactness"] != "EXACT":
            continue
        c = calls.get(ev.get("validated_by_call") or "")
        if not c or c["role"] != "evidence-review" or c["state"] != "RETURNED" or c.get("trace_status") != "SELF_ATTESTED_TRACE_BOUND":
            continue
        chk = c.get("evidence_check") or {}
        st = rd.read_json("statement", unit_id=issue["unit_id"])
        if (c.get("reviewer_verdict") != "ACCEPT" or c.get("evidence_id") != eid
                or chk.get("witness_satisfies_hypotheses") is not True
                or not st or chk.get("statement_sha256") != st["verbatim_sha256"]):
            continue
        ok.append(ev)
    return ok


# ---------------------------------------------------------------- user receipts (waivers / hi-sev dismissals)
def _receipt_time(stamp):
    """signed_at: an ISO-8601 time with a time zone, not later than the moment the CLI records the decision"""
    import datetime as _dt
    try:
        t = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        raise SchemaError("user receipt signed_at is not an ISO-8601 time", errors=["signed_at: %r" % stamp])
    if t.tzinfo is None:
        raise SchemaError("user receipt signed_at needs a time zone (e.g. 2026-12-15T09:00:00Z)",
                          errors=["signed_at: %r" % stamp])
    now = _dt.datetime.now(_dt.timezone.utc)
    if t > now:
        raise GateError("user receipt signed_at %s lies in the future" % stamp)
    return t


def check_user_receipt(ws, path, issue, action, issues_doc=None):
    """A receipt file written by the user (outside the LLM inbox). The CLI cannot prove who typed it; it binds
    the issue id, summary hash and a fixed attestation, and records the file hash in the event log."""
    p = Path(path)
    if not p.is_absolute() or not p.is_file():
        raise UsageError("--user-receipt must be an existing absolute path")
    for forbidden in (ws.p("inbox"), ws.p("state_dir")):
        try:
            p.resolve().relative_to(forbidden.resolve())
            raise GateError("a user receipt may not live in %s (LLM-writable or CLI-owned)"
                            % forbidden.relative_to(ws.root).as_posix())
        except ValueError:
            pass
    try:
        r = parse_json_strict(p.read_bytes())
    except ValueError as exc:
        raise SchemaError("user receipt is not strict JSON: %s" % exc, errors=[str(exc)])
    k = schemas._Chk(r, "user_receipt")
    if k.ok_dict():
        k.field("kind", (str,), enum=[ENUMS["waiver_receipt_kind"]])
        k.field("action", (str,), enum=["WAIVE", "DISMISS"])
        k.field("issue_id", (str,), pattern=schemas.ID_RE["issue"])
        k.field("issue_summary_sha256", (str,), pattern=schemas.SHA_RE)
        k.field("signed_by", (str,), enum=["user"])
        k.field("reason", (str,), nonempty=True)
        k.field("attestation", (str,), enum=[USER_ATTESTATION])
        k.field("signed_at", (str,), nonempty=True)
        k.unknown(["kind", "action", "issue_id", "issue_summary_sha256", "signed_by", "reason", "attestation",
                   "signed_at"])
    schemas.raise_if(k.errs, "user_receipt")
    if r["issue_id"] != issue["issue_id"] or r["action"] != action:
        raise GateError("user receipt is for %s/%s, not %s/%s" % (r["issue_id"], r["action"], issue["issue_id"],
                                                                  action))
    if r["issue_summary_sha256"] != sha256_text(issue["summary"]):
        raise GateError("user receipt does not match the current issue summary")
    signed = _receipt_time(r["signed_at"])
    sha, canon = sha256_bytes(p.read_bytes()), canonical_sha256(r)
    if issues_doc is not None and any(canon == h.get("user_receipt_canonical_sha256")
                                      or sha == h.get("user_receipt_sha256")
                                      for i in issues_doc["issues"] for h in i.get("history", [])):
        raise GateError("this user receipt (same content) was used before: a new decision needs a new receipt")
    return {"user_receipt_sha256": sha, "user_receipt_canonical_sha256": canon,
            "user_receipt_signed_at": r["signed_at"]}


def reopened_seq(issue):
    """event seq of the issue's latest reopening (CLOSED/DISMISSED/WAIVED -> SUSPECT), 0 when never reopened"""
    return max((h.get("event_seq") or 0 for h in issue.get("history", []) if h.get("to") == "SUSPECT"
                and h.get("from") in ("CLOSED", "DISMISSED", "WAIVED")), default=0)


def _closing_calls(issue):
    out = {(issue.get("closed_by") or {}).get("review_call")}
    out |= {(h.get("previous_closed_by") or {}).get("review_call") for h in issue.get("history", [])}
    return out - {None}


def _independent_confirmation(tx, issue, call_ids, source_set=None):
    """Second reviewer: a RETURNED, trace-bound, fresh (not the raising call, not a closing call) unit-review ACCEPT
    of the same unit, of the current sources, begun after the issue was created and after its latest reopening."""
    since = max(issue["created_event_seq"], reopened_seq(issue))
    for cid in call_ids:
        c = tx.calls["calls"].get(cid)
        if (c and c["state"] == "RETURNED" and c.get("trace_status") == "SELF_ATTESTED_TRACE_BOUND"
                and c["role"] == "unit-review"
                and c.get("kind") != "reply" and c["unit_id"] == issue["unit_id"]
                and c.get("reviewer_verdict") == "ACCEPT" and not c.get("superseded_by")
                and cid not in issue["review_call_ids"] and cid not in _closing_calls(issue)
                and request_seq(tx.calls["calls"], c) > since
                and (source_set is None or c.get("source_set_sha256") == source_set)):
            return cid
    return None


def _rec_issue_state(ws, tx, sub):
    k = schemas._Chk(sub, "issue-state")
    if not k.ok_dict():
        raise SchemaError("bad issue-state", errors=k.errs)
    k.field("issue_id", (str,), pattern=schemas.ID_RE["issue"])
    k.field("state", (str,), enum=ENUMS["issue_state"])
    k.field("disposition", (str,), enum=ENUMS["disposition"], required=False)
    k.str_list("review_call_ids", required=False)
    k.field("note", (str,), required=False)
    k.field("user_receipt", (str,), required=False)
    k.unknown(["issue_id", "state", "disposition", "review_call_ids", "note", "user_receipt"])
    schemas.raise_if(k.errs, "issue-state")
    issue = next((i for i in tx.issues["issues"] if i["issue_id"] == sub["issue_id"]), None)
    if issue is None:
        raise GateError("unknown issue %s" % sub["issue_id"])
    cur, new = issue["state"], sub["state"]
    if new not in ISSUE_STATE_MOVES[cur]:
        raise GateError("illegal issue transition %s -> %s" % (cur, new))
    disp = sub.get("disposition", issue["disposition"])
    reopen = cur in ("CLOSED", "DISMISSED", "WAIVED")
    if reopen:
        disp = sub.get("disposition", "NONE")         # a reopened issue is undecided again
    hi = is_hi(issue)
    receipt_sha = None
    for cid in sub.get("review_call_ids", []):
        if cid not in tx.calls["calls"]:
            raise GateError("unknown review call %s" % cid)
    if new == "CLOSED":
        raise GateError("closing needs the repair-close path: issue-close --issue-id %s --review-call RV-... "
                        "--diff-id D-NNNN (diff-record from a pre-repair snapshot; re-audit receipt + non-empty "
                        "statement/proof diff of the current source set)" % issue["issue_id"])
    unconfirmed_fix = cur == "FIXED_PENDING_REAUDIT" and issue.get("fixed_from", "CONFIRMED") != "CONFIRMED"
    # an S0/S1 is CONFIRMED exactly when validated evidence binds its CURRENT statement, also on reopening (the
    # repair may have changed the statement, or the severity may have risen since the fix)
    bound = evidence_gate(tx, issue) if hi and new in ("CONFIRMED", "SUSPECT") else None
    if new == "SUSPECT" and cur == "FIXED_PENDING_REAUDIT":
        if hi and bound:
            raise GateError("%s has validated evidence for its current statement: reopen it as CONFIRMED"
                            % issue["issue_id"])
        if not hi and not unconfirmed_fix:
            raise GateError("%s was CONFIRMED before the repair: reopen it as CONFIRMED, not SUSPECT"
                            % issue["issue_id"])
    if new == "CONFIRMED" and hi and not bound:
        raise GateError("%s is %s: CONFIRMED needs VALIDATED exact evidence of an allowed kind (%s) with an "
                        "independent evidence-review receipt for the current statement (evidence-validate); "
                        "candidate evidence only yields CANDIDATE, and a reopened issue whose evidence no longer "
                        "binds the statement goes to SUSPECT" % (issue["issue_id"], issue["severity"],
                                                                 ", ".join(ENUMS["s0s1_allowed_evidence_kind"])))
    if new == "WAIVED":
        if hi:
            raise GateError("an S0/S1 issue cannot be waived through issue-state; use issue-waive with a "
                            "user-signed receipt file")
        if disp not in ("ACCEPTED_BY_AUTHOR", "WONT_FIX"):
            raise GateError("waiving requires disposition ACCEPTED_BY_AUTHOR or WONT_FIX")
    if new == "DISMISSED":
        if disp in ("NONE", "REPAIRED"):
            raise GateError("DISMISSED requires disposition (CHECKER_MISREAD, DUPLICATE, ...)")
        if hi:
            if cur == "CONFIRMED":
                raise GateError("a CONFIRMED S0/S1 issue cannot be DISMISSED directly; repair it "
                                "(FIXED_PENDING_REAUDIT -> issue-close) or use issue-waive with a user receipt")
            if sub.get("user_receipt"):
                receipt_sha = check_user_receipt(ws, sub["user_receipt"], issue, "DISMISS", tx.issues)
            elif not _independent_confirmation(tx, issue, sub.get("review_call_ids", []),
                                               (ws.read_json("frozen_manifest") or {}).get("source_set_sha256")):
                raise GateError("dismissing an S0/S1 issue needs a second, independent unit-review ACCEPT "
                                "(fresh thread, begun after the issue; pass its id in review_call_ids) or a "
                                "user-signed receipt (user_receipt)")
    hist = {"from": cur, "to": new, "event_seq": tx.results["event_head"] + 1, "note": sub.get("note", "")}
    if receipt_sha:
        hist.update(receipt_sha)
    if reopen and issue.get("closed_by"):
        hist["previous_closed_by"] = issue.pop("closed_by")      # the old closure stays on record, inactive
    if reopen and issue.get("waived_by"):
        hist["previous_waived_by"] = issue.pop("waived_by")
    issue["history"].append(hist)
    if new == "FIXED_PENDING_REAUDIT":
        issue["fix_event_seq"] = tx.results["event_head"] + 1
        issue["fixed_from"] = cur
    elif cur == "FIXED_PENDING_REAUDIT":
        issue.pop("fixed_from", None)
    issue["state"], issue["disposition"] = new, disp
    issue["review_call_ids"] = sorted(set(issue["review_call_ids"]) | set(sub.get("review_call_ids", [])))
    if reopen:
        # open again: no repair yet, a verdict that relied on the closure is void, and the impact (hence severity)
        # is re-derived for the current graph before any further decision
        issue["repair_status"] = "NOT_STARTED"
        res = tx.results["results"].get(issue["unit_id"])
        if res and res["workflow_state"] == "FINALIZED":
            from . import diffing
            diffing.mark_stale(tx.results, [issue["unit_id"]], "reopen:" + issue["issue_id"])
        recompute_impacts(tx, "reopen %s" % issue["issue_id"])
    tx.touch("issues")
    ev = tx.commit("record_issue_state", "issue", issue["issue_id"], from_state=cur, to_state=new)
    return {"issue_id": issue["issue_id"], "state": new, "event_head": ev["seq"],
            "blocking": new == "FIXED_PENDING_REAUDIT"}


def _authority_diff(ws, diff_id):
    """Load a diff authority object produced by diff-record and prove it is the one the event log recorded."""
    if not schemas.ID_RE["diff"].match(diff_id or ""):
        raise UsageError("--diff-id must look like D-0001 (create it with `diff-record --from SNAP-NNNN`)")
    path = ws.p("diff_record", diff_id=diff_id)
    if not path.is_file():
        raise GateError("unknown diff record %s (create it with diff-record --from SNAP-NNNN)" % diff_id)
    raw = path.read_bytes()
    diff = parse_json_strict(raw)
    body = {kk: vv for kk, vv in diff.items() if kk != "diff_sha256"}
    if diff.get("diff_sha256") != canonical_sha256(body):
        raise GateError("diff record hash mismatch (edited by hand?)")
    rel = ws.rel("diff_record", diff_id=diff_id)
    ev = next((e for e in ws.read_events() if e.get("action") == "diff_record" and e.get("entity_id") == diff_id),
              None)
    if ev is None or (ev.get("artifact_hashes") or {}).get(rel) != sha256_bytes(raw):
        raise GateError("diff %s is not the object the CLI recorded (no matching diff_record event): a "
                        "self-computed diff file never counts" % diff_id)
    return diff


def diff_record(ws, from_snap):
    """Produce the diff AUTHORITY object from a recorded snapshot to the current (= active-freeze) source set. It
    carries from_snapshot_id, to_source_set_sha256 and generated_event_seq; issue-close accepts only its id."""
    from . import diffing
    from . import freeze as fz
    from .errors import StaleError
    ws.require_initialized()
    check_fresh(ws)
    if not schemas.ID_RE["snapshot"].match(from_snap or ""):
        raise UsageError("--from must be a recorded snapshot id SNAP-NNNN (a baseline taken BEFORE the repair)")
    with ws.tx() as tx:
        m = ws.read_json("frozen_manifest")
        if not m:
            raise GateError("nothing frozen: freeze first")
        snap = ws.read_json("snapshot_manifest", snapshot_id=from_snap)
        if snap is None:
            raise UsageError("unknown snapshot %s" % from_snap)
        cur_set = fz.source_set_sha(fz.scan_sources(ws, tx.run)["files"])
        if cur_set != m["source_set_sha256"]:
            raise StaleError("the current source set differs from the active freeze: run freeze --new-revision "
                             "before diff-record")
        d = diffing.diff(ws, from_snap, "current")
        did = tx.alloc("D")
        doc = {kk: vv for kk, vv in d.items() if kk != "diff_sha256"}
        doc.update({"diff_id": did, "from_snapshot_id": from_snap,
                    "from_snapshot_event_head": snap.get("event_head"),
                    "from_snapshot_manifest_sha256": snap.get("manifest_sha256"),
                    "to_source_set_sha256": cur_set, "to_freeze_id": m["freeze_id"],
                    "base_diff_sha256": d["diff_sha256"],
                    "generated_event_seq": tx.results["event_head"] + 1})
        doc["diff_sha256"] = canonical_sha256(doc)
        tx.write_json("diff_record", doc, diff_id=did)
        ev = tx.commit("diff_record", "diff", did, detail={"from": from_snap, "empty": d["empty"],
                                                           "to_source_set_sha256": cur_set})
    return {"diff_id": did, "from_snapshot_id": from_snap, "to_source_set_sha256": cur_set, "empty": d["empty"],
            "diff_sha256": doc["diff_sha256"], "generated_event_seq": doc["generated_event_seq"],
            "event_head": ev["seq"]}


FIX_LOCATION_RE = re.compile(r"^(?P<path>[^:]+):(?P<lo>\d+)(?:-(?P<hi>\d+))?$")


def parse_fix_location(spec):
    """--fix-location PATH:LO-HI (or PATH:LINE): a declared repair site, read in the line numbers of the pre-fix copy
    given as --baseline. PATH is workspace-relative with forward slashes, as the frozen manifest records it."""
    m = FIX_LOCATION_RE.match((spec or "").strip())
    if not m:
        raise UsageError("--fix-location must be PATH:LO-HI or PATH:LINE (got %r)" % spec)
    lo = int(m.group("lo"))
    hi = int(m.group("hi") or lo)
    if lo < 1 or hi < lo:
        raise UsageError("--fix-location needs 1 <= LO <= HI (got %d-%d)" % (lo, hi))
    return {"path": m.group("path").replace("\\", "/"), "line_start": lo, "line_end": hi}


def _location_basis(ws, diff, issue, baseline, fix_location=None):
    """Location-based closure for a repair made outside the unit's own statement and proof (prose next to it, a
    remark, or the text of another unit). The pre-fix copy of the file comes in as --baseline and counts only when its
    normalized hash equals the hash the baseline snapshot recorded for that file. The change from it to the frozen
    current file must touch a line of the issue's recorded location, read in the baseline's line numbers. With
    --fix-location the repair sat next to the defect, not on it: the change must then touch the declared repair site
    instead (--baseline is the pre-fix copy of that site's file), and the closure records both the issue's location
    and the repair site, so the off-location closure stays visible."""
    import difflib
    uid, loc = issue["unit_id"], issue.get("location") or {}
    snap_id = diff["from_snapshot_id"]
    if not loc.get("path") or not loc.get("line_start"):
        raise GateError("issue %s has no recorded location, so it cannot close by location" % issue["issue_id"])
    site = parse_fix_location(fix_location) if fix_location else None
    path = site["path"] if site else loc.get("path")
    if baseline is None:
        raise GateError("the diff does not show a statement/proof change for %s. A repair outside the unit's "
                        "statement and proof closes by location: pass --baseline ABS, the pre-fix copy of %s, which "
                        "the CLI checks against the hash snapshot %s recorded" % (uid, path, snap_id))
    if site and path not in {f["path"] for f in ws.read_json("frozen_manifest")["source_files"]}:
        raise UsageError("--fix-location names %s, which is not a frozen source file" % path)
    what = "the declared repair site" if site else "the issue's recorded location"
    if path not in diff.get("sources_changed", []):
        raise GateError("the diff does not change %s, the file of %s" % (path, what))
    bp = Path(baseline)
    if not bp.is_absolute() or not bp.is_file():
        raise UsageError("--baseline must be the absolute path of an existing file (got %s)" % baseline)
    want = ((ws.read_json("snapshot_manifest", snapshot_id=snap_id) or {}).get("sources") or {}).get(path)
    old_text, old_info = read_source(bp)
    if want is None or old_info["normalized_sha256"] != want:
        raise GateError("--baseline is not the pre-fix copy of %s: its normalized hash %s differs from the hash %s "
                        "that snapshot %s recorded" % (path, old_info["normalized_sha256"][:19], str(want)[:19],
                                                       snap_id))
    frozen = {f["path"]: f["normalized_sha256"] for f in ws.read_json("frozen_manifest")["source_files"]}
    cur_text, cur_info = read_source(ws.abs_of(path))
    if cur_info["normalized_sha256"] != frozen.get(path):
        raise GateError("%s differs from the active freeze: run freeze --new-revision and diff-record again" % path)
    a, b = old_text.split("\n"), cur_text.split("\n")
    area = site or loc
    lo = int(area["line_start"])
    hi = max(lo, int(area.get("line_end") or lo))
    if site and hi > len(a):
        raise UsageError("--fix-location %s:%d-%d runs past the end of the pre-fix copy (%d lines)"
                         % (path, lo, hi, len(a)))
    hunks = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        f_lo, f_hi = (i1 + 1, i2) if i2 > i1 else (i1, i1 + 1)    # a pure insertion sits between lines i1, i1+1
        if f_lo <= hi and f_hi >= lo:
            hunks.append({"from_lines": [i1 + 1, i2], "to_lines": [j1 + 1, j2],
                          "removed": "\n".join(a[i1:i2])[:1500], "added": "\n".join(b[j1:j2])[:1500]})
    if not hunks:
        raise GateError("no change inside %s:%d-%d, %s read in the line numbers of the snapshot %s copy"
                        % (path, lo, hi, what, snap_id))
    issue_loc = {"path": loc["path"], "line_start": int(loc["line_start"]),
                 "line_end": max(int(loc["line_start"]), int(loc.get("line_end") or loc["line_start"]))}
    out = {"basis": "repair_site" if site else "location", "location": issue_loc,
           "baseline_sha256": old_info["normalized_sha256"], "hunks": hunks}
    if site:
        out["repair_site"] = {"path": path, "line_start": lo, "line_end": hi}
    return out


def _path_key(p):
    s = str(Path(p).resolve())
    if s.startswith("\\\\?\\"):
        s = s[4:]
    return os.path.normcase(os.path.normpath(s))


def _closing_files_unread(ws, tx, uid, basis, call):
    """Source files a closing review must have read: the unit's statement file, every file of its proof and, for
    a location closure, the file of the issue's location and of the repair site."""
    need = {(tx.results["results"].get(uid) or {}).get("source_path")}
    node = next((n for n in tx.doc("graph").get("nodes", []) if n["unit_id"] == uid), {}) or {}
    need |= {s.get("path") for s in node.get("proof_spans") or []}
    need |= {(basis.get("location") or {}).get("path"), (basis.get("repair_site") or {}).get("path")}
    have = {_path_key(p) for p in call.get("input_paths") or {}}
    return sorted(r for r in need if r and _path_key(ws.abs_of(r)) not in have)


def issue_close(ws, issue_id, review_call, diff_id, baseline=None, fix_location=None):
    """repair-close: FIXED_PENDING_REAUDIT -> CLOSED only with (1) a diff AUTHORITY object (--diff-id) the CLI
    recomputes from the recorded snapshot and that targets the CURRENT source set, (2) a non-empty change of the
    unit of the issue, or, for a repair outside the unit's statement and proof, a change at the issue's recorded
    location shown against a hash-checked pre-fix copy (--baseline), or at a declared repair site next to it
    (--fix-location with --baseline), and (3) a fresh self-attested-trace-bound ACCEPT unit-review of the issue's
    unit begun after the fix that bound the same source set."""
    from . import diffing
    ws.require_initialized()
    check_fresh(ws)
    if fix_location and not baseline:
        raise UsageError("--fix-location needs --baseline ABS, the pre-fix copy of the repair site's file")
    if fix_location:
        parse_fix_location(fix_location)          # reject a malformed site before touching any state
    with ws.tx() as tx:
        diff = _authority_diff(ws, diff_id)
        issue = next((i for i in tx.issues["issues"] if i["issue_id"] == issue_id), None)
        if issue is None:
            raise GateError("unknown issue %s" % issue_id)
        if issue["state"] != "FIXED_PENDING_REAUDIT":
            raise GateError("issue-close needs state FIXED_PENDING_REAUDIT (is %s)" % issue["state"])
        m = ws.read_json("frozen_manifest")
        if diff["to_source_set_sha256"] != m["source_set_sha256"]:
            raise GateError("stale diff: it targets source set %s but the current frozen source set is %s; run "
                            "diff-record again" % (diff["to_source_set_sha256"][:19], m["source_set_sha256"][:19]))
        again = diffing.diff(ws, diff["from_snapshot_id"], "current")
        if again["diff_sha256"] != diff.get("base_diff_sha256"):
            raise GateError("the diff does not reproduce from snapshot %s (sources or snapshot changed since)"
                            % diff["from_snapshot_id"])
        if diff.get("from_snapshot_event_head") is None or diff["from_snapshot_event_head"] >= issue.get(
                "fix_event_seq", 0):
            raise GateError("the baseline snapshot must be taken BEFORE the fix was recorded (snapshot at event "
                            "%s, fix at event %s)" % (diff.get("from_snapshot_event_head"),
                                                      issue.get("fix_event_seq")))
        # a reopened issue closes only through a repair made after it was reopened, never its earlier one
        reopened = reopened_seq(issue)
        if reopened and diff["from_snapshot_event_head"] < reopened:
            raise GateError("%s was reopened at event %s: close it with a diff from a snapshot taken after that "
                            "(snapshot at event %s)" % (issue_id, reopened, diff["from_snapshot_event_head"]))
        # ... and a repair of this round closes from a snapshot of this round, so that the round's diff contains it
        from . import convergence
        base = convergence.round_baseline(ws)
        if base and diff["from_snapshot_event_head"] < convergence._snap_head(ws, base):
            raise GateError("%s starts at %s, before the round's baseline %s: record the closing diff from %s or a "
                            "later snapshot taken before the fix" % (diff_id, diff["from_snapshot_id"], base, base))
        uid = issue["unit_id"]
        changed = {c["unit_id"] for c in diff.get("statements_changed", [])} | set(diff.get("proofs_changed", [])) \
            | set(diff.get("statements_added", []))
        if diff.get("empty") is not False:
            raise GateError("the diff is empty: a repair must change the sources")
        # an explicit baseline always means a location closure: it is never ignored in favour of an unrelated
        # statement/proof change of the same unit
        basis = {"basis": "unit"} if uid in changed and not baseline else _location_basis(ws, diff, issue, baseline,
                                                                                          fix_location)
        c = tx.calls["calls"].get(review_call)
        if (c is None or c["state"] != "RETURNED" or c.get("trace_status") != "SELF_ATTESTED_TRACE_BOUND"
                or c["role"] != "unit-review" or c.get("kind") == "reply" or c["unit_id"] != uid
                or c.get("reviewer_verdict") != "ACCEPT" or c.get("superseded_by")):
            raise GateError("re-audit receipt must be a RETURNED, self-attested-trace-bound, ACCEPT unit-review "
                            "of %s" % uid)
        if (request_seq(tx.calls["calls"], c) <= issue.get("fix_event_seq", 0)
                or review_call in issue["review_call_ids"]):
            raise GateError("the re-audit must be a fresh review begun after the fix was recorded")
        if c.get("source_set_sha256") != diff["to_source_set_sha256"]:
            raise GateError("the closing review bound source set %s, not the diff target %s: re-run the review "
                            "on the repaired sources" % (str(c.get("source_set_sha256"))[:19],
                                                         diff["to_source_set_sha256"][:19]))
        unread = _closing_files_unread(ws, tx, uid, basis, c)
        if unread:
            raise GateError("the closing review did not read %s (the unit's statement and proof files and, for a "
                            "closure by location, the files of the issue's location and of the repair site): "
                            "re-run the unit-review with --paths ABS for each" % unread)
        issue["history"].append({"from": issue["state"], "to": "CLOSED", "event_seq": tx.results["event_head"] + 1,
                                 "note": "repair-close", "review_call": review_call, "diff_id": diff_id,
                                 "diff_sha256": diff["diff_sha256"], "basis": basis["basis"],
                                 **({"repair_site": basis["repair_site"]} if "repair_site" in basis else {})})
        issue["state"], issue["disposition"], issue["repair_status"] = "CLOSED", "REPAIRED", "REAUDITED"
        issue.pop("fixed_from", None)                 # the FIXED_PENDING_REAUDIT history entry keeps the origin
        issue["closed_by"] = dict({"review_call": review_call, "diff_id": diff_id, "diff_sha256": diff["diff_sha256"],
                                   "to_source_set_sha256": diff["to_source_set_sha256"]}, **basis)
        tx.touch("issues")
        ev = tx.commit("issue_close", "issue", issue_id, from_state="FIXED_PENDING_REAUDIT", to_state="CLOSED")
    return {"issue_id": issue_id, "state": "CLOSED", "closed_by": issue["closed_by"], "event_head": ev["seq"]}


def issue_waive(ws, issue_id, user_receipt, disposition="ACCEPTED_BY_AUTHOR"):
    """The only path to WAIVED for S0/S1: a user-signed receipt file."""
    ws.require_initialized()
    check_fresh(ws)
    if disposition not in ("ACCEPTED_BY_AUTHOR", "WONT_FIX"):
        raise UsageError("--disposition must be ACCEPTED_BY_AUTHOR or WONT_FIX")
    with ws.tx() as tx:
        issue = next((i for i in tx.issues["issues"] if i["issue_id"] == issue_id), None)
        if issue is None:
            raise GateError("unknown issue %s" % issue_id)
        if issue["state"] not in ENUMS["open_issue_states"]:
            raise GateError("issue %s is not open (%s)" % (issue_id, issue["state"]))
        if "WAIVED" not in ISSUE_STATE_MOVES.get(issue["state"], ()):
            raise GateError("issue-waive: %s -> WAIVED is not a move (move the issue back to CONFIRMED or SUSPECT "
                            "first)" % issue["state"])
        rec = check_user_receipt(ws, user_receipt, issue, "WAIVE", tx.issues)
        sha = rec["user_receipt_sha256"]
        issue["history"].append(dict({"from": issue["state"], "to": "WAIVED",
                                      "event_seq": tx.results["event_head"] + 1, "note": "issue-waive"}, **rec))
        issue["state"], issue["disposition"] = "WAIVED", disposition
        issue["waived_by"] = {"user_receipt_sha256": sha}
        tx.touch("issues")
        ev = tx.commit("issue_waive", "issue", issue_id, to_state="WAIVED", detail={"user_receipt_sha256": sha})
    return {"issue_id": issue_id, "state": "WAIVED", "user_receipt_sha256": sha, "event_head": ev["seq"]}


# ---------------------------------------------------------------- inputs
RECEIPT_STATUSES = ("INDEPENDENTLY_CHECKED", "EXACT_STATEMENT_CHECKED")


def _check_input_refs(tx, sub, existing=None):
    """Typed refs must resolve, but a ref NEVER upgrades a status. EXACT_STATEMENT_CHECKED / INDEPENDENTLY_CHECKED
    require an input-check receipt (input-review call bound to this consumer unit, input id and statement hash);
    failure evidence, unit reviews and free references do not count."""
    _unit(tx, sub["consumer_unit_id"])
    up = sub.get("upstream_issue_id")
    if up and not any(i["issue_id"] == up for i in tx.issues["issues"]):
        raise GateError("upstream_issue_id %s does not exist" % up)
    vs = sub["verification_status"]
    for ref in sub.get("evidence_refs", []):
        m = schemas.EVIDENCE_REF_RE.match(ref)
        typ, rid = m.group(1), m.group(2)
        if typ not in ENUMS["evidence_ref_types_available"]:
            raise GateError("evidence ref %s: no quote-record command exists yet, so quote: references cannot "
                            "resolve (PAPER_CITATION stays capped at LOCAL_EXCERPT_ONLY)" % ref)
        if typ == "evidence":
            if not tx.ws.p("evidence", evidence_id=rid).exists():
                raise GateError("evidence ref %s does not resolve to an evidence record" % ref)
        else:
            c = tx.calls["calls"].get(rid)
            if c is None or c["state"] != "RETURNED":
                raise GateError("evidence ref %s does not resolve to a RETURNED review call" % ref)
    if vs in RECEIPT_STATUSES:
        if existing is None:
            raise GateError("%s cannot be claimed at creation: record the input NOT_CHECKED/PENDING, then "
                            "review-begin --role input-review --unit-id %s --input-id IN-..., review-complete, "
                            "input-check" % (vs, sub["consumer_unit_id"]))
        if not input_receipt_ok(existing, tx.calls, vs):
            raise GateError("%s needs a valid input-check receipt for %s (input-review call bound to consumer "
                            "unit, input id and the current statement hash; failure evidence never counts)"
                            % (vs, existing["input_id"]))


def _rec_input(ws, tx, sub):
    schemas.raise_if(schemas.validate_input_submission(sub), "input")
    _check_input_refs(tx, sub)
    iid = tx.alloc("IN")
    rec = dict(sub)
    rec.update({"input_id": iid, "evidence_refs": sub.get("evidence_refs", []),
                "upstream_issue_id": sub.get("upstream_issue_id"), "source_ref": sub.get("source_ref"),
                "required_form": sub.get("required_form", ""), "created_event_seq": tx.results["event_head"] + 1,
                "check_receipts": []})
    if sub["provenance"] == "UNSTATED_USED":
        gen = _new_issue(tx, {
            "unit_id": sub["consumer_unit_id"], "category": "HIDDEN_ASSUMPTION", "axis_a": "UNJUSTIFIED",
            "responsibility": "PAPER_STATEMENT",
            "state": "CANDIDATE", "confidence": "MEDIUM",
            "summary": "Unstated input used at step %s: %s" % (sub["used_at_step"], sub["statement"][:200])},
            extra={"generated_by": iid})
        rec["generated_issue_id"] = gen["issue_id"]
    tx.inputs["inputs"].append(rec)
    tx.touch("inputs")
    tx.results["results"][sub["consumer_unit_id"]]["input_ids"].append(iid)
    if tx.results["results"][sub["consumer_unit_id"]]["workflow_state"] == "FINALIZED":
        from . import diffing
        diffing.mark_stale(tx.results, [sub["consumer_unit_id"]], "new_input:" + iid)
    ev = tx.commit("record_input", "input", iid, detail={"provenance": sub["provenance"]})
    return {"input_id": iid, "generated_issue_id": rec.get("generated_issue_id"), "event_head": ev["seq"]}


def _rec_input_state(ws, tx, sub):
    k = schemas._Chk(sub, "input-state")
    if not k.ok_dict():
        raise SchemaError("bad input-state", errors=k.errs)
    k.field("input_id", (str,), pattern=schemas.ID_RE["input"])
    k.field("verification_status", (str,), enum=ENUMS["verification_status"])
    k.field("provenance", (str,), enum=ENUMS["input_provenance"], required=False)
    k.field("upstream_issue_id", (str, type(None)), required=False)
    k.str_list("evidence_refs", required=False)
    k.unknown(["input_id", "verification_status", "provenance", "upstream_issue_id", "evidence_refs"])
    schemas.raise_if(k.errs, "input-state")
    rec = next((i for i in tx.inputs["inputs"] if i["input_id"] == sub["input_id"]), None)
    if rec is None:
        raise GateError("unknown input %s" % sub["input_id"])
    new = dict(rec)
    new["verification_status"] = sub["verification_status"]
    if "provenance" in sub:
        new["provenance"] = sub["provenance"]
    if "upstream_issue_id" in sub:
        new["upstream_issue_id"] = sub["upstream_issue_id"]
    if "evidence_refs" in sub:
        new["evidence_refs"] = sorted(set(new["evidence_refs"]) | set(sub["evidence_refs"]))
    body = {kk: vv for kk, vv in new.items() if kk not in ("input_id", "generated_issue_id", "created_event_seq",
                                                           "check_receipts")}
    schemas.raise_if(schemas.validate_input_submission(body), "input-state result")
    _check_input_refs(tx, body, existing=new)
    rec.clear()
    rec.update(new)
    tx.touch("inputs")
    ev = tx.commit("record_input_state", "input", rec["input_id"], to_state=sub["verification_status"])
    return {"input_id": rec["input_id"], "verification_status": rec["verification_status"],
            "event_head": ev["seq"]}


def _rec_input_check(ws, tx, sub):
    """Attach an input-check receipt {consumer_unit_id, input_id, statement_sha256, source_locator, status
    VALIDATED, review_call_id} built ONLY from a RETURNED, ACCEPT, self-attested-trace-bound input-review call, and
    move the input to EXACT_STATEMENT_CHECKED (check_level EXACT_STATEMENT) or INDEPENDENTLY_CHECKED."""
    k = schemas._Chk(sub, "input-check")
    if not k.ok_dict():
        raise SchemaError("bad input-check", errors=k.errs)
    k.field("input_id", (str,), pattern=schemas.ID_RE["input"])
    k.field("review_call_id", (str,), pattern=schemas.ID_RE["call"])
    k.unknown(["input_id", "review_call_id"])
    schemas.raise_if(k.errs, "input-check")
    inp = next((i for i in tx.inputs["inputs"] if i["input_id"] == sub["input_id"]), None)
    if inp is None:
        raise GateError("unknown input %s" % sub["input_id"])
    _unit(tx, inp["consumer_unit_id"])
    if inp["provenance"] == "PAPER_CITATION":
        raise GateError("PAPER_CITATION inputs stay capped at %s until a quote-record exists"
                        % ENUMS["paper_citation_max_verification"])
    if inp["provenance"] == "PENDING_PREDECESSOR_CLAUSE":
        raise GateError("a PENDING_PREDECESSOR_CLAUSE input must stay PENDING")
    cid = sub["review_call_id"]
    c = tx.calls["calls"].get(cid)
    if (c is None or c["role"] != "input-review" or c["state"] != "RETURNED"
            or c.get("trace_status") != "SELF_ATTESTED_TRACE_BOUND" or c.get("superseded_by")
            or c.get("reviewer_verdict") != "ACCEPT"):
        raise GateError("input-check needs a RETURNED, ACCEPT, self-attested-trace-bound input-review call")
    want = sha256_text(inp["statement"])
    ic = c.get("input_check") or {}
    if (c.get("input_id") != inp["input_id"] or c.get("unit_id") != inp["consumer_unit_id"]
            or c.get("input_statement_sha256") != want or ic.get("input_id") != inp["input_id"]
            or ic.get("statement_sha256") != want or ic.get("status") != "VALIDATED"):
        raise GateError("the review call examined another input, unit or statement hash, or did not validate it")
    receipt = {"consumer_unit_id": inp["consumer_unit_id"], "input_id": inp["input_id"], "statement_sha256": want,
               "source_locator": ic["source_locator"], "status": "VALIDATED", "check_level": ic["check_level"],
               "review_call_id": cid}
    inp["check_receipts"] = [r for r in inp.get("check_receipts") or [] if r.get("review_call_id") != cid] + [
        receipt]
    ref = "review:" + cid
    inp["evidence_refs"] = sorted(set(inp.get("evidence_refs") or []) | {ref})
    new_status = "INDEPENDENTLY_CHECKED" if ic["check_level"] == "INDEPENDENT" else "EXACT_STATEMENT_CHECKED"
    if inp["verification_status"] != "INDEPENDENTLY_CHECKED":
        inp["verification_status"] = new_status
    schemas.raise_if(schemas.validate_input_record(inp), "input-check result")
    tx.touch("inputs")
    ev = tx.commit("record_input_check", "input", inp["input_id"], to_state=inp["verification_status"],
                   detail={"review_call_id": cid, "check_level": ic["check_level"]})
    return {"input_id": inp["input_id"], "verification_status": inp["verification_status"], "receipt": receipt,
            "event_head": ev["seq"]}


def _rec_input_check_kind(ws, tx, sub):
    return _rec_input_check(ws, tx, sub)


def input_check(ws, input_id, review_call):
    ws.require_initialized()
    check_fresh(ws)
    with ws.tx() as tx:
        return _rec_input_check(ws, tx, {"input_id": input_id, "review_call_id": review_call})


# ---------------------------------------------------------------- local check
def _rec_local_check(ws, tx, sub):
    from . import localcheck
    schemas.raise_if(localcheck.validate_submission(sub), "local-check")
    res = _unit(tx, sub["unit_id"])
    if not res["auditable"]:
        raise GateError("unit %s is not an auditable result" % sub["unit_id"])
    if res["workflow_state"] != "CHECKING":
        raise GateError("a local check can only be recorded in CHECKING (unit is %s)" % res["workflow_state"])
    rec = localcheck.build_record(ws, tx.results, tx.doc("graph"), tx.inputs, sub["unit_id"], sub,
                                  tx.results["event_head"] + 1)
    tx.write_json("local_check", rec, unit_id=sub["unit_id"])
    res["local_check_status"] = rec["verification_status"]
    ev = tx.commit("record_local_check", "result", sub["unit_id"], detail={
        "verification_status": rec["verification_status"], "statement_sha256": rec["statement_sha256"],
        "proof_sha256": rec["proof_sha256"]})
    return {"unit_id": sub["unit_id"], "verification_status": rec["verification_status"],
            "statement_sha256": rec["statement_sha256"], "proof_sha256": rec["proof_sha256"],
            "bound_by": "cli", "event_head": ev["seq"]}


# ---------------------------------------------------------------- theory route / probe bundle (per unit)
def _unit_text(ws, tx, unit_id):
    """Statement verbatim plus the unit's proof spans (as indexed at freeze); sha-bound pieces for the route."""
    st = ws.read_json("statement", unit_id=unit_id)
    node = next((n for n in tx.doc("graph").get("nodes", []) if n["unit_id"] == unit_id), None)
    if st is None or node is None:
        raise GateError("unit %s has no frozen statement/graph node" % unit_id)
    parts = [st["verbatim_latex"]]
    for sp in node.get("proof_spans") or []:
        txt = read_source(ws.abs_of(sp["path"]))[0].splitlines()
        parts.append(chr(10).join(txt[sp["line_start"] - 1:sp["line_end"]]))
    return chr(10).join(parts), st, node


def _rec_theory_route(ws, tx, sub):
    """Record the validated pattern activations for a unit: {unit_id, claim_type?, activations[], patterns_local?}."""
    from .theory import registry as treg, routing
    k = schemas._Chk(sub, "theory-route")
    if not k.ok_dict():
        raise SchemaError("bad theory-route", errors=k.errs)
    k.field("unit_id", (str,), pattern=schemas.ID_RE["unit"])
    k.field("claim_type", (str, type(None)), required=False)
    k.field("patterns_local", (str, type(None)), required=False)
    k.field("activations", (list,))
    k.unknown(["unit_id", "claim_type", "patterns_local", "activations"])
    schemas.raise_if(k.errs, "theory-route")
    uid = sub["unit_id"]
    res = _unit(tx, uid)
    if not res["auditable"] or res["workflow_state"] != "CHECKING":
        raise GateError("a theory route can only be recorded for an auditable unit in CHECKING")
    text, st, node = _unit_text(ws, tx, uid)
    try:
        reg = treg.load_registry(None, sub.get("patterns_local"))
        route = routing.route_unit(text, reg, sub.get("claim_type"))
        doc = routing.build_route_doc(uid, st.get("semantic_token_sha256"), node.get("proof_semantic_sha256"),
                                      reg, route, sub["activations"])
    except treg.TheoryRegistryError as exc:
        raise GateError("theory route rejected", errors=exc.errors or [exc.message])
    if sub.get("patterns_local"):
        doc["overlay_dir"] = sub["patterns_local"]
    tx.write_json("theory_route", doc, unit_id=uid)
    ev = tx.commit("record_theory_route", "result", uid, detail={
        "route_sha256": doc["route_sha256"], "required": doc["required_pattern_ids"]})
    return {"unit_id": uid, "route_sha256": doc["route_sha256"], "required_pattern_ids": doc["required_pattern_ids"],
            "required_references": doc["required_references"], "event_head": ev["seq"]}


def _rec_theory_probes(ws, tx, sub):
    """Run the supplied probe specs (deterministic, stdlib) and record the canonical receipt bundle:
    {unit_id, specs: [probe spec ...]} -- the CLI computes every receipt itself."""
    from .theory.probes import runner
    k = schemas._Chk(sub, "theory-probes")
    if not k.ok_dict():
        raise SchemaError("bad theory-probes", errors=k.errs)
    k.field("unit_id", (str,), pattern=schemas.ID_RE["unit"])
    k.field("specs", (list,))
    k.unknown(["unit_id", "specs"])
    schemas.raise_if(k.errs, "theory-probes")
    uid = sub["unit_id"]
    res = _unit(tx, uid)
    if res["workflow_state"] != "CHECKING":
        raise GateError("probes can only be recorded for a unit in CHECKING")
    st = ws.read_json("statement", unit_id=uid)
    node = next((n for n in tx.doc("graph").get("nodes", []) if n["unit_id"] == uid), None)
    receipts = []
    for sp in sub["specs"]:
        if not isinstance(sp, dict):
            raise SchemaError("probe spec must be an object", errors=["theory-probes.specs"])
        sp = dict(sp, unit_id=uid, statement_sha256=st["verbatim_sha256"],
                  proof_sha256=(node or {}).get("proof_sha256"))
        receipts.append(runner.run_probe(sp))
    bundle = runner.build_bundle(receipts)
    bundle["unit_id"] = uid
    tx.write_json("theory_probe_bundle", bundle, unit_id=uid)
    ev = tx.commit("record_theory_probes", "result", uid, detail={
        "probe_bundle_sha256": bundle["probe_bundle_sha256"], "receipts": len(receipts)})
    return {"unit_id": uid, "probe_bundle_sha256": bundle["probe_bundle_sha256"],
            "statuses": {r["receipt_id"]: r["status"] for r in receipts}, "event_head": ev["seq"]}


# ---------------------------------------------------------------- statement gate (canonical object)
LINE_REF_RE = re.compile(r"[\w./-]+\.(?:tex|sty|bib)\s*:\s*\d+|\blines?\s+\d+(?:\s*[-\u2013]\s*\d+)?\b", re.I)


def _canonical_line_refs(canon, path="canonical"):
    """A canonical object must name inputs by label (eq:..., lem:...), never by file:line: line numbers drift with
    every edit, and a gate reviewer then rejects the object for a stale locator, not for its meaning."""
    out = []
    if isinstance(canon, dict):
        for kk, vv in canon.items():
            out += _canonical_line_refs(vv, "%s.%s" % (path, kk))
    elif isinstance(canon, list):
        for n, vv in enumerate(canon):
            out += _canonical_line_refs(vv, "%s[%d]" % (path, n))
    elif isinstance(canon, str):
        m = LINE_REF_RE.search(canon)
        if m:
            out.append("%s: cites a source line (%r); refer to labels such as eq:... or lem:... instead"
                       % (path, m.group(0)))
    return out


def _rec_statement_gate(ws, tx, sub):
    k = schemas._Chk(sub, "statement-gate")
    if not k.ok_dict():
        raise SchemaError("bad statement-gate", errors=k.errs)
    k.field("unit_id", (str,), pattern=schemas.ID_RE["unit"])
    canon = sub.get("canonical")
    k.errs.extend(schemas.validate_canonical(canon, "canonical") if canon is not None else ["canonical: missing"])
    k.unknown(["unit_id", "canonical", "statement_id"])
    if canon is not None:
        k.errs.extend(_canonical_line_refs(canon))
    schemas.raise_if(k.errs, "statement-gate")
    res = _unit(tx, sub["unit_id"])
    if not res["auditable"]:
        raise GateError("unit %s is not an auditable result" % sub["unit_id"])
    st = ws.read_json("statement", unit_id=sub["unit_id"])
    if sub.get("statement_id") and sub["statement_id"] != st["statement_id"]:
        raise GateError("canonical was written against %s but the current revision is %s"
                        % (sub["statement_id"], st["statement_id"]))
    state = res["workflow_state"]
    if state == "GATE_REJECTED":
        check_transition("GATE_REJECTED", "STATEMENT_FROZEN")
        res["workflow_state"] = "STATEMENT_FROZEN"
    elif state != "STATEMENT_FROZEN":
        raise GateError("canonical can only be (re)submitted in STATEMENT_FROZEN/GATE_REJECTED, not %s" % state)
    st["canonical"] = canon
    st["canonical_sha256"] = canonical_sha256(canon)
    st["gate"] = {"status": "UNREVIEWED", "review_call_id": None, "reviewed_statement_sha256": None,
                    "reviewed_verbatim_sha256": None}
    res["gate_trace_bound"] = False
    errs = schemas.validate_statement(st)
    schemas.raise_if(errs, "statement")
    tx.write_json("statement", st, unit_id=sub["unit_id"])
    ev = tx.commit("record_statement_canonical", "result", sub["unit_id"], from_state=state,
                   to_state=res["workflow_state"], detail={"canonical_sha256": st["canonical_sha256"]})
    return {"unit_id": sub["unit_id"], "canonical_sha256": st["canonical_sha256"],
            "gate": "UNREVIEWED (run review-begin --role statement-gate)", "event_head": ev["seq"]}


# ---------------------------------------------------------------- semantic edges
def _rec_edge(ws, tx, sub):
    k = schemas._Chk(sub, "edge")
    if not k.ok_dict():
        raise SchemaError("bad edge", errors=k.errs)
    k.field("from", (str,), pattern=schemas.ID_RE["unit"])
    k.field("to", (str,), pattern=schemas.ID_RE["unit"])
    k.field("type", (str,), enum=SEMANTIC_EDGE_TYPES)
    k.field("note", (str,), required=False)
    k.unknown(["from", "to", "type", "note"])
    schemas.raise_if(k.errs, "edge")
    if sub["from"] == sub["to"]:
        raise GateError("self-loop edge rejected")
    for u in (sub["from"], sub["to"]):
        _unit(tx, u)
    edges = tx.doc("semantic_edges")["edges"]
    if not any(e["from"] == sub["from"] and e["to"] == sub["to"] and e["type"] == sub["type"] for e in edges):
        edges.append({"from": sub["from"], "to": sub["to"], "type": sub["type"], "provenance": "semantic",
                      "note": sub.get("note", "")})
        edges.sort(key=lambda e: (e["from"], e["to"], e["type"]))
    tx.touch("semantic_edges")
    from . import tex_index
    for uid in (sub["from"],):
        tx.results["results"][uid]["dependency_ids"] = tex_index.all_dependencies(
            tx.doc("graph"), tx.doc("semantic_edges"), uid)
    impact = recompute_impacts(tx, "semantic edge %s->%s" % (sub["from"], sub["to"]))
    ev = tx.commit("record_edge", "edge", "%s->%s" % (sub["from"], sub["to"]),
                   detail={"impact_changes": impact} if impact else None)
    return {"edge": sub, "impact_changes": impact, "event_head": ev["seq"]}


# ---------------------------------------------------------------- evidence
def _finish_evidence(tx, issue, doc):
    errs = schemas.validate_evidence(doc)
    schemas.raise_if(errs, "evidence")
    body = {k: v for k, v in doc.items() if k != "sha256"}
    doc["sha256"] = canonical_sha256(body)
    tx.write_json("evidence", doc, evidence_id=doc["evidence_id"])
    if doc["evidence_id"] not in issue["evidence_ids"]:
        issue["evidence_ids"].append(doc["evidence_id"])
        tx.results["results"][issue["unit_id"]]["evidence_ids"].append(doc["evidence_id"])
    tx.touch("issues")


def _find_issue(tx, issue_id):
    issue = next((i for i in tx.issues["issues"] if i["issue_id"] == issue_id), None)
    if issue is None:
        raise GateError("unknown issue %s" % issue_id)
    return issue


def evidence_record(ws, issue_id, input_path):
    """Always CANDIDATE: only evidence-validate (independent evidence-review receipt) can validate it."""
    ws.require_initialized()
    check_fresh(ws)
    sub = _read_inbox(ws, input_path)
    k = schemas._Chk(sub, "evidence-submission")
    if not k.ok_dict():
        raise SchemaError("bad evidence", errors=k.errs)
    kind = k.field("kind", (str,), enum=ENUMS["evidence_kind"])
    exact = k.field("exactness", (str,), enum=ENUMS["evidence_exactness"])
    k.field("claim", (str,), nonempty=True)
    k.field("failure_certificate", (dict,))
    k.unknown(["kind", "exactness", "claim", "failure_certificate"])
    schemas.raise_if(k.errs, "evidence-submission")
    with ws.tx() as tx:
        issue = _find_issue(tx, issue_id)
        doc = {"schema_version": "2.0", "evidence_id": tx.alloc("E"), "issue_id": issue_id, "kind": kind,
               "exactness": exact, "claim": sub["claim"], "failure_certificate": sub["failure_certificate"],
               "execution_receipt": None, "status": "CANDIDATE", "validated_by_call": None,
               "recorded_event_seq": tx.results["event_head"] + 1}
        _finish_evidence(tx, issue, doc)
        ev = tx.commit("evidence_record", "evidence", doc["evidence_id"], detail={"issue_id": issue_id})
    return {"evidence_id": doc["evidence_id"], "status": "CANDIDATE", "event_head": ev["seq"],
            "next": "review-begin --role evidence-review --unit-id %s --evidence-id %s ; then review-complete ; "
                    "then evidence-validate --evidence-id %s --review-call RV-..." % (
                        issue["unit_id"], doc["evidence_id"], doc["evidence_id"])}


def _ref_resolves(tx, ref, unit_id):
    if schemas.ID_RE["unit"].match(ref):
        return ref == unit_id and ref in tx.results["results"]
    if schemas.ID_RE["statement"].match(ref):
        return ref == tx.results["results"][unit_id]["source_statement_id"]
    return False


def evidence_validate(ws, evidence_id, review_call):
    ws.require_initialized()
    check_fresh(ws)
    with ws.tx() as tx:
        ev = ws.read_json("evidence", evidence_id=evidence_id)
        if ev is None:
            raise GateError("unknown evidence %s" % evidence_id)
        issue = _find_issue(tx, ev["issue_id"])
        c = tx.calls["calls"].get(review_call)
        if (c is None or c["role"] != "evidence-review" or c["state"] != "RETURNED"
                or c.get("trace_status") != "SELF_ATTESTED_TRACE_BOUND" or c.get("superseded_by")):
            raise GateError("evidence-validate needs a RETURNED, trace-bound evidence-review call (independent "
                            "reviewer receipt)")
        if c["evidence_id"] != evidence_id or c["unit_id"] != issue["unit_id"]:
            raise GateError("the review call examined a different evidence/unit")
        if sha256_bytes(ws.p("evidence", evidence_id=evidence_id).read_bytes()) != c["evidence_sha256"]:
            raise GateError("the evidence record changed after the reviewer saw it")
        chk = c.get("evidence_check") or {}
        st = ws.read_json("statement", unit_id=issue["unit_id"])
        if c.get("reviewer_verdict") != "ACCEPT" or chk.get("witness_satisfies_hypotheses") is not True:
            raise GateError("the reviewer did not confirm the witness (verdict %s)" % c.get("reviewer_verdict"))
        if chk.get("statement_sha256") != st["verbatim_sha256"]:
            raise GateError("the reviewer confirmed against a different statement hash")
        if ev["kind"] not in ENUMS["s0s1_allowed_evidence_kind"] or ev["exactness"] != "EXACT":
            raise GateError("only exact evidence of an allowed kind can be VALIDATED (%s)"
                            % ", ".join(ENUMS["s0s1_allowed_evidence_kind"]))
        cert, rc = ev.get("failure_certificate"), ev.get("execution_receipt")
        if cert is not None:
            refs = cert.get("source_refs") or []
            if not refs:
                raise GateError("certificate source_refs must name the statement/unit it concerns")
            bad = [r for r in refs if not _ref_resolves(tx, r, issue["unit_id"])]
            if bad:
                raise GateError("source_refs do not resolve to the real unit/statement: %s" % bad)
        if rc is not None and (rc["timed_out"] or rc["exit_code"] != 0 or rc["numeric_mode"] not in
                               ENUMS["exact_numeric_modes"]):
            raise GateError("execution receipt is not a clean exact run")
        ev["status"], ev["validated_by_call"] = "VALIDATED", review_call
        _finish_evidence(tx, issue, ev)
        ev2 = tx.commit("evidence_validate", "evidence", evidence_id, detail={"review_call": review_call})
    return {"evidence_id": evidence_id, "status": "VALIDATED", "validated_by_call": review_call,
            "event_head": ev2["seq"]}


# ---- isolated execution
def _rmtree(path):
    def onerr(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=onerr)


def _tree_state(ws):
    """path -> bytes for every file an evidence script must not touch (sources, audit/ tree, export)."""
    files = {}
    paths = []
    m = ws.read_json("frozen_manifest")
    for f in (m or {}).get("source_files", []):
        paths.append(ws.abs_of(f["path"]))
    audit = ws.p("audit_root")
    if audit.exists():
        paths += [f for f in audit.rglob("*") if f.is_file()]
    paths.append(ws.p("paper_audit_export"))
    for f in paths:
        if f.name.endswith(".lock") or ".tmp." in f.name:
            continue
        try:
            files[str(f.resolve())] = f.read_bytes() if f.exists() else None
        except OSError:
            files[str(f.resolve())] = None
    return files


def _script_env(work):
    env = {"PYTHONIOENCODING": "utf-8", "TEMP": str(work), "TMP": str(work), "HOME": str(work)}
    if os.name == "nt":
        root = os.environ.get("SystemRoot", "C:\\Windows")
        env["SystemRoot"] = root
        env["PATH"] = root + "\\System32"
    else:
        env["PATH"] = "/usr/bin:/bin"
    return env


def evidence_run(ws, issue_id, script, timeout_seconds, numeric_mode="FLOAT", kind="COUNTEREXAMPLE_EXACT",
                 claim="counterexample script", approved_script_sha256=None):
    """Run an LLM-written script in an isolated temp dir with read-only copies of the inputs. There is NO OS
    sandbox on Windows: the claim is limited to (a) temp-dir cwd + read-only copies + scrubbed environment and
    (b) a before/after hash comparison of every source/authority file; any change discards the run (and the
    changed files are restored from memory)."""
    ws.require_initialized()
    check_fresh(ws)
    script = Path(script)
    if not script.is_absolute() or not script.is_file():
        raise UsageError("--script must be an existing absolute path")
    if numeric_mode not in ENUMS["numeric_mode"]:
        raise UsageError("bad --numeric-mode")
    if kind not in ENUMS["evidence_kind"]:
        raise UsageError("bad --kind")
    sbytes = script.read_bytes()
    script_hash = sha256_bytes(sbytes)
    approved = None
    if approved_script_sha256:
        approved = approved_script_sha256 if approved_script_sha256.startswith("sha256:") else (
            "sha256:" + approved_script_sha256)
        if approved != script_hash:
            raise UsageError("--approved-script-sha256 does not match the script (%s)" % script_hash)
    if (ws.read_json("run") or {}).get("assurance") == "submission" and not approved:
        raise GateError("evidence-run is refused under assurance=submission without a human-approved script: a "
                        "script runs with no OS sandbox. Have a human read it, then pass --approved-script-sha256 "
                        "%s (the hash is the approval; this is an attestation, not isolation)" % script_hash)
    with ws.lock():
        issue0 = next((i for i in ws.load("issues")["issues"] if i["issue_id"] == issue_id), None)
        if issue0 is None:
            raise GateError("unknown issue %s" % issue_id)
        before = _tree_state(ws)
        can_restore = sum(len(b or b"") for b in before.values()) <= SNAPSHOT_RESTORE_CAP
        tmp = Path(tempfile.mkdtemp(prefix="pa_evrun_")).resolve()
        copied = []
        try:
            inputs = tmp / "inputs"
            inputs.mkdir()
            srcs = [ws.p("statement", unit_id=issue0["unit_id"])]
            m = ws.read_json("frozen_manifest")
            srcs += [ws.abs_of(f["path"]) for f in (m or {}).get("source_files", [])]
            for n, src in enumerate(srcs):
                if src.is_file():
                    dst = inputs / ("%02d_%s" % (n, src.name))
                    shutil.copyfile(src, dst)
                    os.chmod(dst, stat.S_IREAD)
                    copied.append(dst.name)
            work = tmp / "work"
            work.mkdir()
            sp = work / "counterexample.py"
            sp.write_bytes(sbytes)
            started = now_iso()
            t0 = time.monotonic()
            timed_out = False
            try:
                proc = subprocess.run([sys.executable, "-I", "-X", "utf8", str(sp)], cwd=str(work),
                                      env=_script_env(work), capture_output=True, timeout=timeout_seconds)
                out, err, code = proc.stdout, proc.stderr, proc.returncode
            except subprocess.TimeoutExpired as exc:
                timed_out, out, err, code = True, exc.stdout or b"", exc.stderr or b"", -1
            finished = now_iso()
        finally:
            _rmtree(tmp)
        after = _tree_state(ws)
        changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
        if changed:
            restored = can_restore
            if can_restore:
                for p in changed:
                    try:
                        if before.get(p) is None:
                            if Path(p).exists():
                                Path(p).unlink()
                        else:
                            Path(p).write_bytes(before[p])
                    except OSError:
                        restored = False
            raise GateError("evidence script modified workspace files; run discarded%s: %s" % (
                " (files restored from memory)" if restored else " (RESTORE FAILED: run validate)",
                [Path(p).name for p in changed][:10]), changed=[p for p in changed][:20])
        exact = "EXACT" if numeric_mode in ENUMS["exact_numeric_modes"] else (
            "RANDOM" if numeric_mode == "RANDOM" else "NUMERIC")
        with ws.tx() as tx:
            issue = _find_issue(tx, issue_id)
            eid = tx.alloc("E")
            tx.write_bytes("evidence_script", sbytes, evidence_id=eid)
            tx.write_bytes("evidence_stdout", out, evidence_id=eid)
            tx.write_bytes("evidence_stderr", err, evidence_id=eid)
            receipt = {
                "command": [Path(sys.executable).as_posix(), "-I", "-X", "utf8",
                            ws.p("evidence_script", evidence_id=eid).as_posix()],
                "invoked_via": "uv run python", "cwd": "<temp dir, removed>", "started_at": started,
                "finished_at": finished, "exit_code": int(code), "timed_out": timed_out,
                "duration_ms": int((time.monotonic() - t0) * 1000), "stdout_sha256": sha256_bytes(out),
                "stderr_sha256": sha256_bytes(err), "script_sha256": sha256_bytes(sbytes),
                "numeric_mode": numeric_mode, "approved_script_sha256": approved, "human_approved": bool(approved),
                "isolation": {"mode": "tempdir+readonly-copies+hash-compare", "os_sandbox": False,
                              "claim": "no OS sandbox on Windows: the script could still read/write outside the "
                                       "workspace or use the network; only workspace tampering is detected",
                              "input_copies": copied, "files_hashed": len(before),
                              "tree_sha256_before": canonical_sha256({p: sha256_bytes(b or b"")
                                                                      for p, b in before.items()}),
                              "tree_sha256_after": canonical_sha256({p: sha256_bytes(b or b"")
                                                                     for p, b in after.items()})}}
            tx.write_json("evidence_receipt", receipt, evidence_id=eid)
            doc = {"schema_version": "2.0", "evidence_id": eid, "issue_id": issue_id, "kind": kind,
                   "exactness": exact, "claim": claim, "failure_certificate": None, "execution_receipt": receipt,
                   "status": "CANDIDATE", "validated_by_call": None,
                   "recorded_event_seq": tx.results["event_head"] + 1}
            _finish_evidence(tx, issue, doc)
            ev = tx.commit("evidence_run", "evidence", eid, detail={"issue_id": issue_id, "exit_code": int(code)})
    return {"evidence_id": eid, "status": "CANDIDATE", "exit_code": int(code), "timed_out": timed_out,
            "exactness": exact, "isolation": "tempdir+readonly-copies+hash-compare (no OS sandbox)",
            "event_head": ev["seq"],
            "next": "review-begin --role evidence-review --unit-id %s --evidence-id %s ; review-complete ; "
                    "evidence-validate" % (issue["unit_id"], eid)}
