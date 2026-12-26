"""Fixtures for skills/pr-review/scripts/pr-review-gemini.py (run via headless `agy -p`).

`agy` is a stub on PATH that logs argv, cwd and stdin and prints STUB_OUTPUT, so only the seat
gate, the CLI call shape, model checks and output collection are tested without hitting the API.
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

from pr_review_fixtures import (
    commit,
    git,
    init_repo,
    load_script,
    run_json,
    write_stub,
)

GEMINI = "pr-review-gemini.py"
STUB = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_LOG"], "a") as handle:
    handle.write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd()}) + "\n")
sys.stdout.write(open(os.environ["STUB_OUTPUT"]).read())
"""


class GeminiTest(unittest.TestCase):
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
                "run_id": "run-g",
                "state_root": str(self.tmp / "state"),
                "profile_path": str(self.tmp / "none.yaml"),
                "local": {"ref": "master", "repo": str(self.repo)},
            },
        )
        self.path = prepared["preparation_path"]
        self.target = prepared["targets"][0]
        self.select([{"seat": "gemini", "angle": "Gemini Pro"}])
        self.bin = self.tmp / "bin"
        write_stub(self.bin, "agy", STUB)
        self.log = self.tmp / "agy.log"
        self.output = self.tmp / "agy.out"

    def select(self, selection):
        run_json(
            "pr-review-targets.py",
            "finalize",
            {"preparation_path": self.path, "selection": selection},
        )

    def env(self, with_agy=True):
        tools = [str(Path(shutil.which(name)).parent) for name in ("git", "python3")]
        path = os.pathsep.join(([str(self.bin)] if with_agy else []) + tools)
        return {
            **os.environ,
            "PATH": path,
            "STUB_LOG": str(self.log),
            "STUB_OUTPUT": str(self.output),
        }

    def call(self, mode, payload, with_agy=True):
        _, result = run_json(GEMINI, mode, payload, env=self.env(with_agy))
        return result

    def materials(self, **extra):
        payload = {
            "preparation_path": self.path,
            "channel": "gemini-pro",
            "confirmation": "go",
            **extra,
        }
        return self.call("materials", payload)

    def cli_output(self, response, status="SUCCESS", model=None):
        payload = {"status": status, "response": response}
        if model is not None:
            payload["model"] = model
        self.output.write_text(json.dumps(payload))

    def test_without_agy_on_path_the_seat_is_unavailable(self):
        payload = {
            "preparation_path": self.path,
            "channel": "gemini-pro",
            "confirmation": "go",
        }
        result = self.call("materials", payload, with_agy=False)
        self.assertEqual(
            (result["status"], result["reason"]), ("UNAVAILABLE", "agy not on PATH")
        )
        self.assertEqual(result["dispatch_call_count"], 0)

    def test_gate_needs_confirmation_and_the_selected_angle(self):
        self.assertEqual(
            self.materials(confirmation=None)["reason"], "awaiting-confirmation"
        )
        self.assertEqual(
            self.materials(channel="gemini-flash")["reason"], "seat-not-selected"
        )

    def test_materials_build_one_read_only_headless_agy_call_with_default_models(self):
        result = self.materials()
        self.assertEqual(result["status"], "OK", result)
        execution = result["executions"][0]
        argv = execution["argv"]
        self.assertEqual(execution["command"], "agy")
        self.assertNotIn("-p", argv)
        self.assertIn("--sandbox", argv)
        self.assertEqual(argv[argv.index("--mode") + 1], "plan")
        self.assertEqual(argv[argv.index("--output-format") + 1], "json")
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-neon-high")
        diff_dir = str(Path(self.target["review_diff"]["file"]).parent)
        self.assertEqual(argv[argv.index("--add-dir") + 1], diff_dir)
        self.assertEqual(execution["cwd"], str(self.repo))
        self.assertIn(self.target["target_identity"], execution["prompt"])
        self.assertIn("kind=local", execution["prompt"])
        self.assertTrue(Path(result["packet_path"]).is_file())

        self.select([{"seat": "gemini", "angle": "Gemini Flash"}])
        flash = self.materials(channel="gemini-flash")
        self.assertEqual(flash["model"], "gemini-4-hydrogen-high")

    def test_run_maps_findings_to_the_target_and_checks_the_model(self):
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
            model="Gemini 4 Neon (High)",
        )
        result = self.call("run", {"packet_path": packet})
        self.assertEqual(result["status"], "OK", result)
        self.assertEqual(result["reported_model"], "Gemini 4 Neon (High)")
        mapped = result["findings"][0]
        self.assertEqual(
            (
                mapped["target_identity"],
                mapped["file"],
                mapped["suggestion"],
                mapped["source"],
            ),
            (self.target["target_identity"], "src/one.py", "Must Fix", "gemini"),
        )
        call = json.loads(self.log.read_text().splitlines()[0])
        self.assertIn("--print", call["argv"])
        prompt_arg = call["argv"][call["argv"].index("--print") + 1]
        self.assertIn("Targets (use these exact identities", prompt_arg)
        self.assertLess(call["argv"].index("--model"), call["argv"].index("--print"))
        self.assertEqual(call["cwd"], str(self.repo))
        self.assertTrue(Path(result["output_file"]).is_file())

    def test_wrong_model_error_and_prose_fail_the_channel(self):
        packet = self.materials()["packet_path"]
        self.cli_output("[]", model="gemini-4-hydrogen-high")
        self.assertEqual(
            self.call("run", {"packet_path": packet})["reason"], "model-mismatch"
        )
        self.output.write_text(json.dumps({"error": {"message": "quota exceeded"}}))
        self.assertEqual(
            self.call("run", {"packet_path": packet})["reason"],
            "agy-error: quota exceeded",
        )
        self.cli_output("backend error", status="FAILED")
        self.assertEqual(
            self.call("run", {"packet_path": packet})["reason"],
            "agy-error: backend error",
        )
        self.cli_output("No issues found.")
        result = self.call("run", {"packet_path": packet})
        self.assertEqual(
            (result["status"], result["reason"]), ("FAILED", "parse-failure")
        )
        self.assertEqual(result["raw_output"], "No issues found.")

    def test_collect_keeps_ambiguous_or_escaping_paths_unmapped(self):
        root_a, root_b = self.tmp / "a", self.tmp / "b"
        for root in (root_a, root_b):
            (root / "src").mkdir(parents=True)
        packet = self.tmp / "packet.json"
        packet.write_text(
            json.dumps(
                {
                    "channel": "gemini-flash",
                    "model": "gemini-4-hydrogen-high",
                    "targets": [
                        {"target_identity": "t:a", "review_root": str(root_a)},
                        {"target_identity": "t:b", "review_root": str(root_b)},
                    ],
                }
            )
        )
        findings = [
            {"file": str(root_a / "src" / "x.py"), "title": "in a"},
            {"file": "src/x.py", "title": "relative, no target"},
            {"target": "t:b", "file": "../a/src/x.py", "title": "escapes b"},
            {"target": "t:b", "file": "src/y.py", "title": "labelled b"},
        ]
        reply = {
            "status": "ok",
            "model": "gemini-4-hydrogen-high",
            "output": json.dumps(findings),
        }
        result = self.call("collect", {"packet_path": str(packet), "reply": reply})
        self.assertEqual(
            [(f["target_identity"], f["file"]) for f in result["findings"]],
            [("t:a", "src/x.py"), ("t:b", "src/y.py")],
        )
        self.assertEqual(len(result["unmapped_findings"]), 2)


    def test_failed_calls_never_look_like_a_clean_pass(self):
        packet = self.materials()["packet_path"]
        self.cli_output("[]", model="gemini-4-neon-high")
        write_stub(self.bin, "agy", STUB + "sys.exit(3)\n")
        result = self.call("run", {"packet_path": packet})
        self.assertEqual((result["status"], result["reason"]), ("FAILED", "exit-3"))
        shutil.rmtree(self.repo)
        result = self.call("run", {"packet_path": packet})
        self.assertEqual(
            (result["status"], result["reason"]), ("FAILED", "review-root-missing")
        )

    def test_merge_reports_every_input_that_is_not_ok(self):
        ok = {"status": "OK", "channel": "gemini-pro", "findings": [{"title": "x"}]}
        merged = self.call(
            "merge",
            {
                "channel_results": [
                    ok,
                    {"status": "UNAVAILABLE", "channel": "gemini-flash", "reason": "gone"},
                    {"status": "ERROR", "reason_codes": ["PACKET_NOT_FOUND"]},
                    None,
                ]
            },
        )
        self.assertEqual((merged["status"], len(merged["findings"])), ("PARTIAL", 1))
        self.assertEqual(
            [item["reason"] for item in merged["failed_channels"]],
            ["gone", "PACKET_NOT_FOUND", "invalid-channel-result"],
        )
        self.assertEqual(self.call("merge", {"channel_results": [ok]})["status"], "OK")
        self.assertEqual(self.call("merge", {"channel_results": []})["status"], "ERROR")

    def test_conflicting_fenced_answers_are_a_parse_failure(self):
        gemini = load_script(GEMINI)
        empty, real = "```json\n[]\n```\n", '```json\n[{"title": "real"}]\n```\n'
        self.assertEqual(gemini.parse_output(empty + real), (None, empty + real))
        self.assertEqual(gemini.parse_output(real + real)[0], [{"title": "real"}])

    def pr_state(self, base, head):
        """Turn the prepared local target into a PR target reviewed at the same root."""
        state = json.loads(Path(self.path).read_text())
        target = state["targets"][0]
        for key in ("kind", "review_diff"):
            target.pop(key)
        target.update(base=base, head=head)
        Path(self.path).write_text(json.dumps(state))

    def test_pr_diff_starts_at_the_pr_base_not_at_trunk(self):
        parent = git(self.repo, "rev-parse", "HEAD")
        head = commit(self.repo, "src/stacked.py", "stacked\n")
        self.pr_state(parent, head)
        result = self.materials()
        self.assertEqual(result["status"], "OK", result)
        packet = json.loads(Path(result["packet_path"]).read_text())
        diff = Path(packet["targets"][0]["review_diff"]["file"]).read_text()
        self.assertIn("src/stacked.py", diff)
        self.assertNotIn("src/one.py", diff)

    def test_pr_that_carries_agy_customizations_is_not_dispatched(self):
        head = git(self.repo, "rev-parse", "HEAD")
        for name in (".agents", ".agent", "_agents", "_agent"):
            root = self.repo / name
            root.mkdir()
            self.assertEqual(self.materials()["status"], "OK", "local targets are the user's")
            saved = Path(self.path).read_text()
            self.pr_state(git(self.repo, "rev-parse", "master"), head)
            result = self.materials()
            self.assertEqual(
                (result["status"], result["reason"], result["executions"]),
                ("NOT_DISPATCHABLE", "untrusted-agy-customizations", []),
            )
            Path(self.path).write_text(saved)
            root.rmdir()


if __name__ == "__main__":
    unittest.main()
