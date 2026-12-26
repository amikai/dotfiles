"""Fixtures for skills/pr-review/scripts/pr-review-claude.py.

`claude` is a stub on PATH that logs argv, cwd, stdin and whether CLAUDECODE was set, and prints
STUB_OUTPUT, so the seat gate, read-only CLI call shape, modelUsage matching and output collection
are tested without calling the Anthropic API.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pr_review_fixtures import commit, git, init_repo, run_json, write_stub

CLAUDE = "pr-review-claude.py"
STUB = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_LOG"], "a") as handle:
    handle.write(
        json.dumps(
            {
                "argv": sys.argv[1:],
                "stdin": sys.stdin.read(),
                "cwd": os.getcwd(),
                "has_claudecode": "CLAUDECODE" in os.environ,
            }
        )
        + "\n"
    )
sys.stdout.write(open(os.environ["STUB_OUTPUT"]).read())
"""


class ClaudeSeatTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.repo = init_repo(self.tmp / "repo")
        commit(self.repo, "a.txt", "a\n")
        git(self.repo, "checkout", "-q", "-b", "work")
        commit(self.repo, "src/one.py", "one\n")
        _, prepared = run_json(
            "pr-review-targets.py",
            "prepare",
            {
                "run_id": "run-c",
                "state_root": str(self.tmp / "state"),
                "profile_path": str(self.tmp / "none.yaml"),
                "local": {"ref": "master", "repo": str(self.repo)},
            },
        )
        self.path = prepared["preparation_path"]
        self.target = prepared["targets"][0]
        self.select([{"seat": "claude", "angle": "Claude Opus"}])
        self.bin = self.tmp / "bin"
        write_stub(self.bin, "claude", STUB)
        self.log = self.tmp / "claude.log"
        self.output = self.tmp / "claude.out"

    def select(self, selection):
        run_json(
            "pr-review-targets.py",
            "finalize",
            {"preparation_path": self.path, "selection": selection},
        )

    def env(self, with_claude=True, extra=None):
        tools = [str(Path(shutil.which(name)).parent) for name in ("git", "python3")]
        path = os.pathsep.join(([str(self.bin)] if with_claude else []) + tools)
        merged = {
            **os.environ,
            "PATH": path,
            "STUB_LOG": str(self.log),
            "STUB_OUTPUT": str(self.output),
        }
        if extra:
            merged.update(extra)
        return merged

    def call(self, mode, payload, with_claude=True, extra_env=None):
        _, result = run_json(CLAUDE, mode, payload, env=self.env(with_claude, extra_env))
        return result

    def materials(self, **extra):
        payload = {
            "preparation_path": self.path,
            "channel": "claude-opus",
            "confirmation": "go",
            **extra,
        }
        return self.call("materials", payload)

    def cli_output(self, result_text, models=("claude-opus-4-6",), is_error=False):
        usage = {name: {"inputTokens": 100, "outputTokens": 20} for name in models}
        self.output.write_text(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "error_during_execution" if is_error else "success",
                    "is_error": is_error,
                    "result": result_text,
                    "modelUsage": usage,
                }
            )
        )

    def test_without_claude_on_path_the_seat_is_unavailable(self):
        payload = {
            "preparation_path": self.path,
            "channel": "claude-opus",
            "confirmation": "go",
        }
        result = self.call("materials", payload, with_claude=False)
        self.assertEqual(
            (result["status"], result["reason"]), ("UNAVAILABLE", "claude not on PATH")
        )
        self.assertEqual(result["dispatch_call_count"], 0)

    def test_gate_needs_confirmation_and_the_selected_angle(self):
        self.assertEqual(
            self.materials(confirmation=None)["reason"], "awaiting-confirmation"
        )
        self.assertEqual(
            self.materials(channel="claude-sonnet")["reason"], "seat-not-selected"
        )

    def test_materials_build_one_read_only_headless_call(self):
        result = self.materials()
        self.assertEqual(result["status"], "OK", result)
        execution = result["executions"][0]
        argv = execution["argv"]
        self.assertIn("-p", argv)
        self.assertEqual(argv[argv.index("--output-format") + 1], "json")
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("--no-session-persistence", argv)
        self.assertNotIn("--dangerously-skip-permissions", argv)
        # Both are needed to ignore the hooks and env of the reviewed repo's .claude/settings.json.
        self.assertIn("--restricted", argv)
        self.assertIn("--safe-mode", argv)
        diff_dir = str(Path(self.target["review_diff"]["file"]).parent)
        self.assertEqual(argv[argv.index("--add-dir") + 1], diff_dir)
        self.assertEqual(execution["cwd"], str(self.repo))
        self.assertIn(self.target["target_identity"], execution["prompt"])
        self.assertTrue(Path(result["packet_path"]).is_file())

    def test_run_maps_findings_checks_model_and_strips_claudecode(self):
        packet = self.materials()["packet_path"]
        finding = {
            "severity": "HIGH",
            "file": str(self.repo / "src" / "one.py"),
            "line_start": 1,
            "line_end": 1,
            "title": "Bad thing",
            "body": "fix it",
            "anchor": "one",
        }
        self.cli_output(
            "```json\n" + json.dumps([finding]) + "\n```",
            models=("claude-haiku-4-5", "claude-opus-4-6"),
        )
        result = self.call(
            "run", {"packet_path": packet}, extra_env={"CLAUDECODE": "1"}
        )
        self.assertEqual(result["status"], "OK", result)
        self.assertEqual(result["reported_model"], "claude-opus-4-6")
        mapped = result["findings"][0]
        self.assertEqual(
            (
                mapped["target_identity"],
                mapped["file"],
                mapped["suggestion"],
                mapped["source"],
            ),
            (self.target["target_identity"], "src/one.py", "Must Fix", "claude"),
        )
        call = json.loads(self.log.read_text().splitlines()[0])
        self.assertFalse(call["has_claudecode"])
        self.assertIn("Targets (use these exact identities", call["stdin"])
        self.assertEqual(call["cwd"], str(self.repo))
        self.assertTrue(Path(result["output_file"]).is_file())

    def test_wrong_model_error_and_prose_fail_the_channel(self):
        packet = self.materials()["packet_path"]
        self.cli_output("[]", models=("claude-sonnet-4-6",))
        self.assertEqual(
            self.call("run", {"packet_path": packet})["reason"], "model-mismatch"
        )
        self.cli_output("rate limit exceeded", is_error=True)
        self.assertEqual(
            self.call("run", {"packet_path": packet})["reason"],
            "claude-error: rate limit exceeded",
        )
        self.cli_output("No issues found.")
        result = self.call("run", {"packet_path": packet})
        self.assertEqual(
            (result["status"], result["reason"]), ("FAILED", "parse-failure")
        )
        self.assertEqual(result["raw_output"], "No issues found.")

    def test_collect_sonnet_legacy_versioned_model_name_and_merge(self):
        root_a = self.tmp / "a"
        (root_a / "src").mkdir(parents=True)
        packet = self.tmp / "packet.json"
        packet.write_text(
            json.dumps(
                {
                    "channel": "claude-sonnet",
                    "model": "sonnet",
                    "targets": [
                        {"target_identity": "t:a", "review_root": str(root_a)}
                    ],
                }
            )
        )
        reply = {
            "status": "ok",
            "model": "claude-3-7-sonnet-20250219",
            "output": json.dumps(
                [{"file": str(root_a / "src" / "x.py"), "title": "issue"}]
            ),
        }
        collected = self.call("collect", {"packet_path": str(packet), "reply": reply})
        self.assertEqual(collected["status"], "OK")
        self.assertEqual(collected["findings"][0]["source"], "claude")
        merged = self.call("merge", {"channel_results": [collected]})
        self.assertEqual(merged["status"], "OK")
        self.assertEqual(len(merged["findings"]), 1)


    def test_failed_calls_never_look_like_a_clean_pass(self):
        packet = self.materials()["packet_path"]
        self.cli_output("[]")
        write_stub(self.bin, "claude", STUB + "sys.exit(3)\n")
        result = self.call("run", {"packet_path": packet})
        self.assertEqual((result["status"], result["reason"]), ("FAILED", "exit-3"))
        write_stub(self.bin, "claude", "#!/usr/bin/env python3\nimport time\ntime.sleep(20)\n")
        result = self.call("run", {"packet_path": packet, "timeout_seconds": 0.5})
        self.assertEqual((result["status"], result["reason"]), ("FAILED", "timeout"))
        shutil.rmtree(self.repo)
        result = self.call("run", {"packet_path": packet})
        self.assertEqual(
            (result["status"], result["reason"]), ("FAILED", "review-root-missing")
        )


if __name__ == "__main__":
    unittest.main()
