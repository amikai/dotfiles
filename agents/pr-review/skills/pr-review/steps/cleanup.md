# Step 7: cleanup; Step 8: optional PR comments

## Step 7

Run right after publishing (or after a cancel). Keep a worktree only when the user said they want
to work in it; tell them its path.

1. **Worktrees** (PR and range targets; local targets have none). For each non-local target's
   `review_root` in the preparation state (after a cancel: each path in `left_to_step7`):

   ```bash
   python3 "$S/pr-review-targets.py" remove-worktree <<'JSON'
   {"repo": "<absolute checkout root>", "review_root": "<absolute review_root>",
    "preparation_path": "<path>"}
   JSON
   ```

   `preparation_path` is required: the helper removes only a detached `review-pr-*` worktree that
   this run's state records (a non-local target, or a cancel's `left_to_step7`) and that holds no
   unsaved work, never a local target's checkout. `"status": "OK"` → removed (an emptied
   `review-pr-<run_id>` parent goes too). `REFUSED` names why (`REMOVE_INPUT_MISSING`,
   `REMOVE_NOT_RECORDED`, `REMOVE_NOT_DETACHED`, `REMOVE_SYMLINK`, `REMOVE_NOT_A_WORKTREE`, …):
   report it and leave the path alone. `REMOVE_DIRTY` means the worktree has uncommitted tracked
   edits or untracked files (`dirty_paths`, first 50 of `dirty_count`) or a HEAD no ref contains
   (`unreachable_head`, commits made there): stop, show those to the user and ask whether to keep
   it or have them clean it up; never retry with force, `git worktree remove` or `rm`. A
   reviewer's own edit (a lockfile touched by a dependency install) refuses the same way; the
   user decides. Files git ignores are not checked and go with the worktree. `ERROR` /
   `REMOVE_FAILED` with `Operation not permitted` in `detail` is the sandbox refusing
   `<checkout>/.git`: rerun that same call with the sandbox disabled. Never run
   `git worktree remove` or `rm` on a review root yourself. A leftover at this run's
   `review_root` (Step 2.5) is removed with this run's `preparation_path` unless it answers
   `REMOVE_DIRTY`; any other leftover is the user's to remove: name its path and leave it. A
   worktree the user kept is protected only by that check: their tracked edits, untracked files
   and commits survive a later run, ignored files do not.

   **A clean worktree can still answer `REMOVE_DIRTY`, on purpose.** After the PR branch was
   force-pushed, or squash-merged with its branch deleted, the commit the worktree sits on (the
   reviewed head) is in no ref any more, so the helper reports it as `unreachable_head` with an
   empty `dirty_paths`. It cannot tell that commit from one a reviewer made there, so it keeps the
   worktree rather than risk losing work; no behaviour change is planned. Tell the user that, and
   give them the check and the removal to run themselves:

   ```bash
   git -C <review_root> status --short          # empty: nothing uncommitted
   git -C <checkout> log --oneline -3 <unreachable_head>
   gh pr view <URL> --json state,headRefOid     # merged, or head moved past it
   git -C <checkout> worktree remove <review_root>
   rmdir <checkout>/.worktrees/review-pr-<run_id> 2>/dev/null   # once it is empty
   ```

   When `<unreachable_head>` is the head this run reviewed (the report's reviewed commit) and the
   status is empty, nothing is lost: a plain `git worktree remove` (no `--force`) succeeds on a
   clean worktree. If the log shows commits the user does not recognise, they keep it. You still
   run neither command yourself.
2. **Fork refs** this run created: `git -C <checkout> update-ref -d refs/remotes/origin/pr-review/pr-<N>`
   (its own call; it writes `<checkout>/.git`, so it may need the unsandboxed rerun).
3. **Materials**:

   ```bash
   python3 "$S/pr-review-group-report.py" cleanup <<'JSON'
   {"run_id": "<run_id>", "keep": []}
   JSON
   ```

   `keep` lists file names the user asked to keep (`MATERIALS_PARTIALLY_RETAINED` then);
   `STATE_NOT_WRITABLE` → rerun with the sandbox disabled (SKILL.md, State directory). The run
   state file `<…>/runs/<run_id>.json` stays as the record of the run.
4. Temp files this run created with `mktemp`: delete them.

Done when: every review root is removed, kept on request, or left after `REMOVE_DIRTY` with the
user's answer, and the cleanup results are reported.

## Step 8: Post comments (only on the user's explicit yes)

Not part of the default flow. `auto-fix`, the report, or an approval in an earlier run authorise
no code change, commit, push or PR comment. Ranges never post.

1. The user names which findings to post (by `F-NN`) and confirms posting.
2. Re-read the PR head (`gh pr view <URL> --json headRefOid`). When it moved since the review,
   say so and ask again before posting.
3. Before posting, re-check each chosen finding against 「沒做的部分」 and its unverified premises;
   never turn an unconfirmed point into a firm statement.
4. Post each chosen inline block's comment text with `**[Must Fix]**` / `**[Should Fix]**` /
   `**[Nice to Have]**` prepended (the PR/MR author does not see the report table):
   - **GitHub**: inline through `gh api repos/<owner>/<repo>/pulls/<N>/comments` with `commit_id` =
     the reviewed head, `path`, `line`; unpinned findings go into one `gh pr comment <URL> --body-file <mktemp file>`.
   - **GitLab**: inline through `glab api --hostname <host> -X POST "projects/<encoded_project>/merge_requests/<IID>/discussions"` with `position` (`base_sha`, `start_sha`, `head_sha`, `position_type=text`, `new_path`, `new_line`); unpinned findings go into `glab mr note <IID> -R <host>/<project> --message ...`.
5. Report what was posted, with the comment URLs.
