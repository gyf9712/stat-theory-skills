"""
proof_architecture_check.py — reconcile PROOF_ARCHITECTURE.md against proof packages.

The register (format: ../proof-architecture-register.md) decides, before drafting,
which known results the paper cites versus re-proves with attribution, and which
intermediates shared by several results become named lemmas. This script checks
that the register is well formed, that it agrees with the proof packages, and
(at --stage draft) that every decision has been made. It never judges whether a
decision is good.

Finding tiers
-------------
  FAIL  mechanical and decidable; exit code 1.
        Always: malformed register (no or several register tables, bad /
        duplicate ID, KR-/SI- prefix not matching Kind, unknown Kind,
        Disposition outside its Kind, INLINE/NOT_SAME without Reason,
        IMPORT/REPROVE_ATTRIBUTED without Lock site), a Sources entry that is
        malformed / names a missing package or obligation / appears in two rows,
        an attribution-candidate owned by a non-known-result row, a package
        `reuse-id` that names no row, a non-shared-intermediate row, or a row
        whose Sources omit that obligation; with --lock, a Lock site absent
        from the lock or carrying the wrong purpose. A duplicated ID's
        references are not checked until the ID is unique.
        --stage draft only: PENDING rows, rows without Sources, a missing
        Location, an attribution-candidate no row resolves, malformed
        attribution metadata.
        Follow-through (consequence pass): Main Results table (ID MR-n | Main
        result | Planned role | TeX label) and Result Follow-Through table
        (Result | Kind | Claim | Disposition | Reason | Location). Always FAIL:
        bad/duplicate MR ID, unknown Result, Kind or Disposition outside its
        enum, duplicate (result, kind), NONE without Reason, INCLUDE without
        Claim. Draft only: no Main Results table, a missing (result, kind)
        decision, PENDING, INCLUDE without Location, no TeX label.
        Cells: a pipe escaped as \\| or inside `code` or $math$ is content.
  WARN  mechanical, not blocking: a shared-intermediate row with fewer than two
        consumers.
  INFO  the draft-only checks, reported at --stage plan.

Package-set completeness: packages are DISCOVERED under --packages-root
(default: the register's directory), so an omitted package cannot hide an
unresolved candidate.

Usage
-----
    python proof_architecture_check.py --register PROOF_ARCHITECTURE.md --stage plan
    python proof_architecture_check.py --register PROOF_ARCHITECTURE.md --stage draft \
        --lock papers/<project>/cited_results.lock.md

Exit codes: 0 no FAIL; 1 at least one FAIL; 2 usage or I/O error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import proof_architecture_check_rules as rules  # noqa: E402
import proof_gap_scan as pgs  # noqa: E402

SCRIPT_VERSION = "1.2.0"

_ID_RE = re.compile(rules.ID_RE)
_SOURCE_RE = re.compile(rules.SOURCE_RE)


@dataclass
class Finding:
    id: str
    status: str          # FAIL | WARN | INFO
    message: str
    evidence: dict = field(default_factory=dict)


@dataclass
class Row:
    line: int
    cells: dict


def _norm_col(s: str) -> str:
    return re.sub(r"[\s_-]+", " ", s.strip().strip("*`").lower()).strip()


def _cell(s: str) -> str:
    return s.strip().strip("`").strip()


def _empty(s: str) -> bool:
    return _cell(s).lower() in rules.EMPTY_CELLS


def _split_row(line: str) -> list:
    """Split a Markdown table row on cell pipes only: a pipe escaped as \\|, or
    inside a backtick code span or a $...$ math span (e.g. $|x|$), is content."""
    body = line.strip()
    cells, cur, i, code, math = [], [], 0, False, False
    first_sep = last_sep = None          # positions of pipes actually used as separators
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body) and body[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "`" and not math:
            code = not code
        elif ch == "$" and not code:
            math = not math
        if ch == "|" and not code and not math:
            cells.append("".join(cur))
            cur = []
            first_sep = i if first_sep is None else first_sep
            last_sep = i
        else:
            cur.append(ch)
        i += 1
    cells.append("".join(cur))
    if first_sep == 0:
        cells = cells[1:]
    if last_sep is not None and last_sep == len(body) - 1 and cells:
        cells = cells[:-1]
    return [c.strip() for c in cells]


def _is_separator(cells: list) -> bool:
    return all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in cells if c.strip())


def parse_table(text: str, required: list) -> tuple[Optional[list], list, int]:
    """First Markdown table whose header holds every required column.
    Returns (rows or None, missing-columns of the best candidate header,
    number of tables that match)."""
    lines = text.splitlines()
    best_missing = list(required)
    first_rows, matches = None, 0
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith("|"):
            i += 1
            continue
        header = [_norm_col(c) for c in _split_row(lines[i])]
        missing = [c for c in required if c not in header]
        if len(missing) < len(best_missing):
            best_missing = missing
        j = i + 1
        rows = []
        while j < len(lines) and lines[j].lstrip().startswith("|"):
            cells = _split_row(lines[j])
            if not _is_separator(cells):
                rows.append(Row(j + 1, {h: (cells[k] if k < len(cells) else "")
                                        for k, h in enumerate(header)}))
            j += 1
        if not missing:
            matches += 1
            if first_rows is None:
                first_rows = rows
        i = j
    return first_rows, ([] if first_rows is not None else best_missing), matches


def _key(p: Path) -> str:
    return os.path.normcase(str(p.resolve()))


def discover_packages(root: Path) -> list:
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in rules.SKIP_DIRS]
        for fn in filenames:
            low = fn.lower()
            if low.startswith(rules.PACKAGE_PREFIX) and low.endswith(".md"):
                found.append(Path(dirpath) / fn)
    return sorted(found)


def load_package(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    obligations, _, _ = pgs.parse_obligations(pgs.split_sections(text))
    return {o.oid: o for o in obligations}


def parse_lock(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    rows, _, _ = parse_table(text, ["citation site", "citation purpose"])
    out: dict = {}
    for r in rows or []:
        site = _cell(r.cells.get("citation site", ""))
        if site:
            out.setdefault(site, set()).add(_cell(r.cells.get("citation purpose", "")))
    return out


def check_follow_through(text: str, fail, draft_only) -> None:
    """Main Results + Result Follow-Through tables (the consequence pass)."""
    mains, _, n_main = parse_table(text, rules.MAIN_COLUMNS)
    if mains is None:
        draft_only("main_results_missing",
                   "No Main Results table (ID | Main result | Planned role | TeX label); "
                   "the follow-through pass is not recorded.")
        return
    if n_main > 1:
        fail("main_results_ambiguous", f"{n_main} Main Results tables; keep exactly one.")
        return
    if not mains:
        draft_only("main_results_empty", "The Main Results table has no rows; list every main result.")
        return
    main_ids: list = []
    for r in mains:
        c = {k: _cell(v) for k, v in r.cells.items()}
        mid = c["id"]
        if not re.match(rules.MAIN_ID_RE, mid):
            fail("main_id_malformed", f"Main result ID {mid!r} is not like 'MR-1'.", line=r.line)
        elif mid in main_ids:
            fail("main_id_duplicate", f"Main result ID {mid} appears twice.", line=r.line)
        else:
            main_ids.append(mid)
        if _empty(c["tex label"]):
            draft_only("main_label_missing", f"{mid}: no TeX label planned.", line=r.line)
    follow, _, n_follow = parse_table(text, rules.FOLLOW_COLUMNS)
    if n_follow > 1:
        fail("follow_through_ambiguous", f"{n_follow} Result Follow-Through tables; keep exactly one.")
        return
    seen: set = set()
    for r in follow or []:
        c = {k: _cell(v) for k, v in r.cells.items()}
        res, kind, disp = c["result"], c["kind"].lower(), c["disposition"].upper()
        where = {"result": res, "kind": kind, "line": r.line}
        if res not in main_ids:
            fail("follow_result_unknown", f"Follow-through row names {res!r}, not a Main Results ID.", **where)
        if kind not in rules.FOLLOW_KINDS:
            fail("follow_kind_invalid", f"{res}: Kind {c['kind']!r} is not one of {rules.FOLLOW_KINDS}.", **where)
        if disp not in rules.FOLLOW_DISPOSITIONS:
            fail("follow_disposition_invalid",
                 f"{res}/{kind}: Disposition {c['disposition']!r} is not one of {rules.FOLLOW_DISPOSITIONS}.", **where)
        if (res, kind) in seen:
            fail("follow_duplicate", f"{res}/{kind} has more than one row.", **where)
        seen.add((res, kind))
        if disp == "NONE" and _empty(c["reason"]):
            fail("follow_reason_missing", f"{res}/{kind}: NONE needs a Reason.", **where)
        if disp == "INCLUDE":
            if _empty(c["claim"]):
                fail("follow_claim_missing", f"{res}/{kind}: INCLUDE needs the Claim.", **where)
            if _empty(c["location"]):
                draft_only("follow_location_missing", f"{res}/{kind}: INCLUDE has no Location.", **where)
        if disp == rules.PENDING:
            draft_only("follow_pending", f"{res}/{kind}: still PENDING.", **where)
    for mid in main_ids:
        gaps = [k for k in rules.FOLLOW_KINDS if (mid, k) not in seen]
        if gaps:
            draft_only("follow_through_missing",
                       f"{mid}: no follow-through decision for {gaps}.", result=mid, kinds=gaps)


def run_check(register: Path, stage: str, packages_root: Optional[Path] = None,
              lock: Optional[Path] = None) -> tuple[list, dict]:
    findings: list = []
    draft = stage == "draft"

    def fail(fid, msg, **ev):
        findings.append(Finding(fid, "FAIL", msg, ev))

    def draft_only(fid, msg, **ev):
        findings.append(Finding(fid, "FAIL" if draft else "INFO", msg, ev))

    reg_dir = register.resolve().parent
    reg_text = register.read_text(encoding="utf-8-sig", errors="replace")
    check_follow_through(reg_text, fail, draft_only)
    rows, missing, n_tables = parse_table(reg_text, rules.REQUIRED_COLUMNS)
    if rows is None:
        fail("register_table_missing",
             f"No register table with columns {rules.REQUIRED_COLUMNS}; closest header lacks {missing}.")
        return findings, {"rows": 0, "packages": 0}
    if n_tables > 1:
        fail("register_table_ambiguous",
             f"{n_tables} tables carry the register columns; keep exactly one.")
        return findings, {"rows": 0, "packages": 0}

    root = (packages_root or reg_dir).resolve()
    pkg_paths = discover_packages(root)
    packages = {_key(p): (p, load_package(p)) for p in pkg_paths}
    lock_sites = parse_lock(lock) if lock else None

    ids_seen = [_cell(r.cells.get("id", "")) for r in rows]
    duplicates = {i for i in ids_seen if i and ids_seen.count(i) > 1}
    by_id: dict = {}                 # unique, well-formed IDs only
    source_owner: dict = {}          # (pkg key, oid) -> row id
    unowned_pairs: set = set()       # sources named by rows whose ID is bad or duplicated
    for r in rows:
        c = {k: _cell(v) for k, v in r.cells.items()}
        rid, kind, disp = c["id"], c["kind"].lower(), c["disposition"].upper()
        where = {"row_id": rid or "(blank)", "line": r.line}
        if not _ID_RE.match(rid):
            fail("id_malformed", f"Register ID {rid!r} is not like 'KR-1' / 'SI-2'.", **where)
        elif rid in duplicates:
            fail("id_duplicate", f"Register ID {rid} appears more than once; its ownership "
                 "and reuse references are not checked until it is unique.", **where)
        else:
            by_id[rid] = (kind, c)
        if kind in rules.KIND_PREFIX and _ID_RE.match(rid) and not rid.startswith(rules.KIND_PREFIX[kind] + "-"):
            fail("id_prefix_mismatch", f"{rid}: a {kind} row must use the {rules.KIND_PREFIX[kind]}- prefix.", **where)
        if kind not in rules.DISPOSITIONS:
            fail("kind_invalid", f"{rid}: Kind {c['kind']!r} is not one of {list(rules.DISPOSITIONS)}.", **where)
        elif disp not in rules.DISPOSITIONS[kind]:
            fail("disposition_invalid",
                 f"{rid}: Disposition {c['disposition']!r} is not allowed for {kind} "
                 f"(allowed: {rules.DISPOSITIONS[kind]}; free text goes in Reason).", **where)
        if disp in rules.REASON_REQUIRED and _empty(c["reason"]):
            fail("reason_missing", f"{rid}: {disp} needs a Reason.", **where)
        if disp in rules.LOCK_PURPOSE:
            site = c["lock site"]
            if _empty(site):
                fail("lock_site_missing", f"{rid}: {disp} needs a Lock site in cited_results.lock.md.", **where)
            elif lock_sites is not None:
                want = rules.LOCK_PURPOSE[disp]
                if site not in lock_sites:
                    fail("lock_site_absent", f"{rid}: Lock site {site!r} is not in the lock file.", **where)
                elif not want & lock_sites[site]:
                    fail("lock_purpose_mismatch",
                         f"{rid}: Lock site {site!r} has purpose {sorted(lock_sites[site])}, "
                         f"but {disp} requires one of {sorted(want)}.", **where)
                elif len(want & lock_sites[site]) > 1:
                    findings.append(Finding(
                        "lock_purpose_ambiguous", "WARN",
                        f"{rid}: Lock site {site!r} carries {sorted(want & lock_sites[site])}; record which "
                        "one this use invokes, since the verification floor differs.", where))
        if disp == rules.PENDING:
            draft_only("pending_row", f"{rid}: still PENDING.", **where)
        if disp in rules.LOCATION_REQUIRED_AT_DRAFT and _empty(c["location"]):
            draft_only("location_missing", f"{rid}: {disp} has no Location in the paper.", **where)
        if kind == "shared-intermediate":
            consumers = [x for x in re.split(r"[,;]", c["consumers"]) if not _empty(x)]
            if len(consumers) < rules.MIN_SHARED_CONSUMERS:
                findings.append(Finding(
                    "single_consumer", "WARN",
                    f"{rid}: a shared-intermediate with {len(consumers)} consumer(s); "
                    "re-type it or list its consumers.", where))
        srcs = [s.strip() for s in c["sources"].split(",") if not _empty(s)]
        if not srcs:
            draft_only("sources_missing", f"{rid}: no Sources (package#O-id) yet.", **where)
        for src in srcs:
            m = _SOURCE_RE.match(src)
            if not m:
                fail("source_malformed", f"{rid}: Sources entry {src!r} is not '<path>#O<k>'.", **where)
                continue
            p = reg_dir / m.group("path").strip()
            k = _key(p)
            if k not in packages:
                if p.exists():
                    packages[k] = (p, load_package(p))
                else:
                    fail("source_package_missing", f"{rid}: package {m.group('path')!r} not found.", **where)
                    continue
            if m.group("oid") not in packages[k][1]:
                fail("source_obligation_missing",
                     f"{rid}: {m.group('oid')} is not in the ledger of {m.group('path')!r}.", **where)
                continue
            pair = (k, m.group("oid"))
            if rid in duplicates or not _ID_RE.match(rid):
                unowned_pairs.add(pair)  # ownership is undefined until the ID is fixed
                continue
            if pair in source_owner and source_owner[pair] != rid:
                fail("source_duplicate", f"{src} is assigned to both {source_owner[pair]} and {rid}.", **where)
            source_owner.setdefault(pair, rid)

    attr_keys = [pgs.normalize(x) for x in pgs.rules.ATTRIBUTION_KEYS]
    reuse_key = pgs.normalize(pgs.rules.REUSE_ID_KEY)
    for k, (p, obs) in sorted(packages.items()):
        rel = os.path.relpath(p, reg_dir).replace(os.sep, "/")
        for f in pgs.check_attribution(list(obs.values())):
            draft_only("attribution_metadata_malformed",
                       f"{rel}: {f.message}", package=rel, scan_id=f.id)
        for oid, ob in obs.items():
            ev = {"package": rel, "obligation": oid}
            if any(a in ob.fields for a in attr_keys) and (k, oid) not in unowned_pairs:
                owner = source_owner.get((k, oid))
                if owner is None:
                    draft_only("unregistered_attribution_candidate",
                               f"{rel}#{oid} carries an attribution-candidate that no register row resolves.", **ev)
                elif by_id.get(owner, ("",))[0] != "known-result":
                    fail("attribution_candidate_wrong_kind",
                         f"{rel}#{oid} is an attribution-candidate but its row {owner} is not a known-result.", **ev)
            rid = ob.fields.get(reuse_key, "").strip()
            if rid and _ID_RE.match(rid) and rid not in duplicates:
                if rid not in by_id:
                    fail("reuse_id_unknown", f"{rel}#{oid}: reuse-id {rid} names no register row.", **ev)
                elif by_id[rid][0] != "shared-intermediate":
                    fail("reuse_id_wrong_kind", f"{rel}#{oid}: reuse-id {rid} is a {by_id[rid][0]} row.", **ev)
                elif source_owner.get((k, oid)) != rid:
                    fail("reuse_id_not_in_sources",
                         f"{rel}#{oid}: reuse-id {rid}, but row {rid}'s Sources omit {rel}#{oid}.", **ev)

    context = {"script_version": SCRIPT_VERSION, "rules_version": rules.RULES_VERSION,
               "stage": stage, "register": str(register), "packages_root": str(root),
               "rows": len(rows), "packages": len(packages),
               "lock": str(lock) if lock else None}
    return findings, context


def render_markdown(findings, ctx) -> str:
    n = {t: sum(1 for f in findings if f.status == t) for t in ("FAIL", "WARN", "INFO")}
    out = ["# Proof Architecture Check", "",
           f"- Script `{ctx.get('script_version', SCRIPT_VERSION)}`, rules `{rules.RULES_VERSION}`, "
           f"stage `{ctx.get('stage')}`",
           f"- Register rows: {ctx.get('rows', 0)}; packages: {ctx.get('packages', 0)}; "
           f"lock: {ctx.get('lock') or 'not given'}",
           f"- FAIL: {n['FAIL']}  WARN: {n['WARN']}  INFO: {n['INFO']}", "",
           "> Checks that decisions exist and agree with the packages, not that they are good.", ""]
    for f in findings:
        out.append(f"- [{f.status}] `{f.id}` {f.message}")
    return "\n".join(out).rstrip() + "\n"


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="Reconcile PROOF_ARCHITECTURE.md with proof packages.")
    ap.add_argument("--register", required=True)
    ap.add_argument("--stage", required=True, choices=["plan", "draft"])
    ap.add_argument("--packages-root", default=None,
                    help="Directory searched recursively for proof_package*.md (default: register's dir).")
    ap.add_argument("--lock", default=None, help="cited_results.lock.md to cross-check Lock sites.")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)
    try:
        reg = Path(args.register)
        if not reg.exists():
            raise FileNotFoundError(f"Register not found: {reg}")
        lock = Path(args.lock) if args.lock else None
        if lock and not lock.exists():
            raise FileNotFoundError(f"Lock file not found: {lock}")
        findings, ctx = run_check(reg, args.stage,
                                  Path(args.packages_root) if args.packages_root else None, lock)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(render_markdown(findings, ctx))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(
            {"context": ctx, "findings": [asdict(f) for f in findings]}, indent=2, ensure_ascii=False),
            encoding="utf-8")
    return 1 if any(f.status == "FAIL" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
