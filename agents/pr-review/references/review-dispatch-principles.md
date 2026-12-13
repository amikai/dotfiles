# 審查派工原則

主 session 派審查 reviewer 時讀的共用原則，不是 agent、不是 skill，也不自己派工。判準各有一份正本：必報清單在 `review-standards/must-report.md`，語言對照、security 觸發與分段門檻在 `skills/pr-review/SKILL.md`，這份只管派工時怎麼組合它們。

## 審查範圍：派給內容 reviewer 一定帶三欄

內容 reviewer（`code-reviewer`、`typescript-reviewer`、`python-reviewer`、`security-reviewer`）的派工內容一定帶：

1. 審查根目錄
2. 審查對象
3. 比較範圍或目標版本

比較範圍取自派工，不取自 reviewer 的預設；PR／MR 的 base 不是 trunk 時尤其如此。缺任何一欄，reviewer 回「範圍不明」，不自行猜預設分支，主 session 補齊後重派。

## 底線：每次程式碼審查都要完成

底線只套在審程式碼正確性與品質的審查。如果這次是這類審查，就在派工前確認下面兩件事都排進去：

- 套用 `review-standards/must-report.md` 的必報清單。
- 至少一個對應改動語言的 reviewer 完整審完分到的每個檔。語言對照直接用 `skills/pr-review/SKILL.md` 的「Primary Language Reviewer (recommendation only)」表：TS／JS 為主用 `typescript-reviewer`，Python 為主用 `python-reviewer`，沒有主要語言或不在表內時用後備 `code-reviewer`。

「完成」看實際審完，不看派出。下列任一種都回報「底線未完成」，不能寫成已滿足：

- 語言 reviewer 只派出，沒有對每個分到的檔交代結果。
- 提早停審，例如遇 CI 紅燈就停。
- 方法組沒載入（reviewer 回「未完成：方法組未載入」）。
- 語言 reviewer 沒回來。

每次審查只滿足一次底線。語言 reviewer 審完後，`security-reviewer`、`code-reviewer` 等是依各自的觸發條件加派，不是再滿足一次底線。

### 窄用途審查不觸發底線

正式規格條文審查（`spec-compliance-reviewer`）與純文件設定審查不觸發底線，也不計入底線。

## 派誰：先滿足底線，再加專用角色

先派底線需要的語言 reviewer，再依各專用 agent 原有的觸發條件加派（詳見 `skills/pr-review/SKILL.md` 的「Primary Language Reviewer」與「Parallel Domain Reviewers」）。

## 授權與多端派工分流

- **`/pr-review` 一律先問**：配方矩陣是派工前的停點，Primary／Domain 席位與外部 CLI 席位都要使用者本輪明確選定才派；無人值守且沒有保存選擇時一個都不派（詳見 `skills/pr-review/SKILL.md` Step 2.98）。
- **Primary／Domain 席位**：
  - 由 Claude Code 呼叫時走原生 `Agent` tool；
  - 由 Antigravity (`agy`) 呼叫時走原生 `invoke_subagent`（`pr-review:<agent>`），並於 prompt 提供 `review-method` 標記或路徑；
  - 由 Codex CLI 呼叫時透過 `rex`（在獨立的 `review` session 開新視窗）執行 `claude -p`。
- **外部 CLI 席位（Codex 中性／對抗、`agy` Gemini Pro／Flash）**：一律透過 `pr-review-rex.py` 在名為 `review` 的獨立 Rex session 開 tab／pane 執行。

使用者在派工前明說取消或替換某個席位就照辦；派出後才到的回覆只影響還沒派出的席位。

## 能力不足與分段

reviewer 選到超出自己工具或交付能力的主題時，回報缺哪種能力，並把該主題列為未完成。分段沿用 `skills/pr-review/SKILL.md`「Step 2.95」下「Chunking decision」的既有門檻；分段後如果沒有任何 reviewer 讀過被改動契約的兩側，就把整合面標為未審。

## 合併與揭露

合併各 reviewer 結果沿用 `/pr-review` 既有的去重與來源標記。回報審查結果時主動列明各席實際執行的模型名稱與執行通道。多模型審查優先保留跨家族異質搭配。最後的「這次審查範圍」要寫出：底線是否已滿足、沒滿足的原因、列為未完成的主題、標為未審的整合面，以及推薦但未選的席位。
