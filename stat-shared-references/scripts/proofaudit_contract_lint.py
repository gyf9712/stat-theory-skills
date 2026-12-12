"""
proofaudit_contract_lint.py - check the proof skills and protocol files against the machine contract.

The machine contract is:
    * the proofaudit CLI parser (imported READ-ONLY from proofaudit.cli: subcommands, flags, choices),
    * stat-shared-references/enums.json            (roles, states, enums),
    * stat-shared-references/artifact-paths.json   (logical artifact keys, dirs created by init).

Files scanned by default (relative to the skills root):
    proofcheck/SKILL.md  proof-checker/SKILL.md  proof-repair/SKILL.md  proof-writer/SKILL.md
    <each of those four>/references/*.md   (same rules as SKILL.md)
    stat-shared-references/proof-audit-protocol.md   proof-review-protocol.md
    stat-shared-references/proof-strategy.md         proof-audit-schema.md

Rules (id -> severity)
    unknown_subcommand        FAIL  a documented invocation names a subcommand that is neither in the CLI nor a
                                    known planned/unimplemented one
    unknown_flag              FAIL  a documented flag is not accepted by that subcommand
    missing_required_flag     FAIL  a runnable (fenced) example omits an option the parser marks required
    planned_subcommand        WARN  documented subcommand/flag is not in the CLI `--help` yet but is on the
                                    round-2 planned list (INFO inside a paragraph that says "not yet implemented")
    unimplemented_runnable    FAIL  a runnable example of a command that is specified but not implemented
                                    (repair-record, patch-check, patch-apply, snapshot-restore, quote-record,
                                    `/proof-repair ... --apply`)
    engine_flag               FAIL  `--engine` mentioned other than as "not yet implemented"
    enum_value                FAIL  a flag value (--role, --to, --assurance, --kind of snapshot, ...) is not in enums.json
    retired_token             FAIL  a retired role/state/enum token (call states CREATED, WAITING_QUOTA, ...)
    retired_artifact_key      FAIL  a logical artifact name that is not a key of artifact-paths.json
    wrong_json_location       FAIL  enums.json / artifact-paths.json claimed to live in scripts/
    init_claim                FAIL  text claims `init` creates directories that dirs_created_by_init does not list,
                                    or a stale list of them
    forbidden_reviewer_config FAIL  proof reviewer configured with ultra / high / medium (or a gpt-5.5 fallback)
    bare_python               FAIL  a `python ...` command without `uv run`
    authority_claim           WARN  frontmatter allows unrestricted Bash/Write/Edit while the body claims the CLI is
                                    the only writer / authority files cannot be written, without an "agreed entry
                                    point, not OS-enforced" qualifier
    skill_size                WARN > 200 / FAIL > 250 lines in the SKILL.md of a proof skill (proofcheck, proof-checker,
                                    proof-repair, proof-writer); detail belongs in <skill>/references/*.md
    hard_rules_present        FAIL  a proof SKILL.md lacks `## Hard rules (never skip)`, `## Run order` or `## Read on demand`
    reference_pointer_missing FAIL  `references/X.md` named in a proof SKILL.md or its MOVED.md does not exist
    reference_unreferenced    FAIL  a file in <skill>/references/ is named neither in SKILL.md nor in MOVED.md
    schema_tables_stale       FAIL  GENERATED blocks of proof-audit-schema.md differ from the JSON (run gen_schema_tables.py)
    phase_reference_coverage  FAIL  a numbered step of `## Run order` in a proof SKILL.md has no machine-recognizable
                                    `must-read: references/X.md` pointer, or the pointed file does not exist
    export_example_keys       FAIL  the PROOF_AUDIT.json example documented in proof-checker/references/
                                    submission-artifact.md has a different key set (top level, details, results[],
                                    issues[]) than the dict literal built by proofaudit/reports.py export_proof_audit()
    mvp_repair_branch         FAIL  proof-repair's Run order lacks the explicit MVP (proposal-only) branch, contains a
                                    runnable writer / audit/07_repairs write step, or claims resume returns a repair step

A paragraph that says a thing is retired / obsolete / not yet implemented / planned / "do not use" is exempt
from the retired_* rules (it is explaining the retirement).

Exit codes: 0 no FAIL (WARN allowed), 1 at least one FAIL, 2 runtime error.

Usage
-----
    uv run python proofaudit_contract_lint.py [--skills-root DIR] [--json] [--strict] [--files F ...]
      --strict   WARN also makes the exit code 1
      --only S ...  restrict the scan to the named proof skills (SKILL.md + references/*.md), e.g. --only proofcheck proof-writer
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent
SKILLS = SHARED.parent

DEFAULT_FILES = [
    "proofcheck/SKILL.md", "proof-checker/SKILL.md", "proof-repair/SKILL.md", "proof-writer/SKILL.md",
    "stat-shared-references/proof-audit-protocol.md", "stat-shared-references/proof-review-protocol.md",
    "stat-shared-references/proof-strategy.md", "stat-shared-references/proof-audit-schema.md",
]

PROOF_SKILLS = ["proofcheck", "proof-checker", "proof-repair", "proof-writer"]
SIZE_WARN, SIZE_FAIL = 200, 250
REQUIRED_HEADINGS = ["## Hard rules (never skip)", "## Run order", "## Read on demand"]
REF_PTR_RE = re.compile(r"(?<![\w-])references[\\/]([A-Za-z0-9_.\-]+\.md)")

# Commands specified in the contract but not (yet) in the CLI. WARN if documented as if they exist.
PLANNED_SUBCOMMANDS = {"repair-close"}
# Specified, not implemented, high risk: no runnable example may exist anywhere.
UNIMPLEMENTED_SUBCOMMANDS = {"repair-record", "patch-check", "patch-apply", "snapshot-restore", "quote-record"}
# (subcommand, flag) pairs and (subcommand, flag, value) triples planned for round 2.
# every round-2 flag and record kind is implemented now; the mechanism stays for the next planned addition
PLANNED_FLAGS: set = set()
PLANNED_RECORD_KINDS: set = set()
PLACEHOLDERS = {"CODE", "ABS", "ID", "RV", "I", "STATE", "ROLE", "KIND", "N", "PATH", "VALUE"}
GLOBAL_FLAGS = {"--workspace", "--json", "--help", "-h", "--version"}

BUILTIN_ERROR_CODES = ["QUOTA_WAIT", "ORPHANED_PENDING", "MALFORMED_RESPONSE", "REVIEW_UNAVAILABLE",
                       "NOT_RUN", "CONFIG_MISMATCH"]

# token -> where it used to be used. Flagged unless the token is a value in enums.json today.
RETIRED_TOKENS = {
    "CREATED": "call state", "THREAD_BOUND": "call state", "PARSED": "call state", "ACCEPTED": "call state "
    "(acceptance is the field review_acceptance: accepted|provisional|rejected|pending)",
    "REJECTED": "call state", "NEEDS_REVISION": "call state", "WAITING_QUOTA": "call state (now error_code QUOTA_WAIT)",
    "DISPROVED": "issue state", "RETRACTED_CHECKER_MISREAD": "issue state (now disposition CHECKER_MISREAD)",
    "PAPER_ASSUMPTION": "responsibility", "TOOLING": "responsibility", "UNRESOLVED": "responsibility",
}
# retired logical artifact name -> the real key of artifact-paths.json
RETIRED_KEYS = {
    "results_state": "results", "events_log": "events", "run_state": "run", "assumption_ledger": "assumptions",
    "constants_ledger": "constants", "notation_ledger": "notation", "final_report_candidate": "report_candidate",
    "repair_file": "repair", "proof_audit_json": "paper_audit_export", "issue_log": "issue_log_md",
    "codex_stress_test": "repair (stress-test table inside the per-issue record)",
    "dependency_graph": "graph (view: dependency_graph_md)", "hidden_assumptions": "issues", "counterexamples": "evidence",
    "assumption_loadbearing": "codex_discussion",
}

EXEMPT_RE = re.compile(r"retired|obsolete|deprecated|do not use|must not be used|not (?:legal|exist|a valid)|"
                       r"no longer|historic|older prose|does not exist|do not exist|not yet implemented|"
                       r"unimplemented|not implemented|not available|spelled differently|legacy spellings?",
                       re.I)
UNIMPL_PAR_RE = re.compile(r"not (?:yet )?implemented|unimplemented|planned|not available|fails? fast|round 2|"
                           r"being added|may not be implemented", re.I)
NEGATION_RE = re.compile(r"\b(?:no|not|never|nor|without|below|lower|forbid\w*|retired|obsolete|bare|stub|"
                         r"cannot|must not|do not|don't|overrid\w*)\b", re.I)


@dataclass
class Finding:
    severity: str
    rule: str
    file: str
    line: int
    message: str
    text: str = ""


@dataclass
class Doc:
    path: Path
    name: str
    lines: list
    fence: list            # bool per line: inside a fenced code block
    par: list              # paragraph id per line
    fm_end: int            # index of first body line (0 when no frontmatter)
    allowed_tools: str = ""
    allowed_tools_line: int = 0


def load_doc(path: Path, name: Optional[str] = None) -> Doc:
    text = path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    lines = text.split("\n")
    fm_end = 0
    tools, tools_line = "", 0
    if lines and lines[0].strip() == "---":
        for i in range(1, min(len(lines), 80)):
            if lines[i].strip() == "---":
                fm_end = i + 1
                break
        for i in range(1, fm_end):
            m = re.match(r"allowed-tools\s*:\s*(.*)$", lines[i])
            if m:
                tools, tools_line = m.group(1).strip(), i + 1
    fence, par = [], []
    in_fence, pid = False, 0
    for ln in lines:
        s = ln.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            pid += 1
            fence.append(True)
            par.append(pid)
            continue
        fence.append(in_fence)
        if not s and not in_fence:
            pid += 1
        par.append(pid)
    return Doc(path, name or path.name, lines, fence, par, fm_end, tools, tools_line)


def par_text(doc: Doc, idx: int) -> str:
    pid = doc.par[idx]
    return "\n".join(doc.lines[j] for j in range(len(doc.lines)) if doc.par[j] == pid)


def window(doc: Doc, idx: int, k: int = 1) -> str:
    return "\n".join(doc.lines[max(0, idx - k): idx + k + 1])


# ---------------------------------------------------------------------------
# Contract loading
# ---------------------------------------------------------------------------

@dataclass
class CliInfo:
    subcommands: dict = field(default_factory=dict)   # name -> {"flags", "choices", "required", "defaults"}


def load_cli_info(scripts_dir: Path = HERE) -> CliInfo:
    """Import proofaudit.cli (read-only: no bytecode written) and enumerate subcommands/flags/choices."""
    sys.dont_write_bytecode = True
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import argparse as _ap
    from proofaudit import cli  # noqa: WPS433
    parser = cli.build_parser()
    info = CliInfo()
    for action in parser._actions:
        if isinstance(action, _ap._SubParsersAction):
            for name, sp in action.choices.items():
                flags, choices, required, defaults = set(), {}, set(), {}
                for a in sp._actions:
                    if a.option_strings and a.default not in (None, False, "", _ap.SUPPRESS) \
                            and not isinstance(a, _ap._HelpAction):
                        defaults[max(a.option_strings, key=len)] = a.default
                    if a.option_strings and getattr(a, "required", False):
                        required.add(max(a.option_strings, key=len))
                    for o in a.option_strings:
                        flags.add(o)
                        ch = set(a.choices) if a.choices else set()
                        h = (a.help or "")
                        m = re.search(r"((?:[\w-]+ \| )+[\w-]+)", h)
                        if m:
                            ch |= {t.strip() for t in m.group(1).split("|")}
                        if ch:
                            choices[o] = ch
                info.subcommands[name] = {"flags": flags, "choices": choices, "required": required,
                                          "defaults": defaults}
    return info


def flatten_enum_values(enums: dict) -> set:
    out = set()

    def walk(v):
        if isinstance(v, str):
            out.add(v)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            for k, x in v.items():
                out.add(k)
                walk(x)
    for k, v in enums.items():
        if not k.startswith("_") and k not in ("review_objectives", "prompt_forbidden_phrases"):
            walk(v)
    return out


# ---------------------------------------------------------------------------
# Rule helpers
# ---------------------------------------------------------------------------

_SPAN_RE = re.compile(r"`([^`\n]+)`")
_INV1 = re.compile(r'proofaudit_cli\.py["`]?\s+([A-Za-z<][\w<>-]*)')
_INV2 = re.compile(r"(?<![\w/\\.<-])proofaudit\s+([A-Za-z][\w-]*)")
_FLAG_RE = re.compile(r"(?<![\w-])(--?[A-Za-z][\w-]*)(?:[ =]+([^\s`\"'|]+(?:\|[^\s`\"'|]+)*))?")


def _flags_in(segment: str) -> list:
    out = []
    for m in _FLAG_RE.finditer(segment):
        flag, val = m.group(1), m.group(2)
        if val and (val.startswith("-") or val.startswith("<") or val.startswith("$") or val.startswith("\\")):
            val = None
        out.append((flag, val))
    return out


def _logical_line(doc: Doc, i: int) -> str:
    """Line i plus continuation lines (PowerShell backtick / caret / backslash) inside a fence."""
    s = doc.lines[i]
    j = i
    if s.lstrip().startswith("```"):
        return s
    while doc.fence[i] and re.search(r"[`^\\]\s*$", doc.lines[j]) and not doc.lines[j].lstrip().startswith("```") \
            and j + 1 < len(doc.lines) and j - i < 6:
        j += 1
        s += " " + doc.lines[j].strip()
    return s


def extract_invocations(doc: Doc):
    """Yield (line_index, subcommand, segment_text) for each documented CLI invocation."""
    for i, raw in enumerate(doc.lines):
        if i < doc.fm_end or raw.lstrip().startswith("```"):
            continue
        line = _logical_line(doc, i) if doc.fence[i] else raw
        spans = [(m.start(), m.end()) for m in _SPAN_RE.finditer(raw)]

        def in_span(pos):
            return any(a <= pos < b for a, b in spans)

        seen = set()
        for m in _INV1.finditer(line):
            seen.add(m.start(1))
            yield i, m.group(1), line[m.end(1):]
        for m in _INV2.finditer(raw if not doc.fence[i] else line):
            if m.start(1) in seen:
                continue
            ok = in_span(m.start()) if not doc.fence[i] else (line[:m.start()].strip() in ("", "$", ">", "PS>"))
            if ok:
                seg = line[m.end(1):]
                if not doc.fence[i]:
                    end = next((b for a, b in spans if a <= m.start() < b), len(raw))
                    seg = raw[m.end(1):end]
                yield i, m.group(1), seg
        if not doc.fence[i]:
            for a, b in spans:
                words = raw[a + 1:b - 1].split()
                if len(words) >= 2 and words[0] in (PLANNED_SUBCOMMANDS | UNIMPLEMENTED_SUBCOMMANDS | _CLI_NAMES) \
                        and any(w.startswith("--") for w in words[1:]) and words[0] not in seen:
                    yield i, words[0], " ".join(words[1:])


_CLI_NAMES: set = set()


# ---------------------------------------------------------------------------
# The lint
# ---------------------------------------------------------------------------

def lint_docs(docs: list, cli: CliInfo, enums: dict, paths: dict) -> list:
    global _CLI_NAMES
    _CLI_NAMES = set(cli.subcommands)
    out: list = []
    enum_values = flatten_enum_values(enums)
    error_codes = set(enums.get("review_error_codes") or enums.get("review_error_code") or BUILTIN_ERROR_CODES)
    artifact_keys = set((paths.get("paths") or {}).keys())
    init_keys = list(paths.get("dirs_created_by_init") or [])
    path_map = paths.get("paths") or {}

    def add(sev, rule, doc, i, msg):
        out.append(Finding(sev, rule, doc.name, i + 1, msg, doc.lines[i].strip()[:240]))

    role_ok = set(enums.get("review_role", []))
    state_ok = set(enums.get("workflow_state", []))
    assur_ok = set(enums.get("assurance", []))
    supp_ok = set(enums.get("supplement_mode", []))
    numeric_ok = set(enums.get("numeric_mode", []))
    snap_ok = set(enums.get("snapshot_kind", []))

    for doc in docs:
        # --- invocations: subcommands, flags, enum values ---
        for i, sub, seg in extract_invocations(doc):
            exempt_par = bool(UNIMPL_PAR_RE.search(par_text(doc, i)))
            if sub.startswith("<"):
                continue
            if sub in UNIMPLEMENTED_SUBCOMMANDS:
                runnable = doc.fence[i] and "proofaudit_cli.py" in _logical_line(doc, i)
                if runnable:
                    add("FAIL", "unimplemented_runnable", doc, i,
                        f"runnable example of `{sub}`, which is specified but not implemented in the CLI")
                else:
                    add("INFO" if exempt_par else "WARN", "planned_subcommand", doc, i,
                        f"`{sub}` is not in the CLI `--help` (specified, not implemented)")
                continue
            if sub in PLANNED_SUBCOMMANDS and sub not in cli.subcommands:
                add("INFO" if exempt_par else "WARN", "planned_subcommand", doc, i,
                    f"`{sub}` is not in the CLI `--help` yet (round-2 planned); confirm after the CLI lands")
                continue
            if sub not in cli.subcommands:
                close = difflib.get_close_matches(sub, list(cli.subcommands), n=1, cutoff=0.7)
                hint = f" (did you mean `{close[0]}`?)" if close else ""
                add("FAIL", "unknown_subcommand", doc, i, f"unknown proofaudit subcommand `{sub}`{hint}")
                continue
            spec = cli.subcommands[sub]
            if doc.fence[i] and "proofaudit_cli.py" in _logical_line(doc, i):
                given = {f for f, _v in _flags_in(seg)}
                missing = sorted(r for r in spec.get("required", ()) if r not in given and r != "--workspace")
                if missing:
                    add("FAIL", "missing_required_flag", doc, i,
                        f"`{sub}` example lacks required option(s): {', '.join(missing)}")
            for flag, val in _flags_in(seg):
                if flag in GLOBAL_FLAGS:
                    continue
                if flag == "--engine":
                    continue          # handled by engine_flag
                if flag not in spec["flags"]:
                    if (sub, flag) in PLANNED_FLAGS or (sub, f"{flag}={val}") in PLANNED_FLAGS:
                        add("INFO" if exempt_par else "WARN", "planned_subcommand", doc, i,
                            f"`{sub} {flag}` is not in the CLI `--help` yet (round-2 planned)")
                    else:
                        add("FAIL", "unknown_flag", doc, i, f"`{sub}` has no option `{flag}`")
                    continue
                if val:
                    vals = val.split("|")
                    _check_value(add, doc, i, sub, flag, vals, spec, role_ok, state_ok, assur_ok, supp_ok,
                                 numeric_ok, snap_ok, error_codes)

        # --- line-level rules ---
        in_fm = True
        for i, raw in enumerate(doc.lines):
            body = i >= doc.fm_end
            ptxt = par_text(doc, i)
            exempt = bool(EXEMPT_RE.search(ptxt))
            line = raw

            if "--engine" in line and not re.search(r"not (?:yet )?implemented", window(doc, i, 1), re.I):
                add("FAIL", "engine_flag", doc, i, "`--engine` may only be mentioned as 'not yet implemented in the CLI'")

            if body and doc.fence[i] and re.search(r"/proof-repair\b[^\n]*--apply", line):
                add("FAIL", "unimplemented_runnable", doc, i, "runnable `/proof-repair ... --apply` example (must fail fast)")

            if re.search(r"scripts[\\/]+(?:enums|artifact-paths)\.json", line):
                add("FAIL", "wrong_json_location", doc, i,
                    "enums.json / artifact-paths.json live in stat-shared-references\\, not in scripts\\")

            # retired tokens
            if not exempt:
                for tok, what in RETIRED_TOKENS.items():
                    if tok in enum_values or tok in error_codes:
                        continue
                    if re.search(r"(?<![A-Z0-9_])" + re.escape(tok) + r"(?![A-Z0-9_])", line):
                        add("FAIL", "retired_token", doc, i, f"`{tok}` is a retired {what}; not in enums.json")
                for key, real in RETIRED_KEYS.items():
                    if key in artifact_keys:
                        continue
                    if re.search(r"`" + re.escape(key) + r"`", line):
                        add("FAIL", "retired_artifact_key", doc, i,
                            f"`{key}` is not a key of artifact-paths.json; use `{real}`")
                for m in re.finditer(r"logical (?:name|key)s?\s*[:(]?\s*((?:`[a-z_0-9]+`(?:\s*,\s*(?:and\s+)?)?)+)", line):
                    for tk in re.findall(r"`([a-z_0-9]+)`", m.group(1)):
                        if tk not in artifact_keys:
                            add("FAIL", "retired_artifact_key", doc, i, f"`{tk}` named as a logical artifact is not a key "
                                "of artifact-paths.json")

            # reviewer configs
            if body and not NEGATION_RE.search(line):
                pinned = (enums.get("review_fixed") or {}).get("reasoning", "medium")
                others = "|".join(v for v in ("ultra", "xhigh", "high", "medium", "low", "max") if v != pinned)
                if re.search(r"(?:reasoning(?:_effort)?|effort)[\"'`]?\s*[:=]?\s*[\"'`]?(?:%s)\b" % others, line, re.I) \
                        or re.search(r"--reasoning[ =]+(?:%s)\b" % others, line):
                    add("FAIL", "forbidden_reviewer_config", doc, i,
                        "proof reviews use the pinned effort %r only (enums.json review_fixed)" % pinned)
            if body and re.search(r"gpt-5\.5\b", line) and not NEGATION_RE.search(window(doc, i, 1)):
                add("FAIL", "forbidden_reviewer_config", doc, i, "no gpt-5.5 fallback in the proof pipeline")

            # bare python
            if body:
                for m in re.finditer(r"(?<![\w.\\/-])(python3?|py)\s+(?=[-\"'<./\\]|[A-Za-z]:\\|\S+\.py\b)", line):
                    before = line[max(0, m.start() - 8):m.start()]
                    if before.rstrip().endswith("uv run") or before.endswith("uv run "):
                        continue
                    if NEGATION_RE.search(line):
                        continue
                    add("FAIL", "bare_python", doc, i, "bare `python` command; use `uv run python` with an absolute script path")

        # --- init claim ---
        init_dir_names = {path_map.get(k, k).split("/")[-1] for k in init_keys} | set(init_keys)
        for i, raw in enumerate(doc.lines):
            m = re.search(r"`?\binit`?\s+creates\b", raw)
            if m and i >= doc.fm_end:
                sent = " ".join(doc.lines[i:i + 4])
                sent = sent[sent.index(m.group(0)):]
                sent = re.split(r"(?<=[a-z\)`])\.\s", sent, maxsplit=1)[0]
                if re.search(r"\bonly\b|on demand|\bnot\b", sent):
                    pass
                elif re.search(r"whole|entire|full|08_post_repair|0[1-8]_", sent):
                    add("FAIL", "init_claim", doc, i,
                        "init creates only the dirs in dirs_created_by_init: " + ", ".join(init_keys))
            m2 = re.search(r"dirs_created_by_init`?\s*\(([^)]*)\)", " ".join(doc.lines[i:i + 3]))
            if m2 and raw.find("dirs_created_by_init") >= 0:
                listed = set(re.findall(r"`([a-z_0-9]+)`", m2.group(1)))
                if listed != set(init_keys):
                    add("FAIL", "init_claim", doc, i,
                        f"stale list of init directories {sorted(listed)}; artifact-paths.json says {sorted(init_keys)}")

        # --- authority claim vs frontmatter ---
        if doc.allowed_tools and doc.name.upper().startswith(("SKILL",)) or doc.allowed_tools:
            tools = [t.strip() for t in re.split(r",\s*(?![^()]*\))", doc.allowed_tools)]
            broad = [t for t in tools if t in ("Write", "Edit", "Bash", "Bash(*)", "NotebookEdit")]
            if broad:
                claim = re.compile(r"written only (?:by|through)|only (?:by|through) the (?:`?proofaudit`? )?CLI|"
                                   r"cannot be bypass|has no Write/Edit|no Write/Edit tool|CLI is the only writer|"
                                   r"sole writer|never (?:write|edit)s? (?:the )?paper", re.I)
                hedge = re.compile(r"agreed|not (?:an )?OS-enforced|by agreement|not enforced", re.I)
                for i in range(doc.fm_end, len(doc.lines)):
                    ln = doc.lines[i]
                    if claim.search(ln) and not hedge.search(window(doc, i, 4)) and not NEGATION_RE.search(
                            re.sub(r"has no Write/Edit|no Write/Edit tool", "", ln)):
                        out.append(Finding(
                            "WARN", "authority_claim", doc.name, i + 1,
                            f"frontmatter line {doc.allowed_tools_line} allows {', '.join(broad)} yet the body claims "
                            "the CLI is the only writer; qualify as 'agreed single entry point, not OS-enforced'",
                            ln.strip()[:240]))
    semantic_checks(docs, cli, enums, lambda sev, rule, d, i, msg: add_to_out(out, sev, rule, d, i, msg))
    return out


def add_to_out(out, sev, rule, doc, i, msg):
    out.append(Finding(sev, rule, doc.name, i + 1, msg, doc.lines[i].strip()[:240] if i < len(doc.lines) else ""))


# ---------------------------------------------------------------------------
# Semantic checks (round-2 acceptance #13): documented defaults, complete value sets, trust-model wording
# ---------------------------------------------------------------------------

FORBIDDEN_CLAIM_RE = re.compile(
    r"tamper[- ]?proof|tamper[- ]?resistan\w+|cannot be (?:bypassed|forged|tampered)|can(?:'|no)t be bypassed|"
    r"unbypassable|unforgeable|forgery[- ]?(?:proof|resistan\w+)|impossible to (?:forge|bypass)", re.I)
CLAIM_EXEMPT_RE = re.compile(r"\b(?:not|never|no|nor|without|neither|do not|does not|must not|nothing|until|"
                             r"needs?|would|only if|forbid\w*)\b|retired|obsolete|claim(?:s|ed)?\b", re.I)
TRACE_LEFTOVER_RE = re.compile(r"(?<![A-Za-z_])TRACE_BOUND\b")
RENAME_OK_RE = re.compile(r"formerly|renamed|used to be|was called|old name|previously", re.I)
TRANSCRIPT_RE = re.compile(r"tool-input transcript|transcript is available|cannot expose the real MCP|"
                           r"platform cannot expose", re.I)
ERROR_NO_CODE_RE = re.compile(r"`?ERROR`?\s*\((?:no code|without a? (?:typed )?code)|ERROR`?\s+with no (?:typed )?code|"
                              r"ERROR`?\s*\(no code, or", re.I)
SENT_SPLIT_RE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z`*(])|\n\s*\n")
GEN_BEGIN_RE = re.compile(r"<!--\s*BEGIN GENERATED:")
GEN_END_RE = re.compile(r"<!--\s*END GENERATED:")
ROLE_LIST_EXEMPT_RE = re.compile(r"state-changing|review_unit_roles|unit roles|mandatory|subset|e\.g\.|for example|"
                                 r"such as|for instance|only (?:for|with|these)|except|dedicated roles|"
                                 r"review_state_changing_roles|are not roles|not a role|retired", re.I)
CAT_ROW_RE = re.compile(r"^\|\s*\*{0,2}`?([A-Z][A-Z0-9_]{3,})`?\*{0,2}\s*\|")
CAT_FIELD_RE = re.compile(r"\"category\"\s*:\s*\"([^\"]*)\"")
DEFAULT_ASSURANCE_RES = [
    re.compile(r"assurance[^.\n]{0,60}?\bdefault(?:s|ed)?\b[^.\n]{0,15}?\b(draft|submission)\b", re.I),
    re.compile(r"\bdefault(?:s)?\b[^.\n]{0,25}?\b(draft|submission)\b[^.\n]{0,30}?assurance", re.I),
    re.compile(r"\bdefault\s+assurance\b[^.\n]{0,15}?\b(draft|submission)\b", re.I),
    re.compile(r"assurance\b[^.\n]{0,40}\(\s*default[: ]+`?(draft|submission)`?\s*\)", re.I),
    re.compile(r"`?(draft|submission)`?\b[^.\n]{0,30}\bis the default\b", re.I),
]
FLAG_DEFAULT_RE = re.compile(r"`(--[a-z][a-z-]*)`[^.\n`]{0,80}?\bdefault(?:s)?(?: to| is|:|=)?\s*`?([\w./-]+)`?", re.I)
ANCHOR_DEFAULT_RE = re.compile(r"anchor[^.\n]{0,50}\b(?:on|enabled|required|mandatory|automatic(?:ally)?)\s+by default|"
                               r"by default[^.\n]{0,40}\banchor(?:ed)?\b[^.\n]{0,20}\b(?:is|are)\s+(?:required|on)", re.I)


def _generated_lines(doc):
    inside, out = False, set()
    for i, ln in enumerate(doc.lines):
        if GEN_BEGIN_RE.search(ln):
            inside = True
        if inside:
            out.add(i)
        if GEN_END_RE.search(ln):
            inside = False
    return out


def semantic_checks(docs, cli, enums, add_to):
    """add_to(sev, rule, doc, i, msg). Parser defaults, complete set equality for documented Roles lists and
    category taxonomies, review-state / error-code vocabulary, TRACE_BOUND leftovers, forbidden claims, and
    subcommand coverage of proof-audit-schema.md."""
    role_ok = set(enums.get("review_role", []))
    cat_ok = set(enums.get("issue_categories_known", []))
    codes = set(enums.get("review_error_codes", []))
    enum_values = set(flatten_enum_values(enums))
    role_re = re.compile(r"(?<![\w-])(" + "|".join(re.escape(r) for r in sorted(role_ok, key=len, reverse=True))
                         + r")(?![\w-])") if role_ok else None
    init_defaults = (cli.subcommands.get("init") or {}).get("defaults", {})
    all_defaults = {}
    for spec in cli.subcommands.values():
        for fl, dv in (spec.get("defaults") or {}).items():
            all_defaults.setdefault(fl, set()).add(str(dv).lower())

    for doc in docs:
        gen = _generated_lines(doc)

        def add(sev, rule, i, msg, doc=doc):
            add_to(sev, rule, doc, i, msg)

        # --- documented defaults vs parser defaults (assurance, anchor, any flag with a stated default) ---
        want = init_defaults.get("--assurance")
        for i, raw in enumerate(doc.lines):
            if i < doc.fm_end or i in gen or EXEMPT_RE.search(raw):
                continue
            if want:
                for rx in DEFAULT_ASSURANCE_RES:
                    for m in rx.finditer(raw):
                        if m.group(1).lower() != str(want).lower() and not NEGATION_RE.search(m.group(0)):
                            add("FAIL", "default_mismatch", i,
                                f"documented assurance default `{m.group(1)}` but the parser default of "
                                f"`init --assurance` is `{want}`")
            for m in FLAG_DEFAULT_RE.finditer(raw):
                flag, val = m.group(1), m.group(2).lower().rstrip(".,;)")
                if flag in all_defaults and val not in all_defaults[flag] and not NEGATION_RE.search(m.group(0)):
                    add("FAIL", "default_mismatch", i,
                        f"documented default `{val}` for `{flag}`; parser default(s): {sorted(all_defaults[flag])}")
            if ANCHOR_DEFAULT_RE.search(raw) and not NEGATION_RE.search(raw):
                add("FAIL", "default_mismatch", i,
                    "the external anchor is never on by default: `--anchor` / PROOFAUDIT_ANCHOR is optional for "
                    "draft and required (or explicitly waived by --accept-no-anchor) for submission")
        # a runnable `init --assurance submission` must decide the anchor question
        for i, sub, seg in extract_invocations(doc):
            if sub == "init" and doc.fence[i] and "proofaudit_cli.py" in _logical_line(doc, i):
                fl = {f: v for f, v in _flags_in(seg)}
                if (fl.get("--assurance") or "") == "submission" and "--anchor" not in fl \
                        and "--accept-no-anchor" not in fl:
                    add("FAIL", "init_submission_anchor", i,
                        "`init --assurance submission` needs --anchor ABS or --accept-no-anchor (the CLI refuses "
                        "otherwise)")

        # --- paragraph / sentence level: complete Roles lists ---
        seen_par = set()
        for i in range(doc.fm_end, len(doc.lines)):
            pid = doc.par[i]
            if pid in seen_par or doc.fence[i]:
                continue
            seen_par.add(pid)
            idxs = [j for j in range(len(doc.lines)) if doc.par[j] == pid]
            if all(j in gen for j in idxs):
                continue
            text = "\n".join(doc.lines[j] for j in idxs)
            for sent in SENT_SPLIT_RE.split(text):
                if role_re and re.search(r"roles?\b|--role", sent, re.I) and not ROLE_LIST_EXEMPT_RE.search(sent):
                    found = set(role_re.findall(sent))
                    if len(found) >= 3 and found != role_ok:
                        add("FAIL", "roles_set", i,
                            f"documented Roles list is not the full review_role set (missing "
                            f"{sorted(role_ok - found)}); every role list must equal enums.json review_role")
        # --- line level ---
        for i in range(doc.fm_end, len(doc.lines)):
            if i in gen:
                continue
            raw = doc.lines[i]
            ptxt = par_text(doc, i)
            exempt = bool(EXEMPT_RE.search(ptxt))
            if TRACE_LEFTOVER_RE.search(raw) and not RENAME_OK_RE.search(window(doc, i, 2)) and not exempt:
                add("FAIL", "trace_bound_leftover", i,
                    "`TRACE_BOUND` was renamed `SELF_ATTESTED_TRACE_BOUND` (the trace is self-attested by the "
                    "executor)")
            if TRANSCRIPT_RE.search(raw) and not exempt:
                add("FAIL", "prompt_independence_claim", i,
                    "prompt_independence is VERIFIED when the stored prompt equals the fixed-template re-render over "
                    "the mandatory paths (otherwise the call ends ERROR + PROMPT_TAMPERED); it never depends on an "
                    "MCP tool-input transcript")
            if ERROR_NO_CODE_RE.search(raw) and not exempt:
                add("FAIL", "error_without_code", i,
                    "an ERROR call always carries a typed error_code (the schema requires one)")
            if FORBIDDEN_CLAIM_RE.search(raw) and not exempt and not CLAIM_EXEMPT_RE.search(window(doc, i, 3)):
                add("FAIL", "forbidden_claim", i,
                    "the audit is a cooperative honest-executor audit: never claim it is tamper-proof / "
                    "tamper-resistant / cannot be bypassed / forgery resistant")
            if re.search(r"error[_ ]code", raw, re.I) and not exempt:
                for tok in re.findall(r"`([A-Z][A-Z0-9_]{4,})`", raw):
                    if tok not in enum_values and tok not in codes:
                        add("FAIL", "unknown_review_token", i,
                            f"`{tok}` is named near an error code but is not in enums.json")
            if re.search(r"call states?", raw, re.I) and not exempt:
                for tok in re.findall(r"`([A-Z][A-Z0-9_]{4,})`", raw):
                    if tok not in enum_values:
                        add("FAIL", "unknown_review_token", i,
                            f"`{tok}` is named as a call state but is not in enums.json")
            for m in CAT_FIELD_RE.finditer(raw):
                for tok in m.group(1).split("|"):
                    tok = tok.strip()
                    if tok and tok not in cat_ok and "..." not in tok and not tok.startswith("<") \
                            and not tok.startswith("MECHANICAL_"):
                        add("FAIL", "category_unknown", i,
                            f"category `{tok}` is not in enums.json issue_categories_known (the CLI rejects it)")

        # --- taxonomy tables: set equality with issue_categories_known ---
        rows, first, in_tab = {}, None, False
        for i, raw in enumerate(doc.lines):
            if re.match(r"^\|\s*Category\s*\|", raw):
                in_tab = True
                continue
            if in_tab:
                if not raw.startswith("|"):
                    in_tab = False
                    continue
                m = CAT_ROW_RE.match(raw)
                if m:
                    rows.setdefault(m.group(1), i)
                    first = i if first is None else first
        if rows and cat_ok:
            for tok in sorted(set(rows) - cat_ok):
                add("FAIL", "category_unknown", rows[tok],
                    f"category `{tok}` is not in enums.json issue_categories_known (the CLI rejects it)")
            missing = sorted(cat_ok - set(rows))
            if missing:
                add("FAIL", "category_set", first,
                    f"the taxonomy tables omit categories of enums.json issue_categories_known: {missing}")

        # --- every parser subcommand (and option) documented in proof-audit-schema.md ---
        if doc.name == "proof-audit-schema.md":
            body = "\n".join(doc.lines)
            for sub in sorted(cli.subcommands):
                if not re.search(r"(?<![\w-])" + re.escape(sub) + r"(?![\w-])", body):
                    add("FAIL", "undocumented_subcommand", 0,
                        f"parser subcommand `{sub}` is not documented in proof-audit-schema.md section 11")
                    continue
                miss = sorted(f for f in cli.subcommands[sub]["flags"] if f not in GLOBAL_FLAGS and f not in body)
                if miss:
                    add("WARN", "undocumented_flag", 0, f"`{sub}` option(s) not mentioned in the schema: {miss}")
            for needle, why in (("honest-executor", "state the honest-executor / cooperative trust model plainly"),
                                ("--accept-no-anchor", "document the anchor waiver"),
                                ("repair-integrity", "document the repair-integrity two-step"),
                                ("SELF_ATTESTED_TRACE_BOUND", "document the trace status")):
                if needle not in body:
                    add("FAIL", "trust_model_missing", 0, f"proof-audit-schema.md must mention `{needle}`: {why}")


def _check_value(add, doc, i, sub, flag, vals, spec, role_ok, state_ok, assur_ok, supp_ok, numeric_ok, snap_ok, codes):
    def bad(v, allowed, what):
        if allowed and v not in allowed:
            add("FAIL", "enum_value", doc, i, f"`{sub} {flag} {v}`: not a {what} in enums.json/CLI ({sorted(allowed)[:8]}...)")
    for v in vals:
        v = v.strip("`,.;)")
        if v in PLACEHOLDERS:
            continue
        if not v or v.startswith("<") or v.isupper() and flag in ("--thread-id", "--call-id", "--unit-id", "--issue-id"):
            continue
        if flag == "--role":
            bad(v, role_ok, "review role")
        elif flag == "--to" and sub == "advance":
            bad(v, state_ok, "workflow state")
        elif flag == "--assurance":
            bad(v, assur_ok, "assurance")
        elif flag == "--supplement-mode":
            bad(v, supp_ok, "supplement mode")
        elif flag == "--numeric-mode":
            bad(v, numeric_ok, "numeric mode")
        elif flag == "--error-code":
            bad(v, codes, "error code")
        elif flag == "--kind" and sub == "snapshot":
            bad(v, snap_ok, "snapshot kind")
        elif flag == "--kind" and sub == "record":
            allowed = spec["choices"].get("--kind", set()) | PLANNED_RECORD_KINDS
            if allowed and v not in allowed:
                add("FAIL", "enum_value", doc, i, f"`record --kind {v}`: CLI accepts {sorted(allowed)}")
            elif v in PLANNED_RECORD_KINDS and v not in spec["choices"].get("--kind", set()):
                add("WARN", "planned_subcommand", doc, i, f"`record --kind {v}` is not in the CLI `--help` yet")
        elif flag in spec["choices"] and flag not in ("--kind",):
            if v not in spec["choices"][flag]:
                add("FAIL", "enum_value", doc, i, f"`{sub} {flag} {v}`: CLI accepts {sorted(spec['choices'][flag])}")


def check_schema_tables(schema_doc: Optional[Path], enums: dict, paths: dict) -> list:
    out = []
    if not schema_doc or not schema_doc.exists():
        return out
    try:
        sys.path.insert(0, str(HERE))
        import gen_schema_tables as g  # noqa: WPS433
        text = schema_doc.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        _, changed, _ = g.regenerate(text, enums, paths)
        for name in changed:
            out.append(Finding("FAIL", "schema_tables_stale", schema_doc.name, 1,
                               f"GENERATED block '{name}' differs from the JSON; run gen_schema_tables.py"))
    except Exception as exc:  # noqa: BLE001
        out.append(Finding("FAIL", "schema_tables_stale", schema_doc.name, 1, f"cannot check generated tables: {exc}"))
    return out


def skill_files(skills_root: Path, skills: Optional[list] = None, with_shared: bool = True) -> list:
    """SKILL.md plus references/*.md of the proof skills (relative to skills_root, forward slashes)."""
    out = []
    for s in (skills or PROOF_SKILLS):
        out.append(f"{s}/SKILL.md")
        rd = skills_root / s / "references"
        if rd.is_dir():
            out += [f"{s}/references/{f.name}" for f in sorted(rd.glob("*.md"))]
    if with_shared:
        out += [f for f in DEFAULT_FILES if not f.endswith("/SKILL.md")]
    return out


def structure_checks(skills_root: Path, skills: list) -> list:
    """Size, required headings and references-dir pointer closure for the SKILL.md of each proof skill."""
    out: list = []
    for s in skills:
        sk = skills_root / s / "SKILL.md"
        if not sk.exists():
            continue
        nm = f"{s}/SKILL.md"
        text = sk.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
        lines = text.rstrip("\n").split("\n")
        n = len(lines)
        if n > SIZE_FAIL:
            out.append(Finding("FAIL", "skill_size", nm, n, f"SKILL.md has {n} lines (> {SIZE_FAIL}); move detail to references/"))
        elif n > SIZE_WARN:
            out.append(Finding("WARN", "skill_size", nm, n, f"SKILL.md has {n} lines (> {SIZE_WARN}); move detail to references/"))
        stripped = {ln.strip() for ln in lines}
        for h in REQUIRED_HEADINGS:
            if h not in stripped:
                out.append(Finding("FAIL", "hard_rules_present", nm, 1, f"missing heading `{h}`"))
        rd = skills_root / s / "references"
        present = {f.name for f in rd.glob("*.md")} if rd.is_dir() else set()
        moved = rd / "MOVED.md"
        moved_text = moved.read_text(encoding="utf-8-sig", errors="replace") if moved.exists() else ""
        in_skill = {m for m in REF_PTR_RE.findall(text)}
        in_moved = {m for m in REF_PTR_RE.findall(moved_text)}
        for ptr in sorted(in_skill):
            if ptr not in present:
                ln = next((i + 1 for i, l in enumerate(lines) if ptr in l), 1)
                out.append(Finding("FAIL", "reference_pointer_missing", nm, ln, f"references\\{ptr} does not exist"))
        for ptr in sorted(in_moved - present):
            out.append(Finding("FAIL", "reference_pointer_missing", f"{s}/references/MOVED.md", 1, f"references\\{ptr} does not exist"))
        for f in sorted(present):
            if f != "MOVED.md" and f not in in_skill and f not in in_moved:
                out.append(Finding("FAIL", "reference_unreferenced", f"{s}/references/{f}", 1,
                                   "not pointed to from SKILL.md or MOVED.md"))
    return out


# ---------------------------------------------------------------------------- round-4 structure rules
MUST_READ_RE = re.compile(r"must-read:\s*`?(references[\\/][A-Za-z0-9_.\-]+\.md)")
STEP_RE = re.compile(r"^\s{0,3}(\d+)\.\s")
MVP_NEG_RE = re.compile(r"\b(?:never|not|stop|forbidden|must not|do not|don't|no)\b", re.I)
EXPORTER_REL = ("proofaudit", "reports.py")
EXAMPLE_REL = ("proof-checker", "references", "submission-artifact.md")


def _section(lines: list, heading: str) -> list:
    """(index, line) pairs of the body of `## heading` (up to the next `## ` heading), or []."""
    out, on = [], False
    for i, ln in enumerate(lines):
        if ln.strip() == heading:
            on = True
            continue
        if on and ln.startswith("## "):
            break
        if on:
            out.append((i, ln))
    return out


def _run_order_steps(lines: list) -> list:
    """Numbered steps of `## Run order` (fence-aware): [(first_line_idx, [text lines])]."""
    steps, fence = [], False
    for i, ln in _section(lines, "## Run order"):
        if ln.lstrip().startswith("```"):
            fence = not fence
            if steps:
                steps[-1][1].append(ln)
            continue
        if not fence and STEP_RE.match(ln):
            steps.append((i, [ln]))
        elif steps:
            steps[-1][1].append(ln)
    return steps


def phase_reference_checks(skills_root: Path, skills: list) -> list:
    """phase_reference_coverage: every Run order step carries `must-read: references\\X.md` naming an existing file."""
    out: list = []
    for s in skills:
        sk = skills_root / s / "SKILL.md"
        if not sk.exists():
            continue
        nm = f"{s}/SKILL.md"
        lines = sk.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n").split("\n")
        rd = skills_root / s / "references"
        present = {f.name for f in rd.glob("*.md")} if rd.is_dir() else set()
        steps = _run_order_steps(lines)
        if not steps:
            out.append(Finding("FAIL", "phase_reference_coverage", nm, 1, "`## Run order` has no numbered steps"))
        for i, body in steps:
            ptrs = MUST_READ_RE.findall("\n".join(body))
            if not ptrs:
                out.append(Finding("FAIL", "phase_reference_coverage", nm, i + 1,
                                   "Run order step has no `must-read: references\\X.md` pointer", body[0].strip()[:100]))
                continue
            for p in ptrs:
                fn = REF_PTR_RE.search(p).group(1)
                if fn not in present:
                    out.append(Finding("FAIL", "phase_reference_coverage", nm, i + 1,
                                       f"must-read target references\\{fn} does not exist", body[0].strip()[:100]))
    return out


def mvp_repair_branch_checks(skills_root: Path) -> list:
    """mvp_repair_branch: while repair-record is unimplemented, proof-repair's Run order is proposal-only: it names the MVP
    branch, never has a runnable writer / audit\\07_repairs write step, and never claims resume returns a repair step."""
    sk = skills_root / "proof-repair" / "SKILL.md"
    if not sk.exists():
        return []
    nm = "proof-repair/SKILL.md"
    lines = sk.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n").split("\n")
    sec = _section(lines, "## Run order")
    out: list = []
    body = "\n".join(l for _, l in sec)
    if not re.search(r"\bMVP\b", body) or not re.search(r"proposal-only", body, re.I):
        out.append(Finding("FAIL", "mvp_repair_branch", nm, (sec[0][0] + 1) if sec else 1,
                           "Run order lacks an explicit `MVP branch (proposal-only)` step"))
    fence = False
    for i, ln in sec:
        if ln.lstrip().startswith("```"):
            fence = not fence
            continue
        low = ln.replace("/", "\\")
        if re.search(r"07_repairs", ln) and (fence or not MVP_NEG_RE.search(ln)):
            out.append(Finding("FAIL", "mvp_repair_branch", nm, i + 1,
                               "Run order must not contain a runnable step that writes into audit\\07_repairs "
                               "(proposal-only until repair-record exists)", ln.strip()[:100]))
        elif fence and re.search(r"proof_package\.md", low) and "inbox" not in low:
            out.append(Finding("FAIL", "mvp_repair_branch", nm, i + 1,
                               "runnable writer/lint command targets a proof_package outside audit\\inbox\\repair-proposals",
                               ln.strip()[:100]))
        if re.search(r"resume\b.*(?:returns|returning).*(?:repair|unfinished)", ln, re.I) and not MVP_NEG_RE.search(ln):
            out.append(Finding("FAIL", "mvp_repair_branch", nm, i + 1,
                               "Run order claims `resume` returns a repair step; resume reads only audit results",
                               ln.strip()[:100]))
    return out


def _dict_shape(node):
    """AST -> nested key shape: Dict -> {key: shape}; list/listcomp of Dict -> [shape]; anything else -> None (opaque)."""
    import ast
    if isinstance(node, ast.Dict):
        shape = {}
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                shape[k.value] = _dict_shape(v)
        return shape
    if isinstance(node, ast.ListComp) and isinstance(node.elt, ast.Dict):
        return [_dict_shape(node.elt)]
    if isinstance(node, ast.List) and node.elts and isinstance(node.elts[0], ast.Dict):
        return [_dict_shape(node.elts[0])]
    return None


def exporter_key_shape(reports_path: Path) -> dict:
    """Key shape of the `doc = {...}` literal inside export_proof_audit() (read from the source, no workspace needed)."""
    import ast
    tree = ast.parse(reports_path.read_text(encoding="utf-8-sig"))
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name == "export_proof_audit":
            for st in ast.walk(fn):
                if (isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "doc" for t in st.targets)
                        and isinstance(st.value, ast.Dict)):
                    return _dict_shape(st.value)
    raise ValueError(f"no `doc = {{...}}` literal found in export_proof_audit() of {reports_path}")


def _diff_shapes(exp, doc, path="") -> list:
    """Messages for keys the exporter emits but the example omits, and vice versa. exp/doc: dict | [dict] | None | JSON value."""
    msgs = []
    if isinstance(exp, list):
        exp = exp[0] if exp else None
        doc = doc[0] if isinstance(doc, list) and doc else None
        if exp is None or doc is None:
            return msgs
    if isinstance(exp, dict):
        if not isinstance(doc, dict):
            return [f"{path or '<root>'}: exporter emits an object, the example does not"]
        for k in sorted(set(exp) - set(doc)):
            msgs.append(f"{path + '.' if path else ''}{k}: emitted by the exporter, missing from the documented example")
        for k in sorted(set(doc) - set(exp)):
            msgs.append(f"{path + '.' if path else ''}{k}: documented in the example, not emitted by the exporter")
        for k in sorted(set(exp) & set(doc)):
            msgs += _diff_shapes(exp[k], doc[k], f"{path + '.' if path else ''}{k}")
    return msgs


def example_json_from_doc(text: str):
    """First fenced ```json block of the reference that contains an `audit_skill` key, parsed; None when absent."""
    for m in re.finditer(r"```json\s*\n(.*?)\n```", text.replace("\r\n", "\n"), re.S):
        if '"audit_skill"' in m.group(1):
            return json.loads(m.group(1))
    return None


def export_example_key_checks(skills_root: Path, scripts_dir: Path = HERE, reports_path: Optional[Path] = None,
                              example_path: Optional[Path] = None) -> list:
    """export_example_keys: the PROOF_AUDIT.json example documented in proof-checker/references/submission-artifact.md must
    have exactly the key set (top level, details, details.results[], details.issues[]) the exporter writes."""
    ex = example_path or skills_root.joinpath(*EXAMPLE_REL)
    rp = reports_path or scripts_dir.joinpath(*EXPORTER_REL)
    nm = "proof-checker/references/submission-artifact.md"
    if not ex.exists():
        return []
    if not rp.exists():
        return [Finding("WARN", "missing_file", rp.name, 0, f"exporter source not found: {rp}")]
    try:
        doc = example_json_from_doc(ex.read_text(encoding="utf-8-sig", errors="replace"))
    except ValueError as exc:
        return [Finding("FAIL", "export_example_keys", nm, 1, f"documented PROOF_AUDIT.json example is not valid JSON: {exc}")]
    if doc is None:
        return [Finding("FAIL", "export_example_keys", nm, 1, "no ```json PROOF_AUDIT.json example (with `audit_skill`) found")]
    try:
        shape = exporter_key_shape(rp)
    except Exception as exc:  # noqa: BLE001
        return [Finding("FAIL", "export_example_keys", nm, 1, f"cannot read the exporter key set: {exc}")]
    return [Finding("FAIL", "export_example_keys", nm, 1, m) for m in _diff_shapes(shape, doc)]


def run_lint(skills_root: Path, files: Optional[list] = None, scripts_dir: Path = HERE,
             enums_path: Optional[Path] = None, paths_path: Optional[Path] = None,
             cli: Optional[CliInfo] = None, only: Optional[list] = None) -> tuple[list, dict]:
    shared = skills_root / "stat-shared-references"
    enums = json.loads((enums_path or shared / "enums.json").read_text(encoding="utf-8-sig"))
    paths = json.loads((paths_path or shared / "artifact-paths.json").read_text(encoding="utf-8-sig"))
    cli = cli or load_cli_info(scripts_dir)
    if files:
        rels = files
    elif only:
        rels = skill_files(skills_root, only, with_shared=False)
    else:
        rels = skill_files(skills_root)
    docs, missing = [], []
    for r in rels:
        p = Path(r)
        if not p.is_absolute():
            p = skills_root / r
        if p.exists():
            if p.name == "SKILL.md":
                nm = f"{p.parent.name}/{p.name}"
            elif p.parent.name == "references":
                nm = f"{p.parent.parent.name}/references/{p.name}"
            else:
                nm = p.name
            docs.append(load_doc(p, nm))
        else:
            missing.append(str(p))
    findings = lint_docs(docs, cli, enums, paths)
    struct_skills = [s for s in (only or PROOF_SKILLS) if any(d.name == f"{s}/SKILL.md" for d in docs)]
    findings += structure_checks(skills_root, struct_skills)
    findings += phase_reference_checks(skills_root, struct_skills)
    if "proof-repair" in struct_skills:
        findings += mvp_repair_branch_checks(skills_root)
    if "proof-checker" in struct_skills:
        findings += export_example_key_checks(skills_root, scripts_dir)
    for d in docs:
        if d.name == "proof-audit-schema.md":
            findings += check_schema_tables(d.path, enums, paths)
    for m in missing:
        findings.append(Finding("WARN", "missing_file", Path(m).name, 0, f"file not found: {m}"))
    meta = {"files": [d.name for d in docs], "cli_subcommands": sorted(cli.subcommands)}
    return findings, meta


def summarize(findings: list) -> dict:
    s = {"FAIL": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        s[f.severity] = s.get(f.severity, 0) + 1
    return s


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="Lint proof skills/protocols against the proofaudit contract.")
    ap.add_argument("--skills-root", default=str(SKILLS))
    ap.add_argument("--files", nargs="*", help="files to scan instead of the default set (absolute or root-relative)")
    ap.add_argument("--only", nargs="+", metavar="SKILL", choices=PROOF_SKILLS,
                    help="scan only these proof skills (SKILL.md + references/*.md), not the shared protocol files")
    ap.add_argument("--json", action="store_true", help="JSON on stdout")
    ap.add_argument("--strict", action="store_true", help="WARN also fails (exit 1)")
    ap.add_argument("--show-info", action="store_true", help="include INFO findings in the human output")
    args = ap.parse_args(argv)
    try:
        findings, meta = run_lint(Path(args.skills_root), args.files, only=args.only)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    s = summarize(findings)
    code = 1 if (s["FAIL"] or (args.strict and s["WARN"])) else 0
    if args.json:
        print(json.dumps({"ok": code == 0, "summary": s, "meta": meta,
                          "findings": [asdict(f) for f in findings]}, indent=2, ensure_ascii=False))
    else:
        for f in findings:
            if f.severity == "INFO" and not args.show_info:
                continue
            print(f"{f.severity:4} {f.rule:26} {f.file}:{f.line}  {f.message}")
            if f.text:
                print(f"       > {f.text}")
        print(f"\nproofaudit contract lint: FAIL={s['FAIL']} WARN={s['WARN']} INFO={s['INFO']} "
              f"files={len(meta['files'])} cli_subcommands={len(meta['cli_subcommands'])}")
    return code


if __name__ == "__main__":
    sys.exit(main())
