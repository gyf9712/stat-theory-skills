"""Encoding rules: strict UTF-8(-sig) reads, CRLF->LF, canonical JSON, sha256."""
import hashlib
import json
import math
import os
from pathlib import Path

from .errors import UsageError


def sha256_bytes(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_text(text):
    """sha256 over the UTF-8 bytes of text after CRLF/CR -> LF normalisation."""
    return sha256_bytes(normalize_newlines(text).encode("utf-8"))


def normalize_newlines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def detect_line_endings(raw):
    crlf = raw.count(b"\r\n")
    lone_cr = raw.count(b"\r") - crlf
    lf = raw.count(b"\n") - crlf
    if lone_cr:
        return "MIXED_CR" if (crlf or lf) else "CR"
    if crlf and lf:
        return "MIXED"
    if crlf:
        return "CRLF"
    return "LF"


def read_source(path):
    """Strict decode. Returns (normalized_text, info). Never modifies the file."""
    with open(ext(path), "rb") as f:
        raw = f.read()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UsageError("not valid UTF-8: %s (%s)" % (path, exc))
    info = {
        "raw_sha256": sha256_bytes(raw),
        "size": len(raw),
        "encoding": "utf-8-sig" if has_bom else "utf-8",
        "line_endings": detect_line_endings(raw),
        "replacement_chars": text.count("�"),
    }
    norm = normalize_newlines(text)
    info["normalized_sha256"] = sha256_bytes(norm.encode("utf-8"))
    return norm, info


def _no_floats(obj, path="$"):
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise ValueError("NaN/Infinity not allowed at %s" % path)
        raise ValueError("float not allowed in authority JSON at %s (store as string)" % path)
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ValueError("non-string key at %s" % path)
            _no_floats(v, path + "." + k)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _no_floats(v, "%s[%d]" % (path, i))


def check_authority_json(obj):
    _no_floats(obj)


def canonical_json(obj):
    """Compact canonical form used for hashing."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def canonical_sha256(obj):
    return sha256_bytes(canonical_json(obj).encode("utf-8"))


def dumps_human(obj):
    """Human-readable authoritative JSON: sorted keys, 2-space indent, trailing LF."""
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def to_bytes(text):
    """Encode generated text: UTF-8, no BOM, LF only, exactly one trailing newline."""
    t = normalize_newlines(text).rstrip("\n") + "\n"
    return t.encode("utf-8")


def parse_json_strict(data):
    """Parse bytes/str JSON; reject NaN/Infinity constants and duplicate keys."""
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig")

    def no_const(name):
        raise ValueError("invalid JSON constant %s" % name)

    def pairs(items):
        d = {}
        for k, v in items:
            if k in d:
                raise ValueError("duplicate key %r" % k)
            d[k] = v
        return d

    return json.loads(data, parse_constant=no_const, object_pairs_hook=pairs)


# ---------------------------------------------------------------- statement hashes (finding #19)
_VERBATIM_ENV_NAMES = ("verbatim", "verbatim*", "Verbatim", "Verbatim*", "lstlisting", "minted", "alltt")
_LETTER = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def semantic_normalize(text):
    r"""Token-aware normal form of a LaTeX fragment.

    * a `%` starts a comment only when it is not escaped (`\%`, but `\\%` IS a comment) and not inside
      `\verb` / verbatim-like environments; a comment also swallows the end-of-line and the leading blanks of the
      next line (TeX semantics), so `a%\n b` == `ab` while `a %\n b` == `a b`.
    * outside verbatim material, every run of blanks/newlines becomes one space; a run holding a blank line
      (paragraph break) becomes `\n\n`. Whitespace is never deleted between tokens (so `\alpha x` stays distinct from
      `\alphax`) and the space after a control symbol (`\ `) is part of that token. Leading/trailing blanks dropped.
    * math is not parsed: collapsing is deliberately conservative and identical in and out of math.
    """
    t = normalize_newlines(text)
    n, i = len(t), 0
    out, pend, nl = [], False, 0

    def flush():
        nonlocal pend, nl
        if pend and out:
            out.append("\n\n" if nl >= 2 else " ")
        pend, nl = False, 0

    while i < n:
        ch = t[i]
        if ch in " \t":
            pend = True
            i += 1
        elif ch == "\n":
            pend = True
            nl += 1
            i += 1
        elif ch == "%":
            j = t.find("\n", i)
            if j < 0:
                i = n
            else:
                i = j + 1
                while i < n and t[i] in " \t":
                    i += 1
        elif ch == "\\":
            flush()
            j = i + 1
            if j < n and t[j] in _LETTER + "@":
                while j < n and t[j] in _LETTER + "@":
                    j += 1
                cs = t[i:j]
                out.append(cs)
                if cs == "\\verb":
                    if j < n and t[j] == "*":
                        out.append("*")
                        j += 1
                    if j < n and t[j] not in _LETTER and t[j] != "\n":
                        d = t[j]
                        k = t.find(d, j + 1)
                        eol = t.find("\n", j + 1)
                        if k < 0 or (0 <= eol < k):
                            k = (eol if eol >= 0 else n) - 1
                        out.append(t[j:k + 1])
                        j = k + 1
                elif cs == "\\begin":
                    m = j
                    while m < n and t[m] in " \t":
                        m += 1
                    if m < n and t[m] == "{":
                        e = t.find("}", m)
                        name = t[m + 1:e] if e > 0 else ""
                        if name in _VERBATIM_ENV_NAMES:
                            endtok = "\\end{%s}" % name
                            z = t.find(endtok, e)
                            z = (z + len(endtok)) if z >= 0 else n
                            out.append(t[j:z])
                            j = z
                i = j
                # TeX skips blanks after a control word; keep them as (collapsed) whitespace
            elif j < n:
                out.append(t[i:j + 1])      # control symbol, incl. `\ `, `\%`, `\`
                i = j + 1
            else:
                out.append("\\")
                i = j
        else:
            flush()
            out.append(ch)
            i += 1
    return "".join(out)


def semantic_token_sha256(text):
    return sha256_bytes(semantic_normalize(text).encode("utf-8"))


def statement_hashes(text, raw_text=None):
    """Three hashes of a statement span (finding #19).

    verbatim_sha256     exact characters of `raw_text` (default: `text`), no normalisation at all.
    lf_normalized_sha256  CRLF/CR -> LF only.
    semantic_token_sha256 comment/whitespace-insensitive token form (see semantic_normalize).
    `sha256` is kept for backward compatibility and equals lf_normalized_sha256 (the pre-existing definition).
    Inside proofaudit the source is read LF-normalised, so verbatim == lf there (raw file hashes live in the
    manifest); the fidelity gate binds to verbatim_sha256, revision logic compares semantic_token_sha256.
    """
    raw = text if raw_text is None else raw_text
    lf = sha256_text(text)
    return {"verbatim_sha256": sha256_bytes(raw.encode("utf-8")), "lf_normalized_sha256": lf,
            "semantic_token_sha256": semantic_token_sha256(text), "sha256": lf}


def classify_text_change(old_text, new_text):
    """'IDENTICAL' | 'FORMATTING_ONLY' | 'SEMANTIC' (LF-normalised comparison first)."""
    if normalize_newlines(old_text) == normalize_newlines(new_text):
        return "IDENTICAL"
    if semantic_normalize(old_text) == semantic_normalize(new_text):
        return "FORMATTING_ONLY"
    return "SEMANTIC"


# ---------------------------------------------------------------- Windows long paths
LONG_PATH_THRESHOLD = 240          # characters; Windows MAX_PATH is 260, directories need <= 248


def _plain(p):
    """Strip a Windows extended-length prefix."""
    s = str(p)
    if s.startswith("\\\\?\\UNC\\"):
        return "\\\\" + s[8:]
    if s.startswith("\\\\?\\"):
        return s[4:]
    return s


def ext(path):
    """Path that Windows will open even when longer than MAX_PATH (adds the \\\\?\\ prefix only when needed)."""
    s = str(path)
    if os.name != "nt" or s.startswith("\\\\?\\") or len(s) < LONG_PATH_THRESHOLD:
        return Path(s)
    s = os.path.abspath(s)
    return Path("\\\\?\\UNC\\" + s[2:] if s.startswith("\\\\") else "\\\\?\\" + s)


