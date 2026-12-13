<!-- Adapted from GGGODLIN/gggodlin-cc-harness (MIT), samber/cc-skills-golang (MIT), and mr-watcher. -->

# golang-toolchain-and-diagnostics

Go 改動的 diff 範圍、測試、`go vet`、`govulncheck` 與第三方原始碼查證流程。

## 適用

角色：language-reviewer。改動含 `**/*.go`、`**/go.mod` 或 `**/go.sum`。

## 範圍與 Diff

- 若派工提供 `review_diff.file`（range 模式），直接從該檔讀 Go 相關改動，不重算 diff。
- 否則在審查根目錄對分到的 Go 檔案執行 `git diff <比較範圍> -- '*.go' 'go.mod' 'go.sum'`（若歷史為 shallow clone 或只有單一 commit 而取不到 diff，改用 `git show --patch HEAD -- '*.go' 'go.mod' 'go.sum'`）。

## 診斷與驗證

執行測試與基本 `go vet`（若派工 prompt 明文指示跳過測試／lint，明寫「未做測試與 vet：呼叫端指定跳過」並繼續審查）：

1. 先確認 repo 既有的驗證入口與 module 邊界（`Makefile`、`mise.toml`、`go.work`、各改動檔所屬的 `go.mod` 與 CI 設定），不要在多模組 repo 根目錄盲跑 `./...`；沒有專案入口時，對改動所屬 module（大 repo 優先跑受影響 package）執行 `gotestsum`（含 `-race -vet=all`），沒裝 `gotestsum` 則改跑 `go test -count=1 -race -vet=all`。
2. 動到 `go.mod`／`go.sum` 或依賴安全面時，優先加跑 `govulncheck`。
3. 編譯、`-vet=all` 或 `-race` 失敗時，將輸出直接當實測證據回報（`CRITICAL`／`HIGH`），但仍繼續完成靜態審查，並把沒跑到的測試範圍記入「沒完成」。
4. 工具不存在或被 sandbox／網路限制擋住（例如 `govulncheck` 連不到 vuln DB）時，直接記進「這次審查範圍 → 沒完成」，不靜默跳過，也不自行安裝工具或建立設定檔。
5. 當改動依賴標準庫或第三方套件的特定語意（例如 timeout 範圍、執行緒安全、重試條件）時，直接讀 `go env GOMODCACHE` 或 `vendor/` 裡的原始碼確認，不憑記憶或註解下結論。
6. 不報 `gofmt` 可自動處理的純排版問題。

## Diagnostic Commands

```bash
gotestsum --format pkgname --format-hide-empty-pkg -- -count=1 -race -vet=all ./...  # Full go vet + race tests (fallback: go test -count=1 -race -vet=all ./...)
govulncheck ./...                                                                    # Reachable vulnerability scan (priority when go.mod/go.sum changed)
```

## Mindset

Review with the mindset: "Would this code hold up in production under concurrency, timeouts, and real failures?"
