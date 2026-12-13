#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0", "jsonschema>=4.0", "markdown-it-py>=3.0"]
# ///
"""Unit and behavior tests for migrated pr-review scripts and hooks."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import unittest
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
HOOKS_DIR = PLUGIN_ROOT / "hooks"


def load_module(name: str, path: Path):
  spec = importlib.util.spec_from_file_location(name, path)
  assert spec is not None and spec.loader is not None
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  return module


def run_git(repo: Path, *args: str) -> str:
  proc = subprocess.run(
    ["git", "-C", str(repo), *args],
    capture_output=True,
    text=True,
    check=True,
  )
  return proc.stdout.strip()


def make_git_repo(root: Path, remote_url: str) -> tuple[Path, str, str]:
  repo = root / "repo"
  repo.mkdir(parents=True, exist_ok=True)
  subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
  run_git(repo, "config", "user.name", "Test User")
  run_git(repo, "config", "user.email", "test@example.com")
  run_git(repo, "remote", "add", "origin", remote_url)
  (repo / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
  run_git(repo, "add", "app.py")
  run_git(repo, "commit", "-m", "base")
  base_sha = run_git(repo, "rev-parse", "HEAD")
  run_git(repo, "update-ref", "refs/remotes/origin/main", base_sha)

  run_git(repo, "checkout", "-b", "feat/demo")
  (repo / "app.py").write_text("def greet(name='world'):\n    return f'hi {name}'\n", encoding="utf-8")
  run_git(repo, "add", "app.py")
  run_git(repo, "commit", "-m", "feat")
  head_sha = run_git(repo, "rev-parse", "HEAD")
  run_git(repo, "update-ref", "refs/remotes/origin/feat/demo", head_sha)
  return repo, base_sha, head_sha


class TargetsAndProfileTests(unittest.TestCase):
  def setUp(self):
    self.targets = load_module("pr_review_targets", SCRIPTS_DIR / "pr-review-targets.py")
    self.profile = load_module("pr_review_profile", SCRIPTS_DIR / "pr-review-profile.py")

  def test_gitlab_nested_subgroup_and_self_hosted_urls(self):
    parsed, err = self.targets.parse_input(
      {"raw": "https://git.internal.corp/moxa/sw/maf/moxa-app-framework/-/merge_requests/128"},
      None,
    )
    self.assertIsNone(err)
    self.assertEqual(
      parsed,
      {
        "host": "git.internal.corp",
        "platform": "gitlab",
        "destination_repo": "moxa/sw/maf/moxa-app-framework",
        "pr": "128",
      },
    )

  def test_bitbucket_url_is_rejected(self):
    parsed, err = self.targets.parse_input(
      {"raw": "https://bitbucket.org/workspace/repo/pull-requests/12"},
      None,
    )
    self.assertIsNone(parsed)
    self.assertEqual(err, "AMBIGUOUS_INPUT")

  def test_bare_number_uses_current_repo_platform_hint_and_nested_remote(self):
    parsed, err = self.targets.parse_input(
      {"raw": "77", "named_in_conversation": True},
      {"remote": "git@git.internal.corp:moxa/sw/maf/moxa-app-framework.git", "platform": "gitlab"},
    )
    self.assertIsNone(err)
    self.assertEqual(parsed["platform"], "gitlab")
    self.assertEqual(parsed["host"], "git.internal.corp")
    self.assertEqual(parsed["destination_repo"], "moxa/sw/maf/moxa-app-framework")
    self.assertEqual(parsed["pr"], "77")

  def test_profile_resolves_nested_subgroup_and_short_fallback(self):
    with tempfile.TemporaryDirectory() as tmp:
      cfg = Path(tmp) / "repos.yaml"
      cfg.write_text(
        "moxa/sw/maf/moxa-app-framework:\n  trunk: develop\n  spec_globs:\n    - docs/*.md\n",
        encoding="utf-8",
      )
      res = self.profile.resolve("git@gitlab.com:moxa/sw/maf/moxa-app-framework.git", str(cfg))
      self.assertEqual(res["trunk"], "develop")
      self.assertEqual(res["spec_globs"], ["docs/*.md"])

      missing = self.profile.resolve("git@gitlab.com:a/b.git", str(Path(tmp) / "missing.yaml"))
      self.assertIsNone(missing["trunk"])

  def test_gitlab_prepare_finalize_authorize_and_cancel(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      repo, base_sha, head_sha = make_git_repo(
        tmp_path,
        "https://gitlab.com/moxa/sw/maf/moxa-app-framework.git",
      )
      state_root = tmp_path / "state"
      prep = self.targets.prepare({
        "run_id": "run-gl-1",
        "state_root": str(state_root),
        "inputs": [{"raw": "https://gitlab.com/moxa/sw/maf/moxa-app-framework/-/merge_requests/19"}],
        "repos": {
          "moxa/sw/maf/moxa-app-framework": {
            "checkout": str(repo),
            "remote": "https://gitlab.com/moxa/sw/maf/moxa-app-framework.git",
          }
        },
        "platform": {
          "gitlab.com/moxa/sw/maf/moxa-app-framework#19": {
            "status": "ok",
            "destination_repo": "moxa/sw/maf/moxa-app-framework",
            "source_repo": "moxa/sw/maf/moxa-app-framework",
            "head": head_sha,
            "head_ref": "feat/demo",
            "base": base_sha,
            "base_ref": "main",
            "changed_files": ["app.py"],
            "diff_lines": 4,
            "specs": [],
          }
        },
      })
      self.assertEqual(prep["status"], "READY", prep)
      self.assertEqual(prep["targets"][0]["platform"], "gitlab")

      finalized = self.targets.finalize({
        "preparation_path": prep["preparation_path"],
        "selection": [{"seat": "agy", "angle": "Gemini Pro"}],
      })
      self.assertFalse(finalized["dispatch"]["allowed"])
      self.assertEqual(finalized["dispatch"]["reason"], "awaiting-confirmation")

      auth = self.targets.authorize_dispatch({
        "preparation_path": prep["preparation_path"],
        "confirmation": "run Gemini Pro",
      })
      self.assertTrue(auth["allowed"])

      cancelled = self.targets.cancel({"preparation_path": prep["preparation_path"]})
      self.assertTrue(cancelled["cancelled"])

  def test_merged_mode_rejects_gitlab(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      repo, _, _ = make_git_repo(tmp_path, "https://gitlab.com/org/proj.git")
      prep = self.targets.prepare({
        "run_id": "run-merged-gl",
        "state_root": str(tmp_path / "state"),
        "merged": True,
        "inputs": [{"raw": "https://gitlab.com/org/proj/-/merge_requests/5"}],
        "repos": {"org/proj": {"checkout": str(repo)}},
        "platform": {},
      })
      self.assertEqual(prep["status"], "BLOCKED")
      self.assertEqual(prep["failures"][0]["reason_code"], "MERGED_PLATFORM_UNSUPPORTED")


class RexAndAgyTests(unittest.TestCase):
  def setUp(self):
    self.rex = load_module("pr_review_rex", SCRIPTS_DIR / "pr-review-rex.py")
    self.agy = load_module("pr_review_agy", SCRIPTS_DIR / "pr-review-agy.py")

  def test_rex_ensure_session_creates_review_when_missing(self):
    calls = []

    def fake_run(argv, capture_output=True, text=True):
      calls.append(argv)
      if argv[:2] == ["rex", "ls"]:
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"sessions": [{"session_id": "s1", "label": "work"}]}), stderr="")
      return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"session_id": "s-rev"}), stderr="")

    res = self.rex.ensure_review_session("review", runner=fake_run)
    self.assertEqual(res, {"session_id": "s-rev", "label": "review", "created": True})
    self.assertEqual(calls[1][:4], ["rex", "new", "review", "--window"])

  def test_rex_launch_and_poll_done(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      log_file = tmp_path / "job.log"
      exit_file = tmp_path / "job.exit"
      launched_cmds = []

      def fake_run(argv, capture_output=True, text=True):
        launched_cmds.append(argv)
        if argv[:2] == ["rex", "ls"]:
          return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"sessions": [{"session_id": "s-rev", "label": "review"}]}), stderr="")
        if argv[:3] == ["rex", "window", "new"]:
          return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"window_id": "w1", "block_ids": ["b1"]}), stderr="")
        raise AssertionError(f"unexpected cmd: {argv}")

      res = self.rex.launch_job(
        tab_label="agy-pro-1",
        cwd=tmp_path,
        command_argv=["agy", "-p", "--model", "gemini-4-neon-high"],
        log_path=log_file,
        exit_path=exit_file,
        runner=fake_run,
      )
      self.assertEqual(res["session_id"], "s-rev")
      self.assertEqual(res["block_id"], "b1")
      self.assertIn("-s", launched_cmds[1])
      self.assertIn("s-rev", launched_cmds[1])

      exit_file.write_text("0\n", encoding="utf-8")
      polled = self.rex.poll_job(exit_file, log_file, block_id="b1", session_id="s-rev", timeout_sec=1)
      self.assertEqual(polled["status"], "DONE")
      self.assertEqual(polled["exit_code"], 0)

  def test_rex_poll_job_handles_real_rex_process_last_exit_schema(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      log_file = tmp_path / "job.log"
      exit_file = tmp_path / "missing.exit"
      seen_cmds = []

      def fake_dead(argv, capture_output=True, text=True):
        seen_cmds.append(argv)
        return subprocess.CompletedProcess(
          argv,
          0,
          stdout=json.dumps({"last_exit": {"exit_code": 1, "error": "exit status 1"}, "child": None}),
          stderr="",
        )

      dead = self.rex.poll_job(exit_file, log_file, block_id="b9", session_id="s-rev", timeout_sec=1, runner=fake_dead)
      self.assertEqual(dead["status"], "DEAD")
      self.assertEqual(dead["exit_code"], 1)
      self.assertEqual(seen_cmds[0], ["rex", "block", "call", "-s", "s-rev", "-b", "b9", "process"])

      def fake_running(argv, capture_output=True, text=True):
        return subprocess.CompletedProcess(
          argv,
          0,
          stdout=json.dumps({"last_exit": None, "foreground": {"pid": 123, "name": "codex"}}),
          stderr="",
        )

      running = self.rex.poll_job(
        exit_file,
        log_file,
        block_id="b9",
        timeout_sec=0,
        runner=fake_running,
        sleep_fn=lambda _: None,
      )
      self.assertEqual(running["status"], "STILL_RUNNING")

  def test_diff_lint_cache_installs_once_and_reuses_stamp(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      cache_dir = tmp_path / "cache"
      npm_calls = []

      def fake_npm(argv, capture_output=True, text=True):
        npm_calls.append(argv)
        mod = cache_dir / "node_modules"
        (mod / "eslint").mkdir(parents=True, exist_ok=True)
        (mod / "typescript-eslint").mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

      first = self.rex.ensure_diff_lint_cache(cache_dir=cache_dir, runner=fake_npm)
      second = self.rex.ensure_diff_lint_cache(cache_dir=cache_dir, runner=fake_npm)
      self.assertEqual(first, second)
      self.assertEqual(len(npm_calls), 1)

  def test_agy_materials_and_collect_with_fixed_models(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      repo, base_sha, head_sha = make_git_repo(tmp_path, "https://github.com/org/repo.git")
      targets = load_module("pr_review_targets", SCRIPTS_DIR / "pr-review-targets.py")
      prep = targets.prepare({
        "run_id": "run-agy-1",
        "state_root": str(tmp_path / "state"),
        "inputs": [{"raw": "https://github.com/org/repo/pull/10"}],
        "repos": {"org/repo": {"checkout": str(repo), "remote": "https://github.com/org/repo.git"}},
        "platform": {
          "github.com/org/repo#10": {
            "status": "ok",
            "destination_repo": "org/repo",
            "source_repo": "org/repo",
            "head": head_sha,
            "head_ref": "feat/demo",
            "base": base_sha,
            "base_ref": "main",
            "changed_files": ["app.py"],
            "diff_lines": 2,
            "specs": [],
          }
        },
      })
      targets.finalize({
        "preparation_path": prep["preparation_path"],
        "selection": [
          {"seat": "agy", "angle": "Gemini Pro"},
          {"seat": "agy", "angle": "Gemini Flash"},
        ],
      })
      pro_mat = self.agy.materials({"channel": "gemini-pro", "preparation_path": prep["preparation_path"], "confirmation": True})
      flash_mat = self.agy.materials({"channel": "gemini-flash", "preparation_path": prep["preparation_path"], "confirmation": True})
      self.assertEqual(pro_mat["model"], "gemini-4-neon-high")
      self.assertEqual(flash_mat["model"], "gemini-4-hydrogen-high")

      review_root = prep["targets"][0]["review_root"]
      collected = self.agy.collect({
        "packet_path": pro_mat["packet_path"],
        "reply": {
          "status": "ok",
          "model": "gemini-4-neon-high",
          "output": json.dumps({
            "findings": [{
              "target_identity": "github:github.com/org/repo#10",
              "severity": "HIGH",
              "file": f"{review_root}/app.py",
              "line_start": 1,
              "line_end": 2,
              "title": "Sample bug",
              "body": "Explain bug",
              "confidence": 0.9,
              "anchor": "def greet(name='world'):",
            }]
          }),
        },
      })
      self.assertEqual(collected["status"], "OK")
      self.assertEqual(collected["findings"][0]["file"], "app.py")

      unknown = self.agy.materials({"channel": "web-gpt", "preparation_path": prep["preparation_path"], "confirmation": True})
      self.assertEqual(unknown["status"], "ERROR")
      self.assertEqual(unknown["reason_codes"], ["UNKNOWN_CHANNEL"])

      rel_collected = self.agy.collect({
        "packet_path": pro_mat["packet_path"],
        "reply": {
          "status": "ok",
          "model": "gemini-4-neon-high",
          "output": json.dumps({
            "findings": [{
              "severity": "MEDIUM",
              "file": "app.py",
              "line_start": 1,
              "line_end": 1,
              "title": "Relative single target",
              "body": "Explain",
              "confidence": 0.8,
              "anchor": "def greet",
            }]
          }),
        },
      })
      self.assertEqual(rel_collected["status"], "OK")
      self.assertEqual(rel_collected["findings"][0]["file"], "app.py")


class C4AndProjectionTests(unittest.TestCase):
  def test_c4_dispatch_gate_supports_cc_and_agy_and_local_state_paths(self):
    c4 = load_module("pr_review_c4", SCRIPTS_DIR / "pr-review-c4.py")
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      runtime_dir = tmp_path / "c4-runtime"
      state_root = tmp_path / "state"
      env = os.environ.copy()
      env["PR_REVIEW_C4_RUNTIME_DIR"] = str(runtime_dir)
      env["PR_REVIEW_STATE_ROOT"] = str(state_root)
      env["PR_REVIEW_SESSION_ID"] = "sess-1"
      old_runtime = os.environ.get("PR_REVIEW_C4_RUNTIME_DIR")
      old_state = os.environ.get("PR_REVIEW_STATE_ROOT")
      try:
        os.environ["PR_REVIEW_C4_RUNTIME_DIR"] = str(runtime_dir)
        os.environ["PR_REVIEW_STATE_ROOT"] = str(state_root)
        packet = {
          "dispatch_id": "c4-dispatch-001",
          "clauses": [{
            "clause_id": "C4-001",
            "contract_type": "NORMATIVE_KEYWORD",
            "spec_path": "docs/spec.md",
            "line_start": 10,
            "line_end": 12,
            "exact_quote": "MUST validate input",
            "source_excerpt": "MUST validate input",
            "changed_flow_hint": {
              "actor_or_entity": "handler",
              "operation_or_event": "submit",
              "precondition": "invalid payload",
              "observable_result": "returns 400",
            },
          }],
          "spec_files": [{"path": "docs/spec.md"}],
          "changed_files": [{"path": "src/app.py", "provenance": "authored"}],
          "evidence_bindings": [{
            "binding_id": "C4-BIND-001",
            "side": "head",
            "path": "src/app.py",
            "line_start": 1,
            "line_end": 2,
            "quote": "def submit():",
          }],
          "trace_context": {
            "authored_diff_binding_ids": ["C4-BIND-001"],
            "connected_guard_binding_ids": [],
            "connected_guard_status": "NONE_REQUIRED",
            "clause_traces": [{
              "clause_id": "C4-001",
              "authored_binding_ids": ["C4-BIND-001"],
              "connected_guard_binding_ids": [],
            }],
          },
          "predispatch_verification": {
            "canonical_spec_bound": True,
            "head_bindings_verified": True,
            "base_bindings_status": "NOT_APPLICABLE",
            "hunk_provenance_verified": True,
          },
        }
        env_out = c4.dispatch_envelope(packet)
        self.assertEqual(env_out["status"], "COMPLETE")
        self.assertIn("agy_agent", env_out)
        self.assertIn("載入標記：review-method/v1 loaded", env_out["agy_agent"]["Prompt"])
        permit_id = c4.issue_dispatch_permit("sess-1", env_out)
        self.assertEqual(len(permit_id), 32)
        self.assertTrue((state_root / "logs" / "pr-review-c4-dispatch-issued" / "sess-1.json").is_file())

        gate = HOOKS_DIR / "pr-review-c4-dispatch-gate.py"
        allow = subprocess.run(
          [sys.executable, str(gate)],
          input=json.dumps({
            "hookEventName": "PreToolUse",
            "conversationId": "sess-1",
            "toolCall": {"name": "invoke_subagent", "args": env_out["agy_agent"]},
          }),
          env=env,
          text=True,
          capture_output=True,
          check=True,
        )
        self.assertEqual(json.loads(allow.stdout)["decision"], "allow")

        replay = subprocess.run(
          [sys.executable, str(gate)],
          input=json.dumps({
            "hookEventName": "PreToolUse",
            "conversationId": "sess-1",
            "toolCall": {"name": "invoke_subagent", "args": env_out["agy_agent"]},
          }),
          env=env,
          text=True,
          capture_output=True,
          check=True,
        )
        self.assertEqual(json.loads(replay.stdout)["decision"], "deny")
      finally:
        if old_runtime is None:
          os.environ.pop("PR_REVIEW_C4_RUNTIME_DIR", None)
        else:
          os.environ["PR_REVIEW_C4_RUNTIME_DIR"] = old_runtime
        if old_state is None:
          os.environ.pop("PR_REVIEW_STATE_ROOT", None)
        else:
          os.environ["PR_REVIEW_STATE_ROOT"] = old_state

  def test_c4_cli_dispatch_envelope_and_runtime_receipts_for_cli_and_agy(self):
    c4 = load_module("pr_review_c4", SCRIPTS_DIR / "pr-review-c4.py")
    packet = {
      "dispatch_id": "c4-dispatch-002",
      "clauses": [{
        "clause_id": "C4-001",
        "contract_type": "NORMATIVE_KEYWORD",
        "spec_path": "docs/spec.md",
        "line_start": 10,
        "line_end": 12,
        "exact_quote": "MUST validate input",
        "source_excerpt": "MUST validate input",
        "changed_flow_hint": {
          "actor_or_entity": "handler",
          "operation_or_event": "submit",
          "precondition": "invalid payload",
          "observable_result": "returns 400",
        },
      }],
      "spec_files": [{"path": "docs/spec.md"}],
      "changed_files": [{"path": "src/app.py", "provenance": "authored"}],
      "evidence_bindings": [{
        "binding_id": "C4-BIND-001",
        "side": "head",
        "path": "src/app.py",
        "line_start": 1,
        "line_end": 2,
        "quote": "def submit():",
      }],
      "trace_context": {
        "authored_diff_binding_ids": ["C4-BIND-001"],
        "connected_guard_binding_ids": [],
        "connected_guard_status": "NONE_REQUIRED",
        "clause_traces": [{
          "clause_id": "C4-001",
          "authored_binding_ids": ["C4-BIND-001"],
          "connected_guard_binding_ids": [],
        }],
      },
      "predispatch_verification": {
        "canonical_spec_bound": True,
        "head_bindings_verified": True,
        "base_bindings_status": "NOT_APPLICABLE",
        "hunk_provenance_verified": True,
      },
    }
    reviewer_json = json.dumps({
      "reviewer": "spec-compliance-reviewer",
      "dispatch_id": "c4-dispatch-002",
      "status": "COMPLETE",
      "contract_accounting": [{
        "clause_id": "C4-001",
        "classification": "full_match",
        "contract_type": "NORMATIVE_KEYWORD",
        "normative_quote": "MUST validate input",
        "spec_anchor": {"path": "docs/spec.md", "line_start": 10, "line_end": 12},
        "finding_id": None,
        "reason": "matched",
      }],
      "findings": [],
      "spec_file_accounting": [{"path": "docs/spec.md", "status": "SPEC_REVIEWED"}],
      "summary": {"clauses_total": 1, "findings_total": 0, "full_match": 1},
      "errors": [],
    })
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      env = os.environ.copy()
      env["PR_REVIEW_C4_RUNTIME_DIR"] = str(tmp_path / "c4-runtime")
      env["PR_REVIEW_STATE_ROOT"] = str(tmp_path / "state")

      env_proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "pr-review-c4.py"), "dispatch-envelope"],
        input=json.dumps({"packet": packet, "session_id": "sess-cli-2"}),
        env=env,
        text=True,
        capture_output=True,
        check=True,
      )
      env_json = json.loads(env_proc.stdout)
      self.assertEqual(env_json["status"], "COMPLETE")
      self.assertEqual(env_json["agy_runtime_input"]["requested_model"], "inherit")

      cli_out = tmp_path / "claude-p.json"
      cli_out.write_text(json.dumps({
        "type": "result",
        "is_error": False,
        "modelUsage": {"claude-opus-5-5": {"inputTokens": 10}},
        "permission_denials": [],
        "result": reviewer_json,
      }), encoding="utf-8")
      cli_receipt = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "pr-review-c4.py"), "runtime-receipt"],
        input=json.dumps({
          **env_json["runtime_input"],
          "transcript_path": str(cli_out),
          "expected_agent_id": "cli-claude",
        }),
        env=env,
        text=True,
        capture_output=True,
        check=True,
      )
      self.assertEqual(json.loads(cli_receipt.stdout)["reason_code"], "C4_RUNTIME_RECEIPT_OK")

      agy_log = tmp_path / "agy-transcript.jsonl"
      expected_prompt = c4.render_dispatch_prompt(packet)
      agy_log.write_text(
        "\n".join([
          json.dumps({"source": "USER", "type": "USER_INPUT", "content": f"載入標記：review-method/v1 loaded\n\n{expected_prompt}"}),
          json.dumps({"source": "MODEL", "type": "PLANNER_RESPONSE", "model": "gemini-4-hydrogen-high", "tool_calls": [], "content": reviewer_json}),
        ]) + "\n",
        encoding="utf-8",
      )
      agy_receipt = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "pr-review-c4.py"), "runtime-receipt"],
        input=json.dumps({
          **env_json["agy_runtime_input"],
          "transcript_path": str(agy_log),
          "expected_agent_id": "agy-sub-1",
        }),
        env=env,
        text=True,
        capture_output=True,
        check=True,
      )
      self.assertEqual(json.loads(agy_receipt.stdout)["reason_code"], "C4_RUNTIME_RECEIPT_OK")

      agy_bad = tmp_path / "agy-bad.jsonl"
      agy_bad.write_text(
        "\n".join([
          json.dumps({"source": "USER", "type": "USER_INPUT", "content": expected_prompt}),
          json.dumps({"source": "MODEL", "type": "PLANNER_RESPONSE", "model": "gemini-4-hydrogen-high", "tool_calls": [{"name": "read_file"}], "content": reviewer_json}),
        ]) + "\n",
        encoding="utf-8",
      )
      bad_receipt = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "pr-review-c4.py"), "runtime-receipt"],
        input=json.dumps({
          **env_json["agy_runtime_input"],
          "transcript_path": str(agy_bad),
          "expected_agent_id": "agy-sub-2",
        }),
        env=env,
        text=True,
        capture_output=True,
      )
      self.assertEqual(json.loads(bad_receipt.stdout)["reason_code"], "C4_TOOL_SURFACE_VIOLATION")

  def test_report_projection_publishes_audit_and_main(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp_path = Path(tmp)
      report_root = tmp_path / "share" / "reports"
      repo_dir = report_root / "demo"
      repo_dir.mkdir(parents=True)
      draft = repo_dir / "pr-5-review.audit.draft.md"
      audit = repo_dir / "pr-5-review.audit.md"
      main = repo_dir / "pr-5-review.md"
      uid = "0123456789abcdef0123"
      draft.write_text(
        "\n".join([
          "# PR #5 Code Review 比較報告",
          "",
          "**Report projection schema**: 2",
          "**Prior review continuity**: N-A (no prior audit)",
          "**審查工具**: `code-reviewer`",
          "**Reviewer models**: orchestrator=claude; selected=code-reviewer",
          "**覆蓋 (ENH-A)**: selected primary `|F|=1` -> covered 1 / no-issues 0 / skipped 0 / missed 0",
          "**定位 (ENH-B)**: selected findings anchored exact 1 / ambiguous 0 / FAILED 0",
          "**Formal spec traceability (2.65)**: N-A (not selected)",
          "**Self-Verify**: COMPLIANT",
          "",
          "## 上一輪 findings 對帳",
          "",
          "N-A — no prior audit",
          "",
          "## 發現總覽",
          "",
          "| # | 問題 | CC | 最終建議 | Action | Action 理由 |",
          "|---|---|---|---|---|---|",
          "| 1 | Sample | HIGH | Must Fix | `auto-fix` | clear fix |",
          "",
          f"F-01 finding_uid: {uid} action=auto-fix",
          "",
          "### Inline Comments per Finding",
          "",
          "#### #1 Sample",
          "**File**: `app.py`",
          "**Line**: 1",
          "**Comment**:",
          "```text",
          "fix it",
          "```",
          "",
          "## 審查工具比較",
          "",
          "ok",
          "",
          "## 沒做的部分",
          "",
          "無",
          "",
          "## 這次審查範圍",
          "",
          "ok",
          "",
        ]),
        encoding="utf-8",
      )
      env = os.environ.copy()
      env["PR_REVIEW_REPORT_ROOT"] = str(report_root.resolve())
      proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / "pr-review-report-projection.py"), str(draft), str(audit), str(main)],
        env=env,
        capture_output=True,
        text=True,
      )
      self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
      self.assertFalse(draft.exists())
      self.assertTrue(audit.is_file())
      self.assertTrue(main.is_file())
      self.assertIn(uid, main.read_text(encoding="utf-8"))


if __name__ == "__main__":
  unittest.main()
