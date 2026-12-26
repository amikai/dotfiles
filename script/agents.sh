#!/usr/bin/env bash
set -euo pipefail

# Run it through `mise run agents`, whose `mise exec` puts nub's nubx on PATH.

# Install Cloudflare security-audit skill
# Note: The `skills` CLI identifies agy as `antigravity-cli` (and `antigravity` for the GUI app).
nubx -y skills add cloudflare/security-audit-skill \
    --skill security-audit \
    --global \
    --yes \
    --agent pi claude-code codex grok antigravity antigravity-cli

# Install Matt Pocock skills (exclude claude-code because Claude Code manages Matt's skills via plugins)
nubx -y skills add mattpocock/skills \
    --global \
    --yes \
    --agent pi codex grok antigravity antigravity-cli

# Install local dotfiles Antigravity plugins.
DOTFILES_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if command -v agy >/dev/null; then
    agy plugin install "$DOTFILES_ROOT/agents/amikai-stack" </dev/null
fi
