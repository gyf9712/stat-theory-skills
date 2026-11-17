"""Executor local proof-check record (audit/04_local_checks/<unit>/check.json), bound by hash to the
current statement and proof span. CHECKING->CHECKED needs it; finalize-result re-verifies it."""
from . import schemas
from .errors import GateError, SchemaError
from .registry import ENUMS

SUBMIT_FIELDS = ["unit_id", "statement_sha256", "proof_sha256", "verification_status", "steps", "sketch_class",
                 "dropped_term_ledger", "input_ids", "theory_logic"]
THEORY_FIELDS = ["schema_version", "registry_sha256", "route_sha256", "probe_bundle_sha256", "pattern_ids", "stages"]
_STAGE_FIELDS = ["stage_id", "status", "blocked_by", "precondition_results", "probe_ids"]
_PRE_FIELDS = ["pattern_id", "variant_id", "hypothesis_set_id", "hypothesis_id", "status", "support_refs"]


def validate_theory_logic(tl, where="local-check.theory_logic"):
    """Schema check of the optional theory_logic block (pattern/stage accounting; see theory-patterns/)."""
    k = schemas._Chk(tl, where)
    if not k.ok_dict():
        return k.errs
    k.field("schema_version", (str,), nonempty=True)
    k.field("registry_sha256", (str,), pattern=schemas.SHA_RE)
    k.field("route_sha256", (str,), pattern=schemas.SHA_RE)
    k.field("probe_bundle_sha256", (str, type(None)), pattern=schemas.SHA_RE, required=False)
    k.str_list("pattern_ids")
    seen = set()
    for i, s in enumerate(k.field("stages", (list,)) or []):
        sk = schemas._Chk(s, "%s.stages[%d]" % (where, i))
        if not sk.ok_dict():
            k.errs.extend(sk.errs)
            continue
        sid = sk.field("stage_id", (str,), nonempty=True)
        sk.field("status", (str,), enum=ENUMS["theory_stage_status"])
        sk.str_list("blocked_by")
        pids = sk.str_list("probe_ids")
        for p in pids or []:
            if isinstance(p, str) and p not in ENUMS["theory_probe_id"]:
                sk.err("probe_id %r not in %s" % (p, ENUMS["theory_probe_id"]))
        for j, pr in enumerate(sk.field("precondition_results", (list,)) or []):
            pk = schemas._Chk(pr, "%s.precondition_results[%d]" % (sk.where, j))
            if pk.ok_dict():
                for f in ("pattern_id", "variant_id", "hypothesis_set_id", "hypothesis_id"):
                    pk.field(f, (str,), nonempty=True)
                st = pk.field("status", (str,), enum=ENUMS["theory_precondition_status"])
                refs = pk.str_list("support_refs")
                if st == "ESTABLISHED" and not refs:
                    pk.err("ESTABLISHED needs support_refs")
                pk.unknown(_PRE_FIELDS)
            sk.errs.extend(pk.errs)
        sk.unknown(_STAGE_FIELDS)
        if sid in seen:
            sk.err("duplicate stage_id %r" % sid)
        seen.add(sid)
        k.errs.extend(sk.errs)
    k.unknown(THEORY_FIELDS)
    return k.errs


def theory_problems(ws, unit_id, chk, cur):
    """Cross-checks of theory_logic against the bound route/probe bundle and the registry. [] when absent or sound."""
    tl = chk.get("theory_logic")
    if tl is None:
        return []
    errs = []
    try:
        from .theory import registry as treg
    except ImportError:
        return ["theory_logic present but the proofaudit.theory package is not installed"]
    route = ws.read_json("theory_route", unit_id=unit_id)
    if route is None:
        return ["theory_logic present but no theory_route.json recorded for this unit"]
    if route.get("route_sha256") != tl.get("route_sha256"):
        errs.append("theory_logic is bound to a different route (stale route_sha256)")
    try:
        reg = treg.load_registry(local_dir=route.get("overlay_dir") or None)
    except Exception as exc:  # fail closed on any registry problem
        return errs + ["theory registry cannot be loaded: %s" % exc]
    if route.get("registry_sha256") != reg.registry_sha256 or tl.get("registry_sha256") != reg.registry_sha256:
        errs.append("theory registry changed since the route/check was recorded (stale registry_sha256)")
    if route.get("statement_semantic_sha256") not in (None, cur.get("statement_semantic_sha256")):
        errs.append("theory route is bound to a different statement (semantic hash changed)")
    if route.get("proof_semantic_sha256") != cur.get("proof_semantic_sha256"):
        errs.append("theory route is bound to a different proof span")
    if sorted(tl.get("pattern_ids") or []) != sorted(route.get("required_pattern_ids") or []):
        errs.append("theory_logic.pattern_ids must equal the REQUIRED patterns of the bound route")
    possible = sorted(a["pattern_id"] for a in route.get("activations") or [] if a.get("activation") == "POSSIBLE")
    if possible or route.get("unresolved_possible"):
        errs.append("route has unresolved POSSIBLE activations: %s" % sorted(set(possible) | set(route.get("unresolved_possible") or [])))
    stages = {s["stage_id"]: s for s in tl.get("stages") or []}
    bad = [s for s in stages if s not in reg.stages]
    if bad:
        errs.append("unknown stage ids %s" % bad)
    else:
        derived = treg.derive_blocked_by({s: v["status"] for s, v in stages.items()}, reg)
        for sid, v in stages.items():
            if sorted(v.get("blocked_by") or []) != sorted(derived.get(sid, [])):
                errs.append("stage %s blocked_by %s differs from derived %s" % (
                    sid, sorted(v.get("blocked_by") or []), sorted(derived.get(sid, []))))
    sts = [v.get("status") for v in stages.values()]
    status = chk.get("verification_status")
    if any(s in ("BLOCKED", "UNRESOLVED") for s in sts) and status != "NOT_CHECKED":
        errs.append("a BLOCKED/UNRESOLVED theory stage forces verification_status NOT_CHECKED")
    if status == "VERIFIED" and any(s not in ("PASS", "NOT_APPLICABLE") for s in sts):
        errs.append("VERIFIED requires every theory stage PASS or NOT_APPLICABLE")
    if status == "CONDITIONALLY_VERIFIED" and (any(s in ("FAIL", "BLOCKED", "UNRESOLVED") for s in sts)
                                               or "CONDITIONAL" not in sts):
        errs.append("CONDITIONALLY_VERIFIED needs a CONDITIONAL theory stage and no FAIL/BLOCKED/UNRESOLVED")
    if status == "GAP_FOUND" and "FAIL" not in sts:
        errs.append("GAP_FOUND with theory_logic needs at least one FAIL theory stage")
    if "FAIL" in sts and status in ENUMS["local_check_passing_status"]:
        errs.append("a FAIL theory stage cannot coexist with a passing verification_status")
    if tl.get("probe_bundle_sha256"):
        bundle = ws.read_json("theory_probe_bundle", unit_id=unit_id)
        if bundle is None or bundle.get("probe_bundle_sha256") != tl["probe_bundle_sha256"]:
            errs.append("theory probe bundle missing or stale (probe_bundle_sha256)")
    return errs


def validate_submission(sub):
    k = schemas._Chk(sub, "local-check")
    if not k.ok_dict():
        return k.errs
    k.field("unit_id", (str,), pattern=schemas.ID_RE["unit"])
    k.field("statement_sha256", (str,), pattern=schemas.SHA_RE, required=False)
    k.field("proof_sha256", (str, type(None)), required=False)
    k.field("verification_status", (str,), enum=ENUMS["local_check_status"])
    k.field("sketch_class", (str,), enum=ENUMS["local_check_sketch_class"])
    steps = k.field("steps", (list,))
    seen = set()
    for i, s in enumerate(steps or []):
        sk = schemas._Chk(s, "local-check.steps[%d]" % i)
        if sk.ok_dict():
            sid = sk.field("step_id", (str,), nonempty=True)
            sk.field("claim", (str,), nonempty=True)
            sk.field("justification", (str,), nonempty=True)
            sk.field("status", (str,), enum=ENUMS["local_check_step_status"])
            sk.unknown(["step_id", "claim", "justification", "status"])
            if sid in seen:
                sk.err("duplicate step_id %r" % sid)
            seen.add(sid)
        k.errs.extend(sk.errs)
    led = k.field("dropped_term_ledger", (list,))
    for i, e in enumerate(led or []):
        ek = schemas._Chk(e, "local-check.dropped_term_ledger[%d]" % i)
        if ek.ok_dict():
            ek.field("term", (str,), nonempty=True)
            ek.field("disposition", (str,), enum=ENUMS["dropped_term_disposition"])
            sid = ek.field("step_id", (str,), nonempty=True)
            if isinstance(sid, str) and sid and sid not in seen:
                ek.err("step_id %r is not a step of this local check (known: %s)" % (sid, sorted(seen)))
            ek.unknown(["term", "disposition", "step_id"])
        k.errs.extend(ek.errs)
    k.str_list("input_ids")
    if sub.get("theory_logic") is not None:
        k.errs.extend(validate_theory_logic(sub["theory_logic"]))
    k.unknown(SUBMIT_FIELDS)
    return k.errs


def current_bindings(ws, results_doc, graph_doc, unit_id):
    res = results_doc["results"].get(unit_id)
    if res is None:
        raise GateError("unknown unit %s" % unit_id)
    st = ws.read_json("statement", unit_id=unit_id)
    node = next((n for n in graph_doc.get("nodes", []) if n["unit_id"] == unit_id), None)
    return {"statement_id": res["source_statement_id"], "statement_sha256": st["verbatim_sha256"],
            "statement_semantic_sha256": st.get("semantic_token_sha256"),
            "proof_semantic_sha256": node.get("proof_semantic_sha256") if node else None,
            "proof_sha256": node.get("proof_sha256") if node else None}


def _lineage_ok(ws, unit_id, chk, st):
    """True when the check was written against an OLDER revision reachable from the current statement through
    FORMATTING_ONLY revisions only, all with the same semantic token hash (comment/whitespace edits). The old text
    hash is kept as provenance; any semantic revision in between breaks the chain."""
    cur_sem = st.get("semantic_token_sha256")
    if not cur_sem:
        return False
    rev, seen = st, set()
    while rev and rev.get("change_class") == "FORMATTING_ONLY" and rev.get("previous_revision") is not None:
        prev_no = rev["previous_revision"]
        if prev_no in seen:
            return False
        seen.add(prev_no)
        prev = ws.read_json("statement_revision", unit_id=unit_id, revision=prev_no)
        if not prev or prev.get("semantic_token_sha256") != cur_sem:
            return False
        if prev.get("statement_id") == chk.get("statement_id") and prev.get("verbatim_sha256") == chk.get(
                "statement_sha256"):
            return True
        rev = prev
    return False


def rebind_local_check(ws, unit_id, old_stmt, new_stmt, tx=None):
    """Mechanically rebind the stored local check to a FORMATTING_ONLY successor statement (same semantic token
    hash). The old statement id/hash stay in `rebound_from` as provenance. Returns the new record, or None when the
    check does not exist, is not bound to old_stmt, or the semantic hashes differ (then the unit must go STALE).
    With tx=<open Tx> the file is written into that transaction (caller commits); without it a small transaction of
    its own is committed (event rebind_local_check)."""
    chk = ws.read_json("local_check", unit_id=unit_id)
    if chk is None:
        return None
    if chk.get("statement_sha256") != old_stmt.get("verbatim_sha256") or chk.get("statement_id") != old_stmt.get(
            "statement_id"):
        return None
    osem, nsem = old_stmt.get("semantic_token_sha256"), new_stmt.get("semantic_token_sha256")
    if not osem or osem != nsem:
        return None
    new = dict(chk)
    new["statement_id"], new["statement_sha256"] = new_stmt["statement_id"], new_stmt["verbatim_sha256"]
    new["rebound_from"] = list(chk.get("rebound_from") or []) + [{
        "statement_id": old_stmt["statement_id"], "statement_sha256": old_stmt["verbatim_sha256"],
        "semantic_token_sha256": osem, "proof_sha256": chk.get("proof_sha256")}]
    if tx is not None:
        tx.write_json("local_check", new, unit_id=unit_id)
        return new
    with ws.tx() as t:
        t.write_json("local_check", new, unit_id=unit_id)
        t.commit("rebind_local_check", "result", unit_id,
                 detail={"from": old_stmt["statement_id"], "to": new_stmt["statement_id"]})
    return new


def build_record(ws, results_doc, graph_doc, inputs_doc, unit_id, sub, event_seq):
    errs = validate_submission(sub)
    schemas.raise_if(errs, "local-check")
    if sub["unit_id"] != unit_id:
        raise SchemaError("unit mismatch", errors=["unit_id"])
    cur = current_bindings(ws, results_doc, graph_doc, unit_id)
    if sub.get("statement_sha256") not in (None, cur["statement_sha256"]):
        raise GateError("local-check was written against a different statement hash than the current one")
    if "proof_sha256" in sub and sub["proof_sha256"] != cur["proof_sha256"]:
        raise GateError("local-check was written against a different proof span hash than the current one")
    own = {i["input_id"] for i in inputs_doc.get("inputs", []) if i["consumer_unit_id"] == unit_id}
    bad = [x for x in sub["input_ids"] if x not in own]
    if bad:
        raise GateError("local-check input_ids not recorded for this unit: %s" % bad)
    rec = {"schema_version": "2.0", "unit_id": unit_id, "statement_id": cur["statement_id"],
           "statement_sha256": cur["statement_sha256"], "proof_sha256": cur["proof_sha256"],
           "verification_status": sub["verification_status"], "steps": sub["steps"],
           "sketch_class": sub["sketch_class"], "dropped_term_ledger": sub["dropped_term_ledger"],
           "input_ids": sorted(set(sub["input_ids"])), "recorded_event_seq": event_seq}
    if sub.get("theory_logic") is not None:
        rec["theory_logic"] = sub["theory_logic"]
        tp = theory_problems(ws, unit_id, rec, cur)
        if tp:
            raise GateError("theory_logic rejected: " + "; ".join(tp))
    return rec


def problems(ws, results_doc, graph_doc, issues_doc, inputs_doc, unit_id):
    """Everything that stops a unit from being CHECKED / finalized. Empty list = the local check holds."""
    errs = []
    chk = ws.read_json("local_check", unit_id=unit_id)
    if chk is None:
        return ["no local check recorded (record --kind local-check)"]
    errs += ["local-check file: " + e for e in validate_submission(
        {k: chk.get(k) for k in SUBMIT_FIELDS if k in chk})]
    try:
        cur = current_bindings(ws, results_doc, graph_doc, unit_id)
    except GateError as exc:
        return errs + [exc.message]
    if chk.get("statement_sha256") != cur["statement_sha256"] or chk.get("statement_id") != cur["statement_id"]:
        if not _lineage_ok(ws, unit_id, chk, ws.read_json("statement", unit_id=unit_id)):
            errs.append("local check is bound to a different statement (stale: statement hash/revision changed)")
    if chk.get("proof_sha256") != cur["proof_sha256"]:
        errs.append("local check is bound to a different proof span (stale: proof hash changed)")
    status, sketch = chk.get("verification_status"), chk.get("sketch_class")
    steps = chk.get("steps") or []
    if not steps:
        errs.append("local check has no steps")
    if sketch == "SKETCH_OPEN":
        errs.append("proof sketch is not closed (sketch_class SKETCH_OPEN)")
    gap_ok = status == "GAP_FOUND"
    if status not in ENUMS["local_check_passing_status"] and not gap_ok:
        errs.append("local check verification_status %s does not allow CHECKED" % status)
    if sketch == "NO_PROOF" and not gap_ok:
        errs.append("no proof exists for this result; only GAP_FOUND (with an issue) may proceed")
    if status == "VERIFIED" and any(s.get("status") != "OK" for s in steps):
        errs.append("VERIFIED requires every step OK")
    if status == "CONDITIONALLY_VERIFIED" and (any(s.get("status") == "GAP" for s in steps)
                                               or not any(s.get("status") == "CONDITIONAL" for s in steps)):
        errs.append("CONDITIONALLY_VERIFIED needs at least one CONDITIONAL and no GAP step")
    if status in ENUMS["local_check_passing_status"]:
        if any(e.get("disposition") == "OPEN" for e in chk.get("dropped_term_ledger") or []):
            errs.append("dropped-term ledger has OPEN entries")
    if gap_ok:
        live = [i for i in issues_doc.get("issues", []) if i["unit_id"] == unit_id and i["state"] != "DISMISSED"]
        if not live:
            errs.append("GAP_FOUND needs at least one recorded (non-dismissed) issue for this unit")
    mine = [i for i in inputs_doc.get("inputs", []) if i["consumer_unit_id"] == unit_id]
    listed = set(chk.get("input_ids") or [])
    missing = [i["input_id"] for i in mine if i["input_id"] not in listed]
    if missing:
        errs.append("local check does not list recorded input(s) %s (re-record the local check)" % missing)
    errs += theory_problems(ws, unit_id, chk, cur)
    return errs


def conditional(chk):
    return bool(chk) and (chk.get("verification_status") == "CONDITIONALLY_VERIFIED")
