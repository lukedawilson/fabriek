# Component Methods - Unit 7 Shared Core with a Local Backend Seam


> **Functional Design refinement (2026-12-05):** `RunCoordinator` and
> `FanoutOrchestrator` are not retained as separate v2 services. Run
> lifecycle is realized by the `Run` aggregate plus the existing
> `run_pipeline` entry point and `GraphRunner` port. Fanout lifecycle is
> realized by the `Fanout` aggregate plus the `FanoutLauncher` port. The
> names below are retained as Application Design history; Code Generation
> follows the approved Functional Design aggregate model. Backend/session cancel operations are internal interruption cleanup, not a CLI or UI feature.

**Status**: Application Design artifact, generated 2026-12-05.
**Boundary**: this file defines signatures and high-level purpose. Detailed
business rules, invariants, and lifecycle edge cases belong to Functional
Design.

## BackendContract

| Method or property | Purpose | Input | Output |
| --- | --- | --- | --- |
| `BackendProvider.name` | Stable registry name for the backend family | None | `str` |
| `BackendProvider.capabilities` | Declare supported lifecycle operations and backend traits | None | `BackendCapabilities` |
| `BackendProvider.open(request)` | Create one run-scoped session | `BackendOpenRequest` | `BackendSession` |
| `BackendSession.prepare(request)` | Prepare run-scoped resources, workspace, and session state | `PrepareRequest` | `PreparedWorkspace` |
| `BackendSession.provision(command, env)` | Run the step setup hook into the prepared workspace | setup command, environment mapping | `None`, raises `BackendError` on failure |
| `BackendSession.execute(request)` | Execute one prepared step request | `ExecutionRequest` | `ExecutionResult` |
| `BackendSession.export(request)` | Export workspace changes or artifacts for the run | `ExportRequest` | `ExportReport` |
| `BackendSession.cancel(reason)` | Request cancellation of the run-scoped work | cancellation reason | `None` |
| `BackendSession.close()` | Best-effort idempotent resource cleanup | None | `None` |

The methods may be asynchronous. The Docker implementation may wrap the
existing synchronous sandbox operations internally. The contract must keep the
same lifecycle order and error classification for every backend.

## BackendRegistry

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `BackendRegistry.register(provider)` | Register one named provider | `BackendProvider` | `None`; duplicate names raise |
| `BackendRegistry.get(name)` | Resolve a registered provider | backend name | `BackendProvider`; unknown names raise |
| `BackendRegistry.names()` | List registered backend names for diagnostics | None | ordered tuple of names |
| `BackendRegistry.open(name, request)` | Resolve and open one session through the registry | backend name, `BackendOpenRequest` | `BackendSession` |

The registry is a plain in-process object. It does no entry-point discovery in
unit 7. The engine composition owns registration.

## RunModel

| Method or function | Purpose | Input | Output |
| --- | --- | --- | --- |
| `RunSnapshot.from_state(state)` | Build the immutable shared run view | checkpoint-compatible `LoopState` | `RunSnapshot` |
| `StepResult.from_state(state, step_name)` | Build one immutable step result | `LoopState`, step name | `StepResult` |
| `run_snapshot_from_loop_state(state)` | Explicit lossless run projection mapper | `LoopState` | `RunSnapshot` |
| `loop_state_from_run_snapshot(snapshot)` | Explicit reverse mapper for persistence | `RunSnapshot` | `LoopState` |
| `RunSnapshot.with_update(update)` | Return a new snapshot with one update applied | mapping of changed fields | `RunSnapshot` |
| `RunSnapshot.artifacts` | Read-only artifact mapping | None | mapping of artifact name to path or value |
| `RunSnapshot.step_results` | Read-only step outcomes | None | ordered mapping of step name to `StepResult` |

The mappers must be tested in both directions. They must not drop unknown
`LoopState` keys that the current checkpoint or history can contain.

## Run aggregate lifecycle

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `Run.start(request)` | Validate and initialize one run without starting traversal | `RunStartRequest` | `RunSnapshot` |
| `Run.run(request)` | Start the run and invoke the pipeline runner to completion | `RunRequest` | `RunSnapshot` |
| `Run.cancel(reason)` | Request interruption cleanup and close the session | reason | `None` |
| `Run.finish()` | Finalize the run, export if needed, and close the session | None | `RunSnapshot` |
| `Run.snapshot()` | Return the current shared run view | None | `RunSnapshot` |

`Run` delegates traversal to a `PipelineRunner` port. It does not parse stage
routing, decide retries, or interpret verdicts.

## PipelineRunner port

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `PipelineRunner.run(request, backend_session)` | Traverse the pipeline using the shared run model and the active backend session | `PipelineRunRequest`, `BackendSession` | `RunSnapshot` |
| `PipelineRunner.cancel(run_id)` | Stop traversal at the next safe boundary | run id | `None` |

`GraphRunner` in `engine/graph.py` implements this port with LangGraph.

## StepExecutor

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `StepExecutor.provision(session, setup_cmd, env)` | Run one step setup hook through the session | `BackendSession`, setup command, environment | `None` |
| `StepExecutor.execute(session, request)` | Execute one prepared step through the session | `BackendSession`, `ExecutionRequest` | `ExecutionResult` |
| `StepExecutor.to_step_result(step_name, result, attempt)` | Normalize a backend result for the shared run model | step name, `ExecutionResult`, attempt | `StepResult` |

Every stage-node kind calls this component. The stage node still decides what
to do with the result, including retries, routing, and verdict handling.

## FanoutModel

| Method or property | Purpose | Input | Output |
| --- | --- | --- | --- |
| `FanoutProgress.entry_started(entry)` | Record an entry starting | `FanoutEntry` | `None` |
| `FanoutProgress.entry_final(entry, state, message)` | Record a terminal entry state | entry, state, message | `None` |
| `FanoutProgress.repo_started(repo)` | Record a repository starting | repository identity | `None` |
| `FanoutProgress.finish()` | Mark the fanout complete | None | `None` |
| `FanoutProgress.snapshot()` | Return a consistent immutable view | None | `FanoutSnapshot` |

The existing thread-safety and state transitions are preserved. Progress is
in memory only.

## Fanout aggregate and FanoutLauncher

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `Fanout.plan(request, backend_name)` | Start one fanout with one backend selected for all entries | `FanoutRequest`, backend name | `FanoutSnapshot` |
| `Fanout.snapshot()` | Return the current fanout view | None | `FanoutSnapshot` |
| `Fanout.cancel(reason)` | Mark active entries interrupted during cleanup | reason | `None` |
| `Fanout.finish()` | Assemble the final result and stop observation | None | `FanoutSnapshot` |
| `FanoutLauncher.launch(request)` | Start child runs | `FanoutLaunchRequest` | `FanoutHandle` |
| `FanoutLauncher.observe(handle)` | Observe child progress and completion | `FanoutHandle` | `FanoutObservation` |
| `FanoutLauncher.cancel(handle, reason)` | Cancel child runs for interruption cleanup | `FanoutHandle`, reason | `None` |

The local launcher implements this port with the existing parent and child
process model. The orchestrator does not spawn processes itself.

## ViewReadModel

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `ViewReadModel.run_page(run_id)` | Build the current graph and stage page payload | run id | `ViewPayload` |
| `ViewReadModel.fanout_page()` | Build the current fanout page payload | None | `ViewPayload` |
| `ViewReadModel.history_page(filters)` | Build the current history page payload | filters | `ViewPayload` |
| `ViewReadModel.stats_page(filters)` | Build the current stats page payload | filters | `ViewPayload` |
| `RunViewSource.load(run_id)` | Supply run data to the read model | run id | `RunSnapshot` or `None` |
| `FanoutViewSource.snapshot()` | Supply fanout data to the read model | None | `FanoutSnapshot` or `None` |

The read model returns existing payload shapes. It does not render HTML and
does not serve HTTP.

## Engine composition and adapters

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `build_backend_registry()` | Build the production registry with Docker registered | None | `BackendRegistry` |
| `build_backend_registry(extra_providers)` | Build a registry with explicit test or prototype providers | provider mapping or iterable | `BackendRegistry` |
| `select_backend(registry, name)` | Select a provider by name through the registry | registry, backend name | `BackendProvider` |
| `GraphRunner.run(request, session)` | Traverse the pipeline with LangGraph and the shared run model | `PipelineRunRequest`, `BackendSession` | `RunSnapshot` |
| `LocalFanoutLauncher.launch(request)` | Start the existing local child process farm | `FanoutLaunchRequest` | `FanoutHandle` |
| `LocalFanoutLauncher.observe(handle)` | Read child process progress and completion | handle | `FanoutObservation` |
| `LocalFanoutLauncher.cancel(handle, reason)` | Terminate child processes through the existing signal path | handle, reason | `None` |

`build_backend_registry(extra_providers)` is the code-only test and prototype
seam. It is not exposed on the CLI and is not a public plugin API.

## Docker and host adapters

| Method | Purpose | Input | Output |
| --- | --- | --- | --- |
| `DockerBackendProvider.open(request)` | Open one Docker run-scoped session | `BackendOpenRequest` | `DockerBackendSession` |
| `DockerBackendSession.prepare(request)` | Materialize export, image, and run containers | `PrepareRequest` | `PreparedWorkspace` |
| `DockerBackendSession.provision(command, env)` | Run a setup hook in the provision container | setup command, environment | `None` |
| `DockerBackendSession.execute(request)` | Execute a step in the Docker sandbox | `ExecutionRequest` | `ExecutionResult` |
| `DockerBackendSession.export(request)` | Sync the export back to the workspace | `ExportRequest` | `ExportReport` |
| `DockerBackendSession.cancel(reason)` | Stop active containers and proxies | reason | `None` |
| `DockerBackendSession.close()` | Reap containers, proxies, network, and audit events | None | `None` |
| `HostProcessBackendProvider.open(request)` | Open a host-process test session | `BackendOpenRequest` | `HostProcessBackendSession` |
| `HostProcessBackendSession.prepare(request)` | Create a temporary workspace for the run | `PrepareRequest` | `PreparedWorkspace` |
| `HostProcessBackendSession.provision(command, env)` | Run setup on the host in the temporary workspace | setup command, environment | `None` |
| `HostProcessBackendSession.execute(request)` | Execute a step in the temporary workspace | `ExecutionRequest` | `ExecutionResult` |
| `HostProcessBackendSession.export(request)` | Copy or report temporary workspace results | `ExportRequest` | `ExportReport` |
| `HostProcessBackendSession.cancel(reason)` | Stop the host process for the run | reason | `None` |
| `HostProcessBackendSession.close()` | Remove temporary run resources | None | `None` |
