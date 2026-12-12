"""Shared test helpers: fixtures and an in-process CLI driver."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from proofaudit import cli  # noqa: E402
from proofaudit.codec import sha256_bytes  # noqa: E402

CLEAN_TEX = r"""\documentclass{article}
\usepackage{amsthm}
\newtheorem{theorem}{Theorem}
\newtheorem{lemma}{Lemma}
\newtheorem{assumption}{Assumption}
\begin{document}
% a commented-out \begin{theorem}\label{thm:ghost} must be ignored
\begin{assumption}\label{as:A}
Let $X_1,\dots,X_n$ be i.i.d.\ with mean $\mu$ and finite variance $\sigma^2$.
\end{assumption}
\begin{lemma}\label{lem:id}
For all real $x$, $(x+1)^2 = x^2+2x+1$.
\end{lemma}
\begin{proof}
Expand the square.
\end{proof}
\begin{theorem}\label{thm:main}
Under Assumption~\ref{as:A}, $\bar X_n \to \mu$ in probability.
\end{theorem}
\begin{proof}
By Lemma~\ref{lem:id} and Chebyshev's inequality.
\end{proof}
\end{document}
"""

ERROR_TEX = CLEAN_TEX.replace(
    r"For all real $x$, $(x+1)^2 = x^2+2x+1$.",
    r"For all real $x$, $x^2 \ge x$.")

CANONICAL = {
    "binders_in_order": [{"name": "x", "quantifier": "forall", "domain": "R", "constraints": []}],
    "hypothesis_ids": [],
    "conclusion": "(x+1)^2 = x^2 + 2x + 1",
    "constants": [],
    "probability_mode": "deterministic",
    "asymptotic_regime": "none",
    "uniformity_scope": "all real x",
}


class WS(unittest.TestCase):
    TEX = CLEAN_TEX
    ASSURANCE = "draft"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pa_test_")).resolve()
        self.ws = self.tmp / "paper"
        self.ws.mkdir()
        self.paper = self.ws / "paper.tex"
        self.paper.write_bytes(self.TEX.encode("utf-8"))
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        os.environ["PROOFAUDIT_LOCK_TIMEOUT"] = "5"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- driver -------------------------------------------------------------
    def run_cli(self, *args, workspace=True):
        argv = list(args)
        if workspace:
            argv += ["--workspace", str(self.ws)]
        argv += ["--json"]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        text = out.getvalue()
        try:
            payload = json.loads(text) if text.strip() else {}
        except ValueError:
            payload = {"_raw": text}
        return code, payload

    def ok(self, *args, **kw):
        code, payload = self.run_cli(*args, **kw)
        self.assertEqual(code, 0, "command %r exit %s: %s" % (args, code, payload))
        return payload

    def upgrade(self, expect=0):
        """draft -> submission through the only legal path (R4 #1)."""
        if expect == 0:
            return self.ok("set-assurance", "--to", "submission", "--accept-no-anchor")
        code, out = self.run_cli("set-assurance", "--to", "submission", "--accept-no-anchor")
        self.assertEqual(code, expect, out)
        return out

    def init(self, **kw):
        extra = ["--assurance", kw.get("assurance", self.ASSURANCE)]
        if extra[1] == "submission" and not kw.get("anchor"):
            extra.append("--accept-no-anchor")      # R2 #10 policy: submission needs --anchor or an explicit waiver
        if kw.get("anchor"):
            extra += ["--anchor", kw["anchor"]]
        return self.ok("init", "--main", str(self.paper), *extra)

    def inbox(self, name, obj):
        d = self.ws / "audit" / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text(json.dumps(obj), encoding="utf-8")
        return str(p)

    def units(self):
        return json.loads((self.ws / "audit/state/RESULTS.json").read_text(encoding="utf-8"))["results"]

    def uid(self, label):
        for u, r in self.units().items():
            if r["label"] == label:
                return u
        raise KeyError(label)

    def state(self, uid):
        return self.units()[uid]["workflow_state"]

    # --- reviewer simulation (the MCP call itself is simulated; receipts are what the CLI verifies) ----
    def calls(self):
        return json.loads((self.ws / "audit/state/review_calls.json").read_text(encoding="utf-8"))["calls"]

    def response_for(self, call_id, verdict="ACCEPT", findings=None, name=None, extra=None, files=None,
                     coverage=None):
        c = self.calls()[call_id]
        self._resp_n = getattr(self, "_resp_n", 0) + 1       # each reply is distinct (re-reviews are not replays)
        body = {"verdict": verdict, "findings": findings or [],
                "coverage": coverage if coverage is not None else {
                    "files_read": list(c["input_paths"]) if files is None else files,
                    "steps_reviewed": "all steps (reply %d)" % self._resp_n}}
        if c.get("kind") == "reply":
            body["resolution_of_finding"] = {"finding_id": c["finding_ref"], "resolution": "STILL_HOLDS",
                                             "explanation": "re-read the files; the step still fails"}
        body.update(extra or {})
        pth = self.scratch / (name or "resp_%s.json" % call_id)
        pth.write_text(json.dumps(body), encoding="utf-8")
        return str(pth)

    def receipt_for(self, call_id, response_path, thread, declared=False, **override):
        """Return (receipt_path, trace_path or None). declared=True omits the provider trace."""
        c = self.calls()[call_id]
        self._tc = getattr(self, "_tc", 0) + 1
        tool_call_id = "tc-%d-%s" % (self._tc, call_id)
        raw = Path(response_path).read_bytes()
        rec = {"provider": "codex-mcp", "tool_call_id": tool_call_id, "thread_id": thread,
               "model": "gpt-6.3-astra", "reasoning": "medium", "prompt_sha256": c["prompt_sha256"],
               "response_sha256": sha256_bytes(raw)}
        trace = None
        if not declared:
            tp = self.scratch / ("trace_%s.txt" % call_id)
            tp.write_text("mcp codex tool_call_id=%s threadId=%s model=gpt-6.3-astra effort=medium prompt_sha256=%s "
                          "response_sha256=%s" % (tool_call_id, thread, c["prompt_sha256"], sha256_bytes(raw)),
                          encoding="utf-8")
            rec["provider_trace_sha256"] = sha256_bytes(tp.read_bytes())
            trace = str(tp)
        rec.update(override)
        rec = {k: v for k, v in rec.items() if v is not None}
        rp = self.scratch / ("receipt_%s.json" % call_id)
        rp.write_text(json.dumps(rec), encoding="utf-8")
        return str(rp), trace

    def complete(self, call_id, thread, verdict="ACCEPT", findings=None, declared=False, extra=None,
                 receipt_override=None, expect=0):
        resp = self.response_for(call_id, verdict, findings, extra=extra)
        rcp, trace = self.receipt_for(call_id, resp, thread, declared, **(receipt_override or {}))
        args = ["review-complete", "--call-id", call_id, "--response", resp, "--receipt", rcp]
        if trace:
            args += ["--trace", trace]
        if expect == 0:
            return self.ok(*args)
        code, out = self.run_cli(*args)
        self.assertEqual(code, expect, out)
        return out

    def review(self, role, unit, verdict="ACCEPT", thread=None, findings=None, declared=False, extra_args=(),
               extra=None):
        self._n = getattr(self, "_n", 0) + 1
        r = self.ok("review-begin", "--role", role, *(["--unit-id", unit] if unit else []), *extra_args)
        cid = r["call_id"]
        th = thread or "thread-%d" % self._n
        self.ok("review-bind", "--call-id", cid, "--thread-id", th)
        self.complete(cid, th, verdict, findings, declared, extra=extra)
        return cid

    def finding(self, desc="gap in step 2", axis_a="UNCLEAR"):
        return {"location": "proof, step 2", "category": "UNCLEAR_STEP", "description": desc, "axis_a": axis_a}

    def local_check(self, unit, status="VERIFIED", expect=0, **over):
        inputs = json.loads((self.ws / "audit/02_ledgers/inputs.json").read_text(encoding="utf-8"))["inputs"] \
            if (self.ws / "audit/02_ledgers/inputs.json").exists() else []
        sub = {"unit_id": unit, "verification_status": status, "sketch_class": "FULL_PROOF",
               "steps": [{"step_id": "S1", "claim": "expand the square", "justification": "algebra",
                          "status": "OK" if status == "VERIFIED" else "CONDITIONAL"}],
               "dropped_term_ledger": [], "input_ids": [i["input_id"] for i in inputs
                                                        if i["consumer_unit_id"] == unit]}
        sub.update(over)
        self._lc = getattr(self, "_lc", 0) + 1
        path = self.inbox("lc-%s-%d.json" % (unit, self._lc), sub)
        if expect == 0:
            return self.ok("record", "--kind", "local-check", "--input", path)
        code, out = self.run_cli("record", "--kind", "local-check", "--input", path)
        self.assertEqual(code, expect, out)
        return out

    def fail(self, *args, expect=1):
        code, out = self.run_cli(*args)
        self.assertEqual(code, expect, "command %r should exit %s, got %s: %s" % (args, expect, code, out))
        return out

    def statement(self, unit):
        return json.loads((self.ws / "audit/01_index/statements" / (unit + ".json")).read_text(encoding="utf-8"))

    def evidence_review(self, unit, eid, accept=True, declared=False):
        ec = {"evidence_id": eid, "witness_satisfies_hypotheses": accept,
              "failing_step_location": "step 2", "statement_sha256": self.statement(unit)["verbatim_sha256"]}
        return self.review("evidence-review", unit, "ACCEPT" if accept else "REJECT",
                           findings=None if accept else [self.finding("witness invalid")], declared=declared,
                           extra_args=["--evidence-id", eid], extra={"evidence_check": ec})

    def new_input(self, unit, statement="Bernstein inequality", status="NOT_CHECKED", **over):
        sub = {"consumer_unit_id": unit, "used_at_step": "S1", "statement": statement, "load_bearing": True,
               "provenance": "STANDARD_NAMED_FACT", "verification_status": status}
        sub.update(over)
        self._ni = getattr(self, "_ni", 0) + 1
        return self.ok("record", "--kind", "input", "--input", self.inbox("in%d.json" % self._ni, sub))["input_id"]

    def input_review(self, unit, input_id, level="EXACT_STATEMENT", accept=True, declared=False, **over):
        """input-review lifecycle; returns the call id (the receipt is attached by `input-check`)."""
        from proofaudit.codec import sha256_text
        inputs = json.loads((self.ws / "audit/02_ledgers/inputs.json").read_text(encoding="utf-8"))["inputs"]
        stmt = next(i["statement"] for i in inputs if i["input_id"] == input_id)
        ic = {"input_id": input_id, "statement_sha256": sha256_text(stmt), "source_locator": "Bernstein 1927, Thm 2",
              "check_level": level, "status": "VALIDATED" if accept else "NOT_VALIDATED"}
        ic.update(over)
        return self.review("input-review", unit, "ACCEPT" if accept else "REJECT",
                           findings=None if accept else [self.finding("input differs from source")],
                           declared=declared, extra_args=["--input-id", input_id], extra={"input_check": ic})

    def validated_evidence(self, unit, iid, approve=False):
        """exact script run + independent evidence-review receipt + evidence-validate. approve=True passes the
        human script approval (needed for set-assurance --to submission)."""
        self._ev = getattr(self, "_ev", 0) + 1
        script = self.scratch / ("cex_ok_%d.py" % self._ev)
        script.write_text("from fractions import Fraction as F\nx=F(1,2)\nassert x*x < x\nprint('ok')\n")
        extra = ["--approved-script-sha256", sha256_bytes(script.read_bytes())] if approve else []
        run = self.ok("evidence-run", "--issue-id", iid, "--script", str(script), "--numeric-mode",
                      "RATIONAL_EXACT", "--claim", "x=1/2 violates x^2>=x", *extra)
        cid = self.evidence_review(unit, run["evidence_id"])
        self.ok("evidence-validate", "--evidence-id", run["evidence_id"], "--review-call", cid)
        return run["evidence_id"]

    def confirm(self, issue_id, **extra):
        return self.ok("record", "--kind", "issue-state", "--input",
                       self.inbox("confirm-%s.json" % issue_id, dict({"issue_id": issue_id, "state": "CONFIRMED"},
                                                                     **extra)))

    def drive(self, unit, verdict="ACCEPT", finalize=True, declared=False, findings=None):
        """Full lifecycle for one unit up to (and including) finalize-result."""
        cap = self.inbox("gate-%s.json" % unit, {"unit_id": unit, "canonical": CANONICAL})
        self.ok("record", "--kind", "statement-gate", "--input", cap)
        self.review("statement-gate", unit, declared=declared)
        self.ok("advance", "--unit-id", unit, "--to", "CHECKING")
        self.local_check(unit)
        self.ok("advance", "--unit-id", unit, "--to", "CHECKED")
        cid = self.review("unit-review", unit, verdict, declared=declared,
                          findings=findings if findings is not None else (
                              [self.finding()] if verdict != "ACCEPT" else None))
        if finalize:
            return self.ok("finalize-result", "--unit-id", unit)
        return cid


def issue_sub(unit, a="INVALID", b=None, state="CANDIDATE", **kw):
    """axis_b is derived by the CLI; pass b only to test that a disagreeing value is rejected."""
    d = {"unit_id": unit, "category": "QUANTIFIER_ORDER", "axis_a": a,
         "responsibility": "PAPER_ARGUMENT", "state": state, "summary": "x^2 >= x fails at x = 1/2"}
    if b is not None:
        d["axis_b"] = b
    d.update(kw)
    return d
