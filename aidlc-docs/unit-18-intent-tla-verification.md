# Unit 18 Intent - TLA+ formal verification for the concurrent lifecycle

> **Status: INTENT ONLY**
> Drafted 2026-12-12. Phase 2 of the concurrent-lifecycle harness work. No implementation approval.

## Raw intent

- "Why not TLA+? That's a major part of this piece - reliable formal verification."
- "(3) becomes part of the second unit."

## Scope

Phase 2 is the formal verification unit for the concurrent lifecycle.

- A small lifecycle TLA+ model with explicit Kubernetes and filesystem environment actions for lost or duplicate Job creates, asynchronous deletion, PVC UID replacement, metadata and archive failures, DNS and egress address classes, lingering pods, and lease or reference loss.
- Invariants for one writer per claim, durable claim identity, export and cleanup quiescence, observed cleanup completion, complete archives, globally routable egress, fenced mutation, stale-owner exclusion, and no orphan policy.
- TLC and Apalache as model checkers, plus trace validation from the unit 17 executable fault harness as the code-to-model refinement link.
- The third formal-verification element, trace validation/refinement/CI gate, is part of this unit. It is not a third unit.
- The TLA model and harness share the same failure matrix. The harness is the executable oracle; TLA+ is the formal proof.
- Depends on unit 17. Unit 17 does not include TLA or model checkers.

## Clarifications

- The 2-3 day timebox belongs to unit 17 only.
- TLA+ is deferred, not dropped.
- The TLA model must include the external failure modes that the previous plan-scoped models omitted.
- A TLA pass alone is not acceptance. The trace validator and refinement mapping must connect model actions to real harness traces.

## User direction

- Record phase 1 and phase 2 as two units.
- Fold the third formal-verification item into the second unit.
- Start functional requirements on phase 1 only.

## Open questions

- Exact TLA model boundary and state abstraction.
- Trace format exported by the unit 17 harness.
- Whether trace validation runs in normal CI or a separate serialized job.
- Which invariants are mandatory for the first model version and which are follow-ups.
- Apalache time and state-space budget for the first model.
