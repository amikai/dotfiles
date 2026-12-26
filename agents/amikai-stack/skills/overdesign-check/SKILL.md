---
name: overdesign-check
disable-model-invocation: true
description: >-
  Check concurrency, I/O wrappers, and review-driven fixes for over-design:
  extra wait points, state dimensions, and synchronization that protect no core
  invariant. Does not judge general abstraction such as interfaces, factories,
  or configuration.
---

# Over-design check

Evaluate low-level code, wrappers, concurrency, and review-driven fixes against
five operational filters so complexity only enters for load-bearing invariants.

If the code in scope has none of these, say the check does not apply. Do not
report it as Clean.

**Core invariant**: a guarantee whose violation gives a caller data loss or
corruption, a data race, a deadlock, a leak, or a security hole. A finding that
demonstrates one is always "Fix in code", even when only a stub reproduces it;
pick the simplest fix.

## The five filters

1. **Hot-path wait-point bar.** Adding a blocking wait point (channel wait,
   timer, extra goroutine) or a new state dimension on an I/O or main-loop hot
   path requires a real-caller failure against a core invariant. Every new wait
   point multiplies interactions with `Close`, deadlines, cancellation, and
   error paths.
2. **Ownership boundary.** When wrapping an external interface (arbitrary
   `net.Conn`, third-party client, user callback), guarantee only that failed or
   interleaved external calls preserve your own internal state. Pass external
   behavior through honestly instead of adding synchronization to normalize
   external quirks. When you own the lower layer, fix the root cause there and
   remove upper-layer workarounds.
3. **Contract before state machine.** When a narrow interleaving diverges from
   an overly strong doc comment and both outcomes are valid for callers, make
   the doc accurate instead of adding synchronization solely to defend the
   comment.
4. **Real-component repro bar.** Treat a finding reproducible only through a
   custom stub that artificially parks channels or goroutines mid-call as a red
   flag unless it violates a core invariant.
5. **Two-round stop-loss.** When a mechanism added to address a review finding
   creates new edge-case bugs of its own in the next review round, stop layering
   patches. Apply filters 2 and 3, then propose reverting that layer (Branch C).

## Procedures

Pick the branch matching the current task.

### Branch A: Triage review findings before editing

1. Read the actual source lines cited by every finding; verify the reviewer did
   not misread the code.
2. Classify each valid finding against the five filters into one of three
   buckets:
   - **Fix in code:** protects a core invariant or costs constant complexity
     (no new hot-path wait point or state dimension).
   - **Tighten contract:** narrow external interleaving where documenting exact
     behavior satisfies callers cleanly (filter 2 or 3).
   - **Push back or revert:** synthetic-stub-only scenario or second-round
     self-inflicted complexity (filter 4 or 5).
3. Present the classification with exact `file:line` citations before adding any
   synchronization layer.

**Done when:** every finding has an evidence-backed verdict and zero
unjustified hot-path wait points are introduced.

### Branch B: Audit packages or a diff for over-design

1. Inspect every production file in scope (skip generated files; read tests only
   to understand why a mechanism exists).
2. Flag every extra hot-path wait point, per-operation goroutine, transport
   workaround, or multi-generation state machine.
3. Group findings with exact `file:line` citations into **Clearly crossed**,
   **Borderline**, and **Clean**, naming which filter each item crosses and
   whether its original reason is now obsolete.

**Done when:** every production file in scope is accounted for and every claim
cites concrete source lines.

### Branch C: Stop-loss rollback

1. Propose before touching code: list the exact hunks and tests to remove, the
   invariant each was meant to protect, and why that invariant still holds
   without them. Wait for approval. In a non-interactive run, stop here and
   output the proposal.
2. Revert the approved hunks and their synthetic timing stub tests while keeping
   independent valid fixes.
3. Update doc comments so the contract states actual ownership boundaries
   honestly.
4. Run the real test and race suite to confirm all core invariants hold, then
   present the concrete engineering tradeoff to the reviewer or user.

**Done when:** the approved removal is applied, the simplified code passes verification and the documented
contract matches observed behavior.
