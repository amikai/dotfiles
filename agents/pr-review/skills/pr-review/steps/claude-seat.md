# Claude external seats

Rows `claude` / `Claude Opus` (channel `claude-opus`, default alias `opus`, effort `high`) and
`claude` / `Claude Sonnet` (channel `claude-sonnet`, default alias `sonnet`, effort `high`).
Offered when the orchestrator is not Claude (`pr-review-targets.py seats` reports `status: "self"`
when `caller == "claude"` unless `include_self: true`).

One headless `claude -p` call per selected channel covers the whole set. The helper locks tools to
read-only built-ins (`--tools Read,Grep,Glob`), disables MCP (`--strict-mcp-config`) and session
persistence (`--no-session-persistence`), ignores the settings, hooks and plugins of the reviewed
repo and of the user (`--restricted --safe-mode`; a login works, an `env` or `apiKeyHelper` in the
user's settings does not), and builds the prompt from targets, versions, `review_diff=` paths, the
spec block, and a strict JSON-array output schema. Add nothing to it (no prior findings, blast
radius or other seats' output).

## Run (after `authorize-dispatch` allowed it)

1. Materials, per selected channel:

   ```bash
   python3 "$S/pr-review-claude.py" materials <<'JSON'
   {"preparation_path": "<path>", "channel": "claude-opus", "confirmation": true}
   JSON
   ```

   Pass `"model": "<name>"` or `"effort": "<level>"` only when the user named one. `OK` gives
   `packet_path`. `UNAVAILABLE`, `NEEDS_DECISION`, `NOT_DISPATCHABLE`, `ERROR`
   (`TARGET_DIFF_UNAVAILABLE`, `SPEC_CONTENT_MISSING`, …): the seat is `FAILED (<reason>)`, no call
   made.
2. Execute, one background shell call per channel, output to a `mktemp` file:

   ```bash
   python3 "$S/pr-review-claude.py" run > "<out file>" <<'JSON'
   {"packet_path": "<packet_path>", "timeout_seconds": 900}
   JSON
   ```

   `claude` reads its own auth state and calls Anthropic's API, so expect a sandboxed call to fail
   and rerun it with the sandbox disabled if needed. Wait for the completion notice.
3. Two channels: `python3 "$S/pr-review-claude.py" merge` with
   `{"channel_results": [<run result>, <run result>]}`. Any input that is not `OK` makes the result
   `PARTIAL` with its reason in `failed_channels`.

## Results

- `OK`: `findings` carry `source: claude`; tag them `[Claude-Opus]` or `[Claude-Sonnet]` by channel.
  `unmapped_findings` go to the audit report as 未定位, not into 發現總覽.
- `FAILED` with `exit-<n>`: the CLI did not finish; keep its `findings`, and report the seat as
  `FAILED (exit-<n>)`.
- `FAILED` with `model-mismatch`, `timeout`, `review-root-missing`, `claude-error: …`,
  `cli-output-not-json`, `output-unreadable`, `no-reply`: seat `FAILED (<reason>)`.
- `FAILED` with `parse-failure`: keep `raw_output` under `[Claude-Opus-unstructured]` /
  `[Claude-Sonnet-unstructured]` in 參考用; it skips Step 4.1 verification.
- `reported_model` is the observed model from `modelUsage`; `verified: false` means nothing
  stronger. No rerun, no model swap.
