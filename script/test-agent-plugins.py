#!/usr/bin/env python3
"""Validate all Agent Plugins in dotfiles (agent-plugins.org + native Antigravity hooks)."""

from __future__ import annotations

import json
import py_compile
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS_DIR = ROOT / "agents"
AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
ALLOWED_AGENT_MODELS = {"inherit"}
ALLOWED_AGY_AGENT_TOOLS = {"read_file", "run_command", "write_file", "edit_file", "search_web"}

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


def discover_plugins() -> dict[str, Path]:
    if (ROOT / ".claude-plugin").exists():
        fail(".claude-plugin: Claude plugin marketplace directory is not supported; use agents/<name>/plugin.json")
    discovered: dict[str, Path] = {}
    for child in sorted(AGENTS_DIR.iterdir()):
        if child.is_dir() and not child.name.startswith("."):
            discovered[child.name] = child
    if not discovered:
        fail("agents/: no plugin directories found")
    return discovered


def check_plugin(name: str, plugin_dir: Path) -> None:
    rel = plugin_dir.relative_to(ROOT)
    if (plugin_dir / ".claude-plugin").exists():
        fail(f"{rel}/.claude-plugin: Claude plugin manifest is not supported; use {rel}/plugin.json only")
    if (plugin_dir / "hooks" / "hooks.json").exists():
        fail(f"{rel}/hooks/hooks.json: Claude hook config is not supported; use root {rel}/hooks.json")

    root_manifest = load_json(plugin_dir / "plugin.json")
    if root_manifest is None:
        return

    if root_manifest.get("$schema") != AGENT_PLUGINS_SCHEMA:
        fail(f"{rel}/plugin.json: `$schema` must be `{AGENT_PLUGINS_SCHEMA}`")
    for field in ("name", "version", "description"):
        if not root_manifest.get(field):
            fail(f"{rel}/plugin.json: missing `{field}`")
    if root_manifest.get("name") != name:
        fail(f"{rel}/plugin.json: manifest `name` ({root_manifest.get('name')!r}) != directory `{name}`")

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
            if "tools" in fm:
                if not isinstance(fm["tools"], list):
                    fail(f"{agent_md.relative_to(ROOT)}: `tools` must be a YAML list (got {fm['tools']!r})")
                else:
                    bad = [t for t in fm["tools"] if t not in ALLOWED_AGY_AGENT_TOOLS]
                    if bad:
                        fail(f"{agent_md.relative_to(ROOT)}: non-agy tool name(s) {bad!r}; allowed: {sorted(ALLOWED_AGY_AGENT_TOOLS)}")
            if "model" in fm and fm["model"] not in ALLOWED_AGENT_MODELS:
                fail(f"{agent_md.relative_to(ROOT)}: `model` ({fm['model']!r}) must be one of {sorted(ALLOWED_AGENT_MODELS)}")
            if fm.get("subagent") != "true" or fm.get("mainAgent") != "false":
                fail(f"{agent_md.relative_to(ROOT)}: must set `subagent: true` and `mainAgent: false` for agy")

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


def main() -> int:
    discovered = discover_plugins()
    for name, plugin_dir in discovered.items():
        check_plugin(name, plugin_dir)

    if errors:
        print(f"FAILED: {len(errors)} error(s) found:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"OK: validated {len(discovered)} Agent Plugin(s) ({', '.join(sorted(discovered))}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
