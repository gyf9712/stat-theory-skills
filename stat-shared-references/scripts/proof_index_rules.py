"""
proof_index_rules.py — data for proof_index.py.

Data only. Bump RULES_VERSION (semver) when behavior changes; proof_index.py
emits an automatic rules_digest (script body + this file, CRLF-normalized)
alongside it to pin provenance.
"""

RULES_VERSION = "1.2.0"

# Canonical theorem-like kinds that are inventoried.
THEOREM_ENVIRONMENTS = [
    "theorem",
    "lemma",
    "proposition",
    "corollary",
    "conjecture",
    "definition",
    "assumption",
    "condition",
    "hypothesis",
    "property",
    "example",
    "remark",
    "claim",
    "fact",
]

# A proof whose optional title marks it as partial ("Proof sketch", "Outline of the proof",
# "Proof idea") is attributed but does not prove its owner: a later full proof still attaches.
SKETCH_TITLE_RE = (r"(?i)\b(?:sketch(?:ed)?|outline|heuristics?)\b|\bproof\s+idea\b"
                   r"|\bidea\s+of\s+(?:the\s+)?proof\b")

# Kinds that can own a proof block. Remark / definition / assumption /
# condition / hypothesis / example are deliberately excluded: they are
# indexed (others may cite them) but never "proved".
PROOF_TARGET_KINDS = [
    "theorem",
    "lemma",
    "proposition",
    "corollary",
    "conjecture",
    "claim",
    "fact",
    "property",
]

# Alias -> canonical kind. Used (a) to classify \newtheorem / \declaretheorem
# names and titles, and (b) as built-in recognition for common environment
# names even when they are declared in a class/style file we cannot see.
#
# SINGLE SOURCE (R2 #14): the alias table lives in ../enums.json (`env_aliases`, `env_alias_prefixes`,
# `env_alias_prefix_remainder`) and is shared with proofaudit/tex_index.py. The BUILTIN_* copies below are used
# only when enums.json cannot be read, and then a WARN goes to stderr (and ALIAS_SOURCE says "builtin").
BUILTIN_KIND_ALIASES = {
    "theorem": "theorem", "thm": "theorem", "theo": "theorem", "thrm": "theorem",
    "lemma": "lemma", "lem": "lemma", "lemm": "lemma",
    "proposition": "proposition", "prop": "proposition", "prp": "proposition",
    "corollary": "corollary", "cor": "corollary", "coro": "corollary", "corol": "corollary",
    "conjecture": "conjecture", "conj": "conjecture",
    "definition": "definition", "defn": "definition", "dfn": "definition",
    "def": "definition", "defi": "definition", "defin": "definition",
    "assumption": "assumption", "ass": "assumption", "assum": "assumption",
    "asm": "assumption", "asmp": "assumption",
    "condition": "condition", "cond": "condition",
    "hypothesis": "hypothesis", "hyp": "hypothesis", "hypo": "hypothesis",
    "property": "property", "propty": "property",
    "example": "example", "ex": "example", "exa": "example", "exmp": "example",
    "exam": "example",
    "remark": "remark", "rem": "remark", "rmk": "remark", "rema": "remark",
    "claim": "claim", "clm": "claim",
    "fact": "fact", "fct": "fact",
    "propo": "proposition", "assump": "assumption", "assumptions": "assumption",
}
BUILTIN_PREFIX_ALIASES = [
    "theorem", "lemma", "proposition", "corollary", "conjecture", "definition",
    "assumption", "hypothesis", "remark", "thm", "lem",
]
BUILTIN_PREFIX_REMAINDER_RE = r"^(?:[A-Za-z]|\d+|app|main|supp|bis|prime)?$"


def _load_shared_aliases():
    import json
    import sys
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "enums.json"
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
        table = data["env_aliases"]
        if not isinstance(table, dict) or not table:
            raise ValueError("env_aliases missing or empty")
        canon = set(THEOREM_ENVIRONMENTS)
        bad = {k: v for k, v in table.items() if v not in canon}
        if bad:
            raise ValueError("env_aliases maps outside the canonical kinds: %s" % bad)
        aliases = {k: k for k in THEOREM_ENVIRONMENTS}
        aliases.update(table)
        prefixes = list(data.get("env_alias_prefixes") or BUILTIN_PREFIX_ALIASES)
        rem = data.get("env_alias_prefix_remainder") or BUILTIN_PREFIX_REMAINDER_RE
        if any(p not in aliases for p in prefixes):
            raise ValueError("env_alias_prefixes entry is not a known alias")
        return aliases, prefixes, rem, "enums.json"
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write("WARN: proof_index_rules: cannot use the shared alias table in %s (%s); falling back to "
                         "the built-in copy\n" % (path, exc))
        return dict(BUILTIN_KIND_ALIASES), list(BUILTIN_PREFIX_ALIASES), BUILTIN_PREFIX_REMAINDER_RE, "builtin"


KIND_ALIASES, PREFIX_ALIASES, PREFIX_REMAINDER_RE, ALIAS_SOURCE = _load_shared_aliases()

# Filename heuristic (INFO hint only; never drives reference_mode).
SUPPLEMENT_NAME_RE = (
    r"(?:^|[_\-\s.])(?:supp|suppl|supplement|supplementary|supplemental|"
    r"appendix|appendices|online[_\-]?appendix)(?:$|[_\-\s.\d])"
)

# Mention cues: a \ref inside a proof is a *mention*, not a dependency, if the
# text of its sentence before the ref matches one of these.
MENTION_BEFORE_PATTERNS = [
    r"\b(?:is|are|was|were|be|been|only|also|later|just|merely)\s+"
    r"(?:needed|used|required|applied|employed|invoked)\b",
    r"\bin\s+contrast\s+(?:to|with)\b",
    r"\bunlike\b",
    r"\bcompare[d]?\s+(?:to|with)\b",
    r"\bcf\.",
]
# Negation cues: if the whole sentence matches, every ref in it is a mention.
MENTION_SENTENCE_PATTERNS = [
    r"\b(?:do(?:es)?\s+not|don't|never|without)\s+(?:need|use|using|rely|depend|require|invoke|appeal)",
    r"\bnot\s+(?:needed|used|required)\b",
    r"\bindependent\s+of\b",
]
