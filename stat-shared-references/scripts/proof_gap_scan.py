"""
proof_gap_scan.py — structural completeness linter for a proof-writer PROOF_PACKAGE.md.

It checks that the package is CLOSED, not that the mathematics is CORRECT. It
parses the Obligation Ledger and the surrounding sections and flags the cases
where the package structurally cannot support its claimed status.

Three tiers of findings:

  STRUCTURAL-INCOMPLETE  mechanical and decidable; affects the exit code. These
                         are the cases where the package contradicts itself:
                         a BLOCKED obligation under PROVABLE AS STATED, a missing
                         closure field, a field value outside its enum, a
                         weaker-with-bridge fit with no bridge, an obligation
                         that is never typed, a dependency-map reference to an
                         undefined obligation, an unverified-source citation under
                         a "Verified" package, a Status / Verification that is
                         missing, unfilled (slash-separated template) or
                         unparseable, a non-empty ledger from which no obligation
                         could be parsed, or empty Verification Checks under a
                         provable status.

  WARN                   mechanical but not a closure defect; never affects the
                         exit code. Malformed attribution metadata on an
                         obligation (attribution-candidate / source-hint /
                         relation / reuse-id): the attribution trio placed on
                         a non-CLOSED-LOCAL obligation or incomplete, relation
                         outside its enum, a recalled theorem number in
                         source-hint, or a reuse-id that is not an SI-<n> ID
                         (reuse-id itself may sit on any obligation state). proof_architecture_check.py turns
                         these into FAILs at paper-assembly (draft) stage.

  CANDIDATE              advisory only; never affects the exit code. Heuristic
                         hedge-phrase hits in the proof body (every occurrence,
                         with its line number). The model reviews and either
                         discharges or justifies each.

What it deliberately does NOT do
--------------------------------
- It does not judge whether any bound, inequality, or limit is mathematically right.
- It does not verify that a cited theorem actually says what the proof claims.
- A clean lint is NOT a certificate of correctness; it certifies closure only.
  PASS-as-correctness is exactly the false authority this tool avoids.

Accepted ledger formats (all equivalent)
----------------------------------------
    - O1 ... CLOSED-LOCAL. Closed at: step 3.
    - **O1** ... CLOSED-CITED         (bold / italic markers are stripped)
    * O1 ...        1. O1 ...         (any bullet; indented sub-bullets are fields)
      - clause used:
        value continued on the next line

Field values are matched against the enums in the rules file after normalization
(casefold, hyphen / underscore / space equivalence), so "weaker than needed with
explicit bridge" == "weaker-with-bridge" and "unverified source" ==
"unverified-source".

Verification vocabulary (round 2)
---------------------------------
The per-unit verification statuses are read from `verification_status` in
stat-shared-references/enums.json (built-in fallback + WARN if the key is
missing). The legacy words Verified / Conditionally verified / Gap found are still
accepted. A proof-writer package carries `Verification: Not checked` together
with a separate `Writer result: DRAFTED_COMPLETE | BLOCKED` line; the scanner
accepts that package and flags any writer package that claims a stronger
verification (a writer can never upgrade verification).

Exit codes
----------
    0 : no STRUCTURAL-INCOMPLETE findings (package is structurally closed)
    1 : at least one STRUCTURAL-INCOMPLETE finding
    2 : invocation or runtime error (including a crash while rendering)

Usage
-----
    uv run python proof_gap_scan.py --proof PROOF_PACKAGE.md \\
        --json-out audit/proof_gap_scan.json \\
        --md-out audit/PROOF_GAP_SCAN.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import proof_gap_scan_rules as rules  # noqa: E402

SCRIPT_VERSION = "1.3.1"

ENUMS_PATH = HERE.parent / "enums.json"


def load_shared_enums(path: Optional[Path] = None) -> dict:
    """Read the shared enums this scanner needs from enums.json.

    Missing file or key -> built-in fallback from the rules file plus a warning
    (never a crash). Returns {"verification", "unit", "passing", "writer_results", "warnings"}.
    """
    path = Path(path) if path else ENUMS_PATH
    warnings: list = []
    data: dict = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("top level is not an object")
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"enums.json unreadable at {path} ({type(exc).__name__}: {exc}); using built-in enums.")
        data = {}

    def pick(key, builtin, required=True):
        v = data.get(key)
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            return list(v)
        if required:
            warnings.append(f"enums.json has no usable key '{key}'; using built-in fallback.")
        return list(builtin)

    return {
        "verification": pick("verification_status", rules.BUILTIN_VERIFICATION_ENUM),
        "unit": pick("unit_verification_status", rules.BUILTIN_UNIT_VERIFICATION, required=False),
        "local": pick("local_check_status", [], required=False),
        "local_passing": pick("local_check_passing_status", [], required=False),
        "passing": pick("verification_satisfying_pass", rules.BUILTIN_VERIFICATION_SATISFYING_PASS),
        "writer_results": pick("writer_result", rules.WRITER_RESULTS, required=False),
        "warnings": warnings,
    }


_HEADER_RE = re.compile(r"^##\s+(.*?)\s*$", re.MULTILINE)
_LINE_RE = re.compile(r"^(?P<indent>\s*)(?:(?P<bullet>[-*+]|\d+[.)])\s+)?(?P<rest>.*)$")
_OBLIG_ID_RE = re.compile(r"^(O\d+)\b(.*)$", re.DOTALL)
_SUBFIELD_RE = re.compile(r"^([A-Za-z][\w /-]*?)\s*:\s*(.*)$")
_CLOSED_AT_RE = re.compile(r"closed\s+at\s*:", re.I)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class Obligation:
    oid: str
    state: Optional[str]               # one of rules.CLOSURE_STATES, or None if untyped/ambiguous
    header: str                        # text after the id on the header line
    fields: dict = field(default_factory=dict)   # normalized field name -> value
    state_candidates: list = field(default_factory=list)
    line: int = 0


@dataclass
class Finding:
    id: str
    status: str        # STRUCTURAL-INCOMPLETE | WARN | CANDIDATE | INFO
    message: str
    evidence: dict = field(default_factory=dict)
    fix_hint: Optional[str] = None


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

def normalize(s: str) -> str:
    """Casefold; hyphen / underscore / dash / whitespace runs -> one space; drop markup."""
    s = s.casefold()
    s = re.sub(r"[*`\"'“”‘’]", "", s)
    s = re.sub(r"[-_‐-―\s]+", " ", s)
    return s.strip()


def strip_md(s: str) -> str:
    """Remove bold / italic / code markers."""
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", s)
    s = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"\1", s)
    return s.replace("`", "")


def build_alias_map(canonicals, extra=None) -> dict:
    out = {normalize(c): c for c in canonicals}
    for a, c in (extra or {}).items():
        out[normalize(a)] = c
    return out


STATUS_MAP = {normalize(a): c for a, c in rules.STATUS_ALIASES.items()}
SHARED = load_shared_enums()
ENUM_WARNINGS = list(SHARED["warnings"])
VERIFICATION_ENUM = SHARED["verification"]
# Verification values that mean "a reviewer accepted this" (legacy 'Verified' + enum pass states).
VERIFICATION_PASSING = {rules.VERIFICATION_VERIFIED, *SHARED["passing"]}
# enums.json `local_check_passing_status` (VERIFIED, CONDITIONALLY_VERIFIED) are the unit-level pass words;
# only 'Verified' counts as an overclaim trigger together with an unverified-source citation.
WRITER_RESULTS = SHARED["writer_results"]
# Order matters: on a normalized-alias collision the later list wins. 'Not checked' vs NOT_CHECKED:
# the enums.json `verification_status` spelling is canonical; Verified / Conditionally verified /
# Gap found keep their legacy spelling (also matching enums.json `local_check_status` after normalization).
VERIFICATION_MAP = build_alias_map(
    list(SHARED["unit"]) + list(SHARED["local"]) + VERIFICATION_ENUM + list(rules.VERIFICATION_STATUSES),
    rules.VERIFICATION_ENUM_ALIASES)
WRITER_MAP = build_alias_map(WRITER_RESULTS)
FIT_MAP = build_alias_map(rules.CONCLUSION_FITS, rules.CONCLUSION_FIT_ALIASES)
SOURCE_MAP = build_alias_map(rules.SOURCE_STATUSES, rules.SOURCE_STATUS_ALIASES)


def match_enum(value: str, alias_map: dict) -> list:
    """Distinct canonical values mentioned in `value`.

    Longest alias is consumed first, so 'conditionally verified' does not also
    count as 'verified'. A list of length 1 is an unambiguous choice; length 0 is
    'no valid value'; length > 1 is a slash-separated template or a contradiction.
    """
    t = " " + normalize(value) + " "
    found: list = []
    for alias in sorted(alias_map, key=len, reverse=True):
        rx = re.compile(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])")
        if rx.search(t):
            canon = alias_map[alias]
            if canon not in found:
                found.append(canon)
            t = rx.sub(" # ", t)
    return found


# ---------------------------------------------------------------------------
# Section splitting
# ---------------------------------------------------------------------------

def _heading_name(raw: str) -> str:
    return strip_md(raw).strip().rstrip(":").strip().lower()


def split_sections_ex(text: str) -> tuple[dict, dict]:
    """Map each `## Heading` to (body text, 1-based line number of the body's first line)."""
    sections: dict = {}
    lines0: dict = {}
    matches = list(_HEADER_RE.finditer(text))
    for i, m in enumerate(matches):
        name = _heading_name(m.group(1))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        raw = text[start:end]
        lead = len(raw) - len(raw.lstrip("\n"))
        sections[name] = raw.strip("\n")
        lines0[name] = text.count("\n", 0, start + lead) + 1
    return sections, lines0


def split_sections(text: str) -> dict:
    return split_sections_ex(text)[0]


def _find_section(sections: dict, *needles: str) -> Optional[str]:
    """Exact-heading match on the first needle first, else first section containing all needles."""
    if len(needles) == 1 and needles[0] in sections:
        return sections[needles[0]]
    for name, body in sections.items():
        if all(n in name for n in needles):
            return body
    return None


def _proof_name(sections: dict) -> Optional[str]:
    """The Proof section, never the 'Proof Strategy' section (a prefix collision)."""
    if "proof" in sections:
        return "proof"
    for name in sections:
        if name.startswith("proof") and "strateg" not in name:
            return name
    return None


def _proof_body(sections: dict) -> str:
    n = _proof_name(sections)
    return sections[n] if n else ""


# ---------------------------------------------------------------------------
# Parsing the package
# ---------------------------------------------------------------------------

def _struct(fid, message, evidence=None, fix=None) -> Finding:
    return Finding(fid, "STRUCTURAL-INCOMPLETE", message, evidence or {}, fix)


def parse_status(sections: dict) -> tuple[Optional[str], Optional[str], list]:
    """Return (status, verification, findings). Either value is None when it is
    missing, unfilled (several candidates) or unrecognized; a finding says why."""
    findings: list = []
    body = _find_section(sections, "status")
    if body is None:
        findings.append(_struct(
            "status_unparsed", "No '## Status' section found.", {},
            "Add '## Status' with one STATUS value and a 'Verification:' line."))
        findings.append(_struct(
            "verification_unparsed", "No Verification value found (no Status section).", {},
            "Add 'Verification: Not checked' (writer package) or a verification status."))
        return None, None, findings

    status = None
    verification = None
    status_lines: list = []
    verif_lines: list = []
    raw_lines = [ln for ln in body.splitlines() if ln.strip()]
    i = 0
    while i < len(raw_lines):
        ln = _LINE_RE.match(raw_lines[i]).group("rest")
        ln = strip_md(ln).strip()
        if re.match(r"writer\s+result\b", ln, re.I):
            i += 1
            continue
        if re.match(r"verification\b", ln, re.I):
            val = ln.split(":", 1)[1].strip() if ":" in ln else ""
            if not val and i + 1 < len(raw_lines):          # value continued on next line
                i += 1
                val = strip_md(_LINE_RE.match(raw_lines[i]).group("rest")).strip()
            verif_lines.append(val)
        else:
            ln = re.sub(r"^status\s*:\s*", "", ln, flags=re.I)
            status_lines.append(ln)
        i += 1

    # STATUS: the first non-verification line that names any status value.
    for ln in status_lines:
        cands = match_enum(ln, STATUS_MAP)
        if cands:
            if len(cands) == 1:
                status = cands[0]
            else:
                findings.append(_struct(
                    "status_ambiguous",
                    "Status names several values (unfilled template?): " + " / ".join(cands) + ".",
                    {"line": ln}, "Keep exactly one of the three STATUS values."))
            break
    else:
        findings.append(_struct(
            "status_unparsed",
            "Status section contains no recognized STATUS value.",
            {"lines": status_lines[:3]},
            "Use exactly one of: PROVABLE AS STATED | PROVABLE AFTER WEAKENING | NOT CURRENTLY JUSTIFIED."))

    # VERIFICATION
    if not verif_lines:
        findings.append(_struct(
            "verification_unparsed", "Status section has no 'Verification:' line.", {},
            "Add 'Verification: Not checked' (writer package) or one verification status."))
    else:
        val = verif_lines[0]
        cands = match_enum(val, VERIFICATION_MAP)
        if len(cands) == 1:
            verification = cands[0]
        elif len(cands) > 1:
            findings.append(_struct(
                "verification_ambiguous",
                "Verification names several values (unfilled template?): " + " / ".join(cands) + ".",
                {"value": val}, "Keep exactly one verification status."))
        else:
            findings.append(_struct(
                "verification_unparsed",
                f"Verification value {val!r} is not one of {VERIFICATION_ENUM + list(rules.VERIFICATION_STATUSES)}.",
                {"value": val}, "Use exactly one of the three verification statuses."))
    return status, verification, findings


def _is_known_field(key: str) -> bool:
    k = normalize(key)
    known = {normalize(f) for fl in rules.REQUIRED_FIELDS.values() for f in fl} | {"bridge ref"}
    known |= {normalize(f) for f in rules.ATTRIBUTION_KEYS} | {normalize(rules.REUSE_ID_KEY)}
    return k in known


def parse_obligations(sections: dict, first_line: int = 1) -> tuple[list[Obligation], bool, bool]:
    """Return (obligations, ledger_present, ledger_has_text)."""
    body = _find_section(sections, "obligation", "ledger")
    if body is None:
        return [], False, False
    no_comments = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    has_text = bool(no_comments.strip())
    obligations: list[Obligation] = []
    headers: list = []            # parallel: list of header text pieces per obligation
    current: Optional[Obligation] = None
    last_field: Optional[str] = None
    last_field_indent = -1
    for off, line in enumerate(body.splitlines()):
        if not line.strip():
            continue
        m = _LINE_RE.match(line)
        indent = len(m.group("indent").replace("\t", "    "))
        bullet = m.group("bullet")
        rest = strip_md(m.group("rest")).strip()
        hm = _OBLIG_ID_RE.match(rest)
        if hm and (bullet or indent == 0):
            current = Obligation(oid=hm.group(1), state=None, header="", line=first_line + off)
            obligations.append(current)
            headers.append([hm.group(2).strip()])
            last_field = None
            last_field_indent = -1
            continue
        if current is None:
            continue
        sm = _SUBFIELD_RE.match(rest)
        if sm and (bullet or (indent > 0 and _is_known_field(sm.group(1)))):
            key = normalize(sm.group(1))
            if last_field is not None and indent > last_field_indent and not _is_known_field(sm.group(1)):
                current.fields[last_field] = (current.fields[last_field] + " " + rest).strip()
            else:
                current.fields[key] = sm.group(2).strip()
                last_field = key
                last_field_indent = indent
            continue
        # Continuation line: extends the last field value, else the header text.
        if last_field is not None:
            current.fields[last_field] = (current.fields[last_field] + " " + rest).strip()
        else:
            headers[-1].append(rest)
    for ob, hp in zip(obligations, headers):
        header = " ".join(p for p in hp if p)
        ob.header = header
        cands = [s for s in rules.CLOSURE_STATES
                 if re.search(r"(?<![\w-])" + re.escape(s) + r"(?![\w-])", header)]
        ob.state_candidates = cands
        ob.state = cands[0] if len(cands) == 1 else None
        inline = _CLOSED_AT_RE.search(header)
        if inline and "closed at" not in ob.fields:
            ob.fields["closed at"] = header[inline.end():].strip()
    return obligations, True, has_text


# ---------------------------------------------------------------------------
# Checks (STRUCTURAL-INCOMPLETE = hard, CANDIDATE = advisory)
# ---------------------------------------------------------------------------

def _fit(ob: Obligation) -> Optional[str]:
    c = match_enum(ob.fields.get("conclusion fit", ""), FIT_MAP)
    return c[0] if len(c) == 1 else None


def _source(ob: Obligation) -> Optional[str]:
    c = match_enum(ob.fields.get("source status", ""), SOURCE_MAP)
    return c[0] if len(c) == 1 else None


def check_obligations(obligations, status) -> list[Finding]:
    findings = []
    seen: dict = {}
    for ob in obligations:
        seen[ob.oid] = seen.get(ob.oid, 0) + 1
    for oid, n in seen.items():
        if n > 1:
            findings.append(_struct(
                "duplicate_obligation_id", f"Obligation {oid} is defined {n} times in the ledger.",
                {"obligation": oid}, "Give each obligation a unique id."))
    for ob in obligations:
        if len(ob.state_candidates) > 1:
            findings.append(_struct(
                "obligation_state_ambiguous",
                f"Obligation {ob.oid} names several closure states ({' / '.join(ob.state_candidates)}).",
                {"obligation": ob.oid, "header": ob.header},
                "Keep exactly one typed state."))
            continue
        # Untyped obligation: never terminated.
        if ob.state is None:
            findings.append(_struct(
                "obligation_untyped",
                f"Obligation {ob.oid} is listed but never terminated in a typed state "
                f"({'/'.join(rules.CLOSURE_STATES)}).",
                {"obligation": ob.oid, "header": ob.header},
                "Close it as CLOSED-LOCAL or CLOSED-CITED, or mark it BLOCKED with an attack record.",
            ))
            continue
        # BLOCKED under a provable status: contradiction.
        if ob.state == "BLOCKED" and status == rules.STATUS_PROVABLE:
            findings.append(_struct(
                "blocked_under_provable",
                f"Obligation {ob.oid} is BLOCKED but the package claims {rules.STATUS_PROVABLE}.",
                {"obligation": ob.oid},
                "Downgrade to PROVABLE AFTER WEAKENING or NOT CURRENTLY JUSTIFIED, or close the obligation.",
            ))
        # Missing required closure fields.
        for fld in rules.REQUIRED_FIELDS.get(ob.state, []):
            if not ob.fields.get(normalize(fld)):
                findings.append(_struct(
                    "missing_closure_field",
                    f"Obligation {ob.oid} ({ob.state}) is missing required field '{fld}'.",
                    {"obligation": ob.oid, "state": ob.state, "missing_field": fld},
                    f"Add the '{fld}' field; a typed closure is not valid without it.",
                ))
        if ob.state != "CLOSED-CITED":
            continue
        # Enum validation of typed fields.
        for fname, amap, allowed in (
            ("conclusion fit", FIT_MAP, rules.CONCLUSION_FITS),
            ("source status", SOURCE_MAP, rules.SOURCE_STATUSES),
        ):
            val = ob.fields.get(fname, "")
            if not val:
                continue          # already reported as missing_closure_field
            cands = match_enum(val, amap)
            if len(cands) != 1:
                findings.append(_struct(
                    "invalid_field_value",
                    f"Obligation {ob.oid}: '{fname}' value {val!r} is "
                    f"{'ambiguous (several values)' if cands else 'not an allowed value'}; "
                    f"allowed: {allowed}.",
                    {"obligation": ob.oid, "field": fname, "value": val, "allowed": allowed},
                    f"Use exactly one of {allowed}.",
                ))
        # weaker-with-bridge requires a named bridge.
        if _fit(ob) == rules.FIT_REQUIRING_BRIDGE:
            bref = ob.fields.get("bridge ref", "")
            if not re.search(rules.ID_BRIDGE, bref):
                findings.append(_struct(
                    "bridge_missing",
                    f"Obligation {ob.oid} has conclusion fit '{rules.FIT_REQUIRING_BRIDGE}' "
                    f"but names no bridge (B-id) in 'bridge ref'.",
                    {"obligation": ob.oid, "bridge ref": bref},
                    "Name the bridge derivation (e.g. B1) and define it in the Proof.",
                ))
    return findings


def check_bridges_defined(obligations, sections) -> list[Finding]:
    """Every bridge referenced by a weaker-with-bridge obligation must appear in the Proof."""
    proof_body = _proof_body(sections)
    defined = set(re.findall(rules.ID_BRIDGE, proof_body))
    findings = []
    for ob in obligations:
        if ob.state == "CLOSED-CITED" and _fit(ob) == rules.FIT_REQUIRING_BRIDGE:
            for bid in re.findall(rules.ID_BRIDGE, ob.fields.get("bridge ref", "")):
                if bid not in defined:
                    findings.append(_struct(
                        "bridge_undefined",
                        f"Obligation {ob.oid} references bridge {bid}, but {bid} is never "
                        f"defined in the Proof.",
                        {"obligation": ob.oid, "bridge": bid},
                        f"Define {bid} in the Proof body or correct the bridge ref.",
                    ))
    return findings


def check_dependency_refs(obligations, sections) -> list[Finding]:
    """O-ids referenced in the Dependency Map must be defined in the ledger."""
    dep_body = _find_section(sections, "dependency", "map")
    if dep_body is None:
        return []
    defined = {ob.oid for ob in obligations}
    referenced = set(re.findall(rules.ID_OBLIGATION, strip_md(dep_body)))
    findings = []
    for oid in sorted(referenced - defined, key=lambda s: int(s[1:])):
        findings.append(_struct(
            "undefined_obligation_ref",
            f"The Dependency Map references {oid}, but no such obligation is defined "
            f"in the Obligation Ledger.",
            {"obligation": oid},
            f"Add {oid} to the ledger or fix the reference.",
        ))
    return findings


def check_status_verification(obligations, status, verification, sections) -> list[Finding]:
    findings = []
    # Unverified-source citation must not coexist with a "Verified" package.
    has_unverified = any(
        ob.state == "CLOSED-CITED" and _source(ob) == rules.SOURCE_STATUS_UNVERIFIED
        for ob in obligations
    )
    if has_unverified and verification in VERIFICATION_PASSING:
        findings.append(_struct(
            "verification_overclaim",
            "A load-bearing CLOSED-CITED obligation carries source-status "
            "'unverified-source', so the package cannot be 'Verified'.",
            {"required_verification": rules.VERIFICATION_CONDITIONAL, "enum_equivalent": "LOCAL_EXCERPT_ONLY"},
            "Lower Verification (e.g. 'Conditionally verified' / LOCAL_EXCERPT_ONLY) until proofcheck/proof-repair inspects the source.",
        ))
    # Provable packages must carry non-empty Verification Checks.
    if status == rules.STATUS_PROVABLE:
        checks = _find_section(sections, "verification", "checks")
        if not checks or not checks.strip():
            findings.append(_struct(
                "verification_checks_blank",
                "Status is PROVABLE AS STATED but the Verification Checks section is missing or empty.",
                {},
                "Record one pass/NA line per Trap Catalogue item.",
            ))
    return findings


def parse_writer_result(sections: dict) -> tuple[Optional[str], bool, list]:
    """Return (canonical writer result or None, present?, findings).

    The field is optional (legacy packages have none); when present it must be
    exactly one value of WRITER_RESULTS.
    """
    body = _find_section(sections, "status")
    if body is None:
        return None, False, []
    for raw in body.splitlines():
        ln = strip_md(_LINE_RE.match(raw).group("rest")).strip()
        if not re.match(r"writer\s+result\b", ln, re.I):
            continue
        val = ln.split(":", 1)[1].strip() if ":" in ln else ""
        cands = match_enum(val, WRITER_MAP)
        if len(cands) == 1:
            return cands[0], True, []
        why = ("names several values (unfilled template?)" if len(cands) > 1 else "is not a recognized value")
        return None, True, [_struct(
            "writer_result_invalid",
            f"Writer result {val!r} {why}; expected one of {WRITER_RESULTS}.",
            {"value": val}, "Use exactly one of: " + " | ".join(WRITER_RESULTS) + ".")]
    return None, False, []


def check_writer_package(writer_result, present, status, verification, obligations) -> list[Finding]:
    """Cross-checks that only apply to a proof-writer package (one with a Writer result line)."""
    findings = []
    if not present:
        return findings
    # A writer can never upgrade verification: only Not checked is allowed.
    if verification is not None and verification != rules.VERIFICATION_NOT_CHECKED:
        findings.append(_struct(
            "writer_self_verified",
            f"A proof-writer package must carry 'Verification: Not checked' but declares {verification!r}.",
            {"verification": verification},
            "Set 'Verification: Not checked'; only an independent reviewer receipt can raise it."))
    blocked = [o.oid for o in obligations if o.state == "BLOCKED"]
    if writer_result == rules.WRITER_RESULT_DRAFTED:
        if blocked:
            findings.append(_struct(
                "writer_result_contradiction",
                "Writer result is DRAFTED_COMPLETE but obligation(s) are BLOCKED: " + ", ".join(blocked) + ".",
                {"blocked": blocked}, "Set 'Writer result: BLOCKED' or close the obligations."))
        if status == rules.STATUS_NOT_JUSTIFIED:
            findings.append(_struct(
                "writer_result_contradiction",
                f"Writer result is DRAFTED_COMPLETE but Status is {rules.STATUS_NOT_JUSTIFIED}.",
                {}, "Use 'Writer result: BLOCKED' for a non-provable outcome."))
    elif writer_result == rules.WRITER_RESULT_BLOCKED:
        if status == rules.STATUS_PROVABLE:
            findings.append(_struct(
                "writer_result_contradiction",
                f"Writer result is BLOCKED but Status is {rules.STATUS_PROVABLE}.",
                {}, "A BLOCKED draft cannot be PROVABLE AS STATED."))
    return findings


def check_ledger_present(ledger_present, has_text, obligations, status) -> list[Finding]:
    findings = []
    if ledger_present and has_text and not obligations:
        findings.append(_struct(
            "ledger_unparsed",
            "The Obligation Ledger has text but no obligation could be parsed "
            "(expected bullets like '- O1 ... CLOSED-LOCAL').",
            {}, "List each obligation as '- O<n> <description> — CLOSED-LOCAL|CLOSED-CITED|BLOCKED' "
                "with indented '- field: value' sub-bullets."))
        return findings
    if status in (rules.STATUS_PROVABLE, rules.STATUS_WEAKEN):
        if not ledger_present:
            findings.append(_struct(
                "ledger_missing",
                "A provable package has no Obligation Ledger section.",
                {},
                "Add the Obligation Ledger; every nontrivial step must be a typed obligation.",
            ))
        elif not obligations:
            findings.append(Finding(
                "ledger_empty", "CANDIDATE",
                "The Obligation Ledger is present but lists no obligations. Confirm the "
                "proof genuinely raises no nontrivial obligation.",
                {}, "If the proof leans on any inequality, mode conversion, or import, list it.",
            ))
    return findings


_ATTR_KEYS = [normalize(k) for k in rules.ATTRIBUTION_KEYS]
_REUSE_KEY = normalize(rules.REUSE_ID_KEY)
_RECALLED_NUMBER_RE = re.compile(rules.RECALLED_NUMBER_RE)
_REGISTER_ID_RE = re.compile(rules.REGISTER_ID_RE)


def _warn(fid, ob, message, evidence=None, fix=None) -> Finding:
    ev = {"obligation": ob.oid, "line": ob.line}
    ev.update(evidence or {})
    return Finding(fid, "WARN", message, ev, fix)


def check_attribution(obligations) -> list[Finding]:
    """WARN-tier: malformed attribution / reuse metadata. Never blocks closure."""
    findings = []
    relations = {normalize(r): r for r in rules.ATTRIBUTION_RELATIONS}
    redirects = {normalize(k): v for k, v in rules.ATTRIBUTION_RELATION_REDIRECTS.items()}
    for ob in obligations:
        present = [k for k in _ATTR_KEYS if k in ob.fields]
        if present:
            if ob.state != rules.ATTRIBUTION_STATE:
                findings.append(_warn(
                    "attribution_misplaced", ob,
                    f"{ob.oid} carries attribution metadata but is {ob.state or 'untyped'}; "
                    f"attribution-candidate belongs only on {rules.ATTRIBUTION_STATE}.",
                    {"state": ob.state},
                    "A cited result is already attributed by its applicability block; drop the trio."))
            missing = [k for k in _ATTR_KEYS if k not in ob.fields or not ob.fields[k].strip()]
            if missing:
                findings.append(_warn(
                    "attribution_incomplete", ob,
                    f"{ob.oid} has an incomplete attribution block; missing or empty: {', '.join(missing)}.",
                    {"missing": missing},
                    "Give all three: attribution-candidate, source-hint (UNKNOWN allowed), relation."))
            rel = ob.fields.get(normalize("relation"), "").strip()
            # The ledger parser folds an unindented trailing line (e.g. a stray
            # "Lemmas: ..." note after the last obligation) into the last field, so
            # accept a valid first token; only the leading value is the relation.
            if rel and normalize(rel) not in relations and normalize(rel.split()[0]) not in relations:
                hint = redirects.get(normalize(rel)) or f"Use one of {rules.ATTRIBUTION_RELATIONS}."
                findings.append(_warn(
                    "attribution_relation_invalid", ob,
                    f"{ob.oid} relation {rel!r} is not one of {rules.ATTRIBUTION_RELATIONS}.",
                    {"value": rel}, hint))
            hint_val = ob.fields.get(normalize("source-hint"), "")
            m = _RECALLED_NUMBER_RE.search(hint_val)
            if m:
                findings.append(_warn(
                    "attribution_recalled_number", ob,
                    f"{ob.oid} source-hint states a theorem number ({m.group(0)!r}) from recall.",
                    {"source_hint": hint_val},
                    "Keep source-hint to author/year/result name; the number is checked at assembly."))
        rid = ob.fields.get(_REUSE_KEY, "").strip()
        if _REUSE_KEY in ob.fields and not _REGISTER_ID_RE.match(rid):
            findings.append(_warn(
                "reuse_id_malformed", ob,
                f"{ob.oid} reuse-id {rid!r} is not a shared-intermediate register ID like 'SI-2'.",
                {"value": rid},
                "Copy the ID from PROOF_ARCHITECTURE.md; never mint one in the package."))
    return findings


_HEDGE_RES = [
    (label, re.compile(r"(?<![\w-])(?:" + body + r")(?![\w-])", re.I))
    for label, body in rules.HEDGE_PATTERNS
]


def check_hedges(sections, proof_line0: int = 1) -> list[Finding]:
    """Advisory: every occurrence of a hedge phrase in the proof body, with line number."""
    proof_body = _proof_body(sections)
    if not proof_body:
        return []
    findings = []
    hits = []
    for label, rx in _HEDGE_RES:
        for m in rx.finditer(proof_body):
            hits.append((m.start(), label, m))
    hits.sort(key=lambda h: h[0])
    for pos, label, m in hits:
        line = proof_line0 + proof_body.count("\n", 0, pos)
        snippet = proof_body[max(0, pos - 30): m.end() + 30].replace("\n", " ")
        findings.append(Finding(
            "hedge_phrase", "CANDIDATE",
            f"Possible gap-hiding phrase in the Proof (line {line}): '{m.group(0)}'.",
            {"phrase": label, "matched": m.group(0), "line": line, "context": snippet.strip()},
            "Replace with an explicit derivation, a CLOSED-CITED obligation, or remove.",
        ))
    return findings


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def _read_lf(p: Path) -> bytes:
    return p.read_bytes().replace(b"\r\n", b"\n")


def compute_rules_digest() -> str:
    """sha256 over the script body plus the rules file, both CRLF -> LF normalized."""
    h = hashlib.sha256()
    for p in (Path(__file__).resolve(), HERE / "proof_gap_scan_rules.py"):
        h.update(_read_lf(p) if p.exists() else b"unknown")
        h.update(b"\0")
    return h.hexdigest()[:16]


def run_scan(args) -> tuple[list[Finding], dict]:
    proof_path = Path(args.proof).resolve()
    if not proof_path.exists():
        raise FileNotFoundError(f"Proof package not found: {proof_path}")
    text = proof_path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    sections, lines0 = split_sections_ex(text)

    status, verification, status_findings = parse_status(sections)
    ledger_name = next((n for n in sections if "obligation" in n and "ledger" in n), None)
    obligations, ledger_present, has_text = parse_obligations(
        sections, lines0.get(ledger_name, 1) if ledger_name else 1)

    writer_result, writer_present, writer_findings = parse_writer_result(sections)
    findings: list[Finding] = list(status_findings) + writer_findings
    findings += check_ledger_present(ledger_present, has_text, obligations, status)
    findings += check_obligations(obligations, status)
    findings += check_bridges_defined(obligations, sections)
    findings += check_dependency_refs(obligations, sections)
    findings += check_status_verification(obligations, status, verification, sections)
    findings += check_writer_package(writer_result, writer_present, status, verification, obligations)
    findings += check_attribution(obligations)
    pn = _proof_name(sections)
    findings += check_hedges(sections, lines0.get(pn, 1) if pn else 1)

    context = {
        "script_version": SCRIPT_VERSION,
        "rules_version": rules.RULES_VERSION,
        "rules_digest": compute_rules_digest(),
        "status": status or "(unparsed)",
        "verification": verification or "(unparsed)",
        "writer_result": writer_result or ("(unparsed)" if writer_present else None),
        "enum_warnings": list(ENUM_WARNINGS),
        "obligation_count": len(obligations),
        "blocked_count": sum(1 for o in obligations if o.state == "BLOCKED"),
    }
    return findings, context


def _summarize(findings) -> dict:
    out = {"STRUCTURAL-INCOMPLETE": 0, "WARN": 0, "CANDIDATE": 0, "INFO": 0}
    for f in findings:
        out[f.status] = out.get(f.status, 0) + 1
    return out


def render_json(findings, context) -> str:
    return json.dumps({
        "provenance": context,
        "findings": [asdict(f) for f in findings],
        "summary": _summarize(findings),
    }, indent=2, ensure_ascii=False)


def render_markdown(findings, context) -> str:
    s = _summarize(findings)
    lines = ["# Proof Gap Scan", ""]
    lines.append(f"- Script version: `{context['script_version']}`")
    lines.append(f"- Rules version: `{context['rules_version']}`")
    lines.append(f"- Rules digest: `{context['rules_digest']}`")
    lines.append(f"- Parsed status: `{context['status']}` / verification `{context['verification']}`")
    if context.get("writer_result"):
        lines.append(f"- Writer result: `{context['writer_result']}`")
    for w in context.get("enum_warnings", []):
        lines.append(f"- WARN: {w}")
    lines.append(f"- Obligations: {context['obligation_count']} (BLOCKED: {context['blocked_count']})")
    lines.append("")
    lines.append("## Summary")
    lines.append(f"- STRUCTURAL-INCOMPLETE (blocks provable status): {s['STRUCTURAL-INCOMPLETE']}")
    lines.append(f"- WARN (malformed attribution metadata; fix before paper assembly): {s['WARN']}")
    lines.append(f"- CANDIDATE (advisory, review): {s['CANDIDATE']}")
    lines.append("")
    lines.append("> This linter checks closure, not correctness. A clean scan does not "
                 "certify the mathematics.")
    lines.append("")
    if findings:
        lines.append("## Findings")
        lines.append("")
        for f in findings:
            lines.append(f"### `{f.id}` [{f.status}]")
            lines.append("")
            lines.append(f.message)
            if f.evidence:
                lines.append("")
                for k, v in f.evidence.items():
                    lines.append(f"- `{k}`: {v}")
            if f.fix_hint:
                lines.append("")
                lines.append(f"Fix: {f.fix_hint}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    parser = argparse.ArgumentParser(description="Structural completeness linter for a PROOF_PACKAGE.md.")
    parser.add_argument("--proof", required=True, help="Path to the proof package markdown.")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--md-out", default=None)
    args = parser.parse_args(argv)      # usage errors exit 2 via argparse

    try:
        findings, context = run_scan(args)
        md = render_markdown(findings, context)
        if args.md_out:
            Path(args.md_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.md_out).write_text(md, encoding="utf-8")
        if args.json_out:
            Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json_out).write_text(render_json(findings, context), encoding="utf-8")
        if not args.md_out and not args.json_out:
            print(md)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    for w in ENUM_WARNINGS:
        print(f"WARN: {w}", file=sys.stderr)
    structural = sum(1 for f in findings if f.status == "STRUCTURAL-INCOMPLETE")
    return 1 if structural else 0


if __name__ == "__main__":
    sys.exit(main())
