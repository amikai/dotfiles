#!/usr/bin/env python3

import fcntl
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path


def decision(value, reason, is_agy=False):
  if is_agy:
    return {
      "decision": value,
      "reason": f"[pr-review-c4-gate] {reason}",
    }
  return {
    "hookSpecificOutput": {
      "hookEventName": "PreToolUse",
      "permissionDecision": value,
      "permissionDecisionReason": f"[pr-review-c4-gate] {reason}",
    }
  }


def deny(reason, is_agy=False):
  print(json.dumps(decision("deny", reason, is_agy=is_agy)))
  return 0


def canonical_json(value):
  return json.dumps(
    value,
    ensure_ascii=False,
    sort_keys=True,
    separators=(",", ":"),
  )


def runtime_dir():
  root = Path(
    os.environ.get(
      "PR_REVIEW_C4_RUNTIME_DIR",
      f"/private/tmp/pr-review-c4-{os.getuid()}",
    )
  )
  metadata = root.lstat()
  if (
    metadata.st_uid != os.getuid()
    or not stat.S_ISDIR(metadata.st_mode)
    or stat.S_ISLNK(metadata.st_mode)
    or stat.S_IMODE(metadata.st_mode) & 0o077
  ):
    raise OSError
  return root


def permit_path(root, session_id):
  if not isinstance(session_id, str) or re.fullmatch(r"[A-Za-z0-9._-]+", session_id) is None:
    raise ValueError
  return root / f"{session_id}.json"


DENY_NO_PERMIT = "C4 Agent input requires one matching unconsumed session permit."
DENY_CONSUMED = "C4 permit already consumed: the stored agent text was dispatched once; prepare a new dispatch to get a fresh permit."
DENY_EXPIRED = "C4 permit expired: prepare the dispatch again to get a fresh permit."
DENY_ALTERED = (
  "C4 Agent input was altered after preparation: it differs from the text stored "
  "with the session permit."
)


def state_reason(state, session_id, tool_name, tool_input):
  required = {
    "version",
    "permit_id",
    "session_id",
    "issued_at",
    "expires_at",
    "consumed",
    "agent_text",
  }
  allowed_extra = required | {"agy_agent_text"}
  if not isinstance(state, dict) or not required.issubset(state) or not set(state).issubset(allowed_extra):
    return DENY_NO_PERMIT
  if state["version"] != 1 or state["session_id"] != session_id:
    return DENY_NO_PERMIT
  if state["consumed"] is not False:
    return DENY_CONSUMED
  try:
    expires = datetime.fromisoformat(state["expires_at"].replace("Z", "+00:00"))
  except (AttributeError, TypeError, ValueError):
    return DENY_NO_PERMIT
  if expires <= datetime.now(timezone.utc):
    return DENY_EXPIRED
  if not isinstance(state["permit_id"], str) or re.fullmatch(r"[0-9a-f]{32}", state["permit_id"]) is None:
    return DENY_NO_PERMIT
  expected_text = state.get("agy_agent_text") if tool_name == "invoke_subagent" else state["agent_text"]
  if not isinstance(expected_text, str) or tool_name not in {"Agent", "Task", "invoke_subagent"}:
    return DENY_NO_PERMIT
  if canonical_json(tool_input) != expected_text:
    return DENY_ALTERED
  return None


def consume(path, session_id, tool_name, tool_input):
  descriptor = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
  try:
    metadata = os.fstat(descriptor)
    if (
      metadata.st_uid != os.getuid()
      or not stat.S_ISREG(metadata.st_mode)
      or stat.S_IMODE(metadata.st_mode) & 0o077
    ):
      raise OSError
    with os.fdopen(descriptor, "r+", encoding="utf-8") as handle:
      descriptor = -1
      fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
      try:
        state = json.load(handle)
      except json.JSONDecodeError as error:
        raise OSError from error
      reason = state_reason(state, session_id, tool_name, tool_input)
      if reason is not None:
        return reason
      state["consumed"] = True
      handle.seek(0)
      json.dump(state, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
      handle.write("\n")
      handle.truncate()
      handle.flush()
      os.fsync(handle.fileno())
    return None
  finally:
    if descriptor >= 0:
      os.close(descriptor)


def main():
  try:
    payload = json.load(sys.stdin)
  except json.JSONDecodeError:
    return deny("Invalid hook input.")
  if not isinstance(payload, dict):
    print("{}")
    return 0
  is_agy = "hookEventName" in payload
  if is_agy:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict) or tool_call.get("name") != "invoke_subagent":
      print(json.dumps({"decision": "allow"}))
      return 0
    tool_name = tool_call.get("name")
    tool_input = tool_call.get("args")
    target_agent = tool_input.get("TypeName") if isinstance(tool_input, dict) else None
    session_id = payload.get("conversationId")
  else:
    if payload.get("tool_name") not in {"Agent", "Task"}:
      print("{}")
      return 0
    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    target_agent = tool_input.get("subagent_type") if isinstance(tool_input, dict) else None
    session_id = payload.get("session_id")
  if not isinstance(tool_input, dict) or target_agent not in {"spec-compliance-reviewer", "pr-review:spec-compliance-reviewer"}:
    print(json.dumps({"decision": "allow"}) if is_agy else "{}")
    return 0
  try:
    path = permit_path(runtime_dir(), session_id)
    reason = consume(path, session_id, tool_name, tool_input)
  except (OSError, TypeError, ValueError):
    reason = DENY_NO_PERMIT
  if reason is not None:
    return deny(reason, is_agy=is_agy)
  print(json.dumps(decision("allow", "C4 Agent input consumed its matching session permit.", is_agy=is_agy)))
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
