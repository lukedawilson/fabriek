# Unit-7 Code Summary - Backend Adapters and Composition

- `src/fabriek/core/backend/contract.py` defines the async run-scoped
  provider/session ports, capability, request, result, and export values, and
  typed backend errors. It imports only the standard library.
- `src/fabriek/core/backend/registry.py` is the deterministic named registry:
  duplicate and unknown names fail loudly, and it owns no session lifecycle.
- `src/fabriek/backends/${W}/` implements the production adapter over the
  existing run-scoped sandbox. It imports `fabriek.core` only; the sandbox
  factory is injected by `src/fabriek/engine/compose.py`, so the adapter never
  imports the engine.
- `src/fabriek/engine/compose.py` is the single engine module that names a
  concrete adapter. It builds the registry with the container provider, accepts
  explicit test/prototype providers, selects by name, and supplies the
  production sandbox factory. It also exposes the live-session bridge used by
  the stage layer to route execution through `StepExecutor`.
- `tests/test_core_import_direction.py` now statically scans the adapter
  package for engine, viz, or reporting imports and keeps the runtime import
  guard.
