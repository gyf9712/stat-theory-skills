"""
skill_lint.py - structural lint for SKILL.md files. Repo-agnostic.  (v2)

Guards the defect classes that have actually bitten this project, all invisible until a
skill is run from its INSTALLED location:

1. **Unresolvable file references** (backticked `path.md` / `path.py` and markdown links
   `[x](path)`). Resolution tries three roots, in order: the skill's own directory, the
   skills root, then the shared dirs (stat-shared-references AND shared-references).
   A reference is a FAIL only when
     * it begins with ``../`` or names a known shared-dir prefix and resolves nowhere,
     * it resolves only through a shared dir (missing ``../`` prefix),
     * its first directory exists inside the skill itself but the file does not, or
     * its first directory is in --fail-dirs (default: tools, stat-theory-skills).
   Other unresolved dir-prefixed paths (runtime output dirs, repo-root-relative paths of
   a different repo) are WARN ``unresolved_relative``; --ignore-dirs silences a dir.
   References inside fenced code blocks are downgraded to WARN.

2. **Control characters** (a non-raw string turned ``\\theta`` into TAB, ``\\alpha`` into
   BEL, ``\\ref`` into CR ...). Lines are split on "\\n" only (never splitlines, which
   also splits on form feed and hides defects). Also the heuristic ``mangled_escape``:
   a line that STARTS with ``ef{``, ``abel{``, ``ewcommand`` ... is a LaTeX escape whose
   backslash+letter was swallowed.

Exit codes
----------
    0 : no FAIL findings (or, with --baseline, no FAIL absent from the baseline)
    1 : at least one FAIL finding (or new FAIL vs baseline)
    2 : runtime / usage error

Usage
-----
    uv run python skill_lint.py --skills-dir C:/Users/me/.claude/skills --profile stat
    uv run python skill_lint.py --skills-dir ... --only "proof*,stat-*"
    uv run python skill_lint.py --skills-dir ... --baseline skill_lint_baseline.json
    uv run python skill_lint.py --skills-dir ... --write-baseline skill_lint_baseline.json
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

SCRIPT_VERSION = "2.0.0"

SHARED_DIR_NAMES = ("stat-shared-references", "shared-references")
PROFILES = {"stat": ["stat-*", "proof*", "theory-*", "stat2agent"]}
DEFAULT_FAIL_DIRS = ("tools", "stat-theory-skills")
SKIP_DIR_NAMES = {".git", "node_modules", "__pycache__", "_plans", "tests", "fixtures"}

# Backticked path-like references to a .md or .py companion file.
REF_RE = re.compile(r"`((?:\.{1,2}/)*[A-Za-z0-9_][A-Za-z0-9._/-]*\.(?:md|py))`")
# Markdown inline link target: [text](target "title")
MDLINK_RE = re.compile(r"\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")

# Artifacts a skill CREATES rather than reads; absence is expected, not a defect.
OUTPUT_ARTIFACT_RE = re.compile(
    r"^(?:[A-Z][A-Z0-9_]*\.md|.*_(?:log|plan|report|matrix|ledger|lock)\.md|"
    r"papers/.*|audit/.*|simulation/.*|\d+_[a-z]+/.*|.*\.lock\.md)$"
)

# \x00-\x08, \x0b, \x0c, \x0e-\x1f plus TAB (a mangled \t...) ; CR counts only mid-line.
CONTROL_NAMES = {0: "NUL", 7: "BEL", 8: "BACKSPACE", 9: "TAB", 11: "VT", 12: "FORMFEED",
                 13: "CR"}
CONTROL_RE = re.compile(r"[\x00-\x09\x0b\x0c\x0d\x0e-\x1f]")

# Lines that START with the tail of a LaTeX command whose "\<letter>" was swallowed.
MANGLED_RE = re.compile(
    r"^(?:ef\{|abel\{|ewcommand\b|oindent\b|ight\b|rac\{|egin\{|ext\{)")

# A hard-coded count in a HEADING is a maintenance trap (see git history: "## 19 Common
# Failure Patterns" over a list that had grown to 29).
COUNT_IN_HEADING_RE = re.compile(r"^#{1,4}\s+(\d+)\s+[A-Z]")

FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


@dataclass
class Finding:
    id: str
    status: str
    message: str
    evidence: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        e = self.evidence
        what = e.get("ref") or e.get("target") or f"L{e.get('line', '')}"
        return f"{self.id}|{e.get('path') or e.get('skill', '')}|{what}"


def read_text_exact(path: Path) -> str:
    """Decode without newline translation (read_text would turn a lone CR into LF and
    hide the very defect we look for)."""
    b = path.read_bytes()
    if b.startswith(b"\xef\xbb\xbf"):
        b = b[3:]
    return b.decode("utf-8", errors="replace")


def _default_shared_dirs(skills_root: Path, shared_root: Path | None,
                         install_root: Path | None) -> list[Path]:
    out: list[Path] = []
    cands = [shared_root] if shared_root else []
    for base in (skills_root, skills_root.parent, install_root):
        if base is None:
            continue
        for n in SHARED_DIR_NAMES:
            cands.append(base / n)
    for c in cands:
        if c is not None and c.is_dir() and c.resolve() not in [o.resolve() for o in out]:
            out.append(c)
    return out


def _resolve(ref: str, skill_dir: Path, skills_root: Path, install_root: Path | None,
             shared_dirs: list[Path], known_prefixes: set[str]):
    """Return (state, suggested) with state in
    ok | prefix_needed | unresolved_dotdot | unresolved_shared_prefix | unresolved_dir |
    unresolved_bare."""
    if ref.startswith("../"):
        rest = ref
        while rest.startswith("../"):
            rest = rest[3:]
        if (skill_dir / ref).resolve().exists():
            return "ok", None
        if (skills_root / rest).exists():
            return "ok", None
        if install_root and (install_root / rest).exists():
            return "ok", None
        for d in shared_dirs:
            if rest.startswith(d.name + "/") and (d / rest[len(d.name) + 1:]).exists():
                return "ok", None
        return "unresolved_dotdot", None

    ref = re.sub(r"^(?:\./)+", "", ref)
    if (skill_dir / ref).exists() or (skills_root / ref).exists():
        return "ok", None
    first = ref.split("/")[0] if "/" in ref else None
    # Only a shared dir can still resolve it, and that needs a '../' prefix.
    for d in shared_dirs:
        if ref.startswith(d.name + "/") and (d / ref[len(d.name) + 1:]).exists():
            return "prefix_needed", "../" + ref
    if first is None:
        return "unresolved_bare", None
    if first in known_prefixes:
        return "unresolved_shared_prefix", None
    for d in shared_dirs:
        if (d / ref).exists():
            return "prefix_needed", f"../{d.name}/{ref}"
    return "unresolved_dir", None


def lint_skill(skill_md: Path, shared_names: set[str], install_root: Path | None,
               shared_dir_name: str = "stat-shared-references",
               shared_root: Path | None = None, *,
               skills_root: Path | None = None,
               shared_dirs: list[Path] | None = None,
               ignore_dirs=(), fail_dirs=DEFAULT_FAIL_DIRS,
               label: str | None = None) -> list[Finding]:
    out: list[Finding] = []
    skill_md = Path(skill_md)
    skill_dir = skill_md.parent
    skills_root = Path(skills_root) if skills_root else skill_dir.parent
    if shared_dirs is None:
        shared_dirs = _default_shared_dirs(skills_root, shared_root, install_root)
    known_prefixes = set(SHARED_DIR_NAMES) | {shared_dir_name} | {d.name for d in shared_dirs}
    ignore_dirs = set(ignore_dirs)
    fail_dirs = set(fail_dirs)
    name = label or skill_dir.name
    base_ev = {"skill": skill_dir.name, "path": name}

    raw = read_text_exact(skill_md)
    lines = raw.split("\n")          # never splitlines(): it also splits on \x0c etc.

    in_fence = None
    prev_line = ""
    for i, line in enumerate(lines, 1):
        if line.endswith("\r"):
            line = line[:-1]          # CRLF terminator; any other CR stays visible
        fm = FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if in_fence is None:
                in_fence = marker
                prev_line = line
                continue
            # a closing fence: same char, at least as long, nothing after it
            if (marker[0] == in_fence[0] and len(marker) >= len(in_fence)
                    and set(line.strip()) == {marker[0]}):
                in_fence = None
                prev_line = line
                continue
        fenced = in_fence is not None

        # ---- count in heading
        m = COUNT_IN_HEADING_RE.match(line)
        if m and not fenced:
            out.append(Finding("count_in_heading", "WARN",
                f"{name}:{i} hard-codes a count ({m.group(1)}) in a heading. "
                f"Counts drift as the list grows; prefer no number, or verify it.",
                {**base_ev, "line": i, "count": m.group(1)}))

        # ---- control characters (reported even inside fences)
        seen = set()
        for cm in CONTROL_RE.finditer(line):
            code = ord(cm.group(0))
            if code in seen:
                continue
            seen.add(code)
            cname = CONTROL_NAMES.get(code, f"0x{code:02x}")
            out.append(Finding("control_character", "FAIL",
                f"{cname} at {name}:{i} - usually a mangled LaTeX escape from a "
                f"non-raw string edit.",
                {**base_ev, "line": i, "char": cname, "text": line.strip()[:90]}))

        # ---- mangled escape heuristic
        if MANGLED_RE.match(line):
            out.append(Finding("mangled_escape", "FAIL",
                f"{name}:{i} starts with {line[:12]!r}: a LaTeX backslash escape "
                f"(e.g. \\ref, \\label) was probably swallowed as CR/BEL/TAB.",
                {**base_ev, "line": i, "text": line.strip()[:90],
                 "prev_line_ends": prev_line[-12:]}))

        # ---- references
        hits: list[tuple[str, str]] = []
        for rm in REF_RE.finditer(line):
            hits.append(("ref", rm.group(1)))
        no_code = re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), line)
        for lm in MDLINK_RE.finditer(no_code):
            t = lm.group(1)
            if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", t) or t.startswith(("#", "/")):
                continue
            t = t.split("#")[0]
            t = re.sub(r"%20", " ", t)
            if t:
                hits.append(("link", t))
        for kind, ref in hits:
            out += _check_ref(kind, ref, i, fenced, name, base_ev, skill_dir, skills_root,
                              install_root, shared_dirs, known_prefixes, shared_names,
                              ignore_dirs, fail_dirs)
        prev_line = line
    return out


def _check_ref(kind, ref, line_no, fenced, name, base_ev, skill_dir, skills_root,
               install_root, shared_dirs, known_prefixes, shared_names, ignore_dirs,
               fail_dirs) -> list[Finding]:
    ev = {**base_ev, "ref": ref, "line": line_no}
    if fenced:
        ev["in_code_fence"] = True

    def mk(fid, status, msg, **extra):
        if fenced and status == "FAIL":
            status = "WARN"
        return [Finding(fid, status, msg, {**ev, **extra})]

    if kind == "link":
        # Markdown link: resolve relative to the skill dir only (that is how a viewer
        # resolves it); a link to a missing file is a defect.
        if (skill_dir / ref).exists() or (skills_root / ref).exists():
            return []
        if ref.endswith("/") and (skill_dir / ref).is_dir():
            return []
        return mk("md_link_broken", "FAIL",
                  f"{name}:{line_no} markdown link target {ref!r} does not exist.")

    if OUTPUT_ARTIFACT_RE.match(ref) and not ref.startswith("../"):
        # an artifact the skill writes - but still fine if it exists; nothing to say
        return []
    state, suggested = _resolve(ref, skill_dir, skills_root, install_root, shared_dirs,
                                known_prefixes)
    if state == "ok":
        return []
    if state == "unresolved_dotdot":
        return mk("unresolvable_reference", "FAIL",
                  f"{name}:{line_no} references {ref!r}, which resolves to nothing in "
                  f"the installed layout.")
    if state == "prefix_needed":
        extra = {"suggested": suggested} if suggested else {}
        return mk("missing_parent_prefix", "FAIL",
                  f"{name}:{line_no} references {ref!r} without '../'. A skill lives one "
                  f"level below the shared directory, so this path does not resolve "
                  f"once installed.", **extra)
    if state == "unresolved_shared_prefix":
        return mk("unresolvable_reference", "FAIL",
                  f"{name}:{line_no} references {ref!r}, which names a shared directory "
                  f"but the file exists in none of them.")
    if state == "unresolved_dir":
        first = ref.split("/")[0]
        if first in ignore_dirs:
            return []
        if first in fail_dirs or (skill_dir / first).is_dir():
            why = ("its directory exists in the skill but the file does not"
                   if (skill_dir / first).is_dir() else f"{first}/ is a checked directory")
            return mk("unresolvable_reference", "FAIL",
                      f"{name}:{line_no} references {ref!r}, which does not exist "
                      f"({why}).")
        return mk("unresolved_relative", "WARN",
                  f"{name}:{line_no} references {ref!r}, which does not resolve from the "
                  f"skill dir, skills root or shared dirs (runtime output or a path in "
                  f"another repo?).")
    # unresolved bare filename
    if ref.split("/")[-1] in shared_names:
        return mk("bare_shared_filename", "WARN",
                  f"{name}:{line_no} names {ref!r} without a path. Fine in prose if the "
                  f"full path appears elsewhere in the skill; otherwise give the path.")
    return []


def discover_skills(skills_dir: Path) -> list[Path]:
    found = []
    for p in skills_dir.rglob("SKILL.md"):
        rel = p.relative_to(skills_dir)
        if any(part in SKIP_DIR_NAMES or part.startswith(".") for part in rel.parts[:-1]):
            continue
        found.append(p)
    return sorted(found)


def matches_only(rel_parts: tuple[str, ...], patterns: list[str]) -> bool:
    if not patterns:
        return True
    rel = "/".join(rel_parts)
    cands = {rel_parts[0], rel_parts[-1], rel}
    return any(fnmatch.fnmatch(c, pat) for pat in patterns for c in cands)


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Structural lint for SKILL.md files.")
    ap.add_argument("--skills-dir", required=True,
                    help="Directory containing <name>/SKILL.md subdirectories "
                         "(nested SKILL.md files are scanned too).")
    ap.add_argument("--shared-dir", default=None,
                    help="Primary shared-references directory (default: auto-detected).")
    ap.add_argument("--install-root", default=None,
                    help="Optional installed skills root, for cross-repo references.")
    ap.add_argument("--only", default=None,
                    help='Comma-separated glob filter on skill names, e.g. "proof*,stat-*".')
    ap.add_argument("--profile", default=None, choices=sorted(PROFILES),
                    help="Preset --only filter (stat = stat-*, proof*, theory-*, stat2agent).")
    ap.add_argument("--ignore-dirs", default="",
                    help="Comma-separated first path components whose unresolved "
                         "references are silently ignored (default: none; they are WARN).")
    ap.add_argument("--fail-dirs", default=",".join(DEFAULT_FAIL_DIRS),
                    help="Comma-separated first path components whose unresolved "
                         "references are FAIL (default: %(default)s).")
    ap.add_argument("--baseline", default=None,
                    help="JSON allow-list of known FAIL keys; exit 1 only on FAILs not in it.")
    ap.add_argument("--write-baseline", default=None,
                    help="Write the current FAIL keys to this file as a baseline.")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)

    try:
        skills_dir = Path(args.skills_dir).resolve()
        if not skills_dir.is_dir():
            raise FileNotFoundError(f"skills dir not found: {skills_dir}")
        install_root = Path(args.install_root).resolve() if args.install_root else None
        shared = Path(args.shared_dir).resolve() if args.shared_dir else None
        if args.shared_dir and not shared.is_dir():
            raise FileNotFoundError(f"shared dir not found: {shared}")
        shared_dirs = _default_shared_dirs(skills_dir, shared, install_root)
        shared_names = {p.name for d in shared_dirs for p in d.rglob("*") if p.is_file()}
        patterns = [x.strip() for x in (args.only or "").split(",") if x.strip()]
        if args.profile:
            patterns += PROFILES[args.profile]
        ignore_dirs = [x.strip() for x in args.ignore_dirs.split(",") if x.strip()]
        fail_dirs = [x.strip() for x in args.fail_dirs.split(",") if x.strip()]
        baseline = None
        if args.baseline:
            bp = Path(args.baseline)
            if not bp.is_file():
                raise FileNotFoundError(f"baseline not found: {bp}")
            data = json.loads(bp.read_text(encoding="utf-8-sig"))
            baseline = set(data["fail_ids"] if isinstance(data, dict) else data)

        findings: list[Finding] = []
        skills = []
        for s in discover_skills(skills_dir):
            rel = s.relative_to(skills_dir).parts[:-1]
            if not rel or not matches_only(rel, patterns):
                continue
            skills.append(s)
            findings += lint_skill(s, shared_names, install_root,
                                   shared_dirs[0].name if shared_dirs else "stat-shared-references",
                                   shared_dirs[0] if shared_dirs else None,
                                   skills_root=skills_dir, shared_dirs=shared_dirs,
                                   ignore_dirs=ignore_dirs, fail_dirs=fail_dirs,
                                   label="/".join(rel))

        fail_keys = sorted({f.key for f in findings if f.status == "FAIL"})
        new_fails = [k for k in fail_keys if baseline is not None and k not in baseline]
        payload = {"provenance": {"script_version": SCRIPT_VERSION,
                                  "skills_dir": str(skills_dir),
                                  "skills_checked": len(skills),
                                  "only": patterns, "baseline": args.baseline},
                   "findings": [{**asdict(f), "key": f.key} for f in findings],
                   "summary": {"FAIL": sum(1 for f in findings if f.status == "FAIL"),
                               "WARN": sum(1 for f in findings if f.status == "WARN")}}
        if baseline is not None:
            payload["baseline"] = {"new_fail": new_fails,
                                   "fixed_since_baseline": sorted(baseline - set(fail_keys))}
        if args.write_baseline:
            Path(args.write_baseline).parent.mkdir(parents=True, exist_ok=True)
            Path(args.write_baseline).write_text(json.dumps(
                {"script_version": SCRIPT_VERSION, "skills_dir": str(skills_dir),
                 "only": patterns, "fail_ids": fail_keys}, indent=2), encoding="utf-8")
        out = json.dumps(payload, indent=2, ensure_ascii=False)
        if args.json_out:
            Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json_out).write_text(out, encoding="utf-8")
        else:
            print(out)
        if baseline is not None:
            return 1 if new_fails else 0
        return 1 if fail_keys else 0
    except (FileNotFoundError, KeyError, json.JSONDecodeError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # runtime error is distinct from findings
        print(f"ERROR: unexpected {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
