# Steps 5–6: final suggestions, write-up, publish

The write-up is in Traditional Chinese. Only findings from selected seats enter it; a selected
seat that failed stays `FAILED`; rows not selected never become findings, columns or "done".
PR sets and ranges get their draft from `render` (`steps/multi-target.md`); this file still gives
them the final-suggestion rules, header lines and appended sections.

## Final suggestion (最終建議)

Seats report on two scales: CRITICAL / HIGH / MEDIUM / LOW (language, security, Codex, Gemini)
or Must Fix / Should Fix / Nice to Have (spec-compliance, fowler-smells findings). Security
levels come from `references/severity-calibration.md` (four facts, matrix, six checks).

**Starting value**

| Situation | Start |
|---|---|
| CRITICAL from a selected seat (strict-liability always lands here) | Must Fix candidate |
| HIGH or CRITICAL that is consensus (not refuted) or 4.1 `CONFIRMED` | Must Fix candidate |
| HIGH from a native subagent (no cross-model verdict); HIGH external `PARTIAL` or `INCONCLUSIVE` | Should Fix |
| MEDIUM or LOW from any seat, whatever the verdict | Nice to Have |
| 4.1 `REFUTED` or `OUT_OF_SCOPE`; 4.3a `OUT_OF_SCOPE`; unstructured or unmapped external output | 參考用 |
| spec-compliance or fowler-smells Must / Should / Nice | that value, then the caps |

**Caps** (each only lowers; with several, take the lowest; write each applied cap in 備註):

1. **Must Fix needs both halves**: a concrete user-visible repro path ("open X, click Y, see Z")
   *and* breakage of something that ships (runtime behaviour, data correctness, build or CI).
   Dead tests, dead config or doc mismatch → Should Fix. Consensus is not a floor.
2. **Hedged wording** ("若有人繞過", "假設 API 回 X") → at most Should Fix, unless strict-liability.
3. **Unverified premise**: drop every premise without first-hand evidence (docs, command output,
   file:line; not model inference, not "several seats said so"). If the suggestion would fall,
   use the lower one and mark the premise unverified.
4. **Removed guard**: for "this change removes or weakens a check", look for the design intent in
   the spec, PR body and commit messages; decide leftover coupling versus a real weakening, and
   name who owns the invariant now. Write the conclusion in 備註.
5. **Inherited file** (Step 2.5 provenance) → 參考用, suggest a separate ticket; the comment starts
   「trunk 帶進的內容、不是本 PR 寫的」.
6. **fowler-smells**: Nice to Have by default; Should Fix only when the diff shows a concrete cost;
   Must Fix only when a documented repo standard is broken (cite it).
7. **Materiality, last**: for findings judged true (4.1 `CONFIRMED`/`PARTIAL`, consensus not
   `OUT_OF_SCOPE`, and Claude-seat findings), apply `references/final-gate-materiality.md`.
   「成立但不重要」 → at most Nice to Have, 備註 `重要性：<M#>＋一句理由` (M2 adds the guard location
   or premise combination). G1–G4 items are never unimportant. List them; never delete.

**Action**: `auto-fix` (fix is clear and local), `ask-user` (product trade-off or unclear
ownership; the default when unsure), `no-op` (參考用 or nothing to do).

**`finding_uid`** (one PR and local): first 20 hex of SHA-256 over
`file + "\0" + anchor + "\0" + root_cause` with runs of whitespace in `root_cause` collapsed to
one space and trimmed; the same as `single_pr_finding_uid` in `$S/pr-review-group-report.py`
(import it with `importlib` rather than retyping). Sets get UIDs from `reconcile`.

## Pre-write checklist

Fix any item that fails before writing:

- [ ] Only selected seats appear; failed selected seats say `FAILED (<reason>)`; nothing reads PENDING.
- [ ] Every Must Fix has the repro path and the ships-broken consequence.
- [ ] Every "missing X / should handle Y" finding has search proof.
- [ ] Every hedged finding is at most Should Fix (strict-liability excepted).
- [ ] Every Should Fix or higher survives removing its unverified premises.
- [ ] Every removed-guard finding has its intent check in 備註.
- [ ] Every 「重要性：」 note names its M# and evidence and hits none of G1–G4.
- [ ] Every consensus finding has its 4.3a baseline; every lone external finding its 4.3b note.
- [ ] Every `OPEN_QUESTION` was merged, dropped (counted), answered, or listed in 待確認問題.
- [ ] Every admitted finding has its 4.9 tag decision.
- [ ] Header has the coverage, anchor, spec, blast-radius, React-doctor and prior-continuity lines.
- [ ] Every `|` inside a table cell is escaped as `\|`.

## Structure (one PR and local)

````markdown
# PR #<N> Code Review 比較報告 · SHA <head[:12]>

**Report projection schema**: 2
**PR**: [<owner/repo>#<N>](<URL>)
**標題**: …
**作者**: …
**分支**: `<head_ref>` → `<base_ref>`
**變更**: N 檔案, +A / -D
**審查日期**: YYYY-MM-DD
**Review input basis**: source <repo id> @ <full head>; destination <repo id> @ <full base>; input_binding: verified|unverified
**Trunk**: TRUNK=<x> (source: profile <path> | origin/HEAD | default master)
**Worktree**: `<review_root>` @ `<head>`
**Review continuity**: source_continuity=CURRENT|NEW_COMMITS|HISTORY_REWRITE|UNKNOWN; base_changed=true|false|unknown
**Prior review continuity**: N-A (no prior audit) | SKIPPED (<reason>) | CHECKED (fixed a / still-open b / stale c)
**Review selection**: <each row: status, recommendation, how the user chose>; 推薦但未選: <rows>
**審查工具**: <selected seats only, or REVIEW_SELECTION=SKIPPED>
**Reviewer models**: orchestrator=<model>; <seat>=<requested>→<observed or UNAVAILABLE>; verifiers=<…>
**覆蓋 (ENH-A)**: <Step 4.5 line>
**定位 (ENH-B)**: anchored exact X / ambiguous Y / FAILED Z
**Provenance**: N authored / M inherited | N-A
**Spec compliance**: <steps/spec-axis.md header value>
**Blast radius**: 已注入 | 空輸出跳過 | 噪音判定跳過 | N-A
**React-doctor**: 新引入 N 條 | 未引入新問題（既有 M 條不計）| SKIPPED (<reason>) | N-A（非 React PR）
**跨模型驗證**: 4.1 CONFIRMED a / REFUTED b / PARTIAL c / OUT_OF_SCOPE d / INCONCLUSIVE e | N-A（本輪沒選外部席）
````

- Title: add ` · SHA <head[:12]>` only when `input_binding: verified`. Local: `# Local <head[:12]>
  Code Review 比較報告`, with `**Local**: <ref>...<head> in <repo root>` instead of the PR lines.
- The preamble holds only `**Key**: value` lines and blank lines. Never write `**Report
  generation**:`; the projection adds it.

Sections, in order (headings exactly as written):

1. `## 待確認問題` — only when questions survived. First sentence: 「本輪有 N 題重要未知尚未排除；發現總覽沒有
   Must Fix 或 Should Fix，不代表這些風險已經排除。」 Table `| # | 問題 | 相關的已確認改動 | 未知 | 查過 |
   答案好／壞時的處置 |`, rows `Q-01…`. Not findings: no severity, no inline block.
2. `## Spec 依據` — spec docs (path, key goals and non-goals), spec-author note (「⚠️ spec 作者 = PR
   作者」 or 「spec 作者：<name>（≠ PR 作者）」), or 「此 PR 未附 spec／plan 文件」; the
   spec-compliance tables when it ran.
3. `## 變更概要` — per-file table (file, change type, description; provenance column when any file
   is inherited).
4. `## 上一輪 findings 對帳` — from `steps/prior-review.md`, or `N-A — no prior audit` /
   `SKIPPED — <reason>`.
5. `## React-doctor 機械掃描` — only with new hits: rule id, file:line, one-line fix, 建議級別.
6. `## 發現總覽` — rows sorted Must Fix → Should Fix → Nice to Have → 參考用, numbered `F-01…`
   top to bottom. Columns: `| # | 問題 | <one column per selected seat that delivered> | 複查 |
   最終建議 | Action | Action 理由 |`; a seat cell holds its severity or `—`; 複查 holds verdicts
   (`Cdx-N CONFIRMED / Gem-P CONS+baseline:慣例支持`). Then, verbatim:
   `auto-fix 只是處置建議；沒有使用者另行下令，不修改 code、commit、push 或 PR。`
   Then one line per row: `F-01 finding_uid: <20-hex> action=<action>`, with ` inline=none`
   appended only on a `no-op` row that has no file:line. Then `### Inline Comments per Finding`:
   every row without `inline=none` needs at least one block, in 發現總覽 order — every `auto-fix`
   and `ask-user` row, and every `no-op` row that has a file:line (a finding pinned to several
   places: `F-01a`, `F-01b`). The projection rejects a row that has neither (`comment-coverage`):

   ````markdown
   #### F-01 <口語短標題：發生什麼事>
   **File**: `<repo-relative path>`
   **Line**: <n> | <a-b> | 需人工確認（anchor 未在綁定來源中比中或證據 binding 失效）

   **Comment**:
   ```
   <繁中、像同事留言：發生什麼事、為什麼會壞、點名變數與位置；修法 snippet 或一兩句方向；
   只在真的與 spec 衝突時引 `Spec line N: "…"`。不加 [Must Fix] 前綴；自成一段，不寫「見上方 #3」。>
   ```
   ````

   A `參考用` block for a refuted or out-of-scope external finding opens with 「不是 PR 缺陷」 and
   the reason.
7. `## 各席原始 findings` — each selected seat's findings verbatim (severity, file:line, problem,
   impact, fix, search proof; Codex `confidence`), then the 4.1 table `| 外部 # | 標題 | Verdict |
   Claude evidence | 備註 |`, with strict-liability passthroughs labelled.
8. `## Action Items` — `### Must Fix（合併前必修）`, `### Should Fix（強烈建議）`,
   `### Nice to Have（可選優化）`, `### 參考用` listing F numbers with their caps; refuted items
   read 「<seat> 擔心 X → 驗證於 file:line 找到 Y → 使用者自行判斷」, never "the seat was wrong".
9. `## 審查工具比較` — `### 誰抓到` (one row per 發現總覽 group, one column per delivering seat
   named `<seat>（<observed model>）`, cells `✅ HIGH`, `✅ HIGH→MEDIUM`, `✅ HIGH（REFUTED）` or `—`,
   last column `✅ 採納（<最終建議>）` / `❌ 不採納（<理由>）`; failed seats in one line below);
   `### 各席位短評` (2–4 lines per seat: groups caught and unique confirmed ones, refuted or
   downgraded counts, Must/Should it missed, one observation from this round, cost or
   `UNAVAILABLE`); `### 交叉驗證統計` (overlap rate, 4.1 verdict counts, adversarial unique
   confirmed groups or `N-A（本輪沒選對抗軸）`, and a note when verifier and verified seat ran the
   same model).
10. `## 沒做的部分（結案對帳）` — every failed seat or tool, conditional step not run, missing
    evidence, unverified premise, `conventions_docs 缺檔：<path>`, `worktree_dirty` caveat; each
    with PASS / FAIL / N-A and the reason; 「無」 when empty.
11. `## 這次審查範圍` — merge the reviewers' own sections (`references/review-dispatch-principles.md`
    「合併與揭露」): standards applied, related but not applied, insufficient evidence, not done,
    and the baseline (「底線：已完成」 or 「底線未完成：<原因>」; a language reviewer that stopped,
    never returned or answered 方法組未載入 means incomplete). Add 推薦但未選 rows and how to rerun
    them (invoke again naming the seat), replies that arrived after dispatch, OPEN_QUESTION
    counts, and the three 4.9 counts.

Reviewer names are seat names; models are listed separately. Requested and observed models are
kept apart; an unknown observed model is `UNAVAILABLE`, never filled from frontmatter.

## Step 6: Publish

1. Re-read versions. PR: `gh pr view <URL> --json headRefOid,baseRefOid,commits`; same head →
   `CURRENT`; old head among the PR's commits → `NEW_COMMITS` (list them); otherwise
   `HISTORY_REWRITE`; unreadable → `UNKNOWN`. Local: compare `git rev-parse HEAD` with the
   prepared `head`. This only fills the continuity line; it does not trigger a re-review.
2. `mkdir -p "<reports>/<repo-dir>"` and write the draft with `write_file` (absolute path, so
   expand `<reports>` first): `pr-<N>-review.audit.draft.md` or `local-<head[:12]>-review.audit.draft.md`.
   Never under a review root. `<reports>` is outside the sandbox's writable directories by
   default: when `mkdir` fails with `Operation not permitted`, rerun it with the sandbox disabled
   (SKILL.md, State directory).
3. Publish:

   ```bash
   uv run --script "$S/pr-review-report-projection.py" "<dir>/<stem>.audit.draft.md" "<dir>/<stem>.audit.md" "<dir>/<stem>.md"
   ```

   Sets: `<dir>` = `<reports>/<repo-dir>/sets`, `<stem>` = `set-<stable_id>-review`. Exit 0
   consumes the draft and writes both files (an existing set pair is kept as `*.bak.md`). Exit 1
   ends in `ValueError: <reason>` and restores the draft: fix the draft, rerun. Exit 1 with a
   stdout line `"reason_codes": ["STATE_NOT_WRITABLE"]` means the sandbox refused the reports
   directory (draft untouched): rerun the same command with the sandbox disabled. Never write the
   `.audit.md` or `.md` yourself. An interrupted run recovers when rerun with the same arguments.
4. Show the content of `<stem>.md` in the conversation with both paths. Do not git-add or commit.
