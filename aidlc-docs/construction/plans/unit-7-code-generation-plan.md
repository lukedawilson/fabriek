# Unit-7 Code Generation Plan - shared core, local backend seam

**Stage**: CONSTRUCTION - Code Generation, Part 1 (Planning)
**Status**: APPROVED (2026-12-05T20:05:02Z). User: "approve code generation plan, but I'll run it through fabriek". Part 2 generation is delegated to the fabriek dev loop and has not started.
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

- [ ] CREATE `src/fabriek/core/backend/__init__.py`, `contract.py`, and
  `registry.py`.
- [ ] CREATE `tests/test_core_backend_contract.py` and
  `tests/test_core_backend_registry.py`.
- [ ] Define async `BackendProvider` and `BackendSession` protocols, capability,
  open, prepare, provision, execute, export, cancel, and close value objects,
  and typed backend errors. The contract uses only the standard library and
  `fabriek.core`.
- [ ] Implement `BackendRegistry` with deterministic registration, loud
  duplicate-name rejection, loud unknown-name rejection, and a `names()` surface.
- [ ] No adapter import is permitted in this step.

### Step 2 - Shared run model and versioned v2 checkpoint projection (red then green)

- [ ] CREATE `src/fabriek/core/run/__init__.py`, `model.py`, `projection.py`,
  and `legacy.py`.
- [ ] CREATE `tests/test_core_run_model.py` and `tests/test_core_run_legacy.py`.
- [ ] Define `RunIdentity`, `RunSnapshot`, `StepResult`, `RunProjection`, and the
  in-memory run aggregate. Use only standard-library and core value types.
- [ ] Implement `run_snapshot_from_loop_state` and
  `loop_state_from_run_snapshot` against the current checkpoint shape. The
  mapper accepts a mapping, not an engine type.
- [ ] Define the v2 checkpoint location as
  `state_dir / "loop-checkpoints-v2.sqlite"`. V2 must never open the legacy
  `loop-checkpoints.sqlite`. Add a single shared constant so graph startup and
  history discovery cannot drift.
- [ ] Implement one-shot v1 detection from the legacy filename and legacy run
  directory shape. It returns a warning naming the legacy path and never reads
  v1 content into v2 state.
- [ ] Add mixed-version tests: v1 file present, v2 file absent; v1 file present,
  v2 file present; v1 file only and v2 resume. Assert v1 content and mtime are
  unchanged and v2 history reads only v2 runs.

### Step 3 - Docker backend package and engine composition (red then green)

- [ ] CREATE `src/fabriek/backends/__init__.py`,
  `src/fabriek/backends/docker/__init__.py`, `provider.py`, `session.py`, and
  `runtime.py`.
- [ ] CREATE `src/fabriek/engine/compose.py`.
- [ ] CREATE `tests/test_docker_backend_package.py` and
  `tests/test_engine_composition.py`.
- [ ] (Re-scoped 2026-12-06, see review remediation) The engine sandbox
  implementation stays in `src/fabriek/engine/isolation.py` for this unit. The
  backend adapter package is the registered boundary and receives the sandbox
  factory by injection from the composition root, so the adapter imports
  `fabriek.core` only (adapter -> core, the direction the dependency matrix
  requires). A physical relocation of the 1.8k-line isolation module is code
  motion with no behavioral value and would invert the dependency direction;
  it is out of scope for unit 7.
- [ ] Implement `DockerBackendProvider` and `DockerBackendSession`. The session
  wraps the existing synchronous path with `asyncio.to_thread` and implements
  the async contract.
- [ ] Implement `build_backend_registry` and `select_backend`. Register Docker
  as the default production backend. Accept explicit registry or provider
  injection for tests. Do not add a CLI or environment selector.
- [ ] Update direct imports in `engine/graph.py`, `engine/stages.py`,
  `engine/agents.py`, and affected tests to the new package or composition
  module. Done: the run entry point (`graph.py`), stage nodes, and agents all
  route backend calls through `engine/compose.py`, the only engine module that
  names the adapter; `graph.py` also selects the backend by name through the
  real registry and opens one run-scoped session per run.

### Step 4 - Test-only host backend provider and session (red then green)

- [ ] CREATE `tests/support/__init__.py` and `tests/support/host_backend.py`.
- [ ] CREATE `tests/test_host_backend.py`.
- [ ] Implement a host-process provider and session with the same async contract,
  using temporary directories and the existing host command execution helpers.
  It stays under `tests/support/` and is never exported from the runtime package.
- [ ] Test provider registration, session lifecycle, prepare, provision,
  execute, export, cancel cleanup, and close through the real
  `BackendRegistry`.
- [ ] Prove the host backend is not selected by default and is not
  user-selectable.
- [ ] Do not run a full pipeline in this slice. The full pipeline seam proof is
  scheduled after Step 6, when the run aggregate and shared stage path are
  integrated.

### Step 5 - StepExecutor and one step execution path (red then green)

- [ ] CREATE `src/fabriek/core/orchestration/__init__.py`,
  `step_executor.py`, and `ports.py`.
- [ ] CREATE `tests/test_step_executor.py`.
- [ ] Define a `PipelineRunner` port for the run aggregate and a shared
  `StepExecutor` that calls `provision` and `execute` on the active backend
  session, normalizes `ExecutionResult`, and returns the step outcome.
- [ ] MODIFY `src/fabriek/engine/stages.py`: agent, brief, command, and
  sandbox-action nodes call `StepExecutor` instead of constructing backend calls
  directly. Host-side built-in actions (currently `commit`) remain trusted
  stage-layer functions; they never enter `StepExecutor` and never run in the
  sandbox. Keep traversal, retry, routing, verdict, artifact, and note semantics
  in the stage layer.
- [ ] MODIFY `src/fabriek/engine/agents.py`: route the sandbox terminal command
  path through `StepExecutor`.
- [ ] Extend `tests/test_stages.py`, `tests/test_agents.py`, and
  `tests/test_graph.py` to prove command, agent, brief, and sandbox-action
  execution use the same executor, while the host-side `commit` action still
  runs in the stage layer with its existing safety gates.

### Step 6 - Run aggregate lifecycle, graph integration, and v2 data warning (red then green)

- [ ] CREATE `tests/test_run_lifecycle.py`.
- [ ] Implement run start, backend session creation, pipeline-runner call,
  finalization, process-interruption cleanup, and checkpoint projection on the
  `Run` aggregate. Do not create a separate `RunCoordinator` service; the
  existing `run_pipeline` entry point and `GraphRunner` port remain the
  application entry path, as the Functional Design specifies.
- [ ] MODIFY `src/fabriek/engine/graph.py`: use the run aggregate and run-model
  mappers while preserving the LangGraph graph and the v2 SQLite checkpointer.
- [ ] Wire the v1-state warning once per run start. It names the legacy path,
  states that it is not migrated or used, and leaves the files untouched.
- [ ] Run the full minimal pipeline segment through the real
  `EngineComposition`, `BackendRegistry`, run aggregate, and shared stage path
  with the host backend. This is the seam proof moved out of Step 4.
- [ ] Prove interruption cleanup, resume, state durability, v1 isolation, and
  v2-only history with `tests/test_graph.py`, `tests/test_run_lifecycle.py`,
  and `tests/test_core_run_legacy.py`.

### Step 7 - Shared fanout aggregate and launcher port (red then green)

- [ ] CREATE `src/fabriek/core/fanout/__init__.py`, `model.py`, and
  `launcher.py`.
- [ ] CREATE `tests/test_core_fanout.py`.
- [ ] Move the existing `FanoutProgress` behavior from
  `src/fabriek/engine/fanout_progress.py` into the shared fanout model. Keep it
  thread-safe and in-memory only.
- [ ] Implement the `Fanout` aggregate and `FanoutLauncher` port: one backend
  selection for the whole fanout, child launch and observation, existing
  Ctrl+C/SIGINT interruption handling, and final aggregation. Do not create a
  separate `FanoutOrchestrator` service; the existing fanout entry points drive
  the aggregate and launcher, as the Functional Design specifies.
- [ ] A child failure does not cancel siblings. Only process interruption aborts
  active children.
- [ ] MODIFY `src/fabriek/engine/fanout.py` and
  `src/fabriek/engine/repo_fanout.py` to use the shared aggregate and a
  `LocalFanoutLauncher` adapter. Preserve current console output and page data.
- [ ] Extend `tests/test_fanout.py`, `tests/test_repo_fanout.py`, and
  `tests/test_fanout_progress.py` for in-repo and cross-repo behavior,
  including interruption and child-failure separation.

### Step 8 - Shared view read model (red then green)

- [ ] CREATE `src/fabriek/core/view/__init__.py` and `read_model.py`.
- [ ] CREATE `tests/test_core_view.py`.
- [ ] Implement `ViewReadModel` as a read-only projection over injected run,
  fanout, and history sources. Return the existing graph, stage, fanout, stats,
  and history payload shapes.
- [ ] MODIFY `src/fabriek/viz/server.py` and `src/fabriek/viz/runs_view.py` to
  consume the read model. Preserve routes, HTML, assets, and fanout page
  behavior.
- [ ] MODIFY the history discovery path in `src/fabriek/reporting/sources.py`
  to read only `loop-checkpoints-v2.sqlite`. V1 history remains untouched and
  is not exposed through the v2 view.
- [ ] Extend `tests/test_viz.py`, `tests/test_runs_layout.py`, and
  `tests/test_fanout_layout.py` to prove payload compatibility and that viz does
  not import engine or a backend.

### Step 9 - Dependency guard and composition cleanup (red then green)

- [ ] CREATE `tests/test_core_import_direction.py` with an AST-based scan and an
  explicit allowed-dependency matrix matching
  `aidlc-docs/inception/application-design/component-dependency.md`.
- [ ] Add a runtime guard test that imports `fabriek.core` with a poisoned
  adapter module and proves no core import reaches it.
- [ ] Add a negative registry test for duplicate and unknown backend names.
- [ ] Add a composition test that registers Docker and the host backend in one
  registry and selects each by name.
- [ ] Remove temporary re-export shims and duplicate orchestration imports once
  their call sites move. Do not leave a second long-lived path.

### Step 10 - Property-based tests (red then green)

- [ ] CREATE `tests/test_unit7_pbt.py`.
- [ ] Add Hypothesis round-trip properties for run, step-attempt, fanout, view,
  execution-request, and execution-result value objects.
- [ ] Add invariant properties for state transitions, step ordering, fanout
  aggregation, registry uniqueness, and idempotent checkpoint mapping.
- [ ] Keep generators explicit and shrinking reproducible.

### Step 11 - Documentation, release metadata, and v2 boundary

- [ ] CREATE `aidlc-docs/construction/unit-7/code/` summaries for the shared
  core, adapters, fanout, view, and test seam.
- [ ] MODIFY `CHANGELOG.md` with the v2 release entry and every intentional
  breaking change, including the v1 data boundary.
- [ ] MODIFY `pyproject.toml` version to `2.0.0`.
- [ ] MODIFY `fabriek/.engine-version` to `2.0.0` if present.
- [ ] MODIFY `docs/setup.md` with the v2 data warning, explicit cleanup, and the
  local backend boundary.
- [ ] Update internal architecture docs without promising a public plugin API or
  Kubernetes backend in unit 7.
- [ ] Confirm no new runtime dependency and no public API surface.

### Step 12 - Full verification and Build and Test handoff

- [ ] Run focused unit and property suites for the new core modules.
- [ ] Run the full non-Docker suite.
- [ ] Run the Docker-marked integration suite.
- [ ] Run the real Docker plus real LLM end-to-end test.
- [ ] Run `tests/test_repo_ascii.py` and `python tools/check_no_em_dash.py`.
- [ ] Verify the v1 data warning appears once, leaves v1 files untouched, and
  contains no content or secrets. Verify mixed-version startup, v2 resume, and
  v2-only history read paths.
- [ ] Verify no new runtime dependency and no new CLI or environment selector.
- [ ] Update this plan and `aidlc-docs/aidlc-state.md` after each step.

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

- `src/fabriek/engine/isolation.py` (re-scoped: the sandbox implementation stays here; the backend adapter package is the registered boundary, wired through `engine/compose.py`)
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
