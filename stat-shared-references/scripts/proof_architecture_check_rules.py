"""
Rule data for proof_architecture_check.py. Data only.

Policy source: proof-architecture-register.md (format and dispositions), converged
with Codex (threadId 01a232d1-bccc-7e41-83ee-3b19560c3840) after arXiv 2611.08412
showed AI-written proofs cite almost nothing and inline every intermediate.

Bump RULES_VERSION on any change.
"""

RULES_VERSION = "1.2.0"

# Register table: the first Markdown table whose header has all of these columns
# (compared lower-case, hyphen/space-insensitive).
REQUIRED_COLUMNS = ["id", "kind", "statement", "sources", "consumers",
                    "disposition", "reason", "lock site", "location"]

# Kind -> allowed dispositions. Atomic values; free text lives in the Reason column.
DISPOSITIONS = {
    "known-result": ["IMPORT", "REPROVE_ATTRIBUTED", "NOT_SAME", "PENDING"],
    "shared-intermediate": ["EXTRACT", "INLINE", "PENDING"],
}
PENDING = "PENDING"
REASON_REQUIRED = {"NOT_SAME", "INLINE"}

# Disposition -> the cited_results.lock.md purpose its Lock site row must carry.
# IMPORT may rest on a standard tool in its canonical form (proof-strategy.md whitelist;
# floor source_checked) or on a load-bearing result (full applicability gate).
LOCK_PURPOSE = {"IMPORT": {"load_bearing", "standard_tool"}, "REPROVE_ATTRIBUTED": {"attribution"}}

# Dispositions that must name a paper location before drafting.
LOCATION_REQUIRED_AT_DRAFT = {"IMPORT", "REPROVE_ATTRIBUTED", "EXTRACT", "INLINE"}

# Cell values treated as empty.
EMPTY_CELLS = {"", "-", "—", "–", "n/a", "na", "none"}

# Register IDs (minted only here; packages copy SI IDs into `reuse-id`).
ID_RE = r"^(?:KR|SI)-\d+$"
KIND_PREFIX = {"known-result": "KR", "shared-intermediate": "SI"}

# One Sources entry: <package path relative to the register>#O<k>.
SOURCE_RE = r"^(?P<path>[^#]+?)#(?P<oid>O\d+)$"

# Package discovery under --packages-root: file name (lower-cased) starts with
# this prefix and ends with .md. Covers PROOF_PACKAGE_<slug>_<date>.md and
# audit/07_repairs/<issue-id>/proof_package.md.
PACKAGE_PREFIX = "proof_package"
SKIP_DIRS = {".git", "__pycache__", "node_modules"}

# Shared intermediates are defined by having two or more consumers.
MIN_SHARED_CONSUMERS = 2

# --- Result follow-through (the "consequence pass") ---
# Main Results: the authoritative list of main results; never inferred from TeX.
MAIN_COLUMNS = ["id", "main result", "planned role", "tex label"]
MAIN_ID_RE = r"^MR-\d+$"
# One row per (main result, kind): every kind is considered and decided.
FOLLOW_COLUMNS = ["result", "kind", "claim", "disposition", "reason", "location"]
FOLLOW_KINDS = ["corollary", "recovers-known", "boundary-case", "prior-work-link"]
FOLLOW_DISPOSITIONS = ["INCLUDE", "NONE", "PENDING"]
