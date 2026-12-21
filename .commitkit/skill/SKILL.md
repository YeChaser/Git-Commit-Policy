---
name: git-commit
description: >-
  Universal standardized Git commit authoring and validation skill. Discovers
  repository commit policies, branch registries, and lint scripts before
  committing, generates compliant messages, enforces per-branch ID uniqueness
  and cross-branch traceability, and supports fix/feat/revert/backport and
  denominator-free Fix-Part series across any Git repository and Agent Skills
  platform (Claude Code, Codex, Antigravity, etc.).
---

# Standard Git Commit Writer

This skill does one thing: **discover and follow the target repository's commit policy to produce well-structured, ID-unique, and traceability-complete commits.**

---

## Step 1: Discover Repository Policy

Before running `git commit`, locate the repository root (`git rev-parse --show-toplevel`) and check for policy files in the following priority order:

1. **Machine-readable policy & branch registry** (highest priority):
   - `.commitkit/policy/commit-policy.yml`
   - `.commitkit/policy/branch-sync.yml`
2. **Templates & documentation**:
   - `.commitkit/gitmessage`
   - `.commitkit/docs/commit-guide.md` / `CONTRIBUTING.md`
3. **Local validator**:
   - `.commitkit/scripts/commit_lint.py`

> Always read these files when present to obtain the repository's actual `id_patterns`, `required_trailers`, `required_sections`, `active/maintenance/archive` branches, and allowed `scope` values.
> If the repository has not deployed `.commitkit`, fall back to the generic rules in Step 3.

---

## Step 2: Inspect Staged Changes & Branch Context

Run read-only commands to inspect the working tree:

```bash
git status --short
git diff --cached --stat
git diff --cached
git branch --show-current
```

If nothing is staged, confirm with the user which files to `git add`; **never** stage unrelated changes automatically.

### Atomicity Check (Mandatory)
- Check whether `git diff --cached` mixes **multiple unrelated fixes or features**, or mixes a large upstream/vendor sync with business logic changes.
- If mixed changes are found: **stop before committing** and propose splitting into separate atomic commits with distinct `Fix-ID` or `Req-ID` values.

---

## Step 3: Author a Compliant Commit Message

### 3.1 Subject Format
```text
<type>(<scope>): <one-line summary>
```
- `type`: `fix` | `feat` | `revert` | `perf` | `refactor` | `build` | `docs` | `test` | `chore`
- `scope`: follow `.commitkit/gitmessage` or use the module/directory name (`[a-z0-9._/-]+`).

### 3.2 Required Sections & Trailers

| `type` | Required Body Sections | Required Trailers (final paragraph, fixed order) |
|---|---|---|
| `fix` | `Symptom:` / `Root-Cause:` / `Changes:` | `Fix-ID` -> `Severity` -> `Affected` |
| `feat` | `Requirement:` (or `Background:`) / `Design:` (or `Solution:`) / `Changes:` | `Req-ID` -> `Affected` |
| `revert` | `Reason:` / `Impact:` | `Revert-Fix-ID` -> `Severity` |
| Others (`chore`/`build`/`docs`/`refactor`/`perf`/`test`) | Describe the purpose (add `Vendor-Sync: <ver>` for upstream syncs) | Optional (must be valid if IDs are provided) |

### 3.3 Uniqueness & Cross-Branch Sync Rules

1. **ID Format & Generation**:
   - Follow `id_patterns` in `commit-policy.yml` when present.
   - Default convention: `<PROJECT>-YYYYMMDD-<slug>` for `fix`, `<PROJECT>-REQ-YYYYMMDD-<slug>` for `feat`, or issue tracker IDs such as `PROJ-1234`.
   - If the current branch name contains a valid ID (e.g. `fix/PROJ-20261215-xxx`), extract and reuse it; otherwise confirm the ticket ID or `<slug>` with the user rather than inventing one silently.
2. **Per-Branch Uniqueness**:
   - Check recent branch history (`git log --format=%B -n 200`) for the same `Fix-ID` or `Req-ID`:
     - Do **not** reuse an existing ID for an unrelated commit.
     - For multi-commit series solving the same issue/feature, use **denominator-free positive integers**: `Fix-Part: 1`, `Fix-Part: 2`, `Fix-Part: 3`..., incrementing consecutively. Never use `1/2` format.
3. **Sync Scope (`Affected` / `Not-Affected`)**:
   - If `branch-sync.yml` exists, explicitly list affected branches from `active` (and `maintenance` when applicable). Never use `all`, `*`, or `archive` branches.
   - Explain unaffected active branches with `Not-Affected: <branch> reason="..."`.
4. **Cross-Branch Backport (`cherry-pick`)**:
   - Use `git cherry-pick -x <origin-sha>`.
   - **Never rewrite the original `Fix-ID` / `Req-ID`**; keep `(cherry picked from commit <sha>)` at the end of the body and add `Backport-Of: <origin-sha>` in the trailer block.
5. **Trailer Placement**:
   - All `Key: value` trailers must reside in the **final paragraph** with no blank lines or prose interspersed.

---

## Step 4: Validate and Commit

1. **Write to a temporary file** (e.g. `/tmp/commit_msg.txt`).
2. **Run validation** (when `.commitkit/scripts/commit_lint.py` exists):
   ```bash
   python3 .commitkit/scripts/commit_lint.py --message-file /tmp/commit_msg.txt --strict-policy
   ```
   Fix any reported errors before retrying.
3. **Commit**:
   ```bash
   git commit -F /tmp/commit_msg.txt
   rm -f /tmp/commit_msg.txt
   ```
4. **Strict Prohibitions**:
   - **Never** bypass hooks with `git commit --no-verify`.
   - **Never** commit template placeholders such as `TODO`, `TBD`, `one-line summary`, or `P?`.
