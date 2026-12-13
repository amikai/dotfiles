"""Fixtures for skills/pr-review/scripts/sem-pr-blast-radius.sh and poll-liveness.sh, run by `mise run test`.

sem is a stub on PATH that logs its argv and answers in the JSON shapes of sem 0.30.1
(`diff --format json` changes[], `impact --json` dependents[]/tests[]/callersComplete). The poll
cases stub pgrep, kill and pkill, so each liveness answer is fixed and no kill can happen.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pr_review_fixtures import SCRIPTS, commit, git, init_repo, write_stub

SEM_SCRIPT = SCRIPTS / "sem-pr-blast-radius.sh"
POLL = SCRIPTS / "poll-liveness.sh"
FAKE_SEM = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_SEM_LOG"], "a") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[1] == "diff":
    print(json.dumps({"changes": [
        {"changeType": "modified", "entityType": "function", "entityId": "src/a.py::function::hot",
         "entityName": "hot", "filePath": "src/a.py"},
        {"changeType": "modified", "entityType": "function", "entityId": ".github/x.py::function::ci",
         "entityName": "ci", "filePath": ".github/x.py"},
        {"changeType": "added", "entityType": "function", "entityId": "src/a.py::function::new",
         "entityName": "new", "filePath": "src/a.py"},
    ]}))
else:
    print(json.dumps({"callersComplete": False,
                      "dependents": [{"name": "caller", "type": "function", "file": "src/b.py", "lines": [1, 2]}],
                      "tests": []}))
"""


class SemBlastRadiusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.repo = init_repo(self.tmp / "repo")
        self.base = commit(self.repo, "src/a.py", "def hot():\n    return 1\n")
        git(self.repo, "checkout", "-q", "-b", "work")
        commit(self.repo, "src/a.py", "def hot():\n    return 2\n")
        commit(self.repo, ".github/x.py", "def ci():\n    return 1\n")
        git(self.repo, "checkout", "-q", "master")
        self.master_tip = commit(self.repo, "other.txt", "o\n")
        git(self.repo, "checkout", "-q", "work")
        self.bin = self.tmp / "bin"
        write_stub(self.bin, "sem", FAKE_SEM)
        self.log = self.tmp / "sem.log"
        self.env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_SEM_LOG": str(self.log),
            "SEM_CACHE_DIR": str(self.tmp / "cache"),
        }

    def run_script(self, *args, env=None):
        proc = subprocess.run(
            ["bash", str(SEM_SCRIPT), *args],
            capture_output=True,
            text=True,
            env=env or self.env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        calls = (
            [json.loads(line) for line in self.log.read_text().splitlines()]
            if self.log.exists()
            else []
        )
        return proc.stdout, calls

    def test_pr_and_local_callers_compare_against_the_merge_base(self):
        output, calls = self.run_script(str(self.repo), "master")
        diff = calls[0]
        self.assertEqual(
            diff[: diff.index("--from") + 2], ["diff", "--from", self.base]
        )
        self.assertIn(
            "`hot` (src/a.py): 1 dependents (callers incomplete) / 0 tests", output
        )
        impacts = [call for call in calls if call[0] == "impact"]
        self.assertEqual(
            impacts, [["impact", "--entity-id", "src/a.py::function::hot", "--json"]]
        )
        self.assertIn("not analysed (sem skips dot directories): .github/x.py", output)

    def test_range_callers_use_the_given_start_and_the_review_diff_files(self):
        review_diff = self.tmp / "review.diff"
        review_diff.write_text("diff --git a/src/a.py b/src/a.py\n")
        output, calls = self.run_script(
            str(self.repo), self.master_tip, str(review_diff)
        )
        self.assertEqual(calls[0][calls[0].index("--from") + 1], self.master_tip)
        self.assertNotIn("dot directories", output)
        self.assertIn("`hot`", output)

    def test_missing_sem_or_repo_is_silent(self):
        # Only bash and git: a system directory may hold an unrelated `sem` (GNU parallel's on
        # Ubuntu runners).
        no_sem = self.tmp / "no-sem-bin"
        no_sem.mkdir()
        for tool in ("bash", "git"):
            (no_sem / tool).symlink_to(shutil.which(tool))
        env = {**self.env, "PATH": str(no_sem)}
        output, _ = self.run_script(str(self.repo), "master", env=env)
        self.assertEqual(output, "")
        output, calls = self.run_script(str(self.tmp), "master")
        self.assertEqual((output, calls), ("", []))


PGREP_STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "$STUB_LOG"
exit "${STUB_PGREP_RC:-1}"
"""
KILL_STUB = """#!/bin/sh
printf 'KILL %s\\n' "$*" >> "$STUB_LOG"
"""


class PollLivenessTest(unittest.TestCase):
    """pgrep is a stub (a sandboxed shell cannot list processes), so each liveness answer is set."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.artifact = self.tmp / "artifact.log"
        self.artifact.write_text("working\n")
        self.bin = self.tmp / "bin"
        write_stub(self.bin, "pgrep", PGREP_STUB)
        for name in ("kill", "pkill"):
            write_stub(self.bin, name, KILL_STUB)
        self.log = self.tmp / "calls.log"

    def poll(self, pgrep_rc, *extra):
        env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_PGREP_RC": str(pgrep_rc),
        }
        return subprocess.run(
            [
                "bash",
                str(POLL),
                "poll",
                "--pgrep",
                "codex review",
                "--success",
                "TASK_DONE",
                "--interval",
                "1",
                *extra,
                str(self.artifact),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_success_marker_is_done(self):
        self.artifact.write_text("... TASK_DONE\n")
        proc = self.poll(0, "--deadline", "5")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertTrue(proc.stdout.startswith("DONE"))

    def test_gone_process_without_marker_is_dead(self):
        proc = self.poll(1, "--deadline", "5")
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn("DEAD", proc.stdout)
        self.assertIn("-f -- codex review", self.log.read_text())

    def test_live_process_until_deadline_is_still_running(self):
        proc = self.poll(0, "--deadline", "2")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("STILL_RUNNING", proc.stdout)

    def test_unlistable_processes_are_never_reported_dead(self):
        proc = self.poll(3, "--deadline", "2")
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("liveness unknown", proc.stdout)

    def test_idle_artifact_with_live_process_is_stuck_but_never_killed(self):
        old = time.time() - 120
        os.utime(self.artifact, (old, old))
        proc = self.poll(0, "--deadline", "5", "--stuck", "60")
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertNotIn("KILL", self.log.read_text())

    def test_usage_errors_exit_64(self):
        for args in (
            ["poll", "--pgrep", "x"],
            ["poll", "--pgrep", "x", "--success", "y", "--deadline", "soon", "f"],
            ["bogus"],
        ):
            proc = subprocess.run(
                ["bash", str(POLL), *args], capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 64, args)

    def test_find_rollout_matches_workdir_under_codex_home(self):
        codex_home = self.tmp / "codex"
        day = codex_home / "sessions" / "2026" / "12" / "08"
        day.mkdir(parents=True)
        mine = day / "rollout-1.jsonl"
        mine.write_text(json.dumps({"cwd": "/work/.worktrees/review-pr-7"}) + "\n")
        (day / "rollout-2.jsonl").write_text(json.dumps({"cwd": "/elsewhere"}) + "\n")
        env = {**os.environ, "CODEX_HOME": str(codex_home)}
        proc = subprocess.run(
            ["bash", str(POLL), "find-rollout", "/work/.worktrees/review-pr-7", "0"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, str(mine)))
        proc = subprocess.run(
            ["bash", str(POLL), "find-rollout", "/nowhere", "0"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
