---
name: sharpen
description: "Make a task deeper, not bigger: investigate primary sources read-only, then align on a rewritten prompt. Use for /sharpen."
---

<!-- Adapted from gggodlin-cc-harness `skills/sharpen` (MIT License, Copyright (c) 2026 GGGODLIN), originally derived from cursor/plugins pstack `skills/sharpen` (bf0c7cd, MIT License, Copyright (c) 2026 Lauren Tan). -->

# Sharpen

Investigate the primary sources an expert would check first, then return with concrete findings to align on a deeper—not bigger—prompt before starting work.

## Steps

1. **Answer four questions.** Write one line for each question about the task:
   - What would a top professional in this field do here that the user is not asking for?
   - What is the rawest primary material they would start from instead of digested summaries?
   - What specific methods and tools would they use?
   - What, other than you or the user, would prove the result is right?

   **Done when:** All four questions have one line each, and every line names concrete targets you can actually inspect (files, pages, commands, or data sources).

2. **Investigate read-only to the bottom.** Check every source listed in Step 1 directly: repository code, git history, Confluence pages, Jira issues, official docs, logs, or live UI/admin views. Stay strictly read-only—gather facts without editing files, committing, sending external messages, installing packages, spending money, or signing into new accounts. The boundary is mutating state, not depth of investigation: digging deep is the point; making changes waits for approval.

   **Done when:** Every item from Step 1 has concrete facts with sources, or an explicit "not found" listing the sources checked.

3. **Run read-only experiments for choices evidence can settle.** Before asking the user, test open technical choices with read-only checks (e.g., replaying a read-only API call or diffing two primary sources) and recommend an option based on what you observed. Run existing tests only after their setup shows that they write nothing outside temp directories and build caches; list tests that write snapshots, shared databases, or external services under **Decisions for you** instead of running them. Leave preferences, product tradeoffs, spending, and external actions to the user.

   **Done when:** Every open choice is labeled either `Tested — recommend X (observed: ...)` or `User decision`.

4. **Return with findings to align, then stop.** Output four sections:
   - **Findings**: Concrete facts, each with its source.
   - **Rewritten prompt**: One paragraph ready to hand straight to an agent to execute.
   - **Added beyond the original request**: One line listing the added scope or verification method.
   - **Decisions for you**: Only preference and tradeoff questions, each with a recommendation.

   Stop here and wait for the user's approval before starting work.

   **Done when:** All four sections are present and execution stays paused until the user responds.
