# Unit-14 Domain Entities - Public Backend Plugin API

**Status**: GENERATED - AWAITING USER APPROVAL (2026-12-06).

## Domain Exposition

The domain is the contract between Fabriek and a backend plugin. Fabriek owns
the run, pipeline traversal, retries, verdicts, fanout grouping, checkpoints,
and view model. A plugin owns execution mechanics and execution facts. The
public vocabulary is intentionally small: a registry of plugin descriptors, a
provider that opens a run-scoped session, the session itself, and the values
exchanged with it.

Plugins are trusted in-process code with operator privileges. They own their
sandboxing and support. The public API does not claim to sandbox a plugin.

## Entities and Value Objects

### PluginDescriptor

An immutable value object that identifies one registered plugin.

Fields:

- `name`: stable backend name used by `--backend`, `backend list`, and
  `backend inspect`.
- `module_ref`: the explicit `module:Class` ref from the pipeline
  `extensions:` list.
- `api_version`: the declared public API major version.
- `capabilities`: the provider capabilities declared at load time.
- `provider_factory`: the factory that creates the provider.
- `source`: the extension source that registered it.

Identity is `name`. The descriptor is not persisted.

### PluginRegistry

The aggregate of registered descriptors for one Fabriek process.

Responsibilities:

- register a descriptor exactly once;
- reject duplicate names and unknown names loudly;
- resolve a backend name deterministically;
- list and inspect registered descriptors for diagnostics.

The registry has no durable storage. It exists for the lifetime of the process.

### BackendProvider

The public factory port for a backend.

Fields and operations:

- `name`: the backend name.
- `api_version`: the declared public API major version.
- `capabilities`: the immutable capability set.
- `open(open_request)`: create a run-scoped `BackendSession`.

A provider is created by a plugin descriptor. Docker and the bundled local
backend plugin both expose a provider through the same public protocol.

### BackendSession

A run-scoped, transient execution handle. It is not persisted.

Operations:

- `prepare`: validate and prepare the workspace or input.
- `provision`: run backend-specific setup when the provider supports it.
- `execute`: execute one prepared request and return a result.
- `export`: copy changed files or artifacts back.
- `cancel`: request cancellation.
- `close`: release resources idempotently.
- `logs`: emit an ordered stream of execution events.

The session exposes an informational status (`prepared`, `provisioned`,
`executing`, `exported`, `closed`). A backend may skip stages when it has no
setup work. Core never gates scheduling on the status; it gates optional
operations on declared capabilities.

### PluginConfig

An immutable string-keyed mapping supplied by the operator or pipeline. The
plugin defines and validates its own keys. Fabriek checks only that the value
is a mapping and passes it to `open`. It does not read `os.environ`, resolve
backend credentials, or pass its control-plane token.

### ExecutionRequest

The public request value for one execution. It carries the command or prepared
operation, working directory, explicit environment, mounts or workspace input,
timeout, network values, pipeline and step identity, and the plugin config
reference. It contains no inherited environment and no control-plane secret.

### BackendResult

The public result value for one execution. It carries the exit code, stdout,
stderr, duration, timeout flag, whether the workspace was written, and the
backend name. It does not decide retries, verdicts, or stage routing.

### LogEvent

An ordered execution event emitted by a session. It carries a per-session
monotonic sequence, a timestamp, a level, a message or structured payload, and
the step identity when known. Logs are mandatory. A backend that cannot stream
logs fails loudly.

### BackendCapabilities

An immutable value object declaring optional operations:

- `cancellation`
- `workspace_import`
- `workspace_export`
- `remote_durable_status`

Streaming logs are mandatory and are not a capability flag. Core checks the
capability before calling an optional operation and fails loudly when the
provider does not support it.

### BackendError

The public error taxonomy. It distinguishes configuration, authentication,
version, capability, execution, cancellation, timeout, and cleanup failures.
Plugin exceptions are wrapped in this taxonomy. A plugin failure never reports
success.

### BackendSelection

A value object recording the selected backend name and the source of the
selection (CLI, pipeline default, or Docker default). One selection applies to
a whole fanout invocation.

### ConformanceResult

A structured result from the public conformance seam. It records the checked
plugin, the public API version, the lifecycle assertions, and pass or fail
findings. It is transient and not persisted.

## Relationships

- A `PluginRegistry` contains zero or more `PluginDescriptor` values.
- A `PluginDescriptor` exposes one `BackendProvider`.
- A `BackendProvider` opens zero or more `BackendSession` handles over its
  lifetime.
- A `Run` uses one `BackendSession` and carries one `PluginConfig`.
- A `BackendSession` receives `ExecutionRequest` values, returns
  `BackendResult` values, and emits `LogEvent` values.
- A `ConformanceResult` verifies a `PluginDescriptor` or its provider.
- Docker is a built-in provider. The bundled local backend is a descriptor in
  the same registry. A future Kubernetes/AKS plugin is another descriptor.

## ERD

```mermaid
erDiagram
    PLUGIN_REGISTRY ||--o{ PLUGIN_DESCRIPTOR : contains
    PLUGIN_DESCRIPTOR ||--|| BACKEND_PROVIDER : exposes
    BACKEND_PROVIDER ||--o{ BACKEND_SESSION : opens
    RUN ||--|| BACKEND_SESSION : uses
    RUN ||--|| PLUGIN_CONFIG : carries
    BACKEND_SESSION ||--o{ EXECUTION_REQUEST : receives
    BACKEND_SESSION ||--o{ BACKEND_RESULT : returns
    BACKEND_SESSION ||--o{ LOG_EVENT : emits
    PLUGIN_DESCRIPTOR ||--o{ CONFORMANCE_RESULT : verified_by
```

## Invariants

- A backend name is unique in a registry.
- A descriptor is validated before registration.
- An incompatible major version is rejected before registration.
- A session is bound to one run and is not reused by another run.
- Logs are ordered per session and are never silently dropped.
- Optional operations are called only when the capability is advertised.
- `close` is idempotent.
- Core never infers execution facts from the provider name.
- Core never persists a plugin session or plugin configuration secret.

## Requirements Traceability

The complete FR-14.x and NFR-14.x mapping is recorded in
`business-rules.md` under `Requirements traceability`.
