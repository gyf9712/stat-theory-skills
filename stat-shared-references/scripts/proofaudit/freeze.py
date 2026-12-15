"""init, source scan, statement freeze (verbatim + canonical object), fresh-source checks."""
import copy
import re
import subprocess
import sys
from pathlib import Path

from . import __version__, tex_index
from .codec import (canonical_sha256, classify_text_change, ext, read_source, semantic_token_sha256, sha256_text,
                    statement_hashes)
from .errors import GateError, StaleError, UsageError
from .registry import ENUMS, ENUMS_PATH, PATHS_PATH, INIT_DIRS
from .state import check_transition
from .store import Workspace, now_iso

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
BLOCKING_AMBIGUITY = ("INDEX_AMBIGUOUS:nested_theorem_env", "INDEX_AMBIGUOUS:unmatched_begin",
                      "INDEX_AMBIGUOUS:unmatched_end")


# ---------------------------------------------------------------- init
def init_workspace(ws, main, supplement=None, supplement_mode="none", assurance="draft",
                   reference_mode="single-file", executor_model="claude-sonnet-5-5", audit_id=None,
                   anchor_required=False, anchor_waived=False, main_labels=None):
    """Create the workspace. assurance, the anchor policy (anchor_required / anchor_waived) and the explicit main
    labels are written in the SAME transaction as the init event: a crash can never leave assurance=submission
    without its anchor policy."""
    for label, p in (("--main", main), ("--supplement", supplement)):
        if p is None:
            continue
        if not Path(p).is_absolute():
            raise UsageError("%s must be an absolute path: %s" % (label, p))
        if not ext(p).is_file():
            raise UsageError("%s file not found: %s" % (label, p))
    if supplement_mode not in ENUMS["supplement_mode"]:
        raise UsageError("bad --supplement-mode %r" % supplement_mode)
    if supplement and supplement_mode == "none":
        raise UsageError("--supplement given but --supplement-mode is none")
    if assurance not in ENUMS["assurance"]:
        raise UsageError("bad --assurance %r" % assurance)
    ws.root.mkdir(parents=True, exist_ok=True)
    for name in INIT_DIRS:
        ws.p(name).mkdir(parents=True, exist_ok=True)
    with ws.tx() as tx:
        if ws.initialized():
            raise UsageError("workspace already initialized: %s" % ws.root)
        stamp = now_iso()[:10].replace("-", "")
        run = tx.run
        run.update({
            "audit_id": audit_id or "PA-%s-001" % stamp, "run_id": "RUN-0001", "paper_root": ws.root.as_posix(),
            "main": ws.relpath_of(main), "supplement": ws.relpath_of(supplement) if supplement else None,
            "supplement_mode": supplement_mode, "reference_mode": reference_mode, "assurance": assurance,
            "formal_verification": False, "executor_model": executor_model, "executor_family": "anthropic",
            "phase": "INITIALIZED", "created_at": now_iso(), "tool_version": __version__,
        })
        if anchor_required:
            run["anchor_required"] = True
        if anchor_waived:
            run["anchor_waived"] = True
        labels = sorted({str(x).strip() for x in (main_labels or []) if str(x).strip()})
        if labels:
            run["main_labels"] = labels
        tx.touch("run")
        r = tx.results
        r.update({"audit_id": run["audit_id"], "run_id": run["run_id"], "paper_root": run["paper_root"],
                  "formal_verification": False, "assurance": assurance, "reference_mode": reference_mode,
                  "supplement_mode": supplement_mode, "active_freeze_id": None})
        tx.touch("review_calls")
        tx.touch("issues")
        tx.touch("inputs")
        ev = tx.commit("init", detail={"main": run["main"], "supplement": run["supplement"],
                                       "anchor_required": bool(anchor_required), "anchor_waived": bool(anchor_waived),
                                       "main_labels": labels})
    out = {"workspace": ws.root.as_posix(), "audit_id": run["audit_id"], "event_head": ev["seq"]}
    if anchor_required or anchor_waived or labels:
        out.update({"anchor_required": bool(anchor_required), "anchor_waived": bool(anchor_waived),
                    "main_labels": labels})
    return out


# ---------------------------------------------------------------- source handling
def source_paths(ws, run):
    main = ws.abs_of(run["main"])
    paths = [main]
    sup = ws.abs_of(run["supplement"]) if run.get("supplement") else None
    if sup:
        paths.append(sup)
    return paths, sup


def scan_sources(ws, run):
    """Read every source file (main, supplement and \\input closure). Pure read."""
    cache = {}

    def read_text(p):
        key = str(Path(p).resolve())
        if key not in cache:
            cache[key] = read_source(p)
        return cache[key][0]

    roots, _ = source_paths(ws, run)
    order, warns = [], []
    for root in roots:
        o, w = tex_index.discover_inputs(root, read_text, root=ws.root)
        for p in o:
            if p not in order:
                order.append(p)
        warns.extend(w)
    files = []
    for p in order:
        text, info = cache[str(p.resolve())]
        rel = ws.relpath_of(p)
        files.append(dict(path=rel, **{k: info[k] for k in ("raw_sha256", "normalized_sha256", "size",
                                                           "encoding", "line_endings", "replacement_chars")}))
        files[-1]["_text"] = text
        if tex_index.is_style_path(p):
            files[-1]["role"] = "style"      # workspace-local .sty/.cls pulled in by usepackage / documentclass
    extra = {}
    for f in files:
        e, _ = tex_index.discover_theorem_envs(f["_text"])
        extra.update(e)
    raw_units, raw_proofs, labels, refs, ambiguities, warnings = [], [], [], [], [], list(warns)
    warnings.extend(dict(w) for w in tex_index.ALIAS_WARNINGS)
    for f in files:
        if f.get("role") == "style":
            # preamble code: its macros and newtheorem declarations count (fingerprints, theorem envs) but it holds
            # no theorem units; a begin inside a macro body must not raise INDEX_AMBIGUOUS
            if f["replacement_chars"]:
                warnings.append({"code": "replacement_chars", "path": f["path"], "count": f["replacement_chars"]})
            continue
        res = tex_index.extract_file(f["path"], f["_text"], extra)
        raw_units.extend(res["units"])
        raw_proofs.extend(res["proofs"])
        labels.extend(res["labels"])
        refs.extend(res["refs"])
        ambiguities.extend(res["ambiguities"])
        warnings.extend(res["warnings"])
        if f["replacement_chars"]:
            warnings.append({"code": "replacement_chars", "path": f["path"], "count": f["replacement_chars"]})
    return {"files": files, "units": raw_units, "proofs": raw_proofs, "labels": labels, "refs": refs,
            "ambiguities": ambiguities, "warnings": warnings}


def source_set_sha(files):
    return canonical_sha256(sorted([[f["path"], f["normalized_sha256"]] for f in files]))


def check_fresh(ws):
    """Raise StaleError when any frozen source file no longer matches the active freeze."""
    m = ws.read_json("frozen_manifest")
    if m is None:
        return None
    changed = []
    for f in m["source_files"]:
        p = ws.abs_of(f["path"])
        if not p.exists():
            changed.append({"path": f["path"], "reason": "missing"})
            continue
        _, info = read_source(p)
        if info["normalized_sha256"] != f["normalized_sha256"]:
            changed.append({"path": f["path"], "reason": "content_changed"})
    if changed:
        raise StaleError("workspace is stale: source files changed since %s" % m["freeze_id"], changed=changed,
                         hint="run freeze --new-revision, then diff/invalidate")
    return m


def match_units(raw_units, old_units):
    """old_units: unit_id -> {label, kind, source_path, ordinal_in_kind, verbatim_sha256}.
    Returns list of (raw, matched_unit_id or None)."""
    labels_new = {}
    for r in raw_units:
        if r["label"]:
            labels_new.setdefault(r["label"], []).append(r)
    taken, out = set(), []
    old_by_label = {}
    for uid, o in old_units.items():
        if o.get("label"):
            old_by_label.setdefault(o["label"], []).append(uid)
    # pass 1: labels (unique on both sides)
    for r in raw_units:
        uid = None
        if r["label"] and len(labels_new[r["label"]]) == 1 and len(old_by_label.get(r["label"], [])) == 1:
            cand = old_by_label[r["label"]][0]
            if cand not in taken:
                uid = cand
        r["_uid"] = uid
        if uid:
            taken.add(uid)
    # pass 2: position among unlabeled
    for r in raw_units:
        if r["_uid"] or r["label"]:
            continue
        for uid, o in old_units.items():
            if uid in taken or o.get("label"):
                continue
            if (o["source_path"], o["kind"], o["ordinal_in_kind"]) == (r["source_path"], r["kind"],
                                                                       r["ordinal_in_kind"]):
                r["_uid"] = uid
                taken.add(uid)
                break
    # pass 3: identical verbatim
    for r in raw_units:
        if r["_uid"]:
            continue
        v = sha256_text(r["verbatim_latex"])
        for uid, o in old_units.items():
            if uid not in taken and o.get("verbatim_sha256") == v and o["kind"] == r["kind"]:
                r["_uid"] = uid
                taken.add(uid)
                break
    return [(r, r["_uid"]) for r in raw_units], sorted(set(old_units) - taken)


def old_unit_table(ws, results_doc):
    table = {}
    for uid, res in results_doc["results"].items():
        if res.get("workflow_state") == "SUPERSEDED":
            continue
        st = ws.read_json("statement", unit_id=uid)
        table[uid] = {"label": res.get("label"), "kind": res["kind"], "source_path": res["source_path"],
                      "ordinal_in_kind": res.get("ordinal_in_kind"),
                      "verbatim_sha256": st["verbatim_sha256"] if st else None,
                      "revision": res.get("revision", 1), "statement": st}
    return table


def proof_index_supports_freeze():
    p = SCRIPTS_DIR / "proof_index.py"
    try:
        return p.is_file() and "--freeze-statements" in p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def _crosscheck_proof_index(ws, run, labels):
    """If proof_index.py supports --freeze-statements, compare label sets. Returns a warning dict;
    freeze(strict_crosscheck=True) turns a label mismatch into a blocking error. Known, documented differences
    between the two indexers: proof_index.py inventories remark/example by default (proofaudit only when
    enums.json `inventory_kinds` lists them) and its KIND_ALIASES / prefix aliases (thmA, lemmaB) are broader than
    enums.json env_aliases."""
    if not proof_index_supports_freeze():
        return None
    import json
    import tempfile
    try:
        with tempfile.TemporaryDirectory(prefix="pa_xcheck_") as td:
            outp = Path(td) / "statements.json"
            cmd = [sys.executable, str(SCRIPTS_DIR / "proof_index.py"), "--main", str(ws.abs_of(run["main"])),
                   "--freeze-statements", str(outp), "--supplement-mode", run.get("supplement_mode", "none")]
            if run.get("supplement"):
                cmd += ["--supplement", str(ws.abs_of(run["supplement"]))]
            proc = subprocess.run(cmd, capture_output=True, timeout=60)
            if not outp.exists():
                return {"code": "proof_index_crosscheck_failed",
                        "error": "proof_index.py wrote no statements (exit %s): %s" % (
                            proc.returncode, proc.stderr.decode("utf-8", "replace")[-300:])}
            doc = json.loads(outp.read_bytes().decode("utf-8"))
        theirs = {x["result_id"] for x in doc.get("statements", []) if x.get("result_id")}
        mine = {l for l in labels if l}
        if theirs != mine:
            return {"code": "proof_index_label_mismatch", "only_proof_index": sorted(theirs - mine),
                    "only_builtin": sorted(mine - theirs), "kind_sets": tex_index.kind_sets(),
                    "alias_source": tex_index.ALIAS_SOURCE}
        return {"code": "proof_index_crosscheck_ok"}
    except Exception as exc:  # noqa: BLE001
        return {"code": "proof_index_crosscheck_failed", "error": str(exc)}


def statement_object(unit_id, revision, raw, file_sha, change_class="INITIAL"):
    h = statement_hashes(raw["verbatim_latex"])
    return {
        "schema_version": "2.0",
        "statement_id": "ST-%s-r%03d" % (unit_id, revision),
        "unit_id": unit_id, "revision": revision, "kind": raw["kind"], "label": raw["label"] or "",
        "source": {"path": raw["source_path"], "line_start": raw["line_start"], "line_end": raw["line_end"],
                   "normalized_char_start": raw["char_start"], "normalized_char_end": raw["char_end"],
                   "source_file_sha256": file_sha},
        "verbatim_latex": raw["verbatim_latex"], "verbatim_sha256": sha256_text(raw["verbatim_latex"]),
        "lf_normalized_sha256": h["lf_normalized_sha256"], "semantic_token_sha256": h["semantic_token_sha256"],
        "change_class": change_class,
        "gate": {"status": "UNREVIEWED", "review_call_id": None, "reviewed_statement_sha256": None,
                 "reviewed_verbatim_sha256": None},
    }


# ---------------------------------------------------------------- freeze
def freeze(ws, new_revision=False, allow_ambiguous=False, strict_crosscheck=False, no_strict_crosscheck=False):
    """strict_crosscheck: block when proof_index.py and the built-in indexer disagree. It is ON by default for a
    submission-assurance workspace (R2 #14); `no_strict_crosscheck=True` (CLI --no-strict-crosscheck) turns that
    default off for a draft-style run. An explicit strict_crosscheck=True always wins."""
    from . import diffing  # local import (diffing imports freeze)
    ws.require_initialized()
    rebind_items = []
    with ws.tx() as tx:
        run, results = tx.run, tx.results
        if not strict_crosscheck and run.get("assurance") == "submission" and not no_strict_crosscheck:
            strict_crosscheck = True
        old_manifest = ws.read_json("frozen_manifest")
        if old_manifest and not new_revision:
            raise UsageError("already frozen as %s; use --new-revision to refreeze" % old_manifest["freeze_id"])
        if new_revision and not old_manifest:
            raise UsageError("nothing frozen yet; run freeze without --new-revision first")
        scan = scan_sources(ws, run)
        blocking = [a for a in scan["ambiguities"] if a["code"] in BLOCKING_AMBIGUITY]
        dup_units = {}
        for r in scan["units"]:
            if r["label"]:
                dup_units.setdefault(r["label"], []).append(r["source_path"])
        dups = {k: v for k, v in dup_units.items() if len(v) > 1}
        if dups:
            blocking.append({"code": "INDEX_AMBIGUOUS:duplicate_label", "labels": dups})
        if blocking and not allow_ambiguous:
            raise GateError("freeze refused: %d ambiguity finding(s); fix the source or pass --allow-ambiguous"
                            % len(blocking), ambiguities=blocking)
        old_table = old_unit_table(ws, results) if old_manifest else {}
        matched, removed = match_units(scan["units"], old_table)
        file_sha = {f["path"]: f["normalized_sha256"] for f in scan["files"]}
        created, revised, unchanged = [], [], []
        units_for_graph, stmt_new = [], {}
        for raw, uid in matched:
            if uid is None:
                uid = tx.alloc("U")
                raw["_new"] = True
            raw["unit_id"] = uid
            units_for_graph.append(raw)
        graph = tex_index.build_graph(units_for_graph, scan["proofs"], scan["labels"], scan["refs"], sha256_text,
                                      sem_fn=semantic_token_sha256)
        sem = tx.doc("semantic_edges")
        old_graph = ws.read_json("graph")
        old_proof = {n["unit_id"]: n.get("proof_sha256") for n in (old_graph or {}).get("nodes", [])}
        old_proof_sem = {n["unit_id"]: n.get("proof_semantic_sha256") for n in (old_graph or {}).get("nodes", [])}
        freeze_id = tx.alloc("FRZ")
        revision = (old_manifest["revision"] + 1) if old_manifest else 1
        changed_stmt_units, reformatted, locator_refresh = [], [], []
        for raw in units_for_graph:
            uid = raw["unit_id"]
            sha = sha256_text(raw["verbatim_latex"])
            if raw.get("_new"):
                rev, st = 1, statement_object(uid, 1, raw, file_sha[raw["source_path"]])
                created.append(uid)
                stmt_new[uid] = st
            else:
                old = old_table[uid]
                if old["verbatim_sha256"] == sha:
                    unchanged.append(uid)
                    rev = old["revision"]
                    st = None
                    locator_refresh.append(raw)
                else:
                    rev = old["revision"] + 1
                    oldst = old["statement"] or {}
                    cls = (classify_text_change(oldst["verbatim_latex"], raw["verbatim_latex"])
                           if oldst.get("verbatim_latex") else "SEMANTIC")
                    if cls == "FORMATTING_ONLY":
                        # comment / whitespace edit: new immutable revision file, but verdicts, canonical form and
                        # gate carry over (the reviewed meaning is unchanged) and nothing goes stale
                        st = statement_object(uid, rev, raw, file_sha[raw["source_path"]], "FORMATTING_ONLY")
                        for k in ("canonical", "canonical_sha256", "gate"):
                            if k in oldst:
                                st[k] = copy.deepcopy(oldst[k])
                        st["previous_revision"] = old["revision"]
                        stmt_new[uid] = st
                        reformatted.append(uid)
                        if ws.p("local_check", unit_id=uid).exists():
                            rebind_items.append((uid, old["statement"]["statement_id"], st["statement_id"]))
                    else:
                        st = statement_object(uid, rev, raw, file_sha[raw["source_path"]], "SEMANTIC")
                        stmt_new[uid] = st
                        revised.append(uid)
                        changed_stmt_units.append(uid)
            auditable = raw["kind"] in tex_index.AUDITABLE_KINDS
            if raw.get("_new"):
                check_transition("DISCOVERED", "STATEMENT_FROZEN")
                results["results"][uid] = {
                    "label": raw["label"] or "", "kind": raw["kind"], "auditable": auditable,
                    "source_path": raw["source_path"], "ordinal_in_kind": raw["ordinal_in_kind"],
                    "source_statement_id": "ST-%s-r%03d" % (uid, rev), "revision": rev,
                    "workflow_state": "STATEMENT_FROZEN", "verdict": None, "reviewed": False, "stale": False,
                    "dependency_ids": [], "input_ids": [], "issue_ids": [], "evidence_ids": [],
                    "review_call_ids": [], "artifact_refs": [], "history": [],
                }
            else:
                res = results["results"][uid]
                res["source_path"], res["ordinal_in_kind"] = raw["source_path"], raw["ordinal_in_kind"]
                res["label"] = raw["label"] or ""
                if st is not None and st["change_class"] == "FORMATTING_ONLY":
                    res["history"].append({"revision": res.get("revision"), "verdict": res.get("verdict"),
                                           "state": res["workflow_state"], "event": "formatting_only_revision"})
                    res["revision"], res["source_statement_id"] = rev, st["statement_id"]
                elif st is not None:
                    _reset_for_new_revision(res, st, rev, results.get("event_head", 0) + 1)
        for uid in removed:
            res = results["results"][uid]
            res["history"].append({"revision": res.get("revision"), "verdict": res.get("verdict"),
                                   "state": res["workflow_state"], "event": "removed_from_source",
                                   "event_seq": results.get("event_head", 0) + 1})
            res["workflow_state"], res["verdict"], res["reviewed"] = "SUPERSEDED", None, False
        # statements: immutable revision files + current pointer
        for uid, st in stmt_new.items():
            rp = ws.p("statement_revision", unit_id=uid, revision=st["revision"])
            if rp.exists():
                raise GateError("refusing to overwrite immutable statement revision %s" % rp.name)
            tx.write_json("statement_revision", st, unit_id=uid, revision=st["revision"])
            tx.write_json("statement", st, unit_id=uid)
        # an unchanged statement keeps its revision, canonical form and gate, but its source locator (path, lines,
        # offsets, file hash) must follow the new freeze: reviewers are pointed at the current lines. The immutable
        # revision file keeps the original locator as provenance.
        relocated = []
        for raw in locator_refresh:
            uid = raw["unit_id"]
            cur = ws.read_json("statement", unit_id=uid)
            if cur is None:
                continue
            src = statement_object(uid, cur["revision"], raw, file_sha[raw["source_path"]])["source"]
            if cur.get("source") != src:
                cur["source"] = src
                tx.write_json("statement", cur, unit_id=uid)
                relocated.append(uid)
        # dependency ids (syntactic + semantic); the previous ones are kept to detect a changed dependency set
        old_deps = {raw["unit_id"]: list(results["results"][raw["unit_id"]].get("dependency_ids") or [])
                    for raw in units_for_graph if not raw.get("_new")}
        for raw in units_for_graph:
            uid = raw["unit_id"]
            results["results"][uid]["dependency_ids"] = tex_index.all_dependencies(graph, sem, uid)
        results["main_result_ids"] = sorted(
            r["unit_id"] for r in units_for_graph
            if r["kind"] in ENUMS["main_result_kinds"] and r["source_path"] == run["main"])
        # invalidation on refreeze
        stale_units, proof_reformatted, impact = [], [], None
        fp = tex_index.compute_fingerprints(scan["files"], units_for_graph, graph["nodes"])
        if old_manifest:
            proof_changed = []
            for n in graph["nodes"]:
                u = n["unit_id"]
                if u not in old_proof or u in created:
                    continue
                if old_proof_sem.get(u) is not None and n.get("proof_semantic_sha256") is not None:
                    if old_proof_sem[u] != n["proof_semantic_sha256"]:
                        proof_changed.append(u)
                    elif old_proof[u] != n.get("proof_sha256"):
                        proof_reformatted.append(u)
                elif old_proof[u] != n.get("proof_sha256"):      # legacy node without semantic hash: conservative
                    proof_changed.append(u)
            old_src = {f["path"]: f["normalized_sha256"] for f in old_manifest["source_files"]}
            new_src = {f["path"]: f["normalized_sha256"] for f in scan["files"]}
            edges = list(graph["edges"]) + list(sem.get("edges", []))
            impact = tex_index.fingerprint_impact(
                old_manifest.get("fingerprints"), fp, edges, changed_units=changed_stmt_units,
                added_units=created, removed_units=removed, sources_changed=(old_src != new_src))
            seeds = set(changed_stmt_units) | (impact["statement_units"] - set(created))
            # consumers are traced over the OLD and the NEW edges: a removed unit has no edge left in the new graph,
            # so its former consumers are reachable only through the old one
            both = {"edges": list((old_graph or {}).get("edges", [])) + list(graph["edges"])}
            cons_removed = tex_index.transitive_consumers(both, sem, set(removed))
            cons = tex_index.transitive_consumers(both, sem, seeds) | cons_removed
            # a unit whose resolved dependencies changed (a cited unit removed, a dangling \ref now resolved, a
            # label retargeted) relies on different results although its own text is unchanged
            dep_changed = {u for u, before in old_deps.items()
                           if u not in created and sorted(before) != results["results"][u]["dependency_ids"]}
            # a proof change reaches the units that cite a label inside that proof
            proof_cons = tex_index.proof_ref_consumers(both["edges"], set(proof_changed) | impact["proof_units"])
            # a statement that cites a label inside a changed proof changed its meaning: its consumers rely on it
            stmt_cites = tex_index.statement_proof_ref_units(
                both["edges"], set(proof_changed) | impact["proof_units"] | proof_cons)
            stmt_cons = tex_index.transitive_consumers(both, sem, stmt_cites) - stmt_cites
            targets = (cons | seeds | set(proof_changed) | impact["proof_units"] | dep_changed
                       | proof_cons | stmt_cites | stmt_cons) - set(created)
            if impact["stale_all"]:
                targets |= {u for u, r in results["results"].items() if r.get("auditable")} - set(created)
            why = {}
            for u in proof_changed:
                why.setdefault(u, []).append("proof_changed")
            for u in impact["proof_units"]:
                why.setdefault(u, []).append("macro_used_in_proof_changed")
            for u in impact["statement_units"]:
                why.setdefault(u, []).append("macro_or_definition_used_in_statement_changed")
            for u in cons - seeds - cons_removed:
                why.setdefault(u, []).append("depends_on_a_changed_unit")
            for u in cons_removed - seeds:
                why.setdefault(u, []).append("depends_on_a_removed_unit")
            for u in sorted(dep_changed):
                gone = sorted(set(old_deps[u]) - set(results["results"][u]["dependency_ids"]))
                new = sorted(set(results["results"][u]["dependency_ids"]) - set(old_deps[u]))
                why.setdefault(u, []).append("dependency_set_changed (removed %s, added %s)" % (gone, new))
            for u in proof_cons - stmt_cites:
                why.setdefault(u, []).append("cites_a_label_inside_a_changed_proof")
            for u in stmt_cites:
                why.setdefault(u, []).append("statement_cites_a_label_inside_a_changed_proof")
            for u in stmt_cons - cons - seeds:
                why.setdefault(u, []).append("depends_on_a_changed_unit")
            if impact["stale_all"]:
                for u in targets:
                    why.setdefault(u, []).append("stale_all: " + "; ".join(impact["reasons"]))
            stale_units = diffing.mark_stale(results, sorted(targets), "refreeze:%s" % freeze_id,
                                             skip=set(changed_stmt_units), why=why)
            # a formatting-only unit whose proof meaning is unchanged keeps verdict/gate: its local check is
            # rebound mechanically after the commit (it needs the new statement file); a raw-only proof reformat
            # needs the same refresh of the proof hash. Everything else is STALE above.
            stale_set, changed_set = set(stale_units), set(changed_stmt_units)
            rebind_items = [x for x in rebind_items if x[0] not in stale_set]
            have = {x[0] for x in rebind_items}
            for u in proof_reformatted:
                if (u not in have and u not in stale_set and u not in changed_set and u not in created
                        and ws.p("local_check", unit_id=u).exists()):
                    sid = results["results"][u]["source_statement_id"]
                    rebind_items.append((u, sid, sid))
        else:
            rebind_items = []
        manifest = {
            "schema_version": "2.0", "freeze_id": freeze_id, "revision": revision, "created_at": now_iso(),
            "previous_freeze_id": old_manifest["freeze_id"] if old_manifest else None,
            "normalization_profile": "utf8_lf_v1",
            "source_files": [{k: v for k, v in f.items() if k not in ("_text", "replacement_chars")}
                             for f in scan["files"]],
            "tool_versions": {"proofaudit": __version__, "extractor": "proofaudit.tex_index/builtin"},
            "rule_digests": {"enums": canonical_sha256(ENUMS),
                             "artifact_paths": sha256_text(Path(PATHS_PATH).read_text(encoding="utf-8")),
                             "enums_file": sha256_text(Path(ENUMS_PATH).read_text(encoding="utf-8"))},
            "source_set_sha256": source_set_sha(scan["files"]),
            "fingerprints": fp,
        }
        xcheck = _crosscheck_proof_index(ws, run, [r["label"] for r in units_for_graph])
        if xcheck:
            scan["warnings"].append(xcheck)
            if strict_crosscheck and xcheck["code"] in ("proof_index_label_mismatch", "proof_index_crosscheck_failed"):
                raise GateError("freeze refused: proof_index.py and the built-in indexer disagree on the label set "
                                "(or the cross-check could not run); fix the source, or pass --no-strict-crosscheck "
                                "for a draft run", crosscheck=xcheck)
        results["active_freeze_id"] = freeze_id
        results["inventory_sha256"] = canonical_sha256(
            sorted([r["unit_id"], r["kind"], r["label"] or ""] for r in units_for_graph))
        run["phase"] = "FROZEN"
        run["active_freeze_id"] = freeze_id
        tx.touch("run")
        tx.set_doc("frozen_manifest", manifest)
        tx.set_doc("graph", graph)
        tx.write_json("freeze_archive", manifest, freeze_id=freeze_id)
        tx.write_json("proof_index", {
            "schema_version": "2.0", "freeze_id": freeze_id,
            "units": [{"unit_id": r["unit_id"], "kind": r["kind"], "label": r["label"], "env": r["env"],
                       "source_path": r["source_path"], "line_start": r["line_start"], "line_end": r["line_end"],
                       "verbatim_sha256": sha256_text(r["verbatim_latex"])} for r in units_for_graph],
            "warnings": scan["warnings"], "ambiguities": scan["ambiguities"],
            "extractor": "builtin"})
        tx.write_text("execution_order", _execution_order(units_for_graph, graph))
        from .findings import recompute_impacts      # R4 #2: main set / graph changed -> re-derive open issues
        impact_changes = recompute_impacts(tx, "freeze %s" % freeze_id)
        ev = tx.commit("freeze", detail={"freeze_id": freeze_id, "revision": revision, "created": created,
                                         "revised": revised, "reformatted": reformatted, "removed": removed,
                                         "relocated": relocated,
                                         "stale": stale_units, "impact_changes": impact_changes,
                                         "stale_all_reasons": (impact or {}).get("reasons", [])})
    rebound, local_stale = _rebind_local_checks(ws, rebind_items)
    return {"freeze_id": freeze_id, "revision": revision, "units": len(units_for_graph), "created": created,
            "revised": revised, "reformatted": reformatted, "proof_reformatted": proof_reformatted,
            "relocated": relocated,
            "macros_changed": (impact or {}).get("macros_changed", []),
            "stale_all_reasons": (impact or {}).get("reasons", []), "unchanged": len(unchanged), "removed": removed, "stale": stale_units,
            "cycles": graph["cycles"], "undefined_refs": graph["undefined_refs"],
            "warnings": scan["warnings"], "ambiguities": scan["ambiguities"], "event_head": ev["seq"],
            "extractor": "builtin", "local_checks_rebound": rebound, "local_checks_stale": local_stale,
            "impact_changes": impact_changes, "strict_crosscheck": bool(strict_crosscheck)}


def _rev_of(statement_id):
    m = re.search(r"-r(\d+)$", statement_id or "")
    return int(m.group(1)) if m else None


def _refresh_proof_binding(ws, uid):
    """Proof span reformatted only (semantic proof hash unchanged): re-point the local check at the new raw proof
    hash. The old binding stays in `rebound_from` as provenance. Returns True when the check now matches."""
    chk = ws.read_json("local_check", unit_id=uid)
    graph = ws.read_json("graph") or {"nodes": []}
    node = next((n for n in graph["nodes"] if n["unit_id"] == uid), None)
    if chk is None or node is None:
        return False
    if chk.get("proof_sha256") == node.get("proof_sha256"):
        return True
    new = dict(chk)
    new["proof_sha256"] = node.get("proof_sha256")
    new["rebound_from"] = list(chk.get("rebound_from") or []) + [{
        "statement_id": chk.get("statement_id"), "statement_sha256": chk.get("statement_sha256"),
        "proof_sha256": chk.get("proof_sha256"), "reason": "proof_formatting_only"}]
    with ws.tx() as tx:
        tx.write_json("local_check", new, unit_id=uid)
        tx.commit("rebind_local_check_proof", "result", uid,
                  detail={"from_proof_sha256": chk.get("proof_sha256"), "to_proof_sha256": node.get("proof_sha256")})
    return True


def _rebind_local_checks(ws, items):
    """After a freeze commit: for each (unit, old_statement_id, new_statement_id) of a formatting-only revision
    call localcheck.rebind_local_check(ws, unit_id, old_statement_object, new_statement_object) (same semantic
    hash: the check is re-pointed at the new statement and keeps the old binding as provenance) and refresh the
    proof-hash binding when the proof was only reformatted. When the function is missing, raises, returns None
    (it refused), or the binding is still stale afterwards, the unit becomes STALE and
    results[unit].stale_reason says why (resume must show it). old == new id means: proof reformat only."""
    from . import diffing
    if not items:
        return [], []
    try:
        from . import localcheck
        fn = getattr(localcheck, "rebind_local_check", None)
    except ImportError:
        localcheck, fn = None, None
    rebound, failed = [], {}
    for uid, old_id, new_id in items:
        try:
            if old_id != new_id:
                if fn is None:
                    failed[uid] = "localcheck.rebind_local_check is not available"
                    continue
                old_st = ws.read_json("statement_revision", unit_id=uid, revision=_rev_of(old_id))
                new_st = ws.read_json("statement", unit_id=uid)
                ret = fn(ws, uid, old_st, new_st)
                if ret is None or ret is False:
                    failed[uid] = "rebind_local_check refused (check not bound to the old statement or semantic " \
                                  "hashes differ)"
                    continue
            if not _refresh_proof_binding(ws, uid):
                failed[uid] = "the proof binding of the local check could not be refreshed"
                continue
        except Exception as exc:  # noqa: BLE001 - any failure leaves the check stale
            failed[uid] = "%s: %s" % (type(exc).__name__, getattr(exc, "message", exc))
            continue
        results, graph = ws.read_json("results"), ws.read_json("graph") or {"nodes": []}
        issues, inputs = ws.read_json("issues") or {"issues": []}, ws.read_json("inputs") or {"inputs": []}
        try:
            bad = [e for e in localcheck.problems(ws, results, graph, issues, inputs, uid)
                   if "bound to a different" in e]
        except Exception as exc:  # noqa: BLE001
            bad = ["could not re-verify the local check: %s" % exc]
        if bad:
            failed[uid] = "local check still stale after rebind: " + "; ".join(bad)
        else:
            rebound.append(uid)
    stale = []
    if failed:
        with ws.tx() as tx:
            why = {u: ["formatting_only_revision_local_check_not_rebound: " + r] for u, r in failed.items()}
            stale = diffing.mark_stale(tx.results, sorted(failed), "local_check_rebind", why=why)
            tx.commit("local_check_rebind_failed", detail={"stale": stale, "reasons": failed})
    return sorted(rebound), stale


def _reset_for_new_revision(res, st, rev, event_seq=None):
    h = {"revision": res.get("revision"), "verdict": res.get("verdict"), "state": res["workflow_state"],
         "event": "new_statement_revision"}
    if event_seq:
        h["event_seq"] = event_seq
    res["history"].append(h)
    if res["workflow_state"] not in ("STALE", "SUPERSEDED"):
        check_transition(res["workflow_state"], "STALE")
    check_transition("STALE", "STATEMENT_FROZEN")
    res.update({"workflow_state": "STATEMENT_FROZEN", "verdict": None, "reviewed": False, "stale": False,
                "revision": rev, "source_statement_id": st["statement_id"]})


def _execution_order(units, graph):
    deps = {}
    for e in graph["edges"]:
        deps.setdefault(e["from"], set()).add(e["to"])
    remaining = {u["unit_id"]: u for u in units}
    done, lines, layer = set(), ["# Execution order (dependencies first)", ""], 0
    while remaining:
        ready = sorted(u for u in remaining if deps.get(u, set()) <= done or not (deps.get(u, set()) & set(remaining)))
        cyc = False
        if not ready:
            ready, cyc = sorted(remaining), True
        layer += 1
        lines.append("## Layer %d%s" % (layer, " (cycle: unresolved dependencies)" if cyc else ""))
        for u in ready:
            r = remaining.pop(u)
            lines.append("- %s %s `%s` (%s:%d)" % (u, r["kind"], r["label"] or "-", r["source_path"],
                                                   r["line_start"]))
        done |= set(ready)
        lines.append("")
    return "\n".join(lines)


def index_preview(ws):
    """Read-only: what freeze would see."""
    ws.require_initialized()
    run = ws.read_json("run")
    scan = scan_sources(ws, run)
    labels = {}
    for r in scan["units"]:
        if r["label"]:
            labels.setdefault(r["label"], []).append(r["source_path"])
    tmp = []
    for n, r in enumerate(scan["units"], 1):
        r["unit_id"] = "PREVIEW-%d" % n
        tmp.append(r)
    g = tex_index.build_graph(tmp, scan["proofs"], scan["labels"], scan["refs"], sha256_text)
    return {"files": [{k: v for k, v in f.items() if k != "_text"} for f in scan["files"]],
            "units": [{"kind": r["kind"], "label": r["label"], "source_path": r["source_path"],
                       "line_start": r["line_start"], "line_end": r["line_end"]} for r in tmp],
            "duplicate_labels": {k: v for k, v in labels.items() if len(v) > 1},
            "edges": g["edges"], "cycles": g["cycles"], "undefined_refs": g["undefined_refs"],
            "ambiguities": scan["ambiguities"], "warnings": scan["warnings"]}
