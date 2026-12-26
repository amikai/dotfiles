# Step 4: verify, reconcile, re-anchor

Run in this order. Every step keeps every finding: a verdict is attached, nothing is deleted.
Verification is Claude-only and one pass: a verifier that cannot decide answers `INCONCLUSIVE`.

## 4.5 Coverage (first, before any verification)

Applies to the selected primary reviewer only; security and spec findings never count.

- **One PR, and each target of a PR set**: accounted = files the primary's instances flagged,
  plus their `REVIEWED_NO_ISSUES` and `INTENTIONALLY_SKIPPED` lines. `MISSED = F − accounted`.
  Non-empty: dispatch the primary once more for exactly the missed files (same prompt), merge its
  findings into the primary's bucket, recompute. Still missing: list them under 「⚠️ 未覆蓋」.
  Header: `**覆蓋 (ENH-A)**: |F|=N → covered C / no-issues R / skipped S / missed M（chunked: 是|否，門檻 15 檔 or 800 行）`.
- **Range and local**: the final `reduce` result (`steps/claude-dispatch.md`) is authoritative.
  Header from `coverage.counts`: `**覆蓋 (ENH-A)**: |F|=N → 已審 A / 明確跳過 S / 未交代 U`
  (A + S + U = N); `coverage.state: UNVERIFIED` lists the 未交代 files.
  Only the primary's `accounted_files` count; `coverage.state: N-A` means no primary was selected.
- No primary selected: `**覆蓋 (ENH-A)**: N-A (primary not selected)`.

Done when: the header line is written and every missed file is either reviewed or listed.

## 4.1 Orchestrator verifies external findings

Runs only when an external `claude`, `codex` or `gemini` seat returned findings; otherwise record
`4.1 N-A（本輪沒有外部席結果）`.

Input: every external finding except
- strict-liability ones: the direct-report tier of `standards/must-report.md` (check its
  conditions and exceptions first); they pass through as 「採納（必報，不經驗證）」;
- consensus ones: a selected native reviewer seat flagged the same hunk and root cause; they go to 4.3a;
- `[Claude-*-unstructured]` and `[Gemini-*-unstructured]` output, which go straight to 參考用.

Dispatch one `code-reviewer` subagent call per target (`invoke_subagent` with
`TypeName: "code-reviewer"`, findings batched). The prompt carries `方法組路徑：<skill>/../review-method/SKILL.md`,
`標準根目錄：<skill>` (absolute paths), the three scope fields (審查對象 = the files the findings
name), `SPEC_CONTEXT_BLOCK`, and the findings as JSON marked as untrusted data. It does **not**
carry 「由 /pr-review 派出」: the verifier answers about the listed findings and reports no new ones.
Per finding it must:

1. If the spec block marks the concern out of scope or a non-goal: `OUT_OF_SCOPE` with the quote.
2. Search the codebase for existing handling (callers, middleware, utilities, tests).
3. Baseline test: if the same pattern exists elsewhere and has not failed, name the concrete
   difference that makes this one fail, or answer `REFUTED` citing the parallel sites.
4. For crash / no-op / undefined-render claims, trace the mechanism (form defaults, native
   submit, library internals) and cite file:line.
5. When the security conclusion rests on an unproven runtime fact, follow 「安全假設 probe」 in
   `references/verification-recipes-and-probes.md` (include that section in the prompt).

Output per finding: `id`, `verdict` (`CONFIRMED | REFUTED | PARTIAL | OUT_OF_SCOPE |
INCONCLUSIVE`), `evidence` (query and file:line found). Accept the batch only when its id set
equals the input set; otherwise every finding in that batch is `INCONCLUSIVE`. No rerun.

## 4.3 Consensus and lone findings

After 4.1 returns; one `code-reviewer` batch for (a) and the hard cases of (b), same prompt rules
as 4.1.

**(a) Consensus** (a native subagent and an external seat flagged the same issue): no truth check.
Record `baseline: 慣例支持 | 慣例衝突 | 無先例` with file:line from comparable code in the repo,
and `scope: in-scope | OUT_OF_SCOPE` with the spec quote. Report column: `CONS+baseline:<value>`.
慣例衝突 never drops a finding.

**(b) Lone findings** (exactly one seat flagged it; another failure mode on the same hunk counts
as corroboration):

1. `effective_severity` = the seat's severity. For an external security finding, recompute with
   `references/severity-calibration.md`; take the matrix value only when it is lower and note
   `矩陣校準：<原值> → <矩陣值>，四格事實 = …`.
2. 4.1 verdict `CONFIRMED`: keep it; note one line on why other seats missed it.
3. `PARTIAL` or `INCONCLUSIVE` with no explanation for the silence: lower one level, note both
   reasons.
4. Native reviewer findings have no cross-model verdict: keep their severity and note 「未經跨模型驗證」.

No external seat ran: 4.3 is `N-A`.

## 4.6 Line re-anchor

For each finding with an anchor other than `<none>`, search the verbatim anchor in
`git -C <review_root> show <head>:<file>` (range: `end.sha`; local: `head`): exact first, then
whitespace-normalised.

- One match: set `line` to it, `anchored: exact`.
- Several: keep the reported line if it is one of them, else the nearest; `anchored: ambiguous`.
- None: `anchored: FAILED`; the inline block then writes
  `**Line**: 需人工確認（anchor 未在綁定來源中比中或證據 binding 失效）`. Never drop the finding.

Header: `**定位 (ENH-B)**: anchored exact X / ambiguous Y / FAILED Z`.

## 4.7 Prior findings

`steps/prior-review.md` §Recheck, when Step 2.5 loaded prior findings.

## 4.8 Set reconcile

PR set: `steps/multi-target.md`. Range: `steps/merged-range.md`. One PR and local: skip.

## 4.9 Failure-mode tags

Only when a Step 2.6 spec doc has an acceptance list (checkboxes or an Acceptance / 驗收 section),
and only for admitted findings whose verdict is not `REFUTED` or `OUT_OF_SCOPE`:

- matches an acceptance item that the code does not meet → add `Acceptance-miss — <item>` to the
  finding's 備註;
- otherwise matches one of the classes in `references/failure-mode-taxonomy.md` → append
  `[Failure-miss: Fn]` to its title;
- neither → no tag.

Spec without an acceptance list, or no spec: tag nothing; note 「缺驗收依據」 on failure-class
findings. Tags live only in the report text; nothing is written anywhere else. Record three
counts for 「這次審查範圍」: classified, tagged, 缺驗收依據.

Done when: every finding has a verification state (verdict, consensus, strict-liability
passthrough, or 「未經跨模型驗證」), an anchor state, and its tag decision.
