# Merged range (`--merged`)

Each repo's batch of merged PRs becomes one range target R→T: from a start R to the target
branch's tip T pinned at prepare time, limited to entry files those PRs actually landed and that
still differ between R and T. The review covers the code on T, not each PR's original diff, so
the only claim is "this range on T got one regression review". A repo may include one open PR
whose head already contains the target branch tip; T is then that head and a new push needs a
new review. Range reports never lead to code changes, pushes or PR comments.

## 1. Fetch

Per PR: `gh pr view <URL> --json state,baseRefName,headRefName,headRefOid,author,mergeCommit`.
Per repo: `gh repo view <owner/repo> --json id`. Then per repo checkout, its own call by the
Network git rule in SKILL.md: `git -C <checkout> fetch origin <baseRefName>`, adding
`<headRefName>` when the batch has an open PR in that repo. A failed fetch stops the run; never
prepare on stale refs.

## 2. Prepare

```bash
python3 "$S/pr-review-targets.py" prepare <<'JSON'
{"run_id": "<run_id>", "merged": true,
 "since": ["<owner/repo>=<full SHA>"],
 "start_report": ["<earlier .audit.md the user bound as the start this round>"],
 "inputs": [{"raw": "<PR URL>", "named_in_conversation": true}],
 "current_repo": {"remote": "<cwd origin URL>"},
 "repos": {"<owner/repo>": {"checkout": "<absolute checkout path>"}},
 "platform": {"github.com/<owner/repo>#<N>": {"status": "ok", "destination_repo": "<owner/repo>",
   "state": "MERGED|OPEN", "base_ref": "<baseRefName>", "head": "<headRefOid>",
   "head_ref": "<headRefName, OPEN only>", "merge_commit": "<mergeCommit.oid or empty>",
   "author": "<author.login>"}}}
JSON
```

Omit `since` without `--since` (a bare SHA is accepted only for a single repo) and omit
`start_report` on the first prepare. Start priority: `--since` > a bound earlier report > the
earliest merge. `review_diff.file` is the only authoritative R→T diff; nothing downstream
recomputes one.

- `NEEDS_INPUT` / `BLOCKED`: report per PR or repo from `failures[].reason_code` and stop
  (`MERGE_TOPOLOGY_UNSUPPORTED` = squash or rebase merge; `OPEN_PR_BEHIND_TARGET` = the open PR
  must first include the target tip; `OPEN_PR_HEAD_UNVERIFIED` = fetch that branch again and
  rerun; `OPEN_PR_MULTIPLE`, `MERGE_NOT_IN_TARGET`, `SINCE_UNRESOLVED`,
  `SINCE_REPO_MAPPING_REQUIRED`, `START_REPORT_NOT_CANDIDATE`, …). Never shrink to a subset or
  fall back to a later start rule.
- `NO_NET_DIFF`: dispatch nothing; go to §5 with `findings: []`; the report says
  「本次沒有淨差異可審」 and prior findings are still rechecked.
- `READY` with `no_net_diff[]` entries: those repos get a 「沒有淨差異」 line; the rest proceed.

## 3. Range confirmation (inside the Step 2.98 message)

Per range target: `target_identity`; `related_prs` (number, author); R = `start.sha` (40 hex)
with `start.source` and `start.detail`; T = `end.sha` and `end.ref` (for `open-pr-head`, which PR
is `end.pr` and which tip it contains, `end.target_branch_tip`); `start_candidates` (path and sha,
or 無); entry file count; `excluded_files` count; `review_diff.file` path and bytes; one line per
`no_net_diff` repo. A candidate earlier report becomes R only when the user says this round to use
it: rerun §2 with `start_report` and check `start.source` is `prior-report`. When `--since` wins
over that binding, say the binding was not used.

## 4. Worktrees at T

Per target, its own call by the Network git rule:
`git -C <checkout> worktree add --detach <review_root> <end.sha>`; `git -C <review_root> rev-parse
HEAD` must equal `end.sha`. No re-fetch afterwards: T is pinned.

## Differences from the PR flow

- Provenance, React-doctor and author context: `N-A (merged-range mode)`.
- Spec authority: commits and Contracts between `start.sha` and `end.sha` at the review root.
- Blast radius: `bash "$S/sem-pr-blast-radius.sh" <review_root> <start.sha> <review_diff.file>`.
- Claude prompts use the range scope and item 11 of `steps/claude-dispatch.md`; coverage comes
  from `reduce` (`coverage.counts`).

## 5. Reconcile and render (4.8, always for ranges)

1. When T is an open PR head, re-read `gh pr view <URL> --json headRefOid`; if it moved, set
   `"version_state": "drifted"` on that target and add 「PR #<N> 在審查後推了新 commit，T 之後的改動沒審」
   to 沒做的部分.
2. Payload: `targets` and `no_net_diff` exactly as `prepare` returned them (no `set_identity`; the
   helper derives the range identity), `findings` as in `steps/multi-target.md` plus the
   attribution fields, `prior_report`, `recheck_responses`:

   ```json
   {"missing": false, "r_evidence": {"file": "<path on R>", "line": 1},
    "code_source": [{"commit": "<40-hex>", "prs": [{"pr": 1, "author": "<login>", "base_ref": "<branch>"}]}],
    "introduction": {"status": "confirmed|unconfirmed", "commit": "<40-hex>", "pr": 1,
                     "author": "<login>", "evidence": "<which change introduced it>",
                     "reason": "<why unconfirmed>"}}
   ```

   Fill attribution only from first-hand `git blame` → commit → PR results. A missing-behaviour
   finding sets `"missing": true` and names no author. Not traced: `unconfirmed` with the reason.
   Authorship never changes severity.
3. `reconcile`, then `render` to `<reports>/<repo-dir>/sets/set-<stable_id>-review.audit.draft.md`
   exactly as `steps/multi-target.md` §4.8 steps 3–5. The helper writes the range header lines and
   the 「歸因三欄」 section. Add to 沒做的部分: 「目前適用性欄未計算：`Target versions` 的 state 恆為
   current，未檢查目的分支是否已越過 T」.
