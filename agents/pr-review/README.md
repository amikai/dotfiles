# pr-review

Multi-axis adversarial PR and MR review plugin for Claude Code, Antigravity (`agy`), and Codex CLI.

## Source

Adapted from [GGGODLIN/gggodlin-cc-harness](https://github.com/GGGODLIN/gggodlin-cc-harness) (commit `bdd1135`).

Third-party attributions and licenses remain in [LICENSE](./LICENSE) and [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md).

## Features and environment fit

- **Callers**: works from Claude Code (`Agent`), Antigravity (`invoke_subagent`), and Codex CLI (dispatches Claude-side seats via `claude -p` in Rex).
- **Platforms**: supports GitHub (`gh`) PRs and GitLab (`glab`) MRs, including self-hosted GitLab hosts and nested subgroups. Post-merge `--merged` range mode supports GitHub only.
- **External seats via `rex`**: opens tabs inside the dedicated `review` Rex session for `codex review` (neutral), standalone `codex exec` (adversarial), `agy -p --model gemini-4-neon-high` (Gemini Pro), and `agy -p --model gemini-4-hydrogen-high` (Gemini Flash). Never edits `~/.codex/config.toml`.
- **Mechanical axes**: runs `sem-pr-blast-radius.sh` when `sem` is installed (skips silently otherwise), `react-doctor` via `npx` for React files, and `diff-lint-new.mjs` with auto-installed npm cache under `~/.local/state/pr-review/diff-lint`.
- **Runtime paths**: stores state and logs under `~/.local/state/pr-review/`, and reports, `repos.yaml`, `calibration/`, and `failure-modes.md` under `~/.local/share/pr-review/`.

## Install

```sh
# Claude Code
claude plugin install pr-review --marketplace https://github.com/amikai/dotfiles

# Antigravity (agy)
agy plugin install https://github.com/amikai/dotfiles/tree/master/agents/pr-review

# Codex CLI (preserves relative path to plugin scripts and standards)
mkdir -p ~/.agents/skills
ln -sfn "$PWD/agents/pr-review/skills/pr-review" ~/.agents/skills/pr-review
```

Run `script/agents.sh` (or `mise run agents`) to link the Codex skill alongside your other global skills.
