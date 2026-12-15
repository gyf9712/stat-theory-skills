"""advance, status, resume, validate, replay, lint-skills."""
import subprocess
import sys
from pathlib import Path

from . import localcheck, schemas
from .codec import canonical_sha256, parse_json_strict, sha256_bytes
from .errors import GateError, StaleError, UsageError, WaitError
from .freeze import SCRIPTS_DIR, check_fresh
from .registry import ENUMS
from .store import UNANCHORED_NOTE
from .tex_index import statement_context_sha
from .state import (ADVANCE_TARGETS, blocking_calls, check_transition, derive_result_verdict, input_receipt_ok,
                    is_open, main_ids)


# ---------------------------------------------------------------- run options (anchor policy, main labels)
def set_run_options(ws, anchor_required=False, main_labels=None, anchor_waived=False):
    """Record init-time options in run.json: `anchor_required` (mutating commands then refuse without an external
    anchor; submission gates demand a current anchor) and explicit `main_labels` (resolved at freeze)."""
    ws.require_initialized()
    labels = sorted({str(x).strip() for x in (main_labels or []) if str(x).strip()})
    if anchor_required and not ws.anchor:
        raise UsageError("--anchor-required needs an anchor path: pass --anchor ABS or set PROOFAUDIT_ANCHOR")
    with ws.tx() as tx:
        run = tx.run
        if anchor_required:
            run["anchor_required"] = True
        if anchor_waived:
            run["anchor_waived"] = True
        if labels:
            run["main_labels"] = sorted(set(run.get("main_labels") or []) | set(labels))
        tx.touch("run")
        ev = tx.commit("set_run_options", detail={"anchor_required": bool(run.get("anchor_required")),
                                                  "anchor_waived": bool(run.get("anchor_waived")),
                                                  "main_labels": run.get("main_labels", [])})
    return {"anchor_required": bool(run.get("anchor_required")), "anchor_waived": bool(run.get("anchor_waived")),
            "main_labels": run.get("main_labels", []), "event_head": ev["seq"]}


def apply_main_labels(ws, add=None):
    """Union the explicit main labels (stored in run.main_labels plus `add`) into RESULTS.main_result_ids after a
    freeze. A label given NOW (`add`) must name a live auditable unit or the command fails (nothing persisted);
    stored labels that no longer resolve are reported in `unresolved` and ignored."""
    ws.require_initialized()
    add = sorted({str(x).strip() for x in (add or []) if str(x).strip()})
    with ws.tx() as tx:
        run, results = tx.run, tx.results
        by_label = {}
        for u, r in results["results"].items():
            if r.get("workflow_state") != "SUPERSEDED" and r.get("label"):
                by_label.setdefault(r["label"], []).append(u)

        def resolves(label):
            return label in by_label and all(results["results"][u]["auditable"] for u in by_label[label])

        bad = [l for l in add if not resolves(l)]
        if bad:
            raise GateError("--main-label %s does not name an auditable (theorem-like) unit in the frozen sources "
                            "(known labels: %s)" % (bad, sorted(l for l in by_label if resolves(l))[:20]),
                            unresolved=bad)
        labels = sorted(set(run.get("main_labels") or []) | set(add))
        ok = [l for l in labels if resolves(l)]
        unresolved = [l for l in labels if not resolves(l)]
        ids = sorted(set(results.get("main_result_ids") or []) | {u for l in ok for u in by_label[l]})
        if labels == (run.get("main_labels") or []) and ids == (results.get("main_result_ids") or []):
            return {"main_labels": labels, "main_result_ids": ids, "unresolved": unresolved, "changed": False}
        run["main_labels"] = labels
        results["main_result_ids"] = ids
        tx.touch("run")
        from .findings import recompute_impacts
        impact = recompute_impacts(tx, "main labels %s" % labels)       # R4 #2: severities follow the main set
        ev = tx.commit("set_main_labels", detail={"main_labels": labels, "main_result_ids": ids,
                                                  "impact_changes": impact})
    return {"main_labels": labels, "main_result_ids": ids, "unresolved": unresolved, "changed": True,
            "impact_changes": impact, "event_head": ev["seq"]}


def _unapproved_evidence_runs(ws):
    """Evidence-run receipts (every evidence record that carries an execution receipt, plus every receipt.json on
    disk) whose script a human did not approve."""
    bad = set()
    root = ws.p("evidence", evidence_id="E-0000").parent.parent
    if root.exists():
        for d in sorted(x for x in root.iterdir() if x.is_dir()):
            rp = d / "receipt.json"
            if rp.exists():
                try:
                    r = parse_json_strict(rp.read_bytes())
                except ValueError:
                    bad.add(d.name)
                    continue
                if r.get("human_approved") is not True:
                    bad.add(d.name)
            ep = d / "evidence.json"
            if ep.exists():
                try:
                    ev = parse_json_strict(ep.read_bytes())
                except ValueError:
                    bad.add(d.name)
                    continue
                rc = ev.get("execution_receipt")
                if rc is not None and rc.get("human_approved") is not True:
                    bad.add(d.name)
    return sorted(bad)


def _complete_submission_policy(ws, tx, run, accept_no_anchor):
    """`set-assurance --to submission` on an already-submission run: re-scan the evidence receipts and the main
    ids, then complete a MISSING anchor policy (a crash or older tool left neither anchor_required nor
    anchor_waived) or switch a waiver to a real anchor. An anchor is never downgraded to a waiver."""
    bad = _unapproved_evidence_runs(ws)
    if bad:
        raise GateError("set-assurance --to submission refused: evidence-run receipt(s) %s were not "
                        "human-approved (a script runs with no OS sandbox)" % bad, unapproved_evidence=bad)
    live = [u for u, r in tx.results["results"].items() if r.get("auditable") and r.get("workflow_state") != "SUPERSEDED"]
    if live and not main_ids(tx.results, run):
        raise GateError("set-assurance --to submission refused: no main results are registered (theorem "
                        "environments in the main file, or freeze --main-label)")
    had_anchor, had_waiver = bool(run.get("anchor_required")), bool(run.get("anchor_waived"))
    if had_anchor and accept_no_anchor:
        raise GateError("this submission run already requires an external anchor; it cannot be downgraded to "
                        "--accept-no-anchor")
    action = None
    if ws.anchor and not had_anchor:
        run["anchor_required"] = True
        run.pop("anchor_waived", None)
        action = "switched_waiver_to_anchor" if had_waiver else "completed_anchor_policy"
    elif accept_no_anchor and not had_waiver:
        run["anchor_waived"] = True
        action = "completed_anchor_policy"
    elif not had_anchor and not had_waiver:
        raise UsageError("this submission run has neither anchor_required nor anchor_waived: pass --anchor ABS "
                         "(or PROOFAUDIT_ANCHOR), or --accept-no-anchor, to complete the policy")
    if action is None:
        return {"assurance": "submission", "changed": False, "anchor_required": bool(run.get("anchor_required")),
                "anchor_waived": bool(run.get("anchor_waived")), "event_head": tx.results["event_head"]}
    run.setdefault("assurance_history", []).append({"from": "submission", "to": "submission", "action": action,
                                                    "event_seq": tx.results["event_head"] + 1,
                                                    "anchor": bool(ws.anchor)})
    tx.touch("run")
    ev = tx.commit("set_assurance", detail={"from": "submission", "to": "submission", "policy": action,
                                            "anchor": bool(ws.anchor), "anchor_waived": bool(run.get("anchor_waived"))})
    return {"assurance": "submission", "changed": True, "policy": action,
            "anchor_required": bool(run.get("anchor_required")), "anchor_waived": bool(run.get("anchor_waived")),
            "event_head": ev["seq"]}


def set_assurance(ws, to, accept_no_anchor=False):
    """Upgrade the run draft -> submission in ONE transaction (the only way; finalize-audit --assurance can never
    exceed the run's level). Needs an external anchor (the global --anchor / PROOFAUDIT_ANCHOR) OR the explicit
    --accept-no-anchor waiver, and refuses when any evidence-run receipt of the history lacks human approval."""
    ws.require_initialized()
    if to != "submission":
        raise UsageError("--to must be 'submission' (assurance is only ever raised; start a new audit to lower it)")
    if accept_no_anchor and ws.anchor:
        raise UsageError("--accept-no-anchor contradicts --anchor / PROOFAUDIT_ANCHOR: drop one of them")
    if not accept_no_anchor and not ws.anchor:
        raise UsageError("set-assurance --to submission needs an external anchor: pass --anchor ABS (a file OUTSIDE "
                         "the workspace) or set PROOFAUDIT_ANCHOR; to run without one pass --accept-no-anchor "
                         "(recorded as anchor_waived; the audit then detects accidental/naive edits only)")
    check_fresh(ws)
    with ws.tx() as tx:
        run = tx.run
        if run.get("assurance") == "submission":
            return _complete_submission_policy(ws, tx, run, accept_no_anchor)
        bad = _unapproved_evidence_runs(ws)
        if bad:
            raise GateError("set-assurance --to submission refused: evidence-run receipt(s) %s were not "
                            "human-approved (a script runs with no OS sandbox). A submission audit cannot consume "
                            "them; remove the issue evidence by re-auditing under a new workspace" % bad,
                            unapproved_evidence=bad)
        live = [u for u, r in tx.results["results"].items()
                if r.get("auditable") and r.get("workflow_state") != "SUPERSEDED"]
        if live and not main_ids(tx.results, run):
            raise GateError("set-assurance --to submission refused: no main results are registered (theorem "
                            "environments in the main file, or freeze --main-label)")
        frm = run.get("assurance")
        run["assurance"] = "submission"
        tx.results["assurance"] = "submission"
        if ws.anchor:
            run["anchor_required"] = True
            run.pop("anchor_waived", None)
        else:
            run["anchor_waived"] = True
        run.setdefault("assurance_history", []).append({"from": frm, "to": "submission",
                                                        "event_seq": tx.results["event_head"] + 1,
                                                        "anchor": bool(ws.anchor)})
        tx.touch("run")
        ev = tx.commit("set_assurance", detail={"from": frm, "to": "submission", "anchor": bool(ws.anchor),
                                                "anchor_waived": bool(run.get("anchor_waived"))})
    return {"assurance": "submission", "changed": True, "from": frm, "anchor_required": bool(run.get("anchor_required")),
            "anchor_waived": bool(run.get("anchor_waived")), "event_head": ev["seq"]}


def refreeze_pending(ws):
    """Seq of the last semantic repair_integrity event when no freeze followed it, else 0."""
    last_sem, frozen = 0, 0
    for e in ws.read_events():
        if e.get("action") == "repair_integrity" and (e.get("detail") or {}).get("semantic"):
            last_sem, frozen = e["seq"], 0
        elif e.get("action") == "freeze" and last_sem and e["seq"] > last_sem:
            frozen = e["seq"]
    return last_sem if last_sem and not frozen else 0


STATEMENT_STALE_CAUSES = ("macro_or_definition_used_in_statement_changed", "stale_all",
                          "statement_cites_a_label_inside_a_changed_proof")


def _check_gate_carry_over(ws, tx, unit_id, res):
    """STALE -> GATE_PASSED keeps the statement gate of a unit whose statement did not change (it went stale for its
    proof or its dependencies). Allowed only when the gate PASSED on exactly the current verbatim text and canonical
    object, through a returned trace-bound review, and no stale cause touches the statement's meaning."""
    if res["workflow_state"] != "STALE":
        raise GateError("GATE_PASSED is reachable through advance only from STALE (gate carry-over); otherwise "
                        "run the statement-gate review")
    st = ws.read_json("statement", unit_id=unit_id)
    g = (st or {}).get("gate") or {}
    c = tx.calls["calls"].get(g.get("review_call_id") or "")
    why = res.get("stale_reason") or ""
    probs = []
    if g.get("status") != "PASSED":
        probs.append("the statement gate is %s, not PASSED" % g.get("status"))
    if g.get("reviewed_verbatim_sha256") != st.get("verbatim_sha256"):
        probs.append("the gate reviewed a different statement text")
    if not st.get("canonical_sha256") or g.get("reviewed_statement_sha256") != st.get("canonical_sha256"):
        probs.append("the gate reviewed a different canonical object")
    if (c is None or c.get("role") != "statement-gate" or c.get("state") != "RETURNED"
            or c.get("reviewer_verdict") != "ACCEPT" or c.get("trace_status") != "SELF_ATTESTED_TRACE_BOUND"
            or c.get("superseded_by")):
        probs.append("the gate call is not a returned, trace-bound ACCEPT")
    now = statement_context_sha((ws.read_json("frozen_manifest") or {}).get("fingerprints"), tx.doc("graph"),
                                tx.doc("semantic_edges"), unit_id)
    if not g.get("context_sha256") or now is None:
        probs.append("the gate did not record the statement context (reviewed before this check existed)")
    elif g["context_sha256"] != now:
        probs.append("an assumption, definition, referenced result, macro or preamble the statement rests on "
                     "changed since the gate review")
    hit = [w for w in STATEMENT_STALE_CAUSES if w in why]
    if hit:
        probs.append("the unit went stale for a statement-level cause (%s)" % ", ".join(hit))
    if probs:
        raise GateError("gate carry-over refused for %s: %s; advance to STATEMENT_FROZEN and re-run the gate"
                        % (unit_id, "; ".join(probs)), unmet=probs)


def advance(ws, unit_id, to):
    ws.require_initialized()
    if to not in ENUMS["workflow_state"]:
        raise UsageError("unknown state %r" % to)
    if to != "STALE":
        check_fresh(ws)
    with ws.tx() as tx:
        res = tx.results["results"].get(unit_id)
        if res is None:
            raise GateError("unknown unit %s" % unit_id)
        if not res["auditable"]:
            raise GateError("unit %s is not an auditable result" % unit_id)
        frm = res["workflow_state"]
        if to not in ADVANCE_TARGETS:
            raise GateError("state %s is reachable only through its dedicated command (review-begin/-complete/"
                            "-timeout, finalize-result, freeze)" % to, from_state=frm, to_state=to)
        check_transition(frm, to)
        if frm == "STALE" and to in ("STATEMENT_FROZEN", "CHECKING", "GATE_PASSED"):
            pend = refreeze_pending(ws)
            if pend:
                raise GateError("repair_integrity event %d re-baselined a semantic authority file: run freeze "
                                "--new-revision BEFORE re-advancing %s (order: repair -> freeze -> review -> "
                                "finalize)" % (pend, unit_id), semantic_repair_event=pend)
        if to == "CHECKING" and blocking_calls(tx.calls, unit_id):
            raise GateError("blocking review call exists for %s" % unit_id)
        if to == "CHECKED":
            probs = localcheck.problems(ws, tx.results, tx.doc("graph"), tx.issues, tx.inputs, unit_id)
            if probs:
                raise GateError("CHECKING -> CHECKED needs a valid local check (record --kind local-check): %s"
                                % "; ".join(probs), unmet=probs)
            res["local_check_status"] = ws.read_json("local_check", unit_id=unit_id)["verification_status"]
        if to == "STATEMENT_FROZEN" and frm == "GATE_REJECTED":
            raise GateError("record a corrected canonical object instead (record --kind statement-gate)")
        if to == "GATE_PASSED":
            _check_gate_carry_over(ws, tx, unit_id, res)
            res["stale"] = False
            res["local_check_status"] = None
        if frm == "STALE" and to == "STATEMENT_FROZEN":
            res["stale"] = False
            res["gate_trace_bound"], res["local_check_status"] = False, None
            st = ws.read_json("statement", unit_id=unit_id)
            st["gate"] = {"status": "UNREVIEWED", "review_call_id": None, "reviewed_statement_sha256": None,
                          "reviewed_verbatim_sha256": None}
            tx.write_json("statement", st, unit_id=unit_id)
        if to == "STALE":
            res["stale"] = True
            res["last_verdict"], res["verdict"] = res.get("verdict"), None
        if to == "CHECKING":
            res["reviewed"], res["verdict"] = False, None
        res["workflow_state"] = to
        ev = tx.commit("advance", "result", unit_id, from_state=frm, to_state=to)
    return {"unit_id": unit_id, "from": frm, "to": to, "event_head": ev["seq"]}


def status(ws):
    ws.require_initialized()
    results, run = ws.load("results"), ws.load("run")
    calls, issues = ws.load("review_calls"), ws.load("issues")
    try:
        check_fresh(ws)
        stale = None
    except StaleError as exc:
        stale = exc.detail.get("changed")
    from .state import compute_summary
    return {
        "audit_id": run["audit_id"], "phase": run["phase"], "assurance": run["assurance"],
        "freeze_id": results.get("active_freeze_id"), "stale_sources": stale,
        "summary": compute_summary(results),
        "results": [{"unit_id": u, "label": r["label"], "kind": r["kind"], "state": r["workflow_state"],
                     "verdict": r.get("verdict"), "stale": r.get("stale", False)}
                    for u, r in sorted(results["results"].items()) if r["auditable"]
                    and r["workflow_state"] != "SUPERSEDED"],
        "blocking_calls": [{"call_id": c["call_id"], "role": c["role"], "unit_id": c["unit_id"], "state": c["state"]}
                           for c in blocking_calls(calls)],
        "open_issues": sum(1 for i in issues["issues"] if is_open(i)),
        "event_head": results["event_head"],
    }


NEXT_BY_STATE = {
    "STATEMENT_FROZEN": "record --kind statement-gate (canonical object), then review-begin --role statement-gate",
    "GATE_PENDING": "review-bind / review-complete for the gate call (or review-timeout)",
    "GATE_REJECTED": "record --kind statement-gate with a corrected canonical object",
    "GATE_PASSED": "advance --to CHECKING",
    "CHECKING": "record issues/inputs, record --kind local-check (bound to statement+proof hash), then "
                "advance --to CHECKED",
    "CHECKED": "review-begin --role unit-review",
    "REVIEW_PENDING": "review-bind / review-complete for the review call (or review-timeout)",
    "REVIEW_TIMEOUT": "review-begin --role unit-review --supersedes <call> (explicit retry), or finalize-result "
                      "--as-unfinished",
    "REVIEWED": "finalize-result",
    "UNFINISHED": "advance --to CHECKING (resume work)",
    "STALE": "advance --to STATEMENT_FROZEN (re-gate) or freeze --new-revision",
}


def resume(ws):
    """Return (payload, exit_code). 5 = waiting on an external reviewer or a user decision."""
    ws.require_initialized()
    results = ws.load("results")
    if results.get("active_freeze_id") is None:
        return {"next": {"command": "freeze"}, "reason": "not frozen"}, 0
    try:
        check_fresh(ws)
    except StaleError as exc:
        return {"next": {"command": "freeze --new-revision"}, "reason": "sources changed",
                "changed": exc.detail.get("changed")}, 3
    calls = ws.load("review_calls")
    blk = blocking_calls(calls)
    if blk:
        c = blk[0]
        return {"next": {"command": "review-complete" if c["state"] == "PENDING" else "decision",
                         "call_id": c["call_id"], "state": c["state"], "error_code": c.get("error_code"),
                         "hint": ("MCP call outstanding; bind its threadId first, then complete" if c["state"] == "PENDING"
                                  else "no blind retry: inspect trace; review-begin --supersedes %s or "
                                       "finalize-result --as-unfinished" % c["call_id"])},
                "reason": "waiting on external reviewer/user", "blocking": [x["call_id"] for x in blk]}, 5
    for u, r in sorted(results["results"].items()):
        if r["auditable"] and r["workflow_state"] not in ("FINALIZED", "SUPERSEDED"):
            nxt = {"command": NEXT_BY_STATE.get(r["workflow_state"], "?"), "unit_id": u, "state": r["workflow_state"]}
            out = {"next": nxt, "reason": "first non-terminal result"}
            stale = {x: y.get("stale_reason") for x, y in sorted(results["results"].items())
                     if y.get("workflow_state") == "STALE"}
            if stale:
                out["stale_units"] = stale          # why each STALE unit is stale (also under results[uid])
                if r["workflow_state"] == "STALE":
                    nxt["stale_reason"] = r.get("stale_reason")
            return out, 0
    run = ws.load("run")
    if run["phase"] != "FINALIZED":
        return {"next": {"command": "report-data / report-record / factcheck-* (if assurance=submission), "
                                    "then finalize-audit"}, "reason": "all results terminal"}, 0
    return {"next": None, "reason": "audit finalized"}, 0


# ---------------------------------------------------------------- validate
RAW_CAPTURE_NAMES = ("stdout.txt", "stderr.txt", "counterexample.py")  # hash-bound raw copies


def validate(ws, scope="all"):
    ws.require_initialized()
    errs, warns = [], []
    if scope in ("all", "state"):
        errs += ws.verify_chain()
        errs += ws.verify_artifact_hashes()
        results = ws.load("results")
        errs += schemas.validate_results(results)
        issues, inputs, calls = ws.load("issues"), ws.load("inputs"), ws.load("review_calls")
        errs += schemas.validate_issues_doc(issues)
        errs += schemas.validate_inputs_doc(inputs)
        for c in calls["calls"].values():
            errs += schemas.validate_review_call(c)
        m = ws.read_json("frozen_manifest")
        if m:
            errs += schemas.validate_frozen_manifest(m)
        units = set(results["results"])
        for u, r in results["results"].items():
            st = ws.read_json("statement", unit_id=u)
            if st is None:
                errs.append("missing statement file for %s" % u)
                continue
            errs += ["%s: %s" % (u, e) for e in schemas.validate_statement(st)]
            hist = ws.read_json("statement_revision", unit_id=u, revision=st["revision"])
            if hist is None:
                errs.append("%s: missing immutable revision file r%03d" % (u, st["revision"]))
            elif hist["verbatim_sha256"] != st["verbatim_sha256"]:
                errs.append("%s: statement pointer diverges from immutable revision file" % u)
            if r.get("source_statement_id") != st["statement_id"]:
                errs.append("%s: RESULTS.source_statement_id disagrees with statement file" % u)
        eids = set()
        for i in issues["issues"]:
            if i["unit_id"] not in units:
                errs.append("%s: unknown unit %s" % (i["issue_id"], i["unit_id"]))
            for e in i["evidence_ids"]:
                eids.add(e)
                if not ws.p("evidence", evidence_id=e).exists():
                    errs.append("%s: evidence %s missing" % (i["issue_id"], e))
            if i["state"] == "CONFIRMED" and i["severity"] in ("S0", "S1"):
                from .findings import evidence_gate
                if not evidence_gate(ws, i):
                    errs.append("%s: CONFIRMED %s without valid exact evidence" % (i["issue_id"], i["severity"]))
        from .findings import _View, impact_problems
        view = _View(ws, results, ws.load("run"))
        for i in issues["issues"]:
            errs += impact_problems(view, i)
        for i in inputs["inputs"]:
            if i["consumer_unit_id"] not in units:
                errs.append("%s: unknown consumer %s" % (i["input_id"], i["consumer_unit_id"]))
            if i["verification_status"] in ("INDEPENDENTLY_CHECKED", "EXACT_STATEMENT_CHECKED")                     and not input_receipt_ok(i, calls, i["verification_status"]):
                errs.append("%s: %s without a valid input-check receipt (input-review bound to the consumer unit, "
                            "input id and current statement hash)" % (i["input_id"], i["verification_status"]))
        live_units = [u for u, r in results["results"].items() if r["auditable"] and r["workflow_state"] != "SUPERSEDED"]
        if live_units and not results.get("main_result_ids"):
            warns.append("main_result_ids is empty: every issue axis_b defaults to GLOBAL; register headline "
                         "results with init/freeze --main-label")
        graph_doc = ws.load("graph")
        for u, r in results["results"].items():
            if r["auditable"] and r["workflow_state"] in ("CHECKED", "REVIEW_PENDING", "REVIEWED", "FINALIZED"):
                for e in localcheck.problems(ws, results, graph_doc, issues, inputs, u):
                    errs.append("%s: local check: %s" % (u, e))
        for u, r in results["results"].items():
            if r["workflow_state"] == "FINALIZED" and r["auditable"]:
                v, _ = derive_result_verdict(u, results, issues, inputs, calls, ws.load("run").get("assurance"))
                if v != r["verdict"]:
                    errs.append("%s: stored verdict %s drifted from derived %s (re-finalize)" % (u, r["verdict"], v))
            if r["workflow_state"] in ("REVIEW_PENDING",) and not blocking_calls(calls, u):
                errs.append("%s: REVIEW_PENDING without a pending call" % u)
        g = ws.load("graph")
        if g.get("cycles"):
            warns.append("dependency cycles: %s" % g["cycles"])
        if g.get("undefined_refs"):
            warns.append("%d undefined ref(s)" % len(g["undefined_refs"]))
        # generated files must be UTF-8 / LF / no BOM
        audit = ws.p("audit_root")
        for f in sorted(audit.rglob("*")):
            if not f.is_file() or f.name in RAW_CAPTURE_NAMES or f.name.endswith(".lock") or f.suffix == ".tmp":
                continue
            if "inbox" in f.relative_to(audit).parts:
                continue
            if f.suffix in (".json", ".jsonl", ".md", ".txt", ".py"):
                b = f.read_bytes()
                if b.startswith(b"\xef\xbb\xbf") or b"\r" in b:
                    errs.append("not LF/no-BOM: %s" % f.relative_to(ws.root).as_posix())
                try:
                    b.decode("utf-8")
                except UnicodeDecodeError:
                    errs.append("not UTF-8: %s" % f.relative_to(ws.root).as_posix())
    if scope in ("all", "reports"):
        from .reports import _fresh_report_data
        if ws.p("report_data").exists():
            try:
                _fresh_report_data(ws)
            except GateError as exc:
                errs.append(exc.message)
        fc, cand = ws.read_json("report_factcheck"), ws.p("report_candidate")
        if ws.p("final_report").exists():
            if not cand.exists() or ws.p("final_report").read_bytes() != cand.read_bytes():
                errs.append("FINAL_REPORT.md differs from FINAL_REPORT.candidate.md")
            if fc is None or fc["candidate_sha256"] != sha256_bytes(cand.read_bytes()):
                errs.append("FINAL_REPORT.md has no matching fact-check receipt")
    rep = ws.integrity_report()
    anchored = bool(rep["anchored"] and rep["anchor_seq"] is not None)
    if ws.load("run").get("anchor_required") and not anchored:
        warns.append("this workspace requires an external anchor (anchor_required) but none is current")
    if rep["anchored"] and rep["anchor_seq"] is None:
        warns.append("anchor configured but it has no entry for this workspace yet (run anchor write)")
    quar = ws.unacknowledged_quarantine()
    if quar:
        warns.append("quarantined journal(s) not acknowledged: %s (inspect audit/state/journal_quarantine and run "
                     "repair-integrity)" % ", ".join(quar))
    return {"ok": not errs, "errors": errs, "warnings": warns, "scope": scope, "anchored": anchored,
            "quarantined": quar,
            "anchor_path": rep["anchor_path"], "anchor_seq": rep["anchor_seq"],
            "assurance_note": None if anchored else UNANCHORED_NOTE}


def replay(ws):
    """Re-verify all evidence receipts by hash (does not re-execute scripts)."""
    out = validate(ws, "all")
    errs = list(out["errors"])
    ev_root = ws.p("evidence", evidence_id="X").parent.parent
    n = 0
    if ev_root.exists():
        for d in sorted(p for p in ev_root.iterdir() if p.is_dir()):
            rp = d / "receipt.json"
            if not rp.exists():
                continue
            n += 1
            r = parse_json_strict(rp.read_bytes())
            for fname, key in (("counterexample.py", "script_sha256"), ("stdout.txt", "stdout_sha256"),
                               ("stderr.txt", "stderr_sha256")):
                fp = d / fname
                if not fp.exists() or sha256_bytes(fp.read_bytes()) != r[key]:
                    errs.append("%s/%s does not match receipt %s" % (d.name, fname, key))
    return {"ok": not errs, "errors": errs, "receipts_checked": n}


def lint_skills(skills_root, extra):
    script = SCRIPTS_DIR / "skill_lint.py"
    if not script.is_file():
        raise UsageError("skill_lint.py not found next to proofaudit_cli.py")
    cmd = [sys.executable, "-X", "utf8", str(script), "--skills-dir", str(skills_root)] + list(extra)
    p = subprocess.run(cmd, capture_output=True)
    return {"exit_code": p.returncode, "stdout": p.stdout.decode("utf-8", "replace")[-4000:],
            "stderr": p.stderr.decode("utf-8", "replace")[-2000:]}, (0 if p.returncode == 0 else 1)
