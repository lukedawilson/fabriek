# Unit 15 Component Methods - Kubernetes/AKS External Backend Plugin

**Status:** GENERATED - AWAITING APPROVAL (2026-12-07)

## Reading note

This document names the public and internal seams needed by the design. It
contains type shapes and method signatures only. Bodies, algorithms, and
implementation choices belong to Functional Design and Code Generation. A
trailing `...` marks a signature, not an implementation.

## Public contract surface used by the plugin

The plugin implements the protocols in `fabriek.plugin`; it does not extend or
replace them.

```text
BackendProvider:
    name: str
    api_version: int
    capabilities: BackendCapabilities
    def open(request: BackendOpenRequest) -> BackendSession

BackendSession:
    backend_name: str
    status: str
    def logs() -> AsyncIterator[LogEvent]
    async def prepare(request: PrepareRequest) -> PreparedWorkspace
    async def provision(command: str, env: Mapping[str, str]) -> None
    async def execute(request: ExecutionRequest) -> BackendResult
    async def export(request: ExportRequest) -> ExportReport
    async def cancel(reason: str) -> None
    async def close() -> None
```

The session uses these public values unchanged:

- `BackendOpenRequest`: `run_id`, `workspace`, `state_dir`, `config`,
  `metadata`.
- `PrepareRequest`: `workspace`, `state_dir`.
- `PreparedWorkspace`: `root`.
- `ExecutionRequest`: `command`, `cwd`, `env`, `mounts`, `timeout`, `egress`,
  `companions`, `pipeline`, `step`, `allowlist`, `network`, `payload`.
- `BackendResult`: `exit_code`, `stdout`, `stderr`, `duration_seconds`,
  `timed_out`, `wrote_workspace`, `backend_name`.
- `ExportRequest`: `destination`.
- `ExportReport`: `exported`, `detail`.
- `LogEvent`: `sequence`, `message`, `timestamp`, `level`, `step`, `payload`.
- `BackendCapabilities`, `PluginConfig`, and the public error subclasses.

The plugin does not inspect `ExecutionRequest.payload`. It relies only on the
documented public fields.

## Registration and operator entry

```text
class KubernetesExtension:
    name: str = "kubernetes"
    def register(registry: PluginRegistry) -> None: ...


class OperatorCli:
    def main(argv: Sequence[str]) -> int: ...
    def doctor(args: Namespace) -> int: ...
    def list_orphans(args: Namespace) -> int: ...
    def export_workspace(args: Namespace) -> int: ...
    def abandon_workspace(args: Namespace) -> int: ...
    def prune_egress(args: Namespace) -> int: ...
```

`KubernetesExtension.register` calls `provider.check_version()` and then calls
`registry.add_backend` exactly once. `OperatorCli.main` dispatches the
plugin-owned maintenance commands. Neither entry point imports a Fabriek
internal module.

## Configuration types

```text
@dataclass(frozen=True)
class ResourceRequests:
    cpu_request: str
    cpu_limit: str
    memory_request: str
    memory_limit: str
    ephemeral_storage_request: str | None
    ephemeral_storage_limit: str | None


@dataclass(frozen=True)
class Timeouts:
    job_seconds: float
    provision_seconds: float
    transfer_seconds: float
    log_idle_seconds: float
    cleanup_seconds: float
    orphan_seconds: float


@dataclass(frozen=True)
class KubernetesSettings:
    kubeconfig_path: str | None
    kubeconfig_content: str | None
    context: str | None
    namespace: str
    service_account: str
    image: str
    transfer_image: str
    storage_class: str
    workspace_size: str | None
    workspace_mount_path: str
    image_pull_secrets: tuple[str, ...]
    resources: ResourceRequests
    timeouts: Timeouts
    egress_profile: str
    egress_profiles: Mapping[str, EgressProfile]
    proxy_image: str | None
    proxy_port: int
    workspace_retention: str
    commit_archive: bool
    labels: Mapping[str, str]


class SettingsResolver:
    def resolve(config: PluginConfig) -> KubernetesSettings: ...
    def validate_image(reference: str, *, key: str) -> str: ...
    def validate_namespace(name: str) -> str: ...
    def validate_storage_class(name: str) -> str: ...
    def validate_workspace_size(size: str) -> int: ...
```

`resolve` raises `BackendConfigurationError` for a missing required key, an
unknown key, a duplicate kubeconfig source, an unpinned image, an invalid
Kubernetes name, or a malformed size.

## Credential types

```text
@dataclass(frozen=True)
class ClusterCredentials:
    kubeconfig_path: str | None
    kubeconfig_content: str | None
    context: str | None
    namespace: str

    def __repr__(self) -> str: ...


class ClientFactory(Protocol):
    def create(credentials: ClusterCredentials) -> ClusterGateway: ...


class CredentialResolver:
    def __init__(client_factory: ClientFactory) -> None: ...
    def resolve(settings: KubernetesSettings) -> ClusterGateway: ...
    def require_credentials(settings: KubernetesSettings) -> None: ...
```

`ClusterCredentials.__repr__` returns a redacted representation. The
`ClientFactory` implementation is the only code that imports the Kubernetes
client; `CredentialResolver` works with the plain value. `resolve` raises
`BackendAuthenticationError` for a missing, unreadable, invalid, or unreachable
kubeconfig. `require_credentials` is the conformance hook used by
`KubernetesBackendProvider.conformance_missing_credential`.

## Workspace policy types

```text
@dataclass(frozen=True)
class MountDeclaration:
    path: str
    mode: str  # "rw" or "ro"


@dataclass(frozen=True)
class StepWorkspacePolicy:
    mounts: tuple[MountDeclaration, ...]


@dataclass(frozen=True)
class WorkspacePolicy:
    format: int
    state_dir: str
    exclude_paths: tuple[str, ...]
    cache_paths: tuple[str, ...]
    write_paths: tuple[str, ...]
    steps: Mapping[str, StepWorkspacePolicy]

    def mounts_for_step(step: str | None) -> tuple[MountDeclaration, ...]: ...
    def is_export_path(relative_path: str) -> bool: ...


class WorkspacePolicyDecoder:
    def decode(metadata: Mapping[str, str],
               workspace: str) -> WorkspacePolicy: ...
    def empty(state_dir: str) -> WorkspacePolicy: ...
```

`decode` reads `metadata["workspace_policy"]`. It raises
`BackendConfigurationError` when the key is absent and the workspace contains
files, when `format` is unsupported, when an archive member path escapes the
workspace, or when a mount mode is not `rw` or `ro`. The policy `state_dir`
is an absolute host path; a strict descendant is an exclusion prefix, an
outside path is not an archive member, and equality with the workspace is
rejected by the core builder and never appears in a valid policy.
`exclude_paths` may contain `fnmatch` patterns from `sync_excludes` alongside
literal paths. It returns `empty(state_dir)` only for an empty workspace,
which is the public conformance case. In that case
`workspace == state_dir == root`; `empty` must not treat `state_dir` as an
archive exclusion, and the plugin must not create its recovery ledger before
the emptiness check.

## Identity types

```text
@dataclass(frozen=True)
class ResourceIdentity:
    run: str
    session: str
    entry: str
    namespace: str

    @classmethod
    def create(request: BackendOpenRequest,
               settings: KubernetesSettings) -> ResourceIdentity: ...
    def name(role: str, *, step: str = "",
             execution: int = 0) -> str: ...
    def labels(role: str, *, step: str = "",
               execution: int = 0) -> Mapping[str, str]: ...
    def selector(*, role: str | None = None) -> str: ...
```

`name` returns a DNS-safe value of at most 63 characters. `selector` always
includes `app.kubernetes.io/managed-by`,
`fabriek.io/run`, and `fabriek.io/session`; `role` narrows it. A selector
without the run and session labels is never exposed for deletion.

## Cluster gateway

```text
@dataclass(frozen=True)
class NamespaceFacts:
    name: str
    labels: Mapping[str, str]
    psa_enforced: str | None


@dataclass(frozen=True)
class ContainerStatus:
    name: str
    exit_code: int | None
    reason: str | None
    message: str | None


@dataclass(frozen=True)
class JobState:
    name: str
    namespace: str
    active: bool
    succeeded: int
    failed: int
    start_time: str | None
    completion_time: str | None
    pod_name: str | None


@dataclass(frozen=True)
class PodState:
    name: str
    namespace: str
    phase: str
    container_statuses: tuple[ContainerStatus, ...]


@dataclass(frozen=True)
class ResourceState:
    kind: str
    name: str
    labels: Mapping[str, str]


@dataclass(frozen=True)
class LeaseState:
    name: str
    resource_version: str
    holder_identity: str
    renew_time: str
    lease_duration_seconds: int
    labels: Mapping[str, str]


@dataclass(frozen=True)
class ConfigMapState:
    name: str
    resource_version: str
    data: Mapping[str, str]
    labels: Mapping[str, str]


@dataclass(frozen=True)
class PermissionCheck:
    verb: str
    group: str
    resource: str
    name: str | None


@dataclass(frozen=True)
class PermissionResult:
    check: PermissionCheck
    allowed: bool
    reason: str


class ClusterGateway(Protocol):
    # namespace and discovery
    def server_version() -> str: ...
    def namespace_facts(namespace: str) -> NamespaceFacts: ...
    def check_permissions(checks: Sequence[PermissionCheck]) -> tuple[PermissionResult, ...]: ...

    # persistent volume claims
    def create_pvc(manifest: Mapping[str, object]) -> PvcState: ...
    def get_pvc(name: str, namespace: str) -> PvcState | None: ...
    def patch_pvc_size(name: str, namespace: str, size: str) -> PvcState: ...
    def delete_pvc(name: str, namespace: str) -> None: ...

    # jobs and pods
    def create_job(manifest: Mapping[str, object]) -> None: ...
    def get_job(name: str, namespace: str) -> JobState | None: ...
    def list_jobs(namespace: str, selector: str) -> tuple[JobState, ...]: ...
    def delete_job(name: str, namespace: str, *,
                   propagation: str = "Foreground") -> None: ...
    def create_pod(manifest: Mapping[str, object]) -> None: ...
    def get_pod(name: str, namespace: str) -> PodState | None: ...
    def list_pods(namespace: str, selector: str) -> tuple[PodState, ...]: ...
    def delete_pod(name: str, namespace: str) -> None: ...

    # logs and streams
    def read_pod_log(name: str, namespace: str, *,
                     container: str | None = None,
                     follow: bool = True,
                     tail_lines: int | None = None) -> Iterator[str]: ...
    def exec_stream(pod: str, namespace: str, *,
                    container: str,
                    command: Sequence[str],
                    stdin: BinaryIO | None = None,
                    stdout: BinaryIO | None = None,
                    timeout: float) -> int: ...

    # policy and support resources
    def apply_network_policy(manifest: Mapping[str, object]) -> None: ...
    def delete_network_policy(name: str, namespace: str) -> None: ...
    def apply_config_map(manifest: Mapping[str, object]) -> None: ...
    def delete_config_map(name: str, namespace: str,
                         resource_version: str | None = None) -> None: ...
    def apply_service(manifest: Mapping[str, object]) -> None: ...
    def apply_deployment(manifest: Mapping[str, object]) -> None: ...
    def create_secret(manifest: Mapping[str, object]) -> None: ...
    def delete_secret(name: str, namespace: str) -> None: ...

    # leases and run references
    def create_lease(manifest: Mapping[str, object]) -> LeaseState: ...
    def get_lease(name: str, namespace: str) -> LeaseState | None: ...
    def update_lease(name: str, namespace: str,
                     manifest: Mapping[str, object],
                     resource_version: str) -> LeaseState: ...
    def delete_lease(name: str, namespace: str,
                     resource_version: str) -> None: ...
    def list_leases(namespace: str, selector: str) -> tuple[LeaseState, ...]: ...
    def get_config_map(name: str, namespace: str) -> ConfigMapState | None: ...
    def patch_config_map(name: str, namespace: str,
                         patch: Mapping[str, object],
                         resource_version: str) -> ConfigMapState: ...
    def list_config_maps(namespace: str, selector: str) -> tuple[ConfigMapState, ...]: ...

    # recovery
    def list_by_role(namespace: str, selector: str,
                     role: str) -> tuple[ResourceState, ...]: ...
```

Gateway errors are translated at this boundary:

| Condition | Public error |
|---|---|
| Missing or invalid kubeconfig | `BackendAuthenticationError` |
| Namespace, storage class, or manifest rejected | `BackendConfigurationError` |
| Job, pod, log, or exec operation failed | `BackendExecutionError` |
| Bounded wait exceeded | `BackendTimeoutError` |
| Deletion failed | `BackendCleanupError` |
| In-flight operation cancelled | `BackendCancelledError` |

## Workspace archive

```text
@dataclass(frozen=True)
class ArchivePlan:
    source: str  # "local" or "commit"
    root: str
    entries: tuple[str, ...]
    total_bytes: int
    excludes: tuple[str, ...]


@dataclass(frozen=True)
class ArchiveStream:
    plan: ArchivePlan
    stream: BinaryIO
    content_length: int | None


class WorkspaceArchive:
    def plan_local(workspace: str, policy: WorkspacePolicy) -> ArchivePlan: ...
    def plan_commit(workspace: str,
                    policy: WorkspacePolicy) -> ArchivePlan | None: ...
    def estimate_bytes(plan: ArchivePlan) -> int: ...
    def open_seed_stream(plan: ArchivePlan) -> ArchiveStream: ...
    def validate_member(name: str, root: str) -> str: ...
```

`plan_commit` returns `None` when the tree is dirty, HEAD is not a full commit,
the remote is not a public GitHub HTTPS remote, or the exact commit is not
reachable. `validate_member` raises `BackendConfigurationError` for an absolute
path, a `..` component, or a path outside the workspace.

## Run volume

```text
@dataclass(frozen=True)
class PvcState:
    name: str
    namespace: str
    requested_size: str
    bound_size: str | None
    phase: str
    storage_class: str


class RunVolume:
    def __init__(gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity) -> None: ...
    def plan_size(estimated_bytes: int) -> str: ...
    def ensure(estimated_bytes: int) -> PvcState: ...
    def expand_if_needed(size: str) -> PvcState: ...
    def mark_workspace_changed() -> None: ...
    def workspace_may_be_unique() -> bool: ...
    def can_delete(*, workspace_unique: bool,
                   export_completed: bool,
                   abandoned: bool) -> bool: ...
    def record_export_completed() -> None: ...
    def delete() -> None: ...
```

`plan_size` applies the documented headroom and rounds up. `ensure` creates or
re-adopts the claim and raises `BackendConfigurationError` when the requested
size is smaller than the estimate or the storage class cannot expand an
existing claim. `mark_workspace_changed` resets the recorded export completion,
so an export before `commit` never authorizes deletion after a later step.

## Workspace transfer

```text
@dataclass(frozen=True)
class TransferReport:
    pod_name: str
    entries: int
    bytes: int
    duration_seconds: float


@dataclass(frozen=True)
class ExportArchive:
    stream: BinaryIO
    entries: tuple[str, ...]
    size_bytes: int


class WorkspaceTransfer:
    def __init__(gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity) -> None: ...
    def seed(plan: ArchivePlan,
             stream: ArchiveStream) -> TransferReport: ...
    def export(policy: WorkspacePolicy) -> ExportArchive: ...
    def cleanup() -> None: ...
```

`seed` creates the transfer pod, waits for readiness, streams the archive, and
deletes the pod in a `finally`-equivalent path. `export` archives the full
workspace filtered by the policy exclusions; `ExportMirror` narrows the applied
paths to `write_paths`. `cleanup` is idempotent.

## Export mirror

```text
@dataclass(frozen=True)
class ExportPlan:
    workspace: str
    write_paths: tuple[str, ...]
    exclude_paths: tuple[str, ...]
    staging_dir: str


class ExportMirror:
    def plan(workspace: str, policy: WorkspacePolicy) -> ExportPlan: ...
    def apply(archive: ExportArchive,
              plan: ExportPlan) -> ExportReport: ...
    def cleanup_staging(plan: ExportPlan) -> None: ...
```

`apply` raises `BackendExecutionError` on any validation, extraction, or write
failure. It returns `ExportReport(exported=False)` when no declared writable
path changed.

## Job execution

```text
@dataclass(frozen=True)
class JobSpec:
    step: str | None
    execution: int
    role: str  # "step" or "provision"
    command: str
    cwd: str  # path inside the workspace mount
    env: Mapping[str, str]
    mounts: tuple[MountDeclaration, ...]
    timeout_seconds: float | None
    egress_profile: EgressProfile


@dataclass(frozen=True)
class JobHandle:
    name: str
    namespace: str
    pod_name: str | None
    step: str | None


@dataclass(frozen=True)
class JobOutcome:
    exit_code: int | None
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool
    wrote_workspace: bool
    job_name: str
    pod_name: str | None


class StepJobRunner:
    def __init__(gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity,
                 volume: RunVolume,
                 logs: LogStreamer) -> None: ...
    def run(spec: JobSpec) -> JobOutcome: ...
    def active_job() -> JobHandle | None: ...
    def cancel_active(reason: str) -> None: ...
    def cleanup() -> None: ...
```

`run` never raises for a nonzero exit or a deadline; those become
`JobOutcome`. It raises `BackendExecutionError` for an API or log failure and
`BackendCancelledError` when cancellation wins. `cleanup` is called only when
the close plan allows deletion; it removes Job and Secret resources for this
session, never the PVC.

## Log stream

```text
class LogStreamer:
    def __init__(console: Callable[[str], None] | None = None) -> None: ...
    def emit(message: str, *, step: str | None = None,
             level: str = "info",
             payload: Mapping[str, JsonValue] | None = None) -> LogEvent: ...
    async def pump_job(handle: JobHandle) -> str: ...
    def stream() -> AsyncIterator[LogEvent]: ...
    def finish() -> None: ...
    def fail(error: BaseException) -> None: ...
    def retained() -> tuple[LogEvent, ...]: ...
    def redact(values: Iterable[str]) -> None: ...
```

`stream` is returned by `KubernetesBackendSession.logs`. It yields events until
`finish`, then returns. If `fail` was called, the next iteration raises the
recorded public error. `pump_job` is called before the Job wait and drains the
pod log before `run` returns. It returns the captured combined output for the
`BackendResult`; the same lines are emitted as events. Pod logs are a combined
stream, so the captured output is reported as stdout with an empty stderr.

## Egress types

```text
@dataclass(frozen=True)
class EgressTarget:
    host: str
    port: int | None


@dataclass(frozen=True)
class EgressProfile:
    name: str
    targets: tuple[EgressTarget, ...]
    digest: str
    proxy_image: str
    proxy_port: int


@dataclass(frozen=True)
class EgressProxyHandle:
    deployment: str
    service: str
    config_map: str
    namespace: str
    profile_digest: str


class EgressProfileCatalog:
    @classmethod
    def from_settings(settings: KubernetesSettings) -> EgressProfileCatalog: ...
    def get(name: str) -> EgressProfile: ...
    def resolve_for_request(request: ExecutionRequest,
                            default_name: str) -> EgressProfile: ...
    def names() -> tuple[str, ...]: ...


class EgressProxyInstaller:
    def __init__(gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 renderer: ManifestRenderer) -> None: ...
    def ensure(profile: EgressProfile) -> EgressProxyHandle: ...
    def health(profile: EgressProfile) -> bool: ...
    def prune() -> tuple[str, ...]: ...


class NetworkPolicyFactory:
    def __init__(gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity,
                 renderer: ManifestRenderer) -> None: ...
    def apply(profile: EgressProfile | None) -> str: ...
    def delete() -> None: ...
```

`resolve_for_request` compares the request's egress facts with the selected
profile. A mismatch raises `BackendConfigurationError`; it never returns a
widened profile. `prune` is called only by `OperatorCli`.

## Manifest rendering

```text
class ManifestRenderer:
    def pvc(identity: ResourceIdentity,
            settings: KubernetesSettings,
            size: str) -> Mapping[str, object]: ...
    def job(identity: ResourceIdentity,
            settings: KubernetesSettings,
            spec: JobSpec) -> Mapping[str, object]: ...
    def step_secret(identity: ResourceIdentity,
                    settings: KubernetesSettings,
                    execution: int,
                    env: Mapping[str, str]) -> Mapping[str, object]: ...
    def transfer_pod(identity: ResourceIdentity,
                     settings: KubernetesSettings) -> Mapping[str, object]: ...
    def network_policy(identity: ResourceIdentity,
                       settings: KubernetesSettings,
                       profile: EgressProfile | None) -> Mapping[str, object]: ...
    def proxy_deployment(profile: EgressProfile,
                         settings: KubernetesSettings) -> Mapping[str, object]: ...
    def proxy_service(profile: EgressProfile,
                      settings: KubernetesSettings) -> Mapping[str, object]: ...
    def proxy_config_map(profile: EgressProfile,
                         settings: KubernetesSettings) -> Mapping[str, object]: ...
    def pod_security_context(settings: KubernetesSettings) -> Mapping[str, object]: ...
    def container_security_context(settings: KubernetesSettings) -> Mapping[str, object]: ...
```

Every renderer is pure. The same inputs produce byte-identical manifests.

## Recovery and cleanup

```text
@dataclass
class LedgerEntry:
    schema_version: int
    cluster_id: str
    settings_hash: str
    run: str
    session: str
    entry: str
    namespace: str
    pvc_name: str
    workspace: str
    policy: WorkspacePolicy
    resources: dict[str, list[str]]
    export_completed: bool
    abandoned: bool
    created_at: str
    updated_at: str


class RecoveryLedger:
    def load(run_id: str) -> LedgerEntry | None: ...
    def save(entry: LedgerEntry) -> None: ...
    def clear(run_id: str) -> None: ...


@dataclass(frozen=True)
class OrphanReport:
    adopted: tuple[str, ...]
    reaped: tuple[str, ...]
    preserved: tuple[str, ...]
    failed: tuple[str, ...]


class OrphanReaper:
    def __init__(gateway: ClusterGateway,
                 identity: ResourceIdentity,
                 ledger: RecoveryLedger,
                 settings: KubernetesSettings) -> None: ...
    def recover() -> OrphanReport: ...
    def reap(*, abandon: bool) -> OrphanReport: ...


@dataclass(frozen=True)
class CleanupPlan:
    delete: tuple[str, ...]
    preserve: tuple[str, ...]
    reasons: Mapping[str, str]


@dataclass(frozen=True)
class CleanupReport:
    deleted: tuple[str, ...]
    preserved: tuple[str, ...]
    failures: Mapping[str, str]


class CleanupCoordinator:
    def __init__(gateway: ClusterGateway,
                 identity: ResourceIdentity,
                 volume: RunVolume,
                 settings: KubernetesSettings) -> None: ...
    def plan(*, export_completed: bool,
             abandoned: bool,
             workspace_unique: bool) -> CleanupPlan: ...
    def execute(plan: CleanupPlan) -> CleanupReport: ...
```

`RecoveryLedger` writes atomically under the state dir and never stores
credential values. When preservation is required, `CleanupCoordinator.plan`
keeps every run-labelled resource, not only the PVC. `execute` raises
`BackendCleanupError` after attempting every deletion in the plan.

## Provider and session

```text
class KubernetesBackendProvider:
    name: str = "kubernetes"
    api_version: int = API_VERSION
    capabilities: BackendCapabilities = BackendCapabilities(
        cancellation=True,
        workspace_import=True,
        workspace_export=True,
        remote_durable_status=False)
    requires_credentials: bool = True
    supported_fabriek: str

    def __init__(client_factory: ClientFactory | None = None) -> None: ...
    def open(request: BackendOpenRequest) -> BackendSession: ...
    def check_version() -> None: ...
    def conformance_missing_credential() -> None: ...


class KubernetesBackendSession:
    backend_name: str = "kubernetes"
    status: str

    def __init__(request: BackendOpenRequest,
                 settings: KubernetesSettings,
                 gateway: ClusterGateway,
                 identity: ResourceIdentity,
                 policy: WorkspacePolicy,
                 volume: RunVolume,
                 transfer: WorkspaceTransfer,
                 mirror: ExportMirror,
                 jobs: StepJobRunner,
                 logs: LogStreamer,
                 cleanup: CleanupCoordinator,
                 reaper: OrphanReaper,
                 ledger: RecoveryLedger) -> None: ...
    def logs() -> AsyncIterator[LogEvent]: ...
    async def prepare(request: PrepareRequest) -> PreparedWorkspace: ...
    async def provision(command: str, env: Mapping[str, str]) -> None: ...
    async def execute(request: ExecutionRequest) -> BackendResult: ...
    async def export(request: ExportRequest) -> ExportReport: ...
    async def cancel(reason: str) -> None: ...
    async def close() -> None: ...
```

Internal session helpers are private to the package:

```text
    def _ensure_prepared() -> None: ...
    def _workspace_cwd(request: ExecutionRequest) -> str: ...
    def _job_spec(request: ExecutionRequest, *,
                  role: str) -> JobSpec: ...
    def _record_export_completed() -> None: ...
    def _record_abandoned() -> None: ...
```

`prepare` is idempotent for the same session. `provision` and `execute` fail
with `BackendExecutionError` when called before a successful `prepare`.
`export` before `prepare` returns `ExportReport(exported=False)` because there
is no remote workspace to export. `close` is idempotent. `check_version` reads
the installed `fabriek` distribution metadata, raises `BackendVersionError` when
the installed version is outside `supported_fabriek`, and never imports a
Fabriek internal module.

## Lifecycle call sequence

```text
Fabriek                         Plugin session
  |                                  |
  |-- open(BackendOpenRequest) ----->|  provider validates settings and client
  |                                  |  provider resolves identity and policy
  |-- prepare(PrepareRequest) ------>|  run Lease, local workspace guard,
  |                                  |  PVC, network policy, proxy, seed,
  |                                  |  prepared workspace
  |-- provision(command, env) ------>|  one setup Job, bounded
  |-- execute(ExecutionRequest) ---->|  one Job, logs, terminal facts
  |   ... repeated per step ...      |
  |-- export(ExportRequest) -------->|  transfer pod, export mirror
  |   ... may repeat before commit . |
  |-- cancel(reason) --------------->|  delete active Job, preserve workspace
  |-- close() ---------------------->|  cleanup plan, run-resource gate, ledger
```

## Error mapping

| Situation | Raised or returned |
|---|---|
| Missing or unknown config key | `BackendConfigurationError` |
| Missing, invalid, or unreachable kubeconfig | `BackendAuthenticationError` |
| Namespace missing, PSA not restricted, storage class unsupported | `BackendConfigurationError` |
| Unsupported Fabriek version | `BackendVersionError` |
| Job command exits nonzero | `BackendResult(exit_code=<code>)` |
| Job deadline exceeded | `BackendResult(exit_code=None, timed_out=True)` |
| Job API or log failure | `BackendExecutionError` |
| Cancellation wins | `BackendCancelledError` |
| Export validation or write failure | `BackendExecutionError` |
| Cleanup deletion failure | `BackendCleanupError` |
| No workspace changes on export | `ExportReport(exported=False)` |
