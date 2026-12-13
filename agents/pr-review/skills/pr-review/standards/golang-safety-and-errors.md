<!-- Adapted from samber/cc-skills-golang (MIT) and mr-watcher review bar rules. -->

# golang-safety-and-errors

Go 的空值安全、數值與型別防呆、錯誤處理鏈，以及對第三方套件語意假設的查證。嚴重度照下列標註。

## 適用

角色：`language-reviewer`。改動含 `**/*.go` 的指標、interface、slice／map 操作、數值轉型、錯誤處理或第三方套件呼叫。

## 檢查項（CRITICAL）

- **Typed-nil interface 陷阱**：函式回傳 interface（含 `error`）時回傳帶型別的 nil 指標（如 `var err *MyError; return err`），呼叫端 `err != nil` 會誤判為真甚至 panic；無錯誤／空值路徑明確 `return nil`。
- **Nil panic 與不安全斷言**：寫入未初始化的 nil map、未檢查 `err` 就 dereference 回傳指標、未帶 comma-ok 的型別斷言 `v := x.(T)`（reflection 在 Go 1.25+ 優先 `reflect.TypeAssert[T]`）、未防零值的整數除法。
- **靜默吞掉錯誤與 `:=` shadowing `err`**：用 `_` 丟棄 error、不檢查 `json.Unmarshal`／`Close` 等關鍵錯誤，或在內層區塊用 `:=` 遮蔽外層 `err` 導致外層回傳 `nil`。
- **`http.Error(...)` 後漏掉 `return`**：寫完錯誤回應後繼續執行後續邏輯或重複寫入 response。
- **靜默整數截斷**：未檢查邊界就窄化轉型（如 `int32(bigInt64)`、`int8(n)`）導致靜默 wraparound。

## 檢查項（HIGH）

- **錯誤鏈斷裂與不安全比對**：內部包裝用 `fmt.Errorf("...: %w", err)`（非 `%v`）；比對錯誤用 `errors.Is`／`errors.As`（Go 1.26+ 可用 `errors.AsType[T]`），不用 `==` 或直接轉型。
- **Slice `append` 共用底層陣列**：從既有 slice 切出 subslice 後 `append` 覆寫原資料；須用 full slice expression `s[:n:n]` 或 `slices.Clone`；匯出函式回傳內部 slice／map 時避免讓呼叫端直接改壞內部狀態。
- **`time.Time` 用 `==` 比較**：含 monotonic clock 導致同一時間點比對失敗，改用 `.Equal()`。
- **`strings.Trim` 誤當子字串**：`strings.Trim` 移除的是字元集合而非前／後綴，移除固定字串應用 `TrimPrefix`／`TrimSuffix`。
- **`log.Fatal`／`os.Exit` 跳過 `defer`**：在已註冊 cleanup `defer` 的函式內直接終止行程，導致檔案關閉或暫存清理未執行。
- **註解或程式假設第三方套件／標準庫語意（須查原始碼）**：當邏輯依賴某個套件的保證（例如某 client timeout 是否涵蓋 handshake、重試條件、是否 thread-safe），不可只信註解或記憶，須直接讀 `go env GOMODCACHE` 或 `vendor/` 裡的實際原始碼驗證。

## 檢查項（MEDIUM）

- **Single handling rule**：錯誤要嘛記錄／處理，要嘛包裝後回傳，不要同時 log 又 return 造成重複雜訊；不要用 `panic` 處理可預期的業務錯誤。
- **`iota` 零值歧義**：列舉從 `0` 開始未保留 `Unknown`／未設定哨兵，導致零值結構與有效狀態混淆。
- **JSON 陷阱**：未匯出欄位加上 `json:` tag 會被靜默忽略；unmarshal 進 `any`/`map[string]any` 數字會變成 `float64`（大整數失真）。
- **無條件 `fallthrough`**：`switch` 使用 `fallthrough` 不檢查下一個 `case` 條件。
- **UTF-8 切片**：對含多字節字元的字串直接以 `len()` 或 `s[:n]` 切片截斷（改用 `utf8.RuneCountInString`／`[]rune`）。
