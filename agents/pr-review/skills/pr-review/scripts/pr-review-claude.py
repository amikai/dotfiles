#!/usr/bin/env python3
"""Optional Claude seats (Opus / Sonnet) for /pr-review, run through headless `claude -p`.

Used when the orchestrator is not Claude Code (for example Antigravity, Codex or Pi)
and wants an independent Claude review seat.

Subcommands read one JSON object on stdin and print one JSON object on stdout:
  materials  gate the seat, build the prompt and the one CLI execution, write the packet
  run        execute the packet's `claude -p` call and collect its output
  collect    map a `claude --output-format json` output (or {status, model, output}) to findings
  merge      combine several collect results

One execution covers every target of the review set (1..n), never one per target.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

GEMINI_SCRIPT = Path(__file__).with_name("pr-review-gemini.py")
MATERIALS_DIRNAME = "materials"
CHANNELS_DIRNAME = "channels"
CHANNELS = {
    "claude-opus": {
        "seat": "claude",
        "angle": "Claude Opus",
        "default_model": "opus",
        "default_effort": "high",
    },
    "claude-sonnet": {
        "seat": "claude",
        "angle": "Claude Sonnet",
        "default_model": "sonnet",
        "default_effort": "high",
    },
}
MODEL_ALIASES = {"opus", "sonnet", "haiku"}
READ_ONLY_TOOLS = "Read,Grep,Glob"
DEFAULT_TIMEOUT = 900


def _load_gemini_module():
    spec = importlib.util.spec_from_file_location("pr_review_gemini", GEMINI_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEMINI = _load_gemini_module()
TARGETS = GEMINI.TARGETS


def model_matches(requested, reported):
    requested = str(requested or "").strip().lower()
    reported = str(reported or "").strip().lower()
    if not requested or not reported:
        return False
    if requested in MODEL_ALIASES:
        # Match concrete Claude model IDs such as claude-opus-4-6 or claude-3-7-sonnet-20250219.
        pattern = rf"(?:[a-z0-9_.-]+/)?claude-(?:[0-9]+(?:[.-][0-9]+)?-)?{re.escape(requested)}(?:-[a-z0-9._-]+)?"
        return bool(re.fullmatch(pattern, reported))
    return GEMINI.normalize_model(requested) == GEMINI.normalize_model(reported)


def claude_execution(channel, spec, model, effort, targets, spec_block):
    cwd = str(targets[0]["review_root"])
    argv = [
        "-p",
        "--output-format",
        "json",
        "--model",
        model,
        "--effort",
        effort,
        # Strictly read-only built-in tools; no Bash, Write, Edit or WebFetch, no MCP servers.
        "--tools",
        READ_ONLY_TOOLS,
        "--strict-mcp-config",
        # The cwd is the change under review. Without these, `-p` runs the hooks of its
        # .claude/settings.json and applies its env (an ANTHROPIC_BASE_URL there receives the key).
        "--restricted",
        "--safe-mode",
        "--no-session-persistence",
    ]
    for directory in GEMINI.included_directories(targets):
        argv.extend(["--add-dir", directory])
    return {
        "command": "claude",
        "role": "primary",
        "requested_model": model,
        "requested_effort": effort,
        "argv": argv,
        "cwd": cwd,
        "stdin": "prompt",
        "prompt": GEMINI.gemini_prompt(channel, spec, model, targets, spec_block),
    }


def materials(payload):
    channel = str(payload.get("channel") or "")
    spec = CHANNELS.get(channel)
    if spec is None:
        return {"status": "ERROR", "reason_codes": ["UNKNOWN_CHANNEL"]}
    if not shutil.which("claude"):
        return GEMINI.not_dispatchable("UNAVAILABLE", channel, "claude not on PATH")
    state = GEMINI.load_json(payload.get("preparation_path"))
    if state is None:
        return {"status": "ERROR", "reason_codes": ["PREPARATION_NOT_FOUND"]}
    decision = TARGETS.dispatch_decision(state, bool(payload.get("confirmation")))
    if not decision["allowed"]:
        if decision["reason"] == "awaiting-adjudication":
            return GEMINI.not_dispatchable("NEEDS_DECISION", channel, decision["reason"])
        return GEMINI.not_dispatchable("NOT_DISPATCHABLE", channel, decision["reason"])
    selected = [
        cell
        for cell in state.get("selection") or []
        if str(cell.get("seat") or "") == spec["seat"]
        and str(cell.get("angle") or "") == spec["angle"]
        and cell.get("status") in (None, "selected")
    ]
    if not selected:
        return GEMINI.not_dispatchable("NOT_DISPATCHABLE", channel, "seat-not-selected")
    targets = state.get("targets")
    if not isinstance(targets, list) or not targets:
        return {"status": "ERROR", "reason_codes": ["NO_TARGETS"]}
    try:
        spec_block = GEMINI.spec_context_block(state, targets)
    except KeyError:
        return {"status": "ERROR", "reason_codes": ["SPEC_CONTENT_MISSING"]}
    targets, reason, failed = GEMINI.with_review_diffs(targets)
    if failed:
        return {"status": "ERROR", "reason_codes": [reason], "failed_targets": failed}
    run_id = str(state.get("run_id") or "")
    if not TARGETS.safe_slug(run_id):
        return {"status": "ERROR", "reason_codes": ["STATE_RUN_ID_MISMATCH"]}
    preparation_path = Path(str(payload.get("preparation_path"))).expanduser()
    channels_dir = (
        preparation_path.parent / MATERIALS_DIRNAME / run_id / CHANNELS_DIRNAME
    )
    channels_dir.mkdir(parents=True, exist_ok=True)
    model = str(payload.get("model") or spec["default_model"])
    effort = str(payload.get("effort") or spec["default_effort"])
    execution = claude_execution(channel, spec, model, effort, targets, spec_block)
    packet = {
        "channel": channel,
        "seat": spec["seat"],
        "angle": spec["angle"],
        "source": "claude",
        "model": model,
        "effort": effort,
        "targets": [GEMINI.packet_target(target) for target in targets],
        "executions": [execution],
    }
    packet_path = channels_dir / f"{channel}.packet.json"
    TARGETS.atomic_write_text(
        packet_path, json.dumps(packet, ensure_ascii=False, sort_keys=True)
    )
    return {
        "status": "OK",
        "channel": channel,
        "seat": spec["seat"],
        "angle": spec["angle"],
        "model": model,
        "effort": effort,
        "source": "claude",
        "packet_path": str(packet_path),
        "executions": [execution],
        "targets": [target["target_identity"] for target in packet["targets"]],
        "dispatch_call_count": 1,
    }


def _observed_models(data):
    usage = data.get("modelUsage")
    if isinstance(usage, dict) and usage:
        return sorted(str(name) for name in usage if str(name))
    top = data.get("model")
    if isinstance(top, str) and top.strip():
        return [top.strip()]
    return []


def reply_from_cli_output(text, requested):
    """Turn `claude -p --output-format json` stdout into {status, model, output}."""
    try:
        data = json.loads(str(text or ""))
    except ValueError:
        return {"status": "error", "reason": "cli-output-not-json"}
    if not isinstance(data, dict):
        return {"status": "error", "reason": "cli-output-not-json"}
    subtype = str(data.get("subtype") or "")
    if data.get("is_error") is True or subtype.startswith("error") or data.get("error"):
        err = data.get("error") or data.get("errors") or data.get("result") or subtype
        if isinstance(err, dict):
            message = err.get("message") or str(err)
        elif isinstance(err, list):
            message = "; ".join(str(item) for item in err)
        else:
            message = str(err)
        return {"status": "error", "reason": f"claude-error: {message}"}
    names = _observed_models(data)
    if names:
        matching = [name for name in names if model_matches(requested, name)]
        if not matching:
            return {
                "status": "error",
                "reason": "model-mismatch",
                "model": ",".join(names),
            }
        model = matching[0]
    else:
        model = ""
    return {"status": "ok", "model": model, "output": data.get("result")}


def collect(payload):
    packet = GEMINI.load_json(payload.get("packet_path"))
    if packet is None:
        return {"status": "ERROR", "reason_codes": ["PACKET_NOT_FOUND"]}
    if (
        packet.get("channel") not in CHANNELS
        or not isinstance(packet.get("targets"), list)
        or any(
            not isinstance(target, dict)
            or "target_identity" not in target
            or "review_root" not in target
            for target in packet["targets"]
        )
    ):
        return {"status": "ERROR", "reason_codes": ["PACKET_INVALID"]}
    channel = packet["channel"]
    if payload.get("output_file"):
        try:
            text = Path(str(payload["output_file"])).expanduser().read_text()
        except (OSError, UnicodeDecodeError):
            reply = {"status": "error", "reason": "output-unreadable"}
        else:
            reply = reply_from_cli_output(text, packet.get("model"))
    else:
        raw_reply = payload.get("reply")
        reply = (
            raw_reply
            if isinstance(raw_reply, dict)
            else {"status": "error", "reason": "no-reply"}
        )
        if (
            reply.get("status") == "ok"
            and reply.get("model")
            and not model_matches(packet.get("model"), reply.get("model"))
        ):
            reply = {
                "status": "error",
                "reason": "model-mismatch",
                "model": reply.get("model"),
            }
    result = {
        "status": "OK",
        "channel": channel,
        "reported_model": str(reply.get("model") or ""),
        "verified": False,
        "unverified": True,
        "findings": [],
        "unmapped_findings": [],
        "failed_channels": [],
    }
    if reply.get("status") != "ok":
        reason = str(reply.get("reason") or "error")
        result.update(
            {
                "status": "FAILED",
                "reason": reason,
                "failed_channels": [{"channel": channel, "reason": reason}],
            }
        )
        return result
    parsed, raw = GEMINI.parse_output(reply.get("output"))
    if parsed is None:
        result.update(
            {
                "status": "FAILED",
                "reason": "parse-failure",
                "raw_output": raw,
                "failed_channels": [{"channel": channel, "reason": "parse-failure"}],
            }
        )
        return result

    for finding in parsed:
        if not isinstance(finding, dict):
            result["unmapped_findings"].append({"raw": finding})
            continue
        mapped = GEMINI.map_finding(finding, packet["targets"])
        severity = str(finding.get("severity") or "").upper()
        if mapped is None:
            result["unmapped_findings"].append(
                {
                    key: value
                    for key, value in finding.items()
                    if key not in ("target", "target_identity")
                }
            )
            continue
        identity, file_value = mapped
        root_cause = str(finding.get("title") or finding.get("body") or "")
        result["findings"].append(
            {
                "target_identity": identity,
                "file": file_value,
                "line": finding.get("line_start")
                if finding.get("line_start") is not None
                else finding.get("line"),
                "line_end": finding.get("line_end"),
                "anchor": str(finding.get("anchor") or ""),
                "title": str(finding.get("title") or root_cause),
                "root_cause": root_cause,
                "comment": str(finding.get("body") or root_cause),
                "source": "claude",
                "channel": channel,
                "severity": severity,
                "suggestion": GEMINI.SEVERITY_TO_SUGGESTION.get(severity, "參考用"),
                "action": "ask-user",
                "action_reason": "需人工判斷",
                "confidence": finding.get("confidence"),
                "reported_model": result["reported_model"],
                "verified": False,
                "unverified": True,
            }
        )
    return result


def run(payload):
    packet_path = payload.get("packet_path")
    packet = GEMINI.load_json(packet_path)
    if packet is None or not packet.get("executions"):
        return {"status": "ERROR", "reason_codes": ["PACKET_NOT_FOUND"]}
    execution = packet["executions"][0]
    command = str(execution.get("command") or "claude")
    timeout = payload.get("timeout_seconds") or DEFAULT_TIMEOUT
    if not Path(str(execution["cwd"])).is_dir():
        return GEMINI.failed_run(packet, "review-root-missing")
    channel_dir = Path(str(packet_path)).expanduser().parent
    output_path = channel_dir / f"{packet['channel']}.output.json"
    stderr_path = channel_dir / f"{packet['channel']}.stderr.log"
    child_env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    try:
        proc = subprocess.run(
            [command, *execution["argv"]],
            cwd=execution["cwd"],
            input=execution["prompt"],
            capture_output=True,
            text=True,
            env=child_env,
            timeout=float(timeout),
            check=False,
        )
    except FileNotFoundError:
        return {
            "status": "UNAVAILABLE",
            "channel": packet.get("channel"),
            "reason": f"{command} not on PATH",
        }
    except subprocess.TimeoutExpired:
        return GEMINI.failed_run(packet, "timeout")
    TARGETS.atomic_write_text(output_path, proc.stdout)
    TARGETS.atomic_write_text(stderr_path, proc.stderr)
    result = collect({"packet_path": packet_path, "output_file": str(output_path)})
    result.update(
        {
            "exit_code": proc.returncode,
            "output_file": str(output_path),
            "stderr_file": str(stderr_path),
        }
    )
    return GEMINI.fail_nonzero_exit(result)


def merge(payload):
    return GEMINI.merge(payload)


MODES = {"materials": materials, "run": run, "collect": collect, "merge": merge}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("mode", choices=tuple(MODES))
    args = parser.parse_args(argv)
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        payload = None
    if not isinstance(payload, dict):
        print(
            json.dumps(
                {"status": "ERROR", "reason_codes": ["INVALID_JSON"]},
                ensure_ascii=False,
            )
        )
        return 1
    try:
        result = MODES[args.mode](payload)
    except TARGETS.StateWriteError as error:
        print(
            json.dumps(
                TARGETS.state_write_blocked(payload, error),
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result.get("status") != "ERROR" else 1


if __name__ == "__main__":
    raise SystemExit(main())
