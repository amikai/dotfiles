"""Fixtures for skills/pr-review/scripts/pr-review-cc-group-flow.py and pr-review-group-report.py,
run by `mise run test`.

A real local-kind preparation (pr-review-targets.py prepare) feeds the Claude seat plan and the
fixed-reply reducer; the group report is checked for the dropped formal-spec gate, Claude/external
routing and cleanup containment.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pr_review_fixtures import SCRIPTS, commit, git, init_repo, run_json

FLOW = "pr-review-cc-group-flow.py"
REPORT = "pr-review-group-report.py"
TARGETS = "pr-review-targets.py"
SAAS = "github:github.com/acme/saas#11"
DASH = "github:github.com/acme/dashboard#7"
SHA_A, SHA_B, SHA_C = "a" * 40, "b" * 40, "c" * 40


def set_identity(*identities):
    joined = "\n".join(sorted(identities))
    return "sha256:" + hashlib.sha256(joined.encode()).hexdigest()


def finding(target, file, cause, source="cc", **extra):
    return {
        "target_identity": target,
        "file": file,
        "line": 3,
        "anchor": "return value",
        "root_cause": cause,
        "source": source,
        "suggestion": "Should Fix",
        "action": "ask-user",
        **extra,
    }


class LocalPlanBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.repo = init_repo(self.tmp / "repo")
        commit(self.repo, "a.txt", "a\n")
        git(self.repo, "checkout", "-q", "-b", "work")
        commit(self.repo, "src/one.py", "one\n")
        commit(self.repo, "src/two.py", "two\n")
        _, prepared = run_json(
            TARGETS,
            "prepare",
            {
                "run_id": "run-g",
                "state_root": str(self.tmp / "state"),
                "profile_path": str(self.tmp / "none.yaml"),
                "local": {"ref": "master", "repo": str(self.repo)},
            },
        )
        self.assertEqual(prepared["status"], "READY", prepared)
        self.path = prepared["preparation_path"]
        self.identity = prepared["targets"][0]["target_identity"]
        selection = [
            {"seat": "code-reviewer", "angle": "context-aware primary"},
            {"seat": "spec-compliance-reviewer", "angle": "spec-compliance"},
            {"seat": "codex", "angle": "Codex neutral"},
        ]
        run_json(
            TARGETS, "finalize", {"preparation_path": self.path, "selection": selection}
        )

    def accounted(self, *files, disposition="reviewed"):
        return [
            {"target_identity": self.identity, "file": name, "disposition": disposition}
            for name in files
        ]


class CcGroupFlowTest(LocalPlanBase):
    def test_plan_dispatches_one_entry_per_claude_angle_including_spec_compliance(self):
        _, plan = run_json(
            FLOW, "plan", {"preparation_path": self.path, "confirmation": "go"}
        )
        self.assertEqual(plan["status"], "READY", plan)
        self.assertEqual(plan["mode"], "local")
        angles = [(item["seat"], item["angle"]) for item in plan["dispatches"]]
        self.assertEqual(
            angles,
            [
                ("code-reviewer", "context-aware primary"),
                ("spec-compliance-reviewer", "spec-compliance"),
            ],
        )
        material = plan["dispatches"][0]["targets"][0]
        self.assertEqual(material["kind"], "local")
        self.assertTrue(Path(material["review_diff"]["file"]).is_file())

    def test_plan_waits_for_this_rounds_confirmation(self):
        _, plan = run_json(FLOW, "plan", {"preparation_path": self.path})
        self.assertEqual(
            (plan["status"], plan["reason"]), ("BLOCKED", "awaiting-confirmation")
        )
        self.assertEqual(plan["dispatches"], [])

    def test_plan_and_reduce_support_language_reviewer_alongside_code_reviewer(self):
        run_json(
            TARGETS,
            "finalize",
            {
                "preparation_path": self.path,
                "selection": [
                    {"seat": "language-reviewer", "angle": "context-aware primary"},
                    {"seat": "code-reviewer", "angle": "context-aware primary"},
                ],
            },
        )
        _, plan = run_json(
            FLOW, "plan", {"preparation_path": self.path, "confirmation": "go"}
        )
        self.assertEqual(plan["status"], "READY", plan)
        self.assertEqual(
            [(item["seat"], item["angle"]) for item in plan["dispatches"]],
            [
                ("language-reviewer", "context-aware primary"),
                ("code-reviewer", "context-aware primary"),
            ],
        )
        _, result = run_json(
            FLOW,
            "reduce",
            {
                "preparation_path": self.path,
                "confirmation": "go",
                "responses": [
                    {
                        "status": "ok",
                        "findings": [],
                        "accounted_files": self.accounted("src/one.py", "src/two.py"),
                    },
                    {
                        "status": "ok",
                        "findings": [],
                        "accounted_files": self.accounted("src/one.py", "src/two.py"),
                    },
                ],
                "repair_seat": "language-reviewer",
            },
        )
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(result["coverage"]["state"], "COMPLETE")
        self.assertEqual(result["failed_seats"], [])

    def test_reduce_counts_coverage_for_local_targets_and_writes_the_ledger(self):
        responses = [
            {
                "status": "ok",
                "findings": [],
                "accounted_files": self.accounted("src/one.py", "src/two.py"),
            },
            {
                "status": "ok",
                "findings": [],
                "accounted_files": self.accounted("src/one.py"),
            },
        ]
        _, result = run_json(
            FLOW,
            "reduce",
            {
                "preparation_path": self.path,
                "confirmation": "go",
                "responses": responses,
            },
        )
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(
            result["coverage"]["counts"],
            {"total": 2, "reviewed": 2, "skipped": 0, "unaccounted": 0},
        )
        self.assertEqual(result["reviewer_call_count"], 2)
        ledger = Path(result["ledger_path"])
        self.assertEqual(ledger.parent.name, "run-g")
        self.assertEqual(json.loads(ledger.read_text())["status"], "COMPLETE")

    def test_unwritable_ledger_directory_is_a_json_status_not_a_traceback(self):
        run_dir = Path(self.path).parent / "materials" / "run-g"
        run_dir.chmod(0o500)
        self.addCleanup(run_dir.chmod, 0o700)
        responses = [
            {
                "status": "ok",
                "accounted_files": self.accounted("src/one.py", "src/two.py"),
            },
            {"status": "ok", "accounted_files": self.accounted("src/one.py")},
        ]
        code, result = run_json(
            FLOW,
            "reduce",
            {
                "preparation_path": self.path,
                "confirmation": "go",
                "responses": responses,
            },
        )
        self.assertEqual(code, 1)
        self.assertEqual(
            (result["status"], result["reason_codes"]),
            ("BLOCKED", ["STATE_NOT_WRITABLE"]),
        )
        self.assertTrue(result["path"].startswith(str(run_dir)), result["path"])

    def test_unaccounted_file_gets_one_repair_round_then_stays_unverified(self):
        responses = [
            {"status": "ok", "accounted_files": self.accounted("src/one.py")},
            {
                "status": "ok",
                "accounted_files": self.accounted("src/one.py", disposition="SKIPPED"),
            },
            {"status": "ok", "accounted_files": []},
        ]
        _, result = run_json(
            FLOW,
            "reduce",
            {
                "preparation_path": self.path,
                "confirmation": "go",
                "repair_seat": "code-reviewer",
                "responses": responses,
            },
        )
        self.assertEqual(result["repair_rounds"], 1)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(
            result["coverage"]["unverified"],
            [{"target_identity": self.identity, "file": "src/two.py"}],
        )

    def reduce(self, responses, **extra):
        payload = {"preparation_path": self.path, "confirmation": "go", **extra}
        return run_json(FLOW, "reduce", {**payload, "responses": responses})

    def test_only_the_primary_covers_files(self):
        everything = self.accounted("src/one.py", "src/two.py")
        _, result = self.reduce(
            [
                {"status": "error", "reason": "timeout"},
                {"status": "ok", "accounted_files": everything},
            ]
        )
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["coverage"]["state"], "UNVERIFIED")
        self.assertEqual(result["coverage"]["counts"]["unaccounted"], 2)

    def test_coverage_is_not_applicable_without_a_primary(self):
        selection = [{"seat": "security-reviewer", "angle": "security"}]
        run_json(
            TARGETS, "finalize", {"preparation_path": self.path, "selection": selection}
        )
        _, result = self.reduce([{"status": "ok"}])
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(result["coverage"], {"state": "N-A", "unverified": []})

    def test_a_reply_no_dispatch_consumes_is_an_error(self):
        replies = [
            {"status": "ok", "accounted_files": self.accounted("src/one.py")},
            {"status": "ok"},
            {"status": "ok", "accounted_files": self.accounted("src/two.py")},
        ]
        code, result = self.reduce(replies, repair_seat="code-reviwer")
        self.assertEqual((code, result["reason_codes"]), (1, ["UNUSED_RESPONSES"]))
        _, result = self.reduce(replies, repair_seat="code-reviewer")
        self.assertEqual(result["status"], "COMPLETE", result)


class SingleTargetFlowTest(unittest.TestCase):
    def test_single_pr_target_keeps_the_single_target_path(self):
        state = {"targets": [{"target_identity": SAAS}], "status": "READY"}
        _, plan = run_json(FLOW, "plan", {"state": state, "confirmation": "go"})
        self.assertEqual(
            (plan["status"], plan["mode"]), ("SKIPPED", "legacy-single-target")
        )


class GroupReportTest(unittest.TestCase):
    def payload(self, findings, targets=None):
        targets = targets or [
            {"target_identity": SAAS, "head": SHA_A, "base": SHA_B},
            {"target_identity": DASH, "head": SHA_C, "base": SHA_B},
        ]
        return {
            "set_identity": set_identity(*(t["target_identity"] for t in targets)),
            "targets": targets,
            "findings": findings,
        }

    def test_spec_compliance_findings_are_admitted_like_any_claude_seat(self):
        payload = self.payload(
            [
                finding(
                    SAAS, "src/a.ts", "spec clause breach", source="spec-compliance"
                ),
                finding(SAAS, "src/a.ts", "spec clause breach", source="codex"),
            ]
        )
        _, result = run_json(REPORT, "reconcile", payload)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["refused"], [])
        group = result["groups"][0]
        self.assertEqual(group["sources"], ["codex", "spec-compliance"])
        self.assertEqual(group["routed_to"], "baseline_check")

    def test_external_claude_source_reconciles_as_cross_model_seat(self):
        payload = self.payload(
            [
                finding(SAAS, "src/a.ts", "shared bug", source="cc"),
                finding(SAAS, "src/a.ts", "shared bug", source="claude"),
                finding(SAAS, "src/b.ts", "claude-only bug", source="claude"),
            ]
        )
        _, result = run_json(REPORT, "reconcile", payload)
        self.assertEqual(result["status"], "OK")
        by_cause = {group["root_cause"]: group for group in result["groups"]}
        self.assertEqual(by_cause["shared bug"]["sources"], ["cc", "claude"])
        self.assertEqual(by_cause["shared bug"]["routed_to"], "baseline_check")
        self.assertEqual(by_cause["claude-only bug"]["routed_to"], "independent_recheck")

    def test_undeclared_target_and_incomplete_findings_are_refused(self):
        payload = self.payload(
            [
                finding("github:github.com/acme/other#1", "x.ts", "c"),
                finding(SAAS, "", "c"),
            ]
        )
        _, result = run_json(REPORT, "reconcile", payload)
        codes = sorted(item["reason_code"] for item in result["refused"])
        self.assertEqual(codes, ["FINDING_INCOMPLETE", "UNDECLARED_TARGET"])

    def test_set_identity_must_match_the_targets(self):
        payload = self.payload([])
        payload["set_identity"] = set_identity(SAAS)
        code, result = run_json(REPORT, "reconcile", payload)
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "ERROR")

    def test_render_writes_a_schema_three_draft_with_local_identity(self):
        local = "local:/work/repo#main"
        payload = self.payload(
            [
                finding(
                    local,
                    "src/a.py",
                    "off by one",
                    action="auto-fix",
                    suggestion="Must Fix",
                )
            ],
            targets=[{"target_identity": local, "head": SHA_A, "base": SHA_B}],
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / REPORT), "render"],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        draft = proc.stdout
        self.assertIn("**Report projection schema**: 3", draft)
        self.assertIn(
            f"**Target versions**: {local}=head:{SHA_A}|base:{SHA_B}|state:current",
            draft,
        )
        self.assertIn("| F-01 | off by one | Must Fix | `auto-fix` |", draft)


class CleanupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))

    def test_cleanup_defaults_to_xdg_state_and_honours_keep(self):
        run_dir = self.tmp / "pr-review" / "runs" / "materials" / "run-c"
        (run_dir / "t").mkdir(parents=True)
        (run_dir / "t" / "review.diff").write_text("d")
        (run_dir / "t" / "spec-1-a.md").write_text("s")
        env = {**os.environ, "XDG_STATE_HOME": str(self.tmp)}
        _, result = run_json(
            REPORT, "cleanup", {"run_id": "run-c", "keep": ["review.diff"]}, env=env
        )
        self.assertEqual(result["reason_codes"], ["MATERIALS_PARTIALLY_RETAINED"])
        self.assertTrue((run_dir / "t" / "review.diff").exists())
        self.assertFalse((run_dir / "t" / "spec-1-a.md").exists())

    def test_unwritable_materials_are_a_json_status_not_a_traceback(self):
        run_dir = self.tmp / "state" / "materials" / "run-w"
        (run_dir / "t").mkdir(parents=True)
        (run_dir / "t" / "review.diff").write_text("d")
        (run_dir / "t").chmod(0o500)
        self.addCleanup((run_dir / "t").chmod, 0o700)
        code, result = run_json(
            REPORT,
            "cleanup",
            {"run_id": "run-w", "state_root": str(self.tmp / "state")},
        )
        self.assertEqual(code, 1)
        self.assertEqual(
            (result["status"], result["reason_codes"]),
            ("BLOCKED", ["STATE_NOT_WRITABLE"]),
        )
        self.assertTrue((run_dir / "t" / "review.diff").exists())

    def test_cleanup_refuses_a_symlinked_run_directory(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "precious").write_text("x")
        materials = self.tmp / "state" / "materials"
        materials.mkdir(parents=True)
        (materials / "run-s").symlink_to(outside)
        _, result = run_json(
            REPORT,
            "cleanup",
            {"run_id": "run-s", "state_root": str(self.tmp / "state")},
        )
        self.assertEqual(result["reason_codes"], ["CLEANUP_ROOT_OUT_OF_SCOPE"])
        self.assertTrue((outside / "precious").exists())


if __name__ == "__main__":
    unittest.main()
