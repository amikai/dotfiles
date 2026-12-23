#!/usr/bin/env bash
# Update the plugins of the coding agents: claude, codex, pi and agy.
#
#   script/update-agent-plugins.sh            # all four
#   script/update-agent-plugins.sh claude pi  # only these
#
# Run it through `mise run agent-plugins`, which puts jq on PATH.
# One agent failing does not stop the others; the exit status is 1 if any failed.
set -uo pipefail

ALL_AGENTS=(claude codex pi agy)
AGY_CONFIG="${AGY_CONFIG:-$HOME/.gemini/config/config.json}"
DOTFILES_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DOTFILES_AGY_PLUGINS_DIR="$DOTFILES_ROOT/agents"
DOTFILES_AGY_PLUGINS_JSON='["amikai-stack","pr-review"]'

failed=()

log() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33mwarn:\033[0m %s\n' "$*" >&2; }

# Claude Code: refresh every marketplace, then update each user-scope plugin.
# Built-in and synced plugins are managed by Claude Code itself; project-scope
# plugins only resolve inside their project. No -y: if a marketplace changes
# its install command, the update stops and asks instead of running it.
update_claude() {
    claude plugin marketplace update || return 1
    local raw ids rc=0 id
    raw="$(claude plugin list --json)" || return 1
    ids="$(printf '%s\n' "$raw" | jq -r '
        .[] | select(.scope == "user")
            | select(.id | test("@(builtin|synced|skills-dir)$") | not)
            | .id')" || return 1
    while IFS= read -r id; do
        [[ -z "$id" ]] && continue
        echo "-- $id"
        claude plugin update "$id" --scope user || rc=1
    done <<< "$ids"
    return "$rc"
}

# Codex: plugins come from marketplace snapshots; this refreshes the Git ones.
update_codex() {
    codex plugin marketplace upgrade
}

# pi: update installed packages only; pi itself is a mise tool.
update_pi() {
    pi update --extensions
}

# agy has no update command. Reinstalling a plugin from its marketplace fetches
# the latest version. Dotfiles plugins are reinstalled from local agents/<name>.
update_agy() {
    if [[ ! -f "$AGY_CONFIG" ]]; then
        warn "agy: $AGY_CONFIG not found, nothing to update"
        return 0
    fi
    jq empty "$AGY_CONFIG" || return 1

    local list_json targets rc=0 target skipped
    list_json="$(agy plugin list --json)" || {
        warn "agy: failed to list installed plugins"
        return 1
    }

    targets="$(printf '%s\n' "$list_json" | jq -r \
        --slurpfile cfg "$AGY_CONFIG" \
        --arg local_dir "$DOTFILES_AGY_PLUGINS_DIR" \
        --argjson local_plugins "$DOTFILES_AGY_PLUGINS_JSON" '
        .[]
            | select(.enabled != false and ($cfg[0].plugins[.name].enabled != false))
            | if ($cfg[0].plugins[.name].installedFrom.marketplace // null) != null then
                "\(.name)@\($cfg[0].plugins[.name].installedFrom.marketplace)"
              elif (.name | IN($local_plugins[])) then
                "\($local_dir)/\(.name)"
              else empty
              end')" || return 1
    while IFS= read -r target; do
        [[ -z "$target" ]] && continue
        echo "-- $target"
        agy plugin install "$target" </dev/null || rc=1
    done <<< "$targets"

    skipped="$(printf '%s\n' "$list_json" | jq -r \
        --slurpfile cfg "$AGY_CONFIG" \
        --argjson local_plugins "$DOTFILES_AGY_PLUGINS_JSON" '
        .[]
            | select(((.name | IN($local_plugins[])) | not) and ($cfg[0].plugins[.name].installedFrom.marketplace // null) == null)
            | .name' | paste -sd ' ' -)" || return 1
    [[ -n "$skipped" ]] && echo "skipped (no marketplace): $skipped"
    return "$rc"
}

main() {
    command -v jq >/dev/null || { warn "jq is required"; exit 1; }

    local agents=("$@")
    ((${#agents[@]})) || agents=("${ALL_AGENTS[@]}")

    local agent
    for agent in "${agents[@]}"; do
        if ! declare -F "update_$agent" >/dev/null; then
            warn "unknown agent: $agent (expected: ${ALL_AGENTS[*]})"
            failed+=("$agent")
            continue
        fi
        log "$agent"
        if ! command -v "$agent" >/dev/null; then
            warn "$agent is not installed, skipping"
            continue
        fi
        "update_$agent" || failed+=("$agent")
    done

    if ((${#failed[@]})); then
        printf '\n\033[1;31mfailed:\033[0m %s\n' "${failed[*]}" >&2
        exit 1
    fi
    printf '\n\033[1;32mall plugin updates done\033[0m\n'
}

main "$@"
