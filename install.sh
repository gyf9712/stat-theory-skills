#!/usr/bin/env bash
# Install stat-theory-skills into ~/.claude/skills/
# Usage: bash install.sh [--force]

set -euo pipefail

SKILL_DIR="${HOME}/.claude/skills"
SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/skills"
FORCE="${1:-}"

if [[ ! -d "${SOURCE_DIR}" ]]; then
  echo "ERROR: source skills/ directory not found at ${SOURCE_DIR}"
  exit 1
fi

mkdir -p "${SKILL_DIR}"

echo "Installing stat-theory-skills → ${SKILL_DIR}"
echo ""

for skill_path in "${SOURCE_DIR}"/*/; do
  skill_name="$(basename "${skill_path}")"
  target="${SKILL_DIR}/${skill_name}"

  if [[ -d "${target}" && "${FORCE}" != "--force" ]]; then
    echo "  [SKIP] ${skill_name} (already exists — use --force to overwrite)"
    continue
  fi

  rm -rf "${target}"
  cp -r "${skill_path}" "${target}"
  echo "  [OK]   ${skill_name}"
done

# Install shared reference files (proof-strategy etc.) into stat-shared-references/.
# Files are copied individually so we do not clobber stat-shared-references/
# content owned by stat-writing-skills.
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SHARED_SRC="${REPO_DIR}/stat-shared-references"
SHARED_DST="${SKILL_DIR}/stat-shared-references"

if [[ -d "${SHARED_SRC}" ]]; then
  mkdir -p "${SHARED_DST}"
  echo ""
  echo "Installing shared references → ${SHARED_DST}"
  for f in "${SHARED_SRC}"/*.md; do
    [[ -e "${f}" ]] || continue
    fname="$(basename "${f}")"
    target="${SHARED_DST}/${fname}"
    if [[ -e "${target}" && "${FORCE}" != "--force" ]]; then
      echo "  [SKIP] ${fname} (already exists — use --force to overwrite)"
      continue
    fi
    cp "${f}" "${target}"
    echo "  [OK]   ${fname}"
  done

  # Install the scripts/ subdirectory (proof_index.py etc.) wholesale.
  if [[ -d "${SHARED_SRC}/scripts" ]]; then
    mkdir -p "${SHARED_DST}/scripts"
    for s in "${SHARED_SRC}/scripts"/*.py; do
      [[ -e "${s}" ]] || continue
      cp "${s}" "${SHARED_DST}/scripts/"
      echo "  [OK]   scripts/$(basename "${s}")"
    done
  fi

  # Install the examples/ subdirectory (worked specimens extracted from skill
  # bodies per MAINTENANCE.md). Skills reference these by path, so a missing
  # examples/ leaves dangling pointers in the installed skills.
  if [[ -d "${SHARED_SRC}/examples" ]]; then
    mkdir -p "${SHARED_DST}/examples"
    for e in "${SHARED_SRC}/examples"/*.md; do
      [[ -e "${e}" ]] || continue
      cp "${e}" "${SHARED_DST}/examples/"
      echo "  [OK]   examples/$(basename "${e}")"
    done
  fi

  # Proof-audit machinery: JSON registries, the proofaudit package, its tests,
  # the optional theory-pattern library and benchmark fixtures. Copied as trees
  # (without __pycache__) so a re-install refreshes them.
  for j in enums.json artifact-paths.json; do
    [[ -e "${SHARED_SRC}/${j}" ]] && cp "${SHARED_SRC}/${j}" "${SHARED_DST}/${j}" && echo "  [OK]   ${j}"
  done
  for d in scripts/proofaudit scripts/tests theory-patterns fixtures tools; do
    if [[ -d "${SHARED_SRC}/${d}" ]]; then
      rm -rf "${SHARED_DST}/${d}"
      mkdir -p "$(dirname "${SHARED_DST}/${d}")"
      cp -r "${SHARED_SRC}/${d}" "${SHARED_DST}/${d}"
      find "${SHARED_DST}/${d}" -name __pycache__ -type d -prune -exec rm -rf {} +
      echo "  [OK]   ${d}/"
    fi
  done
fi

echo ""
echo "Done. Available skills:"
echo "  /proofcheck        — verify mathematical proofs"
echo "  /proof-checker     — adjudicate a proofcheck run (separate role)"
echo "  /proof-repair      — literature-backed repair plans"
echo "  /proof-writer      — write rigorous corrected proofs"
echo "  /theory-design     — design a theoretical framework from scratch"
echo "  /theory-sharpen    — strengthen theoretical results"
echo "  /theory-simulation — bridge theory and Monte Carlo verification"
echo ""
echo "⚠️  IMPORTANT: These skills require Claude Opus for proper mathematical reasoning."
echo "   Before invoking any skill, run in Claude Code:"
echo "     /model opus"
echo ""
echo "   Or set Opus as default in ~/.claude/settings.json:"
echo '     { "model": "opus", "effortLevel": "high" }'
echo ""
echo "Optional: enable Codex cross-review (independent second opinion). codex-cli 0.154+ has no"
echo "codex mcp-server; register the bundled codex-exec bridge (same codex / codex-reply tools, runs codex exec):"
echo "  claude mcp remove codex -s user    # only if an old codex mcp-server registration exists"
echo "  claude mcp add codex -s user -- python3 ${SHARED_DST}/tools/codex-exec/server.py"
echo "  (Windows: use the full path of a real python.exe; restart Claude Code afterwards)"
