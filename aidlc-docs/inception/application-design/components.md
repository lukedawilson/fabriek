# Unit 15 Components - Kubernetes/AKS External Backend Plugin

**Status:** GENERATED - AWAITING APPROVAL (2026-12-07)

## Purpose and boundary

Unit 15 delivers `fabriek-kubernetes`, a private, client-owned Python
distribution in its own repository. The distribution implements the public
`fabriek.plugin` provider and session contract and executes Fabriek steps as
Kubernetes Jobs in an operator-supplied namespace. Fabriek stays on the
operator machine and remains the only orchestrator.

The component boundary is the public plugin contract. The plugin receives
`PluginConfig`, `BackendOpenRequest`, `PrepareRequest`, `ExecutionRequest`,
`ExportRequest`, and the documented metadata keys. It returns `PreparedWorkspace`,
`BackendResult`, `ExportReport`, and ordered `LogEvent` values. It does not
import `fabriek.core`, `fabriek.engine`, `fabriek.backends`, `fabriek.viz`, or
`fabriek.reporting`, and Fabriek core gains no Kubernetes import, client
dependency, manifest, or backend-specific command path.

Topology B is the only topology in this release. There is no submission API,
worker claim loop, cluster queue, remote run store, cluster viz, or cluster
fanout parent. The local run store, local fanout parent, and local viz remain
authoritative.

## Runtime components

| ID | Component | Responsibility | Home | Kind |
|---|---|---|---|---|
| C1 | `KubernetesExtension` | Public extension entry point. Declares the extension name, imports nothing from Fabriek internals, and registers one provider through `registry.add_backend`. | `fabriek_kubernetes/extension.py` | Entry point |
| C2 | `KubernetesBackendProvider` | Declares the provider name, public API version, capabilities, and supported Fabriek range. Validates opening configuration and creates one run-scoped session. | `fabriek_kubernetes/provider.py` | Public provider |
| C3 | `KubernetesBackendSession` | Owns the run-scoped lifecycle: `prepare`, `provision`, `execute`, `export`, `cancel`, `close`, and the mandatory log stream. Owns the run identity, PVC, active Job, transfer handle, and export state. | `fabriek_kubernetes/session.py` | Public session |
| C4 | `SettingsResolver` | Parses and validates the closed `backend_config` schema into an immutable `KubernetesSettings`. Rejects unknown keys, malformed names, unpinned images, and unsafe sizes. | `fabriek_kubernetes/settings.py` | Configuration |
| C5 | `CredentialResolver` | Validates a kubeconfig path or inline content plus context and hands a redacted credential value to the gateway factory. Owns authentication and never falls back to an inherited environment or a Fabriek token. | `fabriek_kubernetes/credentials.py` | Configuration |
| C6 | `WorkspacePolicy` | Decodes the core-supplied workspace policy: state dir, exclusion patterns, cache paths, writable export paths, and per-step mount modes. Rejects a missing policy for a non-empty workspace. The empty conformance workspace with `workspace == state_dir` decodes to an empty policy without treating `state_dir` as an exclusion. | `fabriek_kubernetes/workspace/policy.py` | Workspace contract |
| C7 | `ResourceIdentity` | Computes deterministic names, labels, and label selectors for the run, session, entry, role, step, and execution. Keeps every name inside Kubernetes length and character limits. | `fabriek_kubernetes/identity.py` | Identity |
| C8 | `ClusterGateway` | The only module that imports the `kubernetes` client. Exposes the narrow typed operations the plugin needs: namespace facts, PVCs, Jobs, pods, logs, exec streams, NetworkPolicies, Services, Deployments, ConfigMaps, Secrets, Leases, and list/delete by label. Lease and ConfigMap writes expose `resourceVersion` so callers can compare-and-swap. | `fabriek_kubernetes/cluster/gateway.py` | Infrastructure port |
| C9 | `WorkspaceArchive` | Plans and streams the filtered workspace archive. Applies the core-supplied exclusions, optionally selects a clean exact-commit archive, computes the size estimate, and validates archive paths. | `fabriek_kubernetes/workspace/archive.py` | Workspace |
| C10 | `RunVolume` | Owns the per-run ReadWriteOnce PVC: sizing, creation, expansion checks, dirty tracking, preservation decision, and deletion. | `fabriek_kubernetes/workspace/volume.py` | Workspace |
| C11 | `WorkspaceTransfer` | Creates a short-lived labelled transfer pod, seeds the PVC from the archive over an exec stream, and streams the PVC archive back for export. | `fabriek_kubernetes/workspace/transfer.py` | Workspace |
| C12 | `ExportMirror` | Applies an exported archive to the local workspace only inside the policy's writable paths and exclusions. Stages and validates before writing, never touches `.git`, and never deletes unrelated local files. | `fabriek_kubernetes/workspace/export.py` | Workspace |
| C13 | `StepJobRunner` | Renders and submits one Job per prepared execution, waits for a terminal state with a bounded wait, collects the pod result, and exposes the active Job for cancellation. Sets Job retries to zero. | `fabriek_kubernetes/execution/jobs.py` | Execution |
| C14 | `LogStreamer` | Streams pod logs live, assigns strictly increasing per-session sequence numbers, converts lines to `LogEvent`, retains the final log, mirrors readable lines to the existing console/viz capture, and fails loudly when the stream breaks. | `fabriek_kubernetes/execution/logs.py` | Execution and observability |
| C15 | `EgressProfileCatalog` | Parses the operator's named egress profiles, rejects raw CIDRs and unsafe targets, computes a stable profile digest, and resolves the one run profile from request egress facts. | `fabriek_kubernetes/egress/profiles.py` | Egress |
| C16 | `EgressProxyInstaller` | Ensures the one trusted proxy Deployment, Service, ConfigMap, and profile NetworkPolicy for a named profile. Proxy resources are profile-scoped and are never deleted by a run's `close`; prune uses live run references, held run Leases, and active Jobs, not a configured-profile snapshot. | `fabriek_kubernetes/egress/proxy.py` | Egress |
| C17 | `NetworkPolicyFactory` | Renders and applies the one per-run NetworkPolicy: deny by default, allow DNS, and allow only the selected profile's proxy path. Deletes the policy with the run. | `fabriek_kubernetes/egress/network_policy.py` | Egress |
| C18 | `ManifestRenderer` | Pure renderers for PVC, Job, transfer pod, Secret, NetworkPolicy, proxy Deployment, Service, and ConfigMap manifests, plus the restricted pod and container security contexts. No cluster calls. | `fabriek_kubernetes/manifests.py`, `fabriek_kubernetes/security.py` | Rendering |
| C19 | `OrphanReaper` | Reads and writes the plugin-local recovery ledger keyed by run ID, acquires the run Lease through `LeaseGuard`, adopts or reaps labelled resources from a prior interrupted attempt, and preserves the run resource set until export or abandonment. The ledger is recovery state, not a lock. | `fabriek_kubernetes/recovery.py` | Recovery |
| C20 | `CleanupCoordinator` | Builds and executes the close plan. When cleanup is allowed, deletes Jobs, pods, Secrets, transfer resources, the run NetworkPolicy, and then the PVC; when preservation is required, keeps the full run resource set; aggregates cleanup failures. | `fabriek_kubernetes/cleanup.py` | Lifecycle |
| C21 | `OperatorCli` | Plugin-owned local maintenance command: `doctor`, orphan listing, workspace export, explicit abandonment, and egress proxy pruning. It is not a cluster service and is not registered with Fabriek. | `fabriek_kubernetes/cli.py` | Operator tooling |
| C22 | `RunSupervisor` | Owns one run's command queue and lifecycle: serializes prepare, provision, execute, export, cancel, and close; holds the run Lease through the session; renews the Lease and run reference in the background. | `fabriek_kubernetes/concurrency/supervisor.py` | Concurrency |
| C23 | `ProfileSupervisor` | Owns the profile Lease and serializes ensure, reference publication, activation, and prune for one egress profile. | `fabriek_kubernetes/concurrency/supervisor.py` | Concurrency |
| C24 | `RunReferenceStore` | Publishes, renews, lists, and expires run-reference ConfigMaps. A run reference declares that a run is using a profile; it is not a lock. | `fabriek_kubernetes/concurrency/references.py` | Concurrency |
| C25 | `LeaseGuard` | Acquires, renews, and releases one Kubernetes Lease with a per-session holder token, resourceVersion compare-and-swap, expiry takeover, and fencing. | `fabriek_kubernetes/concurrency/lease.py` | Concurrency |
| C26 | `LocalWorkspaceGuard` | Same-machine POSIX advisory lock keyed by the local workspace path; prevents two local processes from mutating one checkout. It is not the cross-machine authority. | `fabriek_kubernetes/concurrency/local_guard.py` | Concurrency |

## Component details

### C1 KubernetesExtension

- Exposes the module path operators put in `extensions:` as
  `fabriek_kubernetes.extension:KubernetesExtension`.
- `name = "kubernetes"`.
- `register(registry)` calls `provider.check_version()` and then
  `registry.add_backend(provider, source="fabriek_kubernetes.extension:KubernetesExtension")`.
- Registration is explicit. The package does not declare Python entry points
  and does not import installed distributions automatically.
- The extension has no lifecycle state and no cluster access.

### C2 KubernetesBackendProvider

- `name = "kubernetes"`, `api_version = API_VERSION` (public major 1).
- Capabilities: `cancellation=True`, `workspace_import=True`,
  `workspace_export=True`, `remote_durable_status=False`.
- Declares `requires_credentials = True` and exposes
  `conformance_missing_credential` for the public conformance seam.
- `open` validates settings, resolves credentials, decodes the workspace policy,
  checks the installed Fabriek version, and returns a
  `KubernetesBackendSession`. It does not create cluster resources; that work
  belongs to `prepare`.
- A missing or incompatible Fabriek version raises `BackendVersionError` at
  registration and again at open, naming the plugin and both versions. A
  missing or invalid kubeconfig raises `BackendAuthenticationError` before
  execution.
- It accepts a `ClientFactory` injection point for fake-client and
  conformance tests. Production uses the real `ClusterGateway` factory.

### C3 KubernetesBackendSession

- One instance per run or fanout entry. Never shared.
- Owns the `ResourceIdentity`, `KubernetesSettings`, `ClusterGateway`,
  `WorkspacePolicy`, `RunVolume`, `WorkspaceTransfer`, `ExportMirror`,
  `StepJobRunner`, `LogStreamer`, `OrphanReaper`, `RecoveryLedger`, and
  `CleanupCoordinator`.
- `prepare` uses the decoded workspace policy, estimates the archive size,
  ensures the PVC, applies the per-run NetworkPolicy, ensures the selected
  egress proxy, seeds the PVC, and returns
  `PreparedWorkspace(root=<local workspace>)`.
- `provision` runs one labelled setup Job on the run PVC with the run egress
  profile and a bounded wait. It does not own step verdicts.
- `execute` maps the public request to one Job, starts the log pump, waits for a
  terminal state, and returns the execution facts. Nonzero exit and timeout are
  results, not exceptions. Cancellation raises `BackendCancelledError`.
- `export` exports the PVC archive and applies it through `ExportMirror`.
  It is idempotent, may run before `commit` and again at run end, and never
  consumes the PVC. Fabriek calls it after the pipeline and before `close` on
  normal, failed, and cancelled paths while the process survives.
- `cancel` deletes the active Job with a bounded foreground delete and leaves
  the workspace intact for export or abandonment.
- `close` delegates to `CleanupCoordinator`. It is idempotent and never deletes
  a PVC that may hold the only workspace copy without a successful export or
  explicit abandonment.
- `logs` returns the single ordered session stream. The generator does not end
  silently while the session is open; a broken stream raises.

### C4 SettingsResolver

- Reads only `PluginConfig`. It does not read the ambient environment, a secret
  store, or a Fabriek control-plane token.
- Required keys: `kubeconfig` or `kubeconfig_content` (exactly one), `namespace`,
  `storage_class`, `image`, and `transfer_image`.
- Optional keys: `context`, `workspace_size`, `workspace_mount_path`,
  `service_account`, `image_pull_secrets`, resource requests and limits,
  timeout values, `egress_profile`, `egress_profiles`, `proxy_image`,
  `proxy_port`, `workspace_retention`, `commit_archive`, and
  `labels`.
- Images must be digest-pinned (`repository@sha256:...`). A mutable tag is
  rejected because it defeats the pinned-image security requirement.
- Namespaces, storage class names, service accounts, and label values are
  validated against Kubernetes rules before any API call.
- Unknown keys fail loudly so a typo cannot silently select a weaker setting.

### C5 CredentialResolver

- Accepts either a kubeconfig path or inline kubeconfig content. Exactly one
  source is mandatory.
- Expands `~` only for a path form. Checks the file once for readability and
  builds a `ClusterCredentials` value for the optional context. The gateway
  factory, not this component, imports the Kubernetes client.
- Never merges `os.environ`, never reads `KUBECONFIG`, and never accepts a
  Fabriek token.
- Every error is redacted: no kubeconfig body, bearer token, client certificate,
  or key material appears in a message, log event, or exported file.
- Missing, unreadable, invalid, or unreachable credentials fail before
  execution with `BackendAuthenticationError` naming the configuration key and
  the reason, never the value.
- The resolved client configuration is an implementation detail of
  `ClusterGateway`; other components receive the gateway, not credentials.

### C6 WorkspacePolicy

- The plugin does not parse `pipeline.yaml` and does not keep a second filter
  list. Fabriek resolves the policy from the already-loaded pipeline config and
  supplies it in `BackendOpenRequest.metadata["workspace_policy"]` as a JSON
  object.
- Policy fields: `format`, `state_dir`, `exclude_paths`, `cache_paths`,
  `write_paths`, and `steps` (per-step mount paths and `rw`/`ro` modes).
- Archive member paths are workspace-relative and may not escape the
  workspace root. `state_dir` is an absolute host path, exempt from the
  inside-workspace rule and never an archive member. `exclude_paths` may
  carry `fnmatch` patterns from `sync_excludes` alongside literal paths.
- A missing or malformed policy fails with `BackendConfigurationError` when the
  workspace contains files to seed. An empty workspace, as used by the public
  conformance seam, resolves to an empty policy with no declared exclusions.
- The policy is stored in the recovery ledger so a later operator export or
  abandonment can apply the same rules without the original Fabriek process.

### C7 ResourceIdentity

- Stable run identity: the checkpoint thread ID from
  `BackendOpenRequest.run_id`, reused by `--resume`, so a resumed attempt finds
  the prior resources. The workspace path and pipeline path are not lock keys.
- A fresh session identifier per process. The run ID and session ID are carried
  on every resource and are the primary cleanup selector.
- Entry identity comes from the configured entry label or a short workspace
  hash. Fanout entries are independent processes with different worktrees and
  checkpoint thread IDs, so their run IDs and labels differ.
- Labels on every Job, pod, PVC, NetworkPolicy, proxy, Secret, transfer pod, and
  ConfigMap:
  `app.kubernetes.io/name`, `app.kubernetes.io/managed-by`,
  `fabriek.io/run`, `fabriek.io/session`,
  `fabriek.io/entry`, `fabriek.io/role`, and, where applicable,
  `fabriek.io/step` and `fabriek.io/execution`.
- Cleanup selectors always include run, session, and role. A selector
  that matches only a shared label is never used for deletion.
- Names are deterministic, lower-case, DNS-safe, and at most 63 characters.
  Long step or entry names are hashed and truncated.

### C8 ClusterGateway

- The only production module that imports `kubernetes`, `kubernetes.client`,
  `kubernetes.config`, `kubernetes.stream`, or `kubernetes.watch`.
- Exposes typed operations, not raw client objects. Callers never receive a
  Kubernetes API client, a `V1Job`, or an open watch.
- Every call accepts a bounded timeout and converts client exceptions into the
  public `BackendError` subclasses at the boundary.
- Reads pod logs through the log subresource and transfer archives through an
  exec stream. It does not proxy application traffic.
- Supports a fake implementation for unit and conformance tests. The fake is a
  test asset, not a production mode.
- Lease operations return `LeaseState` carrying holder, renewal deadline,
  duration, labels, and `resourceVersion`; ConfigMap reads return
  `ConfigMapState` carrying data, labels, and `resourceVersion`. `LeaseGuard`
  uses create, update, and delete with compare-and-swap; `RunReferenceStore`
  uses labeled list, get, and patch with compare-and-swap. A stale write is a
  typed conflict, not an overwrite.
- `list_leases(namespace, selector)` lists held Leases by label.
  `list_config_maps(namespace, selector)` lists run references and profile
  resources by label. Run-reference pruning deletes a ConfigMap only with the
  listed `resourceVersion`; a None value is only for non-reference cleanup.
  No raw client or watch is exposed.

### C9 WorkspaceArchive

- Builds the seed archive from the local workspace using the core-supplied
  policy. It never runs `git check-ignore`: `.git`, gitignored paths, declared
  caches, the state-dir prefix, and sync-excludes are already resolved by core
  H11/H12 and carried in `exclude_paths` or `cache_paths`.
- The optional exact-commit archive is used only when `commit_archive` is true,
  the worktree is clean, HEAD is a full commit, the remote is a public GitHub
  HTTPS remote, and the exact commit is reachable. Otherwise the local filtered
  archive is the source of truth. The choice is logged.
- Private, SSH, or unknown remotes always use the local filtered archive so the
  plugin never acquires a GitHub credential.
- Streams a deterministic tar archive. It does not create a full second copy of
  the workspace on disk.
- Computes the uncompressed byte estimate used for PVC sizing and rejects
  archive entries that are absolute, contain `..`, or resolve outside the
  workspace.

### C10 RunVolume

- Requests one `ReadWriteOnce` PVC per run with `volumeMode: Filesystem` and the
  operator-selected storage class.
- Plans the size from the archive estimate plus documented headroom, rounded up.
  An explicit `workspace_size` smaller than the estimate fails loudly with both
  values named.
- Checks the storage class for expansion support before attempting to grow an
  existing claim. A claim that cannot be expanded fails loudly rather than
  silently reverting to a smaller workspace.
- The Job wait tolerates pod scheduling and volume attach or detach delays up
  to the configured bound. A stuck attach fails loudly with the pod and claim
  named.
- Tracks whether a step Job has started. Before the first Job, the PVC is only
  a copy of the local workspace and may be deleted if `prepare` fails. After a
  Job starts, the PVC may hold unique changes and is preserved until a
  successful export or abandonment. A Job start resets the successful-export
  flag, so an export before `commit` cannot authorize deletion after later
  steps.
- Never deletes a PVC it did not create and label itself.

### C11 WorkspaceTransfer

- Creates one short-lived transfer pod per seed or export operation. The pod is
  labelled with run, session, entry, and `role=transfer`, uses the restricted
  security context, mounts the run PVC, and carries no service-account token.
- Seeds by streaming the tar archive to `tar -x` in the pod. Exports by running
  `tar -c` over the full workspace, filtered by the policy's exclusions, and
  streaming the archive back. The export mirror, not the transfer, narrows the
  applied paths to the declared writable set.
- Validates that the transfer image contains `tar` before the first transfer.
  A missing tool fails loudly with the image named.
- Deletes the transfer pod after each operation, including on failure, within
  the cleanup bound.
- A transfer failure leaves the PVC untouched. A half-extracted seed is deleted
  and never used.

### C12 ExportMirror

- Applies an exported archive to the local workspace only under the policy's
  `write_paths` and never under its exclusions.
- Extracts and validates the archive into a staging directory under the state
  dir first. It writes into the workspace only after the whole archive has been
  validated.
- Uses per-file temporary writes and atomic replacement. It never deletes an
  untracked local file outside the declared write policy and never touches
  `.git`.
- Idempotent: applying the same archive twice produces the same result and a
  truthful report. `ExportReport(exported=False)` means the export completed
  with no changes, not an error.
- A failure raises `BackendExecutionError` and leaves the run resource set
  preserved. A partial local write is never reported as success.
- The report lists the applied paths in a log event at debug level, never file
  contents.

### C13 StepJobRunner

- One Job per `execute` call. A command or action step produces one Job. An
  agent step drives the sandbox terminal, so it produces one Job per terminal
  invocation. Jobs mount only the workspace paths their step declares; a
  no-declaration Job mounts no PVC path. All Jobs for the run use the same PVC
  sequentially and carry the step label.
- Job spec: `backoffLimit: 0`, `restartPolicy: Never`, `completions: 1`,
  `parallelism: 1`, an `activeDeadlineSeconds` derived from the request timeout
  or the configured bound, and no TTL that could remove the Job before logs are
  collected.
- Step environment is written to a per-execution Secret, referenced with
  `envFrom`, and deleted with the Job. The command is passed as container args,
  never as a label or annotation.
- The runner waits for a terminal Job condition, reads the pod termination
  state, and returns exit code, stdout, stderr, duration, timeout, and
  `wrote_workspace`.
- A Job failure, a pod failure, and a deadline are returned as failed results or
  a timeout result. Only exit code 0 is success. Cancellation raises
  `BackendCancelledError`.
- It never retries. The shared engine decides whether to create a new attempt,
  which becomes a new Job with a new execution label.

### C14 LogStreamer

- One stream per session. Sequence numbers are strictly increasing and assigned
  in the order lines are observed.
- Starts the pod log pump before the Job wait begins, so startup output is not
  lost. Drains remaining lines before returning the result.
- Retains the final log for the session and exposes it through the same stream.
- Mirrors readable lines to the process console so the existing local graph and
  stage views receive progress. It does not import or start a second UI.
- A log read failure, a closed stream before the Job ends, or a non-`LogEvent`
  value fails the session loudly. It never produces a silent run.
- Redacts resolved credentials and step environment values before emitting.

### C15 EgressProfileCatalog

- Profiles are named operator configuration. The catalog is built from
  `backend_config.egress_profiles`.
- Each profile is a list of DNS names or public IP literals with optional ports.
  Raw CIDR blocks, wildcards, loopback, link-local, cluster-internal names, the
  cloud metadata address, NAT64, 6to4, and Teredo ranges are rejected.
- Pipeline input can select only a named profile. The plugin compares the
  request's egress facts with the selected profile and fails loudly when they
  do not match; it never turns a raw pipeline target list into firewall rules.
- The selected profile is run-wide because the release has one per-run
  NetworkPolicy. A step asking for a different egress set fails with
  `BackendConfigurationError` rather than silently widening or narrowing the
  run.
- The profile digest is stable and keys the proxy resources and ConfigMap.

### C16 EgressProxyInstaller

- One trusted proxy Deployment and Service per selected profile, keyed by the
  profile digest and labelled `role=egress-proxy` and `profile=<digest>`.
- The proxy runs non-root with dropped capabilities, a read-only root
  filesystem, a pinned image, and no service-account token. It logs connection
  metadata, never payload contents or credentials.
- The proxy enforces the profile target list. Run pods can reach only the proxy
  Service; they cannot reach the internet directly.
- Proxy resources are profile-scoped, not run-scoped. A run's `close` never
  deletes them because another run may share the profile.
- `OperatorCli egress prune` removes a proxy only when no live run reference
  names its profile and no run Lease is held. It checks live run
  references, held run Leases, and active Jobs, never a configured-profile
  snapshot. The installer updates a proxy in place only when no live
  reference uses the current generation; otherwise it rejects the generation
  change with a retryable error naming the profile.

### C17 NetworkPolicyFactory

- One NetworkPolicy per run, named from the run identity and labelled with run,
  session, entry, and `role=network-policy`.
- Selects all pods with the run and session labels. Policy types: `Ingress` and
  `Egress`.
- Ingress is deny-all. Egress allows DNS to the cluster DNS pods and, when the
  profile is not `deny`, traffic to the selected proxy pods and port. No other
  egress rule exists.
- The policy is created before the first Job and deleted after the last Job, by
  the cleanup coordinator. It is never shared across runs.
- The plugin documents that a NetworkPolicy-capable CNI is a hard prerequisite.
  A cluster without one does not satisfy the security boundary and is not a
  supported deployment.

### C18 ManifestRenderer

- Pure functions from typed inputs to Kubernetes manifests. No API calls, no
  clock reads, no environment reads, so the renderers are property-testable.
- Restricted pod security context: `runAsNonRoot`, fixed non-root uid/gid,
  `RuntimeDefault` seccomp, no privilege escalation, no privileged containers,
  dropped `ALL` capabilities, read-only root filesystem where the image allows
  it, and no host paths, host network, host PID, or host IPC.
- Pods set `automountServiceAccountToken: false` and use the configured
  namespace-scoped service account with no permissions.
- Only declared mounts are rendered. There is no implicit PVC root mount and
  no-declaration Job mounts no workspace path. Declared mounts use `subPath`
  with their declared `rw` or `ro` mode, so a step cannot write a declared
  read-only path through a broader root mount.
- Job and pod names, labels, and selectors come only from `ResourceIdentity`.

### C19 OrphanReaper

- Maintains a plugin-local ledger under
  `<state_dir>/fabriek-kubernetes/ledger/<run_id>.json`.
  The ledger records schema version, cluster identity, a settings hash, run and
  session ids, namespace, PVC name, resource names, workspace policy, export
  state, and abandonment state. It never records credentials or command text.
  A ledger from another cluster or a mismatched settings hash is refused for
  cleanup and export.
- The ledger is recovery state, not a lock. The run Lease is acquired through
  `LeaseGuard`, a `coordination.k8s.io/v1` Lease in the operator namespace; it
  prevents two concurrent processes from executing the same run ID. A holder
  that stops renewing is not cleared or deleted by the API; `LeaseGuard`
  detects expiry from `renewTime` plus `leaseDurationSeconds` and takes over
  with a `resourceVersion` compare-and-swap.
- On open, a prior ledger entry is adopted: an active Job for the same step is
  attached to instead of recreated, completed Jobs are collected, and a
  preserved PVC becomes visible to `export` and `abandon`.
- Without a ledger, the reaper lists only resources matching the full run and
  management labels, older than the orphan grace period, and never deletes a
  PVC that may hold unexported changes.
- Re-adoption never creates a second Job for the same work. Ambiguous state
  fails loudly and preserves resources rather than guessing.

### C20 CleanupCoordinator

- Close order when cleanup is allowed: stop log pumps, delete the active Job and
  pod, delete per-step Secrets, delete transfer pods, delete the run
  NetworkPolicy, then delete the PVC.
- When the workspace may hold unique changes and no successful export or
  explicit abandonment exists, close preserves the entire run resource set
  (PVC, Jobs, pods, Secrets, transfer resources, and the run NetworkPolicy).
  The session records the preservation in the ledger. A later export or
  abandonment performs the full cleanup.
- PVC deletion requires either a successful export after the last workspace
  change or an explicit abandonment recorded in the ledger. Before the first
  Job the PVC is only a copy of the local workspace and may be deleted.
- Proxy resources are excluded from the run cleanup plan because they are
  profile-scoped.
- Every deletion uses the full identity selector. A resource that does not
  carry the exact run and session labels is never deleted.
- Failures are aggregated into one `BackendCleanupError` naming each resource
  and reason. `close` is idempotent and a repeated call is a no-op.
- Preserving the run resource set is a successful preservation, not a cleanup
  failure. It is reported on the log stream and recorded in the ledger with the
  operator command that can export or abandon it.

### C21 OperatorCli

- Local command surface for operations the Fabriek CLI does not own:
  `doctor`, `orphans list`, `workspace export`, `workspace abandon`, and
  `egress prune`.
- `doctor` checks the kubeconfig, namespace, PSA labels, service account,
  storage class, NetworkPolicy CNI capability, image pull access, and the
  plugin/Fabriek version matrix. It reports each check with a pass/fail line.
- `workspace export` re-adopts a preserved PVC from the ledger, runs the
  normal export mirror, and after a successful export deletes the preserved run
  resources. `workspace abandon` records explicit abandonment and deletes them
  without an export.
- The CLI imports only the plugin package and the standard library. It does not
  import Fabriek internals and is not a cluster service.

## Release and verification assets

| ID | Asset | Responsibility |
|---|---|---|
| R1 | `FakeClusterHarness` | In-memory implementation of `ClusterGateway` used by unit and conformance tests. It models Jobs, pods, logs, exec streams, PVCs, NetworkPolicies, Secrets, Leases, run-reference ConfigMaps, partial lists, latency, 404/409/500, and delayed deletes. |
| R2 | `KindHarness` | Kind cluster with a NetworkPolicy-capable CNI, a storage class, a namespace with restricted PSA labels, RBAC, and locally loaded images. Covers the integration suite and the adapted `/qa-regression` local checks. |
| R3 | `AksSmokeHarness` | Real AKS run with a real LLM step, the operator's kubeconfig, a digest-pinned image, a selected egress profile, and a verified workspace export. |
| R4 | `FanoutEvidenceHarness` | Two-child fanout against private repositories. Each child opens its own session and PVC; one child failure does not stop the sibling; the local fanout page remains the view. |
| R5 | `DocumentationSet` | Installation, registration, `backend_config` reference, kubeconfig and cluster prerequisites, storage class and workspace size, egress profiles, cleanup and abandonment, troubleshooting, trust boundary, and the supported Fabriek/plugin API version matrix. |
| R6 | `PackageManifest` | `pyproject.toml`, pinned `kubernetes` client, lock file, wheel build, private index instructions, and the declared Fabriek dependency range. No entry points. |

## Boundary rules

1. `fabriek.plugin` is the only Fabriek import surface. No plugin module
   imports `fabriek.core`, `fabriek.engine`, `fabriek.backends`,
   `fabriek.viz`, or `fabriek.reporting`.
2. `ClusterGateway` is the only module that imports the Kubernetes client. No
   other component constructs a client, opens a watch, or reads pod logs.
3. `KubernetesBackendSession` owns the lifecycle. Child components do not open
   sessions, choose providers, or decide retries.
4. `StepJobRunner` returns execution facts. It does not decide whether a step
   passed, retried, routed, or counted as an attempt.
5. `KubernetesBackendProvider` and `KubernetesExtension` contain no cluster
   state and no resource lifecycle.
6. Workspace deletion is gated on `RunVolume.can_delete` and executed through
   `CleanupCoordinator` or the `OperatorCli` abandon path. No other component
   deletes a PVC, and no path deletes one without the gate.
7. Export is owned by `ExportMirror`. No other component writes the local
   workspace, and export never touches `.git`.
8. Egress is owned by `EgressProfileCatalog`, `EgressProxyInstaller`, and
   `NetworkPolicyFactory`. No other component renders egress rules, and no
   pipeline value becomes a raw CIDR.
9. `OrphanReaper` and `CleanupCoordinator` delete only resources matching the
   full run and session identity. A label-only selector is forbidden.
10. `OperatorCli` is a local tool, not a control-plane workload. It is never
    deployed to the cluster.
