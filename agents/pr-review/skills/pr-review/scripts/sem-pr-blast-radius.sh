#!/usr/bin/env bash
# Adapted from GGGODLIN/gggodlin-cc-harness scripts/sem-pr-blast-radius.sh (MIT).
#
# sem-pr-blast-radius.sh <review-root> <base-ref> [<review-diff>]
#
# Summarise the blast radius of existing entities that the change base..HEAD modifies, for the
# reviewer context of /pr-review. Without <review-diff> the base is first narrowed to
# merge-base(<base-ref>, HEAD) (PR and local kinds); with it (range kind) <base-ref> is used as
# given and only files named in that diff count.
#
# Graceful: no sem, not a git work tree, no base or a parse failure -> no output, exit 0. It is
# an aid for reviewers, never a gate. Tool: Ataraxy-Labs/sem (checked against 0.30.1:
# `sem diff --from A --to B --format json`, `sem impact --entity-id ID --json`).
# sem's graph skips dot directories, so changed files under one are listed as not analysed.
set -euo pipefail
export SEM_CACHE_DIR="${SEM_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/sem}"
repo="${1:-.}"
base="${2:-}"
review_diff="${3:-}"
command -v sem >/dev/null 2>&1 || exit 0
git -C "$repo" rev-parse --git-dir >/dev/null 2>&1 || exit 0
[ -n "$base" ] || exit 0
if [ -z "$review_diff" ]; then
  mb="$(git -C "$repo" merge-base "$base" HEAD 2>/dev/null || true)"
  [ -n "$mb" ] && base="$mb"
fi

SEM_REPO="$repo" SEM_BASE="$base" SEM_REVIEW_DIFF="$review_diff" python3 - <<'PY' 2>/dev/null || true
import json
import os
import re
import subprocess

repo = os.environ["SEM_REPO"]
base = os.environ["SEM_BASE"]
review_diff = os.environ.get("SEM_REVIEW_DIFF", "")
CAP = 60
KINDS = {"function", "class", "method", "struct", "enum"}


def sem(args):
    try:
        proc = subprocess.run(
            ["sem", *args], cwd=repo, capture_output=True, text=True, timeout=60, check=False
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        return json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def review_diff_files(path):
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError):
        return set()
    return {match.group(1) for match in re.finditer(r"^diff --git a/.* b/(.*)$", text, re.M)}


def in_dot_directory(path):
    return any(part.startswith(".") for part in path.split("/")[:-1])


if review_diff:
    diff_files = review_diff_files(review_diff)
else:
    try:
        diff_files = set(
            subprocess.run(
                ["git", "diff", "--name-only", "-z", f"{base}..HEAD"],
                cwd=repo, capture_output=True, text=True, timeout=30, check=False,
            ).stdout.split("\0")
        ) - {""}
    except (OSError, subprocess.TimeoutExpired):
        diff_files = set()
if not diff_files:
    raise SystemExit(0)
skipped = sorted(path for path in diff_files if in_dot_directory(path))
graphable = diff_files - set(skipped)

report = sem(["diff", "--from", base, "--to", "HEAD", "--format", "json"])
rows, calls, seen = [], 0, set()
for change in (report or {}).get("changes", []) if isinstance(report, dict) else []:
    if change.get("changeType") != "modified" or change.get("entityType") not in KINDS:
        continue
    if change.get("filePath") not in graphable:
        continue
    entity_id = change.get("entityId")
    if not entity_id or entity_id in seen:
        continue
    seen.add(entity_id)
    if calls >= CAP:
        break
    calls += 1
    impact = sem(["impact", "--entity-id", entity_id, "--json"])
    if not isinstance(impact, dict):
        continue
    dependents = [item for item in impact.get("dependents") or [] if item.get("type") != "test"]
    if dependents:
        rows.append(
            (
                len(dependents),
                len(impact.get("tests") or []),
                change.get("entityName"),
                change.get("filePath"),
                impact.get("callersComplete") is not False,
            )
        )

if not rows and not skipped:
    raise SystemExit(0)
print("### sem blast radius (existing entities this change modifies)\n")
rows.sort(key=lambda row: (-row[0], row[2] or "", row[3] or ""))
for dependents, tests, name, path, complete in rows[:12]:
    tests_text = " / 0 tests" if tests == 0 else f" / {tests} tests"
    callers = "" if complete else " (callers incomplete)"
    print(f"- `{name}` ({path}): {dependents} dependents{callers}{tests_text}")
if calls >= CAP:
    print(f"- (stopped after {CAP} entities)")
if skipped:
    print(f"- not analysed (sem skips dot directories): {', '.join(skipped[:12])}")
PY
exit 0
