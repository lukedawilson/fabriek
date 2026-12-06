# Unit-14 Business Rules - Public Backend Plugin API

**Status**: GENERATED - AWAITING USER APPROVAL (2026-12-06).

## Loading and Registration

- **BR-PLUG-1** A backend is registered only through an explicit
  `module:Class` ref in the pipeline `extensions:` list. There is no entry-point
  discovery, plugin marketplace, or automatic import of installed packages.
- **BR-PLUG-2** The loader resolves the ref, applies the public import audit,
  and rejects workspace-resident or internal-module imports before import. It
  imports the module and instantiates the extension. The extension's
  `register(registry)` submits providers through `add_backend`; document-only
  extensions keep working.
- **BR-PLUG-3** `add_backend` applies the public import audit to the provider
  module, checks the declared public API major version and the provider's
  declared capabilities, and only then registers. Registration checks provider
  metadata only. An incompatible version is rejected at load time with a
  diagnostic naming both versions.
- **BR-PLUG-4** Registration is atomic: `add_backend` validates before adding.
  A failed plugin does not leave a partial registry entry, and there is no
  second registration pass after `register(registry)` returns.
- **BR-PLUG-5** Duplicate names and unknown names fail loudly. Name resolution
  is deterministic.
- **BR-PLUG-6** A registered descriptor is immutable. A later extension cannot
  silently replace it.
- **BR-PLUG-7** `--backend NAME` selects a backend for a run or a fanout
  invocation. Docker remains the default when no selector is supplied.
- **BR-PLUG-8** One backend selection applies to the whole fanout invocation.
  Mixed-backend fanout is not supported in unit 14.

## Configuration and Authentication

- **BR-CONF-1** `PluginConfig` is an immutable string-keyed mapping. Fabriek
  checks only that the value is a mapping and passes it to the selected plugin.
- **BR-CONF-2** The plugin defines and validates its own keys. Fabriek does not
  know plugin-specific credential fields.
- **BR-CONF-3** Fabriek does not read `os.environ`, resolve backend credentials,
  read a secret store, or pass its control-plane token to a plugin.
- **BR-CONF-4** Missing or invalid credentials raise a public backend error
  before any execution starts. Fabriek does not retry authentication as a
  transient execution failure.
- **BR-CONF-5** Fabriek logs key names and presence only. It never logs
  credential values. The plugin is responsible for redacting its own
  credential errors.

## Session Lifecycle and Execution

- **BR-SESS-1** A session is run-scoped. It is created by `open` and is never
  reused by another run or another fanout entry.
- **BR-SESS-2** The public operations are `prepare`, `provision`, `execute`,
  `export`, `cancel`, and `close`. They are asynchronous at the public
  boundary.
- **BR-SESS-3** Session status is informational. A backend may skip
  `provision` when it has no setup work. Core never gates scheduling on status.
- **BR-SESS-4** Logs are mandatory and ordered per session. Core checks the
  stream when the session opens, before prepare or execute. A backend that
  cannot emit a log stream fails loudly rather than producing a silent run.
- **BR-SESS-5** Core checks `BackendCapabilities` before calling an optional
  operation. Capabilities are immutable for the life of a session.
- **BR-SESS-6** An unsupported optional operation fails loudly. It is not
  silently ignored and it is never reported as success.
- **BR-SESS-7** `cancel` requests cancellation and has a bounded wait where the
  contract can enforce one. A cancelled run is never reported as successful.
- **BR-SESS-8** `close` is idempotent and releases resources. Calling it twice
  is not an error.
- **BR-SESS-9** Plugin exceptions are wrapped in `BackendError`. The run fails,
  cleanup is attempted, and no plugin failure is reported as success.

## Execution Facts and Core Ownership

- **BR-EXEC-1** Core owns pipeline traversal, stage routing, retries, verdicts,
  run state, checkpoint projection, fanout grouping, and the shared view
  model. A plugin supplies execution mechanics and execution facts only.
- **BR-EXEC-2** A plugin does not provide a second orchestration path, a second
  run model, or a second viz.
- **BR-EXEC-3** `BackendResult` reports facts: exit code, output, duration,
  timeout, and whether the workspace was written. It does not decide stage
  routing or verdicts.

## Conformance

- **BR-CONFORM-1** `run_conformance(provider)` is the public conformance seam.
  It accepts a provider or provider factory and returns a structured result.
- **BR-CONFORM-2** The seam checks registration, version, capabilities,
  prepare, provision, execute, log stream, export, cancel, close, and a
  missing-credential failure case.
- **BR-CONFORM-3** The seam does not require a live cloud identity.
  Provider-specific live checks stay in that plugin's own tests.
- **BR-CONFORM-4** Conformance is self-service compatibility help. It is not
  an approval, certification, or support gate. Fabriek CI runs it against
  Docker and the bundled local backend plugin to protect the public contract.

## Bundled Plugin and Docker

- **BR-BUNDLE-1** Docker remains the built-in default backend and implements
  the public provider and session protocols. Existing Docker users keep the
  current default journey.
- **BR-BUNDLE-2** The bundled local backend plugin is a normal plugin under
  `src/fabriek/plugins/local/`, registered through the same public path. It is
  trusted local execution without sandboxing and is not a production default.
- **BR-BUNDLE-3** Extracting Docker into `src/fabriek/plugins/docker/` later
  does not change the public domain model, types, or registration path.

## Documentation and Tests

- **BR-DOC-1** `docs/plugin-api.md` and the PyPI README must let an external
  agent implement, package, register, test, and select an AKS backend without
  reading Fabriek source.
- **BR-DOC-2** Documentation states plainly that plugins are trusted in-process
  code with operator privileges and that the plugin owns sandboxing and
  support.
- **BR-DOC-3** Documentation covers the public import surface, API version,
  registration, lifecycle, capabilities, request and result types, error
  taxonomy, configuration and authentication, cancellation, logs, conformance,
  packaging, and a complete AKS-oriented walkthrough.
- **BR-DOC-4** The GitHub Pages docs site carries the same plugin API material
  as the repository and PyPI documentation.
- **BR-TEST-1** Contract-compatibility tests pin the public import surface,
  signatures, dataclass fields and defaults, capability and error taxonomy,
  version constants, and serialization round trips. They are release blockers.
- **BR-TEST-2** Hypothesis property tests cover public value round trips,
  mapping and idempotence invariants, signature and field invariants, and
  generator quality.
- **BR-TEST-3** Fabriek CI runs the conformance seam against Docker and the
  bundled local backend plugin.

## Files and Reuse Points

- `src/fabriek/plugin/contract.py` owns the public-safe value types and
  protocols generalized from `src/fabriek/core/backend/contract.py:31,46,74,94,125,144`.
  The core contract module keeps compatibility re-exports.
- `src/fabriek/core/backend/registry.py:13` `BackendRegistry` is extended to
  implement the public `PluginRegistry` protocol; there is no second registry.
- `src/fabriek/engine/registry.py:185,245` `add_document_loader` and
  `load_extensions` are extended with `add_backend`; the existing workspace
  import refusal and explicit `module:Class` loading flow are reused.
- `src/fabriek/engine/compose.py:33,57` `build_backend_registry` and
  `select_backend` are reused for composition and selection.
- `src/fabriek/backends/docker/provider.py:38` and
  `src/fabriek/backends/docker/session.py` are extended to implement the
  public provider and session protocols.
- `tests/support/host_backend.py` is generalized into
  `src/fabriek/plugins/local/`; tests use the bundled plugin or a thin wrapper.
- `src/fabriek/engine/cli.py` is extended with `--backend`, `backend list`,
  and `backend inspect`.
- `src/fabriek/plugin/conformance.py` is the new public conformance seam.
- `docs/plugin-api.md` is the new public documentation surface.

## Requirements Traceability

| Requirement | Design evidence |
| --- | --- |
| FR-14.1 | `PluginDescriptor`, `PluginRegistry`, public `fabriek.plugin` module |
| FR-14.2 | `BackendProvider`, `BackendSession`, request/result/capability/error values |
| FR-14.3 | `PluginDescriptor.api_version`, loader version check |
| FR-14.4 | BR-TEST-1, BR-TEST-2 |
| FR-14.5 | BR-PLUG-1, BR-PLUG-2, `add_backend` |
| FR-14.6 | Public `PluginRegistry` protocol |
| FR-14.7 | BR-PLUG-5, BR-PLUG-6 |
| FR-14.8 | BR-PLUG-7, `backend list`, `backend inspect` |
| FR-14.9 | BR-PLUG-8, `BackendSelection` |
| FR-14.10 | BR-SESS-2, async public operations |
| FR-14.11 | BR-SESS-5, BR-SESS-6, `BackendCapabilities` |
| FR-14.12 | BR-SESS-4, `LogEvent` |
| FR-14.13 | BR-EXEC-1, BR-EXEC-2, BR-EXEC-3 |
| FR-14.14 | BR-CONF-1, BR-CONF-3 |
| FR-14.15 | BR-CONF-3, BR-CONF-4, plugin-owned auth |
| FR-14.16 | BR-DOC-3, BR-CONF-5 |
| FR-14.17 | BR-SESS-9, `BackendError`, cleanup |
| FR-14.18 | BR-BUNDLE-2, BR-DOC-2, trust boundary |
| FR-14.19 | BR-BUNDLE-2, local plugin trust |
| FR-14.20 | BR-BUNDLE-1, Docker conformance |
| FR-14.21 | BR-BUNDLE-2, bundled local plugin |
| FR-14.22 | BR-CONFORM-4, BR-TEST-3 |
| FR-14.23 | BR-CONFORM-4, self-service conformance |
| FR-14.24 | BR-PLUG-3, BR-SESS-5, no support gate |
| FR-14.25 | BR-DOC-1, BR-DOC-4 |
| FR-14.26 | BR-DOC-3, AKS walkthrough |
| NFR-14.1 | BR-PLUG-3, BR-TEST-1 |
| NFR-14.2 | BR-TEST-1, contract snapshots |
| NFR-14.3 | BR-PLUG-2, public import audit |
| NFR-14.4 | BR-CONF-1, standard library only |
| NFR-14.5 | BR-SESS-9, BR-CONF-4 |
| NFR-14.6 | BR-SESS-7, bounded cancellation |
| NFR-14.7 | BR-CONF-3, BR-CONF-5 |
| NFR-14.8 | BR-DOC-2, trust clarity |
| NFR-14.9 | BR-PLUG-5, BR-PLUG-3, diagnostics |
| NFR-14.10 | BR-DOC-1, documentation release blocker |
| NFR-14.11 | BR-TEST-2, Hypothesis properties |
| NFR-14.12 | BR-BUNDLE-1, additive selection |
| NFR-14.13 | `fabriek.plugin` in the main distribution |
