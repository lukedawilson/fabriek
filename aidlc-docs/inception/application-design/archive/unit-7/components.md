# Components - Unit 7 Shared Core with a Local Backend Seam


> **Functional Design refinement (2026-12-05):** `RunCoordinator` and
> `FanoutOrchestrator` are not retained as separate v2 services. Run
> lifecycle is realized by the `Run` aggregate plus the existing
> `run_pipeline` entry point and `GraphRunner` port. Fanout lifecycle is
> realized by the `Fanout` aggregate plus the `FanoutLauncher` port. The
> names below are retained as Application Design history; Code Generation
> follows the approved Functional Design aggregate model. Backend/session cancel operations are internal interruption cleanup, not a CLI or UI feature.

**Status**: Application Design artifact, generated 2026-12-05.
**Scope**: local, behavior-preserving refactor. No Kubernetes/AKS code, no
storage migration, no public plugin API, and no UI redesign.

## Component view

The design has one shared core, one internal backend adapter boundary, and
local composition in the engine. The Docker backend and the test host backend
are siblings behind the same contract. The future Kubernetes backend is a
third sibling, loaded through the same engine composition path when it exists.

## New components

| Component | Location | Purpose | Responsibilities | Key interfaces |
| --- | --- | --- | --- | --- |
| **BackendContract** | `src/fabriek/core/backend/` | Dependency-free backend contract | Define provider, session, capability, request, result, export, cancellation, and error value types. Define the lifecycle order. Define no Docker or Kubernetes concept. | `BackendProvider`, `BackendSession`, `BackendCapabilities`, `BackendOpenRequest`, `PreparedWorkspace`, `ExecutionRequest`, `ExecutionResult`, `ExportRequest`, `ExportReport`, `BackendError` |
| **BackendRegistry** | `src/fabriek/core/backend/registry.py` | Internal named provider registry | Register providers by name, reject duplicate names, reject unknown names, expose the registered names, and create providers through the registry. It never imports an adapter. | `BackendRegistry.register`, `BackendRegistry.get`, `BackendRegistry.names` |
| **RunModel** | `src/fabriek/core/run/` | Shared run aggregate and immutable snapshots | Own run start, backend session scope, the pipeline-runner call, finalization, interruption cleanup, checkpoint projection, and the immutable run/step snapshots. It does not parse the pipeline, route steps, or decide retries. | `Run`, `RunSnapshot`, `StepResult`, `RunProjection`, `run_snapshot_from_loop_state`, `loop_state_from_run_snapshot` |
| **StepExecutor** | `src/fabriek/core/orchestration/step_executor.py` | Single execution path for prepared steps | Call `provision` and `execute` on the active session, normalize the shared result, and return the backend outcome. It does not decide the next step, retry policy, or verdict. | `StepExecutor.provision`, `StepExecutor.execute` |
| **FanoutModel** | `src/fabriek/core/fanout/` | Shared fanout aggregate and progress model | Promote the existing thread-safe `FanoutProgress` behavior into the shared core. Own the fanout entries, interruption transitions, and final aggregation; use the `FanoutLauncher` port for launch and observation. Keep progress in memory only. | `Fanout`, `FanoutSnapshot`, `FanoutEntry`, `FanoutProgress` |
| **FanoutLauncher** | `src/fabriek/core/fanout/launcher.py` | Launcher port | Define launch, observation, and cancellation operations for a fanout execution. The local parent/child process launcher implements it. | `FanoutLauncher.launch`, `FanoutLauncher.observe`, `FanoutLauncher.cancel` |
| **ViewReadModel** | `src/fabriek/core/view/` | Shared read model for the current local UI | Build the existing page payloads for graph, stage, fanout, stats, and history from injected run and fanout sources. Return data only. It does not render markup, serve HTTP, or compute metrics. | `ViewReadModel.run_page`, `ViewReadModel.fanout_page`, `ViewReadModel.history_page`, `ViewReadModel.stats_page` |
| **DockerBackendPackage** | `src/fabriek/backends/docker/` | Built-in backend adapter package | Implement the backend provider and session over the existing Docker run-scoped sandbox. Own Docker-specific helpers. Depend on `fabriek.core` only. | `DockerBackendProvider`, `DockerBackendSession` |
| **HostProcessBackend** | `tests/support/host_backend.py` | Test-only host-process backend | Implement the same provider and session contract using host processes and temporary directories. Prove real factory selection and shared orchestration without Docker. It is never exported from the runtime package and is not user-selectable. | `HostProcessBackendProvider`, `HostProcessBackendSession` |
| **EngineComposition** | `src/fabriek/engine/compose.py` | Local composition root | Build the registry, register built-in Docker, accept an explicit registry or provider injection for tests and prototypes, and select the backend by name. Unit 7 uses code-only selection. No CLI or environment selector. | `build_backend_registry`, `select_backend` |
| **LocalFanoutLauncher** | `src/fabriek/engine/repo_fanout.py` | Local fanout launcher adapter | Implement `FanoutLauncher` with the existing local parent/child process behavior. Feed the shared fanout model and preserve current console and page behavior. | `LocalFanoutLauncher.launch`, `LocalFanoutLauncher.observe`, `LocalFanoutLauncher.cancel` |

## Modified components

| Component | Location | Change |
| --- | --- | --- |
| **GraphRunner** | `src/fabriek/engine/graph.py` | Keep the LangGraph state graph and SQLite checkpointer. Use `RunModel` mappers when reading and writing checkpoint state. Expose the pipeline-runner operation used by the `Run` aggregate. Keep traversal, routing, retry, and verdict semantics in the stage layer. |
| **StageNodes** | `src/fabriek/engine/stages.py` | Keep the agent, brief, command, action, router, and bump nodes. Replace each direct backend call with `StepExecutor`. Keep all traversal, retry, routing, verdict, artifact, and note semantics here. |
| **AgentExecution** | `src/fabriek/engine/agents.py` | Keep SDK agent loading and the terminal tool. Route the terminal command path through `StepExecutor` so agent steps use the same execution path as other step kinds. |
| **SandboxSurface** | `src/fabriek/core/execution/` | The shared execution value types, `Sandbox` boundary, mounts, companions, egress policy, process helpers, presets, and seccomp resolution live in the neutral core package. The Docker implementation and Docker-specific helpers live in `fabriek.backends.docker`. The engine compatibility facade is deleted. |
| **FanoutEntryPoint** | `src/fabriek/engine/fanout.py` | Keep fanout argument handling and local composition. Use the `Fanout` aggregate and `LocalFanoutLauncher`. Preserve current CLI behavior and console output. |
| **Cli** | `src/fabriek/engine/cli.py` | Compose the engine through `EngineComposition`. Keep the existing CLI options and exit behavior. Do not add a backend flag or environment selector in unit 7. |
| **VizServer** | `src/fabriek/viz/server.py` | Serve the existing pages from `ViewReadModel` outputs. Keep the current routes, HTML, assets, and fanout page behavior. |
| **RunsView** | `src/fabriek/viz/runs_view.py` | Move reusable history projections behind `ViewReadModel` where they fit. Keep compatibility for existing payload tests during the slice, then remove duplicate logic. |
| **HistorySources** | `src/fabriek/reporting/sources.py` | Keep run-history discovery and `RunRecord` as an input source to `ViewReadModel`. No new persistence abstraction. |

## Unchanged components

| Component | Purpose |
| --- | --- |
| **PipelineConfig and core value objects** (`src/fabriek/core/config.py`, `failure.py`, `paths.py`, `results.py`, `verdict.py`) | Existing strict pipeline schema, failure classification, results, and verdict values |
| **Document loaders** (`src/fabriek/engine/loaders.py`, `registry.py`) | Existing loader selection, plan and AI-DLC document loading, and extension registry |
| **Reporting metrics and render** (`src/fabriek/reporting/metrics.py`, `render.py`) | Existing metrics and report rendering |
| **Viz pages and assets** (`src/fabriek/viz/page.py`, `assets/`) | Existing local pages, markup, CSS, and generated asset pipeline |
| **Pipeline format and CLI invocations** | No pipeline, agent, profile, recipe, env, or invocation changes |
| **SQLite checkpoint and run history** | Existing files and schema remain authoritative |

## Domain objects and ports

| Type | Kind | Notes |
| --- | --- | --- |
| `BackendProvider` | Port | Named factory for one backend family. Declares capabilities and opens a run-scoped session. |
| `BackendSession` | Port | Run-scoped lifecycle: prepare, provision, execute, export, cancel, close. |
| `BackendCapabilities` | Value object | Declares supported lifecycle operations and backend traits. It does not grant orchestration behavior. |
| `ExecutionRequest` | Value object | Prepared step command, environment, working directory, mounts, timeout, egress, and companions. No routing or retry data. |
| `ExecutionResult` | Value object | Exit code, output, duration, timeout flag, and backend identity. |
| `PrepareRequest` / `PreparedWorkspace` | Value objects | Run-scoped workspace preparation inputs and the prepared handle. |
| `ExportRequest` / `ExportReport` | Value objects | Workspace or artifact export request and its result. |
| `RunSnapshot` | Value object | Immutable projection of a run for orchestration, view, and checkpoint mapping. |
| `StepResult` | Value object | Immutable step outcome for run mapping and view projection. |
| `FanoutSnapshot` / `FanoutEntry` | Value objects | In-memory fanout state and one entry. |
| `ViewPayload` | Value object | Existing page payload shape, built from run and fanout snapshots. |

Detailed invariants, relationships, and the ERD belong to Functional Design.
This application design names only the value objects and ports needed to make
component signatures precise.

## Requirements coverage

| Requirement | Components |
| --- | --- |
| FR-7.1, FR-7.2 | EngineComposition, Cli, ViewReadModel; no pipeline or CLI surface changes |
| FR-7.3, FR-7.8 | RunModel, Run aggregate, GraphRunner, SQLite checkpoint projection |
| FR-7.4, FR-7.7 | Run aggregate, StepExecutor, StageNodes, BackendContract |
| FR-7.5, FR-7.17 | BackendContract, BackendRegistry, EngineComposition, DockerBackendPackage, HostProcessBackend |
| FR-7.6 | Component dependency rules and import tests |
| FR-7.9, FR-7.11 | FanoutModel, Fanout aggregate, FanoutLauncher, LocalFanoutLauncher |
| FR-7.10 | ViewReadModel, VizServer, RunsView |
| FR-7.12 | EngineComposition, existing config and credential handling |
| FR-7.13 | BackendContract kept internal; no public plugin API in unit 7 |
| FR-7.14 | DockerBackendPackage and existing sandbox, egress, redaction, path, and git controls |
| FR-7.15 | HostProcessBackend and real Docker end-to-end regression |
| FR-7.16 | Slice sequencing and dependency tests |
| NFR-7.1 to NFR-7.13 | Existing suite, compatibility, persistence, dependency guards, testability, observability, docs |
