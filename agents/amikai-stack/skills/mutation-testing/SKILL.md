---
name: mutation-testing
description: "Check whether tests fail when the logic breaks, using mutation testing. Use when the user mentions mutation testing or surviving mutants, or asks whether existing or AI-written tests really assert behavior. Do not use for authoring tests or as a routine step after every test edit."
---

<!-- Distilled from GGGODLIN/gggodlin-cc-harness `library/skills/mutation-testing`. That skill is NOT covered by its repository's MIT License: its THIRD_PARTY_NOTICES.md says it contains Business Source License 1.1 material and names hughescr/claude-code-config, otomatty/zedi, and snava10/alist (no license stated) as upstreams. -->

# Mutation Testing

Catch **test theater**: green tests that execute code without asserting observable behavior. Line coverage proves a line ran; mutation testing proves a test fails when the logic breaks.

```text
// test theater: passes even if logic returns the wrong value
assert is_defined(discount(100, "vip"))

// behavioral: kills mutants that corrupt the calculation
assert discount(100, "vip") == 70
```

## Entry

- **Given a mutation report**: start at step 4.
- **Asked to audit or review**: classify and propose test diffs; do not edit files.
- **Asked to improve the tests**: run every step.

Stop and report, without estimating a score, when the baseline is red for reasons outside this change or no runner works for this project after one attempt.

## Steps

1. **Verify a green baseline.** Run the target test suite and record the pass count. A mutation score on a red suite is meaningless: fix a failure only when this change caused it, otherwise stop.

   **Done when:** All target tests pass and the baseline pass count is recorded.

2. **Scope mutations tightly.** Mutate only the production logic files touched by the current change (or a single target module). Exclude tests, type-only declarations, generated files, build caches, and nested worktrees/symlinks so runs stay fast and sandbox copies do not break. Use the repository's configured mutation runner, or invoke an ecosystem runner ad hoc without adding project dependencies.

   **Done when:** The mutation target is narrowed to the relevant production logic files rather than the whole repository.

3. **Run mutation testing.** Execute the runner on the scoped files and capture the summary (score, killed, survived, no-coverage, timeout) plus every surviving mutant. The score describes only the files you mutated, not the repository.

   **Done when:** The run finishes and every survived or no-coverage mutant is listed.

4. **Classify every survivor (D → A → B → C).** Walk the decision tree for each surviving mutant. Account for every survivor without skipping any, and stop once remaining survivors are legitimate B/C/D rather than chasing 100%.

   ```text
   survivor
     ├─ (if no-coverage) Does any reachable path execute this code?
     │    ├─ yes, or cannot tell → treat it as reachable.
     │    └─ no  → D. Suspected dead code: never delete it yourself.
     │                Check callers, flags, configuration, and dynamic or reflective
     │                calls; for defensive guards (retry/timeout/fallback) also check
     │                git history. Report location, evidence, and a deletion
     │                recommendation marked "awaiting user decision".
     └─ (reachable) Would this mutant cause wrong observable behavior for callers/users?
          ├─ yes → Does a named integration test already fail for it?
          │    ├─ yes → C. Legitimate unit boundary: record that test's name.
          │    └─ no  → A. Missing assertion: add or tighten a behavioral test to kill it.
          └─ no  → Is the mutant semantically equivalent to the original?
               ├─ yes → B. Equivalent mutant: record the specific equivalence reason.
               │           Add a statement-level ignore directive only if the repo already
               │           uses that runner; otherwise record it in the review/report.
               └─ no  → Re-check observable behavior (likely A).
   ```

   **Done when:** Every survivor is classified as D, A, B, or C with concrete evidence (caller/history trace for D, test diff for A, equivalence proof for B, integration test name for C).

5. **Rerun and verify.** If you fixed any A, rerun mutation testing on the exact same scope and confirm that each fixed mutant is now killed (a misplaced ignore directive silently fails; a weak assertion leaves the mutant alive). If every survivor is B, C, or D, skip the rerun and say that the score is unchanged by design. Never hide survivors with skipped tests or mocks that mirror implementation.

   **Done when:** Every fixed mutant is confirmed killed, and every remaining survivor has a B, C, or D disposition.

## Survivor Patterns & Tells

High-signal test-theater tells: assertions that only check existence, truthiness, type, no-throw, or coarse snapshots.

| Blind spot | Signal | Disposition |
|---|---|---|
| Unverified object/struct | Only checks presence or partial shape | **A** — assert concrete fields |
| Unverified literal/enum | Only checks truthiness, type, or no-throw | **A** — assert exact value |
| Untested nullish/empty fallback | Fallback branch never triggered | **A** — test missing input (or **D** if unreachable by types) |
| Delimiter/join logic | Tested with 0–1 elements only | **A** — test 2+ elements so separator appears |
| Early-return optimization | Removing guard yields identical result | **B** — record equivalence; do not spy on internals |
| I/O or error-log wrapper | Filesystem, network, process, or catch-log | **A** if the effect is observable through a fake or temp directory; **C** only when a named integration test owns it |

## Misclassification Traps

- **A mislabeled as B:** The reason says "internal detail" or "not important" instead of proving identical observable behavior.
- **C mislabeled as A:** The new test has more mocks than assertions — it tests the mocks, not the logic.
- **B mislabeled as A:** The new test spies on internal calls to verify an optimization — it tests implementation, not behavior.
