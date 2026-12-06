# Unit 14 Component Methods - Public Backend Plugin API

**Status:** GENERATED - AWAITING APPROVAL (2026-12-06)

## Public value types

- `JsonValue`: string, number, boolean, null, or a list or mapping of `JsonValue`.
- `PluginConfig`: read-only `Mapping[str, JsonValue]` supplied from the top-level backend configuration in `pipeline.yaml`.
- `BackendOpenRequest`: `run_id`, `workspace`, `state_dir`, and `config`.
- `ExecutionRequest`: command, cwd, env, mounts, timeout, egress, companions, pipeline, step, allowlist, and network.
- `BackendResult`: exit code, stdout, stderr, duration, timeout flag, workspace-write flag, backend name.
- `ExportReport` and `ExportRequest`.
- `BackendCapabilities`: `provision`, `execute`, `export`, `cancel`, `remote_durable_status`, and `streaming_logs`.
- `LogEvent`: run id, step, stream, text, and timestamp.
- `BackendError`, `BackendTimeoutError`, `BackendCancelledError`, `BackendAuthenticationError`, and `BackendCapabilityError`.
- `ConformanceReport`: pass or fail, failures, and checked provider metadata.

## Public protocols

```text
class BackendProvider(Protocol):
    name: str
    api_major: int
    capabilities: BackendCapabilities
    def open(request: BackendOpenRequest) -> BackendSession

class BackendSession(Protocol):
    async def prepare(request: PrepareRequest) -> PreparedWorkspace
    async def provision(command: str, env: Mapping[str, str]) -> None
    async def execute(request: ExecutionRequest) -> BackendResult
    async def export(request: ExportRequest) -> ExportReport
    async def cancel(reason: str) -> None
    async def close() -> None
    def logs() -> AsyncIterator[LogEvent]

class PluginRegistry(Protocol):
    def add_backend(provider: BackendProvider) -> None
```

## Public functions

```text
run_conformance(provider: BackendProvider, config: PluginConfig | None = None) -> ConformanceReport
```

The seam runs the same provider checks Fabriek CI runs against Docker and the bundled local backend plugin. External authors call it from their own tests with their plugin.

## Internal methods

- `PluginLoader.load_extensions`: imports explicit extension refs, refuses workspace-resident modules, calls `register(registry)`.
- `PluginLoader.audit_plugin_imports`: parses the plugin package and rejects imports outside `fabriek.plugin` or the standard library, including literal dynamic import targets.
- `BackendSelection.resolve`: resolves the selected backend name and fails with a clear diagnostic when it is unknown.
- `BackendSelection.list` and `BackendSelection.inspect`: return provider names, API versions, capabilities, and configuration expectations.
- `EngineComposition.build`: registers Docker, the bundled local plugin, and extension-registered providers, then returns the registry.
