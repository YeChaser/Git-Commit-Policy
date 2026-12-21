#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commit_lint.py -- Generic commit message policy & uniqueness checker.

Modes:
  --message-file FILE   validate one message file ('-' = stdin)  # commit-msg hook
  --range A..B          validate every non-merge commit in a git range  # CI
  --commits-file FILE   validate commits listed in FILE, one sha per line  # pre-receive
  --message TEXT        validate a literal message (for tests)

Optional:
  --target-branch REF   check per-branch ID & Fix-Part uniqueness against REF

Exit code 1 when any ERROR is found.
"""
import argparse
import copy
import datetime
import os
import re
import subprocess
import sys
import unicodedata

try:
    import yaml
except ImportError:
    yaml = None

TYPE_RE = re.compile(r"^(fix|feat|revert|build|docs|refactor|perf|test|chore)(\([a-z0-9._/-]+\))?: .+$")
SEV_RE = re.compile(r"^P[0-3]$")
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
TRAILER_RE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):[ \t]*(.*)$")
SECTION_RE = re.compile(r"^\s*([^\s:：]{1,20})\s*[:：]\s*(.*)$")
PLACEHOLDER_SECTION_RE = re.compile(r"^(TODO|TBD|N/A|\.\.\.)$")

KNOWN_TRAILERS = [
    "Fix-ID", "Req-ID", "Revert-Fix-ID", "Severity", "Affected", "Not-Affected",
    "Sync-Skip", "Sync-Scope", "Backport-Of", "Fix-Part", "Vendor-Sync",
    "Security", "Sync-Mode", "Emergency", "Signed-off-by", "Co-Authored-By",
    "Reviewed-by", "Acked-by", "Tested-by", "Change-Id",
]

DEFAULT_POLICY = {
    "id_patterns": {
        "fix": r"^([A-Z][A-Z0-9]*-\d{8}-[a-z0-9][a-z0-9-]*|[A-Z][A-Z0-9]*(-[A-Z0-9]+)*-\d+)$",
        "req": r"^([A-Z][A-Z0-9]*-REQ-\d{8}-[a-z0-9][a-z0-9-]*|[A-Z][A-Z0-9]*(-[A-Z0-9]+)*-\d+)$",
    },
    "required_trailers": {
        "default": ["Fix-ID", "Severity", "Affected"],
        "fix": ["Fix-ID", "Severity", "Affected"],
        "feat": ["Req-ID", "Affected"],
        "revert": ["Revert-Fix-ID", "Severity"],
        "build": [],
        "docs": [],
        "chore": [],
        "test": [],
        "refactor": [],
        "perf": [],
    },
    "required_sections": {
        "fix": ["Symptom", "Root-Cause", "Changes"],
        "feat": [["Requirement", "Background"], ["Design", "Solution"], ["Changes"]],
        "revert": ["Reason", "Impact"],
    },
    "enforce_unique_id_per_branch": True,
    "verify_backport_source": True,
    "require_backport_of": True,
    "require_revert_fix_id": True,
    "enforce_trailer_order": True,
    "allow_git_revert_subject": True,
    "branch_name_pattern": (
        r"^(main|master|develop[A-Za-z0-9._-]*|"
        r"release_[A-Za-z0-9._-]+|"
        r"[A-Za-z][A-Za-z0-9._-]*/[A-Za-z0-9._/-]+)$"
    ),
    "fix_part_pattern": r"^[1-9][0-9]*$",
    "exempt_rules": [
        {"subject_regex": r"^Merge "},
        {"subject_regex": r'^Revert "Merge'},
    ],
    "exempt_subjects": [],
    "exempt_authors": [],
    "emergency": {"trailer": "Emergency", "allow_missing_sections": True},
}


def deep_merge(base, override):
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_policy(path, strict=False):
    policy = copy.deepcopy(DEFAULT_POLICY)
    if path and os.path.exists(path):
        if yaml is None:
            msg = "PyYAML is not installed; cannot parse policy file: %s" % path
            if strict:
                raise RuntimeError(msg)
            print("WARN  %s; falling back to built-in default policy" % msg, file=sys.stderr)
        else:
            with open(path, encoding="utf-8") as fp:
                policy = deep_merge(policy, yaml.safe_load(fp) or {})
    elif strict and path:
        raise RuntimeError("Policy file does not exist: %s" % path)
    return policy


def resolve_repo_file(path, repo):
    if os.path.isabs(path) or os.path.exists(path):
        return path
    try:
        root = git("rev-parse", "--show-toplevel", cwd=repo).strip()
    except RuntimeError:
        return path
    candidate = os.path.join(root, path)
    return candidate if os.path.exists(candidate) else path


def load_branch_registry(repo, policy_path=None):
    """Return dict {'active': set, 'maintenance': set, 'archive': set} or None."""
    candidates = []
    if policy_path:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(policy_path)), "branch-sync.yml"))
    candidates.append(resolve_repo_file(".commitkit/policy/branch-sync.yml", repo))
    reg_path = next((p for p in candidates if os.path.exists(p)), candidates[-1])
    if not (yaml and os.path.exists(reg_path)):
        return None
    with open(reg_path, encoding="utf-8") as fp:
        data = yaml.safe_load(fp) or {}
    branches = data.get("branches") or {}
    if not isinstance(branches, dict):
        return None
    out = {"active": set(), "maintenance": set(), "archive": set()}
    for group in ("active", "maintenance", "archive"):
        for item in branches.get(group) or []:
            if isinstance(item, str):
                out[group].add(item)
            elif isinstance(item, dict) and item.get("name"):
                out[group].add(item["name"])
    return out


def strip_comments(text, char="#"):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(char))


def last_paragraph(lines):
    """Return (lines_before, last_paragraph_lines). Trailing blanks ignored."""
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    start = end
    while start > 0 and lines[start - 1].strip():
        start -= 1
    return lines[:start], lines[start:end]


def parse_trailers(para):
    out = []
    for line in para:
        m = TRAILER_RE.match(line)
        if not m:
            return None
        out.append((m.group(1), m.group(2).strip()))
    return out


def section_content(body_lines, name, all_sections):
    """Return the text under 'name:', or None when the section is absent."""
    for i, line in enumerate(body_lines):
        m = re.match(r"^\s*" + re.escape(name) + r"\s*[:：]\s*(.*)$", line)
        if not m:
            continue
        inline = m.group(1).strip()
        if inline:
            return inline
        chunks = []
        for follow in body_lines[i + 1:]:
            m2 = SECTION_RE.match(follow)
            if m2 and m2.group(1) in all_sections:
                break
            if follow.strip():
                chunks.append(follow.strip())
        return "\n".join(chunks)
    return None


def display_width(text):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def required_trailers(policy, ctype):
    if ctype == "unknown":
        return []
    cfg = policy.get("required_trailers", [])
    if isinstance(cfg, dict):
        return cfg.get(ctype, cfg.get("default", []))
    return cfg or []


def is_exempt_commit(subject, author, policy, changed_files_fn=None):
    for rule in policy.get("exempt_rules", []):
        if not isinstance(rule, dict):
            continue
        if rule.get("author_contains"):
            if not author or rule["author_contains"].lower() not in author.lower():
                continue
        if rule.get("subject_regex"):
            if not re.search(rule["subject_regex"], subject):
                continue
        if rule.get("paths_only"):
            if changed_files_fn is None:
                continue
            files = changed_files_fn()
            allowed = set(rule["paths_only"])
            if not files or not all(f in allowed for f in files):
                continue
        return True
    if any(re.search(pat, subject) for pat in policy.get("exempt_subjects", [])):
        return True
    if author and any(a.lower() in author.lower() for a in policy.get("exempt_authors", [])):
        return True
    return False


def validate_message(msg, policy, label="", branch_registry=None):
    errors, warnings = [], []
    msg = strip_comments(msg)
    lines = msg.rstrip("\n").splitlines()
    if not lines or not lines[0].strip():
        return ["Empty commit message"], warnings, {}
    subject = lines[0].strip()

    if is_exempt_commit(subject, "", policy):
        return [], warnings, {}

    type_match = TYPE_RE.match(subject)
    if not type_match:
        if policy.get("allow_git_revert_subject") and subject.startswith('Revert "'):
            ctype = "revert"
        else:
            errors.append(
                "Subject must match '<type>(<scope>): <summary>' where type is "
                "fix/feat/revert/build/docs/refactor/perf/test/chore"
            )
            ctype = "unknown"
    else:
        ctype = type_match.group(1)
        if ctype in ("fix", "feat") and not type_match.group(2):
            warnings.append("%s commits should include a scope, e.g. %s(net): ..." % (ctype, ctype))
    if re.search(r"(one-line summary|TODO|TBD|<[^>]+>)", subject) or "(scope)" in subject:
        errors.append("Subject still contains template placeholders; replace with a real summary")
    if display_width(subject) > 100:
        warnings.append("Subject display width %d > 100; consider keeping it under 72 chars" % display_width(subject))

    body, para = last_paragraph(lines[1:])
    req = required_trailers(policy, ctype)
    trailers = parse_trailers(para) if para else None
    if trailers is None and req:
        errors.append("The final paragraph must contain only trailers ('Key: value'), without prose mixed in")
    if trailers is None:
        body = lines[1:]

    tmap = {}
    if trailers:
        for k, v in trailers:
            tmap.setdefault(k, []).append(v)
            if k not in KNOWN_TRAILERS:
                warnings.append("Unknown trailer: %s" % k)

    for key in req:
        if not tmap.get(key):
            errors.append("Missing required trailer: %s" % key)

    id_patterns = policy.get("id_patterns", {})
    fix_id_re = re.compile(id_patterns.get("fix", DEFAULT_POLICY["id_patterns"]["fix"]))
    req_id_re = re.compile(id_patterns.get("req", DEFAULT_POLICY["id_patterns"]["req"]))
    branch_re = re.compile(policy.get("branch_name_pattern", DEFAULT_POLICY["branch_name_pattern"]))
    part_re = re.compile(policy.get("fix_part_pattern", DEFAULT_POLICY["fix_part_pattern"]))

    fid = (tmap.get("Fix-ID") or [""])[0]
    if fid and not fix_id_re.match(fid):
        errors.append("Invalid Fix-ID format: %s (e.g. PROJ-20261214-scan-timeout or ISSUE-4777)" % fid)

    rid = (tmap.get("Req-ID") or [""])[0]
    if rid and not req_id_re.match(rid):
        errors.append("Invalid Req-ID format: %s (e.g. PROJ-REQ-20261214-async-io or REQ-1234)" % rid)

    if fid and rid:
        errors.append("A single commit cannot contain both Fix-ID and Req-ID")

    sev = (tmap.get("Severity") or [""])[0]
    if sev and not SEV_RE.match(sev):
        errors.append("Severity must be P0, P1, P2, or P3: %s" % sev)

    for value in tmap.get("Revert-Fix-ID", []):
        if not (fix_id_re.match(value) or req_id_re.match(value)):
            errors.append("Invalid Revert-Fix-ID format: %s" % value)

    for value in tmap.get("Backport-Of", []):
        if not SHA_RE.match(value):
            errors.append("Backport-Of must be a 7-40 char hex sha: %s" % value)

    emergency = (tmap.get(policy.get("emergency", {}).get("trailer", "Emergency")) or [""])[0].strip().lower()
    emergency = emergency in ("yes", "true", "1")
    if emergency and sev and sev not in ("P0", "P1"):
        errors.append("Emergency is only allowed for P0/P1, current Severity: %s" % sev)

    if tmap.get("Affected") and not any(v.strip() for v in tmap["Affected"]):
        errors.append("Affected cannot be empty; use Not-Affected with a reason if no sync is needed")

    branch_sets = {"Affected": set(), "Not-Affected": set(), "Sync-Skip": set()}
    for key in ("Affected", "Not-Affected", "Sync-Skip"):
        for value in tmap.get(key, []):
            branch_part = re.split(r"\s+(?:reason|approved-by|until)=", value, maxsplit=1)[0]
            for branch in re.findall(r"([A-Za-z0-9._/#-]+)", branch_part):
                if branch in ("all", "*"):
                    errors.append("%s cannot use 'all' or '*'; list branches explicitly" % key)
                elif not branch_re.match(branch):
                    errors.append("%s contains invalid branch name: %s" % (key, branch))
                else:
                    branch_sets[key].add(branch)
                    if branch_registry and key == "Affected":
                        if branch in branch_registry["archive"]:
                            errors.append("Affected cannot target archived branch: %s" % branch)
                        elif branch not in branch_registry["active"] and branch not in branch_registry["maintenance"]:
                            warnings.append("Affected branch is not registered in .commitkit/policy/branch-sync.yml: %s" % branch)
            if key in ("Not-Affected", "Sync-Skip"):
                m = re.search(r'reason="([^"]*)"', value)
                if not m or not m.group(1).strip():
                    errors.append('%s must include non-empty reason="...": %s' % (key, value))
            if key == "Sync-Skip":
                if not re.search(r'approved-by="[^"]+"', value):
                    errors.append('Sync-Skip must include approved-by="..."')
                um = re.search(r'until="(\d{4}-\d{2}-\d{2})"', value)
                if not um:
                    errors.append('Sync-Skip must include until="YYYY-MM-DD"')
                else:
                    try:
                        until_date = datetime.date.fromisoformat(um.group(1))
                        if until_date < datetime.date.today():
                            warnings.append("Sync-Skip has expired (%s): %s" % (um.group(1), value))
                    except ValueError:
                        errors.append("Invalid Sync-Skip until date: %s" % um.group(1))
    overlap = branch_sets["Affected"] & branch_sets["Not-Affected"]
    if overlap:
        errors.append("Branch cannot appear in both Affected and Not-Affected: %s" % ", ".join(sorted(overlap)))

    raw_sections = policy.get("required_sections", {}).get(ctype, [])
    all_sections = set()
    for names in policy.get("required_sections", {}).values():
        for item in names:
            if isinstance(item, list):
                all_sections.update(item)
            else:
                all_sections.add(item)

    for spec in raw_sections:
        candidates = spec if isinstance(spec, list) else [spec]
        matched_name, content = None, None
        for name in candidates:
            c = section_content(body, name, all_sections)
            if c is not None:
                matched_name, content = name, c
                break
        problem = None
        if content is None:
            problem = "Missing required section: %s:" % "/".join(candidates)
        elif not content.strip():
            problem = "Empty required section: %s:" % matched_name
        elif PLACEHOLDER_SECTION_RE.match(content.strip()):
            problem = "Section still contains placeholder text: %s:" % matched_name
        if problem:
            if emergency and policy.get("emergency", {}).get("allow_missing_sections", True):
                warnings.append(problem + " (downgraded to warning due to Emergency)")
            else:
                errors.append(problem)

    if policy.get("require_backport_of") and "(cherry picked from commit " in msg:
        if not tmap.get("Backport-Of"):
            errors.append("Backport commit is missing Backport-Of: <origin-sha>")
    if policy.get("require_revert_fix_id") and ctype == "revert":
        if not tmap.get("Revert-Fix-ID"):
            errors.append("Revert commit is missing Revert-Fix-ID")

    if tmap.get("Fix-Part"):
        part = tmap["Fix-Part"][0]
        if not part_re.match(part):
            errors.append("Fix-Part must be a positive integer without a denominator (1, 2, 3...): %s" % part)

    if policy.get("enforce_trailer_order") and trailers:
        keys = [k for k, _ in trailers]
        needs_id = any(k in req for k in ("Fix-ID", "Req-ID", "Revert-Fix-ID"))
        has_id = any(k in keys for k in ("Fix-ID", "Req-ID", "Revert-Fix-ID"))
        if needs_id or has_id:
            if keys[0] not in ("Fix-ID", "Req-ID", "Revert-Fix-ID"):
                errors.append("First trailer must be Fix-ID, Req-ID, or Revert-Fix-ID")
            if len(keys) > 1 and "Severity" in keys and keys[1] != "Severity":
                errors.append("Second trailer must be Severity")

    if label:
        errors = ["%s: %s" % (label, e) for e in errors]
    return errors, warnings, tmap


def git(*args, cwd=None, input_text=None):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, input=input_text)
    if p.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), p.stderr.strip()))
    return p.stdout


def extract_id_and_part(tmap):
    fid = (tmap.get("Fix-ID") or [""])[0]
    rid = (tmap.get("Req-ID") or [""])[0]
    cid = fid or rid
    part = (tmap.get("Fix-Part") or [None])[0]
    part_num = int(part) if part and part.isdigit() else None
    return cid, part_num


def collect_target_history_ids(repo, target_branch):
    """Scan target_branch (oldest -> newest) and return active {id: set_of_parts_or_None}."""
    active = {}
    try:
        out = git("log", "--reverse", "--no-merges", "--format=%B%x1e", target_branch, cwd=repo)
    except RuntimeError:
        return active
    for record in out.split("\x1e"):
        msg = strip_comments(record).strip()
        if not msg:
            continue
        _, para = last_paragraph(msg.splitlines()[1:])
        trailers = parse_trailers(para) if para else None
        if not trailers:
            continue
        tmap = {}
        for k, v in trailers:
            tmap.setdefault(k, []).append(v)
        for rev_id in tmap.get("Revert-Fix-ID", []):
            active.pop(rev_id, None)
        cid, part_num = extract_id_and_part(tmap)
        if cid:
            active.setdefault(cid, set()).add(part_num)
    return active


def verify_backport_commit(repo, backport_sha, expected_id, label):
    try:
        obj_type = git("cat-file", "-t", backport_sha, cwd=repo).strip()
    except RuntimeError:
        return "%s: Backport-Of target commit does not exist: %s" % (label, backport_sha)
    if obj_type != "commit":
        return "%s: Backport-Of is not a valid commit object: %s" % (label, backport_sha)
    if expected_id:
        orig_msg = strip_comments(git("show", "-s", "--format=%B", backport_sha, cwd=repo))
        _, para = last_paragraph(orig_msg.splitlines()[1:])
        trailers = parse_trailers(para) if para else None
        if trailers:
            tmap = {}
            for k, v in trailers:
                tmap.setdefault(k, []).append(v)
            orig_id, _ = extract_id_and_part(tmap)
            if orig_id and orig_id != expected_id:
                return "%s: Backport-Of (%s) has ID %s, which mismatches %s (rewriting IDs on backport is forbidden)" % (
                    label, backport_sha[:8], orig_id, expected_id
                )
    return None


def validate_shas(repo, shas, policy, target_branch=None, branch_registry=None):
    all_errors, all_warnings = [], []
    if not shas:
        return all_errors, all_warnings

    fmt = "--format=%H%x1f%an <%ae>%x1f%B%x1e"
    out = git("log", "--no-walk", "--no-merges", "--reverse", "--stdin", fmt, cwd=repo, input_text="\n".join(shas))

    records = []
    for record in out.split("\x1e"):
        record = record.strip("\n")
        if not record.strip():
            continue
        fields = record.split("\x1f", 2)
        if len(fields) == 3:
            records.append((fields[0].strip(), fields[1].strip(), fields[2]))

    history_ids = collect_target_history_ids(repo, target_branch) if (
        target_branch and policy.get("enforce_unique_id_per_branch", True)
    ) else {}
    seen_in_range = {}

    for sha, author, msg in records:
        subject = msg.splitlines()[0].strip() if msg.splitlines() else ""

        def _changed_files(s=sha):
            res = git("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", s, cwd=repo)
            return [line.strip() for line in res.splitlines() if line.strip()]

        if is_exempt_commit(subject, author, policy, changed_files_fn=_changed_files):
            continue

        errors, warnings, tmap = validate_message(msg, policy, label=sha[:8], branch_registry=branch_registry)
        all_errors += errors
        all_warnings += warnings

        cid, part_num = extract_id_and_part(tmap)
        if policy.get("verify_backport_source", True):
            for bp in tmap.get("Backport-Of", []):
                if SHA_RE.match(bp):
                    err = verify_backport_commit(repo, bp, cid, sha[:8])
                    if err:
                        all_errors.append(err)

        for rev_id in tmap.get("Revert-Fix-ID", []):
            seen_in_range.pop(rev_id, None)
            history_ids.pop(rev_id, None)

        if cid and policy.get("enforce_unique_id_per_branch", True):
            seen_in_range.setdefault(cid, []).append((part_num, sha[:8]))

    if policy.get("enforce_unique_id_per_branch", True):
        for cid, items in seen_in_range.items():
            existing_parts = history_ids.get(cid, set())
            if existing_parts:
                if None in existing_parts:
                    all_errors.append("%s: ID already exists on target branch; duplicate commit rejected (%s)" % (
                        cid, ", ".join(s for _, s in items)
                    ))
                    continue
                if any(p is None for p, _ in items):
                    all_errors.append("%s: target branch already has parts %s; subsequent commits must carry consecutive Fix-Part" % (
                        cid, sorted(existing_parts)
                    ))
                    continue
                expected_start = max(existing_parts) + 1
            else:
                if len(items) == 1 and items[0][0] is None:
                    continue
                if any(p is None for p, _ in items):
                    all_errors.append("%s: appears multiple times in range without Fix-Part (%s)" % (
                        cid, ", ".join(s for _, s in items)
                    ))
                    continue
                expected_start = 1

            nums = [p for p, _ in items]
            if len(nums) != len(set(nums)):
                all_errors.append("%s: duplicate Fix-Part numbers: %s" % (cid, items))
            elif sorted(nums) != list(range(expected_start, expected_start + len(nums))):
                all_errors.append("%s: Fix-Part numbers must increment consecutively from %d, got %s" % (
                    cid, expected_start, items
                ))

    return all_errors, all_warnings


def read_commits(path):
    if path == "-":
        lines = sys.stdin.read().splitlines()
    else:
        with open(path, encoding="utf-8") as fp:
            lines = fp.read().splitlines()
    return [l.strip() for l in lines if l.strip() and not l.lstrip().startswith("#")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--message-file")
    ap.add_argument("--message")
    ap.add_argument("--range", dest="rev_range")
    ap.add_argument("--commits-file")
    ap.add_argument("--target-branch", help="Target branch ref for per-branch ID uniqueness checks, e.g. origin/main")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--policy", default=".commitkit/policy/commit-policy.yml")
    ap.add_argument("--strict-policy", action="store_true", help="Fail if the policy file or PyYAML is missing")
    args = ap.parse_args()

    try:
        policy_path = resolve_repo_file(args.policy, args.repo)
        policy = load_policy(policy_path, strict=args.strict_policy)
    except RuntimeError as exc:
        print("ERROR " + str(exc), file=sys.stderr)
        sys.exit(1)

    branch_registry = load_branch_registry(args.repo, policy_path)

    if args.rev_range:
        shas = git("rev-list", "--no-merges", args.rev_range, cwd=args.repo).split()
        errors, warnings = validate_shas(
            args.repo, shas, policy, target_branch=args.target_branch, branch_registry=branch_registry
        )
    elif args.commits_file:
        errors, warnings = validate_shas(
            args.repo, read_commits(args.commits_file), policy,
            target_branch=args.target_branch, branch_registry=branch_registry
        )
    elif args.message_file:
        text = sys.stdin.read() if args.message_file == "-" else open(args.message_file, encoding="utf-8").read()
        errors, warnings, _ = validate_message(text, policy, branch_registry=branch_registry)
    elif args.message is not None:
        errors, warnings, _ = validate_message(args.message, policy, branch_registry=branch_registry)
    else:
        ap.error("One of --message-file, --message, --range, or --commits-file is required")

    for w in warnings:
        print("WARN  " + w)
    for e in errors:
        print("ERROR " + e)
    if errors:
        print("\nCommit message violates policy. See .commitkit/docs/commit-guide.md or .commitkit/gitmessage.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
