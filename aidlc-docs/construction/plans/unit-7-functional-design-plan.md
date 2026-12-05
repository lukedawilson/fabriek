# Functional Design Plan - Unit 7 (Shared Core with a Local Backend Seam)

**Stage**: CONSTRUCTION - Functional Design
**Status**: APPROVED (2026-12-05T19:27:25Z)
**Inputs**: approved `aidlc-docs/inception/requirements/unit-7-requirements.md`,
approved `aidlc-docs/inception/application-design/application-design.md`, and
the application design artifacts under
`aidlc-docs/inception/application-design/`.

**Unit definition note**: Units Generation was skipped because unit 7 is one
defined unit. The approved requirements and application design are the unit
definition for this stage. No new unit-of-work artifact is introduced.

**Domain Standards note**: this stage runs Domain Exposition before proposing
any domain model, entity, service, persistence structure, or ERD. The approved
application design defines value objects and ports only. Functional Design now
derives the domain model from the answers below.

## Execution Checklist

- [x] Read the approved requirements, application design artifacts, and DDD standards
- [x] Read the current local code paths for run state, stage execution, fanout, and view projection
- [x] Domain Exposition Q&A (questions below, answers recorded here)
- [x] Analyze answers for ambiguity, contradictions, missing decisions, or merged options; ask follow-ups if needed
- [x] Derive the domain model from the exposition answers and record the trace list
- [x] Generate `domain-entities.md` with entities, value objects, relationships, invariants, and ERD
- [x] Generate `business-rules.md` with validation, state transitions, retry, verdict, cancellation, and v2 data rules
- [x] Generate `business-logic-model.md` with the run, step, fanout, backend, and view flows
- [x] Validate Domain Standards rules DOMAIN-01 through DOMAIN-08 and record findings (no unresolved findings)
- [x] Validate every FR-7.x and NFR-7.x requirement against the design
- [x] Present the Functional Design completion message and await approval

## Requirements mapping

| Requirement | Functional Design focus |
| --- | --- |
| FR-7.1, FR-7.2 | Local-only model; no new runtime or configuration surface |
| FR-7.3, FR-7.8 | V2 run state ownership; current SQLite and checkpoint shape for v2-created runs; v1 data ignored |
| FR-7.4, FR-7.5 | One orchestration authority; run-scoped backend lifecycle |
| FR-7.6 | Domain and dependency boundaries |
| FR-7.7 | One step execution path and step outcome ownership |
| FR-7.9, FR-7.11 | Fanout identity, entry lifecycle, one backend per fanout, in-memory progress |
| FR-7.10 | View read model and existing payload compatibility |
| FR-7.12 | Single local operator and existing credentials |
| FR-7.13, FR-7.17 | Internal backend extension point; no public plugin API |
| FR-7.14 | Existing safety boundaries preserved |
| FR-7.15, FR-7.16 | End-to-end regression and reversible slices |
| NFR-7.1 to NFR-7.13 | Compatibility, durability, failure correctness, dependency checks, testability, security, observability, Pydantic and Hypothesis obligations |

## Domain Exposition Questions (Phase 1)

### Q-FD1: Identity and ownership of run, step, fanout, and backend session

FR-7.8 names a shared run model, FR-7.9 names a fanout model, and FR-7.5
names a run-scoped backend session. Which of these concepts own identity and
lifecycle in the domain model?

A) `Run` is the aggregate root with identity and lifecycle. Step attempts
belong to a run and have no independent identity outside it. `Fanout` is a
separate aggregate root over entries. `BackendSession` is a run-scoped
execution handle owned by the run execution, not a persistent domain entity.
(Recommended)

B) `Run`, `StepAttempt`, `Fanout`, and `BackendSession` are all independently
identified entities with their own lifecycles.

C) The shared model is only an immutable projection. Identity remains in the
existing checkpoint state and filesystem, with no new aggregate.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. User: "A looks right, but draw me a mermaid erd for it"

### Q-FD2: Authoritative run state and checkpoint projection

Data decision recorded: the user answered "C" to the v2 data question, so v2
may start fresh and does not need to read or migrate v1 run history or loop
checkpoints. FR-7.3 now permits a new local store or a changed checkpoint
schema. FR-7.8 requires one shared run model for v2-created runs. What should
own authoritative run state in v2?

A) Keep the current SQLite run state and loop-checkpoint shape as the only
persisted store for v2-created runs. The shared `Run` is an in-memory aggregate
that maps to and from that shape. V1 data is ignored, not migrated. (Recommended)

B) Make the shared `Run` authoritative and define a new v2 local persistence
owned by the shared core. The current checkpoint becomes an export format or is
retired.

C) Dual-write the shared `Run` and the current checkpoint as peers.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Existing SQLite run state and loop-checkpoint shape stay authoritative for v2-created runs; the shared Run maps to and from it; v1 data is ignored.

### Q-FD3: Backend session lifecycle ownership

FR-7.5 selects one internal backend contract with a run-scoped lifecycle.
NFR-7.3 requires correct failure, cancellation, and cleanup behavior. Who owns
the backend session state machine?

A) The backend session is a run-scoped execution handle. It exposes prepare,
provision, execute, export, cancel, and close operations with typed results.
The run aggregate and engine drive when those operations happen; the backend
does not own run state transitions. (Recommended)

B) The domain models backend session states such as created, prepared,
running, cancelling, and closed as a first-class shared state machine across
all backends.

C) The backend session is stateless per step and the domain owns every
lifecycle detail around each call.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The backend session is a run-scoped execution handle with typed prepare, provision, execute, export, cancel, and close operations; the run aggregate and engine drive lifecycle transitions, and the backend owns none.

### Q-FD4: Step outcome, retry, routing, and verdict ownership

FR-7.7 requires one step execution path. Q-AD5 keeps traversal, routing,
retries, and verdicts in the graph and stage nodes. Where do those decisions
live in the domain model?

A) A step attempt owns its outcome and backend result. The stage node and
graph decide routing, retries, and verdicts. The run aggregate records the
resulting step outcome. The backend never decides any of them. (Recommended)

B) The run aggregate owns retry and verdict policy, and stage nodes only
execute commands.

C) The backend returns a verdict and retry recommendation that the graph
follows.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. A step attempt owns its outcome and backend result; the stage node and graph decide routing, retries, and verdicts; the run aggregate records the resulting step outcome; the backend decides none of them.

### Q-FD5: Fanout aggregation and child failure semantics

FR-7.9 selects one backend for the whole fanout. FR-7.11 keeps progress in
memory. What must the fanout aggregate guarantee about child runs and
failures?

A) One fanout aggregate owns entries and the final outcome. One backend choice
applies to every entry. A child failure does not abort its siblings unless the
operator cancels the fanout. Progress is in memory and is lost on process
exit. (Recommended)

B) The first child failure cancels every other child.

C) The fanout only displays progress and has no aggregate or failure
semantics.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. One fanout aggregate owns entries and the final outcome; one backend choice applies to every entry; a child failure does not abort its siblings unless the operator cancels; progress is in memory and is lost on process exit.

### Q-FD6: Actors and authority

FR-7.12 keeps unit 7 single-operator and local. FR-7.14 preserves existing
safety boundaries. FR-7.17 makes the backend an internal extension point. Who
may start, cancel, and observe runs and fanouts, and what authority does a
backend have?

A) The single local operator acts through the existing CLI and local UI. The
engine owns orchestration. The backend executes only prepared work and cannot
route, retry, cancel other runs, or change the view shape. (Recommended)

B) The backend shares lifecycle authority with the engine.

C) The local UI and CLI are independent actors with separate authority.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The single local operator acts through the existing CLI and local UI. The engine owns orchestration. The backend executes only prepared work and cannot route, retry, cancel other runs, or change the view shape.
