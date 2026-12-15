"""Review call lifecycle: PENDING(thread_id=null) -> bind -> RETURNED | TIMEOUT | ERROR (typed error_code).

* Prompts are rendered from fixed templates with file paths only; the mandatory path set per role is fixed by
  the CLI, --paths can only ADD workspace files from an allowlist.
* A call is completed only with a reviewer receipt {provider, tool_call_id, thread_id, model, reasoning,
  prompt_sha256, response_sha256, provider_trace_sha256?}. Without a trace file that matches
  provider_trace_sha256 the call is DECLARED (provisional) and can never support a submission PASS.
* review-begin never reuses a thread; follow-up questions go through review-reply; a malformed reply is repaired
  with review-correct-response (same thread, atomically supersedes the ERROR call).
* TRUST BOUNDARY: the trace file is SELF-ATTESTED by the executor (it must embed thread id, tool_call_id and the
  prompt/response hashes of the call). It is a consistency check under an honest-executor/cooperative model, NOT
  forgery resistance: nothing here proves a provider produced it.
* Independence rests on (1) a fixed template whose sha256 is recorded, (2) the CLI-fixed mandatory path set and
  (3) the receipt that binds the prompt hash; at review-complete the prompt is re-rendered from (1)+(2) and must be
  byte-identical (then prompt_independence becomes VERIFIED). The phrase blacklist is only a secondary defence.
"""
import json
import os
import re
import string
import unicodedata
from pathlib import Path

from . import safepaths, schemas
from .codec import parse_json_strict, read_source, sha256_bytes, sha256_text, to_bytes
from .errors import GateError, StaleError, UsageError
from .freeze import check_fresh
from .registry import ENUMS
from .state import blocking_calls, check_transition
from .store import now_iso
from .tex_index import statement_context_sha

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
ALLOWED_TEMPLATE_VARS = {"role", "call_id", "objective", "paths_block", "finding_id"}
FIXED = ENUMS["review_fixed"]
TRACE_MAX_BYTES = 1000000
TRACE = "SELF_ATTESTED_TRACE_BOUND"
# the only templates that may back an independence claim, by call kind (template sha256 is recorded per call)
TEMPLATES_BY_KIND = {"review": ("proof_review.txt",), "reply": ("proof_reply.txt",),
                     "correction": ("proof_correction.txt",)}
HOMOGLYPHS = {"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
              "ѕ": "s", "ԁ": "d", "ɡ": "g", "ӏ": "l", "ο": "o", "α": "a", "ν": "v", "ι": "i", "κ": "k"}


# ---------------------------------------------------------------- prompt lint (secondary defence)
def normalize_for_lint(text):
    """Strip zero-width / format characters, NFKC, fold homoglyphs and case, collapse whitespace."""
    t = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    t = unicodedata.normalize("NFKC", t)
    t = "".join(HOMOGLYPHS.get(ch, ch) for ch in t)
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Cf")
    return t.casefold()


def _collapse(t):
    return re.sub(r"\s+", " ", t).strip()


def lint_prompt_text(text):
    """Return a list of violations (empty = clean). The blacklist is secondary: the primary guard is the
    mandatory-path allowlist plus the receipt that binds the prompt hash to the MCP call."""
    out, seen = [], set()
    norm = normalize_for_lint(text)
    flat = _collapse(norm)
    lines = norm.split("\n")
    for ph in ENUMS["prompt_forbidden_phrases"]:
        phn = _collapse(normalize_for_lint(ph))
        if phn in flat:
            line = next((n + 1 for n, ln in enumerate(lines) if phn in _collapse(ln)), None)
            if ("phrase", ph) not in seen:
                seen.add(("phrase", ph))
                out.append({"code": "forbidden_phrase", "phrase": ph, "line": line})
    text_only = _collapse("\n".join(ln for ln in norm.split("\n") if not ln.lstrip().startswith("- file:")))
    for idx, pat in enumerate(ENUMS.get("prompt_forbidden_patterns", [])):
        m = re.search(pat, text_only)
        if m and ("pattern", idx) not in seen:
            seen.add(("pattern", idx))
            out.append({"code": "forbidden_pattern", "pattern_index": idx, "match": m.group(0)[:80]})
    if len(text) > ENUMS["prompt_max_chars"]:
        out.append({"code": "prompt_too_long", "chars": len(text), "max": ENUMS["prompt_max_chars"],
                    "hint": "prompts carry file paths, not content"})
    for m in re.finditer(r"^- (?:[^:\n]+): (.+)$", text, re.M):
        p = m.group(1).strip()
        if not (re.match(r"^[A-Za-z]:[\\/]", p) or p.startswith("/")):
            out.append({"code": "relative_path", "path": p})
    return out


def template_approval_problem(name, text):
    """None when `text` is exactly the template the release-approved template manifest (enums.json
    approved_template_sha256) lists under this name; otherwise why not. A swapped or edited template never backs an
    independence claim."""
    appr = ENUMS.get("approved_template_sha256") or {}
    want = appr.get(name)
    if want is None:
        return "template %s has no entry in enums.json approved_template_sha256" % name
    if sha256_text(text) != want:
        return ("template %s is not the bytes the release-approved template manifest lists (approved %s, found "
                "%s); the manifest is refreshed only as a release step (`templates --update-manifest`), never "
                "during an audit" % (name, want[:19], sha256_text(text)[:19]))
    return None


def load_template(name, check_approved=True):
    if name != Path(name).name or not name:
        raise UsageError("--template must be a bare template file name in proofaudit/templates/")
    p = TEMPLATE_DIR / name
    if not p.is_file():
        raise UsageError("unknown template %s (have: %s)" % (name, sorted(x.name for x in TEMPLATE_DIR.iterdir())))
    text = read_source(p)[0]
    used = set(re.findall(r"\$\{?([A-Za-z_]\w*)", text))
    bad = used - ALLOWED_TEMPLATE_VARS
    if bad:
        raise GateError("template uses disallowed variables %s (only %s)" % (sorted(bad), sorted(ALLOWED_TEMPLATE_VARS)))
    if check_approved:
        why = template_approval_problem(name, text)
        if why:
            raise GateError("template is not approved by the release-approved template manifest: " + why, template=name)
    return text


def template_manifest_status():
    """Every file in the template dir with its current hash and whether the manifest approves exactly those bytes."""
    appr = ENUMS.get("approved_template_sha256") or {}
    rows = []
    for p in sorted(TEMPLATE_DIR.iterdir()):
        if not p.is_file():
            continue
        h = sha256_text(read_source(p)[0])
        rows.append({"template": p.name, "sha256": h, "approved_sha256": appr.get(p.name),
                     "approved": appr.get(p.name) == h})
    missing = sorted(set(appr) - {r["template"] for r in rows})
    bundle = sha256_text("\n".join("%s %s" % (r["template"], r["sha256"]) for r in rows))
    return {"templates": rows, "manifest_entries_without_file": missing, "bundle_sha256": bundle,
            "all_approved": all(r["approved"] for r in rows) and not missing}


def update_template_manifest(expect_bundle_sha256, enums_path=None):
    """RELEASE step: rewrite ONLY the approved_template_sha256 block (the release-approved template manifest) of
    enums.json with the current template hashes. Needs the bundle hash printed by `templates`. Cooperative guard
    only: refused while PROOFAUDIT_AUDIT_ACTIVE=1 is set in the environment (proofcheck sets nothing by itself, so
    this protects only callers that export it; it is NOT human-only enforcement)."""
    import os
    from .registry import ENUMS_PATH
    if os.environ.get("PROOFAUDIT_AUDIT_ACTIVE") == "1":
        raise GateError("templates --update-manifest is refused while PROOFAUDIT_AUDIT_ACTIVE=1: the "
                        "release-approved template manifest must not be refreshed during an audit (unset the "
                        "variable for a deliberate release step)")
    st = template_manifest_status()
    if expect_bundle_sha256 != st["bundle_sha256"]:
        raise GateError("--expect-bundle-sha256 does not match the current templates (run `templates` and read them "
                        "first)", bundle_sha256=st["bundle_sha256"])
    path = Path(enums_path or ENUMS_PATH)
    raw = path.read_bytes().decode("utf-8")
    body = ",\n".join('    "%s": "%s"' % (r["template"], r["sha256"]) for r in st["templates"])
    block = '  "approved_template_sha256": {\n%s\n  }' % body
    new, n = re.subn(r'  "approved_template_sha256": \{.*?\n  \}', lambda m: block, raw, count=1, flags=re.S)
    if n != 1:
        raise GateError("enums.json has no approved_template_sha256 block to rewrite")
    from .store import atomic_write_bytes
    atomic_write_bytes(path, new.encode("utf-8"))
    return {"updated": str(path), "approved_sha256": {r["template"]: r["sha256"] for r in st["templates"]},
            "bundle_sha256": st["bundle_sha256"], "note": "restart the process: ENUMS is loaded at import"}


# ---------------------------------------------------------------- path policy
def _forbidden_path(ws, role, abs_path):
    rel = ws.relpath_of(abs_path)
    if rel in (ws.rel("results"), ws.rel("events"), ws.rel("review_calls"), ws.rel("run")):
        return "volatile state file changes on every command and would invalidate the review: " + rel
    if rel.startswith(("audit/state/reviews/", "audit/inbox/", "audit/07_repairs/", "audit/08_post_repair/",
                       "audit/04_local_checks/")):
        return "path would leak earlier reviewer/executor output: " + rel
    if rel in (ws.rel("issue_log_md"), ws.rel("codex_discussion")):
        return "executor narrative cannot be given to a reviewer: " + rel
    if rel == ws.rel("issues") and role != "report-factcheck":
        return "issues.json carries executor findings; only the report fact-checker may read it"
    return None


def mandatory_paths(ws, role, unit_id=None, evidence_id=None, conv=None):
    """The fixed input set of a role. --paths can only add to it, never replace it."""
    if role == "convergence" and conv:
        out = [ws.p(n) for n in ("graph", "semantic_edges", "inputs") if ws.p(n).exists()]
        out += [ws.p("diff_record", diff_id=conv["diff_id"]), conv["matrix_path"]]
        out += [ws.abs_of(f) for f in conv["scope"]]
        return out
    if role in ("statement-gate", "unit-review", "evidence-review", "input-review"):
        st = ws.read_json("statement", unit_id=unit_id)
        out = [ws.p("statement", unit_id=unit_id), ws.abs_of(st["source"]["path"])]
        if role != "statement-gate":     # the dependency graph: syntactic edges and the recorded semantic edges
            out += [ws.p(n) for n in ("graph", "semantic_edges") if ws.p(n).exists()]
        if role in ("unit-review", "input-review") and ws.p("inputs").exists():
            out.append(ws.p("inputs"))
        if role == "evidence-review":
            out.append(ws.p("evidence", evidence_id=evidence_id))
        return out
    if role == "report-factcheck":
        out = [ws.p(n) for n in ("report_candidate", "report_data", "report_claims")]
        out += [ws.p(n) for n in ("issues", "inputs") if ws.p(n).exists()]
        return out
    return [ws.p(n) for n in ("graph", "inputs") if ws.p(n).exists()]


def _allowlist(ws, role, unit_id, evidence_id):
    names = ["graph", "semantic_edges", "inputs", "proof_index"]
    if role == "report-factcheck":
        names += ["report_candidate", "report_data", "report_claims", "issues"]
    allowed = {str(ws.p(n).resolve()) for n in names}
    m = ws.read_json("frozen_manifest")
    for f in (m or {}).get("source_files", []):
        allowed.add(str(ws.abs_of(f["path"]).resolve()))
    if unit_id:
        allowed.add(str(ws.p("statement", unit_id=unit_id).resolve()))
    if evidence_id:
        allowed.add(str(ws.p("evidence", evidence_id=evidence_id).resolve()))
    return allowed


def resolve_review_paths(ws, role, unit_id, extra_paths, evidence_id=None, conv=None):
    """Return (mandatory, extras, all) as resolved Paths; raises GateError on any policy violation. For role
    convergence (conv given) an extra file is also allowed when its normalized hash equals a changed source of the
    baseline snapshot, i.e. it is a verified pre-repair copy."""
    mandatory = [Path(str(p)) for p in mandatory_paths(ws, role, unit_id, evidence_id, conv)]
    for p in mandatory:
        if not p.is_file():
            raise GateError("mandatory review input missing for role %s: %s" % (role, p))
    extras = []
    allowed = _allowlist(ws, role, unit_id, evidence_id)
    if conv:
        allowed.add(str(ws.p("diff_record", diff_id=conv["diff_id"]).resolve()))
    for p in extra_paths or []:
        p = Path(p)
        if not p.is_absolute():
            raise UsageError("--paths entries must be absolute: %s" % p)
        if not p.is_file():
            raise UsageError("path does not exist: %s" % p)
        safepaths.workspace_file(ws, p, "--paths entry")      # inside the workspace, no link/junction
        if conv and str(p.resolve()) not in allowed:
            from .convergence import is_pre_repair_copy
            orig = is_pre_repair_copy(ws, conv["diff"], p)
            if orig:
                conv.setdefault("pre_repair_copies", {})[str(p.resolve())] = orig
                extras.append(p)
                continue
        if str(p.resolve()) not in allowed:
            raise GateError("--paths entry is not on the allowlist for role %s (active freeze sources, the "
                            "unit's statement, graph/inputs/proof_index, report artifacts): %s" % (role, p))
        extras.append(p)
    allp, seen = [], set()
    for p in mandatory + extras:
        key = str(p.resolve())
        if key in seen:
            continue                      # an extra that repeats a mandatory file is a harmless no-op
        seen.add(key)
        why = _forbidden_path(ws, role, p)
        if why:
            raise GateError(why)
        allp.append(p.resolve())
    return mandatory, extras, allp


# ---------------------------------------------------------------- begin / reply / correct
MAX_CORRECTIONS = 2


def _awaits_reaudit(tx, unit_id):
    """True when an issue of the unit is FIXED_PENDING_REAUDIT (a repair waiting for its closing review)."""
    return any(i["unit_id"] == unit_id and i["state"] == "FIXED_PENDING_REAUDIT" for i in tx.issues["issues"])


def _source_set(ws):
    m = ws.read_json("frozen_manifest")
    return m["source_set_sha256"] if m else None


def render_prompt(tmpl, role, call_id, paths, finding_id=""):
    """The one place a prompt is rendered (begin, reply, correct) and re-rendered (review-complete verification)."""
    objective = ENUMS["review_objectives"][ENUMS["role_objective"][role]]
    paths_block = "\n".join("- File: %s" % str(p) for p in paths)
    return string.Template(tmpl).substitute(role=role, call_id=call_id, objective=objective,
                                            paths_block=paths_block, finding_id=finding_id)


def thread_pin(c):
    """A same-thread call (reply, correction) keeps the pin its thread was begun under: the provider resumes the
    thread with that model and effort. Only a fresh thread starts at review_fixed."""
    pin = (c.get("model", FIXED["model"]), c.get("reasoning", FIXED["reasoning"]))
    if not schemas.pin_accepted(*pin):
        raise GateError("thread %s was begun under %s/%s, which is no longer accepted; begin a fresh review"
                        % (c.get("thread_id"), pin[0], pin[1]))
    return pin


def _call_base(ws, tx, cid, role, unit_id, prompt_bytes, tmpl, template_name, allp, thread=None,
               parent=None, supersedes=None, kind="review", pin=None):
    model, reasoning = pin or (FIXED["model"], FIXED["reasoning"])
    return {
        "call_id": cid, "kind": kind, "role": role, "unit_id": unit_id, "state": "PENDING", "thread_id": thread,
        "parent_call_id": parent, "supersedes": supersedes, "superseded_by": None, "correction_of": None,
        "model": model, "reasoning": reasoning, "template": template_name,
        "template_sha256": sha256_text(tmpl), "prompt_sha256": sha256_bytes(prompt_bytes),
        "input_paths": {str(Path(p).resolve()): sha256_bytes(Path(p).read_bytes()) for p in allp},
        "prompt_paths": [str(Path(p).resolve()) for p in allp], "source_set_sha256": _source_set(ws),
        "acceptance_status": "pending", "prompt_independence": "DECLARED",
        "statement_id": None, "statement_sha256": None, "candidate_sha256": None, "claims_sha256": None,
        "evidence_id": None, "evidence_sha256": None, "input_id": None, "input_statement_sha256": None,
        "receipt": None, "trace_status": None, "error_code": None,
        "created_event_seq": tx.results["event_head"] + 1,
        "created_at": now_iso(), "bound_at": now_iso() if thread else None,
        "returned_at": None, "response_sha256": None, "reviewer_verdict": None, "error_reason": None,
    }


COPY_FIELDS = ("statement_id", "statement_sha256", "statement_verbatim_sha256", "candidate_sha256", "claims_sha256",
               "evidence_id", "evidence_sha256", "input_id", "input_statement_sha256", "mandatory_paths",
               "extra_paths", "finding_ref", "diff_id", "scope_files", "context_files", "closure_issue_ids",
               "closure_matrix_sha256", "pre_repair_copies", "removed_issue_ids")


def review_begin(ws, role, unit_id=None, template="proof_review.txt", paths=None, supersedes=None,
                 evidence_id=None, input_id=None, diff_id=None, context_paths=None):
    ws.require_initialized()
    check_fresh(ws)
    if role not in ENUMS["review_role"]:
        raise UsageError("bad --role %r" % role)
    unit_roles = role in ENUMS["review_unit_roles"]
    if unit_roles and not unit_id:
        raise UsageError("--unit-id required for role %s" % role)
    if not unit_roles and unit_id:
        raise UsageError("--unit-id is not used for role %s" % role)
    if (role == "evidence-review") != bool(evidence_id):
        raise UsageError("--evidence-id is required for (and only for) role evidence-review")
    if (role == "input-review") != bool(input_id):
        raise UsageError("--input-id is required for (and only for) role input-review")
    if (role == "convergence") != bool(diff_id):
        raise UsageError("--diff-id is required for (and only for) role convergence (create it with diff-record)")
    if context_paths and role != "convergence":
        raise UsageError("--context-paths is for role convergence only (other roles add files with --paths)")
    tmpl = load_template(template)
    if template not in TEMPLATES_BY_KIND["review"]:
        raise GateError("template %s is not a fixed review template (%s): independence rests on a fixed template "
                        "hash" % (template, ", ".join(TEMPLATES_BY_KIND["review"])))
    with ws.tx() as tx:
        res = tx.results["results"].get(unit_id) if unit_id else None
        if unit_roles:
            if res is None:
                raise GateError("unknown unit %s" % unit_id)
            if not res["auditable"]:
                raise GateError("unit %s is not an auditable result" % unit_id)
        calls = tx.calls["calls"]
        live = blocking_calls(tx.calls, unit_id, [role]) if unit_roles else blocking_calls(tx.calls, None, [role])
        conv = None
        if role == "convergence":
            from . import convergence
            diff, man = convergence.current_diff(ws, diff_id)
            scope = convergence.scope_files(ws, diff, man, paths)
            context = convergence.context_files(ws, man, context_paths, scope)
            # every other file a matrix issue lies in is given too, so that each entry can be judged
            context = sorted(set(context) | set(convergence.matrix_context(ws, tx, diff, man, scope)))
            conv = {"diff_id": diff_id, "diff": diff, "scope": scope, "context": context}
            # several convergence reviews may run side by side, one per scope (file cluster) of the same diff
            live = [c for c in live if c.get("diff_id") == diff_id and c.get("scope_files") == scope]
        if supersedes:
            old = calls.get(supersedes)
            if (old is None or old["role"] != role or old.get("unit_id") != unit_id
                    or old.get("evidence_id") != evidence_id or old.get("input_id") != input_id):
                raise GateError("--supersedes %s does not match role/unit/evidence/input" % supersedes)
            # a review of the current sources is replaced by one of the same diff and scope; one of older sources (or a
            # legacy call without a diff) is retired by any new convergence review
            if conv and old.get("diff_id") and old.get("source_set_sha256") == man["source_set_sha256"] and (
                    old.get("diff_id") != diff_id or old.get("scope_files") != conv["scope"]):
                raise GateError("--supersedes %s is a convergence review of %s, scope %s: a replacement keeps the diff "
                                "and the scope (this call: %s, %s)" % (supersedes, old.get("diff_id"),
                                                                      old.get("scope_files"), diff_id, conv["scope"]))
            if old.get("superseded_by"):
                raise GateError("%s is already superseded" % supersedes)
            if old["state"] not in ENUMS["supersedable_call_states"]:
                raise GateError("%s is %s: only %s calls can be superseded. A RETURNED review is never replaced "
                                "(its findings stay in force); start a fresh re-review without --supersedes once "
                                "the unit is back in the right state" % (
                                    supersedes, old["state"], "/".join(ENUMS["supersedable_call_states"])))
            live = [c for c in live if c["call_id"] != supersedes]
        if live:
            raise GateError("blocking review call(s) exist: %s; supersede explicitly with --supersedes (no blind "
                            "retry)" % [c["call_id"] for c in live])
        from_state = to_state = None
        st = None
        inp = None
        if role == "statement-gate":
            st = ws.read_json("statement", unit_id=unit_id)
            if not st.get("canonical"):
                raise GateError("record statement-gate (canonical) before the gate review")
            if res["workflow_state"] == "STATEMENT_FROZEN":
                from_state, to_state = "STATEMENT_FROZEN", "GATE_PENDING"
            elif not (res["workflow_state"] == "GATE_PENDING" and supersedes):
                raise GateError("statement gate review needs state STATEMENT_FROZEN, not %s"
                                % res["workflow_state"])
        elif role == "unit-review":
            if res["workflow_state"] == "CHECKED":
                from_state, to_state = "CHECKED", "REVIEW_PENDING"
            elif res["workflow_state"] == "REVIEW_TIMEOUT" and supersedes:
                from_state, to_state = "REVIEW_TIMEOUT", "REVIEW_PENDING"
            elif res["workflow_state"] == "REVIEWED" and _awaits_reaudit(tx, unit_id):
                # A closing review that no longer matches the sources (an edit after it) is redone here directly:
                # the unit was not invalidated, so its local check still stands; it is re-validated, not re-done.
                from . import localcheck
                probs = localcheck.problems(ws, tx.results, tx.doc("graph"), tx.issues, tx.inputs, unit_id)
                if probs:
                    raise GateError("re-audit review of %s needs a valid local check: %s"
                                    % (unit_id, "; ".join(probs)), unmet=probs)
                from_state, to_state = "REVIEWED", "REVIEW_PENDING"
            else:
                raise GateError("unit review needs state CHECKED (or REVIEW_TIMEOUT with --supersedes, or REVIEWED "
                                "while an issue of the unit is FIXED_PENDING_REAUDIT), not %s"
                                % res["workflow_state"])
        elif role == "evidence-review":
            ev_doc = ws.read_json("evidence", evidence_id=evidence_id)
            if ev_doc is None:
                raise GateError("unknown evidence %s" % evidence_id)
            iss = next((i for i in tx.issues["issues"] if i["issue_id"] == ev_doc["issue_id"]), None)
            if iss is None or iss["unit_id"] != unit_id:
                raise GateError("evidence %s does not belong to unit %s" % (evidence_id, unit_id))
            st = ws.read_json("statement", unit_id=unit_id)
        elif role == "input-review":
            inp = next((i for i in tx.inputs["inputs"] if i["input_id"] == input_id), None)
            if inp is None or inp["consumer_unit_id"] != unit_id:
                raise GateError("input %s is not a recorded input of unit %s" % (input_id, unit_id))
            st = ws.read_json("statement", unit_id=unit_id)
        elif role == "report-factcheck":
            if not ws.p("report_candidate").exists() or not ws.p("report_claims").exists():
                raise GateError("no candidate report / claim inventory recorded (report-record first)")
            cl = ws.read_json("report_claims")
            if cl["candidate_sha256"] != sha256_bytes(ws.p("report_candidate").read_bytes()):
                raise GateError("REPORT_CLAIMS.json is for a different candidate; rerun report-record")
        if conv:
            from . import convergence
            from .store import atomic_write_bytes
            cid = tx.alloc("RV")
            matrix = convergence.closure_matrix(ws, tx, conv["diff"], conv["scope"], conv["context"])
            mp = ws.p("closure_matrix", call_id=cid)
            mp.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(mp, to_bytes(json.dumps(matrix, indent=1, ensure_ascii=False, sort_keys=True)
                                            + "\n"))
            conv["matrix_path"], conv["matrix"] = mp, matrix
            extra = list(paths or []) + [str(ws.abs_of(f)) for f in conv["context"]]
            mandatory, extras, allp = resolve_review_paths(ws, role, unit_id, extra, evidence_id, conv)
        else:
            mandatory, extras, allp = resolve_review_paths(ws, role, unit_id, paths, evidence_id)
            cid = tx.alloc("RV")
        prompt = render_prompt(tmpl, role, cid, allp)
        viol = lint_prompt_text(prompt)
        if viol:
            raise GateError("rendered prompt failed independence lint", violations=viol)
        prompt_bytes = to_bytes(prompt)
        call = _call_base(ws, tx, cid, role, unit_id, prompt_bytes, tmpl, template, allp, supersedes=supersedes)
        call["mandatory_paths"] = sorted(str(p.resolve()) for p in mandatory)
        call["extra_paths"] = sorted(str(p.resolve()) for p in extras)
        if st:
            call["statement_id"] = st["statement_id"]
            call["statement_sha256"] = st.get("canonical_sha256")
            call["statement_verbatim_sha256"] = st["verbatim_sha256"]
        if role == "report-factcheck":
            call["candidate_sha256"] = sha256_bytes(ws.p("report_candidate").read_bytes())
            call["claims_sha256"] = ws.read_json("report_claims")["claims_sha256"]
        if role == "evidence-review":
            call["evidence_id"] = evidence_id
            call["evidence_sha256"] = sha256_bytes(ws.p("evidence", evidence_id=evidence_id).read_bytes())
        if role == "input-review":
            call["input_id"] = input_id
            call["input_statement_sha256"] = sha256_text(inp["statement"])
        if conv:
            call["diff_id"], call["scope_files"], call["context_files"] = diff_id, conv["scope"], conv["context"]
            call["closure_issue_ids"] = [e["issue_id"] for e in conv["matrix"]["entries"]]
            call["removed_issue_ids"] = [e["issue_id"] for e in conv["matrix"]["entries"] if e.get("removed")]
            call["closure_matrix_sha256"] = conv["matrix"]["matrix_sha256"]
            call["pre_repair_copies"] = conv.get("pre_repair_copies", {})
        schemas.raise_if(schemas.validate_review_call(call), "review_call")
        calls[cid] = call
        if supersedes:
            calls[supersedes]["superseded_by"] = cid
        tx.touch("review_calls")
        if unit_id and from_state:
            check_transition(res["workflow_state"], to_state)
            if from_state == "REVIEWED":
                res["reviewed"], res["verdict"] = False, None      # the earlier review no longer decides the unit
            res["workflow_state"] = to_state
            res["review_call_ids"].append(cid)
        elif unit_id:
            res["review_call_ids"].append(cid)
        tx.write_json("review_request", {k: call[k] for k in call if k not in ("response_sha256",)}, call_id=cid)
        tx.write_bytes("review_prompt", prompt_bytes, call_id=cid)
        ev = tx.commit("review_begin", "review_call", cid, from_state=from_state, to_state=to_state,
                       artifact_refs=[ws.rel("review_prompt", call_id=cid)],
                       detail={"role": role, "unit_id": unit_id, "supersedes": supersedes})
    return {"call_id": cid, "state": "PENDING", "thread_id": None,
            "prompt_path": ws.p("review_prompt", call_id=cid).as_posix(),
            "mandatory_paths": call["mandatory_paths"], "extra_paths": call["extra_paths"],
            "mcp": {"tool": "mcp__codex__codex", "model": FIXED["model"],
                    "config": {"model_reasoning_effort": FIXED["reasoning"]},
                    "prompt": "<contents of prompt_path, verbatim>"},
            "next": "after the MCP call returns: review-bind --call-id %s --thread-id <threadId> FIRST, then "
                    "review-complete --receipt <receipt.json> [--trace <self-attested trace file>]" % cid,
            "event_head": ev["seq"]}


def review_reply(ws, parent_call, finding_id, supersedes=None):
    """Follow-up question to the reviewer about ITS OWN finding, in the parent's (bound) thread. The reply's
    response uses the reply schema (resolution_of_finding); every NEW finding it raises needs a disposition."""
    ws.require_initialized()
    check_fresh(ws)
    m = schemas.FINDING_REF_RE.match(finding_id or "")
    if not m or m.group(1) != parent_call:
        raise UsageError("--finding-id must look like %s#N (a finding of the parent call)" % parent_call)
    tmpl = load_template("proof_reply.txt")
    with ws.tx() as tx:
        calls = tx.calls["calls"]
        parent = calls.get(parent_call)
        if parent is None or parent["state"] != "RETURNED" or not parent.get("thread_id"):
            raise GateError("--parent-call must be an existing RETURNED, bound call")
        if parent["role"] not in ENUMS["review_state_changing_roles"] or parent.get("kind") == "reply":
            raise GateError("replies are only allowed to statement-gate / unit-review calls themselves")
        if not 1 <= int(m.group(2)) <= int(parent.get("finding_count", 0)):
            raise GateError("%s has %s finding(s); %s does not exist" % (parent_call, parent.get("finding_count", 0),
                                                                         finding_id))
        live = blocking_calls(tx.calls, parent.get("unit_id"), [parent["role"]])
        if supersedes:
            old = calls.get(supersedes)
            if (old is None or old.get("kind") != "reply" or old.get("parent_call_id") != parent_call
                    or old.get("finding_ref") != finding_id or old.get("superseded_by")
                    or old["state"] not in ENUMS["supersedable_call_states"]):
                raise GateError("--supersedes %s is not a PENDING/TIMEOUT/ERROR, unsuperseded reply to %s"
                                % (supersedes, finding_id))
            live = [c for c in live if c["call_id"] != supersedes]
        if live:
            raise GateError("a blocking call exists for this role/unit; resolve it first")
        paths = [Path(p) for p in parent["input_paths"]]
        for p in paths:
            if not p.exists() or sha256_bytes(p.read_bytes()) != parent["input_paths"][str(p)]:
                raise StaleError("inputs changed since the parent review; a reply would answer about other files")
        cid = tx.alloc("RV")
        prompt = render_prompt(tmpl, parent["role"], cid, paths, finding_id)
        viol = lint_prompt_text(prompt)
        if viol:
            raise GateError("rendered prompt failed independence lint", violations=viol)
        prompt_bytes = to_bytes(prompt)
        call = _call_base(ws, tx, cid, parent["role"], parent.get("unit_id"), prompt_bytes, tmpl, "proof_reply.txt",
                          paths, thread=parent["thread_id"], parent=parent_call, supersedes=supersedes,
                          kind="reply", pin=thread_pin(parent))
        call["mandatory_paths"], call["extra_paths"] = parent.get("mandatory_paths", []), parent.get("extra_paths", [])
        call["statement_id"], call["statement_sha256"] = parent.get("statement_id"), parent.get("statement_sha256")
        call["finding_ref"] = finding_id
        schemas.raise_if(schemas.validate_review_call(call), "review_call")
        calls[cid] = call
        if supersedes:
            calls[supersedes]["superseded_by"] = cid
        tx.touch("review_calls")
        if parent.get("unit_id"):
            tx.results["results"][parent["unit_id"]]["review_call_ids"].append(cid)
        tx.write_json("review_request", call, call_id=cid)
        tx.write_bytes("review_prompt", prompt_bytes, call_id=cid)
        ev = tx.commit("review_reply", "review_call", cid, artifact_refs=[ws.rel("review_prompt", call_id=cid)],
                       detail={"parent": parent_call, "finding_id": finding_id, "supersedes": supersedes})
    return {"call_id": cid, "state": "PENDING", "thread_id": parent["thread_id"],
            "prompt_path": ws.p("review_prompt", call_id=cid).as_posix(),
            "mcp": {"tool": "mcp__codex__codex-reply", "threadId": parent["thread_id"],
                    "prompt": "<contents of prompt_path, verbatim>"},
            "next": "after the reply: review-bind --call-id %s --thread-id %s, then review-complete with a fresh "
                    "receipt (new tool_call_id)" % (cid, parent["thread_id"]), "event_head": ev["seq"]}


def review_correct_response(ws, call_id):
    """Repair a malformed reviewer response WITHOUT a fresh thread: atomically supersede the ERROR/MALFORMED_RESPONSE
    call with a correction call in the SAME thread. Once the correction returns a valid response it performs the
    original transition (gate result / REVIEWED / evidence check / input check / fact-check inventory)."""
    ws.require_initialized()
    check_fresh(ws)
    with ws.tx() as tx:
        calls = tx.calls["calls"]
        old = calls.get(call_id)
        if old is None:
            raise GateError("unknown review call %s" % call_id)
        if old["state"] != "ERROR" or old.get("error_code") != "MALFORMED_RESPONSE":
            raise GateError("review-correct-response needs an ERROR call with error_code MALFORMED_RESPONSE "
                            "(%s is %s/%s)" % (call_id, old["state"], old.get("error_code")))
        if old.get("superseded_by"):
            raise GateError("%s is already superseded by %s" % (call_id, old["superseded_by"]))
        if not old.get("thread_id"):
            raise GateError("%s was never bound to a thread; use review-begin --supersedes for a fresh thread"
                            % call_id)
        depth, cur = 1, old
        while cur.get("correction_of"):
            depth += 1
            cur = calls.get(cur["correction_of"]) or {}
        if depth > MAX_CORRECTIONS:
            raise GateError("%d correction attempts already failed in this chain; start a fresh thread with "
                            "review-begin --supersedes" % (depth - 1))
        role, unit_id = old["role"], old.get("unit_id")
        is_reply = old.get("kind") == "reply"
        unit_roles = role in ENUMS["review_unit_roles"]
        live = [c for c in (blocking_calls(tx.calls, unit_id, [role]) if unit_roles
                            else blocking_calls(tx.calls, None, [role])) if c["call_id"] != call_id]
        if role == "convergence":       # parallel scopes of one diff do not block each other (as in review-begin)
            live = [c for c in live if c.get("diff_id") == old.get("diff_id")
                    and c.get("scope_files") == old.get("scope_files")]
        if live:
            raise GateError("blocking review call(s) exist: %s" % [c["call_id"] for c in live])
        if role == "convergence" and old.get("source_set_sha256") != (ws.read_json("frozen_manifest") or {}).get(
                "source_set_sha256"):
            raise GateError("%s reviewed older sources: a correction would tie its diff to the current ones; begin a "
                            "fresh convergence review with --supersedes %s" % (call_id, call_id))
        paths = [Path(p) for p in (old.get("prompt_paths") or list(old["input_paths"]))]
        for p in paths:
            if not p.exists() or sha256_bytes(p.read_bytes()) != old["input_paths"].get(str(p.resolve())):
                raise StaleError("inputs changed since the failed review; a correction would answer about other "
                                 "files (start a fresh review)", call_id=call_id)
        res = tx.results["results"].get(unit_id) if unit_id else None
        from_state = to_state = None
        if not is_reply and res is not None:
            if role == "unit-review":
                if res["workflow_state"] != "REVIEW_TIMEOUT":
                    raise GateError("unit %s is %s, not REVIEW_TIMEOUT" % (unit_id, res["workflow_state"]))
                from_state, to_state = "REVIEW_TIMEOUT", "REVIEW_PENDING"
            elif role == "statement-gate" and res["workflow_state"] != "GATE_PENDING":
                raise GateError("unit %s is %s, not GATE_PENDING" % (unit_id, res["workflow_state"]))
        tname = "proof_reply.txt" if is_reply else "proof_correction.txt"
        tmpl = load_template(tname)
        cid = tx.alloc("RV")
        prompt = render_prompt(tmpl, role, cid, paths, old.get("finding_ref") or "")
        viol = lint_prompt_text(prompt)
        if viol:
            raise GateError("rendered prompt failed independence lint", violations=viol)
        prompt_bytes = to_bytes(prompt)
        call = _call_base(ws, tx, cid, role, unit_id, prompt_bytes, tmpl, tname, paths, thread=old["thread_id"],
                          parent=call_id, supersedes=call_id, kind="reply" if is_reply else "correction",
                          pin=thread_pin(old))
        for k in COPY_FIELDS:
            if k in old:
                call[k] = old[k]
        call["correction_of"] = call_id
        # freshness ("begun after X") is the original request's: the correction repeats it in the same thread
        call["created_event_seq"] = old["created_event_seq"]
        schemas.raise_if(schemas.validate_review_call(call), "review_call")
        calls[cid] = call
        old["superseded_by"] = cid
        tx.touch("review_calls")
        if from_state:
            check_transition(from_state, to_state)
            res["workflow_state"] = to_state
        if res is not None:
            res["review_call_ids"].append(cid)
        tx.write_json("review_request", call, call_id=cid)
        tx.write_bytes("review_prompt", prompt_bytes, call_id=cid)
        ev = tx.commit("review_correct_response", "review_call", cid, from_state=from_state, to_state=to_state,
                       artifact_refs=[ws.rel("review_prompt", call_id=cid)],
                       detail={"corrects": call_id, "role": role, "unit_id": unit_id})
    return {"call_id": cid, "corrects": call_id, "state": "PENDING", "thread_id": old["thread_id"],
            "prompt_path": ws.p("review_prompt", call_id=cid).as_posix(),
            "mcp": {"tool": "mcp__codex__codex-reply", "threadId": old["thread_id"],
                    "prompt": "<contents of prompt_path, verbatim>"},
            "next": "after the reply: review-complete --call-id %s with a fresh receipt (new tool_call_id); the "
                    "call is already bound to thread %s" % (cid, old["thread_id"]), "event_head": ev["seq"]}


# ---------------------------------------------------------------- bind
def review_bind(ws, call_id, thread_id):
    ws.require_initialized()
    if not thread_id or not thread_id.strip():
        raise UsageError("--thread-id must be non-empty")
    thread_id = thread_id.strip()
    with ws.tx() as tx:
        c = _get_call(tx, call_id)
        if c.get("superseded_by"):
            raise GateError("%s is superseded by %s: bind the replacement" % (call_id, c["superseded_by"]))
        if c["state"] != "PENDING":
            raise GateError("can only bind a PENDING call (is %s)" % c["state"])
        if c["thread_id"] and c["thread_id"] != thread_id:
            raise GateError("call already bound to a different thread")
        if c.get("kind") in ("reply", "correction"):
            if c["thread_id"] != thread_id:
                raise GateError("a reply/correction must be bound to its parent's thread")
        else:
            for o in tx.calls["calls"].values():
                if o["call_id"] != call_id and o.get("thread_id") == thread_id:
                    raise GateError("thread_id %s already used by %s; every review needs a fresh thread "
                                    "(use review-reply / review-correct-response for follow-ups)"
                                    % (thread_id, o["call_id"]))
        c["thread_id"], c["bound_at"] = thread_id, now_iso()
        tx.touch("review_calls")
        ev = tx.commit("review_bind", "review_call", call_id, detail={"thread_id": c["thread_id"]})
    return {"call_id": call_id, "state": "PENDING", "thread_id": thread_id, "event_head": ev["seq"]}


def _get_call(tx, call_id):
    c = tx.calls["calls"].get(call_id)
    if c is None:
        raise GateError("unknown review call %s" % call_id)
    return c


# ---------------------------------------------------------------- response / receipt validation
def _extract_json(text):
    try:
        return parse_json_strict(text)
    except ValueError:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    cand = m.group(1) if m else text[text.find("{"):text.rfind("}") + 1]
    return parse_json_strict(cand)


def _norm_path(p):
    return os.path.normcase(os.path.normpath(str(p)))


FINDING_KEYS = {"location", "category", "description", "axis_a", "axis_b", "affected_claim_ids"}


def validate_response(parsed, call, claim_universe=None):
    """Full reviewer-response schema, including coverage. Returns a list of problems."""
    errs = []
    if not isinstance(parsed, dict):
        return ["response must be one JSON object"]
    role = call["role"]
    allowed = {"verdict", "findings", "coverage"}
    if role == "report-factcheck":
        allowed.add("claims")
    if role == "evidence-review":
        allowed.add("evidence_check")
    if role == "input-review":
        allowed.add("input_check")
    if role == "convergence":
        allowed.add("convergence_check")
    is_reply = call.get("kind") == "reply"
    if is_reply:
        allowed.add("resolution_of_finding")
    extra = sorted(set(parsed) - allowed)
    if extra:
        errs.append("unknown response fields %s (a reviewer must not return severity or other executor fields)"
                    % extra)
    verdict = parsed.get("verdict")
    if verdict not in ENUMS["review_reviewer_verdict"]:
        errs.append("verdict must be one of %s" % ENUMS["review_reviewer_verdict"])
    findings = parsed.get("findings")
    if not isinstance(findings, list):
        errs.append("findings must be a list")
        findings = []
    for i, f in enumerate(findings):
        k = schemas._Chk(f, "findings[%d]" % i)
        if k.ok_dict():
            loc = f.get("location")
            if not (isinstance(loc, str) and loc.strip()) and not (isinstance(loc, dict) and loc):
                k.err("location must be a non-empty string or object")
            k.field("category", (str,), nonempty=True)
            k.field("description", (str,), nonempty=True)
            k.field("axis_a", (str,), enum=ENUMS["axis_a"])
            k.field("axis_b", (str,), enum=ENUMS["axis_b"], required=False)
            k.str_list("affected_claim_ids", required=False)
            k.unknown(sorted(FINDING_KEYS))
        errs.extend(k.errs)
    if verdict == "ACCEPT" and any(isinstance(f, dict) and f.get("axis_a") != "COSMETIC" for f in findings):
        errs.append("verdict ACCEPT may carry only COSMETIC findings (any other axis_a is a REJECT or FINDINGS)")
    if verdict in ("REJECT", "FINDINGS") and not findings and role != "report-factcheck":
        errs.append("verdict %s needs at least one finding" % verdict)
    cov = parsed.get("coverage")
    if not isinstance(cov, dict):
        errs.append("coverage must be an object {files_read: [...], steps_reviewed: '...'}")
    else:
        fr = cov.get("files_read")
        if not isinstance(fr, list) or not all(isinstance(x, str) and x for x in fr):
            errs.append("coverage.files_read must be a list of file paths")
        else:
            read = {_norm_path(x) for x in fr}
            missing = sorted(p for p in call["input_paths"] if _norm_path(p) not in read)
            if missing:
                errs.append("coverage.files_read omits provided file(s): %s" % missing)
        if not isinstance(cov.get("steps_reviewed"), str) or not cov.get("steps_reviewed", "").strip():
            errs.append("coverage.steps_reviewed must be a non-empty string")
        extra_cov = sorted(set(cov) - {"files_read", "steps_reviewed"})
        if extra_cov:
            errs.append("unknown coverage fields %s" % extra_cov)
    if role == "report-factcheck":
        claims = parsed.get("claims")
        if not isinstance(claims, list):
            errs.append("claims must be a list covering the whole claim inventory")
        else:
            ids = []
            for i, c in enumerate(claims):
                ck = schemas._Chk(c, "claims[%d]" % i)
                if ck.ok_dict():
                    cid = ck.field("claim_id", (str,), nonempty=True)
                    ck.field("status", (str,), enum=ENUMS["claim_status"])
                    refs = ck.str_list("refs")
                    for r in refs or []:
                        if not schemas.FACTCHECK_REF_RE.match(r):
                            ck.err("ref %r is not an id of the data files (U-/I-/IN-/E-/RV-/FRZ-/SNAP-/D- "
                                   "followed by digits)" % r)
                    if c.get("status") == "SUPPORTED" and not refs:
                        ck.err("a SUPPORTED claim needs at least one ref")
                    ck.unknown(["claim_id", "status", "refs"])
                    ids.append(cid)
                errs.extend(ck.errs)
            if len(set(ids)) != len(ids):
                errs.append("duplicate claim ids in response")
            if claim_universe is not None:
                miss = sorted(set(claim_universe) - set(ids))
                unk = sorted(set(ids) - set(claim_universe))
                if miss:
                    errs.append("response does not cover claim id(s): %s" % miss[:10])
                if unk:
                    errs.append("response contains unknown claim id(s): %s" % unk[:10])
    if is_reply:
        rk = schemas._Chk(parsed.get("resolution_of_finding"), "resolution_of_finding")
        if rk.ok_dict():
            fid = rk.field("finding_id", (str,), pattern=schemas.FINDING_REF_RE)
            if fid is not None and fid != call.get("finding_ref"):
                rk.err("finding_id %r is not the finding this reply asks about (%s)" % (fid, call.get("finding_ref")))
            rk.field("resolution", (str,), enum=ENUMS["reply_resolution"])
            rk.field("explanation", (str,), nonempty=True)
            rk.unknown(["finding_id", "resolution", "explanation"])
        errs.extend(rk.errs)
    if role == "input-review":
        ik = schemas._Chk(parsed.get("input_check"), "input_check")
        if ik.ok_dict():
            ik.field("input_id", (str,), pattern=schemas.ID_RE["input"])
            ik.field("statement_sha256", (str,), pattern=schemas.SHA_RE)
            ik.field("source_locator", (str,), nonempty=True)
            ik.field("check_level", (str,), enum=ENUMS["input_check_level"])
            ik.field("status", (str,), enum=ENUMS["input_check_status"])
            ik.unknown(["input_id", "statement_sha256", "source_locator", "check_level", "status"])
            if ik.obj.get("status") == "VALIDATED" and verdict != "ACCEPT":
                ik.err("status VALIDATED needs verdict ACCEPT")
            if ik.obj.get("status") == "NOT_VALIDATED" and verdict == "ACCEPT":
                ik.err("verdict ACCEPT contradicts status NOT_VALIDATED")
        errs.extend(ik.errs)
    if role == "evidence-review":
        ec = parsed.get("evidence_check")
        ck = schemas._Chk(ec, "evidence_check")
        if ck.ok_dict():
            ck.field("evidence_id", (str,), pattern=schemas.ID_RE["evidence"])
            ck.field("witness_satisfies_hypotheses", (bool,))
            ck.field("failing_step_location", (str,), nonempty=True)
            ck.field("statement_sha256", (str,), pattern=schemas.SHA_RE)
            ck.unknown(["evidence_id", "witness_satisfies_hypotheses", "failing_step_location", "statement_sha256"])
            w = ck.obj.get("witness_satisfies_hypotheses")
            if verdict == "FINDINGS":
                ck.err("an evidence-review verdict judges the witness: ACCEPT (valid witness, empty findings) or "
                       "REJECT (invalid witness, with findings); FINDINGS is not allowed for this role")
            elif verdict == "ACCEPT" and w is not True:
                ck.err("verdict ACCEPT says the witness is valid, so witness_satisfies_hypotheses must be true")
            elif verdict == "ACCEPT" and findings:
                ck.err("verdict ACCEPT says the witness is valid and takes an empty findings list (a COSMETIC remark "
                       "has no place in an evidence check)")
            # REJECT may come with witness_satisfies_hypotheses true: every hypothesis holds, but the conclusion or
            # the identified step does not fail
        errs.extend(ck.errs)
    if role == "convergence" and not is_reply:
        from .convergence import validate_convergence_check
        errs.extend(validate_convergence_check(parsed.get("convergence_check"), call, verdict))
    return errs


def check_receipt(receipt_path, call, raw_response, trace_path):
    """Return (receipt, trace_status, trace_text, error_code, problems)."""
    rp = Path(receipt_path)
    if not rp.is_absolute() or not rp.is_file():
        raise UsageError("--receipt must be an existing absolute path to a JSON file")
    try:
        r = parse_json_strict(rp.read_bytes())
    except ValueError as exc:
        return None, None, None, "RECEIPT_INVALID", ["receipt is not strict JSON: %s" % exc]
    k = schemas._Chk(r, "receipt")
    if not k.ok_dict():
        return None, None, None, "RECEIPT_INVALID", k.errs
    for f in ("provider", "tool_call_id", "thread_id", "model", "reasoning", "prompt_sha256", "response_sha256"):
        k.field(f, (str,), nonempty=True)
    k.field("provider_trace_sha256", (str, type(None)), required=False, pattern=schemas.SHA_RE)
    k.unknown(["provider", "tool_call_id", "thread_id", "model", "reasoning", "prompt_sha256", "response_sha256",
               "provider_trace_sha256"])
    if k.errs:
        return None, None, None, "RECEIPT_INVALID", k.errs
    probs = []
    if r["provider"] not in ENUMS["review_providers"]:
        return r, None, None, "CONFIG_MISMATCH", ["provider %r not in %s" % (r["provider"], ENUMS["review_providers"])]
    # the receipt must match the pin its call was begun under, and that pin must still be accepted
    pinned = (call.get("model", FIXED["model"]), call.get("reasoning", FIXED["reasoning"]))
    if (r["model"], r["reasoning"]) != pinned or not schemas.pin_accepted(*pinned):
        return r, None, None, "CONFIG_MISMATCH", ["reviewer config %s/%s is not the call's accepted pin %s/%s" % (
            r["model"], r["reasoning"], pinned[0], pinned[1])]
    if r["thread_id"] != call["thread_id"]:
        probs.append("receipt thread_id differs from the bound thread")
    if r["prompt_sha256"] != call["prompt_sha256"]:
        probs.append("receipt prompt_sha256 differs from the rendered prompt")
    if r["response_sha256"] != sha256_bytes(raw_response):
        probs.append("receipt response_sha256 does not match the response file")
    if probs:
        return r, None, None, "RECEIPT_INVALID", probs
    status, trace_text = "DECLARED", None
    th = r.get("provider_trace_sha256")
    if th and trace_path:
        tp = Path(trace_path)
        if not tp.is_absolute() or not tp.is_file():
            raise UsageError("--trace must be an existing absolute path")
        tb = tp.read_bytes()
        if len(tb) > TRACE_MAX_BYTES:
            return r, None, None, "RECEIPT_INVALID", ["trace file larger than %d bytes" % TRACE_MAX_BYTES]
        if sha256_bytes(tb) != th:
            return r, None, None, "RECEIPT_INVALID", ["trace file hash differs from provider_trace_sha256"]
        tt = tb.decode("utf-8", "replace")
        if r["thread_id"] not in tt or r["tool_call_id"] not in tt:
            return r, None, None, "RECEIPT_INVALID", ["trace does not mention the receipt's thread_id/tool_call_id"]
        for key in ("prompt_sha256", "response_sha256"):
            digest = r[key].split(":", 1)[-1]
            if digest not in tt:
                return r, None, None, "RECEIPT_INVALID", [
                    "trace does not embed the call's %s (a self-attested trace must carry the prompt and response "
                    "hashes)" % key]
        # self-attested: consistent with the receipt, NOT proof that a provider produced it
        status, trace_text = "SELF_ATTESTED_TRACE_BOUND", tt
    return r, status, trace_text, None, []


# ---------------------------------------------------------------- complete
def is_reply_call(c):
    return c.get("kind") == "reply"


def prompt_independence_problem(c, prompt_bytes):
    """None when the stored prompt is exactly the fixed-template rendering over the call's recorded path set (and
    every mandatory path is in it); 'unverifiable' for legacy calls without a path set; else a reason string."""
    paths = c.get("prompt_paths")
    if not paths:
        return "unverifiable"
    kind = c.get("kind", "review")
    if c.get("template") not in TEMPLATES_BY_KIND.get(kind, ()):
        return "template_not_fixed_for_kind_%s" % kind
    try:
        tmpl = load_template(c["template"], check_approved=False)
    except (UsageError, GateError):
        return "template_missing"
    if template_approval_problem(c["template"], tmpl):
        return "template_not_approved"
    if sha256_text(tmpl) != c.get("template_sha256"):
        return "template_changed_since_begin"
    if set(c.get("mandatory_paths") or []) - set(paths):
        return "mandatory_path_missing_from_prompt"
    if set(paths) != set(c.get("input_paths") or {}):
        return "prompt_paths_differ_from_hashed_inputs"
    expect = to_bytes(render_prompt(tmpl, c["role"], c["call_id"], paths, c.get("finding_ref") or ""))
    if expect != prompt_bytes:
        return "prompt_differs_from_template_rendering"
    return None


def _claim_universe(ws):
    cl = ws.read_json("report_claims")
    return None if cl is None else [c["claim_id"] for c in cl["claims"]]


def _fail_call(tx, ws, c, res, code, reason, extra_detail=None):
    c["state"], c["error_reason"], c["error_code"], c["acceptance_status"] = "ERROR", reason, code, "rejected"
    if res and c["role"] == "unit-review" and c.get("kind") != "reply" and res["workflow_state"] == "REVIEW_PENDING":
        res["workflow_state"] = "REVIEW_TIMEOUT"
    tx.touch("review_calls")
    tx.write_json("review_result", {"call_id": c["call_id"], "state": "ERROR", "error_code": code,
                                    "error_reason": reason}, call_id=c["call_id"])
    tx.commit("review_complete_error", "review_call", c["call_id"], to_state="ERROR",
              detail={"reason": reason, "error_code": code})


def review_complete(ws, call_id, response_path, receipt_path, trace_path=None):
    ws.require_initialized()
    rp = Path(response_path)
    if not rp.is_absolute() or not rp.is_file():
        raise UsageError("--response must be an existing absolute path")
    raw = rp.read_bytes()
    text, _info = read_source(rp)
    with ws.tx() as tx:
        c = _get_call(tx, call_id)
        if c.get("superseded_by"):
            raise GateError("%s is superseded by %s: its answer is not recorded (complete the replacement)"
                            % (call_id, c["superseded_by"]))
        if c["state"] != "PENDING":
            raise GateError("call %s is %s, not PENDING" % (call_id, c["state"]))
        if not c["thread_id"]:
            raise GateError("call %s has no thread_id: run review-bind before review-complete" % call_id)
        res = tx.results["results"].get(c["unit_id"]) if c["unit_id"] else None
        code = reason = None
        receipt = trace_status = trace_text = None
        receipt, trace_status, trace_text, code, probs = check_receipt(receipt_path, c, raw, trace_path)
        if code:
            reason = "; ".join(probs)
        if code is None:
            for o in tx.calls["calls"].values():
                if o["call_id"] == call_id or not o.get("receipt"):
                    continue
                if o["receipt"].get("tool_call_id") == receipt["tool_call_id"] or \
                        o["receipt"].get("response_sha256") == receipt["response_sha256"]:
                    code, reason = "RECEIPT_INVALID", "tool_call_id/response already used by %s (replay)" % o["call_id"]
                    break
        pp = ws.p("review_prompt", call_id=call_id)
        if code is None and (not pp.exists() or sha256_bytes(pp.read_bytes()) != c["prompt_sha256"]):
            code, reason = "PROMPT_TAMPERED", "prompt_artifact_hash_mismatch"
        if code is None and lint_prompt_text(pp.read_text(encoding="utf-8")):
            code, reason = "PROMPT_TAMPERED", "prompt_lint_failed"
        verified_independence = False
        if code is None:
            why = prompt_independence_problem(c, pp.read_bytes())
            if why == "unverifiable":
                pass                                # legacy call without a recorded path set: stays DECLARED
            elif why:
                code, reason = "PROMPT_TAMPERED", "prompt_not_fixed_rendering: " + why
            else:
                verified_independence = True
        if code is None:
            stale_inputs = [p for p, h in c["input_paths"].items()
                            if not Path(p).exists() or sha256_bytes(Path(p).read_bytes()) != h]
            if stale_inputs:
                code, reason = "INPUT_CHANGED", "input_changed_during_review"
        verdict, parsed = None, None
        if code is None:
            try:
                parsed = _extract_json(text)
            except ValueError:
                parsed = None
            universe = _claim_universe(ws) if c["role"] == "report-factcheck" else None
            errs = validate_response(parsed, c, universe) if parsed is not None else ["response is not JSON"]
            if errs:
                code, reason = "MALFORMED_RESPONSE", "malformed_response: " + "; ".join(errs[:6])
            else:
                verdict = parsed["verdict"]
        if code is None and c["role"] in ("statement-gate", "evidence-review"):
            st = ws.read_json("statement", unit_id=c["unit_id"])
            if c["role"] == "statement-gate" and (st.get("canonical_sha256") != c["statement_sha256"]
                                                  or st["statement_id"] != c["statement_id"]):
                code, reason = "INPUT_CHANGED", "statement_changed_during_review"
            if c["role"] == "evidence-review":
                ec = parsed["evidence_check"]
                if st["verbatim_sha256"] != c["statement_verbatim_sha256"]:
                    code, reason = "INPUT_CHANGED", "statement_changed_during_review"
                elif ec["evidence_id"] != c["evidence_id"]:
                    code, reason = "MALFORMED_RESPONSE", "malformed_response: evidence_check names another evidence"
        if code is None and c["role"] == "input-review":
            ic = parsed["input_check"]
            if ic["input_id"] != c["input_id"] or ic["statement_sha256"] != c["input_statement_sha256"]:
                code, reason = "MALFORMED_RESPONSE", ("malformed_response: input_check names another input or "
                                                      "statement hash")
        if code is None and c["role"] == "report-factcheck":
            if not ws.p("report_candidate").exists() or sha256_bytes(
                    ws.p("report_candidate").read_bytes()) != c["candidate_sha256"]:
                code, reason = "INPUT_CHANGED", "candidate_changed_during_review"
        stored = to_bytes(text)
        c["response_sha256"] = sha256_bytes(stored)
        c["returned_at"] = now_iso()
        tx.write_bytes("review_response", stored, call_id=call_id)
        if code:
            _fail_call(tx, ws, c, res, code, reason)
            if code == "INPUT_CHANGED":
                raise StaleError("review inputs changed while the call was pending: %s" % reason, call_id=call_id,
                                 error_code=code)
            raise GateError("review response rejected: %s (call now ERROR/%s and blocks finalize)" % (reason, code),
                            call_id=call_id, error_code=code)
        bound = trace_status == "SELF_ATTESTED_TRACE_BOUND"
        c["receipt"] = receipt
        c["state"], c["reviewer_verdict"] = "RETURNED", verdict
        c["trace_status"] = trace_status
        c["acceptance_status"] = "accepted" if bound else "provisional"
        c["finding_count"] = len(parsed["findings"])
        if verified_independence:
            c["prompt_independence"] = "VERIFIED"
        if c["role"] == "evidence-review":
            c["evidence_check"] = parsed["evidence_check"]
        if c["role"] == "input-review":
            c["input_check"] = parsed["input_check"]
        if c["role"] == "convergence" and not is_reply_call(c):
            c["convergence_check"] = parsed["convergence_check"]
        if is_reply_call(c):
            c["resolution_of_finding"] = parsed["resolution_of_finding"]
        from_s = to_s = None
        is_reply = c.get("kind") == "reply"
        if c["role"] == "statement-gate" and not is_reply:
            st = ws.read_json("statement", unit_id=c["unit_id"])
            passed = verdict == "ACCEPT"
            st["gate"] = {"status": "PASSED" if passed else "REJECTED", "review_call_id": call_id,
                          "reviewed_statement_sha256": c["statement_sha256"],
                          # the fidelity review read this exact text; a formatting-only revision keeps the gate
                          "reviewed_verbatim_sha256": c.get("statement_verbatim_sha256"),
                          # carry-over (core.advance) needs the surroundings the reviewer judged against
                          "context_sha256": statement_context_sha(
                              (ws.read_json("frozen_manifest") or {}).get("fingerprints"), tx.doc("graph"),
                              tx.doc("semantic_edges"), c["unit_id"])}
            tx.write_json("statement", st, unit_id=c["unit_id"])
            from_s, to_s = res["workflow_state"], "GATE_PASSED" if passed else "GATE_REJECTED"
            check_transition(from_s, to_s)
            res["workflow_state"] = to_s
            res["gate_trace_bound"] = bound
        elif c["role"] == "unit-review" and not is_reply:
            from_s, to_s = res["workflow_state"], "REVIEWED"
            check_transition(from_s, to_s)
            res["workflow_state"], res["reviewed"] = to_s, bound
        tx.touch("review_calls")
        findings = [dict(f, finding_id="%s#%d" % (call_id, n + 1)) for n, f in enumerate(parsed["findings"])]
        tx.write_json("review_result", {
            "call_id": call_id, "state": "RETURNED", "reviewer_verdict": verdict, "finding_count": len(findings),
            "response_sha256": c["response_sha256"], "thread_id": c["thread_id"], "kind": c.get("kind", "review"),
            "acceptance_status": c["acceptance_status"], "trace_status": trace_status, "receipt": receipt,
            "trace_text": trace_text, "findings": findings,
            "coverage": parsed["coverage"]}, call_id=call_id)
        ev = tx.commit("review_complete", "review_call", call_id, from_state=from_s, to_state=to_s,
                       detail={"reviewer_verdict": verdict, "trace_status": trace_status})
    return {"call_id": call_id, "state": "RETURNED", "reviewer_verdict": verdict, "trace_status": trace_status,
            "acceptance_status": c["acceptance_status"], "finding_count": c["finding_count"], "unit_state": to_s,
            "event_head": ev["seq"],
            "note": ("self-attested trace accepted: consistent with the receipt, not proof of provenance "
                     "(honest-executor model)") if bound else
            "DECLARED receipt (no trace file): provisional; cannot support a submission PASS",
            "next": _next_hint(c)}


def _next_hint(c):
    """What to do with the findings of a RETURNED call. Only unit-review calls and statement-gate replies are in
    the finalize disposition universe (returned_findings); convergence findings are gated by convergence-verdict;
    report-factcheck findings are not gated."""
    if not c["finding_count"]:
        return None
    refs = ["%s#%d" % (c["call_id"], n + 1) for n in range(c["finding_count"])]
    if c["role"] == "unit-review" or (c["role"] == "statement-gate" and c.get("kind") == "reply"):
        return ("dispose of each finding: record --kind issue with finding_refs %s (or a DISMISSED issue "
                "with a disposition)" % refs)
    if c["role"] == "convergence":
        return ("these findings are not part of the finalize disposition gate, but convergence-verdict refuses "
                "CONVERGED until each is disposed: record --kind issue with finding_refs %s (any unit)" % refs)
    return ("these findings are not part of the finalize disposition gate: record each real problem with "
            "record --kind issue (finding_refs %s links the issue to this review; optional)" % refs)


# ---------------------------------------------------------------- timeout / fail
def review_timeout(ws, call_id, reason, error_code="TIMEOUT"):
    if error_code not in ("TIMEOUT", "QUOTA_WAIT"):
        raise UsageError("review-timeout --error-code must be TIMEOUT or QUOTA_WAIT (use review-fail otherwise)")
    ws.require_initialized()
    with ws.tx() as tx:
        c = _get_call(tx, call_id)
        if c["state"] != "PENDING":
            raise GateError("can only time out a PENDING call (is %s)" % c["state"])
        c["state"], c["error_reason"], c["acceptance_status"] = "TIMEOUT", reason or "timeout", "rejected"
        c["error_code"] = error_code
        res = tx.results["results"].get(c["unit_id"]) if c["unit_id"] else None
        to_s = None
        if res and c["role"] == "unit-review" and c.get("kind") != "reply" and res["workflow_state"] == "REVIEW_PENDING":
            check_transition("REVIEW_PENDING", "REVIEW_TIMEOUT")
            res["workflow_state"], to_s = "REVIEW_TIMEOUT", "REVIEW_TIMEOUT"
        tx.touch("review_calls")
        ev = tx.commit("review_timeout", "review_call", call_id, to_state=to_s,
                       detail={"reason": reason, "error_code": error_code})
    return {"call_id": call_id, "state": "TIMEOUT", "error_code": error_code, "blocks_finalize": True,
            "next": "no automatic retry: inspect the trace, then review-begin --supersedes %s (same model/effort) "
                    "or finalize-result --as-unfinished" % call_id, "event_head": ev["seq"]}


def review_fail(ws, call_id, error_code, reason=""):
    if error_code not in ENUMS["review_error_codes"]:
        raise UsageError("--error-code must be one of %s" % ENUMS["review_error_codes"])
    ws.require_initialized()
    with ws.tx() as tx:
        c = _get_call(tx, call_id)
        if c["state"] != "PENDING":
            raise GateError("can only fail a PENDING call (is %s)" % c["state"])
        res = tx.results["results"].get(c["unit_id"]) if c["unit_id"] else None
        _fail_call(tx, ws, c, res, error_code, reason or error_code.lower())
        head = tx.results["event_head"]
    return {"call_id": call_id, "state": "ERROR", "error_code": error_code,
            "blocks_finalize": error_code in ENUMS["review_blocking_error_codes"],
            "next": "review-begin --supersedes %s for an explicit retry, or finalize-result --as-unfinished" % call_id,
            "event_head": head}


# ---------------------------------------------------------------- finding dispositions
def returned_findings(calls_doc, unit_id):
    """All finding refs (RV-NNNN#n) of RETURNED unit-review calls AND of replies (including replies to a statement
    gate): a reply that raises a NEW finding enters the disposition universe like any other. A RETURNED call can
    never be superseded, so no finding disappears behind a later ACCEPT."""
    out = []
    for cid, c in sorted(calls_doc["calls"].items()):
        if c.get("unit_id") != unit_id or c["state"] != "RETURNED":      # superseded or not: RETURNED always counts
            continue
        if c["role"] == "unit-review" or (c["role"] == "statement-gate" and c.get("kind") == "reply"):
            out += ["%s#%d" % (cid, n + 1) for n in range(int(c.get("finding_count", 0)))]
    return out


def returned_findings_of_call(c):
    """Finding refs RV-NNNN#n of one RETURNED call."""
    if c.get("state") != "RETURNED":
        return []
    return ["%s#%d" % (c["call_id"], n + 1) for n in range(int(c.get("finding_count", 0)))]


def undisposed_findings(calls_doc, issues_doc, unit_id):
    covered = set()
    for i in issues_doc["issues"]:
        if i["unit_id"] == unit_id:
            covered |= set(i.get("finding_refs", []))
    return [f for f in returned_findings(calls_doc, unit_id) if f not in covered]
