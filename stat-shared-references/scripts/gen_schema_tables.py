"""
gen_schema_tables.py - regenerate the enum and artifact tables in proof-audit-schema.md.

The single source of truth is JSON:
    stat-shared-references/enums.json            (enumerations)
    stat-shared-references/artifact-paths.json   (logical artifact name -> path)

The schema document keeps hand-written prose; every table that mirrors JSON sits
between marker comments and is overwritten by this script:

    <!-- BEGIN GENERATED:name -->
    ...
    <!-- END GENERATED:name -->

Never edit text between the markers by hand. Run after any change to either JSON file.

Usage
-----
    uv run python gen_schema_tables.py                 # rewrite proof-audit-schema.md in place
    uv run python gen_schema_tables.py --check         # exit 1 if the file is out of date (writes nothing)
    uv run python gen_schema_tables.py --json          # machine-readable result on stdout

Exit codes: 0 up to date / rewritten, 1 --check found a stale block, 2 runtime error
(missing marker pair, unreadable JSON, unknown block).

The file's line-ending style (LF or CRLF) is preserved.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                      # stat-shared-references
DEFAULT_ENUMS = ROOT / "enums.json"
DEFAULT_PATHS = ROOT / "artifact-paths.json"
DEFAULT_TARGET = ROOT / "proof-audit-schema.md"

# enum keys that are never rendered as a list of values (long prose / internal)
SKIP_KEYS = {"_doc", "schema_version", "review_objectives", "prompt_forbidden_phrases", "prompt_forbidden_patterns",
             "env_aliases"}

# block name -> ordered enum keys rendered in that block (absent keys are skipped silently)
ENUM_BLOCKS = {
    "enum_classification": [
        "severity", "axis_a", "axis_b", "responsibility", "issue_state", "open_issue_states",
        "disposition", "confidence", "issue_categories_known",
    ],
    "enum_verification": [
        "local_check_status", "local_check_passing_status", "local_check_sketch_class", "local_check_step_status",
        "dropped_term_disposition", "unit_verification_status", "writer_result", "verification_status",
        "verification_satisfying_pass", "paper_citation_max_verification", "evidence_ref_types",
        "evidence_ref_types_available", "waiver_receipt_kind", "claim_status",
        "verification_requires_evidence",
        "input_provenance", "result_verdict", "global_verdict", "factcheck_verdict", "assurance",
        "supplement_mode",
    ],
    "enum_review": [
        "review_role", "role_objective", "review_call_state", "review_blocking_states", "review_error_codes",
        "review_blocking_error_codes", "review_trace_status", "review_providers", "review_state_changing_roles",
        "review_unit_roles",
        "review_reviewer_verdict", "review_acceptance", "review_fixed", "review_legacy_accepted_models", "review_legacy_accepted_reasoning",
        "review_legacy_accepted_pins",
        "workflow_state",
    ],
    "enum_evidence": [
        "evidence_kind", "s0s1_allowed_evidence_kind", "evidence_exactness", "evidence_status",
        "numeric_mode", "exact_numeric_modes",
    ],
    "enum_units": [
        "theorem_kinds", "auditable_kinds", "main_result_kinds", "inventory_kinds", "dependency_edge_type",
        "snapshot_kind",
    ],
}
SPECIAL_BLOCKS = ["severity_matrix", "severity_legacy", "exit_codes", "enum_other", "cli_reference",
                  "artifact_paths", "artifact_authority", "init_dirs"]
ALL_BLOCKS = list(ENUM_BLOCKS) + SPECIAL_BLOCKS


def _md(s) -> str:
    return str(s).replace("|", "\\|")


def _fmt_value(v) -> str:
    if isinstance(v, list):
        return ", ".join(f"`{_md(x)}`" for x in v) if v else "(empty)"
    if isinstance(v, dict):
        return "; ".join(f"`{_md(k)}` = `{_md(x)}`" for k, x in v.items())
    return f"`{_md(v)}`"


def _kv_table(enums: dict, keys: list, header: str = "enum key") -> str:
    rows = [f"| {header} | values |", "|---|---|"]
    n = 0
    for k in keys:
        if k in enums and k not in SKIP_KEYS and not k.startswith("_"):
            rows.append(f"| `{k}` | {_fmt_value(enums[k])} |")
            n += 1
    if n == 0:
        rows.append("| (none) | (none) |")
    return "\n".join(rows)


def render_block(name: str, enums: dict, paths: dict) -> str:
    if name in ENUM_BLOCKS:
        return _kv_table(enums, ENUM_BLOCKS[name])
    if name == "severity_matrix":
        axis_b = enums.get("axis_b", [])
        rows = ["| Axis A \\ Axis B | " + " | ".join(f"`{b}`" for b in axis_b) + " |",
                "|---|" + "---|" * len(axis_b)]
        for a in enums.get("axis_a", []):
            cells = [enums.get("severity_matrix", {}).get(a, {}).get(b, "-") for b in axis_b]
            rows.append(f"| `{a}` | " + " | ".join(f"`{c}`" for c in cells) + " |")
        return "\n".join(rows)
    if name == "severity_legacy":
        rows = ["| Canonical | Legacy proof-checker label | Legacy proof_index label |", "|---|---|---|"]
        leg = enums.get("legacy_severity_export", {})
        mech = {v: k for k, v in enums.get("mechanical_severity_to_s", {}).items()}
        for s in enums.get("severity", []):
            rows.append(f"| `{s}` | `{leg.get(s, '-')}` | `{mech.get(s, '-')}` |")
        return "\n".join(rows)
    if name == "exit_codes":
        rows = ["| name | code |", "|---|---|"]
        for k, v in enums.get("exit_codes", {}).items():
            rows.append(f"| `{k}` | `{v}` |")
        return "\n".join(rows)
    if name == "enum_other":
        used = {k for ks in ENUM_BLOCKS.values() for k in ks}
        used |= {"severity_matrix", "legacy_severity_export", "mechanical_severity_to_s", "exit_codes"}
        other = [k for k in enums if k not in used and k not in SKIP_KEYS and not k.startswith("_")]
        return _kv_table(enums, other)
    if name == "cli_reference":
        return _cli_reference()
    if name == "artifact_paths":
        auth = set(paths.get("authority", []))
        init = set(paths.get("dirs_created_by_init", []))
        rows = ["| logical key | path (relative to the paper workspace) | CLI-only authority | created by `init` |",
                "|---|---|---|---|"]
        for k, v in paths.get("paths", {}).items():
            rows.append(f"| `{k}` | `{_md(v)}` | {'yes' if k in auth else ''} | {'dir' if k in init else ''} |")
        return "\n".join(rows)
    if name == "artifact_authority":
        return "Authority keys (written only through the CLI): " + _fmt_value(paths.get("authority", []))
    if name == "init_dirs":
        return ("`init` creates exactly these directory keys: " + _fmt_value(paths.get("dirs_created_by_init", []))
                + ". Every other directory is created on demand by the command that first writes into it.")
    raise KeyError(name)


def _cli_reference() -> str:
    """One row per CLI subcommand, derived from the argparse parser (so the table cannot drift from `--help`)."""
    import argparse as _ap
    sys.dont_write_bytecode = True
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    from proofaudit import cli  # noqa: WPS433
    parser = cli.build_parser()
    rows = ["| subcommand | options (`*` required; default in parentheses) | purpose |", "|---|---|---|"]
    for action in parser._actions:
        if not isinstance(action, _ap._SubParsersAction):
            continue
        helps = {a.dest: (a.help or "") for a in action._choices_actions}
        for name, sp in action.choices.items():
            opts = []
            for a in sp._actions:
                if not a.option_strings or isinstance(a, _ap._HelpAction):
                    if a.option_strings == [] and a.dest not in ("help",) and a.dest != "cmd":
                        opts.append(f"`{a.dest}`" + (" (" + "|".join(map(str, a.choices)) + ")" if a.choices else ""))
                    continue
                flag = max(a.option_strings, key=len)
                if flag in ("--workspace", "--json", "--anchor"):
                    continue
                txt = f"`{flag}`" + ("*" if getattr(a, "required", False) else "")
                if a.default not in (None, False, "", _ap.SUPPRESS):
                    txt += f" (`{_md(a.default)}`)"
                opts.append(txt)
            purpose = _md(" ".join((helps.get(name) or sp.description or "").split()))
            rows.append(f"| `{name}` | {', '.join(opts) if opts else '-'} | {purpose} |")
    rows.append("")
    rows.append("Every workspace subcommand also takes `--workspace ABS` (required), `--json` and `--anchor ABS` "
                "(or env `PROOFAUDIT_ANCHOR`).")
    return "\n".join(rows)


_MARK = r"<!--\s*{kind}\s+GENERATED:{name}\s*-->"


def _find_pairs(text: str) -> list:
    """All (name, begin_match, end_match) pairs; raises ValueError on malformed markers."""
    begins = list(re.finditer(r"<!--\s*BEGIN GENERATED:([A-Za-z0-9_]+)\s*-->", text))
    out = []
    for b in begins:
        name = b.group(1)
        e = re.search(_MARK.format(kind="END", name=re.escape(name)), text[b.end():])
        if not e:
            raise ValueError(f"BEGIN GENERATED:{name} has no matching END marker")
        out.append((name, b, b.end(), b.end() + e.start(), b.end() + e.end()))
    return out


def regenerate(text: str, enums: dict, paths: dict) -> tuple[str, list, list]:
    """Return (new_text, changed_block_names, all_block_names). Text must be LF-normalized."""
    pairs = _find_pairs(text)
    seen: set = set()
    for name, *_ in pairs:
        if name not in ALL_BLOCKS:
            raise ValueError(f"unknown generated block '{name}' (known: {', '.join(ALL_BLOCKS)})")
        if name in seen:
            raise ValueError(f"generated block '{name}' appears twice")
        seen.add(name)
    changed: list = []
    out = []
    pos = 0
    for name, _b, body_start, body_end, end_close in pairs:
        out.append(text[pos:body_start])
        body = "\n" + render_block(name, enums, paths) + "\n"
        if text[body_start:body_end] != body:
            changed.append(name)
        out.append(body)
        pos = body_end
    out.append(text[pos:])
    return "".join(out), changed, [p[0] for p in pairs]


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="Regenerate enum/artifact tables in proof-audit-schema.md.")
    ap.add_argument("--target", default=str(DEFAULT_TARGET), help="markdown file with GENERATED markers")
    ap.add_argument("--enums", default=str(DEFAULT_ENUMS))
    ap.add_argument("--paths", default=str(DEFAULT_PATHS))
    ap.add_argument("--check", action="store_true", help="do not write; exit 1 if any block is stale")
    ap.add_argument("--json", action="store_true", help="print a JSON result")
    args = ap.parse_args(argv)
    try:
        enums = load_json(Path(args.enums))
        paths = load_json(Path(args.paths))
        target = Path(args.target)
        raw = target.read_bytes()
        crlf = b"\r\n" in raw
        text = raw.decode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8").replace("\r\n", "\n")
        new_text, changed, blocks = regenerate(text, enums, paths)
        missing = [b for b in ALL_BLOCKS if b not in blocks]
        result = {"target": str(target), "blocks": blocks, "changed": changed,
                  "blocks_not_in_document": missing, "written": False,
                  "enums_schema_version": enums.get("schema_version"),
                  "paths_schema_version": paths.get("schema_version")}
        if changed and not args.check:
            out = new_text.replace("\n", "\r\n") if crlf else new_text
            target.write_bytes(out.encode("utf-8"))
            result["written"] = True
        code = 1 if (args.check and changed) else 0
    except Exception as exc:  # noqa: BLE001
        msg = f"ERROR: {type(exc).__name__}: {exc}"
        if args.json:
            print(json.dumps({"ok": False, "error": msg}))
        else:
            print(msg, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"ok": code == 0, **result}, indent=2))
    else:
        state = "STALE" if (args.check and changed) else ("rewritten" if result["written"] else "up to date")
        print(f"{target.name}: {state}; blocks={len(blocks)} changed={changed or 'none'}")
        if missing:
            print(f"note: blocks not present in the document: {', '.join(missing)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
