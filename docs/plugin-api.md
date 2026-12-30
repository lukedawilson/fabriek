# Backend plugins

Fabriek can run its pipeline execution through a backend plugin. A plugin
supplies execution mechanics and execution facts; Fabriek keeps pipeline
traversal, stage routing, retries, verdicts, run state, checkpoints, fanout
grouping, and the shared view model.

Plugins are **trusted in-process code with the operator's privileges**. They
are not sandboxed by the plugin API, and they own their sandboxing,
authentication, and support.

The built-in Docker backend is the default.

## The bundled local backend

Fabriek includes a second backend, `local`, that runs each step as an ordinary
process on your machine. **It has no sandbox:** steps can read your files and use
your network, whatever `mounts:` and `egress:` say. Use it to test a pipeline, or
as an example to copy, and only with commands and agents you trust.

It is never used unless you load its extension and select it:

```yaml
extensions:
  - fabriek.plugins.local:LocalBackendExtension
backend: local
```

## Minimal working example

The bundled local plugin is the shortest complete implementation to read
before writing your own:

- `src/fabriek/plugins/local/provider.py` declares the provider name, API
  version, capabilities, and `open`.
- `src/fabriek/plugins/local/session.py` implements the async lifecycle and
  the mandatory ordered `LogEvent` stream.
- `LocalBackendExtension.register` submits the provider through
  `registry.add_backend`, exactly the path an external plugin uses.

Copy its shape and replace the parts that start processes. Register the plugin through the pipeline `extensions:` list and select
it with `--backend`.

## Public import surface

External plugins import only `fabriek.plugin`:

```python
from fabriek.plugin import (
    API_VERSION,
    BackendCapabilities,
    BackendOpenRequest,
    BackendResult,
    BackendSession,
    DocumentLoader,
    DocumentLoaderRegistry,
    FanoutCapableLoader,
    FanoutEntry,
    PluginUsageError,
    default_slug,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    LogEvent,
    PluginConfig,
    PreparedWorkspace,
    PrepareRequest,
    run_conformance,
)
```

The module uses the Python standard library only. It does not import
`fabriek.core`, `fabriek.engine`, `fabriek.backends`, `fabriek.viz`, or
`fabriek.reporting`.

## Version policy

`API_VERSION` is the public contract major version. A provider declares the
major it was built against:

```python
class MyProvider:
    name = "aks"
    api_version = API_VERSION
    capabilities = BackendCapabilities()
```

Fabriek accepts the same major and every supported minor on that major. A
mismatch fails at load time and names both versions. Removing or changing a
public symbol, signature, value type, capability, or error code requires a
major-version bump.

## Registration

Registration is explicit. Fabriek does not discover entry points or import
installed packages automatically. List a `module:Class` extension ref in the
pipeline `extensions:` block:

```yaml
extensions:
  - my_aks_plugin:MyExtension

backend: aks

backend_config:
  kubeconfig: /home/operator/.kube/config
  namespace: agents
```

The loader audits the plugin module's imports, imports it, instantiates the
extension, and calls `register(registry)`. The extension registers each
provider with `add_backend`:

```python
class MyExtension:
    name = "aks"

    def register(self, registry):
        registry.add_backend(MyProvider(), source="my_aks_plugin:MyExtension")
```

`add_backend` checks the declared major version and capabilities and then
registers an immutable `PluginDescriptor` atomically. A duplicate name, an
incompatible version, or a failed import audit leaves no partial entry. The
import audit is a best-effort accidental-coupling guard, not a security
boundary.

Document-only extensions are audited too: a loader imports from
`fabriek.plugin` (including `fabriek.plugin.loaders`), never
`fabriek.engine.*`.

## Document loaders

A document loader injects task context (a doc map plus a subject) into a run.
A document-only extension type-checks its argument as `DocumentLoaderRegistry`
and registers with `add_document_loader`:

```python
from pathlib import Path

from fabriek.plugin import (
    DocumentLoaderRegistry,
    FanoutEntry,
    default_slug,
)


class PlanLoader:
    name = "plans"
    defaultable = False

    def add_cli_args(self, parser, *, multi=False):
        parser.add_argument("--plans", dest="plans",
                            action="append" if multi else "store",
                            default=None)

    def resolve(self, args):
        path = Path(args.plans)
        return ({path.name: path.read_text(encoding="utf-8")},
                f"plan {path.stem}")

    def fanout_entries(self, args):
        if not args.plans:
            return None
        return [FanoutEntry(slug=default_slug(Path(value).stem),
                            label=f"plan {Path(value).name}",
                            invocation=("--plans", value))
                for value in args.plans]


class MyExtension:
    name = "plans"

    def register(self, registry: DocumentLoaderRegistry):
        registry.add_document_loader(PlanLoader())
```

`DocumentLoader` (`name`, `defaultable`, `add_cli_args(parser, *, multi=False)`,
`resolve(args)`) is the base protocol. `FanoutCapableLoader` adds
`fanout_entries(args)`; implement it only when the loader can launch one run
per document source. A loader may also provide the optional hooks
`default_source_slug()` (the source slug for a zero-source run) and
`sources(args)` (a source path per doc key).

Each `FanoutEntry` carries a git-safe `slug`, a `label`, and the `invocation`
argv fragment that selects the source on a stock single-run call. Derive the
slug with `default_slug`; a plugin-supplied slug that is not already
git-safe (a path separator, `..`, a leading `-`, and so on) is rejected
before any worktree is created.

A loader raises `PluginUsageError` for a usage error (for example an
unreadable document path). `fabriek` maps it to exit code 2 with one
`fabriek: ...` line, like every other CLI usage error.

## Lifecycle

`BackendOpenRequest.run_id` is the stable identity of the run: the checkpoint
thread ID for real pipeline runs. The engine generates it once for a fresh run
and reuses it unchanged on `--resume`, so a provider can key its own records
(for example a ledger or run lease) by it. The engine may open a session for
the same `run_id` more than once over the life of a run. A backend must not use
`run_id` alone as a unique lifecycle resource name: include a per-open
component in every lifecycle resource name, or adopt an existing resource, and
never delete a resource the session does not own. `run_conformance` passes the
fixed value `conformance`, so the checkpoint-thread-ID statement applies to
real pipeline runs. Sessions are never shared across runs or fanout entries:
repeated opens are sequential or separately named sessions, never one session
shared by two runs.

```python
class MyProvider:
    name = "aks"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request: BackendOpenRequest) -> BackendSession:
        return MySession(request)
```

The session implements the async lifecycle:

```python
class MySession:
    backend_name = "aks"

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace: ...
    async def provision(self, command: str, env: Mapping[str, str]) -> None: ...
    async def execute(self, request: ExecutionRequest) -> BackendResult: ...
    async def export(self, request: ExportRequest) -> ExportReport: ...
    async def cancel(self, reason: str) -> None: ...
    async def close(self) -> None: ...
    def logs(self) -> AsyncIterator[LogEvent]: ...
    status: str
```

`status` is informational (`prepared`, `provisioned`, `executing`, `exported`,
`closed`). A backend may skip a stage when it has no setup work; Fabriek never
gates scheduling on the status.

Fabriek calls `prepare` with the workspace before execution. If setup work
exists, it calls `provision`. Every execution carries an `ExecutionRequest`
and returns a `BackendResult` with exit code, output, duration, timeout flag,
workspace-write flag, and backend name.

Export is not per step. Fabriek calls `export` at run finalization, and it may
also call `export` before a host-side built-in action that reads the
workspace, such as `commit`, so that action sees the backend's current
workspace. Export may be called more than once per run and must be idempotent. `close` is called exactly once, after the final export.

> **Compatibility note for existing plugins.** Earlier plugin documentation
> described export as one-shot finalization. Treat export as a repeatable
> read/copy operation: do not consume one-shot resources, mutate run state, or
> delete remote state when export runs.

The export contract carries these obligations:

- A pipeline with a host-side workspace action requires `workspace_export`.
  A backend without it fails the run with `BackendCapabilityError` before the
  action runs, because the action would otherwise read a stale workspace.
- When `export` resolves successfully, the local destination must already be
  updated. The backend must not report success after a partial local mirror
  write: stage the local destination and swap it after a successful export,
  or fail before writing any local file.
- Export is idempotent, because a retried workspace action calls it again.
- A backend must not delete its only workspace copy when no export has
  completed successfully. This includes when the capability is absent, when
  `prepare` fails, and when export is never called. It must not delete that
  copy when export fails or when `close` runs after a failed export either.
  Preserve the copy until the workspace is kept elsewhere or the operator
  explicitly abandons it.
- `ExportReport(exported=False)` is not an error. It means export completed
  with no changes; there were no workspace changes to export. The action
  decides whether there is work to do.
- A failed export raises `BackendExecutionError`. Fabriek does not treat that
  as an empty report: the run fails before the host-side action, and the error
  is reported.

## Log stream

The log stream is mandatory. Fabriek checks that the opened session exposes
`logs` before prepare or execute; a session without it fails before execution
instead of producing a silent run. Events are ordered per session:

```python
LogEvent(sequence=1, message="started", level="info", step="dev")
```

`sequence` is strictly increasing for the session. `payload` may carry a
structured mapping.

## Capabilities

`BackendCapabilities` declares optional operations:

| Field | Meaning |
| --- | --- |
| `cancellation` | The session can stop an in-flight operation. |
| `workspace_import` | The provider can import an existing workspace. |
| `workspace_export` | The provider can export workspace changes or artifacts. A pipeline with a host-side workspace action requires it. |
| `remote_durable_status` | The provider exposes durable remote status. |

Streaming logs are mandatory and are not a capability flag. Fabriek checks a
capability before calling an optional operation. `close` is idempotent.

## Value types and error taxonomy

Public values are frozen dataclasses: `PluginConfig`, `BackendOpenRequest`,
`PrepareRequest`, `PreparedWorkspace`, `ExecutionRequest`, `BackendResult`,
`ExportRequest`, `ExportReport`, `LogEvent`, `BackendCapabilities`,
`PluginDescriptor`, `BackendSelection`, and `ConformanceResult`.

Errors derive from `BackendError` and carry a stable code:

| Error | Code |
| --- | --- |
| `BackendConfigurationError` | `backend-configuration` |
| `BackendAuthenticationError` | `backend-authentication` |
| `BackendVersionError` | `backend-version` |
| `BackendCapabilityError` | `backend-capability` |
| `BackendExecutionError` | `backend-execution` |
| `BackendTimeoutError` | `backend-timeout` |
| `BackendCancelledError` | `backend-cancelled` |
| `BackendCleanupError` | `backend-cleanup` |

Fabriek wraps a plugin exception in `BackendError`, marks the run failed, and
attempts cleanup through `cancel` and `close`. Cleanup must not delete the
backend's only workspace copy; preservation follows the export contract above.
No plugin failure is reported as a successful run. A cancelled run is never
reported as successful.

### Workspace policy metadata

`BackendOpenRequest.metadata["workspace_policy"]` is a JSON object encoded as a
string. Fabriek supplies it on every `open`; it is the only workspace contract
a plugin reads, and the plugin never parses `pipeline.yaml`.

The schema, format `1`:

| Field | Meaning |
| --- | --- |
| `format` | Policy format version, currently `1`. |
| `state_dir` | Absolute host run-state directory. It is exempt from the inside-workspace rule and is never an archive member or seeded into the remote workspace. |
| `exclude_paths` | Exclusions: literal component-prefix paths such as `.git`, `fnmatch` patterns from `sync_excludes` (for example `**/bin/**`), and gitignored paths from the workspace walk. A literal entry excludes its whole subtree; a wildcard entry is `fnmatch` on the full posix relative path. Do not treat every entry as an exact file. |
| `cache_paths` | Declared cache directories. Caches are never seeded into the remote workspace; they are bind-mounted or otherwise provided, not copied. |
| `write_paths` | The run-level union of declared read-write mount paths, in first-declaration order. The list may be empty: a pipeline that declares no writable path exports nothing. |
| `steps` | Every configured step mapped to `{"mounts": [{"path": ..., "mode": ...}]}`, with mode `rw` or `ro`. A step with no declaration has `{"mounts": []}`. |

Ignored-directory descendants are collapsed to their directory prefix, so a
large ignored tree is one entry. Gitignore resolution happens once at open: a
file created during the run that matches `.gitignore` is not in
`exclude_paths` and may be exported when it sits under `write_paths`. A plugin
must not run its own second ignore resolver.

`run_conformance` does not send a `workspace_policy` key: its default
workspace is empty. A non-empty workspace without a policy is a configuration
error, and conformance evidence uses the default empty workspace.

## Configuration and authentication

`PluginConfig` is an immutable string-keyed mapping built from the explicit
pipeline `backend_config:` block. Fabriek checks only that the value is a
mapping and passes it to `open`. It does not merge the ambient environment,
read a secret store, resolve cloud credentials, or pass its control-plane
token.

The plugin defines and validates its own keys and owns authentication. It may
read a kubeconfig path, use workload identity, use an API key, or read a
credential file. Missing or invalid credentials raise
`BackendAuthenticationError` before execution starts and are not retried as
transient failures.

Fabriek logs configuration key names and presence only, never values. A plugin
must redact its own credential errors.

## Cancellation and cleanup

`cancel(reason)` requests cancellation. Where the contract can enforce a bound,
cleanup has a bounded wait. `close()` is idempotent and releases resources. A
close failure is recorded without overwriting the original run failure.

## Conformance

`run_conformance(provider)` is the public compatibility seam. Call it from your
own tests:

```python
from fabriek.plugin import run_conformance

result = run_conformance(MyProvider())
assert result.passed, result.failures
```

It checks the provider name, version, capabilities, open, prepare, provision,
execute, a failing command that must not report success, export, cancel, the
mandatory log stream, missing-credential handling, and idempotent close. Every
operation is bounded. It needs no network access, cloud identity, or live
cluster. The missing-credential check is always recorded: a provider that
declares `requires_credentials = True` must expose a
`conformance_missing_credential` hook, while a provider that needs no
credentials passes and reports that it declares none.

Conformance is self-service compatibility help, not approval, certification, or
a support gate.

A credentialed provider exposes `conformance_missing_credential`, a
zero-argument callable that raises `BackendAuthenticationError` when
configured with no credentials, so the seam can check that failure path too.

## Packaging and selection

The public module ships inside the main `fabriek` distribution; there is no
separate plugin-api package to install. External plugins depend on `fabriek`
and declare their provider's `api_version`.

Select a backend with `--backend NAME`. The CLI value wins, then the pipeline
`backend:` value, then the built-in default. One selection applies to a whole
fanout invocation. An unknown name fails before any run is created and names
both the request and the registered backends.

Diagnostics:

```bash
fabriek backend list
fabriek backend inspect aks
fabriek backend list --json
fabriek backend inspect aks --json
```

## Trust boundary

Plugins run in the Fabriek process with the operator's privileges. The plugin
API does not sandbox a plugin, and Fabriek does not claim to. A plugin owns the
sandboxing, network policy, resource limits, authentication, and support for
the execution it provides. Only install plugins you trust.

## Building a remote backend

To run steps on a cluster or another machine, start from the
[bundled local plugin](https://github.com/lukedawilson/fabriek/tree/main/src/fabriek/plugins/local)
and replace its process calls. Your plugin is responsible for:

- creating an API client and authenticating, for example with Kubernetes
- pod or Job creation, and waiting for each command to finish
- streaming logs back as ordered `LogEvent` values
- workspace upload before the first command, and download in `export`
- enforcing the mounts and network rules, if you want them to apply
- cancellation, timeouts, and cleaning up after a failure
- remote durable status, if a run must survive losing its connection

Pass a command only the variables in `request.env`. Do not copy your own process
environment into it: that contains your LLM key.

**1. Package it** as a distribution that depends on `fabriek`.

**2. Test it** with the conformance check:

```python
from fabriek.plugin import PluginConfig, run_conformance

from my_backend.extension import MyProvider


def test_conformance():
    result = run_conformance(MyProvider(), PluginConfig({"namespace": "agents"}))
    assert result.passed, result.failures
```

This tests the interface. It does not prove that your cluster works, so add your
own tests for that.

**3. Install it** outside the workspace:

```bash
pipx inject fabriek my-backend
```

**4. Select it:**

```yaml
extensions:
  - my_backend.extension:MyExtension
backend: my-backend
backend_config:
  namespace: agents
```

```bash
fabriek backend inspect my-backend
fabriek fabriek/pipeline.yaml --plan plans/my-change.md --backend my-backend
```
