<!-- Adapted from samber/cc-skills-golang skills/golang-database & golang-safety (MIT). -->

# golang-database-and-resources

Go 的資料庫存取、連線與檔案資源釋放，以及熱路徑配置檢查。

## 適用

角色：`language-reviewer`。改動含 `database/sql`、`sqlx`、`pgx`、HTTP response body、檔案／socket 資源生命週期，或在迴圈／HTTP handler 熱路徑中做編譯、序列化或查詢。

## 檢查項（CRITICAL）

- **`sql.Rows` 未關閉或誤用 `Query`**：`db.Query`／`QueryContext` 回傳的 `rows` 未在檢查 `err` 後立即 `defer rows.Close()`，或對 `INSERT`/`UPDATE`/`DELETE` 誤用 `Query` 而非 `Exec`，會洩漏資料庫連線直到 pool 耗盡。

## 檢查項（HIGH）

- **漏檢查 `rows.Err()`**：`for rows.Next()` 結束後未檢查 `rows.Err()`，會靜默吞掉中途網路斷線或掃描錯誤。
- **`http.Response.Body` 未關閉**：HTTP client 收到非 nil `resp` 後未 `defer resp.Body.Close()`（需要連線池重用時須先 drain 剩餘 body）。
- **`defer` 寫在迴圈內**：`defer` 在函式結束時才執行，迴圈內開啟檔案、連線或鎖會堆積到函式返回；應抽出每筆處理的 helper 函式或閉包。
- **Transaction 與 Context 遺漏**：`BeginTx` 後未 `defer tx.Rollback()` 確保錯誤／panic 時回滾；DB 呼叫未用 `*Context` 變體（`QueryContext`／`ExecContext`）導致 client 取消後查詢仍續跑。

## 檢查項（MEDIUM）

- **`sql.ErrNoRows` 未明確區分**：以 `errors.Is(err, sql.ErrNoRows)` 區分查無資料與真實錯誤。
- **熱路徑重複工作**：`regexp.MustCompile` 寫在 handler 或迴圈內（應移至 package 層級變數）；迴圈內 N+1 資料庫查詢或熱路徑重複 `json.Marshal` 造成 GC 壓力。
- **未設連線池參數**：新建 `sql.DB` 連線池未依負載設 `SetMaxOpenConns`／`SetMaxIdleConns`／`SetConnMaxLifetime`（僅在新建連線池初始化處提醒）。
