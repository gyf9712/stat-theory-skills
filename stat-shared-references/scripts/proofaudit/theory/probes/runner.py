"""Probe runner: validates a spec, runs one probe, returns a deterministic receipt; bundles receipts.

Probes are pure functions of the submitted payload. They never write files, never evaluate payload content and
never import anything named by a payload.
"""
from ...codec import canonical_json, canonical_sha256
from ._common import ProbeInputError, check_keys, count_nodes, fail, has_float, require_dict, require_enum, \
    require_list, require_str
from . import (boundary_scan, convergence_modes, probability_budget, quantifier_diff, rate_ledger,
               usepoint_matrix)

PROBE_VERSION = "1.0.0"
BUNDLE_SCHEMA = "theory-probe-bundle/1"
PROBES = {
    "quantifier_diff": quantifier_diff.run,
    "boundary_scan": boundary_scan.run,
    "rate_ledger": rate_ledger.run,
    "probability_budget": probability_budget.run,
    "convergence_modes": convergence_modes.run,
    "usepoint_matrix": usepoint_matrix.run,
}
STATUSES = ("PASS", "EXACT_FAILURE", "STRUCTURAL_MISMATCH", "CANDIDATE", "UNRESOLVED", "NOT_APPLICABLE")
ARITH = ("EXACT_RATIONAL", "SYMBOLIC", "STRUCTURAL", "FLOAT_CANDIDATE")
_SEVERITY = ["EXACT_FAILURE", "STRUCTURAL_MISMATCH", "UNRESOLVED", "CANDIDATE", "PASS"]
SPEC_KEYS = ["probe_id", "version", "unit_id", "statement_sha256", "proof_sha256", "binding_refs", "payload"]


def aggregate(statuses):
    if not statuses:
        return "NOT_APPLICABLE"
    for s in _SEVERITY:
        if s in statuses:
            return s
    return "NOT_APPLICABLE"


def run_probe(spec):
    check_keys(spec, SPEC_KEYS, [], "spec")
    pid = require_enum(spec["probe_id"], tuple(PROBES), "spec.probe_id")
    if spec["version"] != PROBE_VERSION:
        fail("spec.version %r does not match probe version %s" % (str(spec["version"])[:20], PROBE_VERSION))
    for k in ("unit_id", "statement_sha256", "proof_sha256"):
        require_str(spec[k], "spec." + k)
    refs = [require_str(r, "spec.binding_refs[]") for r in require_list(spec["binding_refs"], "spec.binding_refs")]
    payload = dict(require_dict(spec["payload"], "spec.payload"))
    count_nodes(payload)
    evidence = payload.pop("evidence_kind", "exact")
    require_enum(evidence, ("exact", "sampled"), "payload.evidence_kind")
    floaty = has_float(payload) or evidence == "sampled"
    out = PROBES[pid](payload)
    checks = [dict(c) for c in out["checks"]]
    mode = out["arithmetic_mode"]
    if floaty:
        mode = "FLOAT_CANDIDATE"
        for c in checks:
            if c["status"] in ("PASS", "EXACT_FAILURE", "STRUCTURAL_MISMATCH"):
                c["detail"] = "[capped: float or sampled input] " + c["detail"]
                c["status"] = "CANDIDATE"
    status = aggregate([c["status"] for c in checks])
    witness = None
    for s in _SEVERITY[:-1]:
        for c in checks:
            if c["status"] == s and "witness" in c:
                witness = c["witness"]
                break
        if witness is not None:
            break
    input_sha = canonical_sha256(spec)
    receipt_id = "rcpt_" + canonical_sha256({"probe_id": pid, "version": PROBE_VERSION, "input_sha256": input_sha})[-16:]
    return {
        "receipt_id": receipt_id,
        "input_sha256": input_sha,
        "probe_id": pid,
        "version": PROBE_VERSION,
        "unit_id": spec["unit_id"],
        "statement_sha256": spec["statement_sha256"],
        "proof_sha256": spec["proof_sha256"],
        "binding_refs": sorted(refs),
        "status": status,
        "arithmetic_mode": mode,
        "checks": checks,
        "witness": witness,
        "binding_status": "NEEDS_SEMANTIC_VALIDATION",
    }


def build_bundle(receipts):
    seen = {}
    for r in require_list(receipts, "receipts"):
        require_dict(r, "receipt")
        for k in ("receipt_id", "input_sha256", "probe_id", "version", "status", "arithmetic_mode", "checks",
                  "binding_status"):
            if k not in r:
                fail("receipt missing %s" % k)
        require_enum(r["status"], STATUSES, "receipt.status")
        require_enum(r["arithmetic_mode"], ARITH, "receipt.arithmetic_mode")
        require_enum(r["probe_id"], tuple(PROBES), "receipt.probe_id")
        if r["receipt_id"] in seen and canonical_json(seen[r["receipt_id"]]) != canonical_json(r):
            fail("conflicting receipts with the same id")
        seen[r["receipt_id"]] = r
    body = {"schema_version": BUNDLE_SCHEMA, "receipts": [seen[k] for k in sorted(seen)]}
    out = dict(body)
    out["probe_bundle_sha256"] = canonical_sha256(body)
    return out
