"""Fixtures for hooks/pr_review_report_write_gate.py (native Antigravity PreToolUse hook)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HOOKS = Path(__file__).resolve().parents[1] / "hooks"
GATE = HOOKS / "pr_review_report_write_gate.py"


class Gate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.state = self.tmp / "state"
        self.root = self.tmp / "xdg-state" / "pr-review" / "reports"
        (self.root / "repo" / "sets").mkdir(parents=True)
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.tmp / "home"),
            "XDG_STATE_HOME": str(self.tmp / "xdg-state"),
            "PR_REVIEW_REPORT_WRITE_GATE_STATE_DIR": str(self.state),
        }

    def run_gate(self, payload, env=None):
        r = subprocess.run(
            [sys.executable, "-B", str(GATE)],
            input=payload if isinstance(payload, str) else json.dumps(payload),
            capture_output=True,
            text=True,
            env={**self.env, **(env or {})},
            timeout=10,
            check=False,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def write(
        self,
        path,
        tool="write_file",
        arg_key="Path",
        cwd=None,
        workspace_paths=None,
        truncated=False,
        env=None,
    ):
        payload = {
            "hookEventName": "PreToolUse",
            "conversationId": "c1",
            "toolCall": {
                "id": "toolu_01",
                "name": tool,
                "args": {arg_key: str(path)},
            },
        }
        if cwd is not None:
            payload["cwd"] = str(cwd)
        if workspace_paths is not None:
            payload["workspacePaths"] = [str(p) for p in workspace_paths]
        if truncated:
            payload["toolInputTruncated"] = True
        return self.run_gate(payload, env)

    def allowed(self, out):
        self.assertEqual(out, {"decision": "allow"})

    def denied(self, out, code):
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("[pr-review-report-write-gate]", out.get("reason", ""))
        self.assertNotIn("hookSpecificOutput", out)
        rows = [
            json.loads(x)
            for x in (self.state / "pr-review-report-write-gate.jsonl")
            .read_text()
            .splitlines()
        ]
        self.assertEqual(rows[-1]["reason"], code)
        self.assertEqual(rows[-1]["session"], "c1")

    # ---- known-good: drafts at canonical places and unrelated files pass ------------------

    def test_canonical_drafts_pass(self):
        for rel in (
            "repo/pr-12-review.audit.draft.md",
            "repo/local-0123456789ab-review.audit.draft.md",
            "repo/sets/set-a1.b_2-review.audit.draft.md",
        ):
            with self.subTest(rel):
                self.allowed(self.write(self.root / rel))
        for tool, arg_key in (
            ("edit_file", "Path"),
            ("write_to_file", "TargetFile"),
            ("replace_file_content", "TargetFile"),
            ("multi_replace_file_content", "TargetFile"),
        ):
            with self.subTest(tool):
                self.allowed(
                    self.write(
                        self.root / "repo/pr-1-review.audit.draft.md",
                        tool=tool,
                        arg_key=arg_key,
                    )
                )

    def test_other_files_and_tools_pass(self):
        self.allowed(self.write(self.tmp / "notes.md"))
        self.allowed(self.write(self.root / "repo" / "scratch.md"))
        self.allowed(
            self.run_gate(
                {
                    "hookEventName": "PreToolUse",
                    "conversationId": "c1",
                    "toolCall": {
                        "name": "read_file",
                        "args": {"Path": str(self.root / "repo/pr-1-review.md")},
                    },
                }
            )
        )
        self.allowed(self.run_gate("not json"))

    # ---- known-bad: finals anywhere, drafts off the canonical layout ----------------------

    def test_final_and_audit_reports_are_denied_everywhere(self):
        for path in (
            self.root / "repo/pr-12-review.md",
            self.root / "repo/pr-12-review.audit.md",
            self.root / "repo/sets/set-x-review.md",
            self.root / "repo/local-0123456789ab-review.audit.md",
            self.tmp / "elsewhere" / "PR-7-Review.md",
        ):
            with self.subTest(str(path)):
                self.denied(self.write(path), "FINAL_REPORT_PATH")

    def test_drafts_off_layout_are_denied(self):
        for path in (
            self.tmp / "pr-1-review.audit.draft.md",
            self.root / "pr-1-review.audit.draft.md",
            self.root / "repo/extra/pr-1-review.audit.draft.md",
            self.root / "repo/sets/pr-1-review.audit.draft.md",
            self.root / "repo/set-x-review.audit.draft.md",
            self.root / "repo/PR-1-review.audit.draft.md",
        ):
            with self.subTest(str(path)):
                self.denied(self.write(path), "DRAFT_REPORT_PATH")

    def test_truncated_tool_input_fails_closed(self):
        self.denied(
            self.write(self.tmp / "notes.md", truncated=True),
            "TOOL_INPUT_TRUNCATED",
        )

    # ---- boundary: relative paths, symlinks, env root -------------------------------------

    def test_relative_paths_use_cwd_or_workspace_paths(self):
        self.allowed(
            self.write("pr-3-review.audit.draft.md", cwd=self.root / "repo")
        )
        self.allowed(
            self.write(
                "pr-3-review.audit.draft.md",
                workspace_paths=[self.root / "repo"],
            )
        )
        self.denied(
            self.write("pr-3-review.audit.draft.md", cwd=self.tmp),
            "DRAFT_REPORT_PATH",
        )
        self.allowed(self.write("pr-3-review.md"))  # no cwd/workspacePaths: cannot place it

    def test_symlinked_draft_is_judged_by_its_target(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.root / "linked").symlink_to(outside)
        self.denied(
            self.write(self.root / "linked/pr-1-review.audit.draft.md"),
            "DRAFT_REPORT_PATH",
        )

    def test_explicit_root_env(self):
        other = self.tmp / "custom"
        (other / "r").mkdir(parents=True)
        env = {"PR_REVIEW_REPORT_ROOT": str(other)}
        self.allowed(self.write(other / "r/pr-1-review.audit.draft.md", env=env))
        self.denied(
            self.write(self.root / "repo/pr-1-review.audit.draft.md", env=env),
            "DRAFT_REPORT_PATH",
        )

    # ---- own lifecycle --------------------------------------------------------------------

    def test_sentinel_and_env_disable(self):
        final = self.root / "repo/pr-1-review.md"
        self.allowed(
            self.write(final, env={"PR_REVIEW_REPORT_WRITE_GATE_DISABLE": "1"})
        )
        self.state.mkdir(exist_ok=True)
        (self.state / "pr-review-report-write-gate.disabled").write_text("")
        self.allowed(self.write(final))

    def test_linked_audit_log_is_refused(self):
        victim = self.tmp / "victim"
        victim.write_text("keep")
        self.state.mkdir()
        (self.state / "pr-review-report-write-gate.jsonl").symlink_to(victim)
        out = self.write(self.root / "repo/pr-1-review.md")
        self.assertEqual(out.get("decision"), "deny")
        self.assertEqual(victim.read_text(), "keep")


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "-v", *sys.argv[1:]])
