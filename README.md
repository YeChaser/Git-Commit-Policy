# Git-Commit-Policy (`.commitkit`)

A lightweight, platform-agnostic commit message policy, Git hook, and cross-branch traceability toolkit.

It enforces structured commit messages, per-branch `Fix-ID` / `Req-ID` uniqueness, denominator-free `Fix-Part` ordering, and explicit branch sync declarations across local hooks, CI pipelines, and server-side `pre-receive` gates.

## Features

- **Structured Commit Format**: Enforces Conventional-style `<type>(<scope>): <summary>` subjects, required body sections, and ordered trailer blocks.
- **Dual-Track Traceability**:
  - `fix` commits track `Fix-ID`, `Severity` (`P0`–`P3`), and `Affected` branches.
  - `feat` commits track `Req-ID` and `Affected` branches.
  - `revert` commits track `Revert-Fix-ID` and `Severity`.
- **Per-Branch Uniqueness & `Fix-Part` Series**: Prevents duplicate `Fix-ID` / `Req-ID` reuse on the same branch while supporting multi-commit series via consecutive positive integers (`Fix-Part: 1`, `2`, `3`, ...).
- **Backport Integrity**: `prepare-commit-msg` normalizes `git cherry-pick -x` and adds `Backport-Of: <sha>`; `commit_lint.py` verifies that the target commit exists and its `Fix-ID` / `Req-ID` was not rewritten.
- **Branch Registry Validation**: Validates `Affected` / `Not-Affected` / `Sync-Skip` trailers against `.commitkit/policy/branch-sync.yml` (`active`, `maintenance`, and `archive` branches).
- **Smart Prefill Hook**: Extracts `Fix-ID` / `Req-ID` from branch names (e.g., `fix/PROJ-20261215-scan-timeout`), prefills `Affected`, and populates `Revert-Fix-ID` on `git revert`.
- **AI Agent Skill Included**: Ships with a portable `git-commit` Agent Skill (`.commitkit/skill/SKILL.md`) for Claude Code, Codex, and Antigravity.

## Repository Structure

```text
.commitkit/
├── docs/
│   └── commit-guide.md          # Quick reference & CI integration guide
├── gitmessage                   # Git commit message template
├── hooks/
│   ├── commit-msg               # Runs commit_lint.py on commit
│   ├── post-commit              # Non-blocking reminder for cherry-pick/revert
│   └── prepare-commit-msg       # Prefills IDs, Affected, and Backport-Of
├── policy/
│   ├── branch-sync.yml          # Active, maintenance, and archive branch registry
│   └── commit-policy.yml        # Policy rules, regexes, and exemptions
├── scripts/
│   ├── commit_lint.py           # Core policy & uniqueness validator
│   ├── pre-receive              # Generic server-side Git pre-receive hook
│   ├── prepare_commit_msg.py    # Message normalization & prefill script
│   ├── selftest.sh              # Self-test suite (14 test cases)
│   └── setup.sh                 # One-time local clone hook/template installer
└── skill/
    ├── SKILL.md                 # Universal git-commit Agent Skill
    └── install.sh               # Skill installer for AI coding tools
```

## Prerequisites

- **Git**
- **Python >= 3.8**
- **PyYAML** (`python3 -m pip install --user pyyaml`)

## Quick Start

### 1. Local Setup (Once per Clone)

```bash
bash .commitkit/scripts/setup.sh
```

This configures local `core.hooksPath`, `commit.template`, and `commit.cleanup`, and ensures hook and script permissions are executable.

### 2. Run the Self-Test Suite

```bash
bash .commitkit/scripts/selftest.sh
```

### 3. Daily Commit Workflow

```bash
# Create a branch containing the Fix-ID or Req-ID
git checkout -b fix/PROJ-20261215-scan-timeout
# or
git checkout -b feat/PROJ-REQ-20261215-async-io

# Commit using the prefilled template (never bypass with --no-verify)
git commit
```

## Commit Format Summary

| Type | Required Body Sections | Required Trailers (Final Paragraph) |
|---|---|---|
| `fix` | `Symptom:` / `Root-Cause:` / `Changes:` | `Fix-ID`, `Severity`, `Affected` |
| `feat` | `Requirement:` (or `Background:`) / `Design:` (or `Solution:`) / `Changes:` | `Req-ID`, `Affected` |
| `revert` | `Reason:` / `Impact:` | `Revert-Fix-ID`, `Severity` |
| `build`, `docs`, `chore`, `test`, `refactor`, `perf` | Optional | Optional |

### Example (`fix`)

```text
fix(net): increase scan timeout from 5s to 10s

Symptom:
Intermittent timeout errors occur under high latency.

Root-Cause:
The 5s wait timeout is too short for slow peers.

Changes:
Increase timeout to 10s and clean up pending state on failure.

Fix-ID: PROJ-20261215-scan-timeout
Severity: P1
Affected: main, release/v2.0
Not-Affected: develop reason="develop uses an independent async scan path"
```

For `feat`, `revert`, `Fix-Part`, `Emergency`, and `cherry-pick -x` details, see [commit-guide.md](.commitkit/docs/commit-guide.md).

## CI & Server-Side Integration

### CI Pipeline

Fetch full Git history and run `commit_lint.py` across the merge/PR commit range:

```bash
python3 .commitkit/scripts/commit_lint.py \
  --range "$BASE_COMMIT..$HEAD_COMMIT" \
  --target-branch "$TARGET_REF" \
  --strict-policy
```

### Server-Side `pre-receive` Hook

Deploy `.commitkit/scripts/pre-receive` to your bare repository's `hooks/pre-receive` (with `commit_lint.py` installed at `/usr/local/bin/git-commit-lint` and `commit-policy.yml` at `/etc/git-policy/commit-policy.yml`, or override via `LINT` and `POLICY` environment variables).

## Agent Skill Installation

Install the `git-commit` skill globally for Claude Code, Codex, and Antigravity:

```bash
bash .commitkit/skill/install.sh          # Symlink (recommended)
# or
bash .commitkit/skill/install.sh --copy   # Copy standalone files
```
