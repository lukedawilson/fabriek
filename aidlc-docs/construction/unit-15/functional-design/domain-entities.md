# Unit-15 Domain Entities - Kubernetes/AKS External Backend Plugin

**Status**: APPROVED (2026-12-07T18:58:34Z). User: "approved".

**Scope**: Functional design for the private `fabriek-kubernetes` distribution
that implements the public `fabriek.plugin` provider and session contract. This
document defines the plugin domain, its aggregates, entities, value objects,
invariants, state transitions, and requirement traceability. It does not define
Kubernetes manifests, RBAC, or deployment mechanics.

## Domain Exposition

Unit 15's domain is a run-scoped remote execution handle. Fabriek owns the run,
pipeline traversal, stage routing, attempts, retries, verdicts, run state,
fanout grouping, and the view model. The plugin owns one Kubernetes execution
plane for one run or one fanout entry: credentials, a workspace claim, Jobs,
transfer pods, logs, egress resources, export state, recovery, and cleanup.

The domain is deliberately small because the plugin is an adapter, not a second
application. It has no pipeline graph, no stage model, no retry counter, no
verdict, no run history, and no UI. Those concepts remain in Fabriek and are
outside this boundary.

Three rules shape every entity:

1. The public `fabriek.plugin` values are consumed unchanged. The plugin adds
   only execution-mechanics values around them.
2. The session aggregate is not persisted. It exists for one run or one fanout
   entry and disappears when `close` completes. The only durable plugin state is
   the run-scoped PVC and the small recovery ledger under the state directory.
3. No failure, timeout, cancellation, missing capability, or cleanup problem is
   converted into success.

### What the domain owns

- Kubernetes authentication and the client boundary.
- One filtered workspace seed and one per-run ReadWriteOnce PVC.
- One Job per prepared execute, with zero Kubernetes Job retries.
- One ordered log stream per session and the retained final log.
- Export state, the staged local mirror, and the preservation decision.
- Egress profiles, the trusted proxy, and one per-run NetworkPolicy.
- Resource identity, labels, selectors, the recovery ledger, orphan
  re-adoption, and bounded cleanup.

### What the domain does not own

- Pipeline traversal, stage routing, retries, attempts, verdicts, and run state.
- Fanout grouping, entry outcome aggregation, and the local landing page.
- The local run store, checkpoint projection, history, graph, stage, and fanout
  view models.
- GitHub branches or pull requests as step-to-step workspace transport.
- A cluster control plane, submission API, worker claim loop, durable queue,
  remote run store, cluster viz, or cluster fanout parent.

## Domain Exposition Trace

The trace follows the public lifecycle from extension load to release evidence.
It names the domain values created or consumed at each step.

| Trace | Core trigger | Plugin domain activity | Domain values | Fact returned |
|---|---|---|---|---|
| T1 | Pipeline lists `fabriek_kubernetes.extension:KubernetesExtension` | Register one provider after checking declared versions | `DeclaredVersion`, `KubernetesBackendProvider` | Registration or loud version refusal |
| T2 | `provider.open(BackendOpenRequest)` | Validate settings, resolve credentials, decode the workspace policy, build identity | `PluginConfig`, `KubernetesSettings`, `ClusterCredentials`, `WorkspacePolicy`, `ResourceIdentity` | `KubernetesBackendSession` in the opened state |
| T3 | `prepare(PrepareRequest)` | Acquire the run Lease, attach to a matching active Job or seed a fresh filtered archive, ensure the PVC, apply the network policy, ensure the proxy | `ArchivePlan`, `RunVolume`, `TransferPod`, `EgressProfile`, `RunNetworkPolicy` | `PreparedWorkspace` whose root is the local workspace path |
| T4 | `provision(command, env)` | Run one labelled setup Job on the run PVC with a bounded wait | `JobSpec(role=provision)`, `JobOutcome` | `None` or a loud failure |
| T5 | `execute(ExecutionRequest)` | Attach to an adopted active Job or render and submit one Job, start the log pump, wait, collect the pod result | `StepJob`, `ExecutionSecret`, `JobOutcome`, `LogEvent` values | `BackendResult` execution facts |
| T6 | Marked host-side workspace action, currently `commit` | Export through the pre-host-action hook | `ExportPlan`, `ExportArchive`, `ExportReport` | `ExportReport` before the action reads the workspace |
| T7 | Run end, including failure and cancellation paths while the process survives | Export again, idempotently | `ExportPlan`, `ExportArchive`, `ExportReport`, `ExportOccasion(run_end)` | `ExportReport` |
| T8 | `cancel(reason)` | Delete the active Job and pod with a bounded foreground delete | `StepJob`, cancellation state | `None`; the in-flight execute raises `BackendCancelledError` |
| T9 | `close()` | Plan and execute cleanup, or preserve the run resource set | `PreservationDecision`, `CleanupPlan`, `CleanupReport`, `RecoveryLedgerEntry` | `None` or `BackendCleanupError`; preservation is not an error |
| T10 | A later attempt with the same run ID | Read the ledger, adopt or reap full-identity resources within bounds | `RecoveryLedgerEntry`, `OrphanReport` | Adopted, reaped, preserved, or failed resource names |
| T11 | Local fanout parent launches a child entry | Open one independent session per entry | `ResourceIdentity` with the entry label, `RunVolume`, `LogEvent` stream, `CleanupPlan` | Per-entry facts returned to the local fanout aggregate |
| T12 | Release verification | Run fake-client tests, kind integration, AKS smoke, fanout evidence, conformance, and property tests | `FakeClusterHarness`, `KindHarness`, `AksSmokeHarness`, `FanoutEvidenceHarness` | Structured evidence or a release blocker |

## Aggregates and Entities

### KubernetesBackendSession (aggregate root)

`KubernetesBackendSession` is the run-scoped aggregate and execution handle. It
is created by `KubernetesBackendProvider.open` and is never shared across runs
or fanout entries. It is not persisted: no database row, cluster custom
resource, or remote session store represents it after the process exits.

The aggregate owns the Kubernetes client boundary, namespace, one per-run
ReadWriteOnce PVC, the active Job, the log stream, export and abandonment state,
and the labelled cleanup set.

Fields:

| Field | Type | Meaning |
|---|---|---|
| `run_id` | string | Run identity from `BackendOpenRequest.run_id` (the checkpoint thread ID); reused on resume; carried on every resource |
| `session_id` | string | Fresh identifier created at open; carried on every resource |
| `entry_id` | string | Entry label; distinguishes fanout entries |
| `namespace` | string | Operator namespace from `KubernetesSettings` |
| `gateway` | `ClusterGateway` | The only Kubernetes client boundary; callers never receive raw clients |
| `settings` | `KubernetesSettings` | Immutable validated configuration |
| `identity` | `ResourceIdentity` | Deterministic names, labels, and selectors for resources this session creates |
| `adopted_identity` | `ResourceIdentity` or null | Prior attempt identity from the ledger, used only to attach to and clean up adopted resources |
| `policy` | `WorkspacePolicy` | Core-supplied workspace policy; never parsed from `pipeline.yaml` |
| `volume` | `RunVolume` | The one per-run PVC and its preservation state |
| `transfer` | `WorkspaceTransfer` | Short-lived seed and export transfer pods |
| `mirror` | `ExportMirror` | Staged, policy-scoped local application of an export |
| `jobs` | `StepJobRunner` | Active Job handle and execution facts |
| `logs` | `LogStreamer` | One ordered `LogEvent` stream per session |
| `cleanup` | `CleanupCoordinator` | Close plan and execution |
| `reaper` | `OrphanReaper` | Ledger-backed adoption and bounded reaping |
| `ledger` | `RecoveryLedger` | Plugin-local recovery record under the state dir |
| `export_state` | `ExportState` | Last export outcome and whether a Job has started since |
| `abandonment` | `AbandonmentRecord` | Explicit operator abandonment, when recorded |
| `status` | string | Informational public status; Fabriek never gates scheduling on it |

Invariants:

- Exactly one run and one session identity per instance.
- Exactly one PVC per instance; no second claim is created for the same run.
- At most one active Job at a time. `execute` calls are serialized by the
  session in the order Fabriek issues them.
- Exactly one log stream. It is exposed before prepare and never replaced.
- `export_state` can only move to a completed state after the local destination
  has been updated, or fail loudly and leave the previous successful export
  record unchanged.
- A Job start resets the successful-export flag. An export before `commit`
  never authorizes PVC deletion after a later step.
- Resource deletion is decided only by `RunVolume.can_delete` and executed only
  through `CleanupCoordinator` or the operator abandonment path.
- The session deletes only resources it created or explicitly adopted for
  cleanup. A session that refused a preserved PVC never deletes that PVC or its
  labelled resources.
- An adopted resource keeps the ledger's run and session labels. The session
  never relabels it and never selects it with its own fresh run and session
  identity.
- The session never stores a verdict, retry count, attempt number, route, or
  checkpoint. Those belong to Fabriek.
- The session is not persisted. The recovery ledger records resource names,
  policy, and export state, not run history.

### RunVolume

`RunVolume` is the entity that owns the one per-run PersistentVolumeClaim. It
answers one question: may this claim be deleted without losing the only copy of
changes made by remote steps?

Fields:

| Field | Type | Meaning |
|---|---|---|
| `pvc_name` | string | Deterministic name from `ResourceIdentity` |
| `namespace` | string | Operator namespace |
| `storage_class` | string | Operator-selected class |
| `access_mode` | string | Always `ReadWriteOnce` |
| `volume_mode` | string | Always `Filesystem` |
| `requested_size` | string | Planned or explicit size |
| `bound_size` | string or null | Observed size after binding |
| `phase` | `VolumeState` | `absent`, `created`, `seeded`, `active`, `exported`, `preserved`, `abandoned`, `deleted` |
| `job_started` | boolean | True once any step Job has started |
| `workspace_may_be_unique` | boolean | True once a Job start may have changed the claim |
| `export_completed` | boolean | True only after a successful export following the last Job start |
| `abandoned` | boolean | True only after explicit operator abandonment |

Invariants:

- One claim per run or fanout entry, `ReadWriteOnce`, `volumeMode: Filesystem`.
- The claim is seeded only from the core-supplied filtered policy.
- Before the first Job start, the claim is only a copy of the local workspace
  and may be deleted after a failed prepare or a close with no changes.
- After the first Job start, the claim may hold unique changes and is preserved
  until a successful export after the last change or explicit abandonment.
- A preserved claim is never re-seeded or used for new execution. It is exported
  or explicitly abandoned before any new work starts on the run ID.
- An adopted claim carries the ledger's `job_started`, `export_completed`, and
  `abandoned` values. It is never treated as a fresh local copy.
- An explicit `workspace_size` smaller than the filtered estimate fails loudly
  and names both values.
- Growing a claim requires a storage class that supports expansion. A class
  that cannot expand fails loudly rather than silently shrinking scope.
- Only a claim created and labelled by this session can be deleted by this
  session.

### StepJob

`StepJob` is the execution entity. One `StepJob` is created per prepared
`execute` call. An agent step drives the sandbox terminal, so one agent step
produces one Job per terminal invocation. Each Job mounts only the workspace
paths its step declares; a no-declaration Job mounts no claim path. All Jobs
for the run use the same claim sequentially and carry the step label. A `provision` call creates one setup
Job with `role=provision`, which is not a step attempt and has no verdict.

Fields:

| Field | Type | Meaning |
|---|---|---|
| `job_name` | string | Deterministic Job name |
| `pod_name` | string or null | Pod selected by the Job, once known |
| `role` | string | `step` or `provision` |
| `step` | string or null | Step identity for logs and labels |
| `execution` | integer | Per-session execution index used in the label |
| `command` | string | Container args, never a label or annotation |
| `env_secret` | string or null | Per-execution Secret name |
| `backoff_limit` | integer | Always `0` |
| `terminal_state` | `JobState` | `pending`, `running`, `succeeded`, `failed`, `timed_out`, `cancelled` |
| `outcome` | `JobOutcome` or null | Exit code, output, duration, timeout flag, workspace-write fact |

Invariants:

- One Job per prepared execute; no Job spans two executions or owns traversal.
- An adopted active Job for the same step and work is attached to, never
  duplicated. A requested step that does not match the adopted Job fails loudly
  and preserves the adopted resources.
- `backoffLimit: 0`, `restartPolicy: Never`, `completions: 1`,
  `parallelism: 1`.
- `activeDeadlineSeconds` comes from the request timeout or the configured Job
  bound; it is never unbounded.
- The per-execution Secret is referenced with `envFrom` and deleted with the
  Job. Command text is never written to a label or annotation.
- Only exit code 0 is success. A nonzero exit, pod failure, eviction, or
  deadline is an explicit failure result.
- A cancelled Job is never reported as success.
- The Job never retries itself. A retry is a new step attempt created by the
  shared engine, which becomes a new Job with a new execution label.
- The Job mounts only the workspace paths declared by the step and renders
  declared read-only paths as read-only `subPath` mounts. A step with no
  declaration mounts no workspace path, so it cannot write through an implicit
  root mount.

### TransferPod

A short-lived pod that seeds the claim from an archive or streams the claim
back for export. It is an entity only for the duration of one transfer.

Fields: `pod_name`, `role` (always `transfer`), `operation` (`seed` or
`export`), `status`, `entries`, `bytes`, `duration_seconds`.

Invariants:

- One transfer pod per seed or export operation.
- It carries run, session, entry, and `role=transfer` labels.
- It uses the restricted security context and carries no service-account token.
- It mounts the run PVC and no host path.
- It is deleted after the operation, including on failure, within the cleanup
  bound. A half-extracted seed is deleted and never used.

### ExecutionSecret

A per-execution Secret holding the step environment.

Fields: `secret_name`, `execution`, `keys`, `created_at`, `deleted_at`.

Invariants:

- It is created only from `ExecutionRequest.env`.
- It is referenced with `envFrom`, never copied into the Job manifest.
- It is deleted with its Job.
- It is never listed, read, or exported by another component.
- Its values never appear in logs, error messages, or exported files.

### RunNetworkPolicy

The one per-run egress and ingress boundary.

Fields: `policy_name`, `namespace`, `profile_digest`, `pod_selector`,
`created_at`, `deleted_at`.

Invariants:

- One policy per run or fanout entry.
- Ingress is deny-all. Egress denies by default, allows DNS to the cluster DNS
  pods, and allows only the selected egress proxy and port.
- It is created before the first Job and deleted by the cleanup coordinator
  after the last Job, unless the run resource set is preserved.
- It is never shared across runs.
- It never renders a raw CIDR, wildcard, loopback, link-local, cluster-internal
  name, cloud metadata address, NAT64, 6to4, or Teredo target.

### EgressProxy (profile-scoped)

The trusted egress proxy for one named operator profile. It is outside the
session aggregate because it is shared by every run that selects the same
profile.

Fields: `deployment_name`, `service_name`, `config_map_name`, `namespace`,
`profile_digest`, `profile_name`, `proxy_image`, `proxy_port`.

Invariants:

- One Deployment, Service, and ConfigMap per profile digest.
- The proxy runs non-root with dropped capabilities, a read-only root
  filesystem, a pinned image, and no service-account token.
- It logs connection metadata, never payload contents or credentials.
- A run's `close` never deletes proxy resources because another run may share
  the profile.
- The operator CLI prunes a proxy only when no live run reference names its
  profile and no run Lease is held. It checks live run references,
  held run Leases, and active Jobs, never a configured-profile snapshot.

### RecoveryLedgerEntry

The plugin-local record that lets a later attempt adopt, export, abandon, or
reap resources from an interrupted run.

Fields:

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | integer | Ledger schema version |
| `cluster_id` | string | Cluster identity that owns the resources |
| `settings_hash` | string | Hash of the settings used to create the resources |
| `run` | string | Run id |
| `session` | string | Session id |
| `entry` | string | Entry id |
| `namespace` | string | Operator namespace |
| `pvc_name` | string | Run claim |
| `workspace` | string | Local workspace path |
| `policy` | `WorkspacePolicy` | Policy needed for a later export without the original process |
| `resources` | mapping | Names grouped by role |
| `export_completed` | boolean | Whether a successful export followed the last change |
| `abandoned` | boolean | Whether the operator explicitly abandoned the workspace |
| `created_at`, `updated_at` | string | Timestamps |

Invariants:

- It records no credential, token, kubeconfig body, command text, or step
  environment value.
- It is written atomically under
  `<state_dir>/fabriek-kubernetes/ledger/<run_id>.json`.
- The ledger is recovery state, not a lock. The run Lease is acquired through
  `LeaseGuard` and prevents two concurrent processes from executing the same
  run ID. It is a `coordination.k8s.io/v1` Lease in the operator namespace.
  A holder that stops renewing is not cleared or deleted by the API;
  `LeaseGuard` detects expiry from `renewTime` plus `leaseDurationSeconds` and
  takes over with a `resourceVersion` compare-and-swap.
- The local workspace guard is a same-machine guard keyed by the local
  workspace path. It prevents two local processes from mutating one checkout;
  it is not the cross-machine run authority.
- The ledger is not a run store: it contains no attempts, verdicts, retry
  counts, or pipeline state.

## Value Objects

### Public contract values consumed unchanged

The plugin consumes these immutable values from `fabriek.plugin` and does not
extend, re-declare, or replace them.

| Value | Plugin use | Rule |
|---|---|---|
| `BackendOpenRequest` | Run identity, workspace, state dir, explicit config, metadata | `metadata["workspace_policy"]` is the only core handoff |
| `PluginConfig` | Operator `backend_config` mapping | The plugin validates every key; Fabriek merges nothing into it |
| `PrepareRequest` | Workspace and state dir for preparation | The plugin returns `PreparedWorkspace` with the local workspace as its root |
| `ExecutionRequest` | Command, cwd, env, mounts, timeout, egress, step | The plugin uses documented fields only and never inspects `payload` |
| `BackendResult` | Exit code, output, duration, timeout, workspace-write, backend name | Facts only; no verdict or route |
| `ExportRequest` | Export destination hint | The plugin exports into the local workspace policy, not an arbitrary destination |
| `ExportReport` | Export outcome | `exported=False` means completed with no changes, not an error |
| `LogEvent` | Ordered execution event | Sequence is monotonic per session; logs are mandatory |
| `BackendCapabilities` | Advertised optional operations | Cancellation, workspace import, workspace export, no remote durable status |
| `BackendError` subclasses | Public error taxonomy | Every failure maps to one stable code |

### KubernetesBackendProvider

The public factory value exposed through the extension registration. The
extension entry point is
`fabriek_kubernetes.extension:KubernetesExtension`; it registers exactly one
provider through `registry.add_backend`.

Fields: `name` (`kubernetes`), `api_version` (public major `1`),
`capabilities` (`cancellation=True`, `workspace_import=True`,
`workspace_export=True`, `remote_durable_status=False`),
`requires_credentials=True`, and `supported_fabriek`.

Invariants:

- It owns no cluster state and no resource lifecycle. `open` returns a session.
- It checks the declared Fabriek range and the public API major at registration
  and again at open.
- It exposes `conformance_missing_credential` for the public conformance seam.
- One provider serves the whole fanout invocation; each entry still opens its
  own session.

### BackendOpenRequest

A public immutable value object. Fabriek supplies:

- `run_id`: the run or fanout entry identity.
- `workspace`: the local prepared workspace path.
- `state_dir`: the local state directory used for the plugin ledger.
- `config`: the immutable `PluginConfig`.
- `metadata`: a string mapping. Core supplies `metadata["workspace_policy"]` as
  a JSON object encoded in a string value, resolved from
  `PipelineConfig.caches`, `sync_excludes`, gitignored paths, and VCS metadata.

The plugin consumes the policy; it never parses `pipeline.yaml`, reads pipeline
configuration, or infers exclusions from the ambient environment.

### PluginConfig

An immutable string-keyed mapping supplied from the pipeline `backend_config`
block. It carries at least:

- `kubeconfig` or `kubeconfig_content`, exactly one.
- `context`, optional.
- `namespace`.
- `storage_class`.
- `workspace_size`, optional.
- `egress_profile`.

It also carries the required `image` and `transfer_image` values and the
documented optional keys for workspace mount path, service account, image pull
secrets, resource requests and limits, timeouts, egress profiles, proxy image and
port, workspace retention, commit archive, and labels.

Invariants:

- Immutable for the life of the session.
- Exactly one kubeconfig source. Supplying both is a loud configuration error.
- Unknown keys fail loudly so a typo cannot silently weaken a setting.
- Every value is validated before any cluster call.
- The plugin owns authentication and credential lifetime. Fabriek supplies no
  environment, secret store, or control-plane token.

### KubernetesSettings

The validated immutable configuration derived from `PluginConfig`. Fields
include `kubeconfig_path`, `kubeconfig_content`, `context`, `namespace`,
`service_account`, `image`, `transfer_image`, `storage_class`, `workspace_size`,
`workspace_mount_path`, `image_pull_secrets`, `resources`, `timeouts`,
`egress_profile`, `egress_profiles`, `proxy_image`, `proxy_port`,
`workspace_retention`, `commit_archive`, and `labels`.

Invariants:

- Images are digest-pinned. A mutable tag is rejected.
- Namespace, storage class, service account, and label values follow Kubernetes
  naming rules.
- `workspace_size` parses to a positive byte quantity.
- No field falls back to an inherited environment or a Fabriek token.

### WorkspacePolicy

The backend-neutral workspace contract decoded from
`BackendOpenRequest.metadata["workspace_policy"]`.

Core produces this policy from the loaded pipeline and the shared gitignore
helper H12. The plugin only decodes it; it never parses `pipeline.yaml` or runs
a second ignore resolver.

Fields:

- `format`: supported policy format, currently `1`.
- `state_dir`: the local run state directory. A strict descendant is excluded
  from the seed; an outside path is not an archive member; equality with the
  workspace is rejected by core and never appears in a valid policy.
- `exclude_paths`: `.git`, a strict-descendant state-dir prefix, resolved
  sync-excludes, gitignored paths, and other exclusions.
- `cache_paths`: declared caches from `PipelineConfig.caches`.
- `write_paths`: the only local paths an export may apply.
- `steps`: per-step mount declarations with `path` and `mode` (`rw` or `ro`).

Example:

```json
{
  "format": 1,
  "state_dir": "/home/operator/.fabriek/state",
  "exclude_paths": [".git", "dist"],
  "cache_paths": ["node_modules"],
  "write_paths": ["."],
  "steps": {
    "dev": {"mounts": [{"path": ".", "mode": "rw"}]},
    "review": {"mounts": [{"path": ".", "mode": "ro"}]}
  }
}
```

Invariants:

- `format` must be supported. An unknown format fails loudly.
- Every archive member path is workspace-relative; the absolute host
  `state_dir` is exempt from the inside-workspace rule and is never an archive
  member.
- An archive member that is absolute, contains `..`, or resolves outside the
  workspace is rejected.
- Mount modes are exactly `rw` or `ro`.
- A step with no declaration mounts no workspace path and exports nothing.
  Declared read-write subpaths are mounted read-write; declared read-only
  subpaths remain read-only and are rendered as read-only `subPath` mounts.
  There is no implicit PVC root mount.
- A missing or malformed policy for a non-empty workspace is a loud
  `BackendConfigurationError`. Only the empty conformance workspace may resolve
  to an empty policy.
- The policy is stored in the recovery ledger so a later operator export or
  abandonment can apply the same rules without the original Fabriek process.

### ResourceIdentity

The deterministic naming and labelling value.

Fields: `run`, `session`, `entry`, `namespace`.

Labels on every Job, pod, PVC, NetworkPolicy, proxy, Secret, transfer pod, and
ConfigMap:

- `app.kubernetes.io/name`
- `app.kubernetes.io/managed-by`
- `fabriek.io/run`
- `fabriek.io/session`
- `fabriek.io/entry`
- `fabriek.io/role`
- `fabriek.io/step` where applicable
- `fabriek.io/execution` where applicable

Invariants:

- Names are lower-case, DNS-safe, deterministic, and at most 63 characters.
- A cleanup or reaper selector always includes run, session, and role. A
  selector that matches only a shared label is never used for deletion.
- Two fanout entries have different run IDs and entry labels because they use
  different checkpoint thread IDs. Fanout may reuse a worktree; the run ID is
  the identity.
- The labels carry run id, session id, entry id, and role on every resource.
- A prior identity can be reconstructed from the recovery ledger for adoption.
  Adopted resources keep the recorded labels unchanged.

### ArchivePlan and ArchiveStream

`ArchivePlan` describes the seed source and contents:

- `source`: `local` or `commit`.
- `root`: the local workspace or commit extraction root.
- `entries`: archive members after filtering.
- `total_bytes`: uncompressed estimate.
- `excludes`: the applied exclusion paths.

`ArchiveStream` carries the plan, a binary stream, and an optional content
length.

Invariants:

- The local plan always excludes `.git`, gitignored paths, declared caches, the
  state dir, and `exclude_paths` from the policy.
- The commit plan is eligible only when `commit_archive` is enabled, the
  worktree is clean, HEAD is a full commit, the remote is a public GitHub HTTPS
  remote, and the exact commit is reachable.
- Private, SSH, and unknown remotes always use the local plan.
- The archive is streamed. The plugin does not create a full second copy of the
  workspace on disk.
- Only validated members enter the stream.

### JobSpec, JobHandle, and JobOutcome

`JobSpec` is the immutable input for one Job: step, execution index, role,
command, workspace cwd, env, mounts, timeout, and egress profile.

`JobHandle` identifies the created Job: name, namespace, pod name, and step.

`JobOutcome` carries execution facts: exit code, stdout, stderr, duration,
timeout flag, workspace-write flag, Job name, and pod name.

Invariants:

- `JobOutcome` never carries a verdict, retry decision, or attempt number.
- A timeout has `exit_code=None` and `timed_out=True`.
- The workspace-write flag reports whether the Job started with at least one
  read-write mount, not whether the command succeeded. A failed Job may still
  have written. A no-declaration Job has no read-write mount and reports
  `wrote_workspace=False`.
- A pod log stream is a combined stream, so captured output is reported as
  stdout with empty stderr.
- The outcome is immutable once returned.

### ExportPlan, ExportArchive, and ExportReport

`ExportPlan` carries the local workspace, the declared `write_paths`, the
exclusion paths, and the staging directory.

`ExportArchive` carries the PVC archive stream, its entries, and its size.

`ExportReport` is the public value with `exported` and `detail`.

`ExportOccasion` records why export ran: `pre_host_action` for a marked
host-side workspace action, currently `commit`, or `run_end` for finalization.
The enum value is used in lifecycle events and does not change the public
contract.

Invariants:

- The archive is the full run workspace filtered by the policy exclusions.
- The mirror narrows the applied paths to `write_paths`.
- The archive is validated into the staging directory before any workspace
  write.
- Per-file temporary writes and atomic replacement are used.
- `.git` is never written.
- An untracked local file outside the declared write policy is never deleted.
- `exported=False` means the export completed with no changes, not an error.
- A failed export raises `BackendExecutionError` and never reports success
  after a partial local write.

### EgressProfile and EgressTarget

`EgressTarget` is one host and optional port.

`EgressProfile` is a named operator profile with its targets, stable digest,
proxy image, and proxy port.

Invariants:

- Targets are DNS names or public IP literals with optional ports.
- Raw CIDR blocks, wildcards, loopback, link-local, cluster-internal names, the
  cloud metadata address, NAT64, 6to4, and Teredo ranges are rejected.
- Pipeline input may select a profile name only. It never becomes a raw target
  list or firewall rule.
- The selected profile is run-wide. A step whose egress facts do not match the
  selected profile fails loudly instead of widening or narrowing the run.
- The digest is stable and keys the proxy resources and ConfigMap.

### LogEvent

The public ordered event value: `sequence`, `message`, `timestamp`, `level`,
`step`, and optional `payload`.

Invariants:

- `sequence` is strictly increasing per session, in observation order.
- The stream is mandatory and never ends silently while the session is open.
- The final log is retained for the run.
- Credential values, tokens, kubeconfig content, and step environment values are
  redacted before emission.
- Readable lines are mirrored to the existing console capture so the shared
  graph and stage views receive progress without a second UI.

### Timeouts

A frozen value covering the Job, provision, transfer, log idle, cleanup, and
orphan bounds.

Invariants:

- Every remote operation that can block has a bound.
- A bound expiry raises or returns an explicit timeout value; it never hangs the
  local operator.
- Bounds come from `backend_config`, not from an ambient environment.

### SecurityContext

The frozen pod and container security values applied to provision Jobs, step
Jobs, and transfer pods.

Fields: `run_as_non_root`, `run_as_user`, `run_as_group`, `seccomp_profile`,
`allow_privilege_escalation`, `privileged`, `capabilities_drop`,
`read_only_root_filesystem`, `host_network`, `host_pid`, `host_ipc`,
`host_paths`, and `automount_service_account_token`.

Invariants:

- `run_as_non_root` is true and the user and group are fixed non-root values.
- `seccomp_profile` is `RuntimeDefault`.
- `allow_privilege_escalation` is false and `privileged` is false.
- `capabilities_drop` contains `ALL`.
- The root filesystem is read-only where the image allows it.
- `host_network`, `host_pid`, `host_ipc`, and every host path are false or
  empty.
- `automount_service_account_token` is false.

### PreservationDecision

The value that answers whether the run resource set may be deleted.

Inputs: `workspace_unique`, `export_completed`, `abandoned`, and
`job_started`.

Outputs: `delete_allowed` and `reason`.

Invariants:

- `delete_allowed` is true when no Job has started, when a successful export
  followed the last Job start, or when explicit abandonment is recorded.
- Otherwise the entire run resource set is preserved.
- Preservation is a successful safety outcome, not a cleanup failure.

`AbandonmentRecord` carries `recorded_at`, `reason`, and the operator command
that recorded it. It is stored in the ledger and is the only alternative to a
successful export for authorizing PVC deletion.

### CleanupPlan and CleanupReport

`CleanupPlan` names the resources to delete, the resources to preserve, and the
reason for each decision.

`CleanupReport` records the deleted resources, the preserved resources, and any
failure keyed by resource name.

Invariants:

- A delete entry is present only when `PreservationDecision.delete_allowed` is
  true.
- If the session adopted a prior resource set, the plan may contain resources
  from both the ledger identity and the current identity. Each deletion resolves
  to a full run, session, and role selector for its set; the two are never
  mixed into a label-only selector.
- A preserve entry covers the entire run resource set, not only the PVC.
- Proxy resources are never part of a run cleanup plan.
- Failures are aggregated. The report never converts a failure into success.

### OrphanReport

`OrphanReport` records four groups: `adopted`, `reaped`, `preserved`, and
`failed` resource names.

Invariants:

- Adoption attaches to an existing Job and never creates a second Job for the
  same work.
- A preserved resource is reported as a safety outcome, not a failure.
- A failed or ambiguous resource is preserved and reported loudly.
- The report contains no credential, command text, or environment value.

### DeclaredVersion

The plugin's declared compatibility values:

- `api_version`: public plugin API major, currently `1`.
- `supported_fabriek`: the supported Fabriek distribution range.
- `plugin_version`: the independently versioned plugin release.

Invariants:

- Fabriek accepts the same major and every supported minor on that major.
- A mismatch is refused at load time and again at open, with a diagnostic
  naming the plugin and both versions.
- The plugin refuses to run when the installed Fabriek does not supply the
  workspace policy handoff it requires; it does not silently copy caches or
  state into the PVC.

### ClusterCredentials

The redacted credential value handed to the gateway factory.

Fields: `kubeconfig_path`, `kubeconfig_content`, `context`, `namespace`.

Invariants:

- Exactly one source is present.
- `repr` is redacted and never includes file content, a token, a certificate,
  or a key.
- No fallback to `KUBECONFIG`, `os.environ`, a worker environment, or a Fabriek
  control-plane token.
- The gateway receives the resolved client configuration; every other component
  receives the gateway, not credentials.

## State Transitions

### Session lifecycle

Internal states drive behaviour. The public `status` string is informational and
uses `prepared`, `provisioned`, `executing`, `exported`, and `closed`. Fabriek
never gates scheduling on it.

| From | To | Trigger | Guard |
|---|---|---|---|
| opened | prepared | `prepare` succeeds | Config, credentials, version, workspace policy, PVC, network policy, proxy, and seed all valid |
| opened | failed | Open or prepare error | Loud `BackendError`; no execution |
| prepared | provisioned | `provision` succeeds | Setup Job terminal and successful |
| prepared | failed | Provision error | Loud `BackendError`; no step execution |
| prepared | executing | `execute` starts | Session prepared |
| provisioned | executing | `execute` starts | Session prepared |
| executing | prepared | `execute` returns a result | Ready for the next step |
| prepared, provisioned | exported | `export` succeeds | Local destination updated |
| prepared, provisioned | cancelled | `cancel` requests cancellation | No active Job |
| executing | cancelled | `cancel` requests cancellation | Active Job deleted or already terminal |
| executing | failed | API, log, or execution error | Loud `BackendError` |
| exported | executing | A later step starts | Export flag resets |
| prepared, provisioned, executing, exported, cancelled, failed | closing | `close` starts | Session not already closed |
| opened | closing | `close` before prepare | No cluster resources to remove |
| closing | closed | Cleanup or preservation completes | Idempotent outcome |

```mermaid
stateDiagram-v2
    [*] --> OPENED
    OPENED --> PREPARED: prepare succeeds
    OPENED --> FAILED: open or prepare error
    PREPARED --> PROVISIONED: provision succeeds
    PREPARED --> FAILED: provision error
    PREPARED --> EXECUTING: execute starts
    PROVISIONED --> EXECUTING: execute starts
    EXECUTING --> PREPARED: execute returns
    PREPARED --> EXPORTED: export succeeds
    PROVISIONED --> EXPORTED: export succeeds
    PREPARED --> CANCELLED: cancel without active Job
    PROVISIONED --> CANCELLED: cancel without active Job
    EXECUTING --> CANCELLED: cancel wins
    EXECUTING --> FAILED: api, log, or execution error
    EXPORTED --> EXECUTING: next step starts
    PREPARED --> CLOSING: close
    PROVISIONED --> CLOSING: close
    OPENED --> CLOSING: close before prepare
    EXECUTING --> CLOSING: close
    EXPORTED --> CLOSING: close
    CANCELLED --> CLOSING: close
    FAILED --> CLOSING: close
    CLOSING --> CLOSED: cleanup or preservation recorded
    CLOSED --> [*]
```

Text alternative: the session starts opened after version, configuration,
credential, policy, and identity validation. A successful prepare moves it to
prepared. Provision moves it to provisioned. Each execute moves it to executing
and returns to prepared when the result is delivered. A successful export moves
it to exported; a later execute returns it to executing and resets the export
flag. Cancellation or a loud error moves it to cancelled or failed. Close always
runs, from any non-closed state, and ends in closed after cleanup or a recorded
preservation.

### RunVolume lifecycle

| From | To | Trigger | Guard |
|---|---|---|---|
| absent | created | `ensure` | Size and storage class accepted |
| created | seeded | Seed transfer succeeds | Archive valid and fully extracted |
| created | deleted | Seed or prepare fails | No Job has started; claim is only a local copy |
| seeded | active | First Job starts | Job created and pod scheduled or pending |
| active | exported | Export succeeds | Full archive validated and local mirror applied |
| exported | active | A later Job starts | Export flag resets |
| active | preserved | `close` without a successful export | No abandonment recorded |
| active | abandoned | Operator records abandonment | Explicit operator action |
| exported | deleted | `close` | Successful export after the last change |
| seeded | deleted | `close` | No Job started; claim is only a local copy |
| preserved | exported | Operator `workspace export` succeeds | Re-adopted policy and resource set; no new execution before export |
| preserved | abandoned | Operator records abandonment | Explicit operator action; no new execution before abandonment |
| exported, abandoned | deleted | Cleanup | Full identity selector matches |

```mermaid
stateDiagram-v2
    [*] --> ABSENT
    ABSENT --> CREATED: ensure claim
    CREATED --> SEEDED: seed succeeds
    CREATED --> DELETED: seed or prepare fails before first Job
    SEEDED --> ACTIVE: first Job starts
    ACTIVE --> EXPORTED: export succeeds
    EXPORTED --> ACTIVE: later Job starts
    ACTIVE --> PRESERVED: close without successful export
    ACTIVE --> ABANDONED: operator abandonment
    EXPORTED --> DELETED: close
    SEEDED --> DELETED: close before first Job
    PRESERVED --> EXPORTED: operator export
    PRESERVED --> ABANDONED: operator abandonment
    EXPORTED --> DELETED: cleanup
    ABANDONED --> DELETED: cleanup
    DELETED --> [*]
```

Text alternative: the claim starts absent, is created and seeded, and becomes
active when the first Job starts. A successful export marks it exported and
deletable, but a later Job returns it to active and resets that permission.
Close without a successful export after the last change moves it to preserved.
An active claim may also be explicitly abandoned. A preserved claim can only
leave that state through an operator export or an explicit abandonment, after
which cleanup may delete it.

### StepJob lifecycle

| From | To | Trigger |
|---|---|---|
| pending | running | Pod scheduled and container started |
| pending, running | succeeded | Exit code 0 |
| pending, running | failed | Nonzero exit or pod failure |
| pending, running | timed_out | `activeDeadlineSeconds` exceeded |
| pending, running | cancelled | `cancel` wins |
| succeeded, failed, timed_out, cancelled | terminal | Outcome recorded and returned |

`StepJob` never returns to pending or running. A retry is a new Job with a new
execution label, created by the shared engine as a new attempt.

### Export state

| From | To | Trigger | Meaning |
|---|---|---|---|
| not_exported | exporting | `export` starts | Transfer pod created |
| exporting | exported_changed | Mirror applied changes | Local destination updated |
| exporting | exported_unchanged | No declared path changed | `ExportReport(exported=False)` |
| exporting | export_failed | Transfer, validation, or write failure | Loud `BackendExecutionError` |
| exported_changed, exported_unchanged | not_exported | A Job starts | Later changes invalidate the export |
| export_failed | exporting | A retry calls `export` | Idempotent retry |

### Preservation decision

| Job started | Export completed after last change | Abandoned | Delete allowed | Ledger |
|---|---|---|---|---|
| No | No | No | Yes | Clear, because the claim is only a copy |
| Yes | Yes | No | Yes | Clear after cleanup |
| Yes | No | Yes | Yes | Abandonment recorded |
| Yes | No | No | No | Preservation recorded |
| Yes | Export failed | No | No | Preservation recorded |
| Yes | Export never called | No | No | Preservation recorded |

The same decision applies to every run-labelled resource, not only the PVC.

## ERD

The session is not persisted. This ERD is a conceptual ownership model, not a
database schema.

```mermaid
erDiagram
    RUN ||--|| KUBERNETES_BACKEND_SESSION : opens
    KUBERNETES_BACKEND_SESSION ||--|| RESOURCE_IDENTITY : uses
    KUBERNETES_BACKEND_SESSION ||--|| WORKSPACE_POLICY : consumes
    KUBERNETES_BACKEND_SESSION ||--|| RUN_VOLUME : owns
    KUBERNETES_BACKEND_SESSION ||--o{ STEP_JOB : submits
    KUBERNETES_BACKEND_SESSION ||--|| LOG_STREAM : emits
    KUBERNETES_BACKEND_SESSION ||--|| RECOVERY_LEDGER_ENTRY : records
    KUBERNETES_BACKEND_SESSION ||--|| CLEANUP_PLAN : plans
    KUBERNETES_BACKEND_SESSION ||--|| RUN_NETWORK_POLICY : applies
    KUBERNETES_BACKEND_SESSION ||--|| EXPORT_PLAN : runs
    RUN_VOLUME ||--o{ TRANSFER_POD : mounts
    STEP_JOB }o--|| RUN_VOLUME : mounts
    STEP_JOB ||--|| EXECUTION_SECRET : references
    STEP_JOB ||--|| JOB_OUTCOME : returns
    EXPORT_PLAN ||--|| EXPORT_REPORT : produces
    EGRESS_PROFILE ||--|| EGRESS_PROXY : ensures
    RUN_NETWORK_POLICY }o--|| EGRESS_PROFILE : allows
    FANOUT_INVOCATION ||--o{ RUN : launches

    KUBERNETES_BACKEND_SESSION {
        string run_id
        string session_id
        string entry_id
        string namespace
        string status
    }
    RUN_VOLUME {
        string pvc_name
        string storage_class
        string phase
        boolean export_completed
        boolean abandoned
    }
    STEP_JOB {
        string job_name
        string role
        string step
        int execution
        string terminal_state
    }
    RECOVERY_LEDGER_ENTRY {
        string run
        string session
        string pvc_name
        boolean export_completed
        boolean abandoned
    }
```

## Invariants

- **INV-01** A session is bound to exactly one run or fanout entry and is never
  reused.
- **INV-02** A session owns exactly one PVC and at most one active Job.
- **INV-03** Every resource carries run, session, entry, and role labels.
  Step and execution labels are added where applicable.
- **INV-04** No deletion selector omits run or session.
- **INV-05** Only a successful export after the last workspace change, or an
  explicit abandonment, permits PVC deletion.
- **INV-06** A Job start resets the successful-export flag.
- **INV-07** The first Job start is the boundary between a disposable copy and
  a possibly unique workspace.
- **INV-08** Job retries are zero. Attempts and retries belong to Fabriek.
- **INV-09** No failed, timed-out, or cancelled Job is reported as success.
- **INV-10** Logs are ordered, live, retained, and mandatory.
- **INV-11** No credential, token, kubeconfig content, or step environment
  value appears in a log, error, command output, or exported file.
- **INV-12** The seed and the export are filtered by the core-supplied policy.
  `.git` is never seeded, exported, or written.
- **INV-13** Export is idempotent, never consumes the PVC, and never reports
  success after a partial local write.
- **INV-14** `ExportReport(exported=False)` is a completed no-change export, not
  an error.
- **INV-15** A failed or absent export preserves the only remote copy.
- **INV-16** Preservation is a successful safety outcome, not a cleanup failure.
- **INV-17** Cleanup and reaping are bounded and never delete resources from
  another run or entry.
- **INV-18** Re-adoption never creates a second Job for the same work.
- **INV-19** One backend serves the whole fanout; one independent session serves
  each entry.
- **INV-20** A fanout entry failure does not stop siblings unless the operator
  cancels.
- **INV-21** The local run store, local fanout parent, and local view model
  remain authoritative.
- **INV-22** Egress is operator-profile-only and deny-by-default. Pipeline input
  never becomes a raw CIDR or target list.
- **INV-23** Execution pods are non-root, cannot escalate privileges, drop all
  capabilities, and use no host path, host network, host PID, or host IPC.
- **INV-24** The plugin refuses an incompatible Fabriek or plugin API version at
  load and at open.

## Persistence and Lifetime

| State | Store | Lifetime | Authoritative for |
|---|---|---|---|
| Run, attempts, verdicts, checkpoints | Local Fabriek run store | Across resumes | Run history and routing |
| Fanout entries and outcome | Shared local fanout aggregate | One invocation | Entry state and landing page |
| Workspace under execution | Per-run ReadWriteOnce PVC | Until export or abandonment | Files changed by remote steps |
| Resource recovery index | Plugin JSON ledger under the state dir | Until cleanup completes | Re-adoption, export, abandonment |
| Session log | Process memory plus run output | One session | Operator diagnosis |
| Egress proxy resources | Kubernetes namespace | Profile lifetime | Shared egress path |

The plugin never writes the Fabriek run store, the checkpoint database, or the
fanout aggregate. The ledger is not a second run store.

## Release and Evidence Values

These values are not runtime domain entities, but they are part of the
functional design's release boundary and are named here for traceability.

- `PackageManifest`: independent package, pinned Kubernetes client, lock file,
  wheel build, private index instructions, and declared Fabriek range. No entry
  points.
- `DocumentationSet`: installation, registration, `backend_config` reference,
  kubeconfig and cluster prerequisites, storage class and workspace size, egress
  profiles, cleanup and abandonment, troubleshooting, trust boundary, and
  supported version matrix.
- `FakeClusterHarness`: in-memory `ClusterGateway` for unit and conformance
  tests.
- `KindHarness`: kind cluster with a NetworkPolicy-capable CNI, storage class,
  restricted PSA namespace, RBAC, and locally loaded images.
- `AksSmokeHarness`: real AKS run with a real LLM step, operator kubeconfig,
  digest-pinned image, selected egress profile, and verified export.
- `FanoutEvidenceHarness`: two-child private-repository fanout with independent
  sessions and a local landing page.
- `TOPOLOGY_B`: local operator, local fanout parent, local viz, local run store
  authoritative, single operator. This is the only supported topology.

## Requirements Traceability

Every FR-15.x and NFR-15.x identifier appears at least once. The table covers
all 61 identifiers: FR-15.1 through FR-15.45 and NFR-15.1 through NFR-15.16.

| Requirement | Domain evidence |
|---|---|
| FR-15.1 | Plugin-owned aggregate and separate distribution boundary; no core entity |
| FR-15.2 | Public contract values consumed unchanged; no internal Fabriek type in the model |
| FR-15.3 | `ClusterGateway` is the only client boundary; manifests and security values are plugin-owned |
| FR-15.4 | `KubernetesExtension` and `KubernetesBackendProvider` entry values; registration through `add_backend` |
| FR-15.5 | `DeclaredVersion`; provider `api_version` and `supported_fabriek` |
| FR-15.6 | `KubernetesBackendSession` operations and state transitions |
| FR-15.7 | Session runs in the local operator process; `ClusterGateway` is the remote edge |
| FR-15.8 | No control-plane entity; `EgressProxy` is a profile-scoped data-plane resource only |
| FR-15.9 | Session invariants: facts only; no verdict, retry, or routing fields |
| FR-15.10 | Session is not persisted; `RUN` and `FANOUT_INVOCATION` remain core-owned |
| FR-15.11 | `StepJob`: one Job per prepared execute |
| FR-15.12 | `RunVolume` and `PreservationDecision`: prepare and close gates |
| FR-15.13 | `StepJob.backoff_limit` is always zero; no attempt counter in the session |
| FR-15.14 | `StepJob` terminal states and `JobOutcome` mapping; failure is never success |
| FR-15.15 | `RunVolume.access_mode` is ReadWriteOnce; one claim per session |
| FR-15.16 | `WorkspacePolicy`, `ArchivePlan.excludes`, and `TransferPod` |
| FR-15.17 | `ArchivePlan.source` values `local` and `commit` |
| FR-15.18 | `RunVolume.requested_size`, the archive size estimate, and `storage_class` |
| FR-15.19 | No cache-volume or object-storage entity in this release |
| FR-15.20 | `ExportPlan`, `ExportReport`, and the staged local mirror value |
| FR-15.21 | The PVC is the only step-to-step transport value; no branch or PR entity |
| FR-15.22 | `ExportOccasion` values `pre_host_action` and `run_end`; `ExportState` |
| FR-15.23 | `PluginConfig` and `KubernetesSettings` credential fields |
| FR-15.24 | `ClusterCredentials` invariant: no environment fallback; loud auth error |
| FR-15.25 | Session owns authentication; no Fabriek credential entity exists |
| FR-15.26 | `LogEvent` and error invariants forbid credential values |
| FR-15.27 | `EgressProfile`, `EgressProxy`, and `RunNetworkPolicy` |
| FR-15.28 | `EgressProfile` rejects raw CIDRs, wildcards, and pipeline target lists |
| FR-15.29 | The plugin domain is defined from this contract; no PoC type is imported |
| FR-15.30 | One session per run; `StepJob.cancelled` state and `cancel` operation |
| FR-15.31 | `ResourceIdentity` and its label set on every resource |
| FR-15.32 | `PreservationDecision`, `RecoveryLedgerEntry`, and `OrphanReport` |
| FR-15.33 | `ResourceIdentity.selector` requires run, session, and role; `OrphanReaper` adopts or reaps |
| FR-15.34 | One `KUBERNETES_BACKEND_SESSION` per fanout entry, each with its own `RunVolume` |
| FR-15.35 | One provider serves the whole `FANOUT_INVOCATION` |
| FR-15.36 | No shared mutable value between two session instances |
| FR-15.37 | `LogEvent.sequence` and the ordered log stream invariants |
| FR-15.38 | The log stream is mandatory on every session |
| FR-15.39 | `LogEvent` redaction invariant |
| FR-15.40 | Release values: `PackageManifest`, `DocumentationSet`, and the version matrix |
| FR-15.41 | Evidence values: `FakeClusterHarness`, `KindHarness`, `AksSmokeHarness`, `FanoutEvidenceHarness` |
| FR-15.42 | `KindHarness` is the local Kubernetes evidence environment |
| FR-15.43 | `TOPOLOGY_B` is the only topology value |
| FR-15.44 | Out-of-scope values are absent from the domain rather than modelled |
| FR-15.45 | Docker remains outside the plugin domain and unchanged |
| NFR-15.1 | `DeclaredVersion`, public API major, and supported minor policy |
| NFR-15.2 | `ClusterGateway` dependency boundary and `PackageManifest` |
| NFR-15.3 | `ClusterCredentials` and redaction invariants |
| NFR-15.4 | `ResourceIdentity`; no cluster-scoped entity and no arbitrary Secret entity |
| NFR-15.5 | `SecurityContext` with non-root, no escalation, and dropped capabilities |
| NFR-15.6 | `RunNetworkPolicy` denies by default; `EgressProfile` is the only allowed path |
| NFR-15.7 | `WorkspacePolicy.write_paths` and `ExportPlan`; `.git` is never exportable |
| NFR-15.8 | `RunVolume` access mode, size plan, and attach/detach wait values |
| NFR-15.9 | `JobOutcome`, `ExportReport`, `PreservationDecision`, and error taxonomy |
| NFR-15.10 | `Timeouts` value and bounded wait invariants |
| NFR-15.11 | `LogEvent` values and the retained stream feed the shared view |
| NFR-15.12 | `ClusterGateway` port and `FakeClusterHarness` test asset; no production fake |
| NFR-15.13 | `KubernetesSettings` explicit namespace, context, storage class, size, and profile |
| NFR-15.14 | `DocumentationSet` release value |
| NFR-15.15 | Docker is not a plugin-owned entity; its journey is unchanged |
| NFR-15.16 | Pure value objects and pure manifest renderers are the property-test targets |
