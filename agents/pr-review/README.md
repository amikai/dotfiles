# pr-review

Multi-seat pull request review plugin packaged in the `agent-plugins.org` layout with native Antigravity (`agy`) subagents and `PreToolUse` hook, plus caller-aware external CLI seats (`claude -p`, `codex`, `agy -p`).

## Source

Adapted from [charliie-dev/kura](https://github.com/charliie-dev/kura) `plugins/pr-review` (commit `c2d3d97`, MIT), which itself adapts [GGGODLIN/gggodlin-cc-harness](https://github.com/GGGODLIN/gggodlin-cc-harness) (MIT). Go review standards are adapted from [samber/cc-skills-golang](https://github.com/samber/cc-skills-golang) (MIT) and augmented with `mr-watcher` Go review checks.

Upstream licenses remain in [LICENSE-kura](./LICENSE-kura), [LICENSE-gggodlin-cc-harness](./LICENSE-gggodlin-cc-harness), [LICENSE-samber-cc-skills-golang](./LICENSE-samber-cc-skills-golang), and per-file `*.LICENSE*` notices.

## Install

```sh
agy plugin install https://github.com/amikai/dotfiles/tree/master/agents/pr-review
```
