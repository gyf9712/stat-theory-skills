"""
Rule data for theory_polish_check.py. Data only.

Policy source: stat-theory-polish (stat-writing-skills) and the "Mathematical
Register and Readability (Big Four)" section of stat-theory-writing.md; tiers
converged with Codex (threadId 01a23321-4021-7940-bfd4-6b8e46a13476): only
identity and proof-coverage losses are mechanical FAILs; statement and
dependency changes are REVIEW; style signals are CANDIDATE.

Bump RULES_VERSION on any change.
"""

RULES_VERSION = "1.1.0"

SUPPLEMENT_MODES = ["linked-appendix", "separate-self-contained"]

# proof_index attribution methods. Any of them gives a before-side proof; a FAIL
# for a lost proof additionally needs an unambiguous after side.
RELIABLE_HOWS = {"explicit-title", "nearest-unproved", "sole-unproved"}

# Units whose labels count as hypotheses when a statement references them.
HYPOTHESIS_KINDS = {"assumption", "condition", "hypothesis"}
# Fallback for assumptions written outside theorem-like environments.
HYPOTHESIS_LABEL_RE = r"^(?:(?:ass|asm|asmp|assum|assumption|cond|condition|hyp)[:\-_.][\w.:\-]+|[aA]\d+[a-z]?)$"

# Statement kinds checked for a hypothesis lead and for a display.
LEAD_KINDS = {"theorem", "proposition", "corollary", "lemma"}
DISPLAY_KINDS = {"theorem", "proposition"}

# The statement must OPEN with its hypotheses: the first word is a hypothesis marker
# (case-insensitive), or the first clause (up to the first comma or colon) references
# a hypothesis label. "X holds under Assumption 1" opens with the conclusion and is flagged.
HYPOTHESIS_LEAD_RE = r"(?i)^\s*(?:\\noindent\s*)?(?:under|suppose|assume|assuming|let|if|given|for\s+(?:every|all|any|each))\b"

# Display math inside a statement.
DISPLAY_RE = r"\\\[|\$\$|\\begin\{(?:equation|align|gather|multline|eqnarray|flalign|alignat)\*?\}"

# Lists inside a proof body.
LIST_RE = r"\\begin\{(?:itemize|enumerate|description)\}"

# A stage label with no semantic title: "Step 2." / \emph{Step 2} / \paragraph{Step 2.}
GENERIC_STEP_RE = (r"(?:\\(?:emph|textit|textbf|paragraph|subparagraph)\{\s*Step~?\s*\d+\s*[.:]?\s*\})"
                   r"|(?m:^\s*Step~?\s*\d+\s*[.:]\s*$)")

# A Location value that is a TeX label (checked for existence); anything else is free text.
LABEL_SHAPED_RE = r"^[A-Za-z][\w\-]*:[\w:\-.]+$"

# --- Concision and main-line rules (Codex threadId 01a23d3b-d98c-7971-9e79-6dfc36a13a87) ---
# A hedge phrase is "new" when its surrounding text (this many characters each side,
# whitespace-collapsed, lower-cased) does not occur anywhere in the before manuscript.
HEDGE_CONTEXT_CHARS = 25
# POLISH_MAP.json "replacements" may remove only auxiliary units, never a main result.
REPLACEABLE_KINDS = {"lemma", "proposition", "corollary", "claim", "fact", "property"}
REPLACEMENT_BY = ["label", "citation", "schema"]
# Lock purposes that may stand in for a removed re-proof.
REPLACEMENT_LOCK_PURPOSES = {"standard_tool", "load_bearing"}
# A relocation must point at a restatement of the same claim.
RELOCATION_MIN_SIMILARITY = 0.85
