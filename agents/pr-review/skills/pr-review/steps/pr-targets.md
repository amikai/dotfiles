# PR targets: fetch, prepare, worktrees

For one PR or a PR set (not `--merged`). Every target is fetched and checked on its own; never
apply the first target's repo, owner or provider to the rest.

## 1. Fetch platform data (per target)

### GitHub (`gh`)

```bash
gh pr view <PR URL> --json number,title,body,state,mergeable,mergeStateStatus,baseRefName,headRefName,headRefOid,baseRefOid,headRepository,isCrossRepository,author,additions,deletions,changedFiles
gh api --paginate "repos/<owner>/<repo>/pulls/<N>/files?per_page=100" --jq '.[].filename'
gh repo view <owner>/<repo> --json id,nameWithOwner
```

The paginated list is F. Its line count must equal `changedFiles`; otherwise stop (a truncated F
breaks coverage). `gh pr view --json files` is capped at 100 files; do not use it for F.

### GitLab (`glab`, gitlab.com and self-hosted hosts)

URL-encode `<group[/subgroup...]>/<repo>` (`/` → `%2F`) as `<encoded_project>`:

```bash
glab api --hostname <host> "projects/<encoded_project>/merge_requests/<IID>"
glab api --hostname <host> --paginate "projects/<encoded_project>/merge_requests/<IID>/diffs?per_page=100"
glab api --hostname <host> "projects/<encoded_project>"
```

Extract `diff_refs.head_sha` (`head`), `diff_refs.base_sha` (`base`), `source_branch` (`head_ref`),
`target_branch` (`base_ref`), `source_project_id` vs `target_project_id` (different = fork MR),
`has_conflicts` / `detailed_merge_status`, and the paginated `diffs` `new_path` / `old_path` union
as F (and `diff` added/deleted lines for `diff_lines`). If `diff_refs` is missing or empty, wait for
GitLab to finish computing the MR diff or treat `input_binding` as `unverified`.

## 2. Checkout per destination repo

The current repo is the checkout when its `origin` resolves to the same host and full repo path
(`<owner>/<repo>` or `<group[/subgroup...]>/<repo>`).
For any other destination repo, ask the user for the path of a local checkout; do not clone.

Per checkout, one `run_command` call each, by the Network git rule in SKILL.md (no `cd`):

- same-repo PR / MR: `git -C <checkout> fetch origin <headRefName> <baseRefName>`
- GitHub fork PR (`isCrossRepository: true`):
  `git -C <checkout> fetch origin <baseRefName> pull/<N>/head:refs/remotes/origin/pr-review/pr-<N>`,
  and use `pr-review/pr-<N>` as the target's `head_ref` below (Step 7 deletes that ref).
- GitLab fork MR (`source_project_id != target_project_id`):
  `git -C <checkout> fetch origin <target_branch> merge-requests/<IID>/head:refs/remotes/origin/pr-review/pr-<IID>`,
  and use `pr-review/pr-<IID>` as the target's `head_ref` below (Step 7 deletes that ref).

A failed fetch stops the whole set.

## 3. Spec docs in the PR (Step 2.6 detection)

Read the repo profile once per checkout:
`python3 "$S/pr-review-profile.py" --remote "<origin URL>"` → `spec_globs`, `conventions_docs`,
`trunk`. A changed `.md` file is a spec doc when any of:

- its path contains `/specs/`, `/plans/`, `/brainstorm/`, `/design/`, `/proposals/`;
- its name matches `*-spec.md`, `*-plan.md`, `*-design.md`, `*-brainstorm.md`,
  `*-requirements.md`, `*-proposal.md`, or `YYYY-MM-DD-*.md`;
- it starts with frontmatter holding `type: plan|spec|design`, `phase:`, `goals:` or `non_goals:`;
- it matches a profile `spec_globs` entry.

Not specs: `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `LICENSE.md`, `SECURITY.md`,
`CODE_OF_CONDUCT.md`. imp Contracts under `docs/contract/` are authority, handled by
`steps/spec-axis.md`, not here.

Bind each spec to the head commit: `git -C <checkout> ls-tree <headRefOid> -- <path>` must show
exactly one blob with mode `100644` or `100755`; content is `git -C <checkout> show
<headRefOid>:<path>`, verbatim.

## 4. Prepare

```bash
python3 "$S/pr-review-targets.py" prepare <<'JSON'
{"run_id": "<run_id>",
 "inputs": [{"raw": "<PR URL, or a number this conversation named>", "named_in_conversation": true}],
 "current_repo": {"remote": "<cwd origin URL>"},
 "repos": {"<owner/repo>": {"checkout": "<absolute checkout path>"}},
 "platform": {"github.com/<owner/repo>#<N>": {"status": "ok",
   "destination_repo": "<owner/repo>", "source_repo": "<headRepository nameWithOwner>",
   "head": "<headRefOid>", "head_ref": "<headRefName or pr-review/pr-N>",
   "base": "<baseRefOid>", "base_ref": "<baseRefName>",
   "changed_files": ["<F>"], "diff_lines": <additions + deletions>,
   "specs": [{"path": "<path>", "content": "<verbatim>"}]}}}
JSON
```

- `NEEDS_INPUT`: ask about the named `reason_codes`.
- `BLOCKED`: report each `failures[]` entry (`target_identity`, `reason_code`, `detail`) and stop
  the whole set. `TARGET_VERSION_MISMATCH` means the PR moved or a fetched ref is stale: fetch
  again, rerun. `TARGET_DIFF_EMPTY`: the head adds nothing to the base branch; nothing to review.
- `base` in the state is the merge-base of `origin/<base_ref>` and `head`, not the SHA you passed:
  the platform's value may be older than the branch tip. Every seat diffs from this one `base`.
- `READY`: keep `preparation_path`; every later step reads targets from it.

## 5. Worktrees (Step 2.5)

For each target in the preparation state (`checkout`, `review_root`, `head`):

1. If `review_root` already exists (an earlier run's leftover at this run's path, possibly one the
   user asked to keep), remove it with `remove-worktree` and this run's `preparation_path`
   (`steps/cleanup.md`); stop if that refuses. `REMOVE_DIRTY` means the user has uncommitted
   edits, untracked files or local commits there: list `dirty_paths` / `unreachable_head`, stop
   the run and ask the user to keep it (this review cannot reuse that path) or clean it up
   themselves, then rerun. Never retry, force, or remove it any other way.
2. Its own call: `git -C <checkout> worktree add --detach <review_root> <head>` (Network git
   rule; it writes `<checkout>/.git`, so it may need the unsandboxed rerun).
3. `git -C <review_root> rev-parse HEAD` must equal `head`.

Record `review_input_basis` per target: source repo id (`headRepository.id`), destination repo id
(`gh repo view`), `head`, `base`, and `input_binding: verified` only when step 3 matched and
`prepare` returned `READY` (it already checked `origin/<head_ref>` against the platform SHA and
`origin/<base_ref>` for staleness). Otherwise `unverified`, and the report title carries no SHA.

The worktree has no installed dependencies, and reviewers do not install any: install scripts would
run code from the change under review. A type check, lint or test run that needs them is recorded
under 沒完成, citing the CI result when there is one.

Done when: every target's review root exists at its `head`. Return to SKILL.md Step 2.5.
