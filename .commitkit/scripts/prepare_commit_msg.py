#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prepare_commit_msg.py -- prefill and normalize Git commit messages.

Called by .commitkit/hooks/prepare-commit-msg:
    prepare-commit-msg <msg-file> <source> [<sha>]

What it does:
  1. Normalizes `git cherry-pick -x`: moves "(cherry picked from commit ...)"
     into the body and adds Backport-Of when missing.
  2. For `git revert`, fills Revert-Fix-ID from the reverted commit (Fix-ID or Req-ID)
     and adds the Reason / Impact section skeleton.
  3. If the branch name contains a Fix-ID or Req-ID
     (e.g. fix/PROJ-20261214-scan-timeout or feat/PROJ-REQ-20261214-async-io),
     fills Fix-ID / Req-ID / Severity / Affected when missing or still a placeholder.
  4. Never overwrites a message that already has a real Fix-ID or Req-ID trailer.
"""
import os
import re
import subprocess
import sys

try:
    import yaml
except ImportError:
    yaml = None

FIX_ID_RE = re.compile(r"([A-Z][A-Z0-9]*-\d{8}-[a-z0-9][a-z0-9-]*)")
REQ_ID_RE = re.compile(r"([A-Z][A-Z0-9]*-REQ-\d{8}-[a-z0-9][a-z0-9-]*)")
TRAILER_RE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):[ \t]*(.*)$")
CHERRY_RE = re.compile(r"^\(cherry picked from commit ([0-9a-f]{7,40})\)\s*$")
REVERT_RE = re.compile(r"^This reverts commit ([0-9a-f]{7,40})\.", re.M)

PLACEHOLDER_FIX_IDS = ("", "PROJ-YYYYMMDD-slug", "PROJECT-YYYYMMDD-slug")
PLACEHOLDER_REQ_IDS = ("", "PROJ-REQ-YYYYMMDD-slug", "PROJECT-REQ-YYYYMMDD-slug")


def git(*args):
    p = subprocess.run(["git", *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else ""


def last_para(lines):
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    start = end
    while start and lines[start - 1].strip():
        start -= 1
    return start, end


def parse_trailers(lines):
    out = []
    for line in lines:
        m = TRAILER_RE.match(line)
        if not m:
            return None
        out.append([m.group(1), m.group(2).strip()])
    return out


def set_trailer(trailers, key, value):
    """Set key=value if absent or different. Return True when changed."""
    for item in trailers:
        if item[0] == key:
            if item[1] != value:
                item[1] = value
                return True
            return False
    trailers.append([key, value])
    return True


def normalize_order(trailers, first):
    first_items = [t for t in trailers if t[0] == first]
    sev = [t for t in trailers if t[0] == "Severity"]
    rest = [t for t in trailers if t[0] not in (first, "Severity")]
    return first_items + sev + rest


def iter_registered_branches(cfg):
    branches = cfg.get("branches", {})
    if isinstance(branches, list):
        for item in branches:
            if isinstance(item, dict) and item.get("name"):
                yield item
    elif isinstance(branches, dict):
        for group in ("active", "maintenance"):
            for item in branches.get(group) or []:
                if isinstance(item, str):
                    yield {"name": item}
                elif isinstance(item, dict) and item.get("name"):
                    yield item


def resolve_registered_branch(branch, cfg):
    items = list(iter_registered_branches(cfg))
    names = {item["name"] for item in items}
    for cand in (branch, "origin/" + branch):
        if cand in names:
            return cand
    upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    if upstream:
        short_up = upstream[len("origin/"):] if upstream.startswith("origin/") else upstream
        if short_up in names:
            return short_up
        if upstream in names:
            return upstream
    best_name, best_dist = None, None
    for item in items:
        bname = item["name"]
        base = git("merge-base", "HEAD", "origin/" + bname) or git("merge-base", "HEAD", bname)
        if not base:
            continue
        dist_s = git("rev-list", "--count", "%s..HEAD" % base)
        if dist_s.isdigit():
            dist = int(dist_s)
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_name = bname
    return best_name


def compute_affected(branch):
    root = git("rev-parse", "--show-toplevel")
    kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg_path = os.path.join(root, ".commitkit", "policy", "branch-sync.yml")
    if not os.path.exists(cfg_path):
        cfg_path = os.path.join(kit, "policy", "branch-sync.yml")
    if not (yaml and os.path.exists(cfg_path)):
        return ""
    with open(cfg_path, encoding="utf-8") as fp:
        cfg = yaml.safe_load(fp) or {}
    target = resolve_registered_branch(branch, cfg) if branch else None
    if not target:
        return ""
    return target[len("origin/"):] if target.startswith("origin/") else target


def split_message(lines):
    cherry = None
    cherry_in_body = False
    while lines and not lines[-1].strip():
        lines.pop()
    if lines:
        m = CHERRY_RE.match(lines[-1].strip())
        if m:
            cherry = m.group(1)
            lines.pop()
            while lines and not lines[-1].strip():
                lines.pop()
    start, end = last_para(lines)
    trailers = parse_trailers(lines[start:end]) if end > start else None
    if trailers is None:
        body = lines[:]
        trailers = []
    else:
        body = lines[:start]
    kept = []
    for line in body:
        m = CHERRY_RE.match(line.strip())
        if m:
            cherry = cherry or m.group(1)
            cherry_in_body = True
        else:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return kept, trailers, cherry, cherry_in_body


def add_revert_fields(body, trailers, msg):
    changed = False
    if not any(k == "Revert-Fix-ID" and v for k, v in trailers):
        m = REVERT_RE.search(msg)
        if m:
            orig = git("show", "-s", "--format=%B", m.group(1))
            fm = re.search(r"^(?:Fix-ID|Req-ID):\s*(\S+)\s*$", orig, re.M)
            if fm:
                changed |= set_trailer(trailers, "Revert-Fix-ID", fm.group(1))
    if not any(k == "Severity" and v for k, v in trailers):
        changed |= set_trailer(trailers, "Severity", "P?")

    body_text = "\n".join(body)
    for name in ("Reason", "Impact"):
        if not re.search(r"^\s*" + name + r"\s*[:：]", body_text, re.M):
            body += ["", name + ":", ""]
            changed = True
    return body, trailers, changed


def strip_commented_trailers(body, keys):
    if not keys:
        return body, False
    pat = re.compile(r"^#\s*(?:" + "|".join(re.escape(k) for k in keys) + r"):")
    new_body = [line for line in body if not pat.match(line)]
    return new_body, len(new_body) != len(body)


def main():
    path = sys.argv[1]
    source = sys.argv[2] if len(sys.argv) > 2 else ""
    if source in ("merge", "squash"):
        return

    with open(path, encoding="utf-8") as fp:
        msg = fp.read()
    lines = msg.rstrip("\n").splitlines()
    if lines and re.match(r'^(Merge |Revert "Merge)', lines[0]):
        return

    body, trailers, cherry, cherry_in_body = split_message(lines)
    needs_cherry_norm = bool(cherry) and (not cherry_in_body or not any(k == "Backport-Of" for k, _ in trailers))
    if source == "commit" and not needs_cherry_norm:
        return

    changed = False
    if cherry:
        if not any(k == "Backport-Of" for k, _ in trailers):
            set_trailer(trailers, "Backport-Of", cherry)
            changed = True
        body += ["", "(cherry picked from commit %s)" % cherry]
        if not cherry_in_body:
            changed = True

    subject = lines[0].strip() if lines else ""
    is_revert = subject.startswith('Revert "') or bool(re.match(r"^revert(\(|:)", subject))
    if subject.startswith('Revert "'):
        body, trailers, rev_changed = add_revert_fields(body, trailers, msg)
        changed |= rev_changed
        trailers = normalize_order(trailers, "Revert-Fix-ID")

    branch = git("symbolic-ref", "--short", "HEAD")
    branch_req = REQ_ID_RE.search(branch)
    branch_fix = FIX_ID_RE.search(branch) if not branch_req else None

    if branch_req and not is_revert:
        existing = next((t for t in trailers if t[0] == "Req-ID"), None)
        if existing is None:
            trailers.append(["Req-ID", branch_req.group(1)])
            changed = True
        elif existing[1] in PLACEHOLDER_REQ_IDS:
            existing[1] = branch_req.group(1)
            changed = True
    elif branch_fix and not is_revert:
        existing = next((t for t in trailers if t[0] == "Fix-ID"), None)
        if existing is None:
            trailers.append(["Fix-ID", branch_fix.group(1)])
            changed = True
        elif existing[1] in PLACEHOLDER_FIX_IDS:
            existing[1] = branch_fix.group(1)
            changed = True
        if not any(k == "Severity" and v for k, v in trailers):
            changed |= set_trailer(trailers, "Severity", "P?")

    if not any(k == "Affected" for k, _ in trailers):
        affected = compute_affected(branch)
        if affected:
            changed |= set_trailer(trailers, "Affected", affected)

    if not changed:
        return
    body, _ = strip_commented_trailers(body, {k for k, _ in trailers})
    if trailers:
        first = next((k for k in ("Revert-Fix-ID", "Req-ID", "Fix-ID") if any(t[0] == k for t in trailers)), None)
        if first:
            trailers = normalize_order(trailers, first)
    out = "\n".join(body).rstrip()
    if trailers:
        out += "\n\n" + "\n".join("%s: %s" % (k, v) for k, v in trailers)
    with open(path, "w", encoding="utf-8") as fp:
        fp.write(out.rstrip("\n") + "\n")


if __name__ == "__main__":
    main()
