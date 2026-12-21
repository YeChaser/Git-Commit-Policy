# Commit Quick Reference & Integration Guide

## 1. Initial Setup (Once per Local Clone)

```bash
bash .commitkit/scripts/setup.sh
```

## 2. Daily Workflow

```bash
# 1) Create a branch containing the Fix-ID or Req-ID (prepare-commit-msg will prefill trailers)
git checkout -b fix/PROJ-20261215-scan-timeout
# or for a feature:
git checkout -b feat/PROJ-REQ-20261215-async-io

# 2) Edit the commit message using the template (never use --no-verify)
git commit
```

## 3. Template Quick Reference

### Bug Fix (`fix`)
```text
fix(net): increase scan timeout from 5s to 10s

Symptom:
Timeout errors occur intermittently under high latency.

Root-Cause:
The 5s wait timeout is too short for slow peers.

Changes:
Increase timeout to 10s and clean up pending state on failure.

Fix-ID: PROJ-20261215-scan-timeout
Severity: P1
Affected: main, release/v2.0
```

### Feature (`feat`)
```text
feat(core): add async wakeup interface

Requirement:
Support non-blocking wakeup events for low-power targets.

Design:
Map hardware RTC and watchdog sources to a unified wakeup event API.

Changes:
Implement async_wakeup_source_get() and add unit tests.

Req-ID: PROJ-REQ-20261215-async-wakeup
Affected: main, develop
```

### Cross-Branch Backport (`cherry-pick -x`)
```bash
git cherry-pick -x <origin-sha>
```
- `prepare-commit-msg` preserves the original `Fix-ID`/`Req-ID` and appends `Backport-Of: <origin-sha>`.
- Never rewrite the original `Fix-ID` / `Req-ID` during a backport.

### Multi-Commit Series (`Fix-Part`)
- Share the same `Fix-ID` or `Req-ID` and increment `Fix-Part` as a positive integer without a denominator: `Fix-Part: 1`, `Fix-Part: 2`, `Fix-Part: 3`...
- Gaps or duplicate part numbers on the same branch are rejected.

## 4. Local Validation & Self-Test

```bash
python3 .commitkit/scripts/commit_lint.py --message-file <msg-file>
bash .commitkit/scripts/selftest.sh
```

## 5. Generic CI Integration (Optional)

In any CI platform (GitHub Actions, GitLab CI, Jenkins, Gitea Actions), fetch full history and run:

```bash
python3 .commitkit/scripts/commit_lint.py \
  --range "$BASE_COMMIT..$HEAD_COMMIT" \
  --target-branch "$TARGET_REF" \
  --strict-policy
bash .commitkit/scripts/selftest.sh
```
