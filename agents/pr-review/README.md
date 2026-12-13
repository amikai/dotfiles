# pr-review

Multi-seat pull request review plugin packaged in the `agent-plugins.org` layout with native Antigravity (`agy`) subagents and `PreToolUse` hook, plus caller-aware external CLI seats (`claude -p`, `codex`, `agy -p`).

## Source

Adapted from [charliie-dev/kura](https://github.com/charliie-dev/kura) `plugins/pr-review` (commit `c2d3d97`, MIT), which itself adapts [GGGODLIN/gggodlin-cc-harness](https://github.com/GGGODLIN/gggodlin-cc-harness) (MIT). Go review standards are adapted from [samber/cc-skills-golang](https://github.com/samber/cc-skills-golang) (MIT) and augmented with `mr-watcher` Go review checks.

Upstream licenses remain in [LICENSE-kura](./LICENSE-kura), [LICENSE-gggodlin-cc-harness](./LICENSE-gggodlin-cc-harness), [LICENSE-samber-cc-skills-golang](./LICENSE-samber-cc-skills-golang), and per-file `*.LICENSE*` notices.

## Packaging and runtime changes from kura

- Dropped `plugin.toml`, `.claude-plugin/`, `.antigravity-plugin/`, `hooks/_kura_run.py`, `hooks/hooks.json`, and generated `agy/`, `codex/`, `pi/` directories.
- Added root `plugin.json` (`agent-plugins.org` 1.0.0 schema) and converted all 6 `agents/*.md` subagents (`code`, `go`, `python`, `typescript`, `security`, `spec-compliance`) directly to native Antigravity format (`model: inherit`, `subagent: true`, `mainAgent: false`, `read_file`/`run_command` tools, and `read_file`-backed `review-method` loading).
- Rewrote `hooks/pr_review_report_write_gate.py` and root `hooks.json` as a native Antigravity `PreToolUse` hook (`toolCall` / `{"decision": "allow" | "deny"}`) without `_kura_run.py`.
- Added automatic orchestrator caller detection in `pr-review-targets.py seats` (`agy`, `claude`, `codex`, `pi`), added headless `claude -p` external seats (`pr-review-claude.py`: `Claude Opus` / `Claude Sonnet`), switched Gemini external seats (`pr-review-gemini.py`) to `agy -p` (`gemini-4-neon-high` / `gemini-4-hydrogen-high`), made `Codex adversarial` standalone via bundled `review-findings-schema.json`, and added GitLab MR support (including self-hosted hosts and nested subgroups).

## Install

```sh
# Antigravity (agy)
agy plugin install https://github.com/amikai/dotfiles/tree/master/agents/pr-review

# Codex CLI
mkdir -p ~/.agents/skills
ln -sfn "$PWD/agents/pr-review/skills/pr-review" ~/.agents/skills/pr-review
```
