<!-- Adapted from samber/cc-skills-golang skills/golang-security (MIT). -->

# golang-security

Go 程式碼的安全檢查。安全類 finding 的最終嚴重度須配合 `references/severity-calibration.md` 四格事實與矩陣校準；硬編金鑰不在本檔定義（見必套 `standards/must-report.md`）。

## 適用

角色：`language-reviewer`。改動碰到 SQL、`os/exec`、檔案路徑、`net/http`、TLS、加密／隨機數、HTML 模板、認證授權或外部輸入。路徑 `auth`、`api`、`handler`、`middleware`、`db`、`crypto` 先列候選，語意相關即套用。

## 檢查項（CRITICAL）

- **SQL Injection**：用 `fmt.Sprintf` 或字串串接把外部輸入拼進 SQL（包含動態 `ORDER BY` 欄位名未經白名單驗證）；一律改用參數化 placeholder。
- **Command Injection**：使用 `exec.Command("sh", "-c", ...)` 或將未驗證輸入拼進 shell 參數。
- **Path Traversal**：`filepath.Join(base, userInput)` 會解析 `..` 但**不會限制結果留在 `base` 內**；Go 1.24+ 用 `os.OpenRoot(base)`，舊版須驗證 `filepath.IsLocal` 與 `filepath.Rel` 不以 `..` 開頭。

## 檢查項（HIGH）

- **HTTP Client／Server 缺 timeout 與 body 上限**：直接用 `http.Get`／`http.DefaultClient`（無 timeout）；`http.Server` 缺少 `ReadHeaderTimeout`／`ReadTimeout`／`WriteTimeout`／`IdleTimeout`；讀取外部 request body 未用 `http.MaxBytesReader` 限制大小。
- **TLS 與密碼學誤用**：設定 `InsecureSkipVerify: true`；安全用途使用 MD5／SHA1 或自製加密；用 `math/rand` 產生 token／session／金鑰（改用 `crypto/rand`）；密碼未以 Argon2id 或 bcrypt 雜湊。
- **XSS 與模板誤用**：輸出 HTML 時誤用 `text/template` 而非 `html/template`。
- **授權與錯誤資訊洩漏**：特權操作漏驗授權、JWT 未驗演算法／過期時間；將內部錯誤細節、stack trace 或 DB schema 直接回傳給 client，或將憑證／token 寫入 log。
