"""snapshot / diff / invalidate (conservative: union of syntactic and semantic edges)."""
import json
from pathlib import Path

from . import freeze as fz
from . import tex_index
from .codec import canonical_sha256, parse_json_strict, semantic_token_sha256, sha256_bytes, sha256_text
from .errors import GateError, UsageError
from .registry import ENUMS, AUTHORITY_NAMES
from .state import check_transition
from .store import now_iso

SNAPSHOT_AUTH = ["results", "issues", "inputs", "review_calls", "graph", "semantic_edges", "frozen_manifest"]


def mark_stale(results_doc, unit_ids, reason, skip=(), why=None):
    """STALE the units; `why` {unit: [human-readable cause, ...]} is stored as results[unit].stale_reason so that
    resume can say WHY a unit went stale (R2 #11)."""
    out = []
    for uid in unit_ids:
        if uid in skip:
            continue
        res = results_doc["results"].get(uid)
        if res is None or res["workflow_state"] == "SUPERSEDED":
            continue
        if res["workflow_state"] == "STALE":
            # already STALE: the new cause stays on record (a later source change renews a re-audit duty)
            res["history"].append({"revision": res.get("revision"), "verdict": None, "state": "STALE",
                                   "event": "stale:" + reason, "event_seq": results_doc.get("event_head", 0) + 1})
            old = [x for x in (res.get("stale_reason") or "").split("; ") if x]
            res["stale_reason"] = "; ".join(old + [x for x in ((why or {}).get(uid) or [reason]) if x not in old])
            continue
        check_transition(res["workflow_state"], "STALE")
        res["history"].append({"revision": res.get("revision"), "verdict": res.get("verdict"),
                               "state": res["workflow_state"], "event": "stale:" + reason,
                               "event_seq": results_doc.get("event_head", 0) + 1})
        res["last_verdict"] = res.get("verdict")
        res.update({"workflow_state": "STALE", "stale": True, "verdict": None, "reviewed": False})
        res["stale_reason"] = "; ".join((why or {}).get(uid) or []) or reason
        out.append(uid)
    return out


def _stmt_entry(st):
    sem = st.get("semantic_token_sha256") or (semantic_token_sha256(st["verbatim_latex"])
                                              if st.get("verbatim_latex") else None)
    return {"revision": st["revision"], "kind": st["kind"], "label": st.get("label", ""),
            "statement_id": st["statement_id"], "verbatim_sha256": st["verbatim_sha256"],
            "semantic_token_sha256": sem, "canonical_sha256": st.get("canonical_sha256")}


def _edges_of(ws, graph_edges):
    sem = ws.read_json("semantic_edges") or {"edges": []}
    return [{"from": e["from"], "to": e["to"]} for e in list(graph_edges) + list(sem.get("edges", []))]


def build_state_image(ws, current=False):
    """Image of statements/proofs/sources. current=True re-scans the source files (not the freeze)."""
    run = ws.read_json("run")
    results = ws.read_json("results")
    img = {"sources": {}, "statements": {}, "proofs": {}, "proofs_sem": {}, "new_units": [],
           "fingerprints": None, "edges": []}
    if not current:
        m = ws.read_json("frozen_manifest")
        if m:
            img["sources"] = {f["path"]: f["normalized_sha256"] for f in m["source_files"]}
        for uid, res in results["results"].items():
            if res["workflow_state"] == "SUPERSEDED":
                continue
            st = ws.read_json("statement", unit_id=uid)
            if st:
                img["statements"][uid] = _stmt_entry(st)
        g = ws.read_json("graph") or {"nodes": []}
        img["proofs"] = {n["unit_id"]: n.get("proof_sha256") for n in g["nodes"]}
        img["proofs_sem"] = {n["unit_id"]: n.get("proof_semantic_sha256") for n in g["nodes"]}
        img["fingerprints"] = (m or {}).get("fingerprints")
        img["edges"] = _edges_of(ws, g.get("edges", []))
        return img
    scan = fz.scan_sources(ws, run)
    img["sources"] = {f["path"]: f["normalized_sha256"] for f in scan["files"]}
    old = fz.old_unit_table(ws, results)
    matched, removed = fz.match_units(scan["units"], old)
    tmp, n = [], 0
    for raw, uid in matched:
        if uid is None:
            n += 1
            uid = "NEW-%d" % n
            img["new_units"].append({"temp_id": uid, "kind": raw["kind"], "label": raw["label"]})
        raw["unit_id"] = uid
        tmp.append(raw)
        entry = {"kind": raw["kind"], "label": raw["label"] or "", "verbatim_sha256": sha256_text(raw["verbatim_latex"]),
                 "semantic_token_sha256": semantic_token_sha256(raw["verbatim_latex"]),
                 "revision": old[uid]["revision"] if uid in old else 0, "statement_id": None,
                 "canonical_sha256": (old[uid]["statement"] or {}).get("canonical_sha256") if uid in old else None}
        img["statements"][uid] = entry
    g = tex_index.build_graph(tmp, scan["proofs"], scan["labels"], scan["refs"], sha256_text,
                              sem_fn=semantic_token_sha256)
    img["proofs"] = {nn["unit_id"]: nn.get("proof_sha256") for nn in g["nodes"]}
    img["proofs_sem"] = {nn["unit_id"]: nn.get("proof_semantic_sha256") for nn in g["nodes"]}
    img["fingerprints"] = tex_index.compute_fingerprints(scan["files"], tmp, g["nodes"])
    img["edges"] = _edges_of(ws, g["edges"])
    img["removed_units"] = removed
    return img


def snapshot(ws, kind="manual"):
    if kind not in ENUMS["snapshot_kind"]:
        raise UsageError("bad snapshot kind %r" % kind)
    ws.require_initialized()
    with ws.tx() as tx:
        img = build_state_image(ws, current=False)
        # the source hashes of a snapshot are the *actual* current files
        run = tx.run
        cur_src = {}
        m = ws.read_json("frozen_manifest")
        for f in (m["source_files"] if m else []):
            p = ws.abs_of(f["path"])
            cur_src[f["path"]] = fz.read_source(p)[1]["normalized_sha256"] if p.exists() else None
        auth = {}
        for name in SNAPSHOT_AUTH:
            p = ws.p(name)
            if p.exists():
                auth[ws.rel(name)] = sha256_bytes(p.read_bytes())
        sid = tx.alloc("SNAP")
        body = {"schema_version": "2.0", "snapshot_id": sid, "kind": kind, "created_at": now_iso(),
                "event_head": tx.results["event_head"], "freeze_id": tx.results.get("active_freeze_id"),
                "sources": cur_src, "statements": img["statements"], "proofs": img["proofs"],
                "proofs_sem": img["proofs_sem"], "fingerprints": img["fingerprints"], "edges": img["edges"],
                "authority": auth}
        body["manifest_sha256"] = canonical_sha256(body)
        tx.write_json("snapshot_manifest", body, snapshot_id=sid)
        ev = tx.commit("snapshot", "snapshot", sid, detail={"kind": kind})
    return {"snapshot_id": sid, "kind": kind, "manifest_sha256": body["manifest_sha256"],
            "sources": len(cur_src), "statements": len(img["statements"]), "event_head": ev["seq"]}


def _load_image(ws, ref):
    if ref == "current":
        return build_state_image(ws, current=True)
    m = ws.read_json("snapshot_manifest", snapshot_id=ref)
    if m is None:
        raise UsageError("unknown snapshot %s" % ref)
    body = {k: v for k, v in m.items() if k != "manifest_sha256"}
    if canonical_sha256(body) != m["manifest_sha256"]:
        raise GateError("snapshot %s manifest hash mismatch (tampered)" % ref)
    return {"sources": m["sources"], "statements": m["statements"], "proofs": m["proofs"], "new_units": [],
            "proofs_sem": m.get("proofs_sem") or {}, "fingerprints": m.get("fingerprints"),
            "edges": m.get("edges") or []}


def diff(ws, frm, to="current"):
    """Differences between two images.

    statements_changed  = semantic change (or canonical change); formatting-only edits (comments / whitespace) go to
    statements_reformatted and invalidate nothing. sources_changed makes the diff non-empty on its own. Macro,
    \\newtheorem, preamble, definition and assumption changes are fingerprinted separately; whatever cannot be
    localised sets stale_all (every auditable unit goes STALE on invalidate).
    """
    ws.require_initialized()
    a, b = _load_image(ws, frm), _load_image(ws, to)
    out = {"schema_version": "2.0", "from": frm, "to": to,
           "sources_changed": sorted(p for p in set(a["sources"]) | set(b["sources"])
                                     if a["sources"].get(p) != b["sources"].get(p)),
           "statements_changed": [], "statements_reformatted": [], "statements_added": [],
           "statements_removed": [], "definitions_changed": [], "assumptions_changed": [], "proofs_changed": [],
           "proofs_reformatted": [], "new_units": b.get("new_units", [])}
    for uid in sorted(set(a["statements"]) | set(b["statements"])):
        sa, sb = a["statements"].get(uid), b["statements"].get(uid)
        if sa is None:
            out["statements_added"].append(uid)
        elif sb is None:
            out["statements_removed"].append(uid)
        elif sa["verbatim_sha256"] != sb["verbatim_sha256"] or (
                sa.get("canonical_sha256") != sb.get("canonical_sha256")):
            canon_changed = sa.get("canonical_sha256") != sb.get("canonical_sha256")
            fmt_only = (not canon_changed and sa.get("semantic_token_sha256") is not None
                        and sa.get("semantic_token_sha256") == sb.get("semantic_token_sha256"))
            if fmt_only:
                out["statements_reformatted"].append({"unit_id": uid, "kind": sb["kind"], "label": sb.get("label")})
                continue
            fields = [f for f in ("verbatim_sha256", "semantic_token_sha256", "canonical_sha256")
                      if sa.get(f) != sb.get(f)]
            out["statements_changed"].append({"unit_id": uid, "kind": sb["kind"], "label": sb.get("label"),
                                              "fields": fields, "change_class": "SEMANTIC"})
            if sb["kind"] == "definition":
                out["definitions_changed"].append(uid)
            elif sb["kind"] in ("assumption", "condition", "hypothesis"):
                out["assumptions_changed"].append(uid)
    for uid in sorted(set(a["proofs"]) & set(b["proofs"])):
        pa, pb = (a.get("proofs_sem") or {}).get(uid), (b.get("proofs_sem") or {}).get(uid)
        if pa is not None and pb is not None:
            if pa != pb:
                out["proofs_changed"].append(uid)
            elif a["proofs"][uid] != b["proofs"][uid]:
                out["proofs_reformatted"].append(uid)
        elif a["proofs"][uid] != b["proofs"][uid]:       # no semantic hash on one side: conservative
            out["proofs_changed"].append(uid)
    impact = tex_index.fingerprint_impact(
        a.get("fingerprints"), b.get("fingerprints"), list(a.get("edges", [])) + list(b.get("edges", [])),
        changed_units=[c["unit_id"] for c in out["statements_changed"]], added_units=out["statements_added"],
        removed_units=out["statements_removed"], sources_changed=bool(out["sources_changed"]))
    out.update({
        "fingerprints_available": a.get("fingerprints") is not None and b.get("fingerprints") is not None,
        "macros_changed": impact["macros_changed"], "preamble_changed": impact["preamble_changed"],
        "macro_impacts": impact["macro_impacts"],
        "dependency_statement_units": sorted(impact["statement_units"]),
        "dependency_proof_units": sorted(impact["proof_units"]),
        "stale_all": impact["stale_all"], "stale_all_reasons": impact["reasons"]})
    out["empty"] = not (out["sources_changed"] or out["statements_changed"] or out["statements_reformatted"]
                        or out["statements_added"] or out["statements_removed"] or out["proofs_changed"]
                        or out["proofs_reformatted"] or out["new_units"] or out["macros_changed"]
                        or out["preamble_changed"] or out["stale_all"])
    out["diff_sha256"] = canonical_sha256({k: v for k, v in out.items() if k != "diff_sha256"})
    return out


def invalidate(ws, diff_doc):
    """Mark changed units and all their transitive consumers STALE (proof-only change: the unit and the units that
    cite a label inside that proof). Consumers are traced over the current edges and, when the diff starts at a
    snapshot, that snapshot's edges too: a removed unit keeps no edge in the current graph."""
    ws.require_initialized()
    expect = diff_doc.get("diff_sha256")
    body = {k: v for k, v in diff_doc.items() if k != "diff_sha256"}
    if expect != canonical_sha256(body):
        raise GateError("diff file hash mismatch (edited by hand?)")
    full = ({c["unit_id"] for c in diff_doc["statements_changed"]} | set(diff_doc["statements_removed"])
            | set(diff_doc.get("dependency_statement_units", ())))
    proof_only = (set(diff_doc["proofs_changed"]) | set(diff_doc.get("dependency_proof_units", ()))) - full
    stale_all = bool(diff_doc.get("stale_all"))
    with ws.tx() as tx:
        graph, sem = tx.doc("graph"), tx.doc("semantic_edges")
        old_edges = []
        if diff_doc.get("from") and diff_doc["from"] != "current":
            old_edges = (ws.read_json("snapshot_manifest", snapshot_id=diff_doc["from"]) or {}).get("edges") or []
        both = {"edges": list(graph.get("edges", [])) + list(old_edges)}
        cons = tex_index.transitive_consumers(both, sem, full)
        proof_cons = tex_index.proof_ref_consumers(graph.get("edges", []), proof_only) - full - cons
        # a statement that cites a label inside a changed proof changed its meaning: its consumers rely on it
        stmt_cites = tex_index.statement_proof_ref_units(graph.get("edges", []), proof_only | proof_cons)
        stmt_cons = tex_index.transitive_consumers(both, sem, stmt_cites) - full - cons - stmt_cites
        every = ({u for u, r in tx.results["results"].items() if r.get("auditable")} if stale_all else set())
        targets = sorted((full | cons | proof_only | proof_cons | stmt_cons | every) & set(tx.results["results"]))
        why = {}
        for u in full:
            why.setdefault(u, []).append("statement_changed_or_removed")
        for u in cons - full:
            why.setdefault(u, []).append("depends_on_a_changed_unit")
        for u in proof_only:
            why.setdefault(u, []).append("proof_changed")
        for u in proof_cons - stmt_cites:
            why.setdefault(u, []).append("cites_a_label_inside_a_changed_proof")
        for u in stmt_cites:
            why.setdefault(u, []).append("statement_cites_a_label_inside_a_changed_proof")
        for u in stmt_cons - proof_only - proof_cons:
            why.setdefault(u, []).append("depends_on_a_changed_unit")
        if stale_all:
            for u in every:
                why.setdefault(u, []).append("stale_all: " + "; ".join(diff_doc.get("stale_all_reasons", [])))
        stale = mark_stale(tx.results, targets, "invalidate:" + diff_doc.get("diff_sha256", "")[:19], why=why)
        tx.write_json("invalidation", {
            "schema_version": "2.0", "diff_sha256": diff_doc.get("diff_sha256"),
            "seed_units": sorted(full), "proof_only_units": sorted(proof_only),
            "transitive_consumers": sorted(cons | proof_cons | stmt_cons), "marked_stale": stale,
            "stale_all": stale_all, "stale_all_reasons": diff_doc.get("stale_all_reasons", []),
            "macros_changed": diff_doc.get("macros_changed", []),
            "edge_policy": "union(syntactic, semantic); conservative, no narrowing without reviewer receipt"})
        ev = tx.commit("invalidate", "workspace", None, detail={"marked_stale": stale})
    return {"seed_units": sorted(full), "proof_only_units": sorted(proof_only),
            "transitive_consumers": sorted(cons | proof_cons | stmt_cons), "marked_stale": stale,
            "stale_all": stale_all,
            "stale_all_reasons": diff_doc.get("stale_all_reasons", []), "event_head": ev["seq"]}
