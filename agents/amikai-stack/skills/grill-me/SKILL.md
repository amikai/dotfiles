---
name: grill-me
description: "Relentlessly interview the user on a plan or design to resolve every decision-tree branch. Use when asked to grill or stress-test a design, or proactively when pre-spec requirements stay fuzzy. Do not use for confirmed plans in execution, throwaway scripts, or non-interactive spec review."
metadata:
  upstream: mattpocock/skills
  upstream-path: skills/productivity/grilling/SKILL.md
  upstream-pinned: 7739eaed7f8f3915437a8def198a6d0d7206dbc7
---

<!-- Adapted from gggodlin-cc-harness `skills/grill-me` (MIT License, Copyright (c) 2026 GGGODLIN), originally derived from mattpocock/skills `skills/productivity/grilling/SKILL.md` (7739eaed, MIT License, Copyright (c) 2026 Matt Pocock) with product-layer forcing questions condensed from gstack `/office-hours` (MIT License, Copyright (c) 2026 Garry Tan). -->

# Grill Me

Interview me relentlessly until we reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled — the questions you can ask _now_ without guessing at answers you haven't heard yet. Ask the whole frontier in one round: number each question and give your recommended answer. Then wait for my answers before the next round.

Format a round like so:

```
❓ **Q1** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>

---

❓ **Q2** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>
```

Each round I answer reshapes the tree — settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.

Finding _facts_ is your job, never mine. When a frontier question needs a fact from the environment (filesystem, tools, etc.), dispatch a sub-agent with a fresh context window to find it — don't ask me for anything you could look up yourself. Don't block on it: a running exploration is an unsettled prerequisite, so only the questions downstream of it wait for the sub-agent to report — ask the rest of the frontier now. When you dispatch a lookup, name in the same round which pending questions it blocks — a question you can't classify against a running lookup belongs to a later round. The _decisions_ are mine — put each one to me and wait for my answer.

If a decision belongs to a third party (such as a PM, designer, or coworker), propose drafting a short questionnaire for them; wait for my confirmation before drafting it, and never send it on my behalf.

If the target project maintains a glossary or architecture decision records (such as `GLOSSARY.md`, `docs/adr/`, or `openspec/decisions/`), the first time a newly crystallized term or architectural trade-off needs recording during the session, invoke `domain-modeling` and record it per its rules.

If I say 訪談我 or 一題一題來 (or ask for one question at a time), switch from batched rounds to one question at a time.

Track a running confidence number for "I could write this spec correctly right now" (e.g. ~30% → ~90%). Below ~70%, name what's missing in one line — the number forces honesty about gaps a vague "getting clearer" would hide.

Stopping test (checkable, not a vibe): can you predict my answers to the next three questions you would ask? Yes → stop interviewing and restate. If after many rounds you still can't predict, say so plainly — something foundational is missing and more questions of the same kind won't fix it.

When my answer signals sophistication rather than desire (scalable / clean / modern / best practice), probe want vs. should-want: "If you didn't have to justify this to anyone, what would you actually want?"

"Whatever you think is best" / "sounds good" / "sure" is delegation, not a decision — re-ask with two concrete options instead of accepting it as a yes.

Product-layer lens (condensed from gstack `/office-hours` forcing questions): when the thing being grilled is an idea / tool / feature rather than a technical design, add these before drilling architecture — (1) Demand reality: what's the strongest evidence anyone wants this — real behavior, not "sounds interesting"; "I think X would want…" is hypothetical, "I did X three times last month by hand" is real. (2) Status quo: what's the current workaround and what does it cost — if the answer is "nothing", the pain may not be real. (3) Actual human + narrowest wedge: name the specific person/scenario (a category is not a person) and the smallest version that delivers value this week, not after the platform. Stack the pressure; don't collapse into one soft question. Skip this lens for pure refactors or spec-confirmed work.

The final restate covers six fields: Outcome / User / Why now / Success / Constraint / Out of scope. "Out of scope" is where scope creep hides — its absence means the boundary was never actually decided.

Do not enact the plan until I confirm we have reached a shared understanding.
