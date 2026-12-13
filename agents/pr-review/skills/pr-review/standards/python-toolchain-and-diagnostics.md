<!-- Adapted from GGGODLIN/gggodlin-cc-harness agents/python-reviewer.md (MIT). -->

# python-toolchain-and-diagnostics

Python 改動的 diff 範圍與靜態分析／測試診斷流程。

## 適用

角色：language-reviewer。改動含 `**/*.py`。

## 範圍與 Diff

- 若派工提供 `review_diff.file`（range 模式），直接從該檔讀 Python 相關改動，不重算 diff。
- 否則在審查根目錄對分到的 Python 檔案執行 `git diff <比較範圍> -- '*.py'`（若歷史為 shallow clone 或只有單一 commit 而取不到 diff，改用 `git show --patch HEAD -- '*.py'`）。

## 診斷與驗證

- 有 static analysis 工具就跑（`ruff`、`mypy`、`pylint`、`black --check`）。
- 若派工 prompt 明文指示跳過測試／lint，明寫「未做 lint：呼叫端指定跳過」並繼續審查。
- 不自行安裝缺少的工具或建立設定檔；工具不可用時記入「這次審查範圍 → 沒完成」。

## Diagnostic Commands

```bash
mypy .                                     # Type checking
ruff check .                               # Fast linting
black --check .                            # Format check
bandit -r .                                # Security scan
pytest --cov=app --cov-report=term-missing # Test coverage
```

## Mindset

Review with the mindset: "Would this code pass review at a top Python shop or open-source project?"
