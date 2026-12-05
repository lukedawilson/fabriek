# Component Dependency - Unit 7 Shared Core with a Local Backend Seam


> **Functional Design refinement (2026-12-05):** `RunCoordinator` and
> `FanoutOrchestrator` are not retained as separate v2 services. Run
> lifecycle is realized by the `Run` aggregate plus the existing
> `run_pipeline` entry point and `GraphRunner` port. Fanout lifecycle is
> realized by the `Fanout` aggregate plus the `FanoutLauncher` port. The
> names below are retained as Application Design history; Code Generation
> follows the approved Functional Design aggregate model. Backend/session cancel operations are internal interruption cleanup, not a CLI or UI feature.

**Status**: Application Design artifact, generated 2026-12-05.

## Dependency principle

Dependencies point from interface and adapter code toward the shared core. The
shared core never imports an adapter, the engine, the viz server, or reporting.
The backend adapter boundary is the only place where an execution environment
is named.

## Component dependency diagram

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

  subgraph BACKENDS["backend adapters"]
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
orchestration uses the registry, run coordinator, and the local launcher
adapter. Viz consumes the shared view read model and reporting sources.
Docker, host-process, and future Kubernetes adapters implement the same core
backend session contract and each reach only its own runtime environment.
Core depends on none of these packages.

## Allowed dependency matrix

Legend: A means allowed, C means allowed only in the named composition module,
N means forbidden.

| From / To | stdlib | fabriek.core | fabriek.engine | backends.docker | fabriek.viz | fabriek.reporting | tests/support | external plugin |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `fabriek.core` | A | A | N | N | N | N | N | N |
| `fabriek.backends.docker` | A | A | N | A | N | N | N | N |
| `fabriek.engine` | A | A | A | C in `compose.py` and loader only | C in `cli.py` composition only | N | N | C in composition only |
| `fabriek.viz` | A | A | N | N | A | A | N | N |
| `fabriek.reporting` | A | A | N | N | N | A | N | N |
| `tests/support` host backend | A | A | C harness only | N | N | N | A | N |
| external `fabriek-kubernetes` | A | Public contract only | N | N | N | N | N | A |

The table is package-level guidance. Module-level tests may be stricter. For
example, `engine.stages` must not import `fabriek.backends` even though
`engine.compose` may.

## Import rules

1. The new shared modules under `fabriek.core.backend`, `fabriek.core.run`,
   `fabriek.core.orchestration`, `fabriek.core.fanout`, and `fabriek.core.view`
   import only the standard library and modules inside `fabriek.core`. Existing
   `fabriek.core.config` and `fabriek.core.profiles` keep their established
   PyYAML and Pydantic dependencies and are exempt from the stdlib-only rule.
   No `fabriek.core` module may import `fabriek.engine`, `fabriek.viz`,
   `fabriek.reporting`, `fabriek.backends`, or a future external plugin.
2. `fabriek.core` must not use a deferred import, dynamic import, or
   `importlib` lookup to reach an adapter. The import guard checks both static
   imports and runtime import attempts.
3. `fabriek.backends.docker` imports `fabriek.core` contract and value types
   only. It does not import engine orchestration, stage nodes, graph, viz, or
   reporting.
4. `fabriek.engine.compose` imports the Docker backend package and accepts
   explicit provider injection. Other engine modules do not import a backend
   package directly.
5. `fabriek.viz` imports `fabriek.core.view` and `fabriek.reporting`. It does
   not import engine or backend packages.
6. `fabriek.reporting` imports `fabriek.core` value types only. It does not
   import viz, engine, or a backend.
7. The test host backend imports `fabriek.core` and may be loaded by the test
   harness through the same composition path. It is never exported from the
   runtime package.
8. A future external Kubernetes plugin imports only the public plugin API
   published by unit 14. It must not import `fabriek.core` internals or use a
   privileged path that Docker does not use.
9. No core module may import a concrete run, fanout, or view implementation
   from the engine. Core receives values and ports from the caller.
10. The local fanout launcher imports the core fanout port. It does not leak
    process handling into the fanout model or orchestrator.

## Runtime dependency directions

| Flow | Direction | Contract |
| --- | --- | --- |
| Backend selection | Engine composition to registry | Registry lookup by name; unknown names fail loudly |
| Backend execution | Core StepExecutor to BackendSession | Prepared request in, immutable result out |
| Workspace handling | Core to backend session | Backend returns a prepared workspace; no core path policy is delegated |
| Checkpoint persistence | Engine graph to SQLite | Existing `LoopState` and checkpoint schema remain authoritative |
| Fanout launch | Core orchestrator to launcher port | One backend choice for the whole fanout |
| Fanout child observation | Local launcher to orchestrator | Observations update the in-memory fanout model |
| View serving | Viz server to read model | Read-only payloads; no writes and no engine imports |
| History data | Reporting sources to read model | Injected source; core view does not import reporting |

## Dependency guard tests

- An import-direction test scans every module under `fabriek.core` for
  imports of engine, viz, reporting, backend, or external plugin packages.
- A runtime guard test imports the core package with a poisoned adapter module
  and proves that no core import reaches it.
- A composition test registers the Docker provider and the host provider in
  one registry, selects each by name, and proves the factory path works.
- A negative registry test registers a duplicate name and an unknown name and
  asserts loud errors.
- A backend isolation test imports `fabriek.backends.docker` without importing
  engine and exercises the provider and session contract.
- A viz test builds the existing page payloads through `ViewReadModel` with
  fake sources and proves that viz does not import engine or a backend.
- A fanout test uses a fake launcher and proves that the orchestrator does not
  spawn processes or import the local process implementation.
- A future-plugin rehearsal test monkey-patches an external provider class
  into the same registry and composition path used by the built-in host
  backend. This proves the seam without publishing a public API in unit 7.

## What this design deliberately does not do

- It does not move the SQLite checkpoint or run history schema.
- It does not introduce a network service, queue, daemon, or sidecar.
- It does not give the backend ownership of traversal, routing, retries,
  verdicts, fanout grouping, or view shape.
- It does not expose backend registration on the CLI or environment in unit 7.
- It does not make the Docker adapter a special case inside the core.
