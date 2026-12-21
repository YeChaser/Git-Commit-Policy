#!/usr/bin/env bash
# Policy self-test: verifies commit_lint.py, commit-policy.yml, and branch-sync.yml rules and uniqueness checks.
set -euo pipefail

root=$(git rev-parse --show-toplevel)
lint="python3 $root/.commitkit/scripts/commit_lint.py"
policy="$root/.commitkit/policy/commit-policy.yml"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

pass=0
fail=0

expect_ok() {
  local name=$1; shift
  if "$@" >/dev/null 2>&1; then
    pass=$((pass + 1))
  else
    echo "FAIL [expect_ok] $name" >&2
    "$@" || true
    fail=$((fail + 1))
  fi
}

expect_no() {
  local name=$1; shift
  if "$@" >/dev/null 2>&1; then
    echo "FAIL [expect_no] $name (unexpectedly passed)" >&2
    fail=$((fail + 1))
  else
    pass=$((pass + 1))
  fi
}

# 1. Valid fix (including active branches main and release/v2.0)
cat > "$tmp/valid_fix" <<'EOF'
fix(net): increase scan timeout from 5s to 10s

Symptom:
Intermittent -2 timeout errors occur under weak signal conditions.

Root-Cause:
The scan callback does not return within 5s, so the semaphore wait times out prematurely.

Changes:
Increase timeout to 10s and add state cleanup on failure.

Fix-ID: PROJ-20261214-scan-timeout
Severity: P1
Affected: main, release/v2.0
Not-Affected: develop reason="develop uses an independent async scan path"
EOF
expect_ok "valid_fix" $lint --message-file "$tmp/valid_fix" --policy "$policy" --repo "$root" --strict-policy

# 2. Valid feat (Req-ID + Requirement/Design/Changes)
cat > "$tmp/valid_feat" <<'EOF'
feat(core): add async wakeup source interface

Requirement:
Support reporting hardware wakeup reasons for low-power targets.

Design:
Map hardware watchdog and RTC wakeup sources in the power driver.

Changes:
Implement async_wakeup_source_get() and add unit tests.

Req-ID: PROJ-REQ-20261214-async-wakeup
Affected: develop
EOF
expect_ok "valid_feat" $lint --message-file "$tmp/valid_feat" --policy "$policy" --repo "$root" --strict-policy

# 3. Invalid fix (missing Affected)
cat > "$tmp/bad_fix_no_affected" <<'EOF'
fix(net): fix scan timeout issue

Symptom:
Scan times out.

Root-Cause:
Timeout threshold is too short.

Changes:
Increase timeout.

Fix-ID: PROJ-20261214-scan-timeout
Severity: P1
EOF
expect_no "bad_fix_no_affected" $lint --message-file "$tmp/bad_fix_no_affected" --policy "$policy" --repo "$root" --strict-policy

# 4. Affected targets archived branch master -> reject
cat > "$tmp/bad_archived_branch" <<'EOF'
fix(net): fix scan timeout

Symptom:
Scan times out.

Root-Cause:
Timeout is too short.

Changes:
Set timeout to 10s.

Fix-ID: PROJ-20261214-scan-timeout
Severity: P1
Affected: master
EOF
expect_no "bad_archived_branch" $lint --message-file "$tmp/bad_archived_branch" --policy "$policy" --repo "$root" --strict-policy

# 5. Affected and Not-Affected conflict -> reject
cat > "$tmp/conflict_affected" <<'EOF'
fix(net): fix scan timeout

Symptom:
Scan times out.

Root-Cause:
Timeout is too short.

Changes:
Set timeout to 10s.

Fix-ID: PROJ-20261214-scan-timeout
Severity: P1
Affected: main
Not-Affected: main reason="contradictory"
EOF
expect_no "conflict_affected" $lint --message-file "$tmp/conflict_affected" --policy "$policy" --repo "$root" --strict-policy

# 6. Legacy Fix-Part: 1/2 -> reject (must be positive integer without denominator)
cat > "$tmp/bad_fix_part_denom" <<'EOF'
fix(net): fix timer release order

Symptom:
Crash during long-running stress test.

Root-Cause:
Timer freed before callback completes.

Changes:
Adjust teardown order.

Fix-ID: PROJ-20261214-timer-uaf
Severity: P0
Affected: main
Fix-Part: 1/2
EOF
expect_no "bad_fix_part_denom" $lint --message-file "$tmp/bad_fix_part_denom" --policy "$policy" --repo "$root" --strict-policy

# 7. Valid Fix-Part: 1 -> pass
cat > "$tmp/good_fix_part" <<'EOF'
fix(net): fix timer release order

Symptom:
Crash during long-running stress test.

Root-Cause:
Timer freed before callback completes.

Changes:
Adjust teardown order.

Fix-ID: PROJ-20261214-timer-uaf
Severity: P0
Affected: main
Fix-Part: 1
EOF
expect_ok "good_fix_part" $lint --message-file "$tmp/good_fix_part" --policy "$policy" --repo "$root" --strict-policy

# 8. Emergency is only allowed for P0/P1; P2 -> reject
cat > "$tmp/emergency_p2" <<'EOF'
fix(net): emergency test

Fix-ID: PROJ-20261214-emerg
Severity: P2
Affected: main
Emergency: yes
EOF
expect_no "emergency_p2" $lint --message-file "$tmp/emergency_p2" --policy "$policy" --repo "$root" --strict-policy

# 9. Temporary git repo tests: per-branch ID uniqueness, Fix-Part continuity, Backport-Of consistency, release-bot exemption
repo="$tmp/test_repo"
git init -q "$repo"
git -C "$repo" config user.name "dev"
git -C "$repo" config user.email "dev@example.com"
mkdir -p "$repo/.commitkit/policy"
cp "$policy" "$repo/.commitkit/policy/commit-policy.yml"
cp "$root/.commitkit/policy/branch-sync.yml" "$repo/.commitkit/policy/branch-sync.yml"

echo "init" > "$repo/a.c"
git -C "$repo" add .
git -C "$repo" commit -q -m "chore: initial repo setup"
git -C "$repo" branch -M base

# 9a. release-bot + bump version subject + only version.yml -> exempt
echo "version: 2" > "$repo/version.yml"
git -C "$repo" add version.yml
GIT_AUTHOR_NAME="release-bot" GIT_AUTHOR_EMAIL="release-bot@example.com" \
GIT_COMMITTER_NAME="release-bot" GIT_COMMITTER_EMAIL="release-bot@example.com" \
git -C "$repo" commit -q -m "Bump release version to 2.0.1"
expect_ok "exempt_release_bot" $lint --range "HEAD~1..HEAD" --repo "$repo" --policy "$repo/.commitkit/policy/commit-policy.yml" --strict-policy

# 9b. Regular user spoofing release subject or touching source code -> reject
echo "int x = 1;" > "$repo/a.c"
git -C "$repo" add a.c
git -C "$repo" commit -q -m "Bump release version to 2.0.2"
expect_no "reject_spoofed_release_bot" $lint --range "HEAD~1..HEAD" --repo "$repo" --policy "$repo/.commitkit/policy/commit-policy.yml" --strict-policy

# 9c. Merge a Fix-ID onto main (without Fix-Part)
git -C "$repo" checkout -q -b main base
echo "int y = 1;" > "$repo/b.c"
git -C "$repo" add b.c
git -C "$repo" commit -q -F "$tmp/valid_fix"
orig_sha=$(git -C "$repo" rev-parse HEAD)

# 9d. Resubmit the same Fix-ID on the same branch -> reject (per-branch ID uniqueness)
git -C "$repo" checkout -q -b dup_mr main
echo "int z = 1;" > "$repo/c.c"
git -C "$repo" add c.c
git -C "$repo" commit -q -F "$tmp/valid_fix"
expect_no "reject_duplicate_id_on_branch" $lint --range "main..dup_mr" --target-branch "main" --repo "$repo" --policy "$repo/.commitkit/policy/commit-policy.yml" --strict-policy

# 9e. Consecutive Fix-Part (1, 2 pass; gap 1, 3 reject)
git -C "$repo" checkout -q -b part_ok main
echo "p1" > "$repo/p1.c"
git -C "$repo" add p1.c
git -C "$repo" commit -q -F "$tmp/good_fix_part"
sed 's/Fix-Part: 1/Fix-Part: 2/' "$tmp/good_fix_part" > "$tmp/good_fix_part2"
echo "p2" > "$repo/p2.c"
git -C "$repo" add p2.c
git -C "$repo" commit -q -F "$tmp/good_fix_part2"
expect_ok "consecutive_fix_part" $lint --range "main..part_ok" --target-branch "main" --repo "$repo" --policy "$repo/.commitkit/policy/commit-policy.yml" --strict-policy

git -C "$repo" checkout -q -b part_gap main
echo "p1" > "$repo/p1.c"
git -C "$repo" add p1.c
git -C "$repo" commit -q -F "$tmp/good_fix_part"
sed 's/Fix-Part: 1/Fix-Part: 3/' "$tmp/good_fix_part" > "$tmp/bad_fix_part3"
echo "p3" > "$repo/p3.c"
git -C "$repo" add p3.c
git -C "$repo" commit -q -F "$tmp/bad_fix_part3"
expect_no "reject_gap_fix_part" $lint --range "main..part_gap" --target-branch "main" --repo "$repo" --policy "$repo/.commitkit/policy/commit-policy.yml" --strict-policy

# 9f. Backport-Of with rewritten Fix-ID -> reject
git -C "$repo" checkout -q -b backport_bad base
sed 's/PROJ-20261214-scan-timeout/PROJ-20261214-other-id/' "$tmp/valid_fix" > "$tmp/backport_mismatch"
printf "Backport-Of: %s\n" "$orig_sha" >> "$tmp/backport_mismatch"
echo "bp" > "$repo/bp.c"
git -C "$repo" add bp.c
git -C "$repo" commit -q -F "$tmp/backport_mismatch"
expect_no "reject_backport_id_mismatch" $lint --range "base..backport_bad" --repo "$repo" --policy "$repo/.commitkit/policy/commit-policy.yml" --strict-policy

echo "selftest: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
