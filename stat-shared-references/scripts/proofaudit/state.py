"""State machine, derived per-result verdicts, global verdict (plan 1.11)."""
from .codec import sha256_text
from .errors import GateError
from .registry import ENUMS

TRACE_BOUND = "SELF_ATTESTED_TRACE_BOUND"

TRANSITIONS = {
    "DISCOVERED": {"STATEMENT_FROZEN"},
    "STATEMENT_FROZEN": {"GATE_PENDING"},
    "GATE_PENDING": {"GATE_PASSED", "GATE_REJECTED", "UNFINISHED"},
    "GATE_REJECTED": {"STATEMENT_FROZEN"},
    "GATE_PASSED": {"CHECKING"},
    "CHECKING": {"CHECKED", "UNFINISHED"},
    "CHECKED": {"REVIEW_PENDING", "FINALIZED", "UNFINISHED"},  # CHECKED->FINALIZED only under assurance=draft
    "REVIEW_PENDING": {"REVIEWED", "REVIEW_TIMEOUT", "UNFINISHED"},
    "REVIEW_TIMEOUT": {"REVIEW_PENDING", "UNFINISHED"},
    "REVIEWED": {"FINALIZED", "CHECKING", "UNFINISHED", "REVIEW_PENDING"},  # ->REVIEW_PENDING: re-audit only
    "FINALIZED": {"SUPERSEDED"},
    "UNFINISHED": {"CHECKING", "STATEMENT_FROZEN"},
    # STALE -> GATE_PASSED only through `advance` when the statement and its passed gate are unchanged (core.advance)
    "STALE": {"STATEMENT_FROZEN", "GATE_PASSED"},
    "SUPERSEDED": set(),
}
# any non-superseded state may move to STALE
for _s in list(TRANSITIONS):
    if _s != "SUPERSEDED":
        TRANSITIONS[_s] = TRANSITIONS[_s] | {"STALE"}
TRANSITIONS["STALE"] = TRANSITIONS["STALE"] - {"STALE"}

# States a caller may request with `advance`; all others are reached only by the dedicated commands.
ADVANCE_TARGETS = {"CHECKING", "CHECKED", "UNFINISHED", "STATEMENT_FROZEN", "STALE", "GATE_PASSED"}

_ws = set(ENUMS["workflow_state"])
assert set(TRANSITIONS) == _ws, "state table out of sync with enums.json"


def check_transition(frm, to):
    if frm not in TRANSITIONS:
        raise GateError("unknown state %r" % frm, from_state=frm, to_state=to)
    if to not in TRANSITIONS[frm]:
        raise GateError("illegal transition %s -> %s" % (frm, to), from_state=frm, to_state=to,
                        allowed=sorted(TRANSITIONS[frm]))


def request_seq(calls, call):
    """Event seq of the request a call answers: a correction repeats its root request, so "begun after X" is measured
    from the root of the correction chain (also for corrections recorded before they inherited it)."""
    seq, seen, c = call.get("created_event_seq") or 0, set(), call
    while c.get("correction_of") and c["correction_of"] not in seen:
        seen.add(c["correction_of"])
        c = calls.get(c["correction_of"]) or {}
        seq = min(seq, c.get("created_event_seq") or seq)
    return seq


def blocking_calls(calls_doc, unit_id=None, roles=None):
    out = []
    for cid, c in sorted(calls_doc.get("calls", {}).items()):
        if c.get("superseded_by"):
            continue
        if c["state"] not in ENUMS["review_blocking_states"] and not (
                c["state"] != "RETURNED" and c.get("error_code") in ENUMS["review_blocking_error_codes"]):
            continue
        if unit_id is not None and c.get("unit_id") != unit_id:
            continue
        if roles and c.get("role") not in roles:
            continue
        out.append(c)
    return out


def is_open(issue):
    return issue["state"] in ENUMS["open_issue_states"]


def is_hi(issue):
    return issue["severity"] in ("S0", "S1")


def main_ids(results_doc, run=None):
    """Main results: auto-detected theorems (RESULTS.main_result_ids) plus explicit run.main_labels that resolve to
    live auditable units."""
    out = set(results_doc.get("main_result_ids") or [])
    labels = set((run or {}).get("main_labels") or [])
    if labels:
        for u, r in results_doc.get("results", {}).items():
            if r.get("auditable") and r.get("label") in labels and r.get("workflow_state") != "SUPERSEDED":
                out.add(u)
    return sorted(out)


def input_receipt_ok(inp, calls_doc, need=None):
    """True when the input carries an input-check receipt that still verifies: it names this consumer unit and
    input id, binds the CURRENT input statement hash, status VALIDATED, and points at a RETURNED, non-superseded,
    SELF_ATTESTED_TRACE_BOUND ACCEPT input-review call whose echoed input_check says the same. Failure evidence
    or any other review never counts. need='INDEPENDENTLY_CHECKED' additionally demands check_level INDEPENDENT."""
    want = sha256_text(inp["statement"])
    for r in inp.get("check_receipts") or []:
        if (r.get("consumer_unit_id") != inp.get("consumer_unit_id") or r.get("input_id") != inp.get("input_id")
                or r.get("statement_sha256") != want or r.get("status") != "VALIDATED"
                or not r.get("source_locator")):
            continue
        c = calls_doc.get("calls", {}).get(r.get("review_call_id") or "")
        if (not c or c.get("role") != "input-review" or c.get("state") != "RETURNED" or c.get("superseded_by")
                or c.get("trace_status") != TRACE_BOUND or c.get("reviewer_verdict") != "ACCEPT"
                or c.get("input_id") != inp.get("input_id") or c.get("unit_id") != inp.get("consumer_unit_id")):
            continue
        ic = c.get("input_check") or {}
        if (ic.get("input_id") != inp.get("input_id") or ic.get("statement_sha256") != want
                or ic.get("status") != "VALIDATED" or ic.get("source_locator") != r.get("source_locator")):
            continue
        if need == "INDEPENDENTLY_CHECKED" and not (r.get("check_level") == "INDEPENDENT"
                                                    and ic.get("check_level") == "INDEPENDENT"):
            continue
        return True
    return False


def compute_summary(results_doc):
    s = {"total": 0, "finalized": 0, "audit_pass": 0, "conditional": 0, "issue_recorded": 0,
         "unfinished": 0, "pending": 0}
    for r in results_doc.get("results", {}).values():
        if not r.get("auditable") or r.get("workflow_state") == "SUPERSEDED":
            continue
        s["total"] += 1
        v = r.get("verdict")
        if r.get("workflow_state") == "FINALIZED" and v:
            s["finalized"] += 1
            if v == "AUDIT_PASS":
                s["audit_pass"] += 1
            elif v == "AUDIT_PASS_CONDITIONAL":
                s["conditional"] += 1
            elif v == "ISSUE_RECORDED":
                s["issue_recorded"] += 1
            else:
                s["unfinished"] += 1
        elif v == "UNFINISHED" or r.get("workflow_state") == "UNFINISHED":
            s["unfinished"] += 1
        else:
            s["pending"] += 1
    return s


def derive_result_verdict(unit_id, results_doc, issues_doc, inputs_doc, calls_doc, assurance="submission"):
    """Return (verdict, reasons). Never taken from an LLM."""
    res = results_doc["results"][unit_id]
    reasons = []
    if res.get("stale") or res.get("workflow_state") == "STALE":
        return "UNFINISHED", ["stale"]
    if blocking_calls(calls_doc, unit_id):
        return "UNFINISHED", ["review_call_blocking"]
    my_issues = [i for i in issues_doc["issues"] if i["unit_id"] == unit_id and is_open(i)]
    if any(i["state"] == "CONFIRMED" and is_hi(i) for i in my_issues):
        return "ISSUE_RECORDED", ["confirmed_s0_s1"]
    my_inputs = [i for i in inputs_doc["inputs"] if i["consumer_unit_id"] == unit_id]
    if any(i["verification_status"] == "REFUTED" for i in my_inputs):
        return "ISSUE_RECORDED", ["refuted_input"]
    if any(i["state"] == "FIXED_PENDING_REAUDIT" for i in my_issues):
        reasons.append("fixed_pending_reaudit")
    if any(i["state"] not in ("CONFIRMED", "FIXED_PENDING_REAUDIT") and is_hi(i) for i in my_issues):
        reasons.append("unresolved_s0_s1_candidate")
    if any(i["verification_status"] == "PENDING" or i["provenance"] == "PENDING_PREDECESSOR_CLAUSE"
           for i in my_inputs):
        reasons.append("pending_input")
    if reasons:
        return "UNFINISHED", reasons
    cond = []
    for i in my_inputs:
        if i["provenance"] == "UPSTREAM_ISSUE_CLAUSE":
            cond.append("upstream_issue_clause:" + i["input_id"])
        elif i.get("load_bearing") and (
                i["verification_status"] not in ENUMS["verification_satisfying_pass"]
                or not input_receipt_ok(i, calls_doc, i["verification_status"])):
            cond.append("unchecked_load_bearing_input:" + i["input_id"])
    for dep in res.get("dependency_ids", []):
        d = results_doc["results"].get(dep)
        if d is None or not d.get("auditable"):
            continue
        if d.get("verdict") != "AUDIT_PASS":
            cond.append("dependency_not_pass:" + dep)
    if res.get("local_check_status") == "CONDITIONALLY_VERIFIED":
        cond.append("local_check_conditional")
    if not res.get("gate_trace_bound"):
        cond.append("statement_gate_not_trace_bound")
    if not res.get("reviewed"):
        cond.append("no_accepted_cross_model_review")
    if cond:
        return "AUDIT_PASS_CONDITIONAL", cond
    return "AUDIT_PASS", []


def derive_global_verdict(results_doc, issues_doc, calls_doc):
    """Return (verdict, reason_code, reasons). Conditional results export as WARN."""
    live = [r for r in results_doc.get("results", {}).values()
            if r.get("auditable") and r.get("workflow_state") != "SUPERSEDED"]
    if not live:
        return "NOT_APPLICABLE", "no_theorem_like_results", []
    calls = [c for c in calls_doc.get("calls", {}).values() if not c.get("superseded_by")]
    bad = [c["call_id"] for c in calls if c["state"] in ("TIMEOUT", "ERROR")]
    if bad:
        return "ERROR", "review_timeout_or_error", bad
    pend = [c["call_id"] for c in calls if c["state"] == "PENDING"]
    unfinished = [u for u, r in results_doc["results"].items()
                  if r.get("auditable") and r.get("workflow_state") != "SUPERSEDED"
                  and not (r.get("workflow_state") == "FINALIZED" and r.get("verdict") in
                           ("AUDIT_PASS", "AUDIT_PASS_CONDITIONAL", "ISSUE_RECORDED"))]
    if pend or unfinished:
        return "BLOCKED", "review_pending" if pend else "unfinished_results", pend + unfinished
    open_issues = [i for i in issues_doc["issues"] if is_open(i)]
    hi = [i["issue_id"] for i in open_issues if is_hi(i)]
    recorded = [u for u, r in results_doc["results"].items() if r.get("verdict") == "ISSUE_RECORDED"
                and r.get("auditable") and r.get("workflow_state") == "FINALIZED"]
    if hi or recorded:
        return "FAIL", "open_s0_s1", hi + recorded
    cond = [u for u, r in results_doc["results"].items() if r.get("verdict") == "AUDIT_PASS_CONDITIONAL"
            and r.get("auditable") and r.get("workflow_state") == "FINALIZED"]
    if cond:
        return "WARN", "conditional_inputs", cond
    if open_issues:
        return "WARN", "open_s2_s3", [i["issue_id"] for i in open_issues]
    return "PASS", "all_audit_pass", []
