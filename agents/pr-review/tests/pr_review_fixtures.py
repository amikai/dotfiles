"""Shared fixtures for the tests/test_*.py suites (skills/pr-review/scripts).

Git runs with an empty global config so the user's signing and hooks never apply, and every
Python child gets -B so nothing writes __pycache__ into the skill directory.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[1]  # the plugin root (plugins/pr-review)
SCRIPTS = REPO / "skills" / "pr-review" / "scripts"

os.environ.update(
    {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
)


def load_script(name):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(
        name.replace("-", "_").removesuffix(".py"), path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(root, *args):
    proc = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} in {root} failed: {proc.stderr}")
    return proc.stdout.strip()


def run_json(script, mode, payload, env=None):
    proc = subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / script), mode],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if not proc.stdout.strip():
        raise AssertionError(f"{script} {mode} printed nothing; stderr={proc.stderr}")
    return proc.returncode, json.loads(proc.stdout)


def init_repo(root, remote=None):
    root.mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "symbolic-ref", "HEAD", "refs/heads/master")
    if remote:
        git(root, "remote", "add", "origin", remote)
    return root


def commit(root, name, content, message=None):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    git(root, "add", name)
    git(root, "commit", "-qm", message or name)
    return git(root, "rev-parse", "HEAD")


def write_stub(directory, name, body):
    directory.mkdir(parents=True, exist_ok=True)
    stub = directory / name
    stub.write_text(body)
    stub.chmod(0o755)
    return stub


def path_with(directory):
    return f"{directory}{os.pathsep}{os.environ.get('PATH', '')}"
