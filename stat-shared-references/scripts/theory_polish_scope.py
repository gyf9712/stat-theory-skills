"""
theory_polish_scope.py: length and reachability helpers for theory_polish_check.py.

Length is counted in word-equivalents. Prose words are whitespace tokens. Math
(inline, display and math environments) costs its non-space characters divided
by MATH_CHARS_PER_WORD, so spacing never changes the count (a=b and a = b cost
the same).

Counted regions:
  main file    every section that contains a theorem-like environment or a proof
               (prose, remarks and setup in it count too), plus everything after
               \\appendix
  supplement   the whole body; preamble and bibliography excluded
LaTeX comments are already stripped by proof_index's reader.
"""

from __future__ import annotations

import re
from pathlib import Path

MATH_CHARS_PER_WORD = 6

_MATH_RE = re.compile(
    r"\$\$.*?\$\$|(?<!\\)\$.*?(?<!\\)\$|\\\[.*?\\\]|\\\(.*?\\\)"
    r"|\\begin\{(equation|align|gather|multline|eqnarray|flalign|alignat)(\*?)\}.*?\\end\{\1\2\}",
    re.S)
_SECTION_RE = re.compile(r"\\section\*?\s*(?:\[[^\]]*\])?\s*\{")
_APPENDIX_RE = re.compile(r"\\appendix\b")
_BEGIN_DOC_RE = re.compile(r"\\begin\{document\}")
_END_DOC_RE = re.compile(r"\\end\{document\}")
_BIB_RES = [re.compile(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", re.S),
            re.compile(r"\\bibliography\{[^}]*\}"), re.compile(r"\\printbibliography\b[^\n]*"),
            re.compile(r"\\bibliographystyle\{[^}]*\}")]
_LABEL_RE = re.compile(r"\\label\s*\{([^}]+)\}")
_NEWLABEL_RE = re.compile(r"\\newlabel\{([^}]+)\}\{\{([^}]*)\}")


def cost(text: str) -> float:
    """Word-equivalents of a LaTeX fragment (spacing-invariant)."""
    math_chars = 0

    def _sub(m):
        nonlocal math_chars
        math_chars += len(re.sub(r"\s+", "", m.group(0)))
        return " "

    prose = _MATH_RE.sub(_sub, text)
    return len(prose.split()) + math_chars / MATH_CHARS_PER_WORD


def blank_bibliography(text: str) -> str:
    for rx in _BIB_RES:
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    return text


def body_bounds(text: str) -> tuple:
    b = _BEGIN_DOC_RE.search(text)
    e = _END_DOC_RE.search(text)
    return (b.end() if b else 0), (e.start() if e else len(text))


def appendix_pos(text: str):
    lo, hi = body_bounds(text)
    m = _APPENDIX_RE.search(text, lo, hi)
    return m.start() if m else None


def sections(text: str, lo: int, hi: int) -> list:
    """[(start, end, label_or_None)] for every \\section in text[lo:hi]; a leading
    stretch before the first \\section is returned with start == lo and label None."""
    starts = [m.start() for m in _SECTION_RE.finditer(text, lo, hi)]
    bounds = ([lo] if not starts or starts[0] > lo else []) + starts + [hi]
    out = []
    for a, b in zip(bounds, bounds[1:]):
        head = text[a:min(b, a + 400)]
        lab = None
        if _SECTION_RE.match(text, a):
            m = _LABEL_RE.search(head)
            # the section's own label sits right after its title
            if m and "\\begin{" not in head[:m.start()]:
                lab = m.group(1).strip()
        out.append((a, b, lab, bool(_SECTION_RE.match(text, a))))
    return out


def counted_text(role: str, text: str, env_starts: list) -> dict:
    """Map zone -> counted text for one document."""
    text = blank_bibliography(text)
    lo, hi = body_bounds(text)
    if role == "supplement":
        return {"supplement": text[lo:hi]}
    app = appendix_pos(text)
    main_hi = app if app is not None else hi
    parts = []
    for a, b, _lab, _is_sec in sections(text, lo, main_hi):
        if any(a <= s < b for s in env_starts):
            parts.append(text[a:b])
    out = {"main": "\n".join(parts)}
    if app is not None:
        out["appendix"] = text[app:hi]
    return out


def main_sections(text: str, env_starts: list) -> list:
    """[(key, counted, cost)] for each section of a main document's body before \\appendix, in
    order. key is the section label when it is unique in the document, else the normalized title
    with its occurrence number ("title:setup#2"), else "(opening)" for the text before the first
    \\section; counted says whether counted_text includes it. Used only to report scope changes."""
    text = blank_bibliography(text)
    lo, hi = body_bounds(text)
    app = appendix_pos(text)
    secs = sections(text, lo, app if app is not None else hi)
    labs = [lab for _a, _b, lab, _s in secs if lab]
    out, seen = [], {}
    for a, b, lab, is_sec in secs:
        if lab and labs.count(lab) == 1:
            key = lab
        elif is_sec:
            m = re.match(r"\\section\*?\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}", text[a:b])
            title = re.sub(r"\s+", " ", m.group(1)).strip().lower() if m else "?"
            seen[title] = seen.get(title, 0) + 1
            key = f"title:{title}#{seen[title]}"
        else:
            key = "(opening)"
        out.append((key, any(a <= s < b for s in env_starts), cost(text[a:b])))
    return out


def parse_aux(path: Path) -> dict:
    """label -> printed number from a LaTeX .aux file."""
    out = {}
    for m in _NEWLABEL_RE.finditer(path.read_text(encoding="utf-8", errors="replace")):
        num = re.sub(r"\\[A-Za-z]+\s*|[{}]", "", m.group(2)).strip()
        if num:
            out[m.group(1).strip()] = num
    return out


def aux_conflicts(path: Path) -> set:
    """Labels an .aux defines twice with different printed numbers."""
    seen: dict = {}
    for m in _NEWLABEL_RE.finditer(path.read_text(encoding="utf-8", errors="replace")):
        seen.setdefault(m.group(1).strip(), set()).add(m.group(2).strip())
    return {lab for lab, nums in seen.items() if len(nums) > 1}


def textual_pointer(main_body: str, number: str) -> bool:
    """Is there a printed pointer like 'Section S2', 'Appendix B', 'Supplement S.3' to number?
    A pointer into a subsection ('Appendix B.2') points into section B."""
    pat = (r"(?:Section|Sections|Sec\.|Appendix|Appendices|Supplement(?:a(?:ry|l))?(?:\s+(?:Material|Section))?)"
           r"[\s~]*(?:\\ref\{[^}]*\}[\s,~and]*)*" + re.escape(number) + r"(?:\.\d+)*(?![\w.]*\w)")
    return re.search(pat, main_body) is not None
