### Codex Review

Only run initial Codex cells that are `selected` in `REVIEW_SELECTION` (no global `~/.codex/config.toml` mutation; Step 4.2 verification is governed separately).

#### Pre-flight & Config Isolation

Verify `git -C "$REVIEW_ROOT" rev-parse HEAD` equals `PR_HEAD`. **Never mutate `~/.codex/config.toml`**. Pass all isolation and reasoning settings per invocation via `-c` flags:

- `-c 'mcp_servers={}'`
- `-c features.memories=false`
- `-c features.hooks=false`
- Optional `-c "model_reasoning_effort=\"$CODEX_EFFORT\""` (when overriding `~/.codex/config.toml` default)
- Default model follows `~/.codex/config.toml` (`gpt-6.2-sol`) unless the user explicitly names another model via `-m`.

All Codex CLI executions dispatch via `${PR_REVIEW_PLUGIN_ROOT}/scripts/pr-review-rex.py` inside the dedicated `review` Rex session.

#### Run Neutral Axis (Single PR / MR)

```bash
RUN_LOG_DIR="${PR_REVIEW_STATE_ROOT:-$HOME/.local/state/pr-review}/runs/${PR_ID}"
mkdir -p "$RUN_LOG_DIR"
LOG="$RUN_LOG_DIR/codex-neutral.log"
EXIT_FILE="$RUN_LOG_DIR/codex-neutral.exit"

LAUNCH=$(python3 ${PR_REVIEW_PLUGIN_ROOT}/scripts/pr-review-rex.py launch \
  --tab "codex-neutral-${PR_ID}" \
  --cwd "$REVIEW_ROOT" \
  --log "$LOG" \
  --exit-file "$EXIT_FILE" \
  -- codex review --base "origin/$BASE_BRANCH" \
     -c 'mcp_servers={}' -c features.memories=false -c features.hooks=false)
BLOCK_ID=$(printf '%s' "$LAUNCH" | jq -r '.block_id // empty')

python3 ${PR_REVIEW_PLUGIN_ROOT}/scripts/pr-review-rex.py wait \
  --exit-file "$EXIT_FILE" --log "$LOG" ${BLOCK_ID:+--block-id "$BLOCK_ID"} --timeout 540
```

- `DONE` (`exit_code=0`) -> read `$LOG`; `STILL_RUNNING` -> poll again in next turn; `DEAD` / non-zero -> retry once if empty, else mark neutral axis `FAILED` (never block other axes).
- **Principle**: Run `codex review` bare (no custom prompt / trailing focus text; uses native review rubric).

### Codex: intentionally kept diff-only

Do **NOT** inject search-before-flag or existing-code patterns into Codex; keep its no-context diff-only first read and let Step 4 CC verification fact-check.

#### 多目標整組材料（中性軸）（Step 2.05／2.06 準備的多目標或範圍模式才跑）

多目標改用原生 CLI Custom review target，**恰好一次**透過 `rex` 執行（不按 PR 或 repo 數量拆成多次完整審查）：

```bash
codex exec -C "$RUN_ROOT" -s read-only --json review --skip-git-repo-check \
  -c features.memories=false -c features.hooks=false -c 'mcp_servers={}' \
  [-m "$CODEX_MODEL"] [-c "model_reasoning_effort=\"$CODEX_EFFORT\""] -
```

- 接線：`${PR_REVIEW_PLUGIN_ROOT}/scripts/pr-review-codex-set.mjs` 的 `materializeTargetDiffs(targets)`、`buildNativeCustomInstructions(targets)`、`runNeutralAxis(...)`。
- 整組 instructions 走 stdin（`-`），**絕不帶 `--base`／`--commit`／`--uncommitted`**；`$RUN_ROOT` 為私有材料目錄、`--skip-git-repo-check` 允許非 Git 目錄、read-only sandbox 不放寬。
- **範圍模式（`kind: range`）**：`materializeTargetDiffs` 直接讀 `review_diff.file`。
- **派工前 contract 檢查與解析**：容量待裁決回 `NEEDS_DECISION`、缺材料或欄位缺失回 `BLOCKED`（executor 呼叫 0、不截斷材料）。解析失敗一律 `FAILED reason=parse-failure` 留原文不重跑。
- **定位與失敗**：absolute path 須落於恰好一個 `review_root`；經 `toGroupFindings` 轉 Step 4.8 `source: codex`。軸失敗只標 `FAILED`，保留其他 selected 軸。
- **報告措辭**：帶 `-c features.memories=false -c features.hooks=false` 隔離時可標註「兩個獨立軸（已隔離記憶與啟動 hook）」。

### Codex Adversarial Review — selectable standalone CLI angle

Selectable red-team cell executed via standalone `codex exec` in `rex` (zero dependency on external `openai-codex` plugin cache). Run in parallel with neutral in its own `review` Rex tab when both are `selected`:

- **Single PR / MR**：build prompt with `buildAdversarialPrompt` (red-team review over `$PR_HEAD` diff vs `origin/$BASE_BRANCH`, strict JSON matching `${PR_REVIEW_PLUGIN_ROOT}/scripts/review-findings-schema.json`), write prompt to `$RUN_LOG_DIR/codex-adv.prompt.txt` (`0600`), and launch in `rex`:

```bash
LOG="$RUN_LOG_DIR/codex-adversarial.log"
EXIT_FILE="$RUN_LOG_DIR/codex-adversarial.exit"
OUT_JSON="$RUN_LOG_DIR/codex-adversarial.out.json"
PROMPT_FILE="$RUN_LOG_DIR/codex-adv.prompt.txt"

LAUNCH=$(python3 ${PR_REVIEW_PLUGIN_ROOT}/scripts/pr-review-rex.py launch \
  --tab "codex-adv-${PR_ID}" \
  --cwd "$REVIEW_ROOT" \
  --log "$LOG" \
  --exit-file "$EXIT_FILE" \
  --stdin-file "$PROMPT_FILE" \
  -- codex exec -C "$REVIEW_ROOT" -s read-only --ephemeral --json --skip-git-repo-check \
     --output-schema "${PR_REVIEW_PLUGIN_ROOT}/scripts/review-findings-schema.json" \
     -o "$OUT_JSON" \
     -c features.memories=false -c features.hooks=false -c 'mcp_servers={}' -)
BLOCK_ID=$(printf '%s' "$LAUNCH" | jq -r '.block_id // empty')

python3 ${PR_REVIEW_PLUGIN_ROOT}/scripts/pr-review-rex.py wait \
  --exit-file "$EXIT_FILE" --log "$LOG" ${BLOCK_ID:+--block-id "$BLOCK_ID"} --timeout 540
```

- **Multi-target & `kind: range`**：use `precheckAdversarialAxis({ targets })` and `runAdversarialAxis({ targets, cwd })` in `${PR_REVIEW_PLUGIN_ROOT}/scripts/pr-review-codex-set.mjs` (enforces `1,048,576`-char cap `input-over-cap`, uses `${PR_REVIEW_PLUGIN_ROOT}/scripts/review-findings-schema.json` via `--output-schema`, `kind: range` passes `review_diff_file` path instead of inline diff).
- Tag all findings `[Codex-adversarial]`, keep diff-only/ephemeral; retry once on empty dead process else mark「對抗軸 FAILED、沒有結果」（保留其他 selected seat 結果）。
