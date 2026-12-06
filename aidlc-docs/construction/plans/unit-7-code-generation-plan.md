# Unit-7 Code Generation Plan - shared core, local backend seam

**Stage**: CONSTRUCTION - Code Generation, Part 1 (Planning)
**Status**: Part 2 implemented at commit 0940331; review remediation plan 086 items 3, 2, 1, and 5 are complete (2026-12-06). Focused, full non-container, and Docker-marked suites are green; the real container plus LLM end-to-end test remains pending.
**Date**: 2026-12-05
**Single source of truth**: this plan controls Code Generation for unit 7. Part 2
generation starts only after explicit approval of this plan.

**Review remediation (2026-12-05)**: This plan was amended after the PR #17
review to resolve the v2 checkpoint path, slice sequencing, host-side action
handling, aggregate ownership, interruption scope, replay identity, v2 history
scope, dependency-guard exemption, superseded-question notice, and unit-15
non-goal inconsistency. The approved design remains the single source of truth.

## Unit context

Unit 7 is a local v2 refactor. It makes the shared core own orchestration, run
state, fanout, and view projection, and makes the backend an internal adapter
selected through a registry. Docker remains the only supported production
backend. A test-only host-process backend proves the seam.

Dependencies and interfaces:

- Approved requirements: `aidlc-docs/inception/requirements/unit-7-requirements.md`
- Approved Application Design: `aidlc-docs/inception/application-design/`
- Approved Functional Design: `aidlc-docs/construction/unit-7/functional-design/`
- NFR requirements and tech-stack decisions:
  `aidlc-docs/construction/unit-7/nfr-requirements/`
- Existing local engine: `src/fabriek/engine/`
- Existing shared configuration and value objects: `src/fabriek/core/`
- Existing viz and reporting: `src/fabriek/viz/`, `src/fabriek/reporting/`

Unit boundaries:

- Shared core owns orchestration, run model, fanout model, and view model.
- Backend adapters own sandbox execution, workspace preparation/export, and
  cancellation mechanics only.
- No Kubernetes/AKS code, no public plugin API, no distributed store, and no UI
  redesign.
- V1 run history and checkpoints are ignored, not migrated and not deleted
  automatically.

## Story traceability

| Source | Steps |
| --- | --- |
| FR-7.1 local-only refactor | 1-12 |
| FR-7.2 v2 release, no v1 compatibility | 6, 11, 12 |
| FR-7.3 v2 data boundary and warning | 6, 12 |
| FR-7.4 single orchestration authority | 6, 7 |
| FR-7.5 one internal async backend contract | 1, 3, 4 |
| FR-7.6 dependency direction | 1, 9 |
| FR-7.7 one step execution path | 5 |
| FR-7.8 shared run model and v2 persistence | 2, 6 |
| FR-7.9 shared fanout model and local launcher | 7 |
| FR-7.10 shared view model with current UI | 8 |
| FR-7.11 in-memory fanout progress | 7 |
| FR-7.12 local operator and existing credentials | 3, 9 |
| FR-7.13 deferred external backend seam | 1, 3, 9 |
| FR-7.14 existing safety boundaries | 3, 5, 9 |
| FR-7.15 real Docker plus real LLM end-to-end | 11, 12 |
| FR-7.16 reversible slices | 1-12 |
| FR-7.17 internal registry and host seam proof | 1, 3, 4 |
| NFR-7.1 regression gate | 12 |
| NFR-7.2 state durability for v2 runs | 2, 6 |
| NFR-7.3 correctness under failure | 5, 6, 7 |
| NFR-7.4 no concurrency ceiling | 7 |
| NFR-7.5 no new hop, practical performance | 12 |
| NFR-7.6 dependency guards and deterministic registry | 1, 9 |
| NFR-7.7 seam proof without Docker | 4 |
| NFR-7.8 no new security surface | 3, 9 |
| NFR-7.9 observability compatibility | 6, 8 |
| NFR-7.10 Python and dependency baseline | 1-12 |
| NFR-7.11 property-based testing | 10 |
| NFR-7.12 documentation boundary | 11 |
| NFR-7.13 v2 release gate | 12 |

## Steps

### Step 1 - Shared backend contract and registry (red then green)

- [x] CREATE `src/fabriek/core/backend/__init__.py`, `contract.py`, and
  `registry.py`.
- [x] CREATE `tests/test_core_backend_contract.py` and
  `tests/test_core_backend_registry.py`.
- [x] Define async `BackendProvider` and `BackendSession` protocols, capability,
  open, prepare, provision, execute, export, cancel, and close value objects,
  and typed backend errors. The contract uses only the standard library and
  `fabriek.core`.
- [x] Implement `BackendRegistry` with deterministic registration, loud
  duplicate-name rejection, loud unknown-name rejection, and a `names()` surface.
- [x] No adapter import is permitted in this step.

### Step 2 - Shared run model and versioned v2 checkpoint projection (red then green)

- [x] CREATE `src/fabriek/core/run/__init__.py`, `model.py`, `projection.py`,
  and `legacy.py`.
- [x] CREATE `tests/test_core_run_model.py` and `tests/test_core_run_legacy.py`.
- [x] Define `RunIdentity`, `RunSnapshot`, `StepResult`, `RunProjection`, and the
  in-memory run aggregate. Use only standard-library and core value types.
- [x] Implement `run_snapshot_from_loop_state` and
  `loop_state_from_run_snapshot` against the current checkpoint shape. The
  mapper accepts a mapping, not an engine type.
- [x] Define the v2 checkpoint location as
  `state_dir / "loop-checkpoints-v2.sqlite"`. V2 must never open the legacy
  `loop-checkpoints.sqlite`. Add a single shared constant so graph startup and
  history discovery cannot drift.
- [x] Implement one-shot v1 detection from the legacy filename and legacy run
  directory shape. It returns a warning naming the legacy path and never reads
  v1 content into v2 state.
- [x] Add mixed-version tests: v1 file present, v2 file absent; v1 file present,
  v2 file present; v1 file only and v2 resume. Assert v1 content and mtime are
  unchanged and v2 history reads only v2 runs.

### Step 3 - Docker backend package and engine composition (red then green)

- [x] CREATE `src/fabriek/backends/__init__.py`,
  `src/fabriek/backends/docker/__init__.py`, `provider.py`, `session.py`, and
  `runtime.py`.
- [x] CREATE `src/fabriek/engine/compose.py`.
- [x] CREATE `tests/test_docker_backend_package.py` and
  `tests/test_engine_composition.py`.
- [x] (Decision 2026-12-06, review remediation plan 086) Container is a peer
  backend: the implementation was physically relocated from
  `src/fabriek/engine/isolation.py` into `src/fabriek/backends/` (the peer
  package's `backend.py` owns the backend, startup factory, workspace
  materialisation, mount resolution, egress/proxy setup, sync-back, audit, and
  cancellation helpers). `engine/isolation.py` is deleted. Shared execution
  value types and helpers live in `fabriek.core.execution`. Only the
  composition modules `engine/compose.py` and `engine/cli.py` import
  `fabriek.backends`, enforced by `tests/test_engine_import_direction.py`.
  The provider constructs the peer backend directly; no engine factory or
  payload adapter is injected. The attempt-3 re-scope is rejected.
- [x] Implement `DockerBackendProvider` and `DockerBackendSession`. The session
  wraps the existing synchronous path with `asyncio.to_thread` and implements
  the async contract.
- [x] Implement `build_backend_registry` and `select_backend`. Register Docker
  as the default production backend. Accept explicit registry or provider
  injection for tests. Do not add a CLI or environment selector.
- [x] Update direct imports in `engine/graph.py`, `engine/stages.py`,
  `engine/agents.py`, and affected tests to the new package or composition
  module. Shared execution values and helpers now live under
  `fabriek.core.execution`; graph, stages, agents, and affected tests import
  them from core, and only `engine/compose.py` and `engine/cli.py` import the
  backend package.

### Step 4 - Test-only host backend provider and session (red then green)

- [x] CREATE `tests/support/__init__.py` and `tests/support/host_backend.py`.
- [x] CREATE `tests/test_host_backend.py`.
- [x] Implement a host-process provider and session with the same async contract,
  using temporary directories and the existing host command execution helpers.
  It stays under `tests/support/` and is never exported from the runtime package.
- [x] Test provider registration, session lifecycle, prepare, provision,
  execute, export, cancel cleanup, and close through the real
  `BackendRegistry`.
- [x] Prove the host backend is not selected by default and is not
  user-selectable.
- [x] Do not run a full pipeline in this slice. The full pipeline seam proof is
  scheduled after Step 6, when the run aggregate and shared stage path are
  integrated.

### Step 5 - StepExecutor and one step execution path (red then green)

- [x] CREATE `src/fabriek/core/orchestration/__init__.py`,
  `step_executor.py`, and `ports.py`.
- [x] CREATE `tests/test_step_executor.py`.
- [x] Define a `PipelineRunner` port for the run aggregate and a shared
  `StepExecutor` that calls `provision` and `execute` on the active backend
  session, normalizes `ExecutionResult`, and returns the step outcome.
- [x] MODIFY `src/fabriek/engine/stages.py`: agent, brief, command, and
  sandbox-action nodes call `StepExecutor` instead of constructing backend calls
  directly. Host-side built-in actions (currently `commit`) remain trusted
  stage-layer functions; they never enter `StepExecutor` and never run in the
  sandbox. Keep traversal, retry, routing, verdict, artifact, and note semantics
  in the stage layer.
- [x] MODIFY `src/fabriek/engine/agents.py`: route the sandbox terminal command
  path through `StepExecutor`.
- [x] Extend `tests/test_stages.py`, `tests/test_agents.py`, and
  `tests/test_graph.py` to prove command, agent, brief, and sandbox-action
  execution use the same executor, while the host-side `commit` action still
  runs in the stage layer with its existing safety gates.

### Step 6 - Run aggregate lifecycle, graph integration, and v2 data warning (red then green)

- [x] CREATE `tests/test_run_lifecycle.py`.
- [x] Implement run start, backend session creation, pipeline-runner call,
  finalization, process-interruption cleanup, and checkpoint projection on the
  `Run` aggregate. Do not create a separate `RunCoordinator` service; the
  existing `run_pipeline` entry point and `GraphRunner` port remain the
  application entry path, as the Functional Design specifies.
- [x] MODIFY `src/fabriek/engine/graph.py`: use the run aggregate and run-model
  mappers while preserving the LangGraph graph and the v2 SQLite checkpointer.
- [x] Wire the v1-state warning once per run start. It names the legacy path,
  states that it is not migrated or used, and leaves the files untouched.
- [x] Run the full minimal pipeline segment through the real
  `EngineComposition`, `BackendRegistry`, run aggregate, and shared stage path
  with the host backend. This is the seam proof moved out of Step 4.
- [x] Prove interruption cleanup, resume, state durability, v1 isolation, and
  v2-only history with `tests/test_graph.py`, `tests/test_run_lifecycle.py`,
  and `tests/test_core_run_legacy.py`.

### Step 7 - Shared fanout aggregate and launcher port (red then green)

- [x] CREATE `src/fabriek/core/fanout/__init__.py`, `model.py`, and
  `launcher.py`.
- [x] CREATE `tests/test_core_fanout.py`.
- [x] Move the existing `FanoutProgress` behavior from
  `src/fabriek/engine/fanout_progress.py` into the shared fanout model. Keep it
  thread-safe and in-memory only.
- [x] Implement the `Fanout` aggregate and `FanoutLauncher` port: one backend
  selection for the whole fanout, child launch and observation, existing
  Ctrl+C/SIGINT interruption handling, and final aggregation. Do not create a
  separate `FanoutOrchestrator` service; the existing fanout entry points drive
  the aggregate and launcher, as the Functional Design specifies.
- [x] A child failure does not cancel siblings. Only process interruption aborts
  active children.
- [x] MODIFY `src/fabriek/engine/fanout.py` and
  `src/fabriek/engine/repo_fanout.py` to use the shared aggregate and a
  `LocalFanoutLauncher` adapter. Preserve current console output and page data.
- [x] Extend `tests/test_fanout.py`, `tests/test_repo_fanout.py`, and
  `tests/test_fanout_progress.py` for in-repo and cross-repo behavior,
  including interruption and child-failure separation.

### Step 8 - Shared view read model (red then green)

- [x] CREATE `src/fabriek/core/view/__init__.py` and `read_model.py`.
- [x] CREATE `tests/test_core_view.py`.
- [x] Implement `ViewReadModel` as a read-only projection over injected run,
  fanout, and history sources. Return the existing graph, stage, fanout, stats,
  and history payload shapes.
- [x] MODIFY `src/fabriek/viz/server.py` and `src/fabriek/viz/runs_view.py` to
  consume the read model. Preserve routes, HTML, assets, and fanout page
  behavior.
- [x] MODIFY the history discovery path in `src/fabriek/reporting/sources.py`
  to read only `loop-checkpoints-v2.sqlite`. V1 history remains untouched and
  is not exposed through the v2 view.
- [x] Extend `tests/test_viz.py`, `tests/test_runs_layout.py`, and
  `tests/test_fanout_layout.py` to prove payload compatibility and that viz does
  not import engine or a backend.

### Step 9 - Dependency guard and composition cleanup (red then green)

- [x] CREATE `tests/test_core_import_direction.py` with an AST-based scan and an
  explicit allowed-dependency matrix matching
  `aidlc-docs/inception/application-design/component-dependency.md`.
- [x] Add a runtime guard test that imports `fabriek.core` with a poisoned
  adapter module and proves no core import reaches it.
- [x] Add a negative registry test for duplicate and unknown backend names.
- [x] Add a composition test that registers Docker and the host backend in one
  registry and selects each by name.
- [x] Remove temporary re-export shims and duplicate orchestration imports
  once their call sites move. Shared helpers moved to `fabriek.core.execution`,
  the engine `seccomp` package is removed, and only `engine/compose.py` and
  `engine/cli.py` import the backend package. `tests/test_engine_import_direction.py`
  rejects every other engine adapter import.

### Step 10 - Property-based tests (red then green)

- [x] CREATE `tests/test_unit7_pbt.py`.
- [x] Add Hypothesis round-trip properties for run, step-attempt, fanout, view,
  execution-request, and execution-result value objects.
- [x] Add invariant properties for state transitions, step ordering, fanout
  aggregation, registry uniqueness, and idempotent checkpoint mapping.
- [x] Keep generators explicit and shrinking reproducible.

### Step 11 - Documentation, release metadata, and v2 boundary

- [x] CREATE `aidlc-docs/construction/unit-7/code/` summaries for the shared
  core, adapters, fanout, view, and test seam.
- [x] MODIFY `CHANGELOG.md` with the v2 release entry and every intentional
  breaking change, including the v1 data boundary.
- [x] MODIFY `pyproject.toml` version to `2.0.0`.
- [x] MODIFY `fabriek/.engine-version` to `2.0.0` if present.
- [x] MODIFY `docs/setup.md` with the v2 data warning, explicit cleanup, and the
  local backend boundary.
- [x] Update internal architecture docs without promising a public plugin API or
  Kubernetes backend in unit 7.
- [x] Confirm no new runtime dependency and no public API surface.

### Step 12 - Full verification and Build and Test handoff

- [x] Run focused unit and property suites for the new core modules.
- [x] Record the refactor-specific targeted verification matrix at
  `aidlc-docs/construction/unit-7/code/targeted-verification.md`
  (step kinds, resume, cancellation, projection, dependency guards).
- [x] Run the full non-Docker suite.
- [x] Run the Docker-marked integration suite: 18 passed, 2274 deselected (2026-12-06).
- [ ] Run the real Docker plus real LLM end-to-end test.
- [x] Run `tests/test_repo_ascii.py` and `python tools/check_no_em_dash.py`.
  In this export there is no `.git`, so the tracked-file scan in
  `tests/test_repo_ascii.py` skips by design; the checker was run over the
  whole working tree by explicit file list and found zero em dashes. The
  tracked-file scan is exercised by CI and the pre-commit hook, which run
  the same checker.
- [x] Verify the v1 data warning appears once, leaves v1 files untouched, and
  contains no content or secrets. Verify mixed-version startup, v2 resume, and
  v2-only history read paths.
- [x] Verify no new runtime dependency and no new CLI or environment selector.
- [x] Update this plan and `aidlc-docs/aidlc-state.md` after each step.

## Files

**Create**

- `src/fabriek/core/backend/__init__.py`
- `src/fabriek/core/backend/contract.py`
- `src/fabriek/core/backend/registry.py`
- `src/fabriek/core/run/__init__.py`
- `src/fabriek/core/run/model.py`
- `src/fabriek/core/run/projection.py`
- `src/fabriek/core/run/legacy.py`
- `src/fabriek/core/orchestration/__init__.py`
- `src/fabriek/core/orchestration/step_executor.py`
- `src/fabriek/core/orchestration/ports.py`
- `src/fabriek/core/fanout/__init__.py`
- `src/fabriek/core/fanout/model.py`
- `src/fabriek/core/fanout/launcher.py`
- `src/fabriek/core/view/__init__.py`
- `src/fabriek/core/view/read_model.py`
- `src/fabriek/backends/__init__.py`
- `src/fabriek/backends/docker/__init__.py`
- `src/fabriek/backends/docker/provider.py`
- `src/fabriek/backends/docker/session.py`
- `src/fabriek/backends/docker/runtime.py`
- `src/fabriek/engine/compose.py`
- `tests/support/__init__.py`
- `tests/support/host_backend.py`
- `tests/test_core_backend_contract.py`
- `tests/test_core_backend_registry.py`
- `tests/test_core_run_model.py`
- `tests/test_core_run_legacy.py`
- `tests/test_run_lifecycle.py`
- `tests/test_docker_backend_package.py`
- `tests/test_engine_composition.py`
- `tests/test_host_backend.py`
- `tests/test_step_executor.py`
- `tests/test_core_fanout.py`
- `tests/test_core_view.py`
- `tests/test_core_import_direction.py`
- `tests/test_unit7_pbt.py`

**Modify**

- `src/fabriek/backends/docker/backend.py` (moved container implementation:
  backend, startup factory, workspace materialisation, mounts, egress/proxy,
  sync-back, audit, cancellation)
- `src/fabriek/engine/graph.py` (Run aggregate lifecycle, run model mappers, v2 checkpoint path, v1 warning)
- `src/fabriek/engine/stages.py` (StepExecutor for sandbox-executed step kinds; host built-ins stay stage-layer)
- `src/fabriek/engine/agents.py` (terminal path through StepExecutor)
- `src/fabriek/engine/fanout.py` (shared fanout aggregate and launcher)
- `src/fabriek/engine/repo_fanout.py` (LocalFanoutLauncher)
- `src/fabriek/engine/fanout_progress.py` (move behavior into core fanout; remove duplicate store)
- `src/fabriek/engine/cli.py` (compose through EngineComposition; no new selector)
- `src/fabriek/viz/server.py` (ViewReadModel)
- `src/fabriek/viz/runs_view.py` (ViewReadModel; remove duplicate projections)
- `src/fabriek/reporting/sources.py` (read only the v2 checkpoint filename)
- `tests/test_graph.py`
- `tests/test_stages.py`
- `tests/test_agents.py`
- `tests/test_isolation.py`
- `tests/test_isolation_integration.py`
- `tests/test_fanout.py`
- `tests/test_repo_fanout.py`
- `tests/test_fanout_progress.py`
- `tests/test_viz.py`
- `tests/test_runs_layout.py`
- `tests/test_fanout_layout.py`
- `tests/test_registry.py`
- `pyproject.toml` (version only; no new dependency)
- `fabriek/.engine-version` (v2 version if present)
- `CHANGELOG.md`
- `docs/setup.md`
- `aidlc-docs/construction/unit-7/code/` summaries
- `aidlc-docs/aidlc-state.md`
- `aidlc-docs/audit.md`

**Delete**

- `src/fabriek/engine/isolation.py` (compatibility re-export facade; all imports now resolve through `fabriek.core.execution`)

**N/A by design**

- No API layer is added. Existing CLI and local viz routes are preserved.
- No repository layer is added. Existing SQLite and checkpoint persistence remain.
- No database migration scripts are added. V1 data is ignored and left untouched.
- No frontend redesign is added. Existing pages, markup, CSS, and assets stay.
- No deployment artifacts are added. Unit 7 is a local refactor.

## Key decisions

1. Async backend contract uses `asyncio.to_thread` for Docker and one
   `asyncio.run` bridge at the CLI/graph boundary.
2. New shared modules under `fabriek.core` import only the standard library
   and core modules. Existing `core.config` and `core.profiles` keep their
   established PyYAML and Pydantic dependencies. The import guard is an
   AST-based pytest test with an explicit matrix.
3. The Docker adapter lives in `fabriek.backends.docker`; engine composition is
   the only place that names a concrete adapter.
4. The test-only host backend lives under `tests/support/` and is selected
   through the real registry and factory.
5. V2-created runs use the existing SQLite and loop-checkpoint shape but a
   distinct `loop-checkpoints-v2.sqlite` path. V1 `loop-checkpoints.sqlite` is
   never opened by v2 and remains untouched. The shared run model is an
   in-memory projection.
6. V1 data is ignored with one warning; no migration and no automatic deletion.
   History reads v2-created runs only.
7. Fanout progress remains in memory and is lost on process exit.
8. View projections return existing payloads; no route, markup, or asset change.
9. No new runtime dependency and no public plugin API in unit 7.
10. Host-side built-in actions remain stage-layer functions; StepExecutor covers
    sandbox execution only.
11. The Functional Design aggregate model wins over the Application Design
    service names. There is no separate `RunCoordinator` or
    `FanoutOrchestrator` service in v2.
