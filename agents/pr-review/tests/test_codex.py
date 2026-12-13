"""Fixtures for skills/pr-review/scripts/pr-review-codex-set.mjs, run by `mise run test`.

`codex` is a stub on PATH that logs its argv and stdin and answers from STUB_OUTPUT, so the seat
gate, the one-shot -c overrides, the parsers and the target mapping are tested without a model.
HOME points at a temp dir to prove ~/.codex/config.toml is never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pr_review_fixtures import SCRIPTS, commit, git, init_repo, run_json, write_stub

CODEX_SET = SCRIPTS / "pr-review-codex-set.mjs"
STUB = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_LOG"], "a") as handle:
    handle.write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd()}) + "\n")
sys.stdout.write(open(os.environ["STUB_OUTPUT"]).read())
"""


@unittest.skipUnless(
    shutil.which("node"), "node is required for pr-review-codex-set.mjs"
)
class CodexSetTest(unittest.TestCase):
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
                "run_id": "run-x",
                "state_root": str(self.tmp / "state"),
                "profile_path": str(self.tmp / "none.yaml"),
                "local": {"ref": "master", "repo": str(self.repo)},
            },
        )
        self.path = prepared["preparation_path"]
        self.identity = prepared["targets"][0]["target_identity"]
        self.select([{"seat": "codex", "angle": "Codex neutral"}])
        self.bin = self.tmp / "bin"
        write_stub(self.bin, "codex", STUB)
        self.log = self.tmp / "codex.log"
        self.output = self.tmp / "codex.out"
        self.home = self.tmp / "home"
        self.home.mkdir()

    def select(self, selection):
        run_json(
            "pr-review-targets.py",
            "finalize",
            {"preparation_path": self.path, "selection": selection},
        )

    def env(self, with_codex=True):
        # The stub itself runs on python3; nothing else from the user's PATH is visible.
        tools = [
            str(Path(shutil.which(name)).parent) for name in ("node", "git", "python3")
        ]
        path = os.pathsep.join(([str(self.bin)] if with_codex else []) + tools)
        return {
            **os.environ,
            "PATH": path,
            "HOME": str(self.home),
            "STUB_LOG": str(self.log),
            "STUB_OUTPUT": str(self.output),
        }

    def cli(self, mode, with_codex=True, **payload):
        payload = {
            "preparation_path": self.path,
            "model": "gpt-x",
            "effort": "high",
            **payload,
        }
        proc = subprocess.run(
            ["node", str(CODEX_SET), mode],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=self.env(with_codex),
            check=False,
        )
        self.assertTrue(proc.stdout.strip(), proc.stderr)
        return json.loads(proc.stdout)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_without_codex_on_path_the_seat_is_unavailable_and_nothing_runs(self):
        result = self.cli("neutral", with_codex=False, confirmation="go")
        self.assertEqual(
            (result["status"], result["reason"]), ("UNAVAILABLE", "codex-not-on-path")
        )
        self.assertEqual(result["dispatch_call_count"], 0)

    def test_neutral_axis_runs_once_with_per_call_overrides_and_maps_findings(self):
        finding = {
            "title": "[P1] Off by one",
            "body": "loop stops early",
            "code_location": {
                "absolute_file_path": str(self.repo / "src" / "one.py"),
                "line_range": {"start": 1, "end": 1},
            },
        }
        self.output.write_text(json.dumps({"findings": [finding]}))
        result = self.cli("neutral", confirmation="go")
        self.assertEqual(result["status"], "OK", result)
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        argv = calls[0]["argv"]
        self.assertEqual(argv[:2], ["exec", "-C"])
        for override in (
            "features.memories=false",
            "features.hooks=false",
            "mcp_servers={}",
        ):
            self.assertIn(override, argv)
        self.assertIn('model_reasoning_effort="high"', argv)
        self.assertNotIn("--base", argv)
        self.assertIn("kind: local", calls[0]["stdin"])
        self.assertIn("b/src/one.py", calls[0]["stdin"])
        self.assertEqual(Path(calls[0]["cwd"]).name, "codex-neutral")
        mapped = result["group"]["findings"][0]
        self.assertEqual(mapped["target_identity"], self.identity)
        self.assertEqual(
            (mapped["file"], mapped["severity"], mapped["suggestion"]),
            ("src/one.py", "HIGH", "Must Fix"),
        )
        self.assertFalse((self.home / ".codex").exists())

    def test_prose_output_is_a_parse_failure_not_zero_findings(self):
        self.output.write_text("Looks fine to me.\n")
        result = self.cli("neutral", confirmation="go")
        self.assertEqual(
            (result["status"], result["reason"]), ("FAILED", "parse-failure")
        )
        self.assertEqual(result["group"]["findings"], [])

    def test_gate_needs_confirmation_and_the_selected_angle(self):
        self.assertEqual(self.cli("neutral")["reason"], "awaiting-confirmation")
        self.assertEqual(
            self.cli("adversarial", confirmation="go")["reason"], "seat-not-selected"
        )
        self.assertEqual(self.calls(), [])

    def test_adversarial_axis_runs_standalone_with_bundled_schema(self):
        self.select([{"seat": "codex", "angle": "Codex adversarial"}])
        precheck = self.cli("precheck")
        self.assertEqual(precheck["status"], "READY")
        self.assertGreater(precheck["prompt_chars"], 0)

        finding = {
            "target_identity": self.identity,
            "severity": "HIGH",
            "file": str(self.repo / "src" / "one.py"),
            "line_start": 1,
            "line_end": 1,
            "title": "Edge-case crash",
            "body": "fails on empty input",
            "confidence": 0.9,
            "anchor": "one",
        }
        self.output.write_text(json.dumps({"findings": [finding]}))
        result = self.cli("adversarial", confirmation="go")
        self.assertEqual(result["status"], "OK", result)
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        argv = calls[0]["argv"]
        self.assertEqual(argv[:2], ["exec", "-C"])
        self.assertIn("--output-schema", argv)
        self.assertIn("mcp_servers={}", argv)
        mapped = result["group"]["findings"][0]
        self.assertEqual(mapped["target_identity"], self.identity)
        self.assertEqual(result["angle"], "Codex adversarial")
        self.assertEqual(
            (mapped["file"], mapped["severity"], mapped["source"]),
            ("src/one.py", "HIGH", "codex"),
        )

        missing = self.cli("precheck", schema_path=str(self.tmp / "missing.json"))
        self.assertEqual(missing["reason"], "adversarial-schema-missing")


if __name__ == "__main__":
    unittest.main()
