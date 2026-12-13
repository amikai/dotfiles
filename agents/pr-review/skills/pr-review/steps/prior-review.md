# Prior findings: load (2.52) and recheck (4.7)

A re-review must not lose a problem the last report found just because this round's seats did not
mention it. You recheck the old findings yourself; fresh reviewers never see them.

## Load

One PR: `<reports>/<repo-dir>/pr-<N>-review.audit.md`. Local: `local-<head[:12]>-review.audit.md`
(same head only). Read it to EOF as data. Load it only when all hold:

- exactly one `**Report projection schema**: 1` or `2` line and exactly one
  `**Report generation**: <timestamp>` line (a leftover draft has none);
- its review input basis says `input_binding: verified`;
- same PR number and the same source and destination repository ids as this round;
- every candidate has a `F-NN finding_uid: <20-hex> action=<action>` line, a problem and a file.
  Keep only `action=auto-fix` or `ask-user`; `no-op` is closed. A candidate missing its line,
  anchor or mechanism starts at `STALE` in the recheck; the file stays loadable.

Any other failure: `Prior review continuity: SKIPPED (<reason>)`, no prior findings, and the review
continues. Success: keep the old `source_sha` and the candidate list to yourself. When
`git -C <review_root> merge-base --is-ancestor <old source_sha> <head>` fails (rewritten history,
missing object), every candidate starts at `STALE`.

PR set and range: the previous set audit is `<reports>/<repo-dir>/sets/set-<id12>-review.audit.md`.
For a PR set `<id12>` is the first 12 hex digits after `sha256:` in `set_identity`. For a range, run
`reconcile` once without `prior_report` to learn `stable_id`, then look for that file. Its
findings become `prior_report` in the reconcile payload.

## Recheck

No reviewer dispatch, no new findings from old ones. For each prior actionable `finding_uid`:

1. Re-read its file and anchor at the current head (bound source only) and follow the original
   root cause to its user-visible consequence. Run the narrowest relevant test only for a
   behavioural claim.
2. Assign exactly one status, with current first-hand evidence (file:line or test output):
   - `FIXED`: the failure mechanism no longer holds. A vanished anchor alone is not `FIXED`.
   - `STILL_OPEN`: same root cause and consequence still present.
   - `STALE`: history rewritten, anchor or path cannot be matched reliably, identity binding
     broke, or the evidence cannot decide. Never written up as fixed.
3. If a current finding has the same root cause, link its `finding_uid` in the row; the prior row
   keeps its own status.

Report: the section `## 上一輪 findings 對帳` with one row per prior uid
(`| 前輪 finding_uid | 問題 | 狀態 | 本輪證據 |`), and the header
`**Prior review continuity**: CHECKED (fixed F / still-open O / stale S)`. Zero actionable
findings: `CHECKED (fixed 0 / still-open 0 / stale 0)`, and the section body is exactly the one
line `CHECKED — 0 actionable findings` (no table; the projection rejects anything else).
Sets and ranges pass the statuses as `recheck_responses` (`{"<uid>": {"status", "evidence"}}`) to
`reconcile`, which renders the section.

Done when: every prior actionable uid has exactly one status with current evidence.
