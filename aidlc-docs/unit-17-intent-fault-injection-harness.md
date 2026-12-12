# Unit 17 Intent - Fault-injection harness for concurrent lifecycle

> **Status: INTENT ONLY**
> Drafted 2026-12-12 from the fault-injection harness proposal and user direction.
> This records phase 1 intent only. It does not approve requirements or implementation.

## Raw intent

- "We need the harness, it's needed for complex concurrent work."
- "I want a proposal for building it - would a full AIDLC unit help?"
- "ok, record unit intents for phase 1 and phase 2, then start functional reqs on phase 1."
- "Why not TLA+? That's a major part of this piece - reliable formal verification."
- "(3) becomes part of the second unit."

## Phase 1 scope

Build one executable fault-injection harness for the Kubernetes lifecycle.

- One deterministic fake Kubernetes/filesystem gateway at the external boundary.
- Fault modes: lost or duplicate Job creates, delayed or lingering deletes, PVC UID replacement, metadata and archive failures, hard links, egress address classes, and lease/reference loss.
- Ten to twelve pytest scenarios, top four first: lost create, stale owner, export quiescence, PVC UID replacement.
- Pytest only. No TLA, no model checkers, no public API, and no production changes except a narrow test seam if unavoidable.
- Timebox to two to three days. If it grows beyond that, stop with the top four tests.
- Do not use the harness as a gate for the feature. It supports the feature branch incrementally.

## Phase boundary

- TLA+ is not dropped. It is unit 18, phase 2.
- The third formal-verification item, trace validation/refinement/CI, is part of unit 18. There is no third unit.
- Unit 17 produces the failure matrix and executable traces that unit 18 will formalize.

## Clarifications

- The harness is test infrastructure, not a product feature.
- A full AIDLC unit helps only as one small test-infrastructure unit with requirements, a short design, tasks, and an acceptance matrix. It must not repeat the failed formal plan, contract registry, TLA gates, and repeated review rounds.
- The harness must not change production behavior to make tests pass.

## User direction

- Use a fake gateway and scenario tests, not a formal lifecycle kernel.
- Start with the highest-value failure modes.
- Keep the timebox and stop with the top four tests if it expands.

## Open questions

- Exact test module and support-file locations.
- Whether to reuse the existing Kubernetes fake gateway or add a new fault layer.
- The concrete current bug and expected red assertion for each of the top four tests.
- Which feature branch or commit the red tests target.
- The trace/refinement handoff format expected by unit 18.
