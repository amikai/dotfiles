# PR sets (several PRs, one review)

The set is chosen once: one matrix, one selection, one Claude dispatch per angle carrying every
target, one external call per axis. Targets keep their own checkout, review root, base, head and
rules; read them from the preparation state, never from the first target.

## Merge-order question (native subagent prompts, item 12)

Add verbatim:

「多目標合併順序：逐目標回答一次——如果只有這個目標先合進它的 base、其他目標都還沒合，對方 repo 現行已上線的版本（該 repo trunk 上的程式，不是對方 PR 的 head）會送來或讀到什麼。先比對這個組合下的結果和這個目標合併前是否完全相同：相同（新功能只是還沒啟用），而且 spec 或 PR 已寫明這個退路，就輸出一行 `MERGE_ORDER: <目標> 單獨先合不影響 — <退路寫在哪>`。不同時，寫出哪些使用者或資料會失效（寫錯資料、丟錯，或對一部分使用者一律走「對不上／略過」都算）與多常發生；有一類使用者每次都會遇到，或只因為某個還沒開的開關、還沒做的票才暫時碰不到，就寫成 finding，寫出要先合哪一個目標；其餘輸出 `MERGE_ORDER` 行並寫理由與查到的位置。」

## 4.8 Reconcile and render

1. Before reconcile, apply the final suggestion rules of `steps/publish.md` to every finding,
   including the materiality cap: give every source of the same root cause the same capped
   `suggestion` and write `重要性：<M#>＋理由` into `severity_reason`. The set report takes the
   highest suggestion per root cause, so an uncapped source would undo the cap.
2. Re-read each PR's head: `gh pr view <URL> --json headRefOid,baseRefOid`. Unchanged → `current`;
   changed → `drifted` (findings and severities stay; the report says the new commits were not
   reviewed); unreadable → `unavailable`.
3. Reconcile:

   ```bash
   python3 "$S/pr-review-group-report.py" reconcile <<'JSON'
   {"set_identity": "<set_identity from the preparation state>",
    "targets": [{"target_identity": "…", "head": "<sha>", "base": "<sha>", "version_state": "current"}],
    "findings": [{"target_identity": "…", "file": "<repo-relative>", "line": 1,
      "anchor": "<verbatim>", "root_cause": "<normalised>", "source": "cc|spec-compliance|codex|gemini",
      "title": "<口語短標題>", "comment": "<inline comment text>",
      "suggestion": "Must Fix|Should Fix|Nice to Have|參考用",
      "action": "auto-fix|ask-user|no-op", "action_reason": "<一句>",
      "strict_liability": false, "verification_verdict": "<4.1 verdict or empty>",
      "verification_evidence": "…", "original_severity": "…", "corrected_severity": "…",
      "severity_reason": "…", "failure_chain_id": "<only when the same chain spans targets>"}],
    "prior_report": {"set_identity": "…", "findings": [ … ]},
    "recheck_responses": {"<uid>": {"status": "FIXED|STILL_OPEN|STALE", "evidence": "…"}}}
   JSON
   ```

   Findings dedupe per target; only the same `failure_chain_id` with the same root cause merges
   across targets. `refused[]` (`FINDING_INCOMPLETE`, `UNDECLARED_TARGET`) means a finding lacks
   `target_identity`, `file` or `root_cause`, or names a target outside the set: fix the input,
   do not drop the finding. `status: ERROR` names a bad identity or target list.
4. Render the draft with the same payload plus `"state_lines"`: the header lines from
   `steps/publish.md` that apply (`**審查工具**:`, `**Reviewer models**:`, `**覆蓋 (ENH-A)**:`,
   `**定位 (ENH-B)**:`, `**Spec compliance**:`, `**Blast radius**:`, `**React-doctor**:`,
   `**Review selection**:`), each `**Key**: value` on one line:

   ```bash
   mkdir -p "<reports>/<repo-dir>/sets"
   python3 "$S/pr-review-group-report.py" render > "<reports>/<repo-dir>/sets/set-<stable_id>-review.audit.draft.md" <<'JSON'
   { …same payload, plus "state_lines": [ … ] }
   JSON
   ```

   `<stable_id>` is the reconcile result's `stable_id`. Both commands write under `<reports>`,
   which the sandbox refuses by default (`Operation not permitted`): rerun each that fails with
   the sandbox disabled (SKILL.md, State directory).
5. Append to the draft (Edit): 「審查工具比較」, 「沒做的部分（結案對帳）」 and 「這次審查範圍」 from
   `steps/publish.md`, and 「待確認問題」 when any question survived. Do not edit what render wrote.

The report grants nothing: no code change, PR comment or fan-out without a new instruction.
Publish as in `steps/publish.md` with the `sets/` path triple.
