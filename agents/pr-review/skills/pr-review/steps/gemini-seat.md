# Gemini seats

Rows `gemini` / `Gemini Pro` (channel `gemini-pro`, default model `gemini-4-neon-high`) and
`gemini` / `Gemini Flash` (channel `gemini-flash`, default model `gemini-4-hydrogen-high`).
One headless `agy -p --sandbox --mode plan --output-format json` call per selected channel covers
the whole set. The helper builds the prompt: targets, versions, `review_diff=` paths it writes for
PR targets, the spec block from the preparation state, and a strict JSON-array output schema. Add
nothing to it (no prior findings, blast radius or other seats' output).

## Run (after `authorize-dispatch` allowed it)

1. Materials, per selected channel:

   ```bash
   python3 "$S/pr-review-gemini.py" materials <<'JSON'
   {"preparation_path": "<path>", "channel": "gemini-pro", "confirmation": true}
   JSON
   ```

   Pass `"model": "<name>"` only when the user named one. `OK` gives `packet_path`.
   `UNAVAILABLE`, `NEEDS_DECISION`, `NOT_DISPATCHABLE`, `ERROR` (`TARGET_DIFF_UNAVAILABLE`,
   `SPEC_CONTENT_MISSING`, …): the seat is `FAILED (<reason>)`, no call made.
   `NOT_DISPATCHABLE` with `untrusted-agy-customizations`: a PR or range review root holds
   `.agents/`, `.agent/`, `_agents/` or `_agent/`, whose hooks `agy -p` would run as shell commands
   even with `--sandbox --mode plan`. Never work around it; offer another seat.
2. Execute, one background shell call per channel, output to a `mktemp` file:

   ```bash
   python3 "$S/pr-review-gemini.py" run > "<out file>" <<'JSON'
   {"packet_path": "<packet_path>", "timeout_seconds": 900}
   JSON
   ```

   `agy` reads state under `~/.gemini` and calls its API, so expect a sandboxed call to fail and
   rerun it with the sandbox disabled if needed. Wait for the completion notice.
3. Two channels: `python3 "$S/pr-review-gemini.py" merge` with
   `{"channel_results": [<run result>, <run result>]}`. Any input that is not `OK` makes the result
   `PARTIAL` with its reason in `failed_channels`.

## Results

- `OK`: `findings` carry `source: gemini`; tag them `[Gemini-Pro]` or `[Gemini-Flash]` by channel.
  `unmapped_findings` go to the audit report as 未定位, not into 發現總覽.
- `FAILED` with `exit-<n>`: the CLI did not finish; keep its `findings`, and report the seat as
  `FAILED (exit-<n>)`.
- `FAILED` with `model-mismatch`, `timeout`, `review-root-missing`, `agy-error: …`,
  `cli-output-not-json`, `output-unreadable`, `no-reply`: seat `FAILED (<reason>)`.
- `FAILED` with `parse-failure`: keep `raw_output` under `[Gemini-Pro-unstructured]` /
  `[Gemini-Flash-unstructured]` in 參考用; it skips Step 4.1 verification.
- `reported_model` is the observed model; `verified: false` means nothing stronger. No rerun, no
  model swap.
