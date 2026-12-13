"""Fixtures for skills/pr-review/scripts/pr-review-report-projection.py, run by `mise run test`.

The projection needs markdown-it-py (declared inline for `uv run --script`). When the running
Python lacks it, this file re-executes itself once under `uv run --with markdown-it-py`.
Reports live under a temp XDG_STATE_HOME, the same root the helper uses in real runs.
"""

from __future__ import annotations

import os
import shutil
import sys

sys.dont_write_bytecode = True

try:
    import markdown_it  # noqa: F401
except ImportError:
    if os.environ.get("PR_REVIEW_UV_REEXEC") != "1" and shutil.which("uv"):
        os.environ["PR_REVIEW_UV_REEXEC"] = "1"
        os.execvp(
            "uv",
            [
                "uv",
                "run",
                "--no-project",
                "--quiet",
                "--with",
                "markdown-it-py>=3,<5",
                "python",
                "-B",
                os.path.abspath(__file__),
                *sys.argv[1:],
            ],
        )
    raise SystemExit("markdown-it-py is not importable and uv is not on PATH")

import hashlib
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pr_review_fixtures import SCRIPTS, load_script

PROJECTION = SCRIPTS / "pr-review-report-projection.py"
GROUP_REPORT = SCRIPTS / "pr-review-group-report.py"
SHA_A, SHA_B = "a" * 40, "b" * 40


def minimal_report(schema=1):
    continuity = (
        "**Prior review continuity**: N-A (no prior audit)\n" if schema == 2 else ""
    )
    prior = "## 上一輪 findings 對帳\n\nN-A — no prior audit\n\n" if schema == 2 else ""
    return f"""# PR #1 Code Review

**Report projection schema**: {schema}
**Review input basis**: input_binding: verified
**覆蓋 (ENH-A)**: missed 0
{continuity}
{prior}## 發現總覽

| # | 問題 | 最終建議 | Action | Action 理由 |
|---|---|---|---|---|
| F-01 | 問題 | Should Fix | auto-fix | 修法明確 |

F-01 finding_uid: 0123456789abcdef0123 action=auto-fix

### Inline Comments per Finding

#### F-01 問題

**File**: `src/a.ts`
**Line**: 1

**Comment**:
```
ACTIONABLE_PAYLOAD
```

## 審查細節

only in the audit file
"""


class ProjectionBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(os.path.realpath(tmp.name))
        self.env = {**os.environ, "XDG_STATE_HOME": str(self.state)}
        self.root = self.state / "pr-review" / "reports"
        self.module = load_script("pr-review-report-projection.py")
        self.module.REPORT_ROOT = self.root.resolve(strict=False)

    def publish(self, draft, audit, main):
        return subprocess.run(
            [sys.executable, "-B", str(PROJECTION), str(draft), str(audit), str(main)],
            capture_output=True,
            text=True,
            env=self.env,
            check=False,
        )

    def single_paths(self, repo="saas", number=1):
        directory = self.root / repo
        directory.mkdir(parents=True, exist_ok=True)
        return (
            directory / f"pr-{number}-review.audit.draft.md",
            directory / f"pr-{number}-review.audit.md",
            directory / f"pr-{number}-review.md",
        )


class SingleReportTest(ProjectionBase):
    def test_report_root_follows_xdg_state_home(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import importlib.util,sys;"
                    f"s=importlib.util.spec_from_file_location('p',{str(PROJECTION)!r});"
                    "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(m.REPORT_ROOT)"
                ),
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=False,
        )
        self.assertEqual(proc.stdout.strip(), str(self.root.resolve()))

    def test_schema_one_publishes_a_bound_pair_and_consumes_the_draft(self):
        draft, audit, main = self.single_paths()
        draft.write_text(minimal_report())
        proc = self.publish(draft, audit, main)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(draft.exists())
        audit_text, main_text = audit.read_text(), main.read_text()
        generation = [
            line
            for line in audit_text.splitlines()
            if line.startswith("**Report generation**:")
        ]
        self.assertEqual(len(generation), 1)
        self.assertIn(generation[0], main_text)
        self.assertIn("ACTIONABLE_PAYLOAD", main_text)
        self.assertIn("[完整證據副檔](pr-1-review.audit.md)", main_text)
        self.assertNotIn("only in the audit file", main_text)
        self.assertIn("only in the audit file", audit_text)

    def test_schema_two_requires_the_prior_continuity_contract(self):
        self.module.project_report(
            minimal_report(2), "pr-1-review.audit.md", require_schema=True
        )
        broken = minimal_report(2).replace("N-A — no prior audit\n", "something else\n")
        with self.assertRaisesRegex(ValueError, "prior-review-continuity"):
            self.module.project_report(
                broken, "pr-1-review.audit.md", require_schema=True
            )

    def test_invalid_draft_leaves_the_existing_pair_and_restores_the_draft(self):
        draft, audit, main = self.single_paths()
        draft.write_text(minimal_report())
        self.assertEqual(self.publish(draft, audit, main).returncode, 0)
        before = (audit.read_text(), main.read_text())
        bad = minimal_report().replace("F-01 finding_uid", "F-02 finding_uid")
        draft.write_text(bad)
        proc = self.publish(draft, audit, main)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("source report contract mismatch", proc.stderr)
        self.assertEqual((audit.read_text(), main.read_text()), before)
        self.assertEqual(draft.read_text(), bad)

    def test_unwritable_report_directory_is_a_json_status_not_a_traceback(self):
        draft, audit, main = self.single_paths()
        draft.write_text(minimal_report())
        draft.parent.chmod(0o500)
        self.addCleanup(draft.parent.chmod, 0o700)
        proc = self.publish(draft, audit, main)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(
            (result["status"], result["reason_codes"]),
            ("BLOCKED", ["STATE_NOT_WRITABLE"]),
        )
        self.assertTrue(result["path"].startswith(str(draft.parent)), result["path"])
        self.assertEqual(draft.read_text(), minimal_report())
        self.assertFalse(main.exists())

    def test_paths_outside_the_report_root_or_symlinked_are_refused(self):
        outside = self.state / "elsewhere" / "saas"
        outside.mkdir(parents=True)
        (outside / "pr-1-review.audit.draft.md").write_text(minimal_report())
        proc = self.publish(
            outside / "pr-1-review.audit.draft.md",
            outside / "pr-1-review.audit.md",
            outside / "pr-1-review.md",
        )
        self.assertIn("canonical report root", proc.stderr)
        draft, audit, main = self.single_paths()
        draft.write_text(minimal_report())
        target = self.state / "target.md"
        target.write_text("keep")
        main.symlink_to(target)
        proc = self.publish(draft, audit, main)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(target.read_text(), "keep")
        main.unlink()
        sibling = draft.parent / "pr-1-review.copy.md"
        sibling.write_text("keep")
        main.symlink_to(sibling)
        proc = self.publish(draft, audit, main)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(sibling.read_text(), "keep")
        self.assertTrue(draft.exists())


class StepTextFollowsProjectionTest(ProjectionBase):
    """Drafts written exactly as the step files say must publish.

    Each case reads its rule from the step text instead of restating it, so a step that drifts
    from the projection's contract fails here.
    """

    STEPS = SCRIPTS.parent / "steps"

    def finding_rows(self, rows):
        table = "\n".join(
            f"| F-{n:02d} | {title} | {suggestion} | {action} | 理由 |"
            for n, title, suggestion, action, _ in rows
        )
        return f"""| # | 問題 | 最終建議 | Action | Action 理由 |
|---|---|---|---|---|
{table}

auto-fix 只是處置建議；沒有使用者另行下令，不修改 code、commit、push 或 PR。
"""

    def test_inline_blocks_follow_the_publish_step(self):
        text = " ".join(
            (self.STEPS / "publish.md").read_text().replace("`", "").split()
        )
        exemption = re.search(r"with inline=none appended only on (.*?)\.", text)
        self.assertIsNotNone(exemption, "publish.md names no inline=none rule")
        block_rule = re.search(
            r"Then ### Inline Comments per Finding(.*?)\(a finding pinned", text
        )
        self.assertIsNotNone(block_rule, "publish.md names no inline block rule")
        rule = block_rule.group(1)

        def exempt(action, has_line):
            # The rule exempts exactly a no-op row without a file:line.
            return action == "no-op" and not has_line

        def needs_block(action, has_line):
            if "every row without inline=none needs at least one block" in rule:
                return not exempt(action, has_line)
            self.fail(f"unrecognised inline block rule: {rule!r}")

        rows = [
            (1, "修法明確", "Should Fix", "auto-fix", True),
            (2, "外部席誤判", "參考用", "no-op", True),
            (3, "沒有位置的提醒", "參考用", "no-op", False),
        ]
        uid_lines, blocks = [], []
        for n, title, _, action, has_line in rows:
            suffix = " inline=none" if exempt(action, has_line) else ""
            uid_lines.append(f"F-{n:02d} finding_uid: {n:020x} action={action}{suffix}")
            if needs_block(action, has_line):
                blocks.append(
                    f"#### F-{n:02d} {title}\n\n**File**: `src/a.ts`\n**Line**: {n}\n\n"
                    f"**Comment**:\n```\nPAYLOAD-{n}\n```\n"
                )
        draft_text = (
            "# PR #1 Code Review\n\n**Report projection schema**: 1\n"
            "**Review input basis**: input_binding: verified\n"
            "**覆蓋 (ENH-A)**: missed 0\n\n## 發現總覽\n\n"
            + self.finding_rows(rows)
            + "\n"
            + "\n".join(uid_lines)
            + "\n\n### Inline Comments per Finding\n\n"
            + "\n".join(blocks)
        )
        draft, audit, main = self.single_paths()
        draft.write_text(draft_text)
        proc = self.publish(draft, audit, main)
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])

    def test_zero_prior_findings_follow_the_prior_review_step(self):
        text = " ".join((self.STEPS / "prior-review.md").read_text().split())
        match = re.search(
            r"Zero actionable findings: `([^`]+)`.*?the section[^`]*`([^`]+)`", text
        )
        self.assertIsNotNone(match, "prior-review.md names no zero-findings form")
        header, body = match.groups()
        draft_text = (
            minimal_report(2)
            .replace(
                "**Prior review continuity**: N-A (no prior audit)",
                f"**Prior review continuity**: {header}",
            )
            .replace("N-A — no prior audit", body)
        )
        draft, audit, main = self.single_paths()
        draft.write_text(draft_text)
        proc = self.publish(draft, audit, main)
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])


class LocalReportTest(ProjectionBase):
    HEAD12 = "0123456789ab"

    def local_paths(self, key=HEAD12, repo="saas"):
        directory = self.root / repo
        directory.mkdir(parents=True, exist_ok=True)
        return (
            directory / f"local-{key}-review.audit.draft.md",
            directory / f"local-{key}-review.audit.md",
            directory / f"local-{key}-review.md",
        )

    def local_report(self, key=HEAD12):
        return minimal_report().replace(
            "# PR #1 Code Review", f"# Local {key} Code Review"
        )

    def test_local_report_publishes_beside_pr_reports(self):
        draft, audit, main = self.local_paths()
        draft.write_text(self.local_report())
        proc = self.publish(draft, audit, main)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            f"[完整證據副檔](local-{self.HEAD12}-review.audit.md)", main.read_text()
        )
        self.assertFalse(draft.exists())

    def test_local_title_must_name_the_same_head(self):
        draft, audit, main = self.local_paths()
        for text in (self.local_report("ba9876543210"), minimal_report()):
            draft.write_text(text)
            proc = self.publish(draft, audit, main)
            self.assertIn("preamble-structure", proc.stderr)
            self.assertFalse(main.exists())

    def test_local_names_need_twelve_hex_and_one_repo_dir(self):
        for key in ("0123456789", "0123456789abcd", "0123456789AB"):
            draft, audit, main = self.local_paths(key)
            draft.write_text(self.local_report(key))
            self.assertNotEqual(self.publish(draft, audit, main).returncode, 0, key)
        flat = self.root
        flat.mkdir(parents=True, exist_ok=True)
        draft = flat / f"local-{self.HEAD12}-review.audit.draft.md"
        draft.write_text(self.local_report())
        proc = self.publish(
            draft,
            flat / f"local-{self.HEAD12}-review.audit.md",
            flat / f"local-{self.HEAD12}-review.md",
        )
        self.assertIn("exactly one repository directory", proc.stderr)


class GroupReportProjectionTest(ProjectionBase):
    def render(self, findings, identity="local:/work/repo#main"):
        set_identity = "sha256:" + hashlib.sha256(identity.encode()).hexdigest()
        payload = {
            "set_identity": set_identity,
            "targets": [{"target_identity": identity, "head": SHA_A, "base": SHA_B}],
            "findings": findings,
        }
        proc = subprocess.run(
            [sys.executable, "-B", str(GROUP_REPORT), "render"],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return set_identity[7:19], proc.stdout

    def group_paths(self, stable, repo="saas"):
        directory = self.root / repo / "sets"
        directory.mkdir(parents=True, exist_ok=True)
        return (
            directory / f"set-{stable}-review.audit.draft.md",
            directory / f"set-{stable}-review.audit.md",
            directory / f"set-{stable}-review.md",
        )

    def test_rendered_local_set_publishes_and_republish_backs_up_the_previous_pair(
        self,
    ):
        finding = {
            "target_identity": "local:/work/repo#main",
            "file": "src/a.py",
            "line": 4,
            "anchor": "x = 1",
            "root_cause": "off by one",
            "source": "spec-compliance",
            "suggestion": "Must Fix",
            "action": "auto-fix",
            "action_reason": "修法明確",
            "comment": "use range(n)",
        }
        stable, draft_text = self.render([finding])
        draft, audit, main = self.group_paths(stable)
        draft.write_text(draft_text)
        proc = self.publish(draft, audit, main)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("use range(n)", main.read_text())
        self.assertIn("## 跨目標位置", main.read_text())

        _, second = self.render([])
        draft.write_text(second)
        proc = self.publish(draft, audit, main)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        backups = sorted(path.name for path in draft.parent.glob("*.bak.md"))
        self.assertEqual(len(backups), 2, backups)
        self.assertIn("本輪零 finding", main.read_text())

    def test_set_reports_outside_repo_dir_sets_are_refused(self):
        stable, draft_text = self.render([])
        for directory in (self.root / "sets", self.root / "saas" / "other"):
            directory.mkdir(parents=True, exist_ok=True)
            draft = directory / f"set-{stable}-review.audit.draft.md"
            draft.write_text(draft_text)
            proc = self.publish(
                draft,
                directory / f"set-{stable}-review.audit.md",
                directory / f"set-{stable}-review.md",
            )
            self.assertNotEqual(proc.returncode, 0, directory)
            self.assertTrue(draft.exists())

    def test_group_draft_under_a_single_pr_name_is_refused(self):
        _, draft_text = self.render([])
        draft, audit, main = self.single_paths()
        draft.write_text(draft_text)
        proc = self.publish(draft, audit, main)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("schema-family", proc.stderr)


if __name__ == "__main__":
    unittest.main()
