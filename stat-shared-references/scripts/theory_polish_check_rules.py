"""
Rule data for theory_polish_check.py. Data only.

Policy source: stat-theory-polish (stat-writing-skills) and the "Mathematical
Register and Readability (Big Four)" section of stat-theory-writing.md; tiers
converged with Codex (threadId 01a23321-4021-7940-bfd4-6b8e46a13476): only
identity and proof-coverage losses are mechanical FAILs; statement and
dependency changes are REVIEW; style signals are CANDIDATE.

Bump RULES_VERSION on any change.
"""

RULES_VERSION = "1.2.0"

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

# --- Draft mode and shared writing rules (Codex threadId 01a23d73-1cdb-7ee2-b424-45c209b894ef) ---
# Proof opening that announces a plan instead of making the first move (CANDIDATE).
# "It suffices to ..." and "We first outline the construction ..." are not flagged.
ROADMAP_OPENER_RE = (r"(?i)^\s*(?:the\s+proof\s+(?:proceeds\s+in|is\s+divided\s+into|consists\s+of)\b"
                     r"|we\s+(?:first\s+)?(?:outline|sketch)\s+the\s+(?:proof|argument|main\s+idea)\b"
                     r"|we\s+proceed\s+in\s+(?:two|three|four|five|six|several|\d+)\s+steps\b)")
# Proof closing that recaps instead of ending at the target display (CANDIDATE).
RECAP_CLOSE_RE = r"(?i)^\s*(?:in\s+summary|to\s+summari[sz]e|summari[sz]ing)\b"
# A main-text sentence is a global pointer for a zone when it names the zone and speaks of
# the proofs as a whole ("All proofs are in the Appendix"); a sentence that gives a section
# number or a \ref to a zone section is a specific pointer instead. A sentence that names the
# zone, says "proof" and \refs main results points at those results' proofs only.
# Matched case-insensitively. The proofs words and the zone word must share a clause.
ZONE_WORDS = {"appendix": r"\b(?:appendix|appendices)\b",
              "supplement": r"\b(?:supplement|supplementary|supplemental)\b"}
GLOBAL_POINTER_RE = r"\b(?:proofs|proved|proven|technical\s+(?:details|lemmas|results|arguments))\b"
PROOF_WORD_RE = r"(?i)\b(?:proofs?|proved|proven)\b"
# A printed number after a zone or section word: "Appendix B", "Section S.2", "Sec. S2", "§S.3".
SPECIFIC_LOCATOR_RE = (r"(?i)(?:\b(?:Appendix|Appendices|Supplement(?:a(?:ry|l)\s+(?:Material|Section))?|Section|Sections)"
                       r"|\bSec\.|§)[\s~]*(?:[A-Z](?:\.?\d+)*|S[.\-]?\d+(?:\.\d+)*|\d+(?:\.\d+)*)\b")
# Generic words that introduce a printed section number. Zone words ("Appendix B",
# "Supplement S.3") are matched separately, against the zone they name.
SECTION_WORDS = r"(?:\b(?:Section|Sections)\b|\bSec\.|§)"
# Words that, with a printed number, name a result of a given kind ("Lemma S.4" names a lemma only).
RESULT_KIND_WORDS = {"theorem": "Theorems?", "lemma": "Lemmas?", "proposition": "Propositions?",
                     "corollary": "Corollar(?:y|ies)", "condition": "Conditions?", "claim": "Claims?",
                     "fact": "Facts?", "property": "Propert(?:y|ies)", "remark": "Remarks?",
                     "assumption": "Assumptions?", "definition": "Definitions?", "example": "Examples?"}
# A negated clause ("The Supplement contains no proofs") is not a pointer.
NEGATION_RE = r"(?i)\b(?:no|not|none|neither|nor|without)\b|n't\b"
# A proof titled as a sketch or outline does not count as a proof (proof_index_rules.SKETCH_TITLE_RE).
# An explicit zone locator in a per-result pointer: it must resolve to a section holding the proof.
ZONE_LOCATOR_RE = {
    "appendix": r"(?i)\b(?:Appendix|Appendices)[\s~]*(?:[A-Z](?:\.?\d+)*|\d+(?:\.\d+)*)\b",
    "supplement": (r"(?i)\bSupplement(?:a(?:ry|l)\s+(?:Material|Section))?[\s~]*(?:S[.\-]?\d+(?:\.\d+)*|[A-Z]"
                   r"(?:\.?\d+)*|\d+(?:\.\d+)*)\b|(?:\b(?:Section|Sections)|\bSec\.|§)[\s~]*S[.\-]?\d+(?:\.\d+)*\b"),
}
# A generic numeric locator ("Section 3") whose clause ties it to a zone: "Section 3 of the
# Supplement", "Section 3 in the Appendix". {num} and {zone} are filled in by the checker.
GENERIC_ZONE_LOCATOR = r"(?i)(?:\b(?:Section|Sections)|\bSec\.|§)[\s~]*{num}\s+(?:of|in)\s+(?:the\s+)?(?:{zone})"
# Earlier items of a printed list before the number being looked up: "Theorems 1 and 2",
# "Lemmas S.2, S.3 and S.4", "Appendices~\ref{a} and~\ref{b}".
NUMBER_LIST_PREFIX = (r"(?:(?:\\ref\{[^}]*\}|S?[.\-]?\d+(?:\.\d+)*|[A-Z](?:\.?\d+)*)"
                      r"[\s~]*(?:,\s*and|,|and|&)[\s~]*)*")
# A printed range between two list items: "Theorems 1--3", "Lemmas~\ref{a}--\ref{c}", "Lemmas S.2 to S.4".
RANGE_ITEM = r"(\\ref\{[^}]*\}|[A-Z]?[.\-]?\d+(?:\.\d+)*)"
RANGE_RE = RANGE_ITEM + r"[\s~]*(?:--|–|—|-|\bto\b|\bthrough\b)[\s~]*" + RANGE_ITEM
# POLISH_MAP.json keys; each value is an object.
MAP_KEYS = {"renames", "relocations", "replacements", "cuts", "splits"}
