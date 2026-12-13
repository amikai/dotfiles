<!-- Adapted from GGGODLIN/gggodlin-cc-harness review-standards/pr-review-baseline-design-decay.md (MIT). -->

# pr-review-baseline-design-decay

`/pr-review` 的跨面向基準清單之一（Design Decay）。共通說明見 `pr-review-baseline-reuse`。文中的 Step 2.7、Step 2.9 指 `/pr-review` 的步驟。

## 適用

由 `/pr-review` 派出時必套：派工 prompt 寫「由 /pr-review 派出」就套用，不論語言與改動內容。其他入口派工沒有這行，不套。

## 檢查項（Design Decay）

Language-agnostic maintainability decay **visible in the diff**. The full architectural sweep belongs to `code-reviewer` (whole-feature scope) and Step 2.9 blast radius — here, flag only what the diff itself reveals. Apply Step 2.7 search-proof before claiming "scattered" / "circular".

1. Divergent Change：見 `standards/fowler-smells.md`。
2. Shotgun Surgery：見 `standards/fowler-smells.md`。
3. **Inappropriate Intimacy** — two classes reach into each other's internal state. (Feature Envy：見 `standards/fowler-smells.md`。)
4. **Wrong-direction dependency** — a new import making high-level/domain code depend directly on low-level infrastructure (DB driver, HTTP client) instead of an abstraction; or a new circular import.
5. Law of Demeter chains：見 `standards/fowler-smells.md` 的 Message Chains。
6. **Anemic drift** — new business logic added to a service layer while the domain object it concerns stays a getter/setter data bag; or new code/names diverging from the term the business uses for the concept.
7. Speculative Generality（沒 caller 的假抽象）：見 `standards/fowler-smells.md`。
8. Pass-through abstraction（deletion test）：見 `standards/fowler-smells.md` 的 Middle Man。
9. One-instance seam：見 `standards/fowler-smells.md` 的 Speculative Generality。
10. **Concept-count test（假 refactor）** — PR 自稱 refactor / simplification 時：數 reader 要同時 hold 的概念數（分支 / mode / layer / 中介物）改前 vs 改後。概念數沒降、只是搬位置 = relocate not reduce → Nice / 參考用，並指出真正能讓整條 branch / mode / layer 消失的重構方向。與 `fowler-smells` 的過早抽象三形態（Speculative Generality、Middle Man）互補：那三種抓過早「加」抽象，這條抓無效「改」抽象。
11. **File-size vs diff-size** — diff 小不代表結構健康：判 resulting file，一個 +40 行的 diff 也可能把檔案推過健康邊界（~1000 行 total 是警訊線）。改後檔案明顯過大 → 建議 decompose-then-add，不是先塞再說。（absorbed from addyosmani/agent-skills code-review-and-quality, 2026-07-11; item 10 同源）

(Parameter sprawl and leaky abstractions are already covered by the `pr-review-baseline-quality` group; copy-paste, stringly-typed primitives and the smells pointed to above by `fowler-smells` — don't double-report.)
