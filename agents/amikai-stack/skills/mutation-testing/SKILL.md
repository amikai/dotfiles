---
name: mutation-testing
description: "Validate whether tests actually assert observable behavior instead of performing test theater. Use after writing tests, when suspecting green-but-hollow tests, when auditing AI-generated tests, or when triaging surviving mutants from a mutation report. Do not use for authoring initial unit tests."
---

<!-- Distilled from gggodlin-cc-harness `skills/mutation-testing` (MIT License, Copyright (c) 2026 GGGODLIN), originally synthesized from hughescr/claude-code-config and snava10/alist. -->

# Mutation Testing

Catch **test theater**: green tests that execute code without asserting observable behavior. Line coverage proves a line ran; mutation testing proves a test fails when the logic breaks.

```text
// test theater: passes even if logic returns the wrong value
assert is_defined(discount(100, "vip"))

// behavioral: kills mutants that corrupt the calculation
assert discount(100, "vip") == 70
```

## Steps

1. **Verify a green baseline.** Run the target test suite and record the pass count. Fix any failing test before mutating; a mutation score on a red suite is meaningless.

   **Done when:** All target tests pass and the baseline pass count is recorded.

2. **Scope mutations tightly.** Mutate only the production logic files touched by the current change (or a single target module). Exclude tests, type-only declarations, generated files, build caches, and nested worktrees/symlinks so runs stay fast and sandbox copies do not break. Use the repository's configured mutation runner, or invoke an ecosystem runner ad hoc without adding project dependencies.

   **Done when:** The mutation target is narrowed to the relevant production logic files rather than the whole repository.

3. **Run mutation testing.** Execute the runner on the scoped files and capture the summary (score, killed, survived, no-coverage, timeout) plus every surviving mutant. Scoped runs may show elevated no-coverage because cross-file tests are omitted; treat them as a lens for blind spots in the changed files, not a repo-wide gate.

   **Done when:** The run finishes and every survived or no-coverage mutant is listed.

4. **Classify every survivor (D → A → B → C).** Walk the decision tree for each surviving mutant. Account for every survivor without skipping any, and stop once remaining survivors are legitimate B/C/D rather than chasing 100%.

   ```text
   survivor
     ├─ (if no-coverage) Does any reachable path execute this code?
     │    └─ no  → D. Dead code: delete it instead of testing it.
     │                For defensive guards (retry/timeout/fallback), check git history
     │                first (why added vs. what enforces that contract today).
     │                If out of scope or ownership is unclear, recommend deletion.
     └─ (reachable) Would this mutant cause wrong observable behavior for callers/users?
          ├─ yes → A. Missing assertion: add or tighten a behavioral test to kill it.
          └─ no  → Is the mutant semantically equivalent to the original?
               ├─ yes → B. Equivalent mutant: record the specific equivalence reason.
               │           Add a statement-level ignore directive only if the repo already
               │           uses that runner; otherwise record it in the review/report.
               └─ no  → Is it an I/O boundary, defensive fallback, or error-logging path
                        owned by higher-level integration tests?
                    ├─ yes → C. Legitimate unit boundary: mark out of unit scope with reason.
                    └─ no  → Re-check observable behavior (likely A).
   ```

   **Done when:** Every survivor is classified as D, A, B, or C with concrete evidence (caller/history trace for D, test diff for A, specific equivalence proof or boundary reason for B/C).

5. **Rerun and verify.** Rerun mutation testing on the exact same scope. Confirm the score improved and each addressed mutant disappeared from the survivor list (a misplaced ignore directive silently fails; a weak assertion leaves the mutant alive). Never hide survivors with skipped tests or mocks that mirror implementation.

   **Done when:** The post-fix rerun confirms the updated score and every remaining survivor has a verified B, C, or D disposition.

## Survivor Patterns & Tells

High-signal test-theater tells: assertions that only check existence, truthiness, type, no-throw, or coarse snapshots.

| Blind spot | Signal | Disposition |
|---|---|---|
| Unverified object/struct | Only checks presence or partial shape | **A** — assert concrete fields |
| Unverified literal/enum | Only checks truthiness, type, or no-throw | **A** — assert exact value |
| Untested nullish/empty fallback | Fallback branch never triggered | **A** — test missing input (or **C** if unreachable by types) |
| Delimiter/join logic | Tested with 0–1 elements only | **A** — test 2+ elements so separator appears |
| Early-return optimization | Removing guard yields identical result | **B** — record equivalence; do not spy on internals |
| I/O or error-log wrapper | Filesystem, network, process, or catch-log | **C** — leave to integration tests, or extract pure logic |

## Misclassification Traps

- **A mislabeled as B:** The reason says "internal detail" or "not important" instead of proving identical observable behavior.
- **C mislabeled as A:** The new test has more mocks than assertions — it tests the mocks, not the logic.
- **B mislabeled as A:** The new test spies on internal calls to verify an optimization — it tests implementation, not behavior.

## Score Discipline

- **90%+**: hold.
- **80–89%**: close high-value survivors.
- **70–79%**: close value-assertion blind spots first.
- **<70%**: review the test suite systematically.
