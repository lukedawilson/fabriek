# Application Design - Unit 7 Shared Core with a Local Backend Seam


> **Functional Design refinement (2026-12-05):** `RunCoordinator` and
> `FanoutOrchestrator` are not retained as separate v2 services. Run
> lifecycle is realized by the `Run` aggregate plus the existing
> `run_pipeline` entry point and `GraphRunner` port. Fanout lifecycle is
> realized by the `Fanout` aggregate plus the `FanoutLauncher` port. The
> names below are retained as Application Design history; Code Generation
> follows the approved Functional Design aggregate model. Backend/session cancel operations are internal interruption cleanup, not a CLI or UI feature.

**Status**: Application Design artifact, generated 2026-12-05.
**Stage**: INCEPTION - Application Design.
**Scope**: local refactor targeting a v2 release. No v1 compatibility
requirement, no Kubernetes/AKS code, no storage migration, no public plugin
API, and no UI redesign. Existing local behavior is preserved except where a
v2 break is intentional and documented.

## Purpose

Unit 7 turns the current local path into one shared core with one real backend
seam. It does this without changing the pipeline format, CLI invocations, local
history, checkpoints, fanout behavior, or the local graph and stage UI.

The design has four outcomes:

1. One shared core owns orchestration, the run model, fanout, and view
   projections.
2. One internal backend contract owns execution, workspace preparation,
   export, cancellation, and cleanup.
3. Docker, the test host backend, and the future Kubernetes backend are
   sibling adapters behind that same contract.
4. Existing persistence, safety, and operator behavior remain authoritative.

## Component map

```mermaid
flowchart TB
  subgraph CORE["fabriek.core"]
    CFG[Config and value objects]
    BC[BackendContract]
    REG[BackendRegistry]
    RUN[RunModel]
    STEP[StepExecutor]
    ORCH[Run aggregate]
    FANM[FanoutModel]
    FAN[Fanout aggregate]
    VIEW[ViewReadModel]
  end

  subgraph ENGINE["fabriek.engine"]
    CLI[CLI]
    COMPOSE[EngineComposition]
    GRAPH[GraphRunner]
    STAGES[StageNodes]
    AGENTS[AgentExecution]
    LOADERS[Document loaders]
    FANLOCAL[LocalFanoutLauncher]
  end

  subgraph ADAPTERS["backend adapters"]
    DOCKER["fabriek.backends.docker"]
    HOST["tests/support HostProcessBackend"]
    K8S["future fabriek-kubernetes"]
  end

  subgraph VIZ["fabriek.viz"]
    VIZAPP[VizServer and pages]
  end

  subgraph REPORT["fabriek.reporting"]
    REP[History sources and metrics]
  end

  subgraph INFRA["runtime environments"]
    DENG[Docker Engine]
    HOSTENV[Host process and temp dirs]
    AKS[AKS cluster]
    SQL[SQLite checkpoints and run history]
    LLM[LLM and external APIs]
  end

  CLI --> COMPOSE
  CLI --> ORCH
  COMPOSE --> REG
  COMPOSE --> DOCKER
  COMPOSE --> HOST
  COMPOSE --> K8S
  GRAPH --> ORCH
  GRAPH --> RUN
  GRAPH --> STAGES
  STAGES --> STEP
  STAGES --> AGENTS
  STAGES --> RUN
  ORCH --> REG
  ORCH --> RUN
  ORCH --> STEP
  ORCH --> GRAPH
  STEP --> BC
  REG --> BC
  FAN --> FANM
  FAN --> REG
  FAN --> ORCH
  FANLOCAL --> FAN
  LOADERS --> CFG
  RUN --> CFG
  VIEW --> RUN
  VIEW --> FANM
  VIZAPP --> VIEW
  VIZAPP --> REP
  REP --> CFG
  DOCKER -.->|implements BackendSession| BC
  HOST -.->|implements BackendSession| BC
  K8S -.->|implements public contract later| BC
  DOCKER --> DENG
  HOST --> HOSTENV
  K8S --> AKS
  GRAPH --> SQL
  STAGES --> LLM
```

Text alternative: the CLI calls engine composition and the run coordinator.
Engine composition registers the three backend providers in the internal
registry and selects one by name. GraphRunner and StageNodes depend on core
orchestration, run, and step types. StageNodes call StepExecutor. Fanout
orchestration uses the registry, run coordinator, and local launcher adapter.
Viz consumes the shared view read model and reporting sources. Docker,
host-process, and future Kubernetes adapters implement the same core backend
session contract and each reach only its own runtime environment. Core depends
on none of these packages.

## Shared core responsibilities

| Core part | Responsibility | Must not do |
| --- | --- | --- |
| `BackendContract` | Define provider, session, capability, request, result, export, cancellation, and error values | Import Docker, Kubernetes, engine, viz, or reporting |
| `BackendRegistry` | Register and resolve named providers, reject duplicate and unknown names | Perform discovery, read config, or select a provider itself |
| `RunModel` | Represent immutable run and step results and map them to existing checkpoint state | Change the SQLite or checkpoint schema |
| `Run` aggregate | Own run lifecycle, backend session scope, interruption cleanup, and finalization | Traverse stages, decide retries, or parse verdicts |
| `StepExecutor` | Execute one prepared step through the active session | Route to the next step or decide retry policy |
| `FanoutModel` | Represent fanout entries, states, progress, and final aggregation in memory | Persist fanout state or spawn processes |
| `Fanout` aggregate | Select one backend for the fanout, own entries and final aggregation, and use the launcher port | Import the local process launcher |
| `ViewReadModel` | Build existing page payloads from injected run and fanout sources | Serve HTTP, render markup, or compute metrics |

## Adapter boundary

The backend contract has one run-scoped session lifecycle:

```text
open -> prepare -> provision -> execute (one or more steps) -> export -> close
```

`cancel` may be called at any point after `open`. `close` is best effort and
idempotent. The Docker adapter wraps the current run-scoped sandbox behavior.
The test host backend uses host processes and temporary directories. Neither
owns pipeline traversal, stage routing, retries, verdicts, fanout grouping, or
view shape.

The future Kubernetes backend is another provider behind the same contract. It
is not part of unit 7. It will be loaded by the same engine composition path
and implemented by unit 15 as an external plugin against unit 14's public API.
Core must not contain a Kubernetes import, manifest, CLI branch, or backend
special case.

## Engine responsibilities

| Engine part | Responsibility |
| --- | --- |
| `Cli` | Keep the existing arguments and exit behavior; compose through EngineComposition |
| `EngineComposition` | Build the registry, register Docker, accept explicit test or prototype providers, select by name |
| `GraphRunner` | Keep LangGraph traversal, SQLite checkpointing, resume, and the current run call |
| `StageNodes` | Keep agent, brief, command, action, router, and bump behavior; call StepExecutor for execution |
| `AgentExecution` | Keep SDK agent loading and terminal behavior; use StepExecutor for the terminal command path |
| `DocumentLoaders` | Keep existing plan and AI-DLC document loading |
| `LocalFanoutLauncher` | Implement the fanout launcher port with the existing local child process model |

Unit 7 has no backend CLI flag and no environment selector. Backend selection
is code-only through the engine composition and is exercised by tests through
the same factory.

## Local flow

1. The CLI loads the pipeline and calls EngineComposition.
2. EngineComposition builds the registry and selects Docker by name.
3. The `Run` aggregate opens a run-scoped session and creates the initial shared run
   snapshot.
4. GraphRunner traverses the existing LangGraph state graph.
5. Every stage-node kind prepares an execution request and calls StepExecutor.
6. StepExecutor calls the active session to provision or execute one step.
7. The stage node keeps routing, retries, verdicts, artifacts, and notes.
8. The `Run` aggregate exports when required, closes the session, and returns the
   final shared run snapshot.

The local fanout flow uses the `Fanout` aggregate with one selected backend and
LocalFanoutLauncher for child processes. The local view flow uses ViewReadModel
behind the existing viz server.

## Recorded design decisions

| Decision | Choice |
| --- | --- |
| Shared-core package | Expand `fabriek.core` with backend, orchestration, run, fanout, and view submodules |
| Docker adapter location | `fabriek.backends.docker`, loaded by engine composition |
| Backend selection | Internal named registry, code-only selection in unit 7 |
| Backend lifecycle | One run-scoped session with prepare, provision, execute, export, cancel, close |
| Run model | Immutable shared values with v2 LoopState and checkpoint mappers; v1 data is not migrated |
| Step execution | One StepExecutor called by every stage-node kind |
| Fanout | Shared fanout aggregate and progress model, one backend for the whole fanout |
| View | Shared ViewReadModel building the existing page payloads |
| Host backend | Tests only, through the real registry and factory |
| Dependency control | Import guards, allowed matrix, slice-by-slice removal |
| Domain model and ERD | Functional Design owns them; Application Design defines only value objects and ports |

## Compatibility and persistence

- V2 does not carry a v1 compatibility guarantee. Pipeline, agent, profile,
  recipe, env, and CLI formats are preserved where the refactor does not
  require a change; intentional breaks are documented in release notes.
- Existing SQLite run state and `loop-checkpoints.sqlite` remain authoritative
  for v2-created runs.
- V1 run history and checkpoints are ignored, not migrated. V2 does not
  automatically delete or overwrite them.
- The v2 view model reads the shared run model through explicit mappers.
- Fanout progress remains in memory only.
- Existing Docker sandbox, egress, redaction, path containment, and git
  credential behavior are preserved.
- Existing local graph, stage, fanout, stats, and history pages keep their
  markup, assets, and payload shapes.
- A supported setup cannot be dropped or changed without an approved scope
  change.

## Requirements traceability

| Requirement | Design owner |
| --- | --- |
| FR-7.1 Local pure refactor only | All components; no Kubernetes/AKS code |
| FR-7.2 V2 release and compatibility | Cli, EngineComposition, ViewReadModel; v1 compatibility not required |
| FR-7.3 V2 data boundary | RunModel; v2 persistence choice pending Q-FD2; v1 data not required |
| FR-7.4 Single orchestration authority | Run aggregate |
| FR-7.5 Backend execution contract | BackendContract, BackendRegistry, DockerBackendPackage, HostProcessBackend |
| FR-7.6 Dependency direction | ComponentDependency rules, import guards, adapter package boundary |
| FR-7.7 One step execution path | StepExecutor, StageNodes, AgentExecution |
| FR-7.8 Shared run model without storage change | RunModel, Run aggregate, GraphRunner |
| FR-7.9 Shared fanout model and local launcher | FanoutModel, Fanout aggregate, FanoutLauncher, LocalFanoutLauncher |
| FR-7.10 Shared view model with current UI | ViewReadModel, VizServer, RunsView |
| FR-7.11 In-memory fanout behavior preserved | FanoutModel, Fanout aggregate |
| FR-7.12 Local operator and credentials | Existing config, CLI, and Docker path; no new auth or remote endpoint |
| FR-7.13 Deferred external backend seam | BackendContract kept internal; no public plugin API in unit 7 |
| FR-7.14 Existing safety boundaries preserved | DockerBackendPackage, existing sandbox, egress, redaction, path, and git code |
| FR-7.15 End-to-end regression | Real Docker plus real LLM qa-e2e; HostProcessBackend for the seam test |
| FR-7.16 Versioned, reversible delivery | Slice sequencing, dependency tests, old-path removal per slice |
| FR-7.17 Internal backend pluggability and host seam proof | BackendRegistry, EngineComposition, DockerBackendPackage, HostProcessBackend |
| NFR-7.1 Compatibility gate | Full suite, Docker suite, real e2e |
| NFR-7.2 State durability | RunModel mappers, GraphRunner, checkpoint projection |
| NFR-7.3 Correctness under failure | Run aggregate, StepExecutor, existing stage failure semantics |
| NFR-7.4 Concurrency | Existing local behavior; no new scheduler or queue |
| NFR-7.5 Performance | Direct in-process calls; no daemon, broker, or network hop |
| NFR-7.6 Maintainability and internal pluggability | Registry, composition, dependency matrix, duplicate and unknown-name errors |
| NFR-7.7 Testability and seam proof | HostProcessBackend, fake launcher, injected view sources, unit tests |
| NFR-7.8 Security | No new listener, endpoint, credential store, or remote surface; existing controls preserved |
| NFR-7.9 Observability compatibility | Existing console logs, audit JSONL, event output, and UI payloads |
| NFR-7.10 Portability and dependencies | Python >=3.12; no new runtime dependency |
| NFR-7.11 Property-based testing | Hypothesis round-trip and invariant tests for model mappers and registry behavior |
| NFR-7.12 Documentation | AIDLC docs name the core boundary and defer public API and Kubernetes |
| NFR-7.13 V2 release gate | Full suite, Docker suite, real Docker plus real LLM end-to-end, and v2 acceptance checks |

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| LoopState mapping loses a key or changes checkpoint compatibility | Round-trip tests for every current key; preserve unknown keys; run resume and history tests |
| Docker shim changes timeout, cancellation, or export behavior | Keep the existing sandbox behavior underneath; run Docker and real e2e suites |
| Fanout behavior changes while moving to the shared model | Keep the current parent and child process protocol; assert console and page payloads |
| View payload drifts from the current UI | Snapshot tests for graph, stage, fanout, history, and stats payloads |
| Backend package becomes a second control plane | Contract forbids traversal, routing, retries, verdicts, fanout grouping, and view shape; dependency tests |
| Import direction erodes over time | Static and runtime import guards in CI |
| Test host backend becomes a production escape hatch | Tests only, not exported, not user-selectable, no CLI or env selector |
| Scope grows toward Kubernetes or public plugins | Unit 7 keeps both out of scope; Intents for unit 14 and unit 15 hold that work |

## Out of scope

- Kubernetes or AKS backend code, deployment, credentials, topology, or smoke
- Public plugin API, external discovery, compatibility policy, or conformance
- Storage or checkpoint migration
- Persisted fanout state or a cloud fanout page
- Changes to pipeline, agent, profile, recipe, env, or CLI formats
- Auth, remote access, tenancy, or multi-user behavior
- UI redesign or asset pipeline changes
- Package split into separately released distributions
- Merge or deployment of the unit-6 proof-of-concept branch

## Next stage

Functional Design produces the domain model, invariants, relationships, and
ERD for run, step, fanout, and backend session concepts. It will use the value
objects and ports in this design as inputs, not replace them.
