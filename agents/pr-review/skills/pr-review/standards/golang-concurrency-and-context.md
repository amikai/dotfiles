<!-- Adapted from samber/cc-skills-golang (MIT) and mr-watcher checks (cache-writers, blocking-wait-in-loop). -->

# golang-concurrency-and-context

Go 的 goroutine 生命週期、channel 所有權、同步原語、context 傳遞、記憶體快取寫入端失效，以及請求迴圈內同步阻塞檢查。

## 適用

角色：`language-reviewer`。改動含 `go func`、`chan`、`select`、`sync.*`、`errgroup`、`context.Context`、in-memory cache／session store，或在請求處理迴圈內執行同步 RPC／HTTP／等待。

## 致命並行與快取一致缺陷（CRITICAL）

- **未同步的 map 併發讀寫**：Go runtime 會直接 fatal crash（`recover()` 無法攔截）；共享 map 必須以 `sync.Mutex`／`sync.RWMutex` 保護或改用 `sync.Map`。
- **複製 `sync` 型別**：透過 value receiver 或傳值複製 `sync.Mutex`、`RWMutex`、`WaitGroup`、`Once`、`Cond`、`Map`、`Pool`，靜默破壞同步保護。
- **`wg.Add(1)` 寫在 goroutine 內部**：與 `wg.Wait()` 競態導致提早返回；須在啟動 `go` 之前呼叫（或 Go 1.25+ 使用 `wg.Go`）。
- **對已關閉 channel 寫入／接收端關閉 channel**：只有 sender 擁有並關閉 channel；多 sender 須以 `WaitGroup` 或 `sync.Once` 協調。
- **`recover()` 跨 goroutine 無效**：父 goroutine 的 `defer recover()` 抓不到子 goroutine 的 panic，子 goroutine 須自行 recover。
- **新快取／session store 漏清既有寫入端（cache-writers）**：diff 新增以憑證、設定、裝置或資料紀錄衍生的快取（map、`sync.Map`、LRU、檔案）時，反查全 repo 所有會修改來源狀態的既有寫入端（setters、update handlers、routes）；只要任一寫入端更新了來源卻未清除或刷新快取，且會導致舊憑證仍通過驗證或回傳過期錯誤狀態，即報 CRITICAL／HIGH。

## Goroutine 洩漏、Context 與請求阻塞（HIGH）

- **沒有退出路徑的 goroutine**：`go func()` 缺少 `ctx.Done()`、done channel 或等待機制，或 `select` 漏監聽 `ctx.Done()`，導致請求結束後 goroutine 永久洩漏。
- **Busy loop 與誤用 `break`**：`for` 內 `select` 帶空的 `default` 空轉燒 CPU；已關閉 channel 留在 `select` 內未設為 `nil` 導致無限觸發零值；`for` 內 `select`/`switch` 用裸 `break` 只跳出 `select` 而未跳出迴圈。
- **Context 斷鏈與資源洩漏**：在請求路徑中改用 `context.Background()` 切斷取消與 deadline；`WithCancel`／`WithTimeout`／`WithDeadline` 漏呼叫 `defer cancel()`；將 `ctx` 存進 struct 欄位；背景工作需存活超過 HTTP request 卻直接傳 `r.Context()`（Go 1.21+ 應用 `context.WithoutCancel`）。
- **請求迴圈內逐筆同步等待（blocking-wait-in-loop）**：迴圈筆數來自請求 body 或資料集合、迴圈內逐筆同步等待外部呼叫（RPC、HTTP、ack wait）時，查出三個數字：單次 timeout、路徑接受的最大筆數、以及是否阻塞在呼叫端等待的請求內。若最壞情況（`筆數 × 單次 timeout`）超過樹內既有的 `WriteTimeout`、client/proxy timeout 或測試 deadline，報 HIGH；若樹內沒有上限依據，改走 `change-integrity` 第 5 段確認邊界。
- **持鎖跨 I/O 或 `RWMutex` 升級死鎖**：持鎖進行網路／磁碟 I/O，或在 `RLock` 內嘗試呼叫 `Lock`。

## 效能與限流提醒（MEDIUM）

- **Hot loop 內使用 `time.After`**：每次迴圈配置新 timer 造成壓力；長迴圈改用 `time.NewTimer` 搭配 `Reset`。
- **無上限開 goroutine**：批次任務依輸入量無限開 goroutine；改用 `errgroup.SetLimit(n)` 或有界 semaphore。
- **Channel 傳遞可變指標**：透過 channel 傳遞指標形成隱形共享記憶體，應傳值或不可變資料；函式簽名優先標明方向（`chan<-`／`<-chan`）。
