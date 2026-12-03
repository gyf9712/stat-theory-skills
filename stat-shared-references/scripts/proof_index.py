"""
proof_index.py — mechanical proof-architecture indexer for statistics papers.

Replaces the bash/grep indexing prose in proofcheck Step 1 (Bootstrap) and
Pass 0 (Indexing). Purely mechanical: it builds the inventory and the
dependency graph that the human/model then reasons over. It makes no
judgment about proof correctness.

What it produces
----------------
- Reference mode (single-file vs two-file), driven ONLY by an explicit
  --supplement path. A filename heuristic may emit an INFO hint, nothing more.
- Theorem-like-environment inventory with label, kind, source file and line.
  Environment names are read from \\newtheorem / \\newtheorem* / \\declaretheorem
  (aliases such as thm/lem/prop/cor/defn are handled; starred forms too).
- Proof attribution: each proof block is attached to the result it proves,
  (1) from its optional title  \\begin{proof}[Proof of Theorem~\\ref{X}],
  (2) else the single not-yet-proved theorem/lemma/proposition/corollary in
      the window since the previous proof,
  (3) else, if exactly one not-yet-proved result remains in the project, that
      one (INFO attribution_inferred),
  otherwise a WARN attribution_ambiguous (it never guesses).
- Dependency edges: `depends_on` (refs the proof USES) versus `mentions`
  (refs in prose such as "is only needed later in Theorem~\\ref{..}" or in
  the proof title). Only depends_on feeds the cycle check.
- Topological layers (Kahn's algorithm) with cycle detection.
- Cross-reference integrity: undefined refs (comma lists, \\cref, \\hyperref,
  \\crefrange all checked per target) and cross-file leaks.
- \\input / \\include are followed (main-file dir first, then the including
  file's dir); a missing file is a WARN, never silent; every unit and finding
  reports its TRUE source file and line.

What it does NOT do
-------------------
- It does not verify any proof, classify strategy, or decide severity.

Exit codes
----------
    0 : indexed cleanly, no FAIL-level finding
    1 : at least one FAIL-level finding (dependency cycle, undefined ref, ...)
    2 : usage or runtime error (missing --main / --supplement, I/O error, ...)

Usage
-----
    uv run python proof_index.py --main paper.tex \\
        --supplement supplement.tex \\
        --supplement-mode separate-self-contained \\
        --json-out audit/proof_index.json \\
        --md-out audit/PROOF_INDEX.md \\
        --freeze-statements audit/statements.json
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import proof_index_rules as rules  # noqa: E402

SCRIPT_VERSION = "1.2.0"

FREEZE_SCHEMA = "proof_index.statements/1"

_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^}]+)\}")
_ENV_TOK_RE = re.compile(r"\\(begin|end)\s*\{([^}\n]+)\}")
_LABEL_RE = re.compile(r"\\label\s*\{([^}]+)\}")
_REF_RE = re.compile(
    r"\\(?:ref|eqref|cref|Cref|autoref|nameref|vref|Vref|labelcref|labelcpageref|"
    r"pageref|cpageref|Cpageref)\*?\s*\{([^}]*)\}"
)
_RANGE_RE = re.compile(r"\\[cC]refrange\*?\s*\{([^}]*)\}\s*\{([^}]*)\}")
_HYPER_RE = re.compile(r"\\hyperref\s*\[([^\]]*)\]")
_NEWTHM_RE = re.compile(
    r"\\(?:sp)?newtheorem(\*?)\s*\{([^}]+)\}\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}"
)
_ALIASTHM_RE = re.compile(r"\\newaliastheorem\s*\{([^}]+)\}\s*\{([^}]+)\}")
_DECLTHM_RE = re.compile(
    r"\\declaretheorem(?![A-Za-z])\s*(?:\[((?:[^\[\]{}]|\{[^{}]*\})*)\])?\s*\{([^}]+)\}"
)


class UsageError(Exception):
    """Invocation problem; maps to exit code 2."""


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class ProofUnit:
    env_type: str          # canonical kind: theorem, lemma, ...
    label: Optional[str]   # first \label OWNED by the environment, if any
    line: int              # line of \begin in its TRUE source file
    summary: str           # first ~80 chars of the statement
    depends_on: list = field(default_factory=list)  # labels its proof USES
    mentions: list = field(default_factory=list)    # labels its proof only mentions
    env_name: str = ""     # environment name as written (thm, lem, theorem*, ...)
    file: str = ""         # true source file (relative to the main file's dir)
    source: str = "main"   # "main" | "supplement"
    line_end: int = 0      # line of \end in its true source file
    starred: bool = False
    proof_attribution: list = field(default_factory=list)  # how proofs were attached


@dataclass
class Finding:
    id: str
    kind: str       # always "mechanical"
    status: str     # PASS | FAIL | WARN | INFO
    severity: str   # CRITICAL | HIGH | MEDIUM | LOW
    message: str
    evidence: dict = field(default_factory=dict)
    fix_hint: Optional[str] = None


def _finding(fid, status, severity, message, evidence=None, fix_hint=None) -> Finding:
    return Finding(id=fid, kind="mechanical", status=status, severity=severity,
                   message=message, evidence=evidence or {}, fix_hint=fix_hint)


@dataclass
class Span:
    name: str
    start: int
    tok_end: int
    body_end: int = 0
    end: int = 0
    closed: bool = False
    labels: list = field(default_factory=list)   # [(label, pos)] owned directly


@dataclass
class Doc:
    role: str
    root: Path
    text: str
    line_starts: list
    origins: list          # per flat line: (display_file, line_no)
    spans: list = field(default_factory=list)
    files: list = field(default_factory=list)    # display names of all files read

    def origin(self, pos: int) -> tuple:
        idx = bisect.bisect_right(self.line_starts, pos) - 1
        if idx < 0:
            idx = 0
        return self.origins[idx]


# ---------------------------------------------------------------------------
# Source reading (strict encoding, follows \input / \include)
# ---------------------------------------------------------------------------

def strip_comment(line: str) -> str:
    """Remove a trailing LaTeX comment, respecting \\%, \\\\% and \\verb|..|."""
    i, n = 0, len(line)
    out = []
    while i < n:
        c = line[i]
        if c == "\\":
            if line.startswith("\\verb", i):
                j = i + 5
                if j < n and line[j] == "*":
                    j += 1
                if j < n and not line[j].isalpha() and not line[j].isspace():
                    k = line.find(line[j], j + 1)
                    if k != -1:
                        out.append(line[i:k + 1])
                        i = k + 1
                        continue
            out.append(line[i:i + 2])
            i += 2
            continue
        if c == "%":
            break
        out.append(c)
        i += 1
    return "".join(out)


class SourceReader:
    def __init__(self, root_dir: Path, display_base: Path):
        self.root_dir = root_dir
        self.display_base = display_base
        self.findings: list[Finding] = []

    def display(self, p: Path) -> str:
        try:
            return os.path.relpath(str(p), str(self.display_base)).replace("\\", "/")
        except ValueError:
            return str(p).replace("\\", "/")

    def decode(self, path: Path) -> str:
        data = path.read_bytes()
        name = self.display(path)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = data.decode("gb18030")
                self.findings.append(_finding(
                    "encoding_fallback", "WARN", "MEDIUM",
                    f"{name} is not valid UTF-8; decoded as gb18030.",
                    {"file": name, "encoding": "gb18030"},
                    "Re-save the file as UTF-8 so results do not depend on this guess."))
            except UnicodeDecodeError:
                text = data.decode("utf-8", errors="replace")
                self.findings.append(_finding(
                    "encoding_fallback", "WARN", "HIGH",
                    f"{name} is neither UTF-8 nor gb18030; undecodable bytes were replaced.",
                    {"file": name, "encoding": "utf-8-replace"},
                    "Re-save the file as UTF-8."))
        bad = text.count("\ufffd")
        if bad:
            self.findings.append(_finding(
                "replacement_chars", "WARN", "MEDIUM",
                f"{name} contains {bad} U+FFFD replacement character(s); text was already corrupted.",
                {"file": name, "count": bad},
                "Recover the original text; statements containing U+FFFD cannot be trusted."))
        return text.replace("\r\n", "\n").replace("\r", "\n")

    def _resolve_input(self, name: str, host: Path) -> Optional[Path]:
        bases = [self.root_dir]
        if host.parent != self.root_dir:
            bases.append(host.parent)
        for base in bases:
            cands = [base / name]
            if not name.endswith(".tex"):
                cands.append(base / (name + ".tex"))
            for c in cands:
                if c.is_file():
                    return c.resolve()
        return None

    def expand(self, path: Path, stack: tuple, seen_files: list) -> list:
        """Return flat [(text_line, display_file, lineno)] with \\input inlined."""
        path = path.resolve()
        disp = self.display(path)
        if disp not in seen_files:
            seen_files.append(disp)
        text = self.decode(path)
        out = []
        for ln, raw in enumerate(text.split("\n"), 1):
            s = strip_comment(raw)
            ms = list(_INPUT_RE.finditer(s))
            if not ms:
                out.append((s, disp, ln))
                continue
            last = 0
            for m in ms:
                out.append((s[last:m.start()], disp, ln))
                name = m.group(1).strip()
                if "#" in name:
                    last = m.end()
                    continue
                target = self._resolve_input(name, path)
                if target is None:
                    self.findings.append(_finding(
                        "input_not_found", "WARN", "MEDIUM",
                        f"{disp}:{ln} \\input/\\include{{{name}}} could not be resolved "
                        f"(tried the main-file directory, then the including file's directory).",
                        {"file": disp, "line": ln, "name": name},
                        "Check the path; unresolved inputs hide theorems and proofs from the index."))
                elif target in stack:
                    self.findings.append(_finding(
                        "input_cycle", "WARN", "MEDIUM",
                        f"{disp}:{ln} \\input{{{name}}} would include a file already being read.",
                        {"file": disp, "line": ln, "name": name}))
                else:
                    out.extend(self.expand(target, stack + (path,), seen_files))
                last = m.end()
            out.append((s[last:], disp, ln))
        return out

    def build_doc(self, role: str, path: Path) -> Doc:
        seen: list = []
        flat = self.expand(path, (), seen)
        starts, pos = [], 0
        for t, _, _ in flat:
            starts.append(pos)
            pos += len(t) + 1
        text = "\n".join(t for t, _, _ in flat)
        return Doc(role=role, root=path, text=text, line_starts=starts,
                   origins=[(f, l) for _, f, l in flat], files=seen)


def read_tex_source(path: Path, _seen: Optional[set] = None) -> str:
    """Backward-compatible helper: flattened, comment-stripped source text."""
    path = Path(path)
    if not path.exists():
        return ""
    r = SourceReader(path.resolve().parent, path.resolve().parent)
    return r.build_doc("main", path).text


# ---------------------------------------------------------------------------
# Environment parsing
# ---------------------------------------------------------------------------

def parse_spans(text: str) -> list:
    """All \\begin..\\end environments (properly nested) with directly-owned labels."""
    events = []
    for m in _ENV_TOK_RE.finditer(text):
        events.append((m.start(), 0, m))
    for m in _LABEL_RE.finditer(text):
        events.append((m.start(), 1, m))
    events.sort(key=lambda e: (e[0], e[1]))
    spans, stack = [], []
    for pos, typ, m in events:
        if typ == 1:
            if stack:
                stack[-1].labels.append((m.group(1).strip(), pos))
            continue
        name = m.group(2).strip()
        if m.group(1) == "begin":
            sp = Span(name=name, start=pos, tok_end=m.end())
            spans.append(sp)
            stack.append(sp)
        else:
            idx = None
            for k in range(len(stack) - 1, -1, -1):
                if stack[k].name == name:
                    idx = k
                    break
            if idx is None:
                continue
            for sp in stack[idx + 1:]:
                sp.closed = False
                sp.body_end = sp.end = pos
            sp = stack[idx]
            sp.closed, sp.body_end, sp.end = True, pos, m.end()
            del stack[idx:]
    for sp in stack:
        sp.closed, sp.body_end, sp.end = False, len(text), len(text)
    return spans


def parse_opt_arg(text: str, i: int, limit: int) -> tuple:
    """Optional [..] argument starting at/after i. Returns (content|None, next_index)."""
    j = i
    while j < limit and text[j] in " \t\n":
        j += 1
    if j < limit and text[j] == "[":
        depth_b = depth_c = 0
        k = j
        while k < limit:
            c = text[k]
            if c == "\\":
                k += 2
                continue
            if c == "{":
                depth_c += 1
            elif c == "}":
                depth_c -= 1
            elif depth_c == 0 and c == "[":
                depth_b += 1
            elif depth_c == 0 and c == "]":
                depth_b -= 1
                if depth_b == 0:
                    return text[j + 1:k], k + 1
            k += 1
    return None, i


def resolve_kind(title: Optional[str], envname: str) -> Optional[str]:
    """Map a theorem title / environment name to a canonical kind (or None)."""
    aliases = rules.KIND_ALIASES
    if title:
        for w in re.findall(r"[A-Za-z]+", title.lower()):
            if w in aliases:
                return aliases[w]
            if w.endswith("s") and w[:-1] in aliases:
                return aliases[w[:-1]]
    base = envname.rstrip("*").strip().lower()
    if base in aliases:
        return aliases[base]
    for w in re.findall(r"[a-z]+", base):
        if w in aliases and w == base:
            return aliases[w]
    for pre in sorted(rules.PREFIX_ALIASES, key=len, reverse=True):
        if base.startswith(pre) and re.match(rules.PREFIX_REMAINDER_RE, envname.rstrip("*")[len(pre):]):
            return aliases[pre]
    return None


def build_registry(docs: list, reader_findings: list, line_of) -> dict:
    """env name -> kind (None = declared but unrecognised). Built-in aliases first."""
    reg: dict = {}
    for alias, kind in rules.KIND_ALIASES.items():
        reg[alias] = kind
    unknown = {}
    for di, doc in enumerate(docs):
        t = doc.text
        for m in _NEWTHM_RE.finditer(t):
            name, title = m.group(2).strip(), m.group(3)
            kind = resolve_kind(title, name)
            reg[name] = kind
            if kind is None:
                unknown[(di, name)] = (m.start(), title)
        for m in _ALIASTHM_RE.finditer(t):
            name, orig = m.group(1).strip(), m.group(2).strip()
            kind = reg.get(orig) or resolve_kind(None, orig)
            reg[name] = kind
            if kind is None:
                unknown[(di, name)] = (m.start(), orig)
        for m in _DECLTHM_RE.finditer(t):
            opts, names = m.group(1) or "", m.group(2)
            nm = re.search(r"\bname\s*=\s*(\{[^{}]*\}|[^,\]]+)", opts)
            title = nm.group(1).strip("{} ") if nm else None
            for name in (n.strip() for n in names.split(",") if n.strip()):
                kind = resolve_kind(title, name)
                reg[name] = kind
                if kind is None:
                    unknown[(di, name)] = (m.start(), title)
    for (di, name), (pos, title) in unknown.items():
        f, ln = docs[di].origin(pos)
        reader_findings.append(_finding(
            "unknown_theorem_env", "WARN", "LOW",
            f"{f}:{ln} theorem-like environment '{name}' (title {title!r}) is not a recognised "
            f"kind; its instances are NOT indexed.",
            {"file": f, "line": ln, "env_name": name, "title": title},
            "Add a recognised title (Theorem/Lemma/...) or extend KIND_ALIASES in proof_index_rules.py."))
    return reg


# ---------------------------------------------------------------------------
# References
# ---------------------------------------------------------------------------

def _split_keys(s: str) -> list:
    out = []
    for k in s.split(","):
        k = k.strip()
        if k and "#" not in k and "\\" not in k:
            out.append(k)
    return out


def iter_refs(text: str, lo: int = 0, hi: Optional[int] = None) -> list:
    """All (pos, target) label references in text[lo:hi], comma lists split."""
    if hi is None:
        hi = len(text)
    out = []
    for m in _REF_RE.finditer(text, lo, hi):
        for k in _split_keys(m.group(1)):
            out.append((m.start(), k))
    for m in _RANGE_RE.finditer(text, lo, hi):
        for k in _split_keys(m.group(1)) + _split_keys(m.group(2)):
            out.append((m.start(), k))
    for m in _HYPER_RE.finditer(text, lo, hi):
        for k in _split_keys(m.group(1)):
            out.append((m.start(), k))
    out.sort(key=lambda x: x[0])
    return out


def all_labels(source: str) -> set:
    return {m.group(1).strip() for m in _LABEL_RE.finditer(source)}


_SENT_END = re.compile(r"[.;:?!](?=\s)")


def is_mention(text: str, pos: int, lo: int, hi: int) -> bool:
    before = text[max(lo, pos - 200):pos]
    cuts = list(_SENT_END.finditer(before))
    if cuts:
        before = before[cuts[-1].end():]
    after = text[pos:min(hi, pos + 300)]
    m = _SENT_END.search(after)
    if m:
        if after[m.start()] == "?":
            # A rhetorical question ("special case of X? No; we do not use it.")
            # continues into the next clause.
            end = m
            for _ in range(2):
                nxt = _SENT_END.search(after, end.end())
                if nxt is None:
                    end = None
                    break
                end = nxt
            after = after if end is None else after[:end.start()]
        else:
            after = after[:m.start()]
    for pat in rules.MENTION_BEFORE_PATTERNS:
        if re.search(pat, before, re.I):
            return True
    sentence = before + after
    for pat in rules.MENTION_SENTENCE_PATTERNS:
        if re.search(pat, sentence, re.I):
            return True
    return False


# ---------------------------------------------------------------------------
# Unit indexing
# ---------------------------------------------------------------------------

@dataclass
class UnitRec:
    unit: ProofUnit
    doc_idx: int
    span: Span
    kind: str
    body: str


def index_units(doc: Doc, doc_idx: int, registry: dict, findings: list) -> list:
    recs = []
    for sp in doc.spans:
        base = sp.name.rstrip("*")
        kind = registry.get(sp.name, registry.get(base))
        if kind is None or sp.name in ("proof",):
            continue
        if kind not in rules.THEOREM_ENVIRONMENTS:
            continue
        f, line = doc.origin(sp.start)
        _, line_end = doc.origin(max(sp.body_end, sp.start))
        body = doc.text[sp.tok_end:sp.body_end]
        label = sp.labels[0][0] if sp.labels else None
        opt, after = parse_opt_arg(doc.text, sp.tok_end, sp.body_end)
        summ_src = doc.text[after:sp.body_end] if opt is not None else body
        summ_src = re.sub(r"\\label\s*\{[^}]+\}", "", summ_src)
        summary = re.sub(r"\s+", " ", summ_src).strip()[:80]
        if not sp.closed:
            findings.append(_finding(
                "unclosed_environment", "WARN", "MEDIUM",
                f"{f}:{line} \\begin{{{sp.name}}} has no matching \\end.",
                {"file": f, "line": line, "env_name": sp.name}))
        unit = ProofUnit(env_type=kind, label=label, line=line, summary=summary,
                         env_name=sp.name, file=f, source=doc.role, line_end=line_end,
                         starred=sp.name.endswith("*"))
        recs.append(UnitRec(unit=unit, doc_idx=doc_idx, span=sp, kind=kind, body=body))
    return recs


@dataclass
class ProofRec:
    doc_idx: int
    span: Span
    title: Optional[str]
    title_end: int
    owners: list = field(default_factory=list)   # indices into all unit recs
    how: str = ""
    candidates: list = field(default_factory=list)
    sketch: bool = False        # titled as a sketch or outline: attributed, but proves nothing


def attribute_proofs(docs: list, recs: list, known: set, findings: list) -> list:
    """Attach proof blocks to the units they prove and compute depends_on / mentions."""
    label_unit: dict = {}
    for i, r in enumerate(recs):
        if r.unit.label and r.unit.label not in label_unit:
            label_unit[r.unit.label] = i

    proofs: list = []
    for di, doc in enumerate(docs):
        for sp in doc.spans:
            if sp.name != "proof":
                continue
            title, after = parse_opt_arg(doc.text, sp.tok_end, sp.body_end)
            proofs.append(ProofRec(doc_idx=di, span=sp, title=title,
                                   title_end=after if title is not None else sp.tok_end,
                                   sketch=bool(title and re.search(rules.SKETCH_TITLE_RE, title))))
    proofs.sort(key=lambda p: (p.doc_idx, p.span.start))

    proof_spans = {di: [p.span for p in proofs if p.doc_idx == di] for di in range(len(docs))}

    def nested_in_proof(r: UnitRec) -> bool:
        return any(p.start < r.span.start < p.end for p in proof_spans[r.doc_idx])

    proved: set = set()
    targets = set(rules.PROOF_TARGET_KINDS)

    # (1) explicit title
    for pr in proofs:
        if pr.title is None:
            continue
        owners = []
        for _, t in iter_refs(docs[pr.doc_idx].text, pr.span.tok_end, pr.title_end):
            if t in label_unit and label_unit[t] not in owners:
                owners.append(label_unit[t])
        if owners:
            pr.owners, pr.how = owners, "explicit-title"
            if not pr.sketch:
                proved.update(owners)

    # (2) window rule per document
    deferred = []
    for di in range(len(docs)):
        prev_end = 0
        for pr in [p for p in proofs if p.doc_idx == di]:
            if not pr.owners:
                cands = [i for i, r in enumerate(recs)
                         if r.doc_idx == di and r.kind in targets and i not in proved
                         and r.span.end <= pr.span.start and r.span.start >= prev_end
                         and not nested_in_proof(r)]
                if len(cands) == 1:
                    pr.owners, pr.how = cands, "nearest-unproved"
                    if not pr.sketch:
                        proved.update(cands)
                elif len(cands) >= 2:
                    pr.how, pr.candidates = "ambiguous", cands
                else:
                    deferred.append(pr)
            if not pr.sketch:           # the full proof that follows a sketch sees the same result
                prev_end = max(prev_end, pr.span.end)

    # (3) global fallback: exactly one unproved result left in the project
    for pr in deferred:
        cands = [i for i, r in enumerate(recs)
                 if r.kind in targets and i not in proved and not nested_in_proof(r)
                 and (r.doc_idx != pr.doc_idx or r.span.end <= pr.span.start)]
        if len(cands) == 1:
            pr.owners, pr.how = cands, "sole-unproved"
            if not pr.sketch:
                proved.update(cands)
        elif len(cands) >= 2:
            pr.how, pr.candidates = "ambiguous", cands
        else:
            pr.how = "orphan"

    # findings + dependency edges
    for pr in proofs:
        doc = docs[pr.doc_idx]
        f, ln = doc.origin(pr.span.start)
        if pr.how == "ambiguous":
            findings.append(_finding(
                "attribution_ambiguous", "WARN", "MEDIUM",
                f"{f}:{ln} proof block cannot be attributed to a single result "
                f"({len(pr.candidates)} unproved candidates); its references were NOT used as edges.",
                {"file": f, "line": ln,
                 "candidates": [recs[i].unit.label or f"{recs[i].unit.file}:{recs[i].unit.line}"
                                for i in pr.candidates]},
                "Give the proof an explicit title: \\begin{proof}[Proof of Theorem~\\ref{...}]."))
            continue
        if pr.how == "orphan":
            findings.append(_finding(
                "proof_without_statement", "WARN", "LOW",
                f"{f}:{ln} proof block has no unproved theorem-like statement to attach to.",
                {"file": f, "line": ln},
                "Add an explicit title naming the result, or check for a missing statement."))
            continue
        if pr.how == "sole-unproved":
            o = recs[pr.owners[0]].unit
            findings.append(_finding(
                "attribution_inferred", "INFO", "LOW",
                f"{f}:{ln} proof block attributed by elimination to "
                f"{o.label or o.file + ':' + str(o.line)} (the only unproved result).",
                {"file": f, "line": ln, "owner": o.label}))
        owner_labels = {recs[i].unit.label for i in pr.owners if recs[i].unit.label}
        used, mentioned = set(), set()
        body_lo = pr.title_end
        for pos, t in iter_refs(doc.text, body_lo, pr.span.body_end):
            if t not in known or t in owner_labels:
                continue
            if is_mention(doc.text, pos, body_lo, pr.span.body_end):
                mentioned.add(t)
            else:
                used.add(t)
        if pr.title:
            for _, t in iter_refs(doc.text, pr.span.tok_end, pr.title_end):
                if t in known and t not in owner_labels:
                    mentioned.add(t)
        if pr.sketch:                   # a sketch's citations are not the proof's dependencies
            mentioned |= used
            used = set()
        mentioned -= used
        for i in pr.owners:
            u = recs[i].unit
            u.depends_on = sorted(set(u.depends_on) | used)
            u.mentions = sorted(set(u.mentions) | mentioned)
            u.proof_attribution.append(pr.how + (" (sketch)" if pr.sketch else ""))
    return proofs


# ---------------------------------------------------------------------------
# Topological layering (Kahn) with cycle detection
# ---------------------------------------------------------------------------

def topological_layers(units: list) -> tuple:
    """Return (layers, cycle_labels). Only depends_on edges participate."""
    label_to_deps = {}
    for u in units:
        if u.label:
            label_to_deps[u.label] = [d for d in u.depends_on if d != u.label]
    indexed = set(label_to_deps.keys())
    for lab in label_to_deps:
        label_to_deps[lab] = [d for d in label_to_deps[lab] if d in indexed]

    remaining = dict(label_to_deps)
    layers = []
    placed: set = set()
    while remaining:
        ready = [lab for lab, deps in remaining.items() if all(d in placed for d in deps)]
        if not ready:
            return layers, sorted(remaining.keys())
        ready.sort()
        layers.append(ready)
        for lab in ready:
            placed.add(lab)
            del remaining[lab]
    return layers, []


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def check_undefined_refs(docs: list, supplement_mode: str) -> list:
    findings = []
    own = [all_labels(d.text) for d in docs]
    for di, doc in enumerate(docs):
        other = set()
        for dj, labs in enumerate(own):
            if dj != di:
                other |= labs
        for pos, target in iter_refs(doc.text):
            f, line = doc.origin(pos)
            if target in own[di]:
                continue
            ev = {"file": f, "line": line, "target": target, "source": doc.role}
            if target in other:
                if supplement_mode == "separate-self-contained":
                    findings.append(_finding(
                        "cross_file_ref_leak", "FAIL", "HIGH",
                        f"{f}:{line} \\ref{{{target}}} resolves only via the other file; under "
                        f"separate-self-contained this is '??' on standalone compile.",
                        ev, "Use a textual reference (e.g., 'Theorem 1 of the main paper')."))
                continue
            findings.append(_finding(
                "undefined_ref", "FAIL", "HIGH",
                f"{f}:{line} \\ref{{{target}}} has no matching \\label.",
                ev, "Add the \\label or correct the \\ref key."))
    return findings


def check_cycle(cycle_labels: list) -> list:
    if not cycle_labels:
        return []
    return [_finding(
        "dependency_cycle", "FAIL", "CRITICAL",
        "A dependency cycle was detected among proof units; the proof order is not well-founded.",
        {"units_in_or_below_cycle": cycle_labels},
        "Break the circular dependency; one of these proofs must not rely on another.")]


def check_unlabeled_units(units: list) -> list:
    findings = []
    for u in units:
        if u.label is None:
            findings.append(_finding(
                "unlabeled_environment", "WARN", "LOW",
                f"{u.env_type} at {u.file}:{u.line} has no \\label; it cannot be a dependency target.",
                {"env_type": u.env_type, "file": u.file, "line": u.line, "summary": u.summary},
                "Add a \\label if other results cite this one."))
    return findings


def detect_reference_mode(main_path: Path, supplement_path: Optional[Path]) -> str:
    """Explicit --supplement is authoritative; there is no filename heuristic here."""
    return "two-file" if supplement_path is not None and supplement_path.exists() else "single-file"


def supplement_name_hint(main_path: Path, closure_files: list, base: Path) -> list:
    """Sibling files that look like a supplement (hint only)."""
    done = {Path(base / f).resolve() for f in closure_files}
    done.add(main_path.resolve())
    hits = []
    for s in sorted(main_path.parent.glob("*.tex")):
        if s.resolve() in done:
            continue
        if re.search(rules.SUPPLEMENT_NAME_RE, s.stem, re.I):
            hits.append(s.name)
    return hits


# ---------------------------------------------------------------------------
# Statement freeze
# ---------------------------------------------------------------------------

def build_statements(recs: list) -> list:
    out = []
    for r in recs:
        u = r.unit
        body = r.body.replace("\r\n", "\n").replace("\r", "\n")
        out.append({
            "result_id": u.label,
            "kind": u.env_type,
            "env_name": u.env_name,
            "source": u.source,
            "file": u.file,
            "line_start": u.line,
            "line_end": u.line_end,
            "body": body,
            "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        })
    return out


def render_freeze(statements: list, context: dict) -> str:
    return json.dumps({
        "schema": FREEZE_SCHEMA,
        "script_version": context["script_version"],
        "rules_digest": context["rules_digest"],
        "main": context["main"],
        "supplement": context["supplement"],
        "statements": statements,
    }, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def render_json(units, layers, findings, context) -> str:
    prov = {k: v for k, v in context.items() if k != "statements"}
    return json.dumps({
        "provenance": prov,
        "reference_mode": context["reference_mode"],
        "inventory": [asdict(u) for u in units],
        "topological_layers": layers,
        "findings": [asdict(f) for f in findings],
        "statements": context.get("statements", []),
        "summary": _summarize(findings),
    }, indent=2, ensure_ascii=False)


def _cell(s: str) -> str:
    return s.replace("|", "\\|")


def render_markdown(units, layers, findings, context) -> str:
    lines = ["# Proof Index", ""]
    lines.append(f"- Script version: `{context['script_version']}`")
    lines.append(f"- Rules version: `{context['rules_version']}`")
    lines.append(f"- Rules digest: `{context['rules_digest']}`")
    lines.append(f"- Reference mode: `{context['reference_mode']}`")
    lines.append(f"- Supplement mode: `{context['supplement_mode']}`")
    lines.append("")
    s = _summarize(findings)
    lines.append("## Summary")
    lines.append(f"- Indexed units: {len(units)}")
    lines.append(f"- Mechanical FAIL: {s['FAIL']}")
    lines.append(f"- Mechanical WARN: {s['WARN']}")
    lines.append(f"- Topological layers: {len(layers)}")
    lines.append("")
    lines.append("## Proof Unit Inventory")
    lines.append("")
    lines.append("| Type | Label | File:Line | Depends on | Mentions | Summary |")
    lines.append("|---|---|---|---|---|---|")
    for u in units:
        deps = ", ".join(u.depends_on) if u.depends_on else "-"
        ment = ", ".join(u.mentions) if u.mentions else "-"
        label = u.label or "(unlabeled)"
        lines.append(f"| {u.env_type} | `{label}` | {u.file}:{u.line} | {_cell(deps)} | "
                     f"{_cell(ment)} | {_cell(u.summary)} |")
    lines.append("")
    lines.append("## Suggested Check Order (topological layers)")
    lines.append("")
    if layers:
        for k, layer in enumerate(layers):
            lines.append(f"- Layer {k}: {', '.join('`' + l + '`' for l in layer)}")
    else:
        lines.append("- (no labeled inter-unit dependencies found)")
    lines.append("")
    if findings:
        lines.append("## Findings")
        lines.append("")
        for f in findings:
            lines.append(f"### `{f.id}` [{f.status} / {f.severity}]")
            lines.append("")
            lines.append(f.message)
            if f.evidence:
                lines.append("")
                for k, v in f.evidence.items():
                    lines.append(f"- `{k}`: `{v}`")
            if f.fix_hint:
                lines.append("")
                lines.append(f"Fix: {f.fix_hint}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _summarize(findings) -> dict:
    out = {"PASS": 0, "FAIL": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        out[f.status] = out.get(f.status, 0) + 1
    return out


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def compute_rules_digest() -> str:
    """sha256 over script body + rules file, each CRLF->LF normalized (16 hex chars)."""
    parts = []
    for p in (Path(__file__).resolve(), HERE / "proof_index_rules.py"):
        if not p.exists():
            return "unknown"
        parts.append(p.read_bytes().replace(b"\r\n", b"\n"))
    return hashlib.sha256(b"\n--proof_index_rules.py--\n".join(parts)).hexdigest()[:16]


def _dedupe(findings: list) -> list:
    seen, out = set(), []
    for f in findings:
        key = (f.id, json.dumps(f.evidence, sort_keys=True, default=str), f.message)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def run_index(args) -> tuple:
    main_path = Path(args.main).resolve()
    if not main_path.exists():
        raise FileNotFoundError(f"Main file not found: {main_path}")
    supp_arg = getattr(args, "supplement", None)
    supplement_path = Path(supp_arg).resolve() if supp_arg else None
    if supplement_path is not None:
        if not supplement_path.is_file():
            raise FileNotFoundError(f"Supplement file not found: {supplement_path}")
        if supplement_path == main_path:
            raise UsageError("--supplement must differ from --main")

    findings: list = []
    mode = getattr(args, "supplement_mode", None)
    if supplement_path is not None and mode is None:
        mode = "separate-self-contained"
        findings.append(_finding(
            "supplement_mode_defaulted", "INFO", "LOW",
            "--supplement given without --supplement-mode; assuming separate-self-contained "
            "(cross-file \\ref counts as a leak). Pass --supplement-mode linked-appendix to relax."))
    if mode is None:
        mode = "none"
    if supplement_path is None and mode != "none":
        findings.append(_finding(
            "supplement_mode_without_supplement", "WARN", "LOW",
            f"--supplement-mode {mode} was given but no --supplement; the mode has no effect."))

    base = main_path.parent
    reader_main = SourceReader(main_path.parent, base)
    docs = [reader_main.build_doc("main", main_path)]
    findings += reader_main.findings
    if supplement_path is not None:
        reader_supp = SourceReader(supplement_path.parent, base)
        docs.append(reader_supp.build_doc("supplement", supplement_path))
        findings += reader_supp.findings
    ref_mode = detect_reference_mode(main_path, supplement_path)

    if supplement_path is None:
        hits = supplement_name_hint(main_path, docs[0].files, base)
        if hits:
            findings.append(_finding(
                "supplement_hint", "INFO", "LOW",
                f"Files that look like a supplement were found next to the main file but "
                f"--supplement was not given: {', '.join(hits)}.",
                {"files": hits},
                "Pass --supplement <file> to index it and enable the cross-file checks."))

    for d in docs:
        d.spans = parse_spans(d.text)
    registry = build_registry(docs, findings, None)

    recs: list = []
    for di, d in enumerate(docs):
        recs += index_units(d, di, registry, findings)
    units = [r.unit for r in recs]

    known: set = set()
    for d in docs:
        known |= all_labels(d.text)
    attribute_proofs(docs, recs, known, findings)

    layers, cycle = topological_layers(units)

    findings += check_undefined_refs(docs, mode)
    findings += check_cycle(cycle)
    findings += check_unlabeled_units(units)
    findings = _dedupe(findings)

    context = {
        "script_version": SCRIPT_VERSION,
        "rules_version": rules.RULES_VERSION,
        "rules_digest": compute_rules_digest(),
        "reference_mode": ref_mode,
        "supplement_mode": mode,
        "main": str(main_path),
        "supplement": str(supplement_path) if supplement_path else None,
        "files": [f for d in docs for f in d.files],
        "statements": build_statements(recs),
    }
    return units, layers, findings, context


_EPILOG = """\
--freeze-statements PATH writes a JSON file (schema "proof_index.statements/1"):
  {"schema", "script_version", "rules_digest", "main", "supplement",
   "statements": [ {result_id, kind, env_name, source, file, line_start,
                    line_end, body, sha256}, ... ]}
One entry per theorem-like unit, in document order (main file first).
  result_id   the first \\label owned by the environment (null if unlabeled)
  kind        canonical kind: theorem, lemma, proposition, corollary, ...
  source      "main" or "supplement";  file/line_*: TRUE source file and lines
  body        LaTeX between \\begin{env} and \\end{env} (optional [title] kept),
              LaTeX comments removed, newlines normalized to LF
  sha256      hex sha256 of body encoded as UTF-8
The same list is also present as the "statements" key of --json-out.

Exit codes: 0 clean, 1 FAIL-level findings, 2 usage/runtime error.
"""


def _stdio_utf8() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None) -> int:
    _stdio_utf8()
    p = argparse.ArgumentParser(
        description="Mechanical proof-architecture indexer.",
        epilog=_EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--main", required=True)
    p.add_argument("--supplement", default=None,
                   help="Supplement .tex file. Explicit and authoritative: it alone makes "
                        "reference_mode two-file. A path that does not exist is an error (exit 2).")
    p.add_argument("--supplement-mode",
                   choices=["separate-self-contained", "linked-appendix", "none"],
                   default=None,
                   help="Default: separate-self-contained when --supplement is given, else none.")
    p.add_argument("--json-out", default=None)
    p.add_argument("--md-out", default=None)
    p.add_argument("--freeze-statements", default=None, metavar="PATH",
                   help="Write per-unit verbatim statements + sha256 to PATH (see below).")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else (0 if e.code is None else 2)

    try:
        units, layers, findings, context = run_index(args)
        json_payload = render_json(units, layers, findings, context)
        md_payload = render_markdown(units, layers, findings, context)

        if args.json_out:
            Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json_out).write_text(json_payload, encoding="utf-8")
        if args.md_out:
            Path(args.md_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.md_out).write_text(md_payload, encoding="utf-8")
        if args.freeze_statements:
            Path(args.freeze_statements).parent.mkdir(parents=True, exist_ok=True)
            Path(args.freeze_statements).write_text(
                render_freeze(context["statements"], context), encoding="utf-8")
        if not args.json_out and not args.md_out and not args.freeze_statements:
            print(json_payload)
    except (FileNotFoundError, UsageError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: unexpected: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    return 1 if any(f.status == "FAIL" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
