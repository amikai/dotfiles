# Codex seats

Rows `codex` / `Codex neutral` (neutral rubric via `codex exec --output-schema`) and `codex` /
`Codex adversarial` (red-team rubric via `codex exec --output-schema review-findings-schema.json`).
Both read only the
diff and the material the helper builds: no prior findings, blast radius, conventions docs or
React-doctor output, so their first read stays independent. Every kind and target count goes
through `pr-review-codex-set.mjs`; it passes only per-call `-c` overrides (memories and hooks off,
`mcp_servers={}`). `~/.codex/config.toml` is read for defaults and never edited.

## Model and effort

What the user named; otherwise `model` and `model_reasoning_effort` from `~/.codex/config.toml`.
Both are required (`MODEL_AND_EFFORT_REQUIRED` otherwise). Report them as requested values; the
helper cannot observe the runtime model (`verified: false`), so the observed model is
`UNAVAILABLE` unless the output names it.

## Precheck (adversarial, before the matrix)

```bash
node "$S/pr-review-codex-set.mjs" precheck <<'JSON'
{"preparation_path": "<path>"}
JSON
```

`READY`: show `prompt_chars` in the matrix row. `NOT_DISPATCHABLE` with `input-over-cap` or
`BLOCKED` (`adversarial-schema-missing`, `targets-missing`, …): the row is
`unavailable (<reason>)`, and the user cannot override it.

## Run (after `authorize-dispatch` allowed it)

Make two temp files per axis (`mktemp "$TMPDIR/pr-review-codex-neutral.XXXXXX"` and one for
stderr), then start each selected axis as its own background `run_command` call:

```bash
node "$S/pr-review-codex-set.mjs" neutral > "<out file>" 2> "<err file>" <<'JSON'
{"preparation_path": "<path>", "confirmation": true, "model": "<model>", "effort": "<effort>"}
JSON
```

Adversarial: mode `adversarial` (same payload; no external plugin required). Codex writes its own session
files under `~/.codex` and calls its API, so if a sandboxed shell refuses that access, rerun the
same call with the sandbox disabled (the permission prompt is the user's gate).
Wait for the background-completion notice; do not poll the file. Without background shell support
(for example inside a subagent), start it with `nohup … &` and wait with
`bash "$S/poll-liveness.sh" poll --pgrep "pr-review-codex-set.mjs" --success '"status":"(OK|FAILED)"' --deadline 540 "<out file>"`
under a shell timeout of at least 600s (exit 0 done, 1 still running: poll again, 2 dead,
3 stuck: ask the user; never kill).

## Results

| `status` | Meaning | Do |
|---|---|---|
| `OK` | parsed | take `group.findings` (source `codex`; adversarial ones tagged `[Codex-adversarial]`) |
| `FAILED` | `native-run-failed`, `adversarial-run-failed`, `parse-failure` | seat `FAILED`; keep `raw_output` in the audit report; prose is never "0 findings" |
| `NOT_DISPATCHABLE`, `NEEDS_DECISION`, `UNAVAILABLE`, `BLOCKED` | gate refused, executor not called | seat `FAILED (<reason>)`; fix the cause only if it is yours (selection, adjudication) |

Rerun an axis at most once, and only when the process died with no output. Never switch model,
role or angle to rescue a failed axis, and never rerun per target. `group.unmapped_findings`
(paths that fall in no single review root) go to the audit report as 未定位, not into 發現總覽.
Severity comes from the helper (`P0`/`P1` → Must Fix candidate, `P2` → Should Fix, `P3` or none →
參考用) and is recalibrated in Step 4.3.
