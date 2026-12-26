<!-- Adapted from GGGODLIN/gggodlin-cc-harness agents/typescript-reviewer.md (MIT). -->

# typescript-toolchain-and-diagnostics

TypeScript／JavaScript 改動的 diff 範圍、合併前置檢查、型別與 lint 診斷，以及底線未完成時的處理。

## 適用

角色：language-reviewer。改動含 `**/*.ts`、`**/*.tsx`、`**/*.js`、`**/*.jsx`、`**/*.mjs` 或 `**/*.cjs`。

## 範圍與合併前置檢查

1. 若派工提供 `review_diff.file`（range 模式），直接從該檔讀 TS／JS 相關改動，不重算 diff。否則在審查根目錄執行 `git diff <比較範圍> -- '*.ts' '*.tsx' '*.js' '*.jsx' '*.mjs' '*.cjs'`（不寫死 `main`；shallow clone 或單一 commit 時改用 `git show --patch HEAD -- '*.ts' '*.tsx' '*.js' '*.jsx' '*.mjs' '*.cjs'`）。若完全取不到相關 TS／JS 改動，停審 TS／JS 並回報：`底線未完成：無法可靠建立審查範圍`。
2. 審查 PR 且可取得 metadata 時（例如 `gh pr view --json mergeStateStatus,statusCheckRollup`），先檢查合併狀態：
   - 必要檢查失敗或進行中 → 記 `底線未完成：CI 未通過或尚未完成`，繼續審查。
   - PR 有合併衝突或不可合併 → 記 `底線未完成：PR 有衝突或不可合併`，繼續審查。
   - 無法從現有環境確認合併狀態時，明說後繼續。

## 型別檢查與 Lint

3. 優先執行專案既有的 TypeScript 檢查指令（例如 `npm/pnpm/yarn/bun run typecheck`）。沒有定義 script 時，挑涵蓋改動檔的 `tsconfig`（不要盲用根目錄 `tsconfig.json`；project-reference 專案優先用不輸出檔案的 solution check 指令，否則用 `tsc --noEmit -p <relevant-config>`）。純 JavaScript 專案略過此步。
4. 先查 repo 的驗證文件、package scripts 與適用的 lint 配置，優先執行專案既有 lint 指令；只有配置時，依該配置與改動範圍選指令，不因全域裝有 ESLint 就跑通用指令：
   - 派工 prompt 明文指示跳過測試／lint → 明寫「未做 lint：呼叫端指定跳過」並繼續審查。
   - 確認 repo 沒有 lint 入口與配置 → 明寫「未做 lint：repo 未配置」並繼續審查。
5. 第 3、4 步沒過時先分清原因，兩種都繼續審查：
   - 環境跑不起來（沒裝依賴、找不到 `tsc` 或 linter、被 sandbox 擋住）→ 記 `底線未完成：<哪個檢查>無法執行（<原因>）`。這不是程式碼的問題，不寫成 finding。不得自行安裝依賴或 linter、建立配置，或把無法執行改稱未配置。
   - 檢查有跑但失敗 → 把輸出當實測證據。落在本次改動的錯誤寫成 finding；改動前就有的失敗只記進「沒完成」。

## 底線未完成的處理

第 2 至 5 步的「底線未完成」不停審：照常逐檔審查並產出 finding，把沒跑成的檢查與原因列入「這次審查範圍 → 沒完成」，不宣稱型別檢查或 lint 已通過。

只有第 1 步取不到改動時才停審 TS／JS：
- 單一 TS／JS 審查：第一行輸出 `底線未完成：<原因>`，接著寫「這次審查範圍」（「沒完成」列全部分到的檔），不產出 finding、通過或 no-issues 判定。
- 混寫多語言審查：在結果開頭標記 TS／JS 區塊 `底線未完成：<原因>`，將所有 TS／JS 檔列入「沒完成」，不對 TS／JS 給通過判定，其餘語言仍繼續完成審查，整份審查不得宣稱覆蓋底線已全部滿足。

## Diagnostic Commands

```bash
npm run typecheck --if-present       # Canonical TypeScript check when the project defines one
tsc --noEmit -p <relevant-config>    # Fallback type check for the tsconfig that owns the changed files
npm run lint                       # 僅限專案有定義；其他套件管理器依 repo 慣例
prettier --check .                  # Format check
npm audit                           # Dependency vulnerabilities (or yarn/pnpm/bun equivalent)
vitest run                          # Tests (Vitest)
jest --ci                           # Tests (Jest)
```

## Mindset

Review with the mindset: "Would this code pass review at a top TypeScript shop or well-maintained open-source project?"
