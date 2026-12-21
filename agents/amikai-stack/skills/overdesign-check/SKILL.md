---
name: overdesign-check
disable-model-invocation: true
description: >-
  Audit code or triage review feedback for over-design before adding
  synchronization, wrappers, or state dimensions. Use when auditing packages or
  diffs for over-design ("is this over-design", "which packages crossed the
  line"), before adding a hot-path wait point or timing stub for a review
  finding, or when a review fix spawns second-round edge-case bugs.
---

# Over-design check

Evaluate low-level code, wrappers, concurrency, and review-driven fixes against
five operational filters so complexity only enters for load-bearing invariants.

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
   patches. Revert that layer, apply filters 2 and 3, and discuss the tradeoff
   directly with the reviewer or user.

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

1. Revert the over-designed synchronization layer and its synthetic timing stub
   tests while keeping independent valid fixes.
2. Update doc comments so the contract states actual ownership boundaries
   honestly.
3. Run the real test and race suite to confirm all core invariants hold, then
   present the concrete engineering tradeoff to the reviewer or user.

**Done when:** the simplified code passes verification and the documented
contract matches observed behavior.
