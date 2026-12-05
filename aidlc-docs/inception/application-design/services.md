# Services - Unit 7 Shared Core with a Local Backend Seam


> **Functional Design refinement (2026-12-05):** `Run` and
> `Fanout` are not retained as separate v2 services. Run
> lifecycle is realized by the `Run` aggregate plus the existing
> `run_pipeline` entry point and `GraphRunner` port. Fanout lifecycle is
> realized by the `Fanout` aggregate plus the `FanoutLauncher` port. The
> names below are retained as Application Design history; Code Generation
> follows the approved Functional Design aggregate model. Backend/session cancel operations are internal interruption cleanup, not a CLI or UI feature.

**Status**: Application Design artifact, generated 2026-12-05.
**Domain Standards note**: this document is a descent audit, not a service-layer
proposal. It records where behavior already belongs and what, if anything, must
be extracted. It does not propose a Repository, DAO, generic persistence
abstraction, new deployable service, broker, queue, or network hop.

## Service boundary summary

Unit 7 adds no deployed service. The only new application-level collaborators
are in-process objects:

| Collaborator | Kind | Boundary |
| --- | --- | --- |
| `Run` aggregate | Aggregate root | Owns one local run lifecycle and backend session scope |
| `Fanout` aggregate | Aggregate root | Owns one fanout group and interruption transitions |
| `StepExecutor` | In-process execution service | Executes one prepared step through the active backend session |
| `ViewReadModel` | In-process read-model service | Builds existing page payloads from injected sources |
| `EngineComposition` | Composition root | Registers and selects a backend; not a domain service |

The existing CLI, local HTTP viz server, child processes, and SQLite files
remain the only process and transport boundaries. The local fanout launcher
keeps using child processes and its existing protocol.

## Descent audit

The descent order is helper, value object, entity method, new entity, domain
service, application service. A lower row is used only when no higher row can
own the behavior without weakening the model.

| Capability | Helper | Value object | Entity method | New entity | Domain service | Application service |
| --- | --- | --- | --- | --- | --- | --- |
| Validate and load a pipeline | Existing `core.config` loader | `PipelineConfig`, `StepConfig` | None | None | None | Existing CLI and config loader |
| Start a run and open a backend session | Existing CLI argument handling | `RunStartRequest`, `BackendOpenRequest` | None | None at Application Design; Functional Design decides run identity | None | `Run.start` |
| Prepare and execute one step | Existing workspace and mount helpers | `ExecutionRequest`, `ExecutionResult` | None | None | `StepExecutor` | `Run` through the pipeline runner |
| Run the pipeline graph | Existing `engine.graph` | `RunSnapshot` | None | None | `GraphRunner` through the `PipelineRunner` port | `Run.run` |
| Persist and resume a run | Existing `SqliteSaver` and state files | `RunSnapshot`, `StepResult` | None | None | `RunProjection` mappers | `Run.finish` and `GraphRunner` |
| Select one backend for a run | Existing configuration and registry lookup | `BackendCapabilities` | None | None | `BackendRegistry` | `EngineComposition` |
| Launch a fanout group | Existing manifest loader | `FanoutRequest`, `FanoutEntry` | None | None | `Fanout` | `Fanout.plan` |
| Observe and cancel fanout children | Existing process helpers | `FanoutObservation`, `FanoutSnapshot` | None | None | `Fanout` | `Fanout` and `LocalFanoutLauncher` |
| Build local page payloads | Existing reporting sources and metrics | `ViewPayload`, `ViewReadModel` inputs | None | None | `ViewReadModel` | Local viz server |
| Serve the local pages | Existing HTTP handlers and assets | None | None | None | None | Existing `viz.server` |

No row needs a new entity at Application Design. Functional Design will decide
whether `Run`, `StepAttempt`, `Fanout`, or `BackendSession` have entity
identity and lifecycle rules. This stage defines only the value objects and
ports required by component signatures.

## Orchestration flows

### Local single run

1. `cli` parses the existing invocation and loads the existing pipeline
   configuration.
2. `EngineComposition` builds the internal registry and selects the Docker
   provider by name. Unit 7 has no CLI backend selector.
3. `Run.start` asks the provider to open a run-scoped
   `BackendSession` and creates the initial `RunSnapshot`.
4. `Run.run` invokes the `PipelineRunner` port. `GraphRunner`
   traverses the existing LangGraph state graph and keeps the current routing,
   retry, verdict, and checkpoint behavior.
5. Each stage-node kind prepares an `ExecutionRequest` and calls
   `StepExecutor`. Agent, brief, command, and action steps all use this path.
6. `StepExecutor` calls `BackendSession.provision` or
   `BackendSession.execute` and returns an `ExecutionResult`.
7. The stage node interprets the result, updates the shared run view, and
   hands control back to the graph.
8. `Run.finish` asks the session to export when required, closes
   the session, and returns the final `RunSnapshot`.

### Local fanout

1. `cli` and `engine.fanout` keep the existing fanout invocation and manifest
   loading.
2. `Fanout.plan` selects one backend for the whole fanout and
   creates the shared `FanoutSnapshot`.
3. `LocalFanoutLauncher` starts the existing child processes and reports
   observations into the shared progress model.
4. `Fanout` handles cancellation and final assembly. It does not
   spawn processes itself.
5. The existing console output and local fanout page consume the same live
   state through `ViewReadModel`.

### Local view serving

1. The existing local HTTP server receives a page request.
2. `ViewReadModel` requests run or fanout snapshots from injected sources.
3. The read model returns the existing payload shape.
4. The server renders the existing page markup and assets. No markup, CSS, or
   asset pipeline behavior changes.

## Communication and consistency rules

- All new collaboration is in-process and synchronous at the call site, with
  asynchronous backend methods where required.
- No new daemon, broker, queue, socket protocol, or network hop is introduced.
- The backend contract is one-way: orchestration calls the backend. The
  backend never calls routing, retry, verdict, fanout, or view code.
- The shared run model is the only cross-component run representation.
  `LoopState` and the SQLite checkpoint remain the persistence projection.
- Fanout progress remains in memory. No fanout state is persisted in unit 7.
- The view read model is read-only and does not mutate run or fanout state.
- Existing safety boundaries remain in force: sandbox execution, egress,
  redaction, path containment, and git credential cleanup are not relaxed.

## Patterns deliberately not introduced

| Pattern | Why not |
| --- | --- |
| Repository or DAO | Existing `LoopState` and SQLite checkpoint remain authoritative; a repository would add a persistence abstraction the unit does not need |
| Generic event bus | All new collaboration is direct in-process calls; fanout already has its own process protocol |
| Public plugin API | Deferred to unit 14; unit 7 has an internal registry only |
| Backend-per-step or mixed-backend fanout | Requirements select one backend per run and one backend for the whole fanout |
| Distributed or persisted fanout store | Requirements preserve in-memory fanout progress only |
| New UI service | The existing local viz server remains the only UI surface |
