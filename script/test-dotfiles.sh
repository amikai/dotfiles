#!/usr/bin/env bash
# Smoke and behavioral tests for dotfiles scripts and configs.
# Run via `mise run test` (which ensures jq is on PATH).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TMP="$(mktemp -d)"
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

pass() { printf 'PASS: %s\n' "$1"; }
fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }

# 1. Shell syntax checks
for f in bootstrap.sh script/agents.sh script/update-agent-plugins.sh script/test-dotfiles.sh home/.bash_profile; do
    bash -n "$f" || fail "bash -n $f"
done
pass "bash syntax"

command -v zsh >/dev/null || fail "zsh is required"
for f in home/.zshrc home/.zprofile; do
    zsh -n "$f" || fail "zsh -n $f"
done
pass "zsh syntax"

# 2. Lua syntax checks
command -v luac >/dev/null || fail "luac is required"
for f in home/.config/wezterm/wezterm.lua home/.hammerspoon/init.lua; do
    luac -p "$f" || fail "luac -p $f"
done
pass "lua syntax"

# 3. Git config parse check
git config --file home/.config/git/config --list >/dev/null || fail "git config parse"
pass "git config parse"

# 4. Behavioral tests for script/update-agent-plugins.sh
command -v jq >/dev/null || fail "jq is required"
SCRIPT="$ROOT/script/update-agent-plugins.sh"
STUB_BIN="$TMP/bin"
mkdir -p "$STUB_BIN"
ln -s "$(command -v jq)" "$STUB_BIN/jq"

# 4a. claude plugin list failure propagates
cat >"$STUB_BIN/claude" <<'EOF'
#!/usr/bin/env bash
if [[ "${2:-}" == "marketplace" ]]; then exit 0; fi
if [[ "${2:-}" == "list" ]]; then exit 42; fi
EOF
chmod +x "$STUB_BIN/claude"
if PATH="$STUB_BIN:/usr/bin:/bin" "$SCRIPT" claude >/dev/null 2>&1; then
    fail "update-agent-plugins claude list failure should exit non-zero"
fi
pass "update-agent-plugins: claude list failure propagates"

# 4b. claude empty plugin list succeeds without invoking update
cat >"$STUB_BIN/claude" <<'EOF'
#!/usr/bin/env bash
if [[ "${2:-}" == "marketplace" ]]; then exit 0; fi
if [[ "${2:-}" == "list" ]]; then echo "[]"; exit 0; fi
if [[ "${2:-}" == "update" ]]; then echo "UNEXPECTED UPDATE" >&2; exit 99; fi
EOF
chmod +x "$STUB_BIN/claude"
PATH="$STUB_BIN:/usr/bin:/bin" "$SCRIPT" claude >/dev/null || fail "claude empty list"
pass "update-agent-plugins: claude empty list"

# 4c. claude updates only user-scope non-builtin/synced/skills-dir plugins
cat >"$STUB_BIN/claude" <<'EOF'
#!/usr/bin/env bash
if [[ "${2:-}" == "marketplace" ]]; then exit 0; fi
if [[ "${2:-}" == "list" ]]; then
    cat <<'JSON'
[
  {"id": "keep@mkt", "scope": "user"},
  {"id": "skip-builtin@builtin", "scope": "user"},
  {"id": "skip-synced@synced", "scope": "user"},
  {"id": "skip-skills@skills-dir", "scope": "user"},
  {"id": "skip-project@mkt", "scope": "project"}
]
JSON
    exit 0
fi
if [[ "${2:-}" == "update" ]]; then echo "UPDATED:$3"; exit 0; fi
EOF
chmod +x "$STUB_BIN/claude"
out="$(PATH="$STUB_BIN:/usr/bin:/bin" "$SCRIPT" claude)" || fail "claude filter run"
[[ "$out" == *"UPDATED:keep@mkt"* ]] || fail "expected keep@mkt to be updated: $out"
for skipped in skip-builtin skip-synced skip-skills skip-project; do
    [[ "$out" != *"UPDATED:$skipped"* ]] || fail "expected $skipped to be skipped: $out"
done
pass "update-agent-plugins: claude filters scope and builtin plugins"

# 4d. agy malformed config fails
printf '{bad json\n' >"$TMP/bad.json"
cat >"$STUB_BIN/agy" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "$STUB_BIN/agy"
if AGY_CONFIG="$TMP/bad.json" PATH="$STUB_BIN:/usr/bin:/bin" "$SCRIPT" agy >/dev/null 2>&1; then
    fail "update-agent-plugins agy malformed config should exit non-zero"
fi
pass "update-agent-plugins: agy malformed config fails"

# 4e. agy list failure propagates
cat >"$TMP/good.json" <<'EOF'
{"plugins":{"foo":{"enabled":true,"installedFrom":{"marketplace":"m1"}},"off":{"enabled":false,"installedFrom":{"marketplace":"m1"}},"amikai-stack":{"enabled":true},"local":{"enabled":true}}}
EOF
cat >"$STUB_BIN/agy" <<'EOF'
#!/usr/bin/env bash
if [[ "${2:-}" == "install" ]]; then echo "INSTALLED:$3"; exit 0; fi
if [[ "${2:-}" == "list" ]]; then exit 7; fi
EOF
chmod +x "$STUB_BIN/agy"
if AGY_CONFIG="$TMP/good.json" PATH="$STUB_BIN:/usr/bin:/bin" "$SCRIPT" agy >/dev/null 2>&1; then
    fail "update-agent-plugins agy list failure should exit non-zero"
fi
pass "update-agent-plugins: agy list failure propagates"

# 4f. agy updates installed plugins from the marketplace and from local dotfiles
# (including local plugins omitted from config.json, as `agy plugin install <dir>` does)
cat >"$STUB_BIN/agy" <<'EOF'
#!/usr/bin/env bash
if [[ "${2:-}" == "install" ]]; then echo "INSTALLED:$3"; exit 0; fi
if [[ "${2:-}" == "list" ]]; then echo '[{"name":"foo","enabled":true},{"name":"off","enabled":false},{"name":"amikai-stack","enabled":true},{"name":"pr-review","enabled":true},{"name":"local","enabled":true}]'; exit 0; fi
EOF
chmod +x "$STUB_BIN/agy"
out="$(AGY_CONFIG="$TMP/good.json" PATH="$STUB_BIN:/usr/bin:/bin" "$SCRIPT" agy)" || fail "agy happy path"
[[ "$out" == *"INSTALLED:foo@m1"* && "$out" != *"INSTALLED:off@m1"* ]] || fail "unexpected agy output: $out"
grep -Fxq "skipped (no marketplace): local" <<<"$out" || fail "unexpected agy skipped summary: $out"
[[ "$out" == *"INSTALLED:$ROOT/agents/amikai-stack"* ]] || fail "expected agy to install amikai-stack from local dotfiles: $out"
[[ "$out" == *"INSTALLED:$ROOT/agents/pr-review"* ]] || fail "expected agy to install pr-review from local dotfiles: $out"
pass "update-agent-plugins: agy happy path"

# 4g. unknown agent exits non-zero
if PATH="$STUB_BIN:/usr/bin:/bin" "$SCRIPT" nonexistent >/dev/null 2>&1; then
    fail "update-agent-plugins unknown agent should exit non-zero"
fi
pass "update-agent-plugins: unknown agent fails"

printf '\nOK: all dotfiles tests passed.\n'
