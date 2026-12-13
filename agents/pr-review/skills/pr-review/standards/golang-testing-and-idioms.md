<!-- Adapted from samber/cc-skills-golang skills/golang-testing & GOLANG-AI-DRIVEN-REVIEW.md (MIT). -->

# golang-testing-and-idioms

Go 測試正確性、慣用寫法與介面設計。純排版（`gofmt`／`goimports` 可自動處理）不報。

## 適用

角色：`language-reviewer`。改動含 `*_test.go` 或 Go 公開型別、interface、`init()` 與套件結構。

## 檢查項（HIGH）

- **Testify `assert`/`require` scope 外洩至 subtest**：在父測試建立 `is := assert.New(t)` 並於 `t.Run` 閉包內重用，會讓失敗掛在父測試頭上、失敗的 subtest 仍顯示 `PASS`；每個 `t.Run` 須用自己的 `t` 建立實例。
- **測試依賴隨機或共享狀態**：依賴 Go map 迭代順序、測試執行順序或未隔離的全域狀態造成 flaky test；併發測試應能通過 `go test -race`。

## 檢查項（MEDIUM）

- **Table-driven 與測試輔助**：多情境測試使用具名 `t.Run(tt.name, ...)`；自訂 helper 呼叫 `t.Helper()` 讓失敗行號指回呼叫處；清理資源用 `t.Cleanup()`；整合測試與單元測試以 build tag（如 `//go:build integration`）區隔。
- **測試驗證行為而非實作細節**：斷言公開契約與可觀察行為，不把測試綁死在內部細節上；含 goroutine 的套件優先確認無 goroutine 洩漏（例如 `goleak` 或 `testing/synctest`）。
- **介面與初始化慣例**：消費端定義小 interface（accept interfaces, return structs）；避免多個跨檔案 `init()` 互相依賴執行順序（改用顯式 constructor）。
- **只報對可讀性或 API 有實質影響的命名與文件**：匯出符號命名會誤導呼叫端時才提醒，不為純風格偏好發 finding。
