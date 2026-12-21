#!/usr/bin/env bash
# One-time setup for repository-level commit policy hooks. Safe to re-run (idempotent).
set -euo pipefail
root=$(git rev-parse --show-toplevel)
kit=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
kit_rel=$(python3 -c 'import os,sys; print(os.path.relpath(sys.argv[1], sys.argv[2]))' "$kit" "$root")
hooks_rel="$kit_rel/hooks"
template_rel="$kit_rel/gitmessage"
cd "$root"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 (>=3.8) is required" >&2
  exit 1
fi
python3 - <<'PY' || { echo "ERROR: Python >= 3.8 is required" >&2; exit 1; }
import sys
assert sys.version_info >= (3, 8), sys.version
PY
if ! python3 -c 'import yaml' >/dev/null 2>&1; then
  echo "ERROR: PyYAML is required. Install with: python3 -m pip install --user pyyaml" >&2
  exit 1
fi

old=$(git config --local --get core.hooksPath || true)
if [ -n "$old" ] && [ "$old" != "$hooks_rel" ]; then
  echo "WARN: core.hooksPath was '$old' and will be overwritten; migrate any custom hooks to $kit_rel/hooks/"
fi

git config --local core.hooksPath "$hooks_rel"
git config --local commit.template "$template_rel"
git config --local commit.cleanup strip
chmod +x "$kit/hooks/prepare-commit-msg" "$kit/hooks/commit-msg" "$kit/hooks/post-commit" \
         "$kit/scripts/commit_lint.py" "$kit/scripts/prepare_commit_msg.py" "$kit/scripts/selftest.sh"

echo "OK: core.hooksPath=$(git config --get core.hooksPath)"
echo "OK: commit.template=$(git config --get commit.template)"
echo "OK: commit.cleanup=$(git config --get commit.cleanup)"
echo "Verify: 'git commit' opens the template; non-compliant messages are rejected by commit-msg."
