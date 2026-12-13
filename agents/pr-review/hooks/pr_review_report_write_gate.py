#!/usr/bin/env python3
# Adapted from charliie-dev/kura plugins/pr-review/hooks/pr_review_report_write_gate.py
# and GGGODLIN/gggodlin-cc-harness hooks/pr-review-report-write-gate.py (MIT).
"""pr-review 報告寫入守門（Antigravity 原生 PreToolUse hook）。

pr-review 的定稿報告（`*-review.md`）與證據檔（`*-review.audit.md`）只能由 skill 的
`pr-review-report-projection.py` 驗證草稿後寫出；agent 只能寫草稿
（`*-review.audit.draft.md`），而且只能寫在報告根目錄的固定位置：

  <root>/<repo>/pr-<N>-review.audit.draft.md
  <root>/<repo>/local-<sha>-review.audit.draft.md
  <root>/<repo>/sets/set-<id>-review.audit.draft.md

<root> 是 `${XDG_STATE_HOME:-~/.local/state}/pr-review/reports`（env PR_REVIEW_REPORT_ROOT 可改）。

以 Antigravity `PreToolUse` protojson 契約直接運作：
- stdin：`toolCall.name`、`toolCall.args`（`Path` / `TargetFile`）、`conversationId`、`cwd`、`workspacePaths`、`toolInputTruncated`
- stdout：`{"decision": "allow"}` 或 `{"decision": "deny", "reason": "..."}`（恆以 exit 0 結束）
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from pathlib import Path

WRITE_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "write_to_file",
        "replace_file_content",
        "multi_replace_file_content",
    }
)
_ID = r"[a-z0-9._-]+"
_STEM = rf"(?:pr-\d+|local-[0-9a-f]{{12}}|set-{_ID})-review"
FINAL_RE = re.compile(rf"{_STEM}(?:\.audit)?\.md")
DRAFT_RE = re.compile(rf"{_STEM}\.audit\.draft\.md")


def state_dir() -> Path:
    return Path(
        os.environ.get("PR_REVIEW_REPORT_WRITE_GATE_STATE_DIR")
        or os.path.expanduser("~/.local/state/agent-hooks")
    )


def report_root() -> Path:
    explicit = os.environ.get("PR_REVIEW_REPORT_ROOT")
    if explicit:
        return Path(os.path.realpath(os.path.expanduser(explicit)))
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(os.path.realpath(base)) / "pr-review" / "reports"


def disabled() -> bool:
    return (
        os.environ.get("PR_REVIEW_REPORT_WRITE_GATE_DISABLE") == "1"
        or (state_dir() / "pr-review-report-write-gate.disabled").exists()
    )


def kind_of(name: str) -> tuple[str, bool] | None:
    """('final'|'draft', 檔名是否原樣小寫) 或 None（不是報告檔名）。"""
    folded = name.casefold()
    if DRAFT_RE.fullmatch(folded):
        return "draft", name == folded
    if FINAL_RE.fullmatch(folded):
        return "final", name == folded
    return None


def canonical_draft(path: Path, root: Path) -> bool:
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return False
    name = parts[-1] if parts else ""
    if len(parts) == 2:
        return not name.startswith("set-")
    return len(parts) == 3 and parts[1] == "sets" and name.startswith("set-")


def audit(payload: dict, path: str | Path, code: str) -> None:
    log = state_dir() / "pr-review-report-write-gate.jsonl"
    tc = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    row = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "session": str(payload.get("conversationId") or ""),
        "tool": str(tc.get("name") or ""),
        "path": str(path),
        "reason": code,
    }
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(
            log,
            os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
        )
    except OSError:
        return
    try:
        st = os.fstat(fd)
        if stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
            os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode())
    finally:
        os.close(fd)


def allow() -> dict:
    return {"decision": "allow"}


def deny(payload: dict, path: str | Path, code: str, reason: str) -> dict:
    audit(payload, path, code)
    return {
        "decision": "deny",
        "reason": f"[pr-review-report-write-gate] {reason}",
    }


def resolve_cwd(payload: dict) -> str | None:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return cwd
    ws = payload.get("workspacePaths")
    if isinstance(ws, list) and ws and isinstance(ws[0], str) and ws[0]:
        return ws[0]
    return None


def decide(payload: dict) -> dict:
    tc = payload.get("toolCall")
    if not isinstance(tc, dict) or tc.get("name") not in WRITE_TOOLS:
        return allow()
    if payload.get("toolInputTruncated") is True:
        return deny(
            payload,
            "<truncated>",
            "TOOL_INPUT_TRUNCATED",
            "工具輸入遭截斷，無法確認寫入路徑，不放行寫入。",
        )
    args = tc.get("args")
    if not isinstance(args, dict):
        return allow()
    fp = args.get("Path") if isinstance(args.get("Path"), str) and args.get("Path") else args.get("TargetFile")
    if not isinstance(fp, str) or not fp:
        return allow()
    p = Path(fp)
    if not p.is_absolute():
        cwd = resolve_cwd(payload)
        if not cwd:
            return allow()
        p = Path(cwd) / p
    lexical = Path(os.path.abspath(p))
    found = kind_of(lexical.name)
    if found is None:
        return allow()
    kind, exact = found
    try:
        real = Path(os.path.realpath(lexical, strict=False))
    except (OSError, ValueError):
        return deny(
            payload,
            lexical,
            "REPORT_PATH_UNRESOLVED",
            "報告路徑解析失敗，不放行寫入。",
        )
    if kind == "final":
        return deny(
            payload,
            real,
            "FINAL_REPORT_PATH",
            "定稿報告與證據檔只能由 pr-review-report-projection.py 寫出；"
            "請寫草稿 *-review.audit.draft.md，再跑投影腳本。",
        )
    root = report_root()
    if not exact or not canonical_draft(real, root):
        return deny(
            payload,
            real,
            "DRAFT_REPORT_PATH",
            f"草稿只能寫在 {root}/<repo>/（多目標在 <repo>/sets/），檔名用小寫。",
        )
    return allow()


def main() -> int:
    if disabled():
        print(json.dumps(allow(), ensure_ascii=False))
        return 0
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        print(json.dumps(allow(), ensure_ascii=False))
        return 0
    if not isinstance(payload, dict):
        print(json.dumps(allow(), ensure_ascii=False))
        return 0
    print(json.dumps(decide(payload), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
