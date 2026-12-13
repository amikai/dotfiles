#!/usr/bin/env python3
"""Validate all dual-compatible agent plugins in dotfiles (agent-plugins.org + Claude Code + Antigravity)."""

from __future__ import annotations

import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS_DIR = ROOT / "agents"
MARKETPLACE_PATH = ROOT / ".claude-plugin" / "marketplace.json"
AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
ALLOWED_AGENT_MODELS = {"inherit"}

errors: list[str] = []


def fail(msg: str) -> None:
    errors.append(msg)


def parse_frontmatter(path: Path) -> dict[str, object] | None:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        fail(f"{path.relative_to(ROOT)}: missing YAML frontmatter")
        return None
    parts = text.split("\n---\n", 1)
    if len(parts) != 2:
        fail(f"{path.relative_to(ROOT)}: unterminated YAML frontmatter")
        return None
    raw = parts[0][4:]
    data: dict[str, object] = {}
    current_list_key: str | None = None
    for lineno, line in enumerate(raw.splitlines(), start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s+-\s+", line):
            if current_list_key is None:
                fail(f"{path.relative_to(ROOT)}:{lineno}: unexpected list item in frontmatter")
                continue
            item = re.sub(r"^\s+-\s+", "", line).strip().strip('"').strip("'")
            assert isinstance(data[current_list_key], list)
            data[current_list_key].append(item)
            continue
        match = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not match:
            continue
        key, val = match.group(1), match.group(2).strip()
        if val == "":
            data[key] = []
            current_list_key = key
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            if not inner:
                data[key] = []
            else:
                data[key] = [x.strip().strip('"').strip("'") for x in inner.split(",")]
            current_list_key = None
        else:
            data[key] = val.strip('"').strip("'")
            current_list_key = None
    return data


def load_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"{path.relative_to(ROOT)}: invalid JSON ({exc})")
        return None
    if not isinstance(data, dict):
        fail(f"{path.relative_to(ROOT)}: root must be a JSON object")
        return None
    return data


def check_marketplace() -> dict[str, Path]:
    mp = load_json(MARKETPLACE_PATH)
    registered: dict[str, Path] = {}
    if mp is None:
        return registered
    for key in ("name", "owner", "plugins"):
        if key not in mp:
            fail(f".claude-plugin/marketplace.json: missing required key `{key}`")
    plugins = mp.get("plugins")
    if not isinstance(plugins, list) or not plugins:
        fail(".claude-plugin/marketplace.json: `plugins` must be a non-empty list")
        return registered
    for idx, entry in enumerate(plugins):
        if not isinstance(entry, dict):
            fail(f".claude-plugin/marketplace.json: plugins[{idx}] must be an object")
            continue
        name = entry.get("name")
        source = entry.get("source")
        if not isinstance(name, str) or not name:
            fail(f".claude-plugin/marketplace.json: plugins[{idx}] missing `name`")
            continue
        if not isinstance(source, str) or not source:
            fail(f".claude-plugin/marketplace.json: plugins[{idx}] missing `source`")
            continue
        target = (ROOT / source).resolve()
        if not target.is_dir():
            fail(f".claude-plugin/marketplace.json: source `{source}` does not exist")
            continue
        registered[name] = target

    # Ensure every directory under agents/ is registered
    for child in sorted(AGENTS_DIR.iterdir()):
        if child.is_dir() and not child.name.startswith("."):
            if child.resolve() not in registered.values():
                fail(f"agents/{child.name}: not registered in .claude-plugin/marketplace.json")
    return registered


def check_plugin(name: str, plugin_dir: Path) -> None:
    rel = plugin_dir.relative_to(ROOT)
    root_manifest = load_json(plugin_dir / "plugin.json")
    claude_manifest = load_json(plugin_dir / ".claude-plugin" / "plugin.json")
    if root_manifest is None or claude_manifest is None:
        return

    if root_manifest.get("$schema") != AGENT_PLUGINS_SCHEMA:
        fail(f"{rel}/plugin.json: `$schema` must be `{AGENT_PLUGINS_SCHEMA}`")
    for field in ("name", "version", "description"):
        if not root_manifest.get(field):
            fail(f"{rel}/plugin.json: missing `{field}`")
        if not claude_manifest.get(field):
            fail(f"{rel}/.claude-plugin/plugin.json: missing `{field}`")
    if root_manifest.get("name") != claude_manifest.get("name") or root_manifest.get("name") != name:
        fail(f"{rel}: manifest `name` mismatch across marketplace/plugin.json/.claude-plugin/plugin.json")
    if root_manifest.get("version") != claude_manifest.get("version"):
        fail(f"{rel}: manifest `version` mismatch between plugin.json and .claude-plugin/plugin.json")

    # Skills
    skills_dir = plugin_dir / "skills"
    if skills_dir.is_dir():
        for skill_subdir in sorted(skills_dir.iterdir()):
            if not skill_subdir.is_dir():
                continue
            skill_md = skill_subdir / "SKILL.md"
            if not skill_md.is_file():
                fail(f"{skill_subdir.relative_to(ROOT)}: missing SKILL.md")
                continue
            fm = parse_frontmatter(skill_md)
            if fm is None:
                continue
            if fm.get("name") != skill_subdir.name:
                fail(f"{skill_md.relative_to(ROOT)}: frontmatter `name` ({fm.get('name')!r}) != directory `{skill_subdir.name}`")
            if not fm.get("description"):
                fail(f"{skill_md.relative_to(ROOT)}: missing `description`")

    # Subagents
    agents_subdir = plugin_dir / "agents"
    if agents_subdir.is_dir():
        for agent_md in sorted(agents_subdir.glob("*.md")):
            fm = parse_frontmatter(agent_md)
            if fm is None:
                continue
            if not fm.get("name") or not fm.get("description"):
                fail(f"{agent_md.relative_to(ROOT)}: missing `name` or `description`")
            if "tools" in fm and not isinstance(fm["tools"], list):
                fail(f"{agent_md.relative_to(ROOT)}: `tools` must be a YAML list for agy compatibility (got {fm['tools']!r})")
            if "model" in fm and fm["model"] not in ALLOWED_AGENT_MODELS:
                fail(f"{agent_md.relative_to(ROOT)}: `model` ({fm['model']!r}) must be one of {sorted(ALLOWED_AGENT_MODELS)} for dual compatibility")

    # Claude hooks/hooks.json
    claude_hooks_path = plugin_dir / "hooks" / "hooks.json"
    if claude_hooks_path.is_file():
        ch = load_json(claude_hooks_path)
        if ch is not None:
            raw_text = claude_hooks_path.read_text(encoding="utf-8")
            if re.search(r'(?<!")\$\{CLAUDE_PLUGIN_ROOT\}', raw_text):
                fail(f"{claude_hooks_path.relative_to(ROOT)}: unquoted ${{CLAUDE_PLUGIN_ROOT}} in hook command")
            for group in (ch.get("hooks") or {}).get("PreToolUse", []):
                for h in group.get("hooks", []):
                    cmd = h.get("command", "")
                    m = re.search(r"\$\{CLAUDE_PLUGIN_ROOT\}/([^\s\"']+)", cmd)
                    if m:
                        script_path = plugin_dir / m.group(1)
                        if not script_path.is_file():
                            fail(f"{claude_hooks_path.relative_to(ROOT)}: missing hook script `{m.group(1)}`")

    # Antigravity hooks.json
    agy_hooks_path = plugin_dir / "hooks.json"
    if agy_hooks_path.is_file():
        ah = load_json(agy_hooks_path)
        if ah is not None:
            for hook_name, spec in ah.items():
                if not isinstance(spec, dict):
                    fail(f"{agy_hooks_path.relative_to(ROOT)}: hook `{hook_name}` must be an object")
                    continue
                for group in spec.get("PreToolUse", []):
                    for h in group.get("hooks", []):
                        cmd = h.get("command", "")
                        m = re.search(r"\./([^\s\"']+)", cmd)
                        if m:
                            script_path = plugin_dir / m.group(1)
                            if not script_path.is_file():
                                fail(f"{agy_hooks_path.relative_to(ROOT)}: missing hook script `{m.group(1)}`")

    # Syntax-check all Python files in plugin without leaving __pycache__ in repo
    with tempfile.TemporaryDirectory() as pyc_tmp:
        for py_file in sorted(plugin_dir.rglob("*.py")):
            try:
                cfile = Path(pyc_tmp) / f"{py_file.stem}.pyc"
                py_compile.compile(str(py_file), cfile=str(cfile), doraise=True)
            except py_compile.PyCompileError as exc:
                fail(f"{py_file.relative_to(ROOT)}: Python syntax error ({exc})")


def run_hook(script: Path, payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        fail(f"{script.relative_to(ROOT)}: exited {proc.returncode} (stderr={proc.stderr.strip()!r})")
        return {}
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        fail(f"{script.relative_to(ROOT)}: invalid JSON stdout {proc.stdout!r} ({exc})")
        return {}


def check_pr_review_hooks() -> None:
    c4_hook = AGENTS_DIR / "pr-review" / "hooks" / "pr-review-c4-dispatch-gate.py"
    write_hook = AGENTS_DIR / "pr-review" / "hooks" / "pr-review-report-write-gate.py"
    if not c4_hook.is_file() or not write_hook.is_file():
        return

    # 1. C4 gate: Claude deny without permit
    out = run_hook(c4_hook, {
        "session_id": "ci-test-sid",
        "tool_name": "Agent",
        "tool_input": {"subagent_type": "spec-compliance-reviewer", "prompt": "x"},
    })
    if out.get("hookSpecificOutput", {}).get("permissionDecision") != "deny":
        fail(f"c4-gate Claude deny failed: {out}")

    # 2. C4 gate: agy deny without permit (namespaced)
    out = run_hook(c4_hook, {
        "hookEventName": "PreToolUse",
        "conversationId": "ci-test-sid",
        "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "pr-review:spec-compliance-reviewer", "Prompt": "x"}},
    })
    if out.get("decision") != "deny":
        fail(f"c4-gate agy deny failed: {out}")

    # 3. C4 gate: agy allow non-C4 agent
    out = run_hook(c4_hook, {
        "hookEventName": "PreToolUse",
        "conversationId": "ci-test-sid",
        "toolCall": {"name": "invoke_subagent", "args": {"TypeName": "code-reviewer", "Prompt": "x"}},
    })
    if out.get("decision") != "allow":
        fail(f"c4-gate agy allow non-C4 failed: {out}")

    reports_root = Path(os.environ.get("PR_REVIEW_REPORT_ROOT", str(Path.home() / ".local" / "share" / "pr-review" / "reports")))

    # 4. Report write gate: Claude deny final report
    out = run_hook(write_hook, {
        "session_id": "ci-test-sid",
        "tool_name": "Write",
        "tool_input": {"file_path": str(reports_root / "demo" / "pr-42-review.md")},
    })
    if out.get("hookSpecificOutput", {}).get("permissionDecision") != "deny":
        fail(f"write-gate Claude deny final failed: {out}")

    # 5. Report write gate: agy deny final report
    out = run_hook(write_hook, {
        "hookEventName": "PreToolUse",
        "conversationId": "ci-test-sid",
        "toolCall": {"name": "write_file", "args": {"Path": str(reports_root / "demo" / "pr-42-review.md")}},
    })
    if out.get("decision") != "deny":
        fail(f"write-gate agy deny final failed: {out}")

    # 6. Report write gate: agy allow canonical draft
    out = run_hook(write_hook, {
        "hookEventName": "PreToolUse",
        "conversationId": "ci-test-sid",
        "toolCall": {"name": "write_file", "args": {"Path": str(reports_root / "demo" / "pr-42-review.audit.draft.md")}},
    })
    if out.get("decision") != "allow":
        fail(f"write-gate agy allow draft failed: {out}")


def check_pr_review_tests() -> None:
    tests_dir = AGENTS_DIR / "pr-review" / "tests"
    py_test = tests_dir / "test_pr_review_unit.py"
    mjs_test = tests_dir / "test_pr_review_codex_set.mjs"

    if py_test.is_file():
        has_deps = all(
            __import__("importlib.util").util.find_spec(pkg) is not None
            for pkg in ("yaml", "jsonschema", "markdown_it")
        )
        if has_deps:
            cmd = [sys.executable, "-B", str(py_test)]
        elif shutil.which("uv"):
            cmd = ["uv", "run", str(py_test)]
        else:
            fail(f"{py_test.relative_to(ROOT)}: missing pyyaml/jsonschema/markdown-it-py and `uv` not found")
            cmd = []
        if cmd:
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                fail(f"{py_test.relative_to(ROOT)} failed:\n{proc.stderr or proc.stdout}")

    if mjs_test.is_file():
        node_bin = shutil.which("node")
        if not node_bin:
            fail(f"{mjs_test.relative_to(ROOT)}: `node` not found on PATH")
        else:
            for mjs_file in sorted((AGENTS_DIR / "pr-review").rglob("*.mjs")):
                if "node_modules" in mjs_file.parts:
                    continue
                chk = subprocess.run([node_bin, "--check", str(mjs_file)], capture_output=True, text=True, check=False)
                if chk.returncode != 0:
                    fail(f"{mjs_file.relative_to(ROOT)}: JS syntax error ({chk.stderr.strip()})")
            proc = subprocess.run([node_bin, "--test", str(mjs_test)], cwd=ROOT, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                fail(f"{mjs_test.relative_to(ROOT)} failed:\n{proc.stderr or proc.stdout}")


def main() -> int:
    registered = check_marketplace()
    for name, plugin_dir in registered.items():
        check_plugin(name, plugin_dir)
    check_pr_review_hooks()
    check_pr_review_tests()

    if errors:
        print(f"FAILED: {len(errors)} error(s) found:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"OK: validated {len(registered)} plugin(s) ({', '.join(sorted(registered))}) and dual-runtime hooks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
