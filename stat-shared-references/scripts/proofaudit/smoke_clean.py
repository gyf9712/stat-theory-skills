"""End-to-end smoke test through the real CLI entry point (subprocess):
init -> freeze -> record issue -> review lifecycle -> finalize -> export -> contract check.

    uv run python <...>\\proofaudit\\smoke_clean.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE / "tests"))
from common import CANONICAL, CLEAN_TEX  # noqa: E402
from proofaudit.codec import sha256_bytes  # noqa: E402
from proofaudit.reports import verify_contract  # noqa: E402
from proofaudit.store import Workspace  # noqa: E402

CLI = HERE.parent / "proofaudit_cli.py"
tmp = Path(tempfile.mkdtemp(prefix="pa_smoke_")).resolve()
ws = tmp / "clean_paper"
ws.mkdir()
(ws / "paper.tex").write_bytes(CLEAN_TEX.encode("utf-8"))
scratch = tmp / "scratch"
scratch.mkdir()
n = [0]


def run(*args, expect=0):
    p = subprocess.run([sys.executable, str(CLI), *args, "--workspace", str(ws), "--json"], capture_output=True)
    out = p.stdout.decode("utf-8")
    try:
        payload = json.loads(out) if out.strip() else {}
    except ValueError:
        payload = {"_raw": out}
    flag = "ok " if p.returncode == expect else "BAD"
    print("[%s] exit=%d  %s" % (flag, p.returncode, " ".join(args)))
    if p.returncode != expect:
        print(out, p.stderr.decode("utf-8"))
        sys.exit(1)
    return payload


def inbox(name, obj):
    d = ws / "audit" / "inbox"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps(obj), encoding="utf-8")
    return str(d / name)


def calls():
    return json.loads((ws / "audit/state/review_calls.json").read_text(encoding="utf-8"))["calls"]


def review(role, unit):
    """Simulated MCP call: the receipt (with a trace file naming thread and tool_call_id) is what the CLI verifies."""
    r = run("review-begin", "--role", role, "--unit-id", unit)
    cid = r["call_id"]
    c = calls()[cid]
    thread = "thread-smoke-%d" % (n[0] + 100)
    run("review-bind", "--call-id", cid, "--thread-id", thread)                 # bind BEFORE parsing content
    n[0] += 1
    resp = scratch / ("r%d.json" % n[0])
    resp.write_text(json.dumps({"verdict": "ACCEPT", "findings": [], "coverage": {
        "files_read": list(c["input_paths"]), "steps_reviewed": "all listed steps"}}), encoding="utf-8")
    tool_call_id = "tc-smoke-%d" % n[0]
    trace = scratch / ("t%d.txt" % n[0])
    trace.write_text("codex mcp tool_call_id=%s threadId=%s model=gpt-6.3-astra effort=medium prompt_sha256=%s "
                     "response_sha256=%s" % (tool_call_id, thread, c["prompt_sha256"],
                                             sha256_bytes(resp.read_bytes())), encoding="utf-8")
    rcp = scratch / ("rc%d.json" % n[0])
    rcp.write_text(json.dumps({
        "provider": "codex-mcp", "tool_call_id": tool_call_id, "thread_id": thread, "model": "gpt-6.3-astra",
        "reasoning": "medium", "prompt_sha256": c["prompt_sha256"], "response_sha256": sha256_bytes(resp.read_bytes()),
        "provider_trace_sha256": sha256_bytes(trace.read_bytes())}), encoding="utf-8")
    run("review-complete", "--call-id", cid, "--response", str(resp), "--receipt", str(rcp), "--trace", str(trace))
    return cid


def local_check(unit):
    run("record", "--kind", "local-check", "--input", inbox("lc-%s.json" % unit, {
        "unit_id": unit, "verification_status": "VERIFIED", "sketch_class": "FULL_PROOF",
        "steps": [{"step_id": "S1", "claim": "main step", "justification": "stated lemma", "status": "OK"}],
        "dropped_term_ledger": [], "input_ids": []}))


def theory_local_check(unit):
    """Route -> probe bundle -> local check carrying theory_logic (the CLI derives every hash)."""
    rr = run("record", "--kind", "theory-route", "--input", inbox("tr-%s.json" % unit, {
        "unit_id": unit, "activations": [{"pattern_id": "CORE.QUANTIFIER_SCOPE", "activation": "REQUIRED",
                                          "trigger_refs": ["claim:thm:main"]}]}))
    spec = {"probe_id": "quantifier_diff", "version": "1.0.0", "binding_refs": [], "payload": {
        "provided": {"binders": [{"quantifier": "forall", "var": "n", "domain": "N"}], "uniform_over": [],
                     "limit_order": [], "dimension": "fixed", "convergence_mode": "PROB"},
        "needed": {"binders": [{"quantifier": "forall", "var": "n", "domain": "N"}], "uniform_over": [],
                   "limit_order": [], "dimension": "fixed", "convergence_mode": "PROB"}}}
    pr = run("record", "--kind", "theory-probes", "--input", inbox("tp-%s.json" % unit, {"unit_id": unit,
                                                                                         "specs": [spec]}))
    reg = json.loads((ws / ("audit/04_local_checks/%s/theory_route.json" % unit)).read_text(encoding="utf-8"))
    run("record", "--kind", "local-check", "--input", inbox("lc-%s.json" % unit, {
        "unit_id": unit, "verification_status": "VERIFIED", "sketch_class": "FULL_PROOF",
        "steps": [{"step_id": "S1", "claim": "main step", "justification": "stated lemma", "status": "OK"}],
        "dropped_term_ledger": [], "input_ids": [], "theory_logic": {
            "schema_version": "1", "registry_sha256": reg["registry_sha256"], "route_sha256": rr["route_sha256"],
            "probe_bundle_sha256": pr["probe_bundle_sha256"], "pattern_ids": rr["required_pattern_ids"],
            "stages": [{"stage_id": "L20_USEPOINT", "status": "PASS", "blocked_by": [],
                        "precondition_results": [], "probe_ids": ["quantifier_diff"]}]}}))


run("init", "--main", str(ws / "paper.tex"), "--assurance", "draft")
fr = run("freeze")
print("   frozen units:", fr["units"], "freeze", fr["freeze_id"])
res = json.loads((ws / "audit/state/RESULTS.json").read_text(encoding="utf-8"))["results"]
by_label = {r["label"]: u for u, r in res.items()}
for label in ("lem:id", "thm:main"):
    u = by_label[label]
    run("record", "--kind", "statement-gate", "--input", inbox("gate-%s.json" % u, {"unit_id": u,
                                                                                     "canonical": CANONICAL}))
    review("statement-gate", u)
    run("advance", "--unit-id", u, "--to", "CHECKING")
    if label == "lem:id":     # one minor, open issue to exercise severity computation (S3 cosmetic)
        i = run("record", "--kind", "issue", "--input", inbox("iss.json", {
            "unit_id": u, "category": "NOTATION", "axis_a": "COSMETIC",
            "responsibility": "PAPER_EXPOSITION", "state": "CONFIRMED", "summary": "typo in display"}))
        print("   issue", i["issue_id"], "severity computed:", i["severity"])
    (theory_local_check if label == "thm:main" else local_check)(u)
    run("advance", "--unit-id", u, "--to", "CHECKED")
    review("unit-review", u)
    print("   ->", run("finalize-result", "--unit-id", u)["display"])
fa = run("finalize-audit")
print("   audit:", fa["global_verdict"])
adhoc = run("finalize-audit", "--assurance", "submission", expect=1)
print("   ad-hoc draft->submission upgrade via finalize-audit is refused:", "set-assurance" in adhoc.get("error", ""))
ex = run("export", "--format", "proof-audit-v1", "--verify")
print("   export:", ex["verdict"], ex["reason_code"], ex["review_independence"], ex["acceptance_status"])
errs = verify_contract(Workspace(str(ws)), ws / "PROOF_AUDIT.json")
print("   assurance-contract field-by-field check:", "PASS" if not errs else errs)
v = run("validate")
print("   validate ok:", v["ok"], v["warnings"])
run("status")
run("set-assurance", "--to", "submission", "--accept-no-anchor")
sub = run("finalize-audit", expect=1)
print("   after set-assurance the submission gate (no report/fact-check yet) refuses, unmet:",
      len(sub.get("unmet_gates", [])))
print("workspace:", ws)
sys.exit(1 if errs or not v["ok"] else 0)
