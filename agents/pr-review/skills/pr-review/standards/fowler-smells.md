# fowler-smells

diff 看得到的 12 種 code smell，名稱與修法取自 Martin Fowler《Refactoring》第二版第 3 章（Bad Smells in Code），比對對象是本次 diff。

本檔是下列主題的唯一正本，其他標準提到時只寫指向本檔的引用：Shotgun Surgery、Divergent Change、Speculative Generality（含原 `pr-review-baseline-design-decay` 的過早抽象三形態：沒 caller 的假抽象、單一實作的 seam、只做轉發的 wrapper）、Duplicated Code（含原 `pr-review-baseline-reuse` 重複既有功能的新函式、原 `pr-review-baseline-quality` 的複製貼上微調）、Primitive Obsession。Feature Envy、Message Chains 也只在這裡定義。

## 適用

由 `/pr-review` 派出時必套：派工 prompt 寫「由 /pr-review 派出」就套用，不論語言與改動內容。其他入口派工沒有這行，不套。

## 約束規則（每一條 smell finding 都適用）

1. **repo 規範優先。** 被審 repo 有文件化的規範（`CLAUDE.md`、`AGENTS.md`、project rules、ADR、`CONTRIBUTING`、lint 設定裡寫明的規則）時，規範覆蓋 smell。repo 明文認可的寫法不報，即使它長得像本檔的某個 smell；例如規範要求用 facade 包第三方 SDK（像 Middle Man）、要求 DTO 只用 primitive 欄位（像 Primitive Obsession）。規範讀法照 `project-conventions`，包括「防本 PR 自改規則開脫」：同一個 PR 新增的放寬條款不能拿來豁免它自己。
2. **一律是判斷題。** 每條 smell finding 的標題寫成「可能的 <Smell>」（例如「可能的 Feature Envy」），附 `path:line` 並引用觸發它的 diff hunk 原文，寫出為什麼像這個 smell、為什麼不是下方列的例外。工具已經強制的不報：先看 repo 的 linter、formatter、type checker、重複碼偵測（例如 jscpd）設定與 CI；它們會擋的問題交給它們。
3. **嚴重度上限。** smell finding 最高 Should Fix。預設 Nice to Have；只有本次 diff 已經付出具體代價（例如同一個修改得在重複的幾份各改一次、重複的幾份已經改得不一致）才給 Should Fix。同一處同時違反 repo 的文件化規範時，照該規範（或負責該規範的標準）的嚴重度，不受本條上限限制。
4. **只看本次 diff。** smell 必須是本次 diff 新增或加重的；既有 smell 沒被本次改動加重就不報。宣稱「散落」「重複」「到處都是」這類跨檔 finding 前照 `finding-discipline` 先搜再報，附搜尋證據。
5. **合併。** 同一段 hunk 命中多個 smell 時合併成一筆，用最能指出修法的那個名稱。

## 12 種 smell（是什麼 → 怎麼修）

1. **Mysterious Name** — 新增的函式、變數、型別、模組或欄位名稱讀不出它做什麼、代表什麼；或同一個概念在本次 diff 換了另一個名字。→ Change Function Declaration、Rename Variable、Rename Field；想不出好名字通常代表職責還沒想清楚，建議先釐清它負責什麼再命名。不報：符合 repo 命名慣例的名稱；迴圈索引這類慣用短名。
2. **Duplicated Code** — 同一段邏輯在 diff 內出現兩次以上，或 diff 新增的函式、區塊重做了 repo 裡已經有的功能（只差變數名、常數或幾行微調也算）。偵測：從新程式挑一段少見的字面片段（錯誤訊息、格式字串、少見的預設值或常數）用 grep 搜整個 repo；語意搜尋容易漏掉「早就有人寫過一份」的複製品，字面比對反而準。→ Extract Function、Slide Statements 後合併、Pull Up Method；repo 已有那份就改用既有那份並附它的位置。共用的成本比這個 PR 還大時照 `pr-review-baseline-reuse` 第 6 項處理。不報：分屬不同 bounded context 的相似程式（`design-and-maintainability` 的誤報護欄）；測試裡為了可讀刻意展開的準備區塊。
3. **Feature Envy** — 新函式讀另一個模組或物件的資料比讀自己的多，一路取對方欄位來計算。→ Move Function 把它搬到資料所在處；只有一段嫉妒時先 Extract Function 再只搬那段。不報：Strategy、Visitor 這類刻意把行為與資料分開的模式；repo 規範要求的分層（例如規定由 service 層讀 entity）。
4. **Data Clumps** — 同一組資料（例如 start／end、host／port／protocol、lat／lng）在多個參數列、欄位或呼叫點一起出現。檢驗：拿掉其中一個，其他幾個還有沒有意義；沒有就是一團。→ Introduce Parameter Object 或 Extract Class，再看有沒有行為能一起搬進新型別。
5. **Primitive Obsession** — 用 primitive（string、int、裸 dict）表示有自己規則的領域概念：金額、電話、email、ID、單位、狀態；或用字串、整數旗標當型別碼。→ Replace Primitive with Object、Replace Type Code with Subclasses，或引入 enum、string union、branded type。repo 已有對應的常數、enum 或 branded type 卻沒用，屬 `pr-review-baseline-quality` 第 5 項（改用既有型別），不在這裡重報。不報：系統邊界上的 DTO、序列化 payload、API wire format。
6. **Repeated Switches** — 同一個條件分派（switch、if-else 鏈、對同一型別碼的 match）在多處重複，新增一種情況就得改每一處。diff 訊號：本次為了加一個 case 改了兩處以上的同一種分派。→ Replace Conditional with Polymorphism，或收成一張 lookup table、一個分派點。不報：對封閉的外部 enum 或 wire format 的 switch；只出現一處的 switch。
7. **Shotgun Surgery** — 一個邏輯改動逼得要在許多不相關的檔案或模組各改一點（超過 3 個不相關檔案是訊號），代表某個決策散落在 codebase 各處。→ Move Function、Move Field 把這個決策收到一處；必要時 Combine Functions into Class，或 Inline Function／Inline Class 把散掉的邏輯合回來。不報：同一個 bounded context 裡的協調修改；機械式改名或 codemod 產生的批次改動。
8. **Divergent Change** — 同一個模組或類別在本次 diff 因為多個不相關的理由被改（例如一個 `UserService` 同時改了計費、通知與個人資料邏輯）。→ Split Phase、Extract Class、Move Function，把不同的變更理由拆到不同模組。它和 Shotgun Surgery 方向相反：這裡是一處承受多種變化，那裡是一種變化散到多處。
9. **Speculative Generality** — 為 spec 沒要求的需求預先加的抽象、參數、hook、防禦性檢查或 fallback。過早抽象有三種形態，前兩種在這裡判，第三種見 Middle Man：
   - **沒 caller 的假抽象**：寫來應付未來、目前沒有任何 caller 用到。→ 刪掉或 inline 回去，等真有需求再加（Collapse Hierarchy、Inline Function、Inline Class、Remove Dead Code，用 Change Function Declaration 刪掉沒人傳的參數）。
   - **單一實作的 seam**：新加的 interface、adapter、plugin point 目前只有一個實作，也沒有具體跡象要加第二個；「未來會多幾家」的預測沒有具體 caller 支持，就是假設性 seam。判準：有兩個獨立實作才算真 seam。→ 拿掉介面，直接用那個實作。
   預設 Nice to Have。不報：spec 明確要求 extensibility、multi-vendor 或 extension point。安全、隱私的防禦性檢查照 `must-report` 與安全標準判斷，不在這裡當成多餘。
10. **Message Chains** — 新增的 `a.getB().getC().doD()` 這類鏈式導航，呼叫端依賴整條物件結構，中間任何一層改了就壞。→ Hide Delegate；或 Extract Function 抽出使用這條鏈的那段，再 Move Function 往鏈的下游推。不報：fluent API、builder、query builder 這類設計上就是鏈式的介面；用 optional chaining 讀巢狀資料。
11. **Middle Man** — 新加的 wrapper class、helper、adapter 或 service 大部分方法只把呼叫轉給另一個物件。刪除測試：想像把它刪掉——複雜度跟著消失，它就是只做轉發、沒有存在價值；複雜度會轉到 N 個 caller 身上，它就有槓桿，保留。→ Remove Middle Man、Inline Function，讓呼叫端直接用真正的對象。例外（保留）：它集中處理了 3 種以上的邊界情況（i18n、空值、特殊字元之類），讓 caller 不用各自處理；或 repo 規範要求用它隔離第三方依賴。預設 Nice to Have。
12. **Refused Bequest** — 子類別或實作只用到父類別、介面的一小部分，或把繼承來的方法覆寫成丟例外、no-op。→ 只是用不到某些繼承來的資料或方法時通常無害，不報；拒絕的是介面本身（呼叫端把它當父型別用就會出錯，違反 LSP）才報，用 Replace Subclass with Delegate 或 Replace Superclass with Delegate 改成組合。

## 輸出形狀

```text
[Nice to Have | Should Fix] 可能的 <Smell>：<一句說明>
File: <path:line>
Hunk: <觸發它的 diff 原文片段>
為什麼像：<對照上面的定義>
為什麼不是例外：<查過的 repo 規範與工具設定；沒有就寫「無」>
修法：<重構手法與具體做法>
```
