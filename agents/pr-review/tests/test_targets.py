"""Fixtures for skills/pr-review/scripts/pr-review-targets.py and pr-review-profile.py, run by `mise run test`.

Real git repositories in a temp dir stand in for checkouts; origin refs are set with update-ref, so
no network is touched. Covers the PR, --merged range and local (<ref>...HEAD) kinds, the dispatch
gate, cancel, seat availability, the remove-worktree guard and the repos.yaml subset parser.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pr_review_fixtures import (
    SCRIPTS,
    commit,
    git,
    init_repo,
    load_script,
    run_json,
    write_stub,
)

TARGETS = "pr-review-targets.py"
REMOTE = "https://github.com/acme/saas.git"
SPEC = "SPEC BODY\n"


class TargetsBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.state_root = self.tmp / "state"
        self.profile = self.tmp / "repos.yaml"
        self.profile.write_text("")
        self.repo = init_repo(self.tmp / "saas", REMOTE)
        self.a = commit(self.repo, "a.txt", "a\n")
        git(self.repo, "checkout", "-q", "-b", "feat")
        self.c = commit(self.repo, "src/c.ts", "c\n")
        git(self.repo, "update-ref", "refs/remotes/origin/master", self.a)
        git(self.repo, "update-ref", "refs/remotes/origin/feat", self.c)
        git(
            self.repo,
            "symbolic-ref",
            "refs/remotes/origin/HEAD",
            "refs/remotes/origin/master",
        )

    def pr_payload(self, run_id="run-01", head=None, **extra):
        return {
            "run_id": run_id,
            "state_root": str(self.state_root),
            "profile_path": str(self.profile),
            "inputs": [
                {
                    "raw": "https://github.com/acme/saas/pull/11",
                    "named_in_conversation": True,
                }
            ],
            "repos": {"acme/saas": {"checkout": str(self.repo), "remote": REMOTE}},
            "platform": {
                "github.com/acme/saas#11": {
                    "status": "ok",
                    "destination_repo": "acme/saas",
                    "source_repo": "acme/saas",
                    "head": head or self.c,
                    "head_ref": "feat",
                    "base": self.a,
                    "base_ref": "master",
                    "changed_files": ["src/c.ts"],
                    "diff_lines": 1,
                    "specs": [{"path": "docs/design.md", "content": SPEC}],
                }
            },
            **extra,
        }

    def local_payload(self, ref="master", run_id="run-local", **extra):
        return {
            "run_id": run_id,
            "state_root": str(self.state_root),
            "profile_path": str(self.profile),
            "local": {"ref": ref, "repo": str(self.repo), **extra},
        }

    def prepare(self, payload, env=None):
        _, result = run_json(TARGETS, "prepare", payload, env=env)
        return result


class PullRequestKindTest(TargetsBase):
    def test_ready_pins_versions_paths_and_materials(self):
        result = self.prepare(self.pr_payload())
        self.assertEqual(result["status"], "READY", result["failures"])
        target = result["targets"][0]
        self.assertEqual((target["head"], target["base"]), (self.c, self.a))
        self.assertEqual(target["authored_diff_base"], self.a)
        self.assertEqual(
            target["review_root"], str(self.repo / ".worktrees" / "review-pr-11")
        )
        materials = Path(target["materials"]["root"])
        self.assertEqual(
            materials, self.state_root / "materials" / "run-01" / "review-pr-11"
        )
        self.assertEqual(
            Path(target["materials"]["specs"][0]["file"]).read_text(), SPEC
        )
        self.assertTrue(Path(result["preparation_path"]).is_file())
        self.assertTrue(result["set_identity"].startswith("sha256:"))
        self.assertEqual(
            result["dispatch"], {"allowed": False, "reason": "selection-required"}
        )

    def test_head_that_does_not_match_origin_ref_blocks_the_whole_set(self):
        result = self.prepare(self.pr_payload(head=self.a))
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(
            result["failures"][0]["reason_code"], "TARGET_VERSION_MISMATCH"
        )
        self.assertEqual(result["targets"], [])

    def advance_base(self, *parents):
        """Move origin/master one commit past self.a without touching the work tree."""
        tree = git(self.repo, "rev-parse", f"{self.a}^{{tree}}")
        args = [arg for parent in parents or (self.a,) for arg in ("-p", parent)]
        tip = git(self.repo, "commit-tree", tree, *args, "-m", "newer base")
        git(self.repo, "update-ref", "refs/remotes/origin/master", tip)
        return tip

    def base_of(self, payload):
        result = self.prepare(payload)
        self.assertEqual(result["status"], "READY", result["failures"])
        return result["targets"][0]["base"]

    def test_base_branch_that_moved_on_does_not_block(self):
        tip = self.advance_base()
        # GitHub reports the older base, GitLab the merge-base; the tip itself is fine too.
        for index, reported in enumerate((self.a, tip)):
            payload = self.pr_payload(run_id=f"run-{index}")
            payload["platform"]["github.com/acme/saas#11"]["base"] = reported
            self.assertEqual(self.base_of(payload), self.a)

    def test_base_commits_the_head_already_merged_stay_out_of_the_diff(self):
        tip = self.advance_base()
        git(self.repo, "merge", "-q", "--no-edit", tip)
        head = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "update-ref", "refs/remotes/origin/feat", head)
        self.advance_base(tip)
        self.assertEqual(self.base_of(self.pr_payload(head=head)), tip)

    def test_merged_pr_falls_back_to_the_platform_base(self):
        self.advance_base(self.a, self.c)
        self.assertEqual(self.base_of(self.pr_payload()), self.a)

    def test_stale_base_ref_and_empty_diff_are_refused(self):
        tip = self.advance_base()
        git(self.repo, "update-ref", "refs/remotes/origin/master", self.a)
        payload = self.pr_payload()
        payload["platform"]["github.com/acme/saas#11"]["base"] = tip
        self.assertEqual(
            self.prepare(payload)["failures"][0]["reason_code"],
            "TARGET_VERSION_MISMATCH",
        )
        git(self.repo, "update-ref", "refs/remotes/origin/feat", self.a)
        payload = self.pr_payload(run_id="run-empty", head=self.a)
        self.assertEqual(
            self.prepare(payload)["failures"][0]["reason_code"], "TARGET_DIFF_EMPTY"
        )

    def test_state_defaults_under_xdg_state_home(self):
        payload = self.pr_payload()
        del payload["state_root"]
        xdg = self.tmp / "xdg"
        result = self.prepare(payload, env={**os.environ, "XDG_STATE_HOME": str(xdg)})
        self.assertEqual(
            result["preparation_path"], str(xdg / "pr-review" / "runs" / "run-01.json")
        )

    def test_unwritable_state_root_is_a_json_status_not_a_traceback(self):
        locked = self.tmp / "locked-state"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        payload = self.pr_payload()
        del payload["state_root"]
        code, result = run_json(
            TARGETS,
            "prepare",
            payload,
            env={**os.environ, "XDG_STATE_HOME": str(locked)},
        )
        self.assertEqual(code, 1)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["reason_codes"], ["STATE_NOT_WRITABLE"])
        self.assertTrue(result["path"].startswith(str(locked)), result["path"])
        self.assertEqual(result["dispatch"]["allowed"], False)

    def test_unsafe_run_id_is_refused_before_any_write(self):
        result = self.prepare(self.pr_payload(run_id="../escape"))
        self.assertIn("INVALID_RUN_ID", result["reason_codes"])
        self.assertIsNone(result["preparation_path"])
        self.assertFalse(self.state_root.exists())


class LocalKindTest(TargetsBase):
    def test_ref_three_dot_head_pins_merge_base_head_and_changed_files(self):
        git(self.repo, "checkout", "-q", "master")
        commit(self.repo, "master-only.txt", "m\n")
        git(self.repo, "checkout", "-q", "feat")
        result = self.prepare(self.local_payload("master"))
        self.assertEqual(result["status"], "READY", result["failures"])
        target = result["targets"][0]
        self.assertEqual(target["kind"], "local")
        self.assertEqual(
            target["base"], self.a, "base is the merge-base, not the moved tip"
        )
        self.assertEqual(target["head"], self.c)
        self.assertEqual(target["changed_files"], ["src/c.ts"])
        self.assertEqual(target["review_root"], str(self.repo))
        self.assertEqual(target["head_ref"], "feat")
        self.assertFalse(target["worktree_dirty"])
        self.assertTrue(target["target_identity"].startswith("local:"))
        diff = Path(target["review_diff"]["file"]).read_text()
        self.assertIn("b/src/c.ts", diff)
        self.assertNotIn("master-only", diff)
        self.assertEqual(target["diff_lines"], 1)
        self.assertIn(target["target_identity"], result["material_manifest"]["targets"])

    def test_dirty_tree_is_reported_not_reviewed(self):
        (self.repo / "src" / "c.ts").write_text("changed\n")
        target = self.prepare(self.local_payload("master"))["targets"][0]
        self.assertTrue(target["worktree_dirty"])
        self.assertEqual(target["head"], self.c)

    def test_commit_sha_and_tag_fixed_points_resolve(self):
        git(self.repo, "tag", "v1", self.a)
        for ref in (self.a, "v1"):
            result = self.prepare(self.local_payload(ref, run_id=f"run-{ref[:6]}"))
            self.assertEqual(result["status"], "READY", result["failures"])
            self.assertEqual(result["targets"][0]["base"], self.a)

    def test_option_like_unresolved_and_empty_refs_are_refused(self):
        cases = {
            "-oops": "LOCAL_REF_INVALID",
            "nope": "LOCAL_REF_UNRESOLVED",
            "": "LOCAL_REF_INVALID",
        }
        for ref, code in cases.items():
            result = self.prepare(self.local_payload(ref, run_id="run-bad"))
            self.assertEqual(result["status"], "BLOCKED", ref)
            self.assertEqual(result["failures"][0]["reason_code"], code, ref)

    def test_head_as_fixed_point_has_no_net_diff_and_never_dispatches(self):
        result = self.prepare(self.local_payload("HEAD"))
        self.assertEqual(result["status"], "NO_NET_DIFF")
        self.assertEqual(result["dispatch"]["reason"], "no-net-diff")
        self.assertEqual(result["no_net_diff"][0]["kind"], "local")

    def test_local_cannot_be_mixed_with_pr_inputs(self):
        payload = self.local_payload()
        payload["inputs"] = [{"raw": "https://github.com/acme/saas/pull/11"}]
        result = self.prepare(payload)
        self.assertEqual(result["status"], "NEEDS_INPUT")
        self.assertIn("LOCAL_MIXED_INPUT", result["reason_codes"])

    def test_not_a_repository_is_refused(self):
        payload = self.local_payload()
        payload["local"]["repo"] = str(self.tmp)
        result = self.prepare(payload)
        self.assertEqual(result["failures"][0]["reason_code"], "LOCAL_REPO_MISSING")

    def test_capacity_gate_applies_to_local_targets(self):
        for index in range(16):
            commit(self.repo, f"src/f{index}.ts", f"{index}\n")
        result = self.prepare(self.local_payload())
        path = result["preparation_path"]
        selection = [{"seat": "code-reviewer", "angle": "context-aware primary"}]
        _, state = run_json(
            TARGETS, "finalize", {"preparation_path": path, "selection": selection}
        )
        self.assertTrue(state["capacity"]["adjudication_required"])
        identity = result["targets"][0]["target_identity"]
        self.assertEqual(state["capacity"]["unresolved"], [identity, "review_set"])
        _, gate = run_json(
            TARGETS,
            "authorize-dispatch",
            {"preparation_path": path, "confirmation": "go"},
        )
        self.assertEqual(gate, {"allowed": False, "reason": "awaiting-adjudication"})
        adjudication = {
            identity: "accept-incomplete",
            "review_set": "accept-incomplete",
        }
        run_json(
            TARGETS,
            "finalize",
            {"preparation_path": path, "adjudication": adjudication},
        )
        _, gate = run_json(
            TARGETS,
            "authorize-dispatch",
            {"preparation_path": path, "confirmation": "go"},
        )
        self.assertEqual(gate, {"allowed": True, "reason": "confirmed"})

    def test_cancel_keeps_the_checkout_out_of_step7_removal(self):
        result = self.prepare(self.local_payload())
        _, cancelled = run_json(
            TARGETS, "cancel", {"preparation_path": result["preparation_path"]}
        )
        self.assertTrue(cancelled["cancelled"])
        self.assertEqual(cancelled["left_to_step7"], [])
        self.assertFalse(Path(result["targets"][0]["materials"]["root"]).exists())
        self.assertTrue((self.repo / "src" / "c.ts").exists())


class MergedRangeKindTest(TargetsBase):
    def test_merged_pr_becomes_a_range_target_under_review_pr_root(self):
        git(self.repo, "checkout", "-q", "master")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge feat", "feat")
        merge = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "update-ref", "refs/remotes/origin/master", merge)
        payload = {
            "run_id": "run-merged",
            "state_root": str(self.state_root),
            "profile_path": str(self.profile),
            "reports_root": str(self.tmp / "reports"),
            "merged": True,
            "inputs": [{"raw": "https://github.com/acme/saas/pull/11"}],
            "repos": {"acme/saas": {"checkout": str(self.repo), "remote": REMOTE}},
            "platform": {
                "github.com/acme/saas#11": {
                    "status": "ok",
                    "destination_repo": "acme/saas",
                    "state": "MERGED",
                    "base_ref": "master",
                    "head": self.c,
                    "merge_commit": merge,
                    "author": "dev",
                }
            },
        }
        result = self.prepare(payload)
        self.assertEqual(result["status"], "READY", result["failures"])
        target = result["targets"][0]
        self.assertEqual(target["kind"], "range")
        self.assertEqual(target["start"]["source"], "earliest-merge-first-parent")
        self.assertEqual(target["start"]["sha"], self.a)
        self.assertEqual(target["end"]["sha"], merge)
        self.assertEqual(target["changed_files"], ["src/c.ts"])
        self.assertEqual(
            Path(target["review_root"]).relative_to(self.repo).parts[:2],
            (".worktrees", "review-pr-run-merged"),
        )
        self.assertTrue(Path(target["review_diff"]["file"]).is_file())


CALLER_ENV_VARS = (
    "PR_REVIEW_CALLER",
    "ANTIGRAVITY_AGENT",
    "ANTIGRAVITY_CONVERSATION_ID",
    "ANTIGRAVITY_LS_ADDRESS",
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_SSE_PORT",
    "CLAUDE_PLUGIN_ROOT",
    "CODEX_THREAD_ID",
    "CODEX_SANDBOX",
    "CODEX_CI",
    "CODEX_MANAGED_BY_NPM",
    "PI_CODING_AGENT_DIR",
    "PI_AGENT",
    "PLUGIN_ROOT",
    "PLUGIN_DATA",
)


class SeatsTest(TargetsBase):
    def seats_result(self, path, extra_env=None, **payload):
        env = {k: v for k, v in os.environ.items() if k not in CALLER_ENV_VARS}
        env.update(
            {
                "PATH": path,
                "CLAUDE_CONFIG_DIR": str(self.tmp / "no-claude"),
                **(extra_env or {}),
            }
        )
        _, result = run_json(TARGETS, "seats", payload, env=env)
        return result

    def seats(self, path, extra_env=None, **payload):
        result = self.seats_result(path, extra_env=extra_env, **payload)
        return {row["angle"]: row for row in result["seats"]}

    def test_seat_is_offered_only_when_its_cli_is_on_path(self):
        bin_dir = self.tmp / "bin"
        write_stub(bin_dir, "codex", "#!/bin/sh\nexit 0\n")
        write_stub(bin_dir, "claude", "#!/bin/sh\nexit 0\n")
        rows = self.seats(str(bin_dir))
        self.assertEqual(rows["Claude Opus"]["status"], "available")
        self.assertEqual(rows["Claude Sonnet"]["status"], "available")
        self.assertEqual(rows["Codex neutral"]["status"], "available")
        self.assertEqual(rows["Codex adversarial"]["status"], "available")
        self.assertEqual(rows["Gemini Pro"]["status"], "unavailable")
        self.assertEqual(rows["Gemini Flash"]["reason"], "agy not on PATH")

    def test_gitlab_mr_and_nested_subgroups_prepare_cleanly(self):
        gl_remote = "https://gitlab.moxa.com/moxa/platform/infra/api.git"
        git(self.repo, "remote", "set-url", "origin", gl_remote)
        git(self.repo, "update-ref", "refs/remotes/origin/main", self.a)
        git(self.repo, "update-ref", "refs/remotes/origin/feat", self.c)
        mr_url = "https://gitlab.moxa.com/moxa/platform/infra/api/-/merge_requests/77"
        _, result = run_json(
            TARGETS,
            "prepare",
            {
                "run_id": "run-gl",
                "state_root": str(self.tmp / "state"),
                "profile_path": str(self.tmp / "none.yaml"),
                "inputs": [{"raw": mr_url}],
                "current_repo": {"remote": gl_remote},
                "repos": {"moxa/platform/infra/api": {"checkout": str(self.repo)}},
                "platform": {
                    "gitlab.moxa.com/moxa/platform/infra/api#77": {
                        "status": "ok",
                        "destination_repo": "moxa/platform/infra/api",
                        "source_repo": "moxa/platform/infra/api",
                        "head": self.c,
                        "head_ref": "feat",
                        "base": self.a,
                        "base_ref": "main",
                        "changed_files": ["src/c.ts"],
                        "diff_lines": 5,
                    }
                },
            },
        )
        self.assertEqual(result["status"], "READY", result.get("failures"))
        target = result["targets"][0]
        self.assertEqual(
            target["target_identity"],
            "gitlab:gitlab.moxa.com/moxa/platform/infra/api#77",
        )
        profile = self.tmp / "repos.yaml"
        profile.write_text("moxa/platform/infra/api:\n  trunk: main\n")
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS / "pr-review-profile.py"),
                "--remote",
                gl_remote,
                "--profile",
                str(profile),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        prof = json.loads(proc.stdout)
        self.assertEqual(prof["trunk"], "main")

    def test_nothing_on_path_means_every_external_seat_is_unavailable(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        rows = self.seats(str(empty))
        self.assertTrue(all(row["status"] == "unavailable" for row in rows.values()))

    def test_caller_detection_marks_same_tool_seats_as_self(self):
        bin_dir = self.tmp / "bin"
        for cli in ("claude", "codex", "agy"):
            write_stub(bin_dir, cli, "#!/bin/sh\nexit 0\n")
        path = str(bin_dir)

        agy = self.seats_result(path, extra_env={"ANTIGRAVITY_AGENT": "1"})
        agy_rows = {row["angle"]: row for row in agy["seats"]}
        self.assertEqual(agy["caller"], "agy")
        self.assertEqual(agy_rows["Claude Opus"]["status"], "available")
        self.assertEqual(agy_rows["Codex neutral"]["status"], "available")
        self.assertEqual(agy_rows["Gemini Pro"]["status"], "self")
        self.assertTrue(agy_rows["Gemini Flash"]["same_as_caller"])

        cc = self.seats_result(path, extra_env={"CLAUDECODE": "1"})
        cc_rows = {row["angle"]: row for row in cc["seats"]}
        self.assertEqual(cc["caller"], "claude")
        self.assertEqual(cc_rows["Claude Opus"]["status"], "self")
        self.assertEqual(cc_rows["Claude Sonnet"]["status"], "self")
        self.assertEqual(cc_rows["Codex neutral"]["status"], "available")
        self.assertEqual(cc_rows["Gemini Pro"]["status"], "available")

        codex = self.seats_result(path, extra_env={"CODEX_THREAD_ID": "t-1"})
        codex_rows = {row["angle"]: row for row in codex["seats"]}
        self.assertEqual(codex["caller"], "codex")
        self.assertEqual(codex_rows["Claude Opus"]["status"], "available")
        self.assertEqual(codex_rows["Codex neutral"]["status"], "self")
        self.assertEqual(codex_rows["Gemini Pro"]["status"], "available")

        override = self.seats_result(
            path, extra_env={"CLAUDECODE": "1"}, include_self=True
        )
        override_rows = {row["angle"]: row for row in override["seats"]}
        self.assertEqual(override_rows["Claude Opus"]["status"], "available")
        self.assertTrue(override_rows["Claude Opus"]["same_as_caller"])

        payload_caller = self.seats_result(path, caller="pi")
        self.assertEqual(
            (payload_caller["caller"], payload_caller["detected_by"]), ("pi", "payload")
        )
        env_caller = self.seats_result(path, extra_env={"PR_REVIEW_CALLER": "agy"})
        self.assertEqual(env_caller["caller"], "agy")


class RemoveWorktreeTest(TargetsBase):
    def remove(self, review_root, **extra):
        return run_json(
            TARGETS,
            "remove-worktree",
            {"repo": str(self.repo), "review_root": str(review_root), **extra},
        )

    def recorded_state(self, *roots):
        """A preparation state that records `roots` as this run's PR review roots."""
        path = self.tmp / "recorded-state.json"
        targets = [{"kind": "pr", "review_root": str(root)} for root in roots]
        path.write_text(json.dumps({"run_id": "recorded-state", "targets": targets}))
        return str(path)

    def add_worktree(self, relative):
        path = self.repo / relative
        git(self.repo, "worktree", "add", "-q", "--detach", str(path), self.c)
        return path

    def test_removes_a_registered_review_worktree_and_its_empty_run_dir(self):
        root = self.add_worktree(".worktrees/review-pr-run-01/github-acme-saas-11")
        code, result = self.remove(root, preparation_path=self.recorded_state(root))
        self.assertEqual((code, result["status"]), (0, "OK"), result)
        self.assertFalse(root.exists())
        self.assertFalse(root.parent.exists())

    def test_refuses_paths_outside_the_review_pr_pattern(self):
        other = self.add_worktree(".worktrees/scratch")
        paths = (
            other,
            self.repo,
            self.repo / "src",
            self.repo / ".worktrees/review-pr-1/../x",
        )
        state = self.recorded_state(*paths)
        for path in paths:
            code, result = self.remove(path, preparation_path=state)
            self.assertEqual(code, 1, path)
            self.assertEqual(result["removed"], False)
        self.assertTrue(other.exists())

    def test_refuses_a_plain_directory_that_is_not_a_worktree(self):
        plain = self.repo / ".worktrees" / "review-pr-12"
        plain.mkdir(parents=True)
        (plain / "keep.txt").write_text("x")
        _, result = self.remove(plain, preparation_path=self.recorded_state(plain))
        self.assertEqual(result["reason_codes"], ["REMOVE_NOT_A_WORKTREE"])
        self.assertTrue((plain / "keep.txt").exists())

    def test_refuses_a_symlinked_component(self):
        real = self.add_worktree(".worktrees/review-pr-13")
        link = self.repo / ".worktrees" / "review-pr-14"
        link.symlink_to(real)
        _, result = self.remove(link, preparation_path=self.recorded_state(link))
        self.assertEqual(result["reason_codes"], ["REMOVE_SYMLINK"])
        self.assertTrue(real.exists())

    def test_refuses_without_a_preparation_path(self):
        root = self.add_worktree(".worktrees/review-pr-15")
        code, result = self.remove(root)
        self.assertEqual(code, 1)
        self.assertEqual(result["reason_codes"], ["REMOVE_INPUT_MISSING"])
        self.assertTrue(root.exists())

    def test_refuses_a_worktree_with_a_branch_checked_out(self):
        prepared = self.prepare(self.pr_payload())
        root = self.repo / ".worktrees" / "review-pr-11"
        git(self.repo, "worktree", "add", "-q", "-b", "wip", str(root), self.c)
        (root / "unsaved.txt").write_text("work in progress\n")
        _, result = self.remove(root, preparation_path=prepared["preparation_path"])
        self.assertEqual(result["reason_codes"], ["REMOVE_NOT_DETACHED"])
        self.assertTrue((root / "unsaved.txt").exists())

    def test_local_target_inside_a_kept_review_worktree_is_never_removed(self):
        kept = self.add_worktree(".worktrees/review-pr-kept")
        (kept / "unsaved.txt").write_text("work in progress\n")
        payload = self.local_payload("master")
        payload["local"]["repo"] = str(kept)
        prepared = self.prepare(payload)
        self.assertEqual(prepared["status"], "READY", prepared["failures"])
        self.assertEqual(prepared["targets"][0]["review_root"], str(kept))
        _, result = self.remove(kept, preparation_path=prepared["preparation_path"])
        self.assertEqual(result["reason_codes"], ["REMOVE_NOT_RECORDED"])
        self.assertTrue((kept / "unsaved.txt").exists())

    def test_cancelled_pr_run_still_removes_its_worktree_in_step7(self):
        prepared = self.prepare(self.pr_payload())
        path = prepared["preparation_path"]
        root = self.add_worktree(".worktrees/review-pr-11")
        _, cancelled = run_json(TARGETS, "cancel", {"preparation_path": path})
        self.assertTrue(cancelled["cancelled"])
        self.assertEqual(cancelled["left_to_step7"], [str(root)])
        code, result = self.remove(root, preparation_path=path)
        self.assertEqual((code, result["status"]), (0, "OK"), result)
        self.assertFalse(root.exists())

    def kept_review_root(self):
        """A second review of PR 11 whose review_root is a worktree the user kept from the first."""
        prepared = self.prepare(self.pr_payload())
        root = Path(prepared["targets"][0]["review_root"])
        git(self.repo, "worktree", "add", "-q", "--detach", str(root), self.c)
        return root, prepared["preparation_path"]

    def assert_refused_dirty(self, root, path, expected):
        code, result = self.remove(root, preparation_path=path)
        self.assertEqual((code, result["status"]), (1, "REFUSED"), result)
        self.assertEqual(result["reason_codes"], ["REMOVE_DIRTY"])
        self.assertFalse(result["removed"])
        self.assertTrue(root.exists())
        for item in expected:
            self.assertIn(item, result["dirty_paths"])
        return result

    def test_refuses_a_kept_worktree_with_an_uncommitted_tracked_edit(self):
        root, path = self.kept_review_root()
        (root / "src/c.ts").write_text("user edit\n")
        self.assert_refused_dirty(root, path, ["src/c.ts"])
        self.assertEqual((root / "src/c.ts").read_text(), "user edit\n")

    def test_refuses_a_kept_worktree_with_an_untracked_file(self):
        root, path = self.kept_review_root()
        (root / "notes").mkdir()
        (root / "notes/todo.md").write_text("draft\n")
        self.assert_refused_dirty(root, path, ["notes/todo.md"])
        self.assertTrue((root / "notes/todo.md").exists())

    def test_refuses_a_kept_worktree_whose_head_no_ref_reaches(self):
        root, path = self.kept_review_root()
        mine = commit(root, "src/c.ts", "committed in the kept worktree\n")
        result = self.assert_refused_dirty(root, path, [])
        self.assertEqual(result["dirty_paths"], [])
        self.assertEqual(result["unreachable_head"], mine)
        self.assertEqual(git(root, "rev-parse", "HEAD"), mine)

    def test_keeps_a_clean_worktree_whose_reviewed_head_was_force_pushed_away(self):
        # steps/cleanup.md: after a force-push (or a squash-merge with the branch deleted) the
        # reviewed head is in no ref, so a clean worktree answers REMOVE_DIRTY on purpose.
        root, path = self.kept_review_root()
        git(self.repo, "checkout", "-q", "--detach", self.a)
        git(self.repo, "update-ref", "refs/heads/feat", self.a)
        git(self.repo, "update-ref", "refs/remotes/origin/feat", self.a)
        result = self.assert_refused_dirty(root, path, [])
        self.assertEqual(result["dirty_paths"], [])
        self.assertEqual(result["unreachable_head"], self.c)
        # The removal the doc gives the user: a plain remove works on a clean worktree.
        self.assertEqual(git(root, "status", "--short"), "")
        git(self.repo, "worktree", "remove", str(root))
        self.assertFalse(root.exists())

    def test_removes_a_clean_detached_worktree_at_the_pr_head(self):
        root, path = self.kept_review_root()
        code, result = self.remove(root, preparation_path=path)
        self.assertEqual((code, result["status"]), (0, "OK"), result)
        self.assertFalse(root.exists())

    def test_refuses_a_worktree_this_run_did_not_record(self):
        prepared = self.prepare(self.pr_payload())
        stray = self.add_worktree(".worktrees/review-pr-99")
        _, result = self.remove(stray, preparation_path=prepared["preparation_path"])
        self.assertEqual(result["reason_codes"], ["REMOVE_NOT_RECORDED"])
        recorded = self.add_worktree(".worktrees/review-pr-11")
        _, result = self.remove(recorded, preparation_path=prepared["preparation_path"])
        self.assertEqual(result["status"], "OK", result)


class ProfileTest(TargetsBase):
    def test_yaml_subset_reads_block_and_flow_lists_quotes_and_comments(self):
        profile = load_script("pr-review-profile.py")
        text = (
            "# repos\n"
            "acme/saas:\n"
            "  trunk: develop  # trunk branch\n"
            "  spec_globs: [docs/*.md, 'openspec/**']\n"
            "  conventions_docs:\n"
            '    - "CONTRIBUTING.md"\n'
            "    - docs/style.md\n"
            '"acme/other":\n'
            "  trunk: main\n"
        )
        self.assertEqual(
            profile.parse_yaml_subset(text),
            {
                "acme/saas": {
                    "trunk": "develop",
                    "spec_globs": ["docs/*.md", "openspec/**"],
                    "conventions_docs": ["CONTRIBUTING.md", "docs/style.md"],
                },
                "acme/other": {"trunk": "main"},
            },
        )

    def test_yaml_subset_refuses_what_it_cannot_read(self):
        profile = load_script("pr-review-profile.py")
        for text in ("a:\n  - x: 1\n", "a: {b: 1}\n", "a:\n\tb: 1\n", "a: 1\na: 2\n"):
            with self.assertRaises(ValueError, msg=text):
                profile.parse_yaml_subset(text)

    def test_profile_trunk_drives_the_authored_diff_base(self):
        self.profile.write_text(
            "acme/saas:\n  trunk: master\n  conventions_docs: [AGENTS.md]\n"
        )
        target = self.prepare(self.pr_payload())["targets"][0]
        self.assertEqual(target["trunk_source"], f"profile {self.profile}")
        self.assertEqual(target["rules"]["conventions_docs"], ["AGENTS.md"])

    def test_cli_defaults_to_xdg_config_home(self):
        config = self.tmp / "config"
        (config / "pr-review").mkdir(parents=True)
        (config / "pr-review" / "repos.yaml").write_text(
            "acme/saas:\n  trunk: develop\n"
        )
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS / "pr-review-profile.py"),
                "--remote",
                REMOTE,
            ],
            capture_output=True,
            text=True,
            env={**os.environ, "XDG_CONFIG_HOME": str(config)},
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["trunk"], "develop")


if __name__ == "__main__":
    unittest.main()
