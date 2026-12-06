# Unit-7 Code Summary - Backend Adapters and Composition

- `src/fabriek/core/backend/contract.py` defines the async run-scoped
  provider/session ports, capability, request, result, and export values, and
  typed backend errors. It imports only the standard library.
- `src/fabriek/core/backend/registry.py` is the deterministic named registry:
  duplicate and unknown names fail loudly, and it owns no session lifecycle.
- `src/fabriek/backends/docker/` implements the production adapter over the
  existing run-scoped sandbox. It imports `fabriek.core` only;
  `DockerBackendProvider` constructs the peer container backend directly,
  so the adapter never imports the engine.
- `src/fabriek/core/execution/` owns the shared execution value types,
  `Sandbox` boundary, mount and companion resolution, process helpers, egress
  policy and proxy support, presets, and seccomp profile resolution. The Docker
  backend imports this package; the engine imports it directly.
- `src/fabriek/engine/compose.py` and `engine/cli.py` are the only engine
  modules that import a concrete adapter. `compose.py` builds the registry with
  the container provider and selects by name; the provider builds the container
  backend itself. `compose.py` also exposes the live-session bridge used by the
  stage layer to route execution through `StepExecutor`.
- `tests/test_engine_import_direction.py` enforces that no other engine module
  imports `fabriek.backends`. `tests/test_core_import_direction.py` scans core
  and adapter imports.
