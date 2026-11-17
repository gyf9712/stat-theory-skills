"""Deterministic claim inventory for the candidate report (REPORT_CLAIMS.json) and the fixed report skeleton.

The fact-checker must cover exactly this inventory; it is derived by the script, never by an LLM.
"""
import re

from .codec import canonical_sha256, sha256_text

BLOCK_ORDER = ["counts", "results_table", "issues_table"]
BLOCK_START = re.compile(r"^<!-- proofaudit:block:([A-Za-z_]+) sha256:[0-9a-f]{64} -->$")
BLOCK_END = re.compile(r"^<!-- /proofaudit:block:([A-Za-z_]+) -->$")
ANY_MARKER = re.compile(r"<!-- /?proofaudit:block:")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[\\*_`])")
SEPARATOR_ROW = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")

SKELETON_HEAD = "# Audit report (non-formal)"
SKELETON_TAIL = "## Narrative"


def build_skeleton(blocks):
    """blocks: name -> marked block text. Each block exactly once, fixed order, fixed headings."""
    parts = [SKELETON_HEAD, ""]
    for name in BLOCK_ORDER:
        parts += [blocks[name], ""]
    parts += [SKELETON_TAIL, ""]
    return "\n".join(parts) + "\n"


def check_skeleton(text, report_data):
    """Return a list of problems: skeleton prefix exact, every block once, in order, nothing else generated."""
    errs = []
    skel = report_data.get("skeleton")
    if not skel:
        return ["REPORT_DATA.json has no skeleton; rerun report-data"]
    if not text.replace("\r\n", "\n").startswith(skel):
        errs.append("candidate report does not start with the generated skeleton (copy REPORT_DATA.json "
                    "'skeleton' verbatim, then write the narrative after it)")
    markers = ANY_MARKER.findall(text)
    if len(markers) != 2 * len(BLOCK_ORDER):
        errs.append("generated block markers: found %d, expected exactly %d (each generated block once)"
                    % (len(markers), 2 * len(BLOCK_ORDER)))
    last = -1
    for name in BLOCK_ORDER:
        blk = report_data["blocks"][name]
        n = text.count(blk)
        if n != 1:
            errs.append("generated block %r appears %d times (must be exactly once)" % (name, n))
            continue
        pos = text.index(blk)
        if pos < last:
            errs.append("generated block %r is out of order" % name)
        last = pos
    return errs


HEADING_RE = re.compile(r"^#{1,6}(?:\s+|$)(.*?)(?:\s+#+)?\s*$")
RULE_RE = re.compile(r"^(?:[-=*_]\s*){3,}$")
EXEMPT_HEADINGS = (SKELETON_HEAD, SKELETON_TAIL)    # the fixed skeleton headings, each exempt once
# R4 #9: purely organizational headings (a bare section label, no assertion). Fixed in code; the report author /
# the LLM cannot extend it. Matched case-insensitively against the WHOLE heading text (no extra words, no
# trailing punctuation); every other narrative heading stays a claim (fail-closed).
ORGANIZATIONAL_HEADINGS = ("overview", "scope", "method", "results", "issues", "limitations", "next steps",
                           "appendix")
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")


def _fenced_ranges(lines):
    """(start, end) line ranges of CLOSED fenced code blocks (fence lines included). An opening fence with no matching
    closing fence is NOT a block (everything after it stays in the inventory: fail-closed)."""
    out, i, n = [], 0, len(lines)
    while i < n:
        m = FENCE_OPEN.match(lines[i])
        if not m or (m.group(1)[0] == "`" and "`" in m.group(2)):
            i += 1
            continue
        ch, ln = m.group(1)[0], len(m.group(1))
        j = next((k for k in range(i + 1, n)
                  if (c := FENCE_CLOSE.match(lines[k])) and c.group(1)[0] == ch and len(c.group(1)) >= ln), None)
        if j is None:
            i += 1
            continue
        out.append((i, j))
        i = j + 1
    return out


def _generated_flags(lines):
    """flag[i] = True when line i lies inside a generated block (between the start and end markers)."""
    flags, inside = [], False
    for ln in lines:
        s = ln.strip()
        if BLOCK_START.match(s):
            inside = True
            flags.append(True)
        elif BLOCK_END.match(s):
            flags.append(True)
            inside = False
        else:
            flags.append(inside)
    return flags


def narrative_fences(text):
    """Closed fenced blocks OUTSIDE the generated blocks: [{'start','end','text'}] (the whole block, fences
    included). Visible narrative can hide in a fence, so submission refuses them and draft registers each as ONE
    claim."""
    lines = text.replace("\r\n", "\n").split("\n")
    gen = _generated_flags(lines)
    return [{"start": a, "end": b, "text": "\n".join(lines[a:b + 1])} for a, b in _fenced_ranges(lines)
            if not gen[a]]


def _claim_texts(text):
    lines = text.replace("\r\n", "\n").split("\n")
    out, in_block, i = [], False, 0
    exempt_left = list(EXEMPT_HEADINGS)
    gen = _generated_flags(lines)
    starts = {a: b for a, b in _fenced_ranges(lines) if not gen[a]}      # narrative fences: ONE claim each
    inner = {k for a, b in _fenced_ranges(lines) if gen[a] for k in range(a, b + 1)}
    while i < len(lines):
        line = lines[i].rstrip()
        s = line.strip()
        i += 1
        if (i - 1) in starts:
            out.append(("\n".join(x.rstrip() for x in lines[i - 1:starts[i - 1] + 1]), False))
            i = starts[i - 1] + 1
            continue
        if (i - 1) in inner:
            continue                      # a fence inside a generated block is generated text
        if not s:
            continue
        if BLOCK_START.match(s):
            in_block = True
            continue
        if BLOCK_END.match(s):
            in_block = False
            continue
        if s.startswith("<!--"):
            continue
        if RULE_RE.match(s):
            continue                      # horizontal rule / setext underline carries no content
        hm = HEADING_RE.match(s) if s.startswith("#") else None
        if hm:
            if s in exempt_left:          # only the generated skeleton headings, once each, are exempt
                exempt_left.remove(s)
                continue
            s = hm.group(1).strip()       # every narrative heading is a claim (a heading can assert a result)
            if s.lower() in ORGANIZATIONAL_HEADINGS:
                continue                  # ... except the tiny fixed list of bare organizational labels
            if s:
                out.append((s, in_block))
            continue
        if SEPARATOR_ROW.match(s):
            continue
        nxt = lines[i].strip() if i < len(lines) else ""
        if s.startswith("|") and SEPARATOR_ROW.match(nxt):
            continue                      # table header row
        if s.startswith("|"):
            out.append((s, in_block))
            continue
        s = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", s)
        for sent in SENT_SPLIT.split(s):
            sent = sent.strip()
            if sent:
                out.append((sent, in_block))
    return out


def derive_claims(text):
    """Stable ids: CL-<12 hex of sha256(normalized sentence)>[-n for repeated identical sentences]."""
    claims, seen = [], {}
    for sent, generated in _claim_texts(text):
        norm = " ".join(sent.split())
        base = "CL-" + sha256_text(norm)[7:19]
        seen[base] = seen.get(base, 0) + 1
        cid = base if seen[base] == 1 else "%s-%d" % (base, seen[base])
        claims.append({"claim_id": cid, "text": norm, "generated": generated})
    return claims


def claims_doc(candidate_sha256, text):
    claims = derive_claims(text)
    return {"schema_version": "2.0", "candidate_sha256": candidate_sha256, "claims": claims,
            "claims_sha256": canonical_sha256(claims)}
