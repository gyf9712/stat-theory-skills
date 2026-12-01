"""
Rule data for proof_gap_scan.py. Data only, no logic.

Bump RULES_VERSION when any value here changes. proof_gap_scan.py stamps a
sha256 digest of (script body + this file, CRLF normalized to LF) into every
report for provenance.
"""

RULES_VERSION = "1.3.1"

# --- Status vocabulary (must match proof-writer SKILL.md and proof-closure-machinery.md) ---

STATUS_PROVABLE = "PROVABLE AS STATED"
STATUS_WEAKEN = "AFTER WEAKENING"          # canonical short form of "PROVABLE AFTER WEAKENING / EXTRA ASSUMPTION"
STATUS_NOT_JUSTIFIED = "NOT CURRENTLY JUSTIFIED"

# Accepted spellings (compared after normalize(): casefold, hyphen/underscore/space
# runs collapsed to one space). Longest alias is consumed first, so
# "provable after weakening / extra assumption" is ONE candidate, not two.
STATUS_ALIASES = {
    "provable as stated": STATUS_PROVABLE,
    "provable after weakening / extra assumption": STATUS_WEAKEN,
    "provable after weakening": STATUS_WEAKEN,
    "after weakening": STATUS_WEAKEN,
    "not currently justified": STATUS_NOT_JUSTIFIED,
}

# Legacy (round 1) package vocabulary. Still accepted for packages produced by
# older tooling, but a proof-writer package never uses it (see WRITER_* below).
VERIFICATION_VERIFIED = "Verified"
VERIFICATION_CONDITIONAL = "Conditionally verified"
VERIFICATION_GAP = "Gap found"
VERIFICATION_STATUSES = [VERIFICATION_VERIFIED, VERIFICATION_CONDITIONAL, VERIFICATION_GAP]

# Per-unit verification statuses. The authoritative list is `verification_status`
# in stat-shared-references/enums.json; proof_gap_scan.py loads it at run time.
# These built-ins are used only when the key is missing (the scan then emits a WARN).
BUILTIN_VERIFICATION_ENUM = [
    "INDEPENDENTLY_CHECKED", "EXACT_STATEMENT_CHECKED", "LOCAL_EXCERPT_ONLY", "NOT_CHECKED", "REFUTED", "PENDING",
]
BUILTIN_VERIFICATION_SATISFYING_PASS = ["INDEPENDENTLY_CHECKED", "EXACT_STATEMENT_CHECKED"]
# The five per-unit statuses (proof-audit-schema.md section 4). Optional key
# `unit_verification_status` in enums.json overrides this list (no WARN when absent).
BUILTIN_UNIT_VERIFICATION = ["Verified", "Conditionally verified", "Gap found", "Incorrect", "Not checked"]
# The only verification value a proof-writer package may carry.
VERIFICATION_NOT_CHECKED = "NOT_CHECKED"
# Extra spellings (normalized alias -> canonical enum value).
VERIFICATION_ENUM_ALIASES = {
    "not independently reviewed": "NOT_CHECKED",   # round 1 wording of proof-writer
}

# Writer result: a separate field from Verification (round 2). Optional key
# `writer_result` in enums.json overrides this list.
WRITER_RESULTS = ["DRAFTED_COMPLETE", "BLOCKED"]
WRITER_RESULT_DRAFTED = "DRAFTED_COMPLETE"
WRITER_RESULT_BLOCKED = "BLOCKED"

# --- Obligation closure typing ---

# The three typed states an obligation may terminate in.
CLOSURE_STATES = ["CLOSED-LOCAL", "CLOSED-CITED", "BLOCKED"]

# Required sub-fields per state. Missing any is STRUCTURAL-INCOMPLETE.
# (CLOSED-LOCAL's "closed at" may sit inline on the header line; the others are sub-bullets.)
# Field names are compared after normalize() so "source-status" == "Source status".
REQUIRED_FIELDS = {
    "CLOSED-LOCAL": ["closed at"],
    "CLOSED-CITED": ["clause used", "assumption map", "conclusion fit", "source-status"],
    "BLOCKED": ["statement", "bridge attempted", "failure reason", "alternative considered"],
}

# Allowed values for the typed fields (canonical spelling).
CONCLUSION_FITS = ["exact", "stronger than needed", "weaker-with-bridge"]
SOURCE_STATUSES = ["checked-now", "local-excerpt", "unverified-source"]

# Extra accepted phrasings (normalized alias -> canonical). The canonical
# spellings themselves are accepted automatically with hyphen/space equivalence.
# "weaker than needed with explicit bridge" is the wording in proof-strategy.md (Trap 6).
CONCLUSION_FIT_ALIASES = {
    "weaker than needed with explicit bridge": "weaker-with-bridge",
    "weaker than needed with bridge": "weaker-with-bridge",
    "weaker with explicit bridge": "weaker-with-bridge",
}
SOURCE_STATUS_ALIASES = {}

# The conclusion-fit value that obligates a bridge derivation.
FIT_REQUIRING_BRIDGE = "weaker-with-bridge"

# source-status value that downgrades a provable package to Conditionally verified.
SOURCE_STATUS_UNVERIFIED = "unverified-source"

# --- Attribution metadata (WARN; mechanical, but never blocks closure) ---
# A CLOSED-LOCAL obligation whose local derivation re-proves a known result may carry
# this trio (proof-construction.md). proof-writer has no web tools, so every value is
# recall-only by construction. Paper assembly resolves it via PROOF_ARCHITECTURE.md
# (proof_architecture_check.py); malformed metadata is a WARN here, a FAIL there.
ATTRIBUTION_KEYS = ["attribution-candidate", "source-hint", "relation"]
ATTRIBUTION_STATE = "CLOSED-LOCAL"
ATTRIBUTION_RELATIONS = ["exact", "special-case", "variant"]
# A borrowed proof template is technique inheritance, not attribution of a result.
ATTRIBUTION_RELATION_REDIRECTS = {"proof-template": "record it under Anchors and Borrowing (technique_inheritance), not as an attribution-candidate"}
# A recalled theorem/lemma number stated as fact (source-hint must stay a hint).
# Matched case-insensitively: "Theorem 2", "theorem~2", "Lemma A.3", "Thm. 3.1", "Prop-4", "Theorem II".
RECALLED_NUMBER_RE = r"(?i)\b(?:theorem|thm|lemma|lem|proposition|prop|corollary|cor)\.?[\s~-]*(?:[a-z]\.?\d|\d|[ivx]+\b)"
# Optional pointer to a shared-intermediate row minted by PROOF_ARCHITECTURE.md.
REUSE_ID_KEY = "reuse-id"
# reuse-id points only at shared-intermediate rows (proof-architecture-register.md).
REGISTER_ID_RE = r"^SI-\d+$"

# --- Advisory only (CANDIDATE; never affects exit code, brittle by nature) ---

# Gap-hiding tells: (label, regex body). The scanner wraps each body in word
# boundaries (also not adjacent to a hyphen) and matches case-insensitively; every
# occurrence is reported with its line number. A hit in the Proof body is advisory:
# it may be a legitimate use or live inside a quotation, so it never hard-fails.
HEDGE_PATTERNS = [
    ("clearly", r"clearly"),
    ("obviously", r"obviously"),
    ("it can be shown", r"it\s+can\s+(?:easily\s+)?be\s+shown"),
    ("by standard arguments", r"by\s+(?:a\s+)?standard\s+arguments?"),
    ("by similar arguments", r"by\s+(?:a\s+)?(?:similar|analogous)\s+arguments?"),
    ("the rest is similar", r"the\s+rest\s+is\s+(?:similar|routine|analogous)"),
    ("we omit the details", r"we\s+omit\s+(?:the\s+)?(?:details|proof)"),
    ("details are routine", r"(?:the\s+)?details\s+are\s+(?:routine|standard|omitted)"),
    ("it is easy to see", r"it\s+is\s+(?:easy|straightforward)\s+to\s+(?:see|check|verify|show)"),
    ("it follows immediately", r"it\s+follows\s+(?:immediately|trivially)"),
    ("trivially", r"trivially"),
    ("straightforward", r"straightforward(?:ly)?"),
    ("well known", r"well[\s-]+known"),
    ("one can check", r"one\s+(?:can|may)\s+(?:easily\s+)?(?:check|verify|see|show)"),
    ("analogous", r"analogous(?:ly)?"),
    ("left to the reader", r"(?:left|leave|leaving)\s+(?:it\s+|this\s+|them\s+)?(?:as\s+an\s+exercise\s+)?to\s+the\s+reader"),
    ("without loss of generality", r"without\s+loss\s+of\s+generality|WLOG"),
]
HEDGE_PHRASES = [label for label, _ in HEDGE_PATTERNS]

# Canonical ID patterns (word-bounded). Obligations are defined in the ledger,
# bridges in the proof.
ID_OBLIGATION = r"\bO\d+\b"
ID_BRIDGE = r"\bB\d+\b"
