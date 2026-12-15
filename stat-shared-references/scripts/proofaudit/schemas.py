"""Hand-written validators (no jsonschema). Every validator returns a list of error strings."""
import re

from .errors import SchemaError
from .registry import ENUMS

ID_RE = {
    "unit": re.compile(r"^U-\d{4,}$"),
    "issue": re.compile(r"^I-\d{4,}$"),
    "input": re.compile(r"^IN-\d{4,}$"),
    "evidence": re.compile(r"^E-\d{4,}$"),
    "call": re.compile(r"^RV-\d{4,}$"),
    "statement": re.compile(r"^ST-U-\d{4,}-r\d{3,}$"),
    "diff": re.compile(r"^D-\d{4,}$"),
    "snapshot": re.compile(r"^SNAP-\d{4,}$"),
    "freeze": re.compile(r"^FRZ-\d{4,}$"),
}
SHA_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
EVIDENCE_REF_RE = re.compile(r"^(review|evidence|quote):((?:RV|E|Q)-\d{4,})$")
FINDING_REF_RE = re.compile(r"^(RV-\d{4,})#(\d+)$")
TYPED_ID_RE = re.compile(r"^(?:U|I|IN|E|RV)-\d{4,}$")
# a fact-check ref may also name the freeze, snapshot or diff ids that REPORT_DATA.json itself carries
FACTCHECK_REF_RE = re.compile(r"^(?:U|I|IN|E|RV|FRZ|SNAP|D)-\d{4,}$")
CLAIM_ID_RE = re.compile(r"^CL-[0-9a-f]{12}(?:-\d+)?$")

QUANTIFIERS = ["forall", "exists", "exists_unique", "for_each", "given", "fixed"]
CONST_SCOPES = ["universal", "existential", "depends_on"]


class _Chk:
    def __init__(self, obj, where="$"):
        self.errs = []
        self.obj = obj
        self.where = where

    def err(self, msg):
        self.errs.append("%s: %s" % (self.where, msg))

    def ok_dict(self):
        if not isinstance(self.obj, dict):
            self.err("expected object")
            return False
        return True

    def field(self, name, types, required=True, enum=None, pattern=None, nonempty=False):
        if name not in self.obj:
            if required:
                self.err("missing field %r" % name)
            return None
        v = self.obj[name]
        if v is None and not required:
            return None
        if isinstance(v, bool) and bool not in types:
            self.err("%r must not be boolean" % name)
            return v
        if not isinstance(v, types):
            self.err("%r has wrong type (%s)" % (name, type(v).__name__))
            return v
        if enum is not None and v not in enum:
            self.err("%r=%r not in %s" % (name, v, enum))
        if pattern is not None and isinstance(v, str) and not pattern.match(v):
            self.err("%r=%r does not match %s" % (name, v, pattern.pattern))
        if nonempty and not v:
            self.err("%r must be non-empty" % name)
        return v

    def str_list(self, name, required=True):
        v = self.field(name, (list,), required)
        if isinstance(v, list):
            for i, x in enumerate(v):
                if not isinstance(x, str):
                    self.err("%s[%d] must be a string" % (name, i))
        return v

    def unknown(self, allowed):
        extra = sorted(set(self.obj) - set(allowed))
        if extra:
            self.err("unknown fields %s" % extra)


def pin_accepted(model, reasoning):
    """The current pin, a legacy model at a legacy effort, or an explicit legacy model/effort pair.
    New calls always begin at review_fixed; the others keep earlier reviews valid."""
    fixed = ENUMS["review_fixed"]
    if (model, reasoning) == (fixed["model"], fixed["reasoning"]):
        return True
    if (model in ENUMS.get("review_legacy_accepted_models", [])
            and reasoning in ENUMS.get("review_legacy_accepted_reasoning", [])):
        return True
    return [model, reasoning] in ENUMS.get("review_legacy_accepted_pins", [])


def raise_if(errors, what):
    if errors:
        raise SchemaError("%s failed schema validation (%d error%s)" % (what, len(errors),
                                                                       "" if len(errors) == 1 else "s"),
                          errors=errors)


# --- severity -----------------------------------------------------------------
def compute_severity(axis_a, axis_b):
    try:
        return ENUMS["severity_matrix"][axis_a][axis_b]
    except KeyError:
        raise SchemaError("no severity for axes (%r, %r)" % (axis_a, axis_b))


def mechanical_to_s(level):
    try:
        return ENUMS["mechanical_severity_to_s"][level]
    except KeyError:
        raise SchemaError("unknown mechanical severity %r" % level)


# --- statement ----------------------------------------------------------------
def validate_canonical(c, where="canonical"):
    k = _Chk(c, where)
    if not k.ok_dict():
        return k.errs
    binders = k.field("binders_in_order", (list,))
    for i, b in enumerate(binders or []):
        bk = _Chk(b, "%s.binders_in_order[%d]" % (where, i))
        if bk.ok_dict():
            bk.field("name", (str,), nonempty=True)
            bk.field("quantifier", (str,), enum=QUANTIFIERS)
            bk.field("domain", (str,), nonempty=True)
            bk.str_list("constraints")
        k.errs.extend(bk.errs)
    k.str_list("hypothesis_ids")
    k.field("conclusion", (str,), nonempty=True)
    consts = k.field("constants", (list,))
    for i, c1 in enumerate(consts or []):
        ck = _Chk(c1, "%s.constants[%d]" % (where, i))
        if ck.ok_dict():
            ck.field("name", (str,), nonempty=True)
            ck.field("scope", (str,), enum=CONST_SCOPES)
            ck.str_list("may_depend_on")
        k.errs.extend(ck.errs)
    k.field("probability_mode", (str,), nonempty=True)
    k.field("asymptotic_regime", (str,), nonempty=True)
    k.field("uniformity_scope", (str,), nonempty=True)
    k.unknown(["binders_in_order", "hypothesis_ids", "conclusion", "constants", "probability_mode",
               "asymptotic_regime", "uniformity_scope"])
    return k.errs


def validate_statement(st):
    k = _Chk(st, "statement")
    if not k.ok_dict():
        return k.errs
    k.field("schema_version", (str,), enum=["2.0"])
    k.field("statement_id", (str,), pattern=ID_RE["statement"])
    k.field("unit_id", (str,), pattern=ID_RE["unit"])
    k.field("revision", (int,))
    k.field("kind", (str,), enum=ENUMS["inventory_kinds"])
    k.field("label", (str,), required=False)
    src = k.field("source", (dict,))
    if isinstance(src, dict):
        sk = _Chk(src, "statement.source")
        sk.field("path", (str,), nonempty=True)
        sk.field("line_start", (int,))
        sk.field("line_end", (int,))
        sk.field("source_file_sha256", (str,), pattern=SHA_RE)
        k.errs.extend(sk.errs)
    k.field("verbatim_latex", (str,), nonempty=True)
    k.field("verbatim_sha256", (str,), pattern=SHA_RE)
    canon = st.get("canonical")
    if canon is not None:
        k.errs.extend(validate_canonical(canon))
        k.field("canonical_sha256", (str,), pattern=SHA_RE)
    gate = k.field("gate", (dict,))
    if isinstance(gate, dict):
        gk = _Chk(gate, "statement.gate")
        gk.field("status", (str,), enum=["UNREVIEWED", "PENDING", "PASSED", "REJECTED"])
        gk.field("review_call_id", (str, type(None)), required=False)
        gk.field("reviewed_statement_sha256", (str, type(None)), required=False)
        gk.field("reviewed_verbatim_sha256", (str, type(None)), required=False)
        gk.field("context_sha256", (str, type(None)), required=False)
        if gate.get("status") in ("PASSED", "REJECTED") and not isinstance(gate.get("reviewed_verbatim_sha256"), str):
            gk.err("a reviewed gate must record reviewed_verbatim_sha256 (the exact text the reviewer read)")
        k.errs.extend(gk.errs)
    return k.errs


# --- inputs -------------------------------------------------------------------
INPUT_SUBMIT_FIELDS = ["consumer_unit_id", "used_at_step", "provenance", "statement", "required_form",
                       "load_bearing", "verification_status", "source_ref", "upstream_issue_id",
                       "evidence_refs"]


def validate_input_submission(sub):
    k = _Chk(sub, "input")
    if not k.ok_dict():
        return k.errs
    if "input_id" in sub:
        k.err("input_id is allocated by the CLI; do not supply it")
    k.field("consumer_unit_id", (str,), pattern=ID_RE["unit"])
    k.field("used_at_step", (str,), nonempty=True)
    prov = k.field("provenance", (str,), enum=ENUMS["input_provenance"])
    k.field("statement", (str,), nonempty=True)
    k.field("required_form", (str,), required=False)
    k.field("load_bearing", (bool,))
    vs = k.field("verification_status", (str,), enum=ENUMS["verification_status"])
    sref = k.field("source_ref", (dict, type(None)), required=False)
    up = k.field("upstream_issue_id", (str, type(None)), required=False)
    ev = k.str_list("evidence_refs", required=False) or []
    if prov == "PAPER_CITATION":
        if not isinstance(sref, dict) or not sref.get("bibkey") or not sref.get("result_locator"):
            k.err("PAPER_CITATION requires source_ref.bibkey and source_ref.result_locator")
    if prov == "UPSTREAM_ISSUE_CLAUSE":
        if not up or not ID_RE["issue"].match(up):
            k.err("UPSTREAM_ISSUE_CLAUSE requires upstream_issue_id (I-NNNN)")
    if prov == "PENDING_PREDECESSOR_CLAUSE" and vs != "PENDING":
        k.err("PENDING_PREDECESSOR_CLAUSE must have verification_status PENDING")
    for ref in ev:
        if not EVIDENCE_REF_RE.match(ref):
            k.err("evidence_refs entry %r is not a typed reference (review:RV-NNNN | evidence:E-NNNN | "
                  "quote:Q-NNNN)" % ref)
    if prov == "PAPER_CITATION" and vs not in ENUMS["paper_citation_max_verification"]:
        k.err("PAPER_CITATION is capped at %s until a quote-record exists (no such command yet); got %s"
              % (ENUMS["paper_citation_max_verification"], vs))
    if vs in ENUMS["verification_requires_evidence"] and not ev:
        k.err("verification_status %s requires non-empty evidence_refs (typed review/evidence receipt)" % vs)
    if vs == "INDEPENDENTLY_CHECKED" and not any(r.startswith("review:") for r in ev):
        k.err("INDEPENDENTLY_CHECKED requires a review:RV-NNNN reference (independent reviewer receipt)")
    k.unknown(INPUT_SUBMIT_FIELDS)
    return k.errs


def validate_input_record(rec):
    k = _Chk(rec, "input_record")
    if not k.ok_dict():
        return k.errs
    k.field("input_id", (str,), pattern=ID_RE["input"])
    k.errs.extend(validate_input_submission({kk: vv for kk, vv in rec.items()
                                             if kk not in ("input_id", "generated_issue_id", "created_event_seq",
                                                           "check_receipts")}))
    rcs = k.field("check_receipts", (list,), required=False)
    for i, r in enumerate(rcs or []):
        rk = _Chk(r, "input_record.check_receipts[%d]" % i)
        if rk.ok_dict():
            rk.field("consumer_unit_id", (str,), pattern=ID_RE["unit"])
            rk.field("input_id", (str,), pattern=ID_RE["input"])
            rk.field("statement_sha256", (str,), pattern=SHA_RE)
            rk.field("source_locator", (str,), nonempty=True)
            rk.field("status", (str,), enum=ENUMS["input_check_status"])
            rk.field("check_level", (str,), enum=ENUMS["input_check_level"])
            rk.field("review_call_id", (str,), pattern=ID_RE["call"])
            rk.unknown(["consumer_unit_id", "input_id", "statement_sha256", "source_locator", "status",
                        "check_level", "review_call_id"])
        k.errs.extend(rk.errs)
    return k.errs


# --- issues -------------------------------------------------------------------
ISSUE_SUBMIT_FIELDS = ["unit_id", "category", "axis_a", "axis_b", "responsibility", "severity", "state",
                       "confidence", "statement_ref", "location", "affected_claim_ids", "evidence_ids",
                       "review_call_ids", "summary", "disposition", "source", "finding_refs"]


def validate_issue_submission(sub, allow_mechanical=False):
    k = _Chk(sub, "issue")
    if not k.ok_dict():
        return k.errs
    if "issue_id" in sub:
        k.err("issue_id is allocated by the CLI inside the lock; do not supply it")
    k.field("unit_id", (str,), pattern=ID_RE["unit"])
    cat = k.field("category", (str,), pattern=re.compile(r"^[A-Z][A-Z0-9_]*$"))
    if isinstance(cat, str) and cat not in ENUMS["issue_categories_known"] and not (
            allow_mechanical and cat.startswith("MECHANICAL_")):
        k.err("category %r is not in enums.json issue_categories_known (MECHANICAL_* is reserved for "
              "record --kind mechanical-finding)" % cat)
    a = k.field("axis_a", (str,), enum=ENUMS["axis_a"])
    b = k.field("axis_b", (str,), enum=ENUMS["axis_b"], required=False)
    k.field("responsibility", (str,), enum=ENUMS["responsibility"])
    k.field("state", (str,), enum=ENUMS["issue_state"])
    k.field("confidence", (str,), enum=ENUMS["confidence"], required=False)
    k.field("summary", (str,), nonempty=True)
    loc = k.field("location", (dict, type(None)), required=False)
    if isinstance(loc, dict):
        lk = _Chk(loc, "issue.location")
        lk.field("path", (str,), nonempty=True)
        lk.field("line_start", (int,))
        lk.field("line_end", (int,))
        k.errs.extend(lk.errs)
    k.str_list("affected_claim_ids", required=False)
    k.str_list("evidence_ids", required=False)
    k.str_list("review_call_ids", required=False)
    fr = k.str_list("finding_refs", required=False) or []
    for r in fr:
        if not FINDING_REF_RE.match(r):
            k.err("finding_refs entry %r must look like RV-0003#2" % r)
    k.field("disposition", (str,), enum=ENUMS["disposition"], required=False)
    if "severity" in sub and b is not None:
        sv = sub["severity"]
        if sv in ENUMS["mechanical_severity_to_s"]:
            sv = ENUMS["mechanical_severity_to_s"][sv]
        if a in ENUMS["axis_a"] and b in ENUMS["axis_b"]:
            expected = compute_severity(a, b)
            if sv != expected:
                k.err("supplied severity %r disagrees with computed %s for (%s, %s); severity is computed "
                      "by the CLI and any disagreeing value is rejected" % (sub["severity"], expected, a, b))
    k.unknown(ISSUE_SUBMIT_FIELDS)
    return k.errs


def validate_issue_record(rec):
    k = _Chk(rec, "issue_record")
    if not k.ok_dict():
        return k.errs
    k.field("issue_id", (str,), pattern=ID_RE["issue"])
    k.field("severity", (str,), enum=ENUMS["severity"])
    if rec.get("axis_a") in ENUMS["axis_a"] and rec.get("axis_b") in ENUMS["axis_b"]:
        if rec.get("severity") != compute_severity(rec["axis_a"], rec["axis_b"]):
            k.err("stored severity disagrees with computed severity")
    body = {kk: vv for kk, vv in rec.items() if kk not in ("issue_id", "created_event_seq", "repair_status",
                                                         "history", "mechanical_origin", "generated_by",
                                                         "fix_event_seq", "fixed_from", "closed_by", "waived_by",
                                                         "axis_b_basis",
                                                         "impact_basis_sha256")}
    if "impact_basis_sha256" in rec and not (isinstance(rec["impact_basis_sha256"], str)
                                             and SHA_RE.match(rec["impact_basis_sha256"])):
        k.err("impact_basis_sha256 must be a sha256 hash")
    k.errs.extend(validate_issue_submission(body, allow_mechanical=bool(rec.get("mechanical_origin"))))
    return k.errs


# --- evidence -----------------------------------------------------------------
def validate_evidence(ev):
    k = _Chk(ev, "evidence")
    if not k.ok_dict():
        return k.errs
    k.field("schema_version", (str,), enum=["2.0"])
    k.field("evidence_id", (str,), pattern=ID_RE["evidence"])
    k.field("issue_id", (str,), pattern=ID_RE["issue"])
    kind = k.field("kind", (str,), enum=ENUMS["evidence_kind"])
    exact = k.field("exactness", (str,), enum=ENUMS["evidence_exactness"])
    k.field("claim", (str,), nonempty=True)
    st = k.field("status", (str,), enum=ENUMS["evidence_status"])
    k.field("validated_by_call", (str, type(None)), required=False)
    if st == "VALIDATED" and not ev.get("validated_by_call"):
        k.err("VALIDATED evidence needs validated_by_call (independent reviewer receipt, evidence-validate)")
    cert = k.field("failure_certificate", (dict, type(None)), required=False)
    rcpt = k.field("execution_receipt", (dict, type(None)), required=False)
    if cert is None and rcpt is None:
        k.err("need failure_certificate or execution_receipt")
    if isinstance(cert, dict):
        ck = _Chk(cert, "evidence.failure_certificate")
        ck.str_list("premises")
        ck.field("claimed_transition", (str,), nonempty=True)
        ck.field("failed_condition", (str,), nonempty=True)
        ck.str_list("source_refs")
        if not cert.get("premises"):
            ck.err("premises must be non-empty")
        k.errs.extend(ck.errs)
    if isinstance(rcpt, dict):
        rk = _Chk(rcpt, "evidence.execution_receipt")
        rk.field("exit_code", (int,))
        rk.field("timed_out", (bool,))
        rk.field("stdout_sha256", (str,), pattern=SHA_RE)
        rk.field("stderr_sha256", (str,), pattern=SHA_RE)
        rk.field("script_sha256", (str,), pattern=SHA_RE)
        rk.field("numeric_mode", (str,), enum=ENUMS["numeric_mode"])
        k.errs.extend(rk.errs)
    if exact in ("NUMERIC", "RANDOM") and ev.get("status") == "VALIDATED":
        k.err("floating-point/random evidence may only be CANDIDATE, never VALIDATED")
    if kind in ("COUNTEREXAMPLE_NUMERIC", "SEARCH_RANDOM") and ev.get("status") == "VALIDATED":
        k.err("%s evidence may only be CANDIDATE" % kind)
    return k.errs


# --- review call --------------------------------------------------------------
def validate_review_call(c):
    k = _Chk(c, "review_call")
    if not k.ok_dict():
        return k.errs
    k.field("call_id", (str,), pattern=ID_RE["call"])
    k.field("role", (str,), enum=ENUMS["review_role"])
    k.field("unit_id", (str, type(None)), required=False)
    k.field("kind", (str,), required=False, enum=ENUMS["review_kinds"])
    k.field("state", (str,), enum=ENUMS["review_call_state"])
    k.field("thread_id", (str, type(None)))
    k.field("model", (str,), nonempty=True)
    k.field("reasoning", (str,), nonempty=True)
    k.field("template", (str,), nonempty=True)
    k.field("template_sha256", (str,), pattern=SHA_RE)
    k.field("prompt_sha256", (str,), pattern=SHA_RE)
    k.field("input_paths", (dict,))
    k.field("acceptance_status", (str,), enum=ENUMS["review_acceptance"])
    k.field("prompt_independence", (str,), enum=["DECLARED", "VERIFIED"])
    ec = k.field("error_code", (str, type(None)), required=False)
    if ec is not None and ec not in ENUMS["review_error_codes"]:
        k.err("error_code %r not in review_error_codes" % ec)
    k.field("trace_status", (str, type(None)), required=False, enum=ENUMS["review_trace_status"] + [None])
    st = c.get("state")
    if st in ("ERROR", "TIMEOUT") and not ec:
        k.err("%s call needs a typed error_code" % st)
    if c.get("superseded_by") and st not in ENUMS["supersedable_call_states"]:
        k.err("a %s call can never be superseded (only %s)" % (st, "/".join(ENUMS["supersedable_call_states"])))
    if st == "RETURNED":
        if not c.get("thread_id"):
            k.err("RETURNED call must be bound to a thread_id")
        k.field("response_sha256", (str,), pattern=SHA_RE)
        rc = k.field("receipt", (dict,))
        if isinstance(rc, dict):
            for f in ("provider", "tool_call_id", "thread_id", "model", "reasoning", "prompt_sha256",
                      "response_sha256"):
                if not isinstance(rc.get(f), str) or not rc.get(f):
                    k.err("receipt.%s missing" % f)
        if c.get("trace_status") not in ENUMS["review_trace_status"]:
            k.err("RETURNED call needs trace_status")
        if c.get("acceptance_status") == "accepted" and c.get("trace_status") != "SELF_ATTESTED_TRACE_BOUND":
            k.err("only a SELF_ATTESTED_TRACE_BOUND call may be accepted (DECLARED receipts are provisional)")
    if c.get("acceptance_status") == "accepted":
        if st != "RETURNED":
            k.err("only a RETURNED call may be accepted")
        if not pin_accepted(c.get("model"), c.get("reasoning")):
            k.err("accepted review must be %s/%s" % (ENUMS["review_fixed"]["model"],
                                                     ENUMS["review_fixed"]["reasoning"]))
    return k.errs


# --- results / run / manifest -------------------------------------------------
def validate_results(doc):
    k = _Chk(doc, "RESULTS")
    if not k.ok_dict():
        return k.errs
    k.field("schema_version", (str,), enum=["2.0"])
    res = k.field("results", (dict,))
    for uid, r in (res or {}).items():
        rk = _Chk(r, "RESULTS.results[%s]" % uid)
        if not ID_RE["unit"].match(uid):
            rk.err("bad unit id")
        if rk.ok_dict():
            rk.field("kind", (str,), enum=ENUMS["inventory_kinds"])
            rk.field("auditable", (bool,))
            rk.field("workflow_state", (str,), enum=ENUMS["workflow_state"])
            rk.field("verdict", (str, type(None)), enum=ENUMS["result_verdict"] + [None])
            rk.field("source_statement_id", (str,), pattern=ID_RE["statement"])
            rk.str_list("dependency_ids")
            rk.str_list("issue_ids")
            rk.str_list("review_call_ids")
            if r.get("workflow_state") == "FINALIZED" and not r.get("verdict"):
                rk.err("FINALIZED result has no verdict")
            if r.get("verdict") and r.get("workflow_state") not in ("FINALIZED", "UNFINISHED", "SUPERSEDED",
                                                                      "STALE"):
                rk.err("verdict set while state is %s" % r.get("workflow_state"))
        k.errs.extend(rk.errs)
    k.field("event_head", (int,))
    mids = k.field("main_result_ids", (list,), required=False)
    if isinstance(mids, list):
        live = {u for u, r in (res or {}).items()
                if isinstance(r, dict) and r.get("auditable") and r.get("workflow_state") != "SUPERSEDED"}
        bad = sorted(str(x) for x in mids if not isinstance(x, str) or x not in live)
        if bad:
            k.err("main_result_ids %s are not existing auditable units" % bad)
        if len(set(map(str, mids))) != len(mids):
            k.err("main_result_ids has duplicates")
        if not mids and live and doc.get("active_freeze_id") and doc.get("assurance") == "submission":
            k.err("main_result_ids is empty: register the headline results (theorem environments in the main "
                  "file, or init/freeze --main-label) - assurance=submission needs a non-empty main set")
    return k.errs


def validate_frozen_manifest(m):
    k = _Chk(m, "frozen_manifest")
    if not k.ok_dict():
        return k.errs
    k.field("schema_version", (str,), enum=["2.0"])
    k.field("freeze_id", (str,), pattern=re.compile(r"^FRZ-\d{4,}$"))
    k.field("revision", (int,))
    files = k.field("source_files", (list,))
    for i, f in enumerate(files or []):
        fk = _Chk(f, "frozen_manifest.source_files[%d]" % i)
        if fk.ok_dict():
            fk.field("path", (str,), nonempty=True)
            fk.field("raw_sha256", (str,), pattern=SHA_RE)
            fk.field("normalized_sha256", (str,), pattern=SHA_RE)
        k.errs.extend(fk.errs)
    k.field("source_set_sha256", (str,), pattern=SHA_RE)
    return k.errs


def validate_issues_doc(doc):
    errs = []
    seen = set()
    for i in doc.get("issues", []):
        errs.extend(validate_issue_record(i))
        if i.get("issue_id") in seen:
            errs.append("duplicate issue id %s" % i.get("issue_id"))
        seen.add(i.get("issue_id"))
    return errs


def validate_inputs_doc(doc):
    errs = []
    seen = set()
    for i in doc.get("inputs", []):
        errs.extend(validate_input_record(i))
        if i.get("input_id") in seen:
            errs.append("duplicate input id %s" % i.get("input_id"))
        seen.add(i.get("input_id"))
    return errs
