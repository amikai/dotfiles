#!/usr/bin/env python3
# Adapted from GGGODLIN/gggodlin-cc-harness scripts/pr-review-profile.py (MIT).
"""Resolve the /pr-review repo profile for a git remote.

The profile file maps `owner/repo` to `trunk`, `spec_globs` and `conventions_docs`.
PyYAML is used when importable; otherwise a small parser reads the block/flow subset
that file needs (mappings, scalar lists, quoted or plain scalars, comments).
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

SCHEME_REMOTE = re.compile(r"^([a-z][a-z0-9+.-]*)://([^/]+)/(.+)$", re.IGNORECASE)
SCP_REMOTE = re.compile(r"^[^/@:]+@[^/:]+:(.+)$")
LIST_FIELDS = ("spec_globs", "conventions_docs")


class ProfileError(ValueError):
    """repos.yaml is unreadable or does not match the profile schema."""


def default_profile_path():
    config = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return str(Path(config) / "pr-review" / "repos.yaml")


def default():
    return {
        "trunk": None,
        "spec_globs": [],
        "conventions_docs": [],
        "source": "default",
    }


def remote_path(remote):
    if not isinstance(remote, str):
        return None
    raw = remote.strip()
    scheme_match = SCHEME_REMOTE.match(raw)
    if scheme_match:
        scheme, _host, path = scheme_match.groups()
        if scheme.lower() == "file":
            return None
        return re.split(r"[?#]", path, maxsplit=1)[0]
    scp_match = SCP_REMOTE.match(raw)
    if scp_match:
        return re.split(r"[?#]", scp_match.group(1), maxsplit=1)[0]
    return None


def remote_to_keys(remote):
    path = remote_path(remote)
    if path is None:
        return []
    segments = [s for s in path.strip("/").split("/") if s]
    if len(segments) < 2 or any(part in (".", "..") for part in segments):
        return []
    repo = re.sub(r"\.git$", "", segments[-1])
    if not repo:
        return []
    full = "/".join((*segments[:-1], repo))
    short = f"{segments[-2]}/{repo}"
    return [full] if full == short else [full, short]


def remote_to_key(remote):
    keys = remote_to_keys(remote)
    return keys[-1] if keys else None


def as_list(field, value):
    if value is None:
        return []
    if isinstance(value, str):
        if not value.strip():
            raise ProfileError(f"{field} must be a non-empty string")
        return [value]
    if isinstance(value, (list, tuple)):
        items = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ProfileError(
                    f"{field} items must be non-empty strings, got {type(item).__name__}"
                )
            items.append(item)
        return items
    raise ProfileError(
        f"{field} must be a string or a list, got {type(value).__name__}"
    )


# --- minimal YAML subset (used only when PyYAML is missing) -------------------------------


def _strip_comment(text):
    quote = None
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
            elif char == "\\" and quote == '"':
                continue
        elif char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or text[index - 1] in " \t"):
            return text[:index].rstrip()
    return text.rstrip()


def _scalar(text):
    text = text.strip()
    if not text or text in ("~", "null", "Null", "NULL"):
        return None
    if text[0] == '"':
        if len(text) < 2 or text[-1] != '"':
            raise ProfileError(f"unterminated string: {text}")
        return json.loads(text)
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'":
            raise ProfileError(f"unterminated string: {text}")
        return text[1:-1].replace("''", "'")
    if text in ("true", "True", "TRUE"):
        return True
    if text in ("false", "False", "FALSE"):
        return False
    if re.fullmatch(r"[-+]?\d+", text):
        return int(text)
    if text[0] in "[{&*!|>%@`":
        raise ProfileError(f"unsupported YAML value: {text} (install PyYAML)")
    return text


def _split_flow(body):
    items, current, quote = [], [], None
    for char in body:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
            current.append(char)
        elif char == ",":
            items.append("".join(current))
            current = []
        elif char in "[]{}":
            raise ProfileError(
                "nested flow collections are not supported (install PyYAML)"
            )
        else:
            current.append(char)
    if quote:
        raise ProfileError("unterminated string in flow list")
    items.append("".join(current))
    return [item for item in items if item.strip()]


def _value(text):
    text = text.strip()
    if text.startswith("["):
        if not text.endswith("]"):
            raise ProfileError(f"unterminated flow list: {text}")
        return [_scalar(item) for item in _split_flow(text[1:-1])]
    if text == "{}":
        return {}
    return _scalar(text)


def _split_key(content):
    match = re.match(
        r'^("(?:[^"\\]|\\.)*"|\'(?:[^\']|\'\')*\'|[^:#\'"][^:]*?)\s*:(?:\s+(.*)|$)',
        content,
    )
    if not match:
        raise ProfileError(f"expected 'key: value', got: {content}")
    key = _scalar(match.group(1))
    if not isinstance(key, str):
        key = str(key)
    return key, (match.group(2) or "")


def _parse_block(lines, index, indent):
    if index >= len(lines):
        return None, index
    first_indent, first = lines[index]
    if first_indent != indent:
        raise ProfileError("inconsistent indentation")
    if first == "-" or first.startswith("- "):
        result = []
        while index < len(lines) and lines[index][0] == indent:
            content = lines[index][1]
            if not (content == "-" or content.startswith("- ")):
                raise ProfileError(f"mixed list and mapping at one level: {content}")
            rest = content[1:].strip()
            index += 1
            if rest:
                if re.match(r"^[^'\"\[{].*?:(\s|$)", rest):
                    raise ProfileError(
                        "lists of mappings are not supported (install PyYAML)"
                    )
                result.append(_value(rest))
            elif index < len(lines) and lines[index][0] > indent:
                value, index = _parse_block(lines, index, lines[index][0])
                result.append(value)
            else:
                result.append(None)
        return result, index
    result = {}
    while index < len(lines) and lines[index][0] == indent:
        key, rest = _split_key(lines[index][1])
        index += 1
        if key in result:
            raise ProfileError(f"duplicate key: {key}")
        if rest.strip():
            result[key] = _value(rest)
        elif index < len(lines) and lines[index][0] > indent:
            result[key], index = _parse_block(lines, index, lines[index][0])
        elif (
            index < len(lines)
            and lines[index][0] == indent
            and lines[index][1].startswith("-")
        ):
            result[key], index = _parse_block(lines, index, indent)
        else:
            result[key] = None
    return result, index


def parse_yaml_subset(text):
    lines = []
    for raw in text.splitlines():
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise ProfileError("tabs are not allowed in indentation")
        content = _strip_comment(raw)
        if not content.strip() or content.strip() in ("---", "..."):
            continue
        stripped = content.lstrip(" ")
        lines.append((len(content) - len(stripped), stripped))
    if not lines:
        return None
    value, index = _parse_block(lines, 0, lines[0][0])
    if index != len(lines):
        raise ProfileError(f"unexpected indentation near: {lines[index][1]}")
    return value


def parse_yaml(text):
    try:
        import yaml
    except ImportError:
        return parse_yaml_subset(text)
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ProfileError(f"parse error: {error}") from error


# --- profile resolution --------------------------------------------------------------------


def load_profiles(path):
    profile_path = Path(path).expanduser()
    if not profile_path.is_file():
        return {}
    data = parse_yaml(profile_path.read_text(encoding="utf-8"))
    if data is None:
        return {}
    # A non-mapping top level would make every lookup fail as "no profile" downstream.
    if not isinstance(data, dict):
        raise ProfileError(f"top level must be a mapping, got {type(data).__name__}")
    return data


def resolve(remote, profile_path=None):
    profile_path = profile_path or default_profile_path()
    keys = remote_to_keys(remote)
    if not keys:
        return default()
    profiles = load_profiles(profile_path)
    key = None
    entry = None
    for candidate in keys:
        if candidate in profiles:
            key = candidate
            entry = profiles[candidate]
            break
    if entry is None:
        return default()
    if not isinstance(entry, dict):
        raise ProfileError(
            f"profile entry for {key} must be a mapping, got {type(entry).__name__}"
        )
    trunk = entry.get("trunk")
    if trunk is None:
        return default()
    if not isinstance(trunk, str):
        raise ProfileError(f"trunk must be a string, got {type(trunk).__name__}")
    trunk = trunk.strip()
    if not trunk:
        return default()
    resolved = default()
    resolved["trunk"] = trunk
    for field in LIST_FIELDS:
        resolved[field] = as_list(field, entry.get(field))
    resolved["source"] = str(Path(profile_path).expanduser())
    return resolved


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Resolve the /pr-review repo profile from a git remote URL"
    )
    parser.add_argument(
        "--remote", default="", help="git remote URL (https, ssh:// or scp-like)"
    )
    parser.add_argument(
        "--profile",
        default=None,
        help="path to repos.yaml (default: ${XDG_CONFIG_HOME:-~/.config}/pr-review/repos.yaml)",
    )
    args = parser.parse_args(argv)
    profile = args.profile or default_profile_path()
    try:
        print(json.dumps(resolve(args.remote, profile), ensure_ascii=False))
    except (ValueError, OSError) as error:
        print(f"repos.yaml ({Path(profile).expanduser()}): {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
