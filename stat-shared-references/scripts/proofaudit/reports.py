"""finalize-result, finalize-audit, report-data, hash-bound fact-check, PROOF_AUDIT.json export."""
import json
from pathlib import Path

from . import claims as claimlib
from . import localcheck, safepaths, schemas
from .codec import canonical_sha256, parse_json_strict, read_source, sha256_bytes, to_bytes
from .errors import GateError, SchemaError, StaleError, UsageError
from .freeze import check_fresh
from .registry import ENUMS
from .state import (blocking_calls, check_transition, compute_summary, derive_global_verdict,
                    derive_result_verdict, input_receipt_ok, is_open, request_seq)
from .store import atomic_write_bytes, now_iso

LEGACY = ENUMS["legacy_severity_export"]


# ---------------------------------------------------------------- finalize-result
def finalize_result(ws, unit_id, as_unfinished=False, allow_pending_deps=False):
    ws.require_initialized()
    check_fresh(ws)
    with ws.tx() as tx:
        res = tx.results["results"].get(unit_id)
        if res is None:
            raise GateError("unknown unit %s" % unit_id)
        if not res["auditable"]:
            raise GateError("unit %s is not an auditable result" % unit_id)
        state = res["workflow_state"]
        if as_unfinished:
            check_transition(state, "UNFINISHED")
            res["workflow_state"], res["verdict"] = "UNFINISHED", "UNFINISHED"
            res.pop("stale_reason", None)
            ev = tx.commit("finalize_result_unfinished", "result", unit_id, from_state=state, to_state="UNFINISHED")
            return {"unit_id": unit_id, "verdict": "UNFINISHED", "event_head": ev["seq"]}
        blk = blocking_calls(tx.calls, unit_id)
        if blk:
            raise GateError("review call(s) block finalize: %s" % [(c["call_id"], c["state"]) for c in blk],
                            blocking=[c["call_id"] for c in blk])
        assurance = tx.run.get("assurance", "submission")
        if not (state == "REVIEWED" or (state == "CHECKED" and assurance == "draft")):
            raise GateError("cannot finalize %s from state %s (needs REVIEWED%s)"
                            % (unit_id, state, "; CHECKED allowed only for assurance=draft"))
        st = ws.read_json("statement", unit_id=unit_id)
        if st["gate"]["status"] != "PASSED" or st["gate"]["reviewed_statement_sha256"] != st.get("canonical_sha256"):
            if assurance != "draft":
                raise GateError("statement gate not PASSED for current canonical object")
        lc_problems = localcheck.problems(ws, tx.results, tx.doc("graph"), tx.issues, tx.inputs, unit_id)
        if lc_problems:
            raise GateError("the local proof check does not hold: %s" % "; ".join(lc_problems), unmet=lc_problems)
        chk = ws.read_json("local_check", unit_id=unit_id)
        res["local_check_status"] = chk["verification_status"]
        gate_call = tx.calls["calls"].get(st["gate"].get("review_call_id") or "")
        res["gate_trace_bound"] = bool(gate_call and gate_call.get("trace_status") == "SELF_ATTESTED_TRACE_BOUND"
                                       and st["gate"]["status"] == "PASSED")
        if assurance == "submission" and not (res["gate_trace_bound"] and res.get("reviewed")):
            raise GateError("assurance=submission: both the statement gate and the unit review must be RETURNED "
                            "calls with a verifiable provider trace (DECLARED receipts are provisional and cannot "
                            "count); re-run the review with --receipt and --trace")
        # every finding of every returned review needs a disposition (issue with finding_refs, or DISMISSED)
        from .reviews import undisposed_findings
        und = undisposed_findings(tx.calls, tx.issues, unit_id)
        if und:
            raise GateError("reviewer finding(s) %s have no disposition; record each with finding_refs (an issue, "
                            "or a DISMISSED issue with a disposition)" % und, undisposed=und)
        cyc = {u for comp in tx.doc("graph").get("cycles", []) if unit_id in comp for u in comp}
        pend = [d for d in res["dependency_ids"]
                if d not in cyc and tx.results["results"].get(d, {}).get("auditable")
                and tx.results["results"][d]["workflow_state"] not in ("FINALIZED", "SUPERSEDED")]
        if pend and not allow_pending_deps:
            raise GateError("dependencies not finalized: %s (finalize them first, or --allow-pending-deps which "
                            "can only yield AUDIT_PASS_CONDITIONAL)" % pend, pending=pend)
        verdict, reasons = derive_result_verdict(unit_id, tx.results, tx.issues, tx.inputs, tx.calls, assurance)
        if pend and verdict == "AUDIT_PASS":
            verdict, reasons = "AUDIT_PASS_CONDITIONAL", ["dependency_pending:" + d for d in pend]
        to_state = "FINALIZED" if verdict != "UNFINISHED" else "UNFINISHED"
        check_transition(state, to_state)
        res["workflow_state"], res["verdict"], res["verdict_reasons"] = to_state, verdict, reasons
        res.pop("stale_reason", None)        # a re-finalized unit is no longer stale
        ev = tx.commit("finalize_result", "result", unit_id, from_state=state, to_state=to_state,
                       detail={"verdict": verdict, "reasons": reasons})
    return {"unit_id": unit_id, "verdict": verdict, "display": verdict + " (non-formal)", "reasons": reasons,
            "state": to_state, "event_head": ev["seq"]}


# ---------------------------------------------------------------- report data
def _marker(name, content):
    h = sha256_bytes(content.encode("utf-8"))
    start = "<!-- proofaudit:block:%s %s -->" % (name, h)
    return "%s\n%s\n<!-- /proofaudit:block:%s -->" % (start, content, name)


def _md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(x).replace("|", "\\|") for x in r) + " |")
    return "\n".join(out)


def build_report_data(results, issues, inputs, calls, manifest, run):
    summary = compute_summary(results)
    res_rows = []
    for uid, r in sorted(results["results"].items()):
        if not r["auditable"] or r["workflow_state"] == "SUPERSEDED":
            continue
        open_ids = [i["issue_id"] for i in issues["issues"] if i["unit_id"] == uid and is_open(i)]
        res_rows.append({"unit_id": uid, "label": r["label"], "kind": r["kind"], "revision": r.get("revision", 1),
                         "state": r["workflow_state"], "verdict": r.get("verdict"), "open_issue_ids": open_ids,
                         "input_ids": r["input_ids"]})
    iss_rows = [{"issue_id": i["issue_id"], "unit_id": i["unit_id"], "severity": i["severity"],
                 "legacy_severity": LEGACY[i["severity"]], "category": i["category"], "state": i["state"],
                 "disposition": i["disposition"], "summary": i["summary"]} for i in issues["issues"]]
    in_rows = [{"input_id": i["input_id"], "consumer_unit_id": i["consumer_unit_id"], "provenance": i["provenance"],
                "verification_status": i["verification_status"], "load_bearing": i["load_bearing"]}
               for i in inputs["inputs"]]
    # the fact-check call is created after report-data by design, so it must not make REPORT_DATA stale
    call_rows = [{"call_id": c["call_id"], "role": c["role"], "unit_id": c["unit_id"], "state": c["state"],
                  "acceptance_status": c["acceptance_status"], "thread_id": c["thread_id"],
                  "superseded_by": c.get("superseded_by")} for c in sorted(calls["calls"].values(),
                                                                          key=lambda c: c["call_id"])
                 if c["role"] != "report-factcheck"]
    by_sev, by_state = {}, {}
    for i in issues["issues"]:
        by_sev[i["severity"]] = by_sev.get(i["severity"], 0) + 1
        by_state[i["state"]] = by_state.get(i["state"], 0) + 1
    counts = {"results": summary, "issues_total": len(issues["issues"]), "issues_by_severity": by_sev,
              "issues_by_state": by_state, "open_issues": sum(1 for i in issues["issues"] if is_open(i)),
              "inputs_total": len(inputs["inputs"]),
              "review_calls": {s: sum(1 for c in calls["calls"].values() if c["state"] == s
                                      and c["role"] != "report-factcheck")
                               for s in ENUMS["review_call_state"]}}
    blocks = {
        "counts": _marker("counts", "\n".join(
            ["- Results audited: %d (finalized %d)" % (summary["total"], summary["finalized"]),
             "- AUDIT_PASS (non-formal): %d" % summary["audit_pass"],
             "- AUDIT_PASS_CONDITIONAL (non-formal): %d" % summary["conditional"],
             "- ISSUE_RECORDED: %d" % summary["issue_recorded"], "- UNFINISHED: %d" % summary["unfinished"],
             "- Open issues: %d of %d" % (counts["open_issues"], counts["issues_total"])])),
        "results_table": _marker("results_table", _md_table(
            ["Unit", "Label", "Kind", "State", "Verdict", "Open issues"],
            [[r["unit_id"], r["label"], r["kind"], r["state"], (r["verdict"] or "-"),
              ",".join(r["open_issue_ids"]) or "-"] for r in res_rows])),
        "issues_table": _marker("issues_table", _md_table(
            ["Issue", "Unit", "Severity", "Category", "State"],
            [[r["issue_id"], r["unit_id"], "%s (%s)" % (r["severity"], r["legacy_severity"]), r["category"],
              r["state"]] for r in iss_rows])),
    }
    body = {
        "schema_version": "2.0", "skeleton": claimlib.build_skeleton(blocks),
        "freeze_id": manifest["freeze_id"] if manifest else None,
        "source_set_sha256": manifest["source_set_sha256"] if manifest else None,
        "formal_verification": False, "counts": counts,
        "tables": {"results": res_rows, "issues": iss_rows, "inputs": in_rows, "reviews": call_rows},
        "input_hashes": {
            "issues": canonical_sha256(issues["issues"]), "inputs": canonical_sha256(inputs["inputs"]),
            "results": canonical_sha256(res_rows), "review_calls": canonical_sha256(call_rows)},
        "blocks": blocks,
    }
    body["report_data_sha256"] = canonical_sha256({k: v for k, v in body.items()})
    return body


def report_data(ws):
    ws.require_initialized()
    check_fresh(ws)
    with ws.tx() as tx:
        body = build_report_data(tx.results, tx.issues, tx.inputs, tx.calls, ws.read_json("frozen_manifest"), tx.run)
        tx.set_doc("report_data", body)
        ev = tx.commit("report_data", "report", None)
    return {"report_data_sha256": body["report_data_sha256"], "counts": body["counts"],
            "blocks": sorted(body["blocks"]), "path": ws.p("report_data").as_posix(), "event_head": ev["seq"]}


def _fresh_report_data(ws):
    rd = ws.read_json("report_data")
    if rd is None:
        raise GateError("no REPORT_DATA.json; run report-data first")
    cur = build_report_data(ws.load("results"), ws.load("issues"), ws.load("inputs"), ws.load("review_calls"),
                            ws.read_json("frozen_manifest"), ws.read_json("run"))
    if cur["report_data_sha256"] != rd["report_data_sha256"] or cur != rd:
        raise GateError("REPORT_DATA.json is stale or was edited; rerun report-data (counts are generated, never "
                        "typed)")
    return rd


def report_record(ws, input_path):
    ws.require_initialized()
    check_fresh(ws)
    p = Path(input_path)
    if not p.is_absolute() or not p.is_file():
        raise UsageError("--input must be an existing absolute path")
    try:
        p = safepaths.inbox_file(ws, p)
    except GateError as exc:
        raise GateError("candidate report must come from audit/inbox/: %s" % exc.message)
    text, _ = read_source(p)
    rd = _fresh_report_data(ws)
    probs = claimlib.check_skeleton(text, rd)
    if probs:
        raise GateError("candidate report lacks, alters or duplicates a generated block: %s" % "; ".join(probs),
                        problems=probs)
    fences = claimlib.narrative_fences(text)
    if fences and ws.load("run").get("assurance") == "submission":
        raise GateError("assurance=submission: the narrative contains %d fenced block(s) (lines %s); visible "
                        "narrative inside a fence would escape the fact-check inventory. Rewrite it as plain "
                        "prose (draft audits register each fenced block as ONE claim)"
                        % (len(fences), [f["start"] + 1 for f in fences]), fenced_lines=[f["start"] + 1 for f in fences])
    chash = sha256_bytes(to_bytes(text))
    cdoc = claimlib.claims_doc(chash, text)
    with ws.tx() as tx:
        tx.write_text("report_candidate", text)
        tx.write_json("report_claims", cdoc)
        ev = tx.commit("report_record", "report", None)
    return {"candidate_sha256": chash, "report_data_sha256": rd["report_data_sha256"],
            "claim_count": len(cdoc["claims"]), "claims_sha256": cdoc["claims_sha256"], "event_head": ev["seq"]}


def _recorded_ref(ws, events, ref):
    """A freeze, snapshot or diff id the CLI recorded: its creation event exists and its file still has the hash
    that event recorded."""
    for kind, action, logical, key in (("freeze", "freeze", "freeze_archive", "freeze_id"),
                                       ("snapshot", "snapshot", "snapshot_manifest", "snapshot_id"),
                                       ("diff", "diff_record", "diff_record", "diff_id")):
        if not schemas.ID_RE[kind].match(ref):
            continue
        ev = next((e for e in events if e.get("action") == action
                   and ((e.get("detail") or {}).get("freeze_id") if kind == "freeze" else e.get("entity_id")) == ref),
                  None)
        p = ws.p(logical, **{key: ref})
        want = (ev or {}).get("artifact_hashes", {}).get(ws.rel(logical, **{key: ref}))
        return bool(want and p.is_file() and sha256_bytes(p.read_bytes()) == want)
    return False


def factcheck_record(ws, call_id):
    """Consume the stored reviewer response of a report-factcheck call. The claim inventory is the
    script-generated REPORT_CLAIMS.json; the response must cover every claim id exactly once."""
    ws.require_initialized()
    check_fresh(ws)
    from .reviews import _extract_json, validate_response
    cand = ws.p("report_candidate")
    if not cand.exists():
        raise GateError("no candidate report")
    cur = sha256_bytes(cand.read_bytes())
    rd = _fresh_report_data(ws)
    with ws.tx() as tx:
        c = tx.calls["calls"].get(call_id)
        if not c or c["role"] != "report-factcheck" or c["state"] != "RETURNED" or c.get("superseded_by") \
                or c["acceptance_status"] not in ("accepted", "provisional"):
            raise GateError("fact-check needs a RETURNED, non-superseded report-factcheck review call")
        if c["candidate_sha256"] != cur:
            raise GateError("the review call examined a different candidate (candidate edited since review)")
        cl = ws.read_json("report_claims")
        if cl is None or cl["candidate_sha256"] != cur or cl["claims_sha256"] != c["claims_sha256"]:
            raise GateError("the claim inventory changed since the review began; run a new factcheck-begin")
        rpath = ws.p("review_response", call_id=call_id)
        if not rpath.exists() or sha256_bytes(rpath.read_bytes()) != c["response_sha256"]:
            raise GateError("stored reviewer response does not match the call's response hash")
        parsed = _extract_json(rpath.read_text(encoding="utf-8"))
        errs = validate_response(parsed, c, [x["claim_id"] for x in cl["claims"]])
        if errs:
            raise GateError("reviewer response does not cover the claim inventory: %s" % "; ".join(errs[:5]))
        claims = parsed["claims"]
        known = set(tx.results["results"]) | {i["issue_id"] for i in tx.issues["issues"]} | {
            i["input_id"] for i in tx.inputs["inputs"]} | set(tx.calls["calls"])
        frz_now = (ws.read_json("frozen_manifest") or {}).get("freeze_id")
        events = ws.read_events()
        for x in claims:
            for ref in x["refs"]:
                # the freeze, snapshot and diff ids that REPORT_DATA.json carries resolve to the files the event log
                # recorded (an unrecorded file of the same name does not count)
                ok = ref in known or ref == frz_now or _recorded_ref(ws, events, ref) or bool(
                    schemas.ID_RE["evidence"].match(ref) and ws.p("evidence", evidence_id=ref).exists())
                if not ok:
                    raise GateError("claim %s cites unknown id %s" % (x["claim_id"], ref))
        bad = [x["claim_id"] for x in claims if x["status"] != "SUPPORTED"]
        computed = "FAIL" if bad else "PASS"
        if (parsed["verdict"] == "ACCEPT") != (computed == "PASS"):
            raise GateError("reviewer verdict %s disagrees with the claim statuses (computed %s)"
                            % (parsed["verdict"], computed))
        doc = {"schema_version": "2.0", "call_id": call_id, "candidate_sha256": cur,
               "report_data_sha256": rd["report_data_sha256"], "claims_sha256": c["claims_sha256"],
               "prompt_sha256": c["prompt_sha256"], "response_sha256": c["response_sha256"],
               "trace_status": c["trace_status"], "thread_id": c["thread_id"], "verdict": computed,
               "unsupported_claims": bad, "claim_count": len(claims),
               "claims": sorted(claims, key=lambda x: x["claim_id"])}
        tx.write_json("report_factcheck", doc)
        ev = tx.commit("factcheck_record", "report", None, detail={"verdict": computed})
    return {"verdict": computed, "candidate_sha256": cur, "claim_count": len(claims), "unsupported_claims": bad,
            "trace_status": c["trace_status"], "event_head": ev["seq"]}


# ---------------------------------------------------------------- finalize-audit
def _factcheck_problems(ws, fc, require_trace):
    """Why the stored fact-check receipt cannot back the current candidate report (empty list = it can)."""
    cand = ws.p("report_candidate")
    errs = []
    if not cand.exists():
        return ["no candidate report"]
    chash = sha256_bytes(cand.read_bytes())
    if fc is None:
        return ["candidate report has no fact-check receipt (factcheck-begin / review / factcheck-record)"]
    if fc["candidate_sha256"] != chash:
        errs.append("fact-check hash mismatch: the candidate report was edited after fact-checking "
                    "(receipt %s, current %s)" % (fc["candidate_sha256"][:19], chash[:19]))
    if fc["verdict"] != "PASS":
        errs.append("fact-check verdict is %s" % fc["verdict"])
    try:
        rd = _fresh_report_data(ws)
        if fc["report_data_sha256"] != rd["report_data_sha256"]:
            errs.append("fact-check was made against different REPORT_DATA; re-run it")
        errs += claimlib.check_skeleton(cand.read_text(encoding="utf-8"), rd)
    except GateError as exc:
        errs.append(exc.message)
    cl = ws.read_json("report_claims")
    if cl is None or cl["candidate_sha256"] != chash:
        errs.append("REPORT_CLAIMS.json is missing or belongs to another candidate")
    else:
        if cl["claims_sha256"] != canonical_sha256(cl["claims"]) or cl["claims"] != claimlib.derive_claims(
                cand.read_text(encoding="utf-8")):
            errs.append("REPORT_CLAIMS.json is not the script-derived inventory of the candidate")
        if fc.get("claims_sha256") != cl["claims_sha256"]:
            errs.append("fact-check covered a different claim inventory")
        if sorted(x["claim_id"] for x in fc.get("claims", [])) != sorted(x["claim_id"] for x in cl["claims"]):
            errs.append("fact-check does not cover every claim id exactly once")
    if require_trace and fc.get("trace_status") != "SELF_ATTESTED_TRACE_BOUND":
        errs.append("the fact-check review is DECLARED (no verifiable provider trace)")
    return errs


def submission_gates(ws, results, issues, inputs, calls, run):
    """Every check a submission-grade PASS needs. Returns the list of unmet gates (empty = all satisfied)."""
    from . import core
    from .findings import evidence_gate
    from .reviews import undisposed_findings
    unmet = []
    blk = blocking_calls(calls)
    if blk:
        unmet.append("blocking review call(s): %s" % [(c["call_id"], c["state"], c.get("error_code")) for c in blk])
    live = {u: r for u, r in results["results"].items() if r["auditable"] and r["workflow_state"] != "SUPERSEDED"}
    graph = ws.read_json("graph") or {"nodes": []}
    events = ws.read_events()
    sem_repairs = [e["seq"] for e in events if e.get("action") == "repair_integrity"
                   and (e.get("detail") or {}).get("semantic")]
    last_sem = max(sem_repairs) if sem_repairs else 0
    # the first freeze AFTER the last semantic repair: every review / local check / finalize must follow it
    post_freeze = min((e["seq"] for e in events if e.get("action") == "freeze" and e["seq"] > last_sem),
                      default=None) if last_sem else None
    if last_sem and post_freeze is None:
        unmet.append("repair_integrity event %d re-baselined a semantic authority file: no refreeze (freeze "
                     "--new-revision) after it" % last_sem)
    final_seq = {}
    for e in events:
        if e.get("action") == "finalize_result" and e.get("entity_id"):
            final_seq[e["entity_id"]] = e["seq"]
    for u, r in sorted(live.items()):
        if r["workflow_state"] != "FINALIZED" or not r.get("verdict"):
            unmet.append("%s: not finalized (%s)" % (u, r["workflow_state"]))
            continue
        lp = localcheck.problems(ws, results, graph, issues, inputs, u)
        if lp:
            unmet.append("%s: local check: %s" % (u, "; ".join(lp)))
        st = ws.read_json("statement", unit_id=u)
        gc = calls["calls"].get(st["gate"].get("review_call_id") or "")
        if not (gc and gc.get("trace_status") == "SELF_ATTESTED_TRACE_BOUND" and st["gate"]["status"] == "PASSED"
                and st["gate"]["reviewed_statement_sha256"] == st.get("canonical_sha256")):
            unmet.append("%s: statement gate is not a PASSED, trace-bound review of the current canonical object" % u)
        elif gc.get("prompt_independence") != "VERIFIED":
            unmet.append("%s: statement gate prompt independence is not VERIFIED (prompt is not the fixed-template "
                         "rendering over the mandatory paths)" % u)
        ur = [c for c in calls["calls"].values() if c["unit_id"] == u and c["role"] == "unit-review"
              and c["state"] == "RETURNED" and c.get("kind") != "reply" and not c.get("superseded_by")
              and c.get("trace_status") == "SELF_ATTESTED_TRACE_BOUND"]
        if not ur:
            unmet.append("%s: no non-DECLARED cross-family unit-review (receipt with a self-attested trace)" % u)
        elif not any(c.get("prompt_independence") == "VERIFIED" for c in ur):
            unmet.append("%s: no unit-review whose prompt independence is VERIFIED (fixed template + mandatory "
                         "paths)" % u)
        und = undisposed_findings(calls, issues, u)
        if und:
            unmet.append("%s: reviewer finding(s) without disposition: %s" % (u, und))
        if last_sem and post_freeze is not None:
            if not gc or request_seq(calls["calls"], gc) <= post_freeze:
                unmet.append("%s: statement-gate review predates the post-repair refreeze (event %d; semantic "
                             "repair_integrity event %d): repair -> freeze -> review -> finalize is the only "
                             "valid order" % (u, post_freeze, last_sem))
            if not any(request_seq(calls["calls"], c) > post_freeze for c in ur):
                unmet.append("%s: no unit-review begun after the post-repair refreeze (event %d)" % (u, post_freeze))
            lcs = (ws.read_json("local_check", unit_id=u) or {}).get("recorded_event_seq", 0)
            if lcs <= post_freeze:
                unmet.append("%s: local check (event %d) predates the post-repair refreeze (event %d)"
                             % (u, lcs, post_freeze))
            if final_seq.get(u, 0) <= post_freeze:
                unmet.append("%s: finalize-result (event %d) predates the post-repair refreeze (event %d)"
                             % (u, final_seq.get(u, 0), post_freeze))
    from .findings import _View, impact_problems
    view = _View(ws, results, run)
    for i in issues["issues"]:
        unmet += ["impact basis: " + x for x in impact_problems(view, i)]
        for eid in i.get("evidence_ids", []):
            evd = ws.read_json("evidence", evidence_id=eid)
            rc = (evd or {}).get("execution_receipt")
            if rc is not None and rc.get("human_approved") is not True:
                unmet.append("%s: evidence-run script of %s was not human-approved" % (i["issue_id"], eid))
    for i in issues["issues"]:
        if i["state"] == "FIXED_PENDING_REAUDIT":
            unmet.append("%s: FIXED_PENDING_REAUDIT (issue-close needs a re-audit receipt)" % i["issue_id"])
        if i["state"] == "CONFIRMED" and i["severity"] in ("S0", "S1") and not evidence_gate(ws, i):
            unmet.append("%s: CONFIRMED %s without an independent evidence-review receipt" % (i["issue_id"],
                                                                                           i["severity"]))
    for inp in inputs["inputs"]:
        vs = inp["verification_status"]
        if vs in ("INDEPENDENTLY_CHECKED", "EXACT_STATEMENT_CHECKED") and not input_receipt_ok(inp, calls, vs):
            unmet.append("%s: %s without a valid input-check receipt (input-review bound to consumer unit, input "
                         "id and current statement hash)" % (inp["input_id"], vs))
        if inp["provenance"] == "PAPER_CITATION" and vs not in ENUMS["paper_citation_max_verification"]:
            unmet.append("%s: PAPER_CITATION above LOCAL_EXCERPT_ONLY (no quote-record exists)" % inp["input_id"])
    fc = ws.read_json("report_factcheck")
    if not ws.p("report_candidate").exists():
        if live:
            unmet.append("no candidate report")
    else:
        unmet += ["report: " + e for e in _factcheck_problems(ws, fc, True)]
    if run.get("anchor_required"):
        rep = ws.integrity_report()
        head = results.get("event_head")
        if not rep.get("anchored"):
            unmet.append("anchor required by this workspace but none is configured (--anchor / PROOFAUDIT_ANCHOR)")
        elif rep.get("errors") or rep.get("anchor_seq") != head:
            unmet.append("external anchor is not current: anchored seq %s, event head %s%s" % (
                rep.get("anchor_seq"), head, "; " + "; ".join(rep["errors"][:2]) if rep.get("errors") else ""))
    elif not run.get("anchor_waived"):
        # R4 #1: a submission audit ALWAYS carries an anchor policy: a fresh external anchor (anchor_required) or an
        # explicit, recorded waiver (anchor_waived). `set-assurance` / `init` are the only writers of either.
        unmet.append("no anchor policy: the run has neither anchor_required (with a current external anchor) nor "
                     "anchor_waived (--accept-no-anchor); use `set-assurance --to submission (--anchor ABS | "
                     "--accept-no-anchor)`")
    val = core.validate(ws, "all")
    if not val["ok"]:
        unmet.append("validate failed: %s" % val["errors"][:5])
    return unmet


def finalize_audit(ws, assurance=None):
    ws.require_initialized()
    check_fresh(ws)
    if assurance is not None and assurance not in ENUMS["assurance"]:
        raise UsageError("--assurance must be one of %s" % ENUMS["assurance"])
    with ws.tx() as tx:
        results, run = tx.results, tx.run
        if assurance == "submission" and run.get("assurance") != "submission":
            raise GateError("finalize-audit --assurance submission cannot raise a %s run to submission: use "
                            "`set-assurance --to submission (--anchor ABS | --accept-no-anchor)` (it checks every "
                            "evidence-run approval and records the anchor policy), then finalize-audit"
                            % run.get("assurance"), run_assurance=run.get("assurance"))
        eff = "submission" if run.get("assurance") == "submission" else "draft"
        live = {u: r for u, r in results["results"].items() if r["auditable"] and r["workflow_state"] != "SUPERSEDED"}
        if eff == "submission" and live:
            unmet = submission_gates(ws, results, tx.issues, tx.inputs, tx.calls, run)
            if unmet:
                raise GateError("finalize-audit refused: %d unmet submission gate(s)" % len(unmet),
                                unmet_gates=unmet)
        blk = blocking_calls(tx.calls)
        if blk:
            raise GateError("review call(s) block finalize-audit: %s" % [(c["call_id"], c["state"]) for c in blk],
                            blocking=[c["call_id"] for c in blk])
        notfin = [u for u, r in live.items() if r["workflow_state"] != "FINALIZED"]
        if notfin:
            raise GateError("results not finalized: %s" % notfin, unfinalized=notfin)
        cand, fc = ws.p("report_candidate"), ws.read_json("report_factcheck")
        report_info = None
        if cand.exists() or run.get("assurance") == "submission" and live:
            if not cand.exists():
                raise GateError("assurance=submission requires a candidate report and a fact-check")
            fprobs = _factcheck_problems(ws, fc, eff == "submission")
            if fprobs:
                raise GateError("fact-check does not hold: %s" % "; ".join(fprobs), unmet_gates=fprobs)
            chash = sha256_bytes(cand.read_bytes())
            tx.write_bytes("final_report", cand.read_bytes())
            report_info = {"candidate_sha256": chash, "factcheck_sha256": canonical_sha256(fc),
                           "claims_sha256": fc["claims_sha256"]}
        verdict, reason, items = derive_global_verdict(results, tx.issues, tx.calls)
        m = ws.read_json("frozen_manifest")
        final = {"schema_version": "2.0", "audit_id": run["audit_id"], "global_verdict": verdict,
                 "reason_code": reason, "items": items, "formal_verification": False,
                 "assurance_checked": eff,
                 "results": {u: r.get("verdict") for u, r in sorted(live.items())},
                 "source_set_sha256": m["source_set_sha256"] if m else None,
                 "issues_sha256": canonical_sha256(tx.issues["issues"]),
                 "inputs_sha256": canonical_sha256(tx.inputs["inputs"]),
                 "results_sha256": _results_digest(live),
                 "review_calls_sha256": canonical_sha256(tx.calls["calls"]),
                 "report": report_info,
                 "anchor_required": bool(run.get("anchor_required")),
                 "anchor_waived": bool(run.get("anchor_waived")),
                 "trust_model": trust_model_text(run, "cooperative: traces are self-attested by the executor "
                                                      "(honest-executor model); not forgery resistance"),
                 "event_head": results["event_head"] + 1}
        tx.write_json("final_manifest", final)
        run["phase"] = "FINALIZED"
        tx.touch("run")
        ev = tx.commit("finalize_audit", "workspace", None, detail={"global_verdict": verdict, "reason": reason})
    code = 0 if verdict in ("PASS", "WARN", "NOT_APPLICABLE") else 1
    return {"global_verdict": verdict, "reason_code": reason, "items": items, "assurance_checked": eff,
            "event_head": ev["seq"]}, code


NO_ANCHOR_TRUST = "no external anchor; detects accidental/naive edits only"


def trust_model_text(run, base):
    """Trust-model sentence for FINAL_MANIFEST / export. A workspace initialised with --accept-no-anchor says so."""
    return base + ("; " + NO_ANCHOR_TRUST if run.get("anchor_waived") else "")


def _results_digest(live):
    return canonical_sha256({u: [r["workflow_state"], r.get("verdict"), r.get("revision")]
                             for u, r in sorted(live.items())})


def final_manifest_problems(ws, results, issues, inputs, calls, run):
    """Why FINAL_MANIFEST.json cannot back an export of the CURRENT state (empty list = it can). The manifest must
    exist, the run must be FINALIZED at the assurance the run demands, and issues/inputs/results/calls/candidate/
    fact-check/source set must be exactly what finalize-audit saw; only `export` events may follow it."""
    fm = ws.read_json("final_manifest")
    if fm is None:
        return ["no FINAL_MANIFEST.json: run finalize-audit first"]
    errs = []
    if run.get("phase") != "FINALIZED":
        errs.append("run.phase is %s, not FINALIZED" % run.get("phase"))
    if fm.get("assurance_checked") not in ENUMS["assurance"]:
        errs.append("FINAL_MANIFEST has no valid assurance_checked")
    elif run.get("assurance") == "submission" and fm.get("assurance_checked") != "submission":
        errs.append("FINAL_MANIFEST was checked only at assurance=%s but the run is a submission audit"
                    % fm.get("assurance_checked"))
    live = {u: r for u, r in results["results"].items() if r["auditable"] and r["workflow_state"] != "SUPERSEDED"}
    checks = (("issues_sha256", canonical_sha256(issues["issues"]), "issues"),
              ("inputs_sha256", canonical_sha256(inputs["inputs"]), "inputs"),
              ("results_sha256", _results_digest(live), "results"),
              ("review_calls_sha256", canonical_sha256(calls["calls"]), "review calls"))
    for key, cur, label in checks:
        if fm.get(key) != cur:
            errs.append("%s changed since finalize-audit" % label)
    m = ws.read_json("frozen_manifest")
    if (m["source_set_sha256"] if m else None) != fm.get("source_set_sha256"):
        errs.append("source set changed since finalize-audit")
    rep = fm.get("report")
    cand = ws.p("report_candidate")
    if rep:
        if not cand.exists() or sha256_bytes(cand.read_bytes()) != rep.get("candidate_sha256"):
            errs.append("candidate report changed since finalize-audit")
        fc = ws.read_json("report_factcheck")
        if fc is None or canonical_sha256(fc) != rep.get("factcheck_sha256"):
            errs.append("fact-check receipt changed since finalize-audit")
        fr = ws.p("final_report")
        if not fr.exists() or (cand.exists() and fr.read_bytes() != cand.read_bytes()):
            errs.append("FINAL_REPORT.md missing or different from the fact-checked candidate")
    elif cand.exists():
        errs.append("a candidate report exists that finalize-audit did not cover")
    later = [e for e in ws.read_events() if e["seq"] > int(fm.get("event_head", 0)) and e.get("action") != "export"]
    if later:
        errs.append("state changed after finalize-audit (event %s %s): re-run finalize-audit" % (
            later[0]["seq"], later[0].get("action")))
    cur_v = derive_global_verdict(results, issues, calls)[0]
    if cur_v != fm.get("global_verdict"):
        errs.append("global verdict is now %s but FINAL_MANIFEST says %s" % (cur_v, fm.get("global_verdict")))
    return errs


# ---------------------------------------------------------------- export (PROOF_AUDIT.json, assurance-contract)
def export_proof_audit(ws, output=None, audit_skill="proof-checker"):
    ws.require_initialized()
    check_fresh(ws)
    results, issues, inputs = ws.load("results"), ws.load("issues"), ws.load("inputs")
    calls, run = ws.load("review_calls"), ws.load("run")
    manifest = ws.read_json("frozen_manifest")
    verdict, reason, items = derive_global_verdict(results, issues, calls)
    if not manifest:
        verdict, reason, items = "BLOCKED", "not_frozen", []
    fprobs = final_manifest_problems(ws, results, issues, inputs, calls, run)
    if fprobs:
        if run.get("assurance") == "submission":
            raise GateError("export refused: the audit is not finalized for the current state (submission audits "
                            "export only from a matching FINAL_MANIFEST)", unmet_gates=fprobs)
        # draft: never a PASS before a matching finalize-audit
        if verdict in ("PASS", "NOT_APPLICABLE"):
            verdict, reason = "WARN", "not_finalized"
        items = list(items) + ["not_finalized: " + p for p in fprobs[:3]]
    live = [r for r in results["results"].values() if r["auditable"] and r["workflow_state"] != "SUPERSEDED"]
    accepted_calls = [c for c in calls["calls"].values() if c["state"] == "RETURNED"
                      and c["acceptance_status"] == "accepted" and not c.get("superseded_by")]
    unit_reviews = [c for c in accepted_calls if c["role"] == "unit-review"]
    cited = (unit_reviews or accepted_calls or [None])[-1]     # the review whose thread the export names
    if verdict == "NOT_APPLICABLE":
        independence, acceptance = "deterministic", "accepted"
    elif accepted_calls:
        independence = "cross-family"
        full = all(r.get("reviewed") and r["workflow_state"] == "FINALIZED" for r in live) and verdict not in (
            "ERROR", "BLOCKED")
        acceptance = "accepted" if full else "provisional"
    else:
        independence, acceptance = "same-family", "provisional"
    if fprobs:
        acceptance = "provisional"           # an unfinalized (draft) export is never an accepted audit
    hashes = {}
    for f in (manifest["source_files"] if manifest else []):
        p = ws.abs_of(f["path"])
        key = f["path"] if not Path(f["path"]).is_absolute() else Path(f["path"]).as_posix()
        hashes[key] = sha256_bytes(p.read_bytes())
    for name in ("issues", "inputs", "review_calls"):  # RESULTS excluded: export itself bumps event_head
        if ws.p(name).exists():
            hashes[ws.rel(name)] = sha256_bytes(ws.p(name).read_bytes())
    summary = compute_summary(results)
    reason_text = {
        "no_theorem_like_results": "No theorem-like results found; nothing to audit.",
        "review_timeout_or_error": "A reviewer call timed out or errored; verdict-bearing gate is blocked.",
        "review_pending": "A reviewer call is still pending.",
        "unfinished_results": "Some results are not finalized.",
        "open_s0_s1": "Open or confirmed S0/S1 issue(s) or ISSUE_RECORDED result(s).",
        "conditional_inputs": "Some results pass only conditionally on load-bearing inputs not fully checked "
                              "(exported as WARN).",
        "open_s2_s3": "Only S2/S3 issues remain open.",
        "not_finalized": "finalize-audit has not covered the current state; at most WARN until it does.",
        "all_audit_pass": "All results AUDIT_PASS (non-formal)."}.get(reason, reason)
    doc = {
        "audit_skill": audit_skill, "verdict": verdict, "reason_code": reason,
        "summary": "%s %d result(s): %d AUDIT_PASS, %d conditional, %d issue-recorded, %d unfinished; "
                   "non-formal audit." % (reason_text, summary["total"], summary["audit_pass"],
                                          summary["conditional"], summary["issue_recorded"], summary["unfinished"]),
        "audited_input_hashes": hashes,
        "trace_path": "audit/state/reviews/" if unit_reviews or accepted_calls else "audit/state/",
        "thread_id": cited["thread_id"] if cited else None,
        "executor_model": run.get("executor_model"), "executor_family": run.get("executor_family", "anthropic"),
        "reviewer_model": cited["model"] if cited else ENUMS["review_fixed"]["model"],
        "reviewer_family": ENUMS["review_fixed"]["family"],
        "review_independence": independence, "acceptance_status": acceptance,
        "reviewer_reasoning": cited["reasoning"] if cited else ENUMS["review_fixed"]["reasoning"],
        "generated_at": now_iso(),
        "details": {
            "formal_verification": False, "label": "non-formal", "engine": "proofaudit-2.0",
            "assurance": run.get("assurance"), "counts": summary,
            "results": [{"unit_id": u, "label": r["label"], "kind": r["kind"], "state": r["workflow_state"],
                         "verdict": r.get("verdict"),
                         "display": ((r.get("verdict") or "UNFINISHED") + " (non-formal)")}
                        for u, r in sorted(results["results"].items())
                        if r["auditable"] and r["workflow_state"] != "SUPERSEDED"],
            "issues": [{"issue_id": i["issue_id"], "unit_id": i["unit_id"], "severity": i["severity"],
                        "legacy_severity": LEGACY[i["severity"]], "category": i["category"], "state": i["state"],
                        "summary": i["summary"]} for i in issues["issues"]],
            "conditional_results": [u for u, r in results["results"].items()
                                    if r.get("verdict") == "AUDIT_PASS_CONDITIONAL"],
            "warn_reason": "conditional_inputs" if reason == "conditional_inputs" else None,
            "blocking_items": items, "event_head": results["event_head"],
            "finalized": not fprobs, "not_finalized_reasons": fprobs[:5],
            "anchor_waived": bool(run.get("anchor_waived")),
            "trust_model": trust_model_text(run, "cooperative: review traces are self-attested by the executor "
                                                 "(SELF_ATTESTED_TRACE_BOUND), not forgery resistant"),
            "source_set_sha256": manifest["source_set_sha256"] if manifest else None,
            # every model/effort the accepted reviews ran under; more than one in an audit that spans a pin change
            "reviewer_pins": sorted({"%s/%s" % (c["model"], c["reasoning"]) for c in accepted_calls}),
        },
    }
    out = safepaths.confine_export_output(ws, output)
    from .codec import dumps_human
    data = dumps_human(doc).encode("utf-8")
    with ws.tx() as tx:
        tx.write_bytes("paper_audit_export", data)
        ev = tx.commit("export", "workspace", None, detail={"verdict": verdict})
    seq = ev["seq"]
    return {"output": out.as_posix(), "verdict": verdict, "reason_code": reason,
            "review_independence": independence, "acceptance_status": acceptance, "event_head": seq}, \
        (0 if verdict in ("PASS", "WARN", "NOT_APPLICABLE") else 1)


CONTRACT_REQUIRED = ["audit_skill", "verdict", "reason_code", "summary", "audited_input_hashes", "trace_path",
                     "executor_model", "executor_family", "reviewer_model", "reviewer_family",
                     "review_independence", "acceptance_status", "reviewer_reasoning", "generated_at", "details"]


def verify_contract(ws, export_path):
    """Field-by-field check against shared-references/assurance-contract.md (no verifier script exists)."""
    errs = []
    doc = parse_json_strict(Path(export_path).read_bytes())
    for f in CONTRACT_REQUIRED:
        if f not in doc:
            errs.append("missing field %s" % f)
    if doc.get("verdict") not in ENUMS["global_verdict"]:
        errs.append("verdict not one of the 6 allowed values")
    if doc.get("review_independence") not in ("same-family", "cross-family", "deterministic"):
        errs.append("bad review_independence")
    if doc.get("acceptance_status") not in ("provisional", "accepted"):
        errs.append("bad acceptance_status")
    if doc.get("review_independence") == "same-family" and doc.get("acceptance_status") != "provisional":
        errs.append("same-family review must be provisional")
    if doc.get("review_independence") == "cross-family" and not doc.get("thread_id"):
        errs.append("thread_id or agent_id is required for cross-family review")
    trace = ws.root / str(doc.get("trace_path", ""))
    if not trace.is_dir() or not any(trace.iterdir()):
        errs.append("trace_path missing or empty: %s" % doc.get("trace_path"))
    for key, h in (doc.get("audited_input_hashes") or {}).items():
        p = Path(key) if Path(key).is_absolute() else ws.root / key
        if key.startswith("paper/"):
            errs.append("in-paper key must not be prefixed with paper/: %s" % key)
        if not p.exists():
            errs.append("hashed file missing: %s" % key)
        elif sha256_bytes(p.read_bytes()) != h:
            errs.append("STALE: hash mismatch for %s" % key)
    return errs
