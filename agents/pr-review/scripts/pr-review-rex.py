#!/usr/bin/env python3
"""Rex session dispatcher and diff-lint cache helper for /pr-review."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path


DEFAULT_REX_SESSION = os.environ.get("PR_REVIEW_REX_SESSION", "review")
STATE_ROOT = Path(os.environ.get("PR_REVIEW_STATE_ROOT", str(Path.home() / ".local" / "state" / "pr-review"))).expanduser()
DIFF_LINT_DIR = Path(__file__).with_name("diff-lint")
DIFF_LINT_CACHE = Path(os.environ.get("PR_REVIEW_DIFF_LINT_CACHE", str(STATE_ROOT / "diff-lint"))).expanduser()


def find_session_id(sessions_payload: dict, label: str) -> str | None:
  sessions = sessions_payload.get("sessions") if isinstance(sessions_payload, dict) else None
  if not isinstance(sessions, list):
    return None
  for entry in sessions:
    if isinstance(entry, dict) and entry.get("label") == label and entry.get("session_id"):
      return str(entry["session_id"])
  return None


def build_ensure_session_cmds(label: str = DEFAULT_REX_SESSION) -> tuple[list[str], list[str]]:
  return (
    ["rex", "ls", "--json"],
    ["rex", "new", label, "--window", "init", "--json"],
  )


def build_window_launch_cmd(
  session_id: str,
  tab_label: str,
  cwd: str | Path,
  shell_script: str,
  keep_open: bool = True,
) -> list[str]:
  cmd = [
    "rex",
    "window",
    "new",
    tab_label,
    "-s",
    session_id,
    "-c",
    str(cwd),
    "--focus=false",
  ]
  if keep_open:
    cmd.append("--keep-open")
  cmd.extend(["--json", "--", "sh", "-c", shell_script])
  return cmd


def build_seat_shell_script(
  command_argv: list[str],
  log_path: str | Path,
  exit_path: str | Path,
  stdin_path: str | Path | None = None,
) -> str:
  quoted_cmd = " ".join(shlex.quote(arg) for arg in command_argv)
  q_log = shlex.quote(str(log_path))
  q_exit = shlex.quote(str(exit_path))
  tmp_exit = shlex.quote(f"{exit_path}.tmp")
  stdin_redir = f" < {shlex.quote(str(stdin_path))}" if stdin_path else " < /dev/null"
  return (
    f"mkdir -p {shlex.quote(str(Path(log_path).parent))} {shlex.quote(str(Path(exit_path).parent))}; "
    f"({quoted_cmd}){stdin_redir} > {q_log} 2>&1; "
    f"rc=$?; printf '%s\\n' \"$rc\" > {tmp_exit} && mv {tmp_exit} {q_exit}; "
    f"exit \"$rc\""
  )


def run_json_cmd(argv: list[str], runner=subprocess.run) -> dict:
  proc = runner(argv, capture_output=True, text=True)
  if proc.returncode != 0:
    raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"command exited {proc.returncode}: {argv}")
  try:
    data = json.loads(proc.stdout)
  except json.JSONDecodeError as exc:
    raise RuntimeError(f"invalid JSON from {argv[0]}: {exc}") from exc
  if not isinstance(data, dict):
    raise RuntimeError(f"expected JSON object from {argv[0]}")
  return data


def ensure_review_session(label: str = DEFAULT_REX_SESSION, runner=subprocess.run) -> dict:
  ls_cmd, new_cmd = build_ensure_session_cmds(label)
  listed = run_json_cmd(ls_cmd, runner=runner)
  existing = find_session_id(listed, label)
  if existing:
    return {"session_id": existing, "label": label, "created": False}
  created = run_json_cmd(new_cmd, runner=runner)
  session_id = created.get("session_id")
  if not session_id:
    raise RuntimeError(f"rex new {label} returned no session_id")
  return {"session_id": str(session_id), "label": label, "created": True}


def launch_job(
  tab_label: str,
  cwd: str | Path,
  command_argv: list[str],
  log_path: str | Path,
  exit_path: str | Path,
  stdin_path: str | Path | None = None,
  session_label: str = DEFAULT_REX_SESSION,
  keep_open: bool = True,
  runner=subprocess.run,
) -> dict:
  session = ensure_review_session(session_label, runner=runner)
  exit_file = Path(exit_path)
  if exit_file.exists():
    exit_file.unlink()
  shell_script = build_seat_shell_script(command_argv, log_path, exit_path, stdin_path=stdin_path)
  launch_cmd = build_window_launch_cmd(session["session_id"], tab_label, cwd, shell_script, keep_open=keep_open)
  launched = run_json_cmd(launch_cmd, runner=runner)
  block_ids = launched.get("block_ids") if isinstance(launched.get("block_ids"), list) else []
  return {
    "status": "LAUNCHED",
    "session_id": session["session_id"],
    "session_label": session_label,
    "window_id": launched.get("window_id"),
    "block_id": block_ids[0] if block_ids else None,
    "tab_label": tab_label,
    "log_path": str(log_path),
    "exit_path": str(exit_path),
  }


def poll_job(
  exit_path: str | Path,
  log_path: str | Path,
  block_id: str | None = None,
  session_id: str | None = None,
  timeout_sec: int = 540,
  interval_sec: float = 2.0,
  runner=subprocess.run,
  sleep_fn=time.sleep,
  monotonic_fn=time.monotonic,
) -> dict:
  exit_file = Path(exit_path)
  deadline = monotonic_fn() + max(0, int(timeout_sec))
  while True:
    if exit_file.is_file():
      raw = exit_file.read_text(encoding="utf-8").strip()
      try:
        rc = int(raw)
      except ValueError:
        rc = 1
      return {
        "status": "DONE",
        "exit_code": rc,
        "log_path": str(log_path),
        "exit_path": str(exit_path),
      }
    if block_id:
      call_cmd = ["rex", "block", "call"]
      if session_id:
        call_cmd.extend(["-s", session_id])
      call_cmd.extend(["-b", block_id, "process"])
      proc = runner(call_cmd, capture_output=True, text=True)
      if proc.returncode == 0 and proc.stdout.strip():
        try:
          info = json.loads(proc.stdout)
        except json.JSONDecodeError:
          info = None
        if isinstance(info, dict):
          last_exit = info.get("last_exit")
          if isinstance(last_exit, dict) and "exit_code" in last_exit:
            if exit_file.is_file():
              continue
            rc = int(last_exit["exit_code"])
            return {
              "status": "DONE" if rc == 0 else "DEAD",
              "exit_code": rc,
              "error": last_exit.get("error"),
              "log_path": str(log_path),
              "exit_path": str(exit_path),
            }
    if monotonic_fn() >= deadline:
      return {"status": "STILL_RUNNING", "exit_code": None, "log_path": str(log_path), "exit_path": str(exit_path)}
    sleep_fn(interval_sec)


def ensure_diff_lint_cache(
  source_dir: Path = DIFF_LINT_DIR,
  cache_dir: Path = DIFF_LINT_CACHE,
  runner=subprocess.run,
) -> Path:
  local_modules = source_dir / "node_modules"
  if (local_modules / "eslint").is_dir() and (local_modules / "typescript-eslint").is_dir():
    return local_modules
  lockfile = source_dir / "package-lock.json"
  pkgfile = source_dir / "package.json"
  lock_hash = hashlib.sha256(lockfile.read_bytes()).hexdigest()
  stamp = cache_dir / ".lock-sha256"
  cached_modules = cache_dir / "node_modules"
  if (
    stamp.is_file()
    and stamp.read_text(encoding="utf-8").strip() == lock_hash
    and (cached_modules / "eslint").is_dir()
    and (cached_modules / "typescript-eslint").is_dir()
  ):
    return cached_modules
  cache_dir.mkdir(parents=True, exist_ok=True)
  shutil.copy2(pkgfile, cache_dir / "package.json")
  shutil.copy2(lockfile, cache_dir / "package-lock.json")
  proc = runner(
    ["npm", "ci", "--prefix", str(cache_dir), "--no-audit", "--no-fund"],
    capture_output=True,
    text=True,
  )
  if proc.returncode != 0:
    raise RuntimeError(f"npm ci failed ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
  stamp.write_text(lock_hash + "\n", encoding="utf-8")
  return cached_modules


def run_diff_lint(extra_args: list[str]) -> int:
  try:
    modules_dir = ensure_diff_lint_cache()
  except (OSError, RuntimeError) as exc:
    print(f"DIFF_LINT_RESULT: skipped reason=deps-install-failed detail={exc}")
    return 0
  env = os.environ.copy()
  env["DIFF_LINT_MODULES"] = str(modules_dir.parent)
  proc = subprocess.run(
    ["node", str(DIFF_LINT_DIR / "diff-lint-new.mjs"), *extra_args],
    env=env,
  )
  return proc.returncode


def main(argv: list[str] | None = None) -> int:
  parser = argparse.ArgumentParser(description="Rex session dispatch and diff-lint helper for /pr-review")
  sub = parser.add_subparsers(dest="cmd", required=True)

  p_ensure = sub.add_parser("ensure-session")
  p_ensure.add_argument("--session", default=DEFAULT_REX_SESSION)

  p_launch = sub.add_parser("launch")
  p_launch.add_argument("--session", default=DEFAULT_REX_SESSION)
  p_launch.add_argument("--tab", required=True)
  p_launch.add_argument("--cwd", required=True)
  p_launch.add_argument("--log", required=True)
  p_launch.add_argument("--exit-file", required=True)
  p_launch.add_argument("--stdin-file", default=None)
  p_launch.add_argument("--no-keep-open", action="store_true")
  p_launch.add_argument("command", nargs=argparse.REMAINDER)

  p_wait = sub.add_parser("wait")
  p_wait.add_argument("--exit-file", required=True)
  p_wait.add_argument("--log", required=True)
  p_wait.add_argument("--block-id", default=None)
  p_wait.add_argument("--session-id", default=None)
  p_wait.add_argument("--timeout", type=int, default=540)
  p_wait.add_argument("--interval", type=float, default=2.0)

  p_lint = sub.add_parser("diff-lint")
  p_lint.add_argument("args", nargs=argparse.REMAINDER)

  args = parser.parse_args(argv)
  try:
    if args.cmd == "ensure-session":
      out = ensure_review_session(args.session)
      print(json.dumps(out, ensure_ascii=False))
      return 0
    if args.cmd == "launch":
      cmd = args.command[1:] if args.command and args.command[0] == "--" else args.command
      if not cmd:
        raise ValueError("launch requires command after --")
      out = launch_job(
        tab_label=args.tab,
        cwd=args.cwd,
        command_argv=cmd,
        log_path=args.log,
        exit_path=args.exit_file,
        stdin_path=args.stdin_file,
        session_label=args.session,
        keep_open=not args.no_keep_open,
      )
      print(json.dumps(out, ensure_ascii=False))
      return 0
    if args.cmd == "wait":
      out = poll_job(
        exit_path=args.exit_file,
        log_path=args.log,
        block_id=args.block_id,
        session_id=args.session_id,
        timeout_sec=args.timeout,
        interval_sec=args.interval,
      )
      print(json.dumps(out, ensure_ascii=False))
      return 0 if out["status"] == "DONE" else (1 if out["status"] == "STILL_RUNNING" else 2)
    lint_args = args.args[1:] if args.args and args.args[0] == "--" else args.args
    return run_diff_lint(lint_args)
  except Exception as exc:
    print(json.dumps({"status": "ERROR", "reason": str(exc)}, ensure_ascii=False))
    return 1


if __name__ == "__main__":
  raise SystemExit(main())
