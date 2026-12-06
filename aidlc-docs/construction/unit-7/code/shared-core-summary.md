# Unit-7 Code Generation Summary - shared core and local backend seam

## Shared core (`src/fabriek/core`)

- `backend/`: dependency-free async backend contract (`BackendProvider`,
  `BackendSession`, `BackendCapabilities`, open/prepare/provision/execute/export
  values, typed errors) and a deterministic `BackendRegistry` that rejects
  duplicate and unknown names loudly. Imports only the standard library.
- `run/`: `Run` aggregate root, `StepAttempt`, `StepResult`, `RunSnapshot`,
  `RunIdentity`, and `StepOutcome`. `projection.py` maps the snapshot to and from
  the existing LoopState shape and preserves unknown keys. `legacy.py` defines
  `V2_CHECKPOINT_DB = loop-checkpoints-v2.sqlite`, detects a legacy checkpoint
  by path only, and emits one path-only warning.
- `orchestration/`: `StepExecutor` (the single prepared-step path used by every
  sandbox-executed stage kind), `outcome_from_update` (the single authoritative step-outcome rule),
  and the `PipelineRunner` port.
- `fanout/`: in-memory `Fanout` aggregate, `FanoutEntry`, thread-safe
  `FanoutProgress`, and `FanoutSnapshot`. The `FanoutLauncher` protocol is retained as a future seam; unit 7 production uses `LocalFanoutLauncher.run` and `cancel` directly.
- `view/`: read-only `ViewReadModel` over injected run, fanout, history, and
  stats sources.

## Adapters and composition

- `fabriek.backends.docker` implements the core contract over the existing
  run-scoped sandbox through `asyncio.to_thread`; it imports core only.
- `fabriek.engine.compose` and `fabriek.engine.cli` are the only engine
  modules that name a concrete adapter. `compose` builds the registry and
  selects by name; extra providers are the code-only test seam. Shared
  execution values and helpers live in `fabriek.core.execution`.
- `tests/support/host_backend.py` is the test-only host-process backend. It is
  never exported from `fabriek` and is not user-selectable.

## Integration notes

- `engine/graph.py`, `engine/run_status.py`, and `reporting/sources.py` now read
  the shared `V2_CHECKPOINT_DB` constant, so graph startup and history discovery
  cannot drift. `run_pipeline` emits the v1-data warning once per start.
- V1 data is ignored, not migrated, rewritten, or deleted. Detection names the
  path and never opens the file.
- Fanout progress remains in memory; the existing parent/child protocol and
  console/page output are preserved.

## Dependency direction

`tests/test_core_import_direction.py` scans every core module with the AST and
proves, in a fresh subprocess, that importing core reaches no engine, viz,
reporting, or backend package. `tests/test_engine_import_direction.py` scans
every engine module and allows a backend import only in `compose.py` and
`cli.py`. The backend adapter imports without loading the engine.
