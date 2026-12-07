# Unit 14 Code Generation Plan - Public Backend Plugin API

**Status**: PLAN APPROVED (2026-12-06T20:32:42Z). Implementation is present in the working tree (pipeline-authorized). This plan carries no step checkboxes; per-step certification lives in the dev coverage account and is certified at review.

**Stage**: CONSTRUCTION / Code Generation Part 1

**Guardrail**: The plan is preserved as the design record. Implementation now
lives in the working tree under the pipeline; the dev coverage account carries
production `file:line` evidence for each step and review certifies it.

## Inputs

- Requirements: `aidlc-docs/inception/requirements/unit-14-requirements.md`
- Application Design: `aidlc-docs/inception/application-design/`
- Functional Design: `aidlc-docs/construction/unit-14/functional-design/`
- Reuse Analysis: `aidlc-docs/construction/unit-14/reuse-analysis.md`
- NFR Requirements: `aidlc-docs/construction/unit-14/nfr-requirements/`
- Execution plan: `aidlc-docs/inception/plans/execution-plan.md`

## Scope

Deliver a public backend plugin contract inside the main `fabriek`
distribution. A plugin is trusted in-process code, owns its sandboxing and
authentication, and registers through the existing pipeline `extensions:`
entry. Docker remains the built-in default. The repository ships a bundled
local host-process backend plugin. A public conformance seam lets plugin
authors test their own provider.

The public import surface is `fabriek.plugin` only. Plugins never import
`fabriek.core` or `fabriek.engine`. The loader and contract tests enforce that
boundary as a best-effort accidental-coupling guard, not a security sandbox.

## Delivery strategy

Use test-driven development for every step: write the failing test, run it to
confirm red, implement the minimum production change, run the focused test
green, then refactor.

Each step must leave the existing local Docker journey and CLI behavior
working. Backend selection and diagnostics are additive. No new runtime
dependency is introduced.

## Step 1. Public module and contract value types

Create `src/fabriek/plugin/__init__.py` and
`src/fabriek/plugin/contract.py`.

The public module exports:

- `API_VERSION` and the supported major-version constant.
- `PluginRegistry` protocol with `add_backend(provider)`.
- `PluginDescriptor` frozen value object with name, module ref, API version,
  capabilities, provider factory and source.
- `BackendProvider` protocol with `name`, `api_version`, `capabilities` and
  `open`.
- `BackendSession` protocol with async `prepare`, `provision`, `execute`,
  `export`, `cancel`, `close` and the mandatory log stream.
- `PluginConfig` immutable string-keyed mapping.
- `BackendOpenRequest`, `PrepareRequest`, `PreparedWorkspace`,
  `ExecutionRequest`, `BackendResult`, `BackendCapabilities`, `LogEvent`,
  `ExportRequest`, `ExportReport` and the public error taxonomy.

Public values are frozen dataclasses or protocols. No plugin subclasses a
Fabriek base class. The module is self-contained and imports only the standard
library.

Tests: `tests/test_plugin_api_contract.py` asserts the public `__all__`,
protocol method signatures, dataclass fields and defaults, frozen behavior,
version constants and serialization round trips.

## Step 2. Registry and descriptor

Extend `src/fabriek/core/backend/registry.py` rather than creating a second
registry. It already rejects duplicate and unknown names. Add descriptor
metadata and `add_backend(provider)`.

Add the public `PluginRegistry` protocol in `src/fabriek/plugin/registry.py`,
or in `contract.py` if the module stays smaller. The internal registry
implements the protocol. `backend list` and `backend inspect` read descriptors.

Tests: `tests/test_plugin_registry.py` covers add, duplicate rejection,
unknown name, descriptor fields, deterministic ordering and public protocol
conformance. Extend `tests/test_core_backend_registry.py` for the adapter.

## Step 3. Explicit registration and import audit

Extend `src/fabriek/engine/registry.py`:

- Add `Registry.add_backend` delegating to the backend registry.
- In `load_extensions`, after importing a `module:Class` ref, call the
  extension's `register(registry)`. The extension submits providers through
  `Registry.add_backend`; the loader does not resolve or register a backend
  again after the callback. Document-only extensions keep working.
- `Registry.add_backend` applies the public import audit, checks the declared
  public API major version and the provider's declared capabilities, and
  registers atomically. A failed check leaves no partial registry entry and
  fails at load time with the plugin name and both versions or the missing
  capability. Registration checks provider metadata only; the mandatory log
  stream belongs to the session and is checked when the session opens.
- Reuse the existing workspace-resident refusal before import.

Add `src/fabriek/engine/plugin_audit.py` with the static AST scan:

- Inspect the plugin module tree for imports and literal
  `importlib.import_module` or `__import__` targets.
- Reject `fabriek.core`, `fabriek.engine`, `fabriek.backends`, `fabriek.viz`
  and `fabriek.reporting`.
- Allow `fabriek.plugin`, the standard library and the plugin's own package.
- Return a clear error naming the offending import.
- Document that the scan is a best-effort guard, not a security boundary.

Tests: `tests/test_plugin_loader.py` covers explicit refs, invalid refs,
version refusal, missing capability, internal import rejection, literal dynamic
import rejection, workspace refusal, duplicate registration and a successful
bundled local plugin load. No test-only bypass path.

## Step 4. CLI selection, composition and fanout

Add `--backend NAME` to the run and fanout commands in
`src/fabriek/engine/cli.py`. Docker remains the default. Add:

- `fabriek backend list`
- `fabriek backend inspect NAME`

The list output includes name, API version, capabilities and source. Inspect
output is stable and machine-readable.

Extend `src/fabriek/engine/compose.py` so the registry includes providers
registered by pipeline extensions, with the Docker provider still registered
by composition. Keep concrete backend imports limited to `compose.py` and the
CLI composition path. Do not add a concrete backend import to stages, graph,
agents, fanout or view code.

Pass one selected backend through `src/fabriek/engine/fanout.py` and the fanout
launcher. Mixed-backend fanout stays out of scope.

Tests: `tests/test_cli_backend.py` for flags, list, inspect, default Docker,
unknown backend and error wording; `tests/test_fanout_backend_selection.py` for
one backend across all entries; `tests/test_engine_composition.py` for
extension-provided providers.

## Step 5. Public lifecycle, log stream and Docker bridge

Align the shared backend protocol with the public lifecycle. Add the mandatory
ordered `LogEvent` stream and informational session status to the core
contract. Sessions remain run-scoped and transient.

The Docker provider and `DockerBackendSession` implement the public protocol.
They may keep internal request translation, but the public types are the only
provider-facing contract. Optional capabilities are checked before
`cancel`, workspace import, workspace export and remote durable status; an
unsupported optional operation fails loudly. Registration does not inspect the
session log stream. Core checks that the returned session exposes the mandatory
ordered log stream when the session opens, before prepare or execute. A missing
stream fails before execution.

Remove the obsolete `BackendCapabilities.provision` check from
`src/fabriek/core/orchestration/step_executor.py`. Provision is gated only on
whether `setup_cmd` is present; the capability schema no longer has a
`provision` flag.

Tests: extend `tests/test_docker_backend_package.py`,
`tests/test_step_executor.py` and add `tests/test_backend_session_contract.py`
for lifecycle ordering, log events, setup-gated provision after capability
removal, capability checks, cancellation, cleanup, idempotent close and error
wrapping.

## Step 6. Bundled local backend plugin

Create `src/fabriek/plugins/local/` as a normal bundled plugin:

- Implements the public provider and session protocols.
- Runs local host processes without sandboxing.
- Streams stdout and stderr as `LogEvent` values.
- Executes a real short pipeline.
- Registers through the same explicit extension path.
- Is selected by name, not by a special case.
- Is documented as trusted local execution, not a production default.

Do not make the bundled plugin a second engine or a private test hook. Keep the
test support host backend as test infrastructure where other tests need it,
but the shipped plugin is the public example.

Tests: `tests/test_bundled_local_plugin.py` covers registration, selection,
real execution, log events, cancellation, missing workspace and conformance.

## Step 7. Conformance seam

Create `src/fabriek/plugin/conformance.py` with `run_conformance(provider)`, and export it from `src/fabriek/plugin/__init__.py` so `fabriek.plugin.run_conformance` is public.
It exercises registration, version compatibility, capabilities, prepare,
provision, execute with a deterministic short command, log stream, export,
cancel, close and a missing-credential failure where applicable.

Return a structured result with named checks and failures. Do not require
network access, cloud credentials or a live AKS cluster. Fabriek CI runs the
seam against Docker and the bundled local plugin. External authors can call it
from their own tests.

Tests: `tests/test_plugin_conformance.py` covers passing providers, missing
capability, missing log stream, missing credential, failed cleanup, bounded
timeouts and a provider that reports success for a failed operation.

## Step 8. Contract compatibility matrix and property-based tests

Add the release-blocking contract matrix:

- Snapshot tests for public `__all__`, protocol and method signatures, dataclass
  fields and defaults, capability and error taxonomy, and version constants.
- Hypothesis round-trip properties for public value serialization.
- Hypothesis invariants for capability mapping, version compatibility,
  registry uniqueness and idempotent close.
- A clean-venv test that builds and installs the wheel, imports only
  `fabriek.plugin`, and builds and loads a minimal plugin against it.

The clean-venv test must not import `fabriek.core` or `fabriek.engine` from
the plugin package.

Tests: `tests/test_plugin_api_contract.py`,
`tests/test_plugin_api_contract_pbt.py` and
`tests/test_plugin_wheel_contract.py`. Use the existing Hypothesis dependency;

do not add a new test framework.

## Step 9. Documentation and release surface

Write `docs/plugin-api.md` and add it to `mkdocs.yml` navigation. It must
cover:

- Public import surface and version policy.
- Explicit `module:Class` registration through pipeline `extensions:`.
- `add_backend` and the public registry.
- Lifecycle, log stream, capabilities, values and errors.
- Configuration in `pipeline.yaml` and plugin-owned authentication.
- Cancellation, cleanup and failure behavior.
- Conformance seam usage.
- Packaging, version declaration and selection.
- Trust boundary: trusted in-process code with operator privileges, plugin
  owns sandboxing and support.
- A complete AKS-oriented walkthrough that does not require reading Fabriek
  source.

Update `README.md` and the existing GitHub Pages docs. Link the bundled local
plugin as the minimal working example. The acceptance criterion is an external
agent can build and select an AKS backend from the PyPI page and linked docs
without reading Fabriek source.

Tests: `tests/test_plugin_docs.py` asserts the required sections and CLI
examples. Run `mkdocs build --strict`.

## Step 10. Verification and release gate

Run:

- Focused plugin, registry, loader, CLI, backend and conformance suites.
- The full non-Docker suite.
- The Docker-marked suite, including the real local Docker and LLM qa-e2e
  journey.
- `tests/test_repo_ascii.py`, `tools/check_no_em_dash.py`, compileall and
  `git diff --check`.
- The clean-venv wheel contract test.
- `mkdocs build --strict`.
- A dependency check proving no new runtime dependency.

Confirm the public import audit rejects internal imports, the CLI defaults to
Docker, one backend is used per fanout, and plugin failures never produce a
successful run.

## Files

**Create**

- `src/fabriek/plugin/__init__.py`
- `src/fabriek/plugin/contract.py`
- `src/fabriek/plugin/registry.py`
- `src/fabriek/plugin/conformance.py`
- `src/fabriek/engine/plugin_audit.py`
- `src/fabriek/plugins/local/__init__.py`
- `src/fabriek/plugins/local/provider.py`
- `src/fabriek/plugins/local/session.py`
- `docs/plugin-api.md`
- `tests/test_plugin_api_contract.py`
- `tests/test_plugin_registry.py`
- `tests/test_plugin_loader.py`
- `tests/test_cli_backend.py`
- `tests/test_fanout_backend_selection.py`
- `tests/test_bundled_local_plugin.py`
- `tests/test_plugin_conformance.py`
- `tests/test_plugin_api_contract_pbt.py`
- `tests/test_plugin_wheel_contract.py`
- `tests/test_plugin_docs.py`

**Modify**

- `src/fabriek/core/backend/contract.py`
- `src/fabriek/core/backend/registry.py`
- `src/fabriek/core/config.py`
- `src/fabriek/engine/registry.py`
- `src/fabriek/engine/compose.py`
- `src/fabriek/engine/cli.py`
- `src/fabriek/engine/fanout.py`
- `src/fabriek/engine/graph.py`
- `src/fabriek/engine/stages.py`
- `src/fabriek/core/orchestration/step_executor.py`
- `src/fabriek/backends/docker/provider.py`
- `src/fabriek/backends/docker/session.py`
- `pyproject.toml` only for package data or entry metadata, never for a new
  runtime dependency
- `mkdocs.yml`
- `README.md`
- `tests/test_core_backend_registry.py`
- `tests/test_core_backend_contract.py`
- `tests/test_step_executor.py`
- `tests/test_docker_backend_package.py`
- `tests/test_engine_composition.py`
- `tests/test_cli_cluster.py`
- `tests/test_run_pipeline_backend.py`

**Delete**

- No production module is deleted by this unit.

**Read (context only)**

- `src/fabriek/core/execution/`
- `src/fabriek/engine/graph.py`
- `src/fabriek/engine/fanout.py`
- `src/fabriek/backends/docker/`
- `tests/support/host_backend.py`
- `aidlc-docs/construction/unit-14/functional-design/`
- `aidlc-docs/construction/unit-14/reuse-analysis.md`
- `aidlc-docs/construction/unit-14/nfr-requirements/`

## Out of scope

- A Kubernetes/AKS backend implementation. Unit 15 owns the first external
  plugin.
- Extracting Docker to `src/fabriek/plugins/docker/`. Follow-up unit.
- A separate `fabriek-plugin-api` distribution. Deferred.
- Python entry-point discovery, a marketplace, plugin installation or update,
  and out-of-process plugin sandboxing.
- Mixed-backend fanout.
- Plugin-specific UI or a second view model.
- Changing the existing Docker default journey or pipeline format.
- New runtime dependencies.

## Dependencies and sequencing

Steps 1 and 2 establish the public contract and registry. Step 3 makes
registration real. Step 4 makes selection and diagnostics real. Step 5 aligns
the Docker lifecycle. Step 6 proves a second bundled backend. Step 7 provides
the conformance seam. Step 8 locks the contract. Step 9 documents the public
surface. Step 10 runs the release gate.

Every step is TDD. Do not begin Step 2 until Step 1's focused tests are green.
Do not claim the public API is usable until the clean-venv wheel test passes.

## Approval

- **Plan status**: APPROVED FOR PLANNING
- **Approval options**: Request Changes / Authorize Code Generation
- **Code written**: present in the working tree; see the dev coverage account
- **Commit**: docs committed on `docs/backend-plugin-api-plan`; implementation pending review certification and the pipeline commit step
