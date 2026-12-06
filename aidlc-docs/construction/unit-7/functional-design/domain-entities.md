# Unit-7 Functional Design - Domain Entities

> **Status: APPROVED (2026-12-05T19:27:25Z).**
> This model is derived from the approved unit-7 requirements, the approved
> application design, and the six Domain Exposition answers in
> `aidlc-docs/construction/plans/unit-7-functional-design-plan.md`.
> Unit 7 is a local v2 refactor. V1 run data is not required to remain
> readable; v2-created runs use the existing SQLite run state and
> loop-checkpoint shape.

## Domain Exposition Trace (DOMAIN-03)

| Domain concept | Exposition answer it came from |
| --- | --- |
| `Run` aggregate root | Q-FD1 A: `Run` is the aggregate root and owns its step attempts |
| `StepAttempt` entity | Q-FD1 A plus Q-FD4 A: attempts belong to a run and own their outcome and backend result |
| `Fanout` aggregate root | Q-FD1 A: fanout is a separate aggregate root |
| `FanoutEntry` entity | Q-FD1 A plus Q-FD5 A: entries belong to the fanout and own their own lifecycle |
| `BackendSession` port | Q-FD1 A plus Q-FD3 A: a run-scoped execution handle, not a persisted entity |
| Run persistence and checkpoint projection | Q-FD2 A: the existing SQLite and checkpoint shape remains authoritative for v2-created runs |
| Step outcome, retry, routing, and verdict split | Q-FD4 A: the attempt owns its result; stage nodes and graph decide routing, retries, and verdicts |
| Fanout final outcome and child-failure behavior | Q-FD5 A: one aggregate owns entries and the final outcome; child failure does not cancel siblings |
| Operator and backend authority | Q-FD6 A: one local operator through CLI and UI; engine owns orchestration; backend executes only prepared work |
| `RunSnapshot`, `FanoutSnapshot`, `ViewPayload` | FR-7.10 and the application design ViewReadModel component |

The model also uses existing concepts that are not new domain types:
`PipelineConfig`, `StepConfig`, `Result`, `Verdict`, `FailureClass`,
`MountSet`, and `EgressPolicy` remain the approved core configuration and
value objects.

## Aggregates

### Run (aggregate root)

One `Run` represents one local pipeline execution for one subject.

| Field | Meaning |
| --- | --- |
| `run_id` | Stable identity. The local implementation may use the checkpoint thread id. |
| `subject` | The loader-resolved or configured subject for the run. |
| `pipeline` | The pipeline definition followed by the run. |
| `status` | `PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, or `CANCELLED`. |
| `attempt` | Current retry-budget attempt number, starting at 1. It does not count resume-prelude replay. |
| `max_attempts` | Retry-budget ceiling from pipeline config or the CLI override. Resume replay does not consume it. |
| `step_attempts` | Ordered `StepAttempt` entities created in the active process; the checkpoint persists the attempt number, verdicts, artifacts, notes, and retries that are the existing attempt record. |
| `verdicts` | Per-step verdict map: `pass`, `fail`, or `unverifiable`. |
| `artifacts` | Per-step captured artifact values. |
| `verified_state` | Engine-verified facts accumulated across steps. |
| `brief_hashes` | Per-step brief input hashes used by the coverage gate. |
| `brief_retries` | Per-step brief coverage retry counts. |
| `notes` | Attempt notes accumulated across the run. |
| `mechanical_notes` | Command and action output notes. |
| `failure_class` | Structural failure classification when the run fails. |
| `failed_step` | Step that hard-failed, when known. |
| `retry_target` | Step the bump node should re-enter, when a retry is pending. |
| `outcome` | Terminal `SUCCEEDED` or `FAILED` outcome, null while active. |
| `started_at`, `finished_at` | Lifecycle timestamps. |

Behaviour:

- `start(subject, pipeline, max_attempts)` creates a pending run and assigns
  the first attempt.
- `begin_step(step_name)` creates the next `StepAttempt` for that step and
  rejects a duplicate `(step_name, attempt_no)`.
- `record_step_result(result)` accepts a completed `StepAttempt`, records its
  outcome and verdict, and updates the aggregate state without allowing the
  backend to choose routing.
- `record_verdict(step_name, verdict)` stores the stage-node decision.
- `request_retry(target)` records the retry target; the graph remains the
  component that decides whether and where to retry.
- `fail(step_name, failure_class)` moves the run to `FAILED`.
- `succeed()` moves the run to `SUCCEEDED` only when the graph reaches the
  success terminal.
- `cancel(reason)` moves a non-terminal run to `CANCELLED` for process
  interruption cleanup; terminal runs are unchanged. It is not a CLI or UI
  cancellation feature.
- `resume_from(checkpoint)` rebuilds the aggregate from a v2 checkpoint and
  records the resume entry point. A missing checkpoint for a resumed run is a
  loud error, not a fresh run.
- `to_checkpoint_state()` projects the aggregate onto the existing
  `LoopState` shape for the SQLite checkpointer.
- `from_checkpoint_state(state)` rebuilds the aggregate from that shape. It reconstructs the current attempt record; v2 does not add a separate attempt-history table.
- `snapshot()` returns an immutable `RunSnapshot`.

`Run` does not spawn containers, call the backend, decide retries, or
interpret verdicts. Those remain application and stage concerns.

### StepAttempt (entity, inside Run)

One `StepAttempt` represents one attempt at one pipeline step.

| Field | Meaning |
| --- | --- |
| `step_name` | Pipeline step name. |
| `attempt_no` | Per-step retry-budget attempt number, starting at 1. |
| `invocation_no` | Monotonic per-run invocation number, incremented for every step execution including resume-prelude replay. |
| `is_replay` | True when this invocation is a resume-prelude replay; it does not consume `max_attempts`. |
| `outcome` | `PASSED`, `FAILED`, `CANCELLED`, or `UNVERIFIABLE`. |
| `backend_result` | `BackendResult` returned by the session, nullable before execution. |
| `failure_class` | Structural failure classification, when the attempt failed. |
| `verified_facts` | Engine-verified facts produced by the attempt. |
| `artifact` | Captured artifact value, when the step produces one. |
| `started_at`, `finished_at` | Attempt timestamps. |

Behaviour:

- `complete(result, outcome)` records the backend result and the stage-node
  outcome. It does not choose routing or retries.
- `cancel(reason)` moves an active attempt to `CANCELLED` during interruption
  cleanup.
- `to_step_result()` returns the immutable step result used by snapshots,
  checkpoint projection, and view payloads.
- `is_terminal()` reports whether the attempt can accept another result.

### Fanout (aggregate root, in memory only)

One `Fanout` represents one local fanout launch across one or more repositories
and entries.

| Field | Meaning |
| --- | --- |
| `fanout_id` | Per-invocation identity. |
| `backend_name` | The single backend selected for every entry. |
| `entries` | Ordered `FanoutEntry` entities. |
| `state` | `STARTING`, `RUNNING`, `FINISHED`, or `CANCELLED`. |
| `interrupted` | Whether operator interruption ended the fanout. |
| `started_at`, `finished_at` | Lifecycle timestamps. |
| `outcome` | `SUCCEEDED`, `FAILED`, or `CANCELLED`, set at finish. |

Behaviour:

- `plan(entries, backend_name)` creates the fanout and validates that exactly
  one backend name is selected.
- `repo_started(repo_name)` marks a repository as running.
- `entry_started(entry)` and `entry_final(entry)` delegate the entry's
  transition to the `FanoutEntry`.
- `repo_finished(repo_name, outcome)` records the repository outcome and marks
  any still-active entries in that repository as aborted.
- `cancel(reason)` marks the fanout interrupted and cancels active entries
  during parent-process interruption cleanup. It is the only operation that
  aborts siblings.
- `finish(exit_code, interrupted)` records the terminal state and outcome.
- `exit_code()` returns 0 only when every entry passed and every repository
  reported success.
- `snapshot()` returns an immutable `FanoutSnapshot`; it is the only read path
  used by the landing page.
- Fanout state is never persisted. A process exit destroys the aggregate.

### FanoutEntry (entity, inside Fanout)

One `FanoutEntry` represents one planned entry, usually one pipeline run in a
repository.

| Field | Meaning |
| --- | --- |
| `repo` | Repository display identity. |
| `slug` | Entry slug. |
| `label` | Display label. |
| `branch` | Branch name when known. |
| `state` | `STARTING`, `RUNNING`, `PASSED`, `FAILED`, `ABORTED`, or `SKIPPED`. |
| `viz_url` | Child live-page URL when available. |
| `started_at`, `finished_at` | Lifecycle timestamps. |

Behaviour:

- `start(viz_url)` moves a planned entry to `RUNNING`.
- `finish(outcome, branch, viz_url)` moves a running entry to its terminal
  state.
- `abort(reason)` moves a starting or running entry to `ABORTED`.
- `to_view_row()` returns the row shape consumed by the fanout page.

## Value Objects

### RunIdentity

Validated identity for one run. It wraps the checkpoint thread id in the local
implementation and rejects empty identities.

### StepOutcome

Closed value set: `PASSED`, `FAILED`, `CANCELLED`, `UNVERIFIABLE`. It carries
no routing information.

### BackendResult

Immutable result of one prepared execution:

- `exit_code`
- `stdout`
- `stderr`
- `duration_seconds`
- `timed_out`
- `wrote_workspace`
- `backend_name`

The result never contains a verdict, retry target, fanout grouping, or view
shape.

### BackendCapabilities

Immutable declaration of what a provider supports: provisioning, execute,
export, cancellation, and remote durable job status. Capabilities do not grant
orchestration authority.

### ExecutionRequest

A prepared request for one step: command, working directory, environment,
mounts, timeout, egress policy, companions, pipeline identity, step identity,
and allowlist. It contains no routing or retry decision.

### RunSnapshot

Immutable projection of a `Run` for orchestration, checkpoint mapping, and
view reads. It contains the run identity, status, attempt, step results,
verdicts, artifacts, verified facts, failure class, and timestamps.

### FanoutSnapshot

Immutable projection of a `Fanout` for the landing page and tests. It contains
the fanout identity, state, summary counts, rows, interruption flag, and
timestamps.

### ViewPayload

The existing page payload shape. It is produced by the view read model and
never written by a backend.

## Ports and application services

### BackendProvider and BackendSession (ports)

`BackendProvider` is a named factory. `BackendSession` is a run-scoped
execution handle with prepare, provision, execute, export, cancel, and close
operations. The session owns resources and returns typed results. It does not
own run transitions, routing, retries, verdicts, fanout grouping, or view
shapes.

The provider and session are ports, not persisted entities. `DockerBackend` is
the production provider. `HostProcessBackend` is a test-only provider under
`tests/support/`. A future external provider implements the same boundary.

### StepExecutor (application service)

`StepExecutor` is justified at descent step 5 because all four stage kinds
(`agent`, `brief`, `command`, `action`) share the same provision and execute
sequence. It contains no business rule: it calls the active session and
normalizes the result. Agent and brief terminal paths use it too.

### FanoutLauncher (port)

`FanoutLauncher` starts, observes, and cancels child runs. The local
parent/child process launcher implements it. It does not own the fanout
aggregate or the final outcome.

### ViewReadModel (read model)

`ViewReadModel` builds existing payloads from injected run and fanout sources.
It is a read model, not a command service. It does not render markup, serve
HTTP, or compute reporting metrics.

### BackendRegistry and EngineComposition (infrastructure)

The registry holds named providers and rejects duplicate or unknown names.
The engine composition registers Docker and the test-only host provider under
explicit test injection. Neither type is a domain service; they are
infrastructure around the backend port.

## Application-design name refinement

The approved application design used the names `RunCoordinator` and
`FanoutOrchestrator`. Functional Design realizes those responsibilities without
creating a domain service with a technical name:

- `RunCoordinator` is realized by the `Run` aggregate plus the existing
  `run_pipeline` application entry point and the `GraphRunner` port.
- `FanoutOrchestrator` is realized by the `Fanout` aggregate plus the existing
  fanout entry points and the `FanoutLauncher` port.
- The name `Orchestrator` is not retained in the domain model. It would
  violate DOMAIN-07.

## ERD

```mermaid
erDiagram
    RUN ||--o{ STEP_ATTEMPT : contains
    RUN ||--|| CHECKPOINT_PROJECTION : persists_as
    RUN }o--|| PIPELINE : follows
    PIPELINE ||--o{ STEP_DEFINITION : defines
    FANOUT ||--o{ FANOUT_ENTRY : contains
    FANOUT_ENTRY }o--|| RUN : launches
    FANOUT }o--|| BACKEND_PROVIDER : selects_one
    BACKEND_PROVIDER ||--o{ BACKEND_SESSION : opens
    BACKEND_SESSION ||--o{ STEP_ATTEMPT : executes
    RUN ||--o{ VIEW_PAYLOAD : projects_to
    FANOUT ||--o{ VIEW_PAYLOAD : projects_to

    RUN {
        string run_id
        string subject
        string status
        int attempt
        int max_attempts
        string failure_class
        string failed_step
        string retry_target
        string outcome
        datetime started_at
        datetime finished_at
    }

    STEP_ATTEMPT {
        string step_name
        int attempt_no
        string outcome
        int exit_code
        bool timed_out
        string failure_class
        datetime started_at
        datetime finished_at
    }

    CHECKPOINT_PROJECTION {
        string thread_id
        string checkpoint_shape
    }

    PIPELINE {
        string name
        int max_attempts
    }

    STEP_DEFINITION {
        string name
        string kind
    }

    FANOUT {
        string fanout_id
        string backend_name
        string state
        bool interrupted
        string outcome
        datetime started_at
        datetime finished_at
    }

    FANOUT_ENTRY {
        string repo
        string slug
        string branch
        string state
        string viz_url
        datetime started_at
        datetime finished_at
    }

    BACKEND_PROVIDER {
        string name
        string capabilities
    }

    BACKEND_SESSION {
        string lifecycle
        string backend_name
    }

    VIEW_PAYLOAD {
        string shape
    }
```

`CHECKPOINT_PROJECTION`, `BACKEND_PROVIDER`, and `BACKEND_SESSION` are
conceptual relationships, not new persisted tables. The only persisted v2
state remains the existing SQLite checkpoint shape.

## Descent Audit (DOMAIN-06)

| Behaviour | Placement | Verdict |
| --- | --- | --- |
| Run identity validation | `RunIdentity` value object | Correct - step 1 |
| Step outcome representation | `StepOutcome` value object | Correct - step 1 |
| Run status transitions | `Run` aggregate methods | Correct - step 2 |
| Step attempt lifecycle | `StepAttempt` entity methods | Correct - step 2 |
| Checkpoint projection | `Run.to_checkpoint_state` and `Run.from_checkpoint_state` | Correct - aggregate owns its persistence form |
| Fanout entry transitions | `FanoutEntry` methods | Correct - step 2 |
| Fanout aggregation and final outcome | `Fanout` aggregate methods | Correct - step 2 |
| Fanout launch and child observation | `FanoutLauncher` port plus existing fanout entry points | Correct - infrastructure port, not a domain service |
| Shared provision and execute sequence | `StepExecutor` application service | Correct - step 5, four stage kinds share it |
| View payload assembly | `ViewReadModel` read model | Correct - read-side projection, not a service |
| Backend registration and selection | `BackendRegistry` and `EngineComposition` infrastructure | Correct - infrastructure around a port, not a domain service |
| Docker execution | `DockerBackendProvider` and `DockerBackendSession` | Correct - adapter behind the port |
| Host execution proof | `HostProcessBackend` in tests | Correct - test adapter behind the same port |

No domain service is introduced. `StepExecutor` is the only application
service, and it is shared by four entry points. `ViewReadModel` is a read
model, not a command service. The registry and composition are infrastructure.

## Domain Standards Rule Coverage

| Rule | Evidence |
| --- | --- |
| DOMAIN-01 Exposition Q&A | Q-FD1 through Q-FD6 in `aidlc-docs/construction/plans/unit-7-functional-design-plan.md`, all answered before this model was written. |
| DOMAIN-02 No premature proposals | The plan asked exposition questions first; this artifact was generated only after all six answers were recorded. |
| DOMAIN-03 Answer-derived model | The Domain Exposition Trace table at the top of this file maps every new domain concept to its answer. |
| DOMAIN-04 Requirements traceability | The Requirements Traceability table below covers every FR-7.x; NFR coverage is in `business-rules.md`. |
| DOMAIN-05 Rich domain model | `Run`, `StepAttempt`, `Fanout`, and `FanoutEntry` carry state-changing behaviour; no delegating entity or behaviourless aggregate is present. |
| DOMAIN-06 Descent audit | The Descent Audit table below assigns every behaviour to a descent step. |
| DOMAIN-07 Services as exceptions | No domain service is introduced. `StepExecutor` is an application service shared by four stage kinds. `ViewReadModel` is a read model. The registry and composition are infrastructure. |
| DOMAIN-08 No persistence abstractions | No repository, DAO, store, or unit-of-work type appears. `Run` owns its checkpoint projection methods; the existing SQLite checkpointer remains infrastructure. |

## Domain Standards Findings

| Rule | Finding | Resolution |
| --- | --- | --- |
| DOMAIN-05 | The application-design name `FanoutOrchestrator` would be a technical service name. | Resolved: the behaviour lives on the `Fanout` aggregate; the launcher is a port; the name is not retained. |
| DOMAIN-07 | `RunCoordinator` could be read as a 1:1 service layer over the graph entry point. | Resolved: lifecycle behaviour lives on `Run`; traversal stays in the existing `run_pipeline`/`GraphRunner` entry path; no domain service is added. |
| DOMAIN-08 | The design must not introduce a repository or persistence abstraction. | Compliant: `Run` owns its checkpoint projection methods; the SQLite checkpointer remains the existing infrastructure, not a repository type. |

No unresolved Domain Standards findings.

## Requirements Traceability

| Requirement | Domain home |
| --- | --- |
| FR-7.1 Local pure refactor only | All types remain local; no Kubernetes or AKS concept appears |
| FR-7.2 V2 release and compatibility | `Run` and v2 persistence boundary; no v1 compatibility type |
| FR-7.3 V2 data boundary | `Run` checkpoint projection; v1 data is outside the model |
| FR-7.4 Single orchestration authority | `Run` lifecycle methods plus existing `run_pipeline`/`GraphRunner` flow |
| FR-7.5 Backend execution contract | `BackendProvider`, `BackendSession`, `BackendCapabilities`, `ExecutionRequest`, `BackendResult` |
| FR-7.6 Dependency direction | Ports and adapters; shared core has no adapter import |
| FR-7.7 One step execution path | `StepExecutor` used by agent, brief, command, and action |
| FR-7.8 Shared run model and v2 persistence | `Run`, `StepAttempt`, `RunSnapshot`, checkpoint projection |
| FR-7.9 Shared fanout model | `Fanout`, `FanoutEntry`, `FanoutSnapshot`, `FanoutLauncher` |
| FR-7.10 Shared view model | `ViewReadModel`, `ViewPayload` |
| FR-7.11 In-memory fanout | `Fanout` has no persistence type; state is process-local |
| FR-7.12 Local operator and credentials | No auth, remote, or tenancy type appears |
| FR-7.13 Deferred external backend seam | Only internal ports and registry appear |
| FR-7.14 Existing safety boundaries | `ExecutionRequest` carries existing mounts, egress, and allowlist; no new authority |
| FR-7.15 End-to-end regression | `HostProcessBackend` and Docker adapter exercise the same ports |
| FR-7.16 Versioned, reversible delivery | Model is separable into the slices in the application design |
| FR-7.17 Internal backend pluggability | `BackendRegistry` plus the test-only host provider registered through the same path |

NFR coverage: NFR-7.1 to NFR-7.13 are carried by the rules in
`business-rules.md` and the properties in `business-logic-model.md`.

## Remediation amendment 2026-12-06 (plan 086)

- **Persisted attempt list**: `LoopState.step_attempts` is the checkpoint carrier
  for every attempt record. It maps to `RunSnapshot.step_attempts`
  (`StepAttemptRecord`), which holds complete and explicitly written incomplete
  records. `RunSnapshot.step_results` remains the view-facing tuple of completed
  results only. This is a list in the existing `LoopState` mapping, not a new
  table.
- **Attempt identity**: `StepAttempt.attempt_no` is per step; `invocation_no`
  is global across the run; `is_replay` is true only for a step executed from
  the explicit `resume_prefix` replay prelude. An in-place pending-node
  continuation is a continuation and records `is_replay=False`.
- **Step result facts**: `StepResult` carries `invocation_no`, `is_replay`,
  `duration_seconds`, and `wrote_workspace` in addition to the outcome and
  execution facts, so a restored `BackendResult` is complete. Raw stdout and
  stderr are not persisted in the run model; they remain in logs and notes.
- **Outcome-only attempts**: agent and brief attempts complete with a verdict,
  failure class, and outcome only. They do not invent one `BackendResult` and
  do not claim per-command execution facts for multiple terminal commands.
  Command and sandbox-action attempts carry their single `BackendResult`.
- **Docker peer backend**: the backend implementation lives in
  `fabriek.backends.Docker`, not `fabriek.engine`; the engine `Sandbox`
  boundary and shared execution value types remain the stage-facing surface.
