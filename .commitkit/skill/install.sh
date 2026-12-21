#!/usr/bin/env bash
# Install the universal git-commit Skill into AI coding platforms (Claude / Codex / Antigravity, etc.)
# Usage:
#   bash install.sh              # Symlink into global Claude, Codex, and AGY skill directories
#   bash install.sh --copy       # Copy files instead of symlinking (for standalone use)
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_NAME="git-commit"
MODE="link"
if [ "${1:-}" = "--copy" ]; then
  MODE="copy"
fi

TARGETS=(
  "${HOME}/.claude/skills/${SKILL_NAME}"
  "${HOME}/.agents/skills/${SKILL_NAME}"
  "${HOME}/.codex/skills/${SKILL_NAME}"
  "${HOME}/.gemini/config/skills/${SKILL_NAME}"
)

for dest in "${TARGETS[@]}"; do
  mkdir -p "$(dirname "$dest")"
  rm -rf "$dest"
  if [ "$MODE" = "copy" ]; then
    cp -r "$SKILL_DIR" "$dest"
    echo "COPIED -> $dest"
  else
    ln -s "$SKILL_DIR" "$dest"
    echo "LINKED -> $dest"
  fi
done

echo "Done: ${SKILL_NAME} installed to global Claude / Codex / AGY skill directories."
