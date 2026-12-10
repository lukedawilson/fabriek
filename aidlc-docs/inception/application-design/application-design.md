# Unit 15 Application Design - Kubernetes/AKS External Backend Plugin

**Status:** GENERATED - AWAITING APPROVAL (2026-12-07)

## Purpose

Define the application design for the first external execution backend:
`fabriek-kubernetes`, a private, client-owned Python distribution that runs
Fabriek steps as Kubernetes Jobs in an operator-supplied namespace while Fabriek
keeps orchestration, retries, verdicts, routing, run state, fanout grouping, and
the view model.

The design realizes topology B: a local operator process uses locally stored
AKS credentials to create and observe one Kubernetes Job per prepared execution.
There is no long-lived cluster control plane, no submission API, no worker
claim loop, no durable cluster queue, no remote run store, no cluster viz, and
no cluster fanout parent.

## Scope and boundary

In scope:

- A separate `fabriek-kubernetes` distribution with its own repository,
  dependency lock, Kubernetes client, manifests, tests, and documentation.
- One `KubernetesBackendProvider` and one `KubernetesBackendSession` per run or
  fanout entry.
- One per-run ReadWriteOnce PVC seeded from a filtered local archive, one Job
  per prepared execution, live ordered logs, cancellation, labelled orphan
  recovery, and cleanup.
- Operator egress profiles, a trusted proxy per profile, and one per-run
  NetworkPolicy.
- Fake-client unit tests, kind integration, a real AKS smoke with a real LLM
  step, and a two-child private-repository fanout.

Out of scope:

- Any Kubernetes code, import, client dependency, manifest, or backend-specific
  command path in Fabriek core.
- Topology A, a hosted service, a remote queue, a remote run store, cloud
  fanout, cloud-served viz, multi-tenancy, billing, or production SaaS
  obligations.
- A cache volume, object-storage workspace, per-step git branches, or git as the
  step-to-step workspace transport.
- Code copied from the unit-6 proof of concept. It is a design reference only.
- Changes to the Docker default journey, the pipeline format, local fanout, or
  local viz behavior.

## Architecture overview

```text
Operator machine
  fabriek CLI
    -> shared engine: graph, stages, retries, verdicts, run state
    -> shared fanout: local parent, entries, local landing page
    -> shared view: graph, stage, history, fanout pages
    -> plugin loader: extensions: fabriek_kubernetes.extension:KubernetesExtension
    -> composition selects backend "kubernetes"
    -> KubernetesBackendProvider.open
    -> KubernetesBackendSession (one per run or fanout entry)
         -> SettingsResolver / CredentialResolver
         -> WorkspacePolicy / ResourceIdentity
         -> WorkspaceArchive -> WorkspaceTransfer -> RunVolume (PVC)
         -> ExportMirror
         -> StepJobRunner -> LogStreamer
         -> EgressProfileCatalog -> EgressProxyInstaller
         -> NetworkPolicyFactory
         -> OrphanReaper / RecoveryLedger
         -> CleanupCoordinator
         -> ClusterGateway (only module that imports kubernetes)

AKS cluster, operator namespace
  PVC per run
  Job per prepared execution
  transfer pod per seed or export
  Secret per execution (deleted with its Job)
  NetworkPolicy per run
  egress proxy Deployment, Service, ConfigMap per profile
  no API Deployment, no worker, no queue, no controller, no CRD
```

The plugin runs in the Fabriek process. It is trusted in-process code with the
operator's privileges, as the public contract documents. The cluster resources
are execution mechanics, not a second durable application.

## Key decisions

### D1. Separate private distribution, no core Kubernetes code

The plugin is a privately owned repository and Python distribution. It depends
on `fabriek` for `fabriek.plugin` only, carries its own `kubernetes` client,
manifests, lock file, tests, and documentation, and is installed independently.
It is not vendored into the Fabriek distribution and is not an open-source
deliverable. Fabriek core gains no Kubernetes import, client dependency,
manifest, or backend-specific command path.

### D2. One public import surface, one client boundary

Every plugin module may import `fabriek.plugin` and its own package. No plugin
module may import `fabriek.core`, `fabriek.engine`, `fabriek.backends`,
`fabriek.viz`, or `fabriek.reporting`. `cluster/gateway.py` is the only module
that imports the Kubernetes client. Tests may import plugin internals; the
production plugin never imports test support.

### D3. Topology B only, local orchestration and remote execution

The operator machine runs Fabriek and holds the kubeconfig. The plugin creates
cluster resources through the Kubernetes API and observes them from the local
process. There is no second control plane. The unit does not copy the unit-6
cluster package, worker lifecycle, submission API, run store, or viz. A later
topology A can replace the execution plane without changing the public
provider/session contract.

### D4. One provider, one session per run or entry

`KubernetesBackendProvider` is the only provider. It opens one
`KubernetesBackendSession` for each run. The session owns the Kubernetes client,
namespace, PVC, Jobs, transfer handles, log stream, export state, recovery
ledger entry, and cleanup set. The shared engine owns traversal, retries,
verdicts, routing, run state, fanout grouping, and the view model. The session
never decides whether a step passed or whether to retry.

### D5. Closed configuration, plugin-owned authentication

`backend_config` is the only configuration source. Required keys are
`kubeconfig` or `kubeconfig_content` (exactly one), `namespace`,
`storage_class`, `image`, and `transfer_image`. Optional keys cover context,
workspace size, workspace mount path, service account, image pull secrets,
resource requests and limits, timeout bounds, egress profile and profiles,
proxy image and port, workspace retention, commit archive, and labels. The
run identity is the engine checkpoint thread ID, not a `backend_config` key.

The plugin validates the configuration, loads the Kubernetes client, and owns
authentication and credential lifetime. It never merges `os.environ`, never
reads `KUBECONFIG`, never accepts a Fabriek control-plane token, and never logs
a kubeconfig, token, certificate, or key. Missing or invalid credentials raise
`BackendAuthenticationError` before execution.

### D6. One PVC per run, filtered seed, policy-scoped export

Each run or fanout entry gets one `ReadWriteOnce` PVC. `prepare` seeds it from
a filtered local archive. The archive excludes `.git`, gitignored paths,
declared caches, the run state dir, and sync-excludes. The optional exact-commit
GitHub archive is used only for a clean tree, a full commit, a public GitHub
HTTPS remote, and a reachable commit; private, SSH, and unknown remotes always
use the local filtered archive.

Step Jobs mount the same claim sequentially. Per-step state persists on the PVC;
the plugin never uses a GitHub branch or pull request as the workspace transport.
`export` returns the full run workspace as one logical archive at run end and
before a marked host action that reads the workspace. It applies the declared
writable paths and exclusions, is idempotent, never deletes untracked local
files outside that policy, and never touches `.git`.

### D7. One Job per prepared execution, zero Job retries

`execute` creates one Job, starts the log pump, waits for a terminal state, and
returns one immutable result. A command or action step produces one Job. An
agent step drives the sandbox terminal, so it produces one Job per terminal
invocation; all of them mount the same PVC sequentially and carry the step
identity. No Job ever executes more than one prepared operation and no Job owns
step routing.

Job retries are zero: `backoffLimit: 0`, `restartPolicy: Never`. A nonzero exit,
a pod failure, a deadline, or a cancellation is never returned as success. The
shared engine decides whether to create a new step attempt, which becomes a new
Job with a new execution label.

### D8. Export is repeatable, and the only copy is preserved

`export` may run before a marked host-side built-in such as `commit` and again
at run end. Fabriek calls it after the pipeline and before `close` on normal,
failed, and cancelled paths while the local process survives. It is idempotent
and never consumes the PVC. `ExportReport(exported=False)` means the export
completed with no changes, not an error. A failed export raises
`BackendExecutionError` and is never reported as success.

`close` deletes run resources only after a successful export of a changed
workspace or an explicit operator abandonment. When the workspace may hold
unique changes, a failed export, an absent `workspace_export` capability, or an
export that never ran preserves the entire run resource set (PVC, Jobs, pods,
Secrets, transfer resources, and the run NetworkPolicy) and records it in the
recovery ledger. Before the first Job the PVC is only a copy of the local
workspace, so the run resources may be deleted if `prepare` fails. Preservation
is a successful safety outcome, not a cleanup failure. The operator can export
or abandon the preserved workspace with the plugin CLI, which then performs the
full cleanup.

### D9. One generic workspace policy handoff from Fabriek

The plugin cannot import `fabriek.core.config`, and `PrepareRequest` does not
carry the pipeline's exclusion lists. Fabriek resolves the policy from the
already-loaded pipeline config and passes it in
`BackendOpenRequest.metadata["workspace_policy"]` as JSON:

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

The plugin decodes and validates the policy. It does not parse `pipeline.yaml`
and does not keep a second exclusion list. A missing policy for a non-empty
workspace is a loud `BackendConfigurationError`; the empty temporary workspace
used by the public conformance seam is the only allowed empty case.

This is the only core-side addition unit 15 requires. It is backend-neutral and
adds no Kubernetes import, dependency, manifest, or branch to Fabriek. It is a
prerequisite of the plugin's supported Fabriek range and is checked at open
time.

### D10. Native egress boundary and restricted pods

The plugin reimplements the unit-6 egress model natively:

- Named operator profiles only. A profile is a strict list of DNS names or
  public IP literals with optional ports. Raw CIDRs, wildcards, loopback,
  link-local, cluster-internal names, the cloud metadata address, NAT64, 6to4,
  and Teredo are rejected.
- One trusted proxy Deployment, Service, and ConfigMap per profile, keyed by the
  profile digest. Proxy resources are shared and never deleted by a run's
  `close`.
- One NetworkPolicy per run: deny ingress, deny egress by default, allow DNS,
  and allow only the selected profile's proxy. No other egress path exists.
- The selected profile is run-wide because the release has one per-run policy.
  A step whose egress facts do not match the selected profile fails loudly
  instead of silently widening or narrowing the run.
- PSA restricted namespace, non-root pods, `RuntimeDefault` seccomp, no
  privilege escalation, no privileged containers, dropped `ALL` capabilities,
  read-only root filesystem where feasible, no host paths, no host network, no
  host PID or IPC, and no service-account token in step pods.

### D11. Logs are live, ordered, retained, and mandatory

Each session exposes one async iterator of `LogEvent`. Sequence numbers are
strictly increasing per session. The pod log pump starts before the Job wait and
drains before the result is returned. The final log is retained for the run.
Readable lines are mirrored to the process console so the existing local graph
and stage views receive progress without a second UI.

A log read failure, a stream that closes before the Job ends, or a non-`LogEvent`
value fails the session loudly. The plugin never produces a run with no log
stream. Credential values and step environment values are redacted before
emission.

### D12. Cancellation deletes the active Job; recovery uses labels and a ledger

`cancel` deletes the active Job with a bounded foreground delete and preserves
the workspace. The subsequent close applies the preservation rule: when the
workspace may hold unique changes and no export has completed, the run resource
set is preserved until export or abandonment. Every Job, pod, PVC,
NetworkPolicy, proxy, Secret, transfer pod, and ConfigMap carries run, session,
entry, and role labels.

The plugin keeps a small recovery ledger under the state dir, keyed by the run
ID (the checkpoint thread ID from `BackendOpenRequest.run_id`). The ledger
records schema version, cluster identity, settings hash, resource names, the
PVC, the workspace policy, export state, and abandonment state. A Kubernetes
run Lease prevents two concurrent processes from executing the same run ID; a
same-machine local workspace guard keyed by the workspace path prevents two
local processes from mutating one checkout. A later attempt adopts an active
Job instead of creating a second one, reaps completed resources, and preserves
a PVC until export or abandonment.

Cleanup deletes only resources matching the full run and session
identity. A label-only selector is never used for deletion. Cleanup failures
are aggregated into `BackendCleanupError` without overwriting the original run
outcome.

### D13. One backend per fanout, one session per entry, local view

The local fanout parent selects one backend for the whole invocation and passes
it to every child. Each child process opens exactly one
`KubernetesBackendSession`; each entry has its own run, session, PVC, Jobs, log
stream, retry accounting, and cleanup set. One child failure does not stop
siblings unless the operator cancels the fanout. The local fanout aggregate and
landing page remain the view. There is no cluster fanout parent and no
cluster-served page.

### D14. Release evidence and versioning

The plugin declares its supported Fabriek range and public plugin API major,
ships installation and configuration documentation, and publishes a version
matrix. The plugin is installed and versioned independently from Fabriek.
Release evidence is fake-client unit tests, kind integration, a real AKS smoke
with a real LLM step, and a two-child private-repository fanout. The existing
`/qa-regression` command is adapted for the local checks; kind is the required
local Kubernetes environment and minikube is not required.

No code is copied from the unit-6 proof-of-concept branch. Its security and
egress work is read as a design reference and reimplemented against this
contract.

## Workspace model

```text
local workspace
  -> WorkspaceArchive (filtered tar)
  -> WorkspaceTransfer (exec stream)
  -> transfer pod -> run PVC
  -> step Job 1 (mounts PVC, runs, writes)
  -> step Job 2 (mounts same PVC, sees step 1 changes)
  -> ...
  -> WorkspaceTransfer (tar out)
  -> ExportMirror (declared write paths, exclusions, atomic per-file)
  -> local workspace
```

Rules:

- One PVC per run or entry, `ReadWriteOnce`, `volumeMode: Filesystem`.
- `.git` never enters the archive and is never touched on export.
- Gitignored paths, declared caches, the state dir, and sync-excludes are
  excluded from the seed and from the export.
- The archive may be streamed internally; there is no public streaming export
  API. `prepare` and `export` remain single lifecycle operations.
- The PVC is sized from the archive estimate plus headroom. An explicit
  `workspace_size` smaller than the estimate fails loudly. Growth requires a
  storage class that supports expansion.
- Caches and object storage are out of scope. The first release does not claim
  a cache volume or an object-storage workspace.
- The local workspace remains the source of truth for the seed. The PVC is the
  source of truth for changes made by remote steps until a successful export.

## Execution model

| Public call | Kubernetes work | Result |
|---|---|---|
| `prepare` | Acquire run Lease and local workspace guard, ensure PVC, apply NetworkPolicy, publish run reference under profile Lease, ensure proxy, seed PVC | `PreparedWorkspace(root=<local workspace>)` |
| `provision` | One setup Job on the PVC, run egress profile, bounded wait | `None` or a loud failure |
| `execute` | One Job, log pump, terminal wait, pod result | `BackendResult` with exit code, output, duration, timeout, workspace flag |
| `export` | Transfer pod, tar out, validate, mirror declared paths | `ExportReport(exported=...)` |
| `cancel` | Delete active Job, preserve PVC | `None` |
| `close` | Cleanup plan, PVC gate, ledger update | `None` or `BackendCleanupError` |

Job rules:

- `backoffLimit: 0`, `restartPolicy: Never`, `completions: 1`,
  `parallelism: 1`.
- `activeDeadlineSeconds` comes from `ExecutionRequest.timeout` when present,
  otherwise from the configured Job bound.
- Step environment is written to a per-execution Secret and referenced with
  `envFrom`; the Secret is deleted with the Job.
- The command is passed as container args, never as a label or annotation.
- A pod failure, a Job failure, and a deadline are explicit failures.
- The runner never retries. The engine owns attempts and routing.

The agent-step interpretation is explicit: the shared engine drives an agent
through the sandbox terminal, so one agent step becomes several `execute`
calls. Each call is one Job. This preserves the public contract and the
"one job per prepared execution" rule; no Job owns pipeline traversal.

## Credentials and security boundary

- Kubeconfig path or content, context, and namespace come only from
  `backend_config`.
- The plugin loads and validates them with the Kubernetes client. It does not
  fall back to an inherited environment, a worker environment, or a Fabriek
  control-plane token.
- Fabriek does not authenticate to AKS, hold cloud credentials, refresh tokens,
  or log credential values.
- Kubeconfig content, tokens, certificates, and keys never appear in logs,
  errors, command output, or exported workspace files.
- The plugin is trusted in-process code. Execution pods are isolated by
  Kubernetes security controls and the egress boundary; the plugin API does not
  sandbox the plugin itself.
- Namespace-scoped RBAC only. The plugin does not require cluster-admin,
  cluster-wide Secret access, or cluster-wide resource deletion. The operator
  applies the shipped namespace, service account, Role, and RoleBinding.

## Egress model

```text
step pod
  -> DNS (kube-dns only)
  -> egress proxy Service (selected profile only)
       -> profile target list (host and port)
       -> no payload logging
  -> nothing else

NetworkPolicy per run:
  podSelector: fabriek.io/run, fabriek.io/session
  ingress: deny all
  egress: DNS + selected proxy only

Proxy per profile:
  Deployment + Service + ConfigMap
  keyed by profile digest
  non-root, dropped capabilities, read-only root filesystem
  profile-scoped, never deleted by a run close
```

The network boundary is a hard prerequisite: a NetworkPolicy-capable CNI is
required. The plugin documents this and the `doctor` command reports the CNI and
policy support. A cluster without policy enforcement is not a supported
deployment.

## Logs and observability

- Ordered `LogEvent` values with a strictly increasing sequence per session.
- Live pod log streaming, retained final log, and step identity on events.
- Readable lines mirrored to the existing console capture, so the local graph,
  stage, history, and fanout pages keep working without a second UI.
- Lifecycle events: prepare started, PVC ready, seed complete, proxy ready,
  policy applied, Job created, Job terminal, export started, export complete,
  cleanup started, cleanup complete, preserved, abandoned.
- No credential values, token values, kubeconfig content, or step environment
  values in any event.
- Job status and cluster resource names are additional diagnostic content, not
  a replacement view.

## Cancellation, recovery, and cleanup

1. `cancel(reason)` deletes the active Job with a bounded foreground delete.
2. The in-flight `execute` raises `BackendCancelledError`; the engine records
   the cancelled run.
3. `close` preserves the entire run resource set when the workspace may hold
   unique changes and no export has completed. The active Job was already
   deleted by `cancel`; Jobs, Secrets, transfer pods, the PVC, and the run
   NetworkPolicy remain for recovery.
4. The recovery ledger keeps the resource names, PVC name, and workspace
   policy.
5. A later attempt with the same run ID reads the ledger. It adopts an active
   Job for the same work instead of creating a second one.
6. Without a ledger, the reaper lists only full run resources older than the
   orphan grace period and never deletes a PVC that may hold unexported
   changes.
7. `close` deletes run resources only when `RunVolume.can_delete` is true: no
   Job has changed the workspace, a successful export happened after the last
   workspace change, or explicit abandonment was recorded.
8. `OperatorCli workspace export` re-adopts a preserved PVC, exports it, and
   then deletes the preserved run resources. `OperatorCli workspace abandon`
   records abandonment and deletes them without export.
9. Cleanup failures are aggregated and reported. The original run outcome is
   never overwritten.

## Fanout behavior

- One backend for the whole fanout invocation. The local parent resolves the
  backend once and passes `--backend kubernetes` to each child.
- One child process per entry. Each child opens one session with its own run id,
  session id, PVC, Jobs, logs, retry accounting, and cleanup.
- Entry failure does not stop siblings unless the operator cancels the fanout.
- Mixed-backend fanout is out of scope.
- The local fanout aggregate and landing page are the view. No cluster fanout
  parent and no cluster-served page.
- A two-child private-repository fanout is release evidence.

## Core integration points

| Integration | Owner | Type |
|---|---|---|
| Public provider/session contract | Unit 14 `fabriek.plugin` | Existing |
| Explicit `module:Class` extension registration | `fabriek.engine.registry` | Existing |
| Backend selection by name | `fabriek.engine.compose`, `fabriek.engine.repo_fanout` | Existing |
| Run-scoped session open | `fabriek.engine.graph` | Existing |
| Pre-host-action export before `commit` | `fabriek.engine.stages`, `fabriek.engine.compose` | Existing (plan 091, merged as `ddb4a30`) |
| Workspace policy in `BackendOpenRequest.metadata` | Fabriek core | Additive, required |
| Ordered `LogEvent` consumption | `fabriek.engine.compose` | Existing |
| Local run store and fanout aggregate | `fabriek.core.run`, `fabriek.core.fanout` | Existing, unchanged |
| Local view | `fabriek.core.view`, `fabriek.viz` | Existing, unchanged |

The workspace policy handoff is the only core-side change. It is generic,
backend-neutral, and carries no Kubernetes code. Without it, the plugin fails
loudly and names its supported Fabriek range.

## Resolved ambiguities

| Question | Resolution | Evidence |
|---|---|---|
| How does the backend receive resolved cache and sync-exclude lists without importing core? | Fabriek supplies a JSON workspace policy in `BackendOpenRequest.metadata["workspace_policy"]`; the plugin never parses the pipeline and never keeps a second list. | D9, FR-15.16, Q-AD4 |
| Does "one Job per step" mean one Job per configured step? | It means one Job per prepared `execute` call. A command or action step is one Job; an agent step is one Job per terminal invocation, all on the same PVC. No Job owns traversal or retries. | D7, FR-15.11 |
| Is egress selected per step or per run? | Per run. The release has one per-run NetworkPolicy and one selected operator profile. A mismatched step fails loudly. | D10, FR-15.27, FR-15.28 |
| What happens when the exact-commit archive is unavailable? | The local filtered archive is used. The optimization is never the source of truth for a dirty, private, SSH, or local-only workspace. | D6, FR-15.17 |
| What happens when `prepare` fails after creating the PVC? | Before the first Job, the PVC is only a copy of the local workspace and may be deleted. After a Job starts, the PVC may hold unique changes and is preserved. | D8, D12, FR-15.12 |
| What does `close` do after a failed export? | It preserves the entire run resource set, records preservation in the ledger, and never reports success. | D8, D12, FR-15.32 |
| What does `close` do when `workspace_export` is absent? | It preserves the run resource set because no export can have completed. | D8, FR-15.12 |
| Why is `PreparedWorkspace.root` the local workspace? | The engine uses it as the sandbox cwd. The plugin maps any path under it to the PVC mount, so step commands and agent terminal calls resolve correctly. | D4, execution model |
| How are step environment values kept out of Job manifests? | A per-execution Secret is referenced with `envFrom` and deleted with the Job. Command text is container args, never a label or annotation. | D7, security boundary |
| Are egress proxy resources deleted by a run close? | No. They are profile-scoped and shared by runs using the same profile. The CLI prunes a profile only when no live run reference names it and no run Lease is held, checking references, held run Leases, and active Jobs. | D10, FR-15.33 |
| How is a fanout entry's session separated? | Each entry is a separate child process with its own run id, session id, PVC, and labels; fanout creates or reuses a worktree for the entry. | D13, FR-15.34 |
| What happens when the conformance seam runs on an empty workspace? | The empty workspace has no files to seed, so an absent policy resolves to an empty policy. This is the only allowed empty case; a non-empty workspace without a policy fails loudly. | D9, conformance |

## Verification and release

| Evidence | Scope | Gate |
|---|---|---|
| Fake-client unit tests | Settings, identity, labels, archive filters, manifests, Job state mapping, log ordering, export mirror, cleanup selection, error taxonomy | Every change |
| Hypothesis tests | Label and resource identity invariants, profile parsing, archive metadata round trips, export round trips, size calculations | Every change |
| Conformance seam | Provider name, version, capabilities, open, prepare, provision, execute success and failure, export, cancel, close, log stream, missing credential | Release |
| Kind integration | Real API server, real Jobs, real PVC, real NetworkPolicy, transfer, cancellation, orphan recovery | Release |
| AKS smoke | Real AKS, real LLM step, pinned image, selected egress profile, workspace export | Release |
| Two-child private-repo fanout | Independent entries, one failure does not stop the sibling, local landing page | Release |
| Documentation | Install, register, configure, run, cancel, export, abandon, troubleshoot, version matrix | Release |
| Packaging | Wheel, pinned lock, private index, clean install, version rejection | Release |

## Requirements traceability

The table covers every functional requirement (FR-15.1 through FR-15.45) and
every non-functional requirement (NFR-15.1 through NFR-15.16): 61 rows.

| Requirement | Design evidence |
|---|---|
| FR-15.1 | D1; C1, C2, R6; separate `fabriek-kubernetes` distribution, not vendored |
| FR-15.2 | D2; component-dependency allowed and forbidden imports; `ClusterGateway` client boundary |
| FR-15.3 | D2; C8 only Kubernetes import; C18 manifests; no core dependency, manifest, or branch |
| FR-15.4 | C1; explicit `module:Class` in `extensions:`; `registry.add_backend`; no entry points |
| FR-15.5 | C2; declared `api_version` and `supported_fabriek`; load-time and open-time version refusal |
| FR-15.6 | C3; `prepare`, `provision`, `execute`, `export`, `cancel`, `close`, `logs` |
| FR-15.7 | D3; C3, C5, C13; local operator, local AKS credentials, one Job per execute |
| FR-15.8 | D3; component inventory and scope boundary; no API, worker, queue, run store, viz, or fanout parent |
| FR-15.9 | D4; services.md ownership matrix; C3 returns facts only |
| FR-15.10 | D3, D13; services.md state table; local SQLite, fanout aggregate, and viz remain authoritative |
| FR-15.11 | D7; C13 `StepJobRunner.run`; one Job per prepared execute |
| FR-15.12 | D8; C10, C20, C3; prepare and close preservation rules |
| FR-15.13 | D7; C13 `backoffLimit: 0`; engine owns attempts and retries |
| FR-15.14 | D7; C13 failure, timeout, and cancellation mapping; no failed Job is success |
| FR-15.15 | D6; C10 one RWO PVC per run; sequential step Job mounts |
| FR-15.16 | D6, D9; C6 policy, C9 archive filters; `.git`, gitignored, caches, state dir, sync-excludes |
| FR-15.17 | D6; C9 `plan_commit`; clean exact commit, public GitHub, optional only |
| FR-15.18 | D6; C10 `plan_size` and `expand_if_needed`; explicit size and storage-class expansion |
| FR-15.19 | D6; scope boundary; no cache volume or object-storage workspace in this release |
| FR-15.20 | D8; C11 transfer, C12 export mirror; full archive, repeatable, declared paths and excludes |
| FR-15.21 | D6; PVC is the step transport; no GitHub branch or pull request between steps |
| FR-15.22 | D8; C3 export, C12 mirror; before `commit` via plan 091 hook, at run end, failure and cancellation paths |
| FR-15.23 | D5; C4 settings, C5 credentials; kubeconfig path or content plus context and namespace |
| FR-15.24 | D5; C5; loud missing, unreadable, invalid, or unreachable credential failure; no environment fallback |
| FR-15.25 | D5; C5; plugin owns authentication and credential lifetime; Fabriek holds no cloud credentials |
| FR-15.26 | D5, D11; C5 redaction, C14 log redaction; no credentials in logs, errors, output, or export |
| FR-15.27 | D10; C15 profiles, C16 proxy, C17 per-run NetworkPolicy; deny by default, DNS and proxy only |
| FR-15.28 | D10; C15; named operator profiles only; raw CIDRs and pipeline host lists rejected |
| FR-15.29 | D3, D14; no code copied from the unit-6 proof of concept; design reference only |
| FR-15.30 | D4, D12; C3 one session per run; C13 `cancel_active` deletes the active Job |
| FR-15.31 | D12; C7 labels on Jobs, pods, PVCs, NetworkPolicies, proxies, Secrets, and transfer resources |
| FR-15.32 | D8, D12; C10, C19, C20; close preserves until export or abandonment; bounded orphan recovery |
| FR-15.33 | D12; C7 selectors, C19 reaper, C20 cleanup; full identity only, no cross-run deletion, no second Job |
| FR-15.34 | D13; C3 per entry; `fabriek.engine.repo_fanout` launches independent child processes |
| FR-15.35 | D13; engine resolves one backend for the invocation; mixed-backend fanout out of scope |
| FR-15.36 | D13; shared fanout aggregate; one child failure does not stop siblings |
| FR-15.37 | D11; C14 live ordered `LogEvent`, monotonic sequence, retained final log |
| FR-15.38 | D11; C14 fail-loud stream; `LiveBackendSession` checks the log stream before execution |
| FR-15.39 | D11; C5 and C14 redaction; no credentials or tokens in logs |
| FR-15.40 | D1, D14; R5 documentation, R6 independent package and version matrix |
| FR-15.41 | D14; R1 fake client, R2 kind, R3 AKS smoke with real LLM, R4 two-child private fanout |
| FR-15.42 | D14; R2 kind harness; adapted `/qa-regression`; minikube not required |
| FR-15.43 | D3; topology B only; local operator, local fanout parent, local viz, local run store |
| FR-15.44 | D3; scope boundary; no cloud fanout, cloud viz, hosted service, multi-tenancy, topology A, or remote queue |
| FR-15.45 | D1, D2; Docker remains built in and default; no pipeline, CLI, fanout, or viz change for Docker users |
| NFR-15.1 | D2, D14; C2 public API major and supported minor policy; R1 conformance; no internal imports |
| NFR-15.2 | D1, D2; component-dependency package table; Kubernetes client only in C8; no new core dependency |
| NFR-15.3 | D5; C5 credential resolver; explicit `backend_config`, plugin-owned, no inherited environment |
| NFR-15.4 | D10; namespace-scoped RBAC; C18 manifests; no cluster-admin or cluster-wide Secret access |
| NFR-15.5 | D10; C18 restricted pod and container security contexts; PSA restricted |
| NFR-15.6 | D10; C16 proxy and C17 NetworkPolicy; deny by default, DNS and selected proxy only |
| NFR-15.7 | D6, D8; C6 policy, C9 archive, C12 export mirror; declared writable paths and excludes only |
| NFR-15.8 | D6; C10 RWO PVC, attach and detach tolerance, size and storage-class failures |
| NFR-15.9 | D7, D8, D12; C13, C20, C3; explicit failure for Job, timeout, cancellation, credential, log, export, and cleanup |
| NFR-15.10 | D12; `Timeouts` in C4; C13, C19, C20 bounded waits; no indefinite hang |
| NFR-15.11 | D11; C14 ordered events and console mirror; existing graph and stage views receive progress |
| NFR-15.12 | D14; C8 gateway port, R1 fake client, R2 kind; real AKS and fanout are release evidence |
| NFR-15.13 | D5; C4 explicit namespace, context, storage class, workspace size, and egress profile |
| NFR-15.14 | D1, D14; R5 documentation lets an operator install, configure, register, run, cancel, and troubleshoot |
| NFR-15.15 | D1, D2; Docker default unchanged; plugin absent or unselected has no effect |
| NFR-15.16 | D14; C18 pure renderers, C7 label invariants, C9 archive round trips, C15 profile parsing, R1 Hypothesis tests |

## Approval boundary

This design names components, methods, dependencies, and decisions. It does not
name implementation algorithms, test cases, or code. Functional Design owns the
domain invariants and state transitions. Infrastructure Design owns the
concrete RBAC, namespace, storage class, proxy image, and kind/AKS manifests.
