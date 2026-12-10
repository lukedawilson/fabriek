# Unit 15 Deployment Architecture - Kubernetes/AKS External Backend Plugin

**Status**: APPROVED (2026-12-07T21:47:11Z). User: "approve".

## Environments

| Environment | Runtime | Purpose |
| --- | --- | --- |
| Local development | Existing Fabriek CLI and engine; Docker backend unchanged | Normal local product use; no plugin required. |
| Local Kubernetes integration | kind with Calico, currently kind 1.35.0 | Jobs, PVCs, logs, cancellation, and NetworkPolicy integration. Use 1.36 when its node image is published. |
| Production target | AKS 1.36 or newer with Azure Network Policy Manager | Operator-controlled execution target for the private `fabriek-kubernetes` plugin. |

The plugin is never a cluster service. It is installed on the operator machine,
loaded by Fabriek through the pipeline `extensions:` list, and given an explicit
kubeconfig through `backend_config`.

## Component map

Operator machine:

| Component | Notes |
| --- | --- |
| `fabriek` engine and CLI | Local orchestration, run store, fanout, view, and existing Docker backend. |
| `fabriek-kubernetes` package | Private plugin distribution; depends only on `fabriek.plugin`; carries its own Kubernetes client and manifests. |
| Operator CLI | `doctor`, orphan listing, workspace export, explicit abandonment, and proxy pruning. |
| Local workspace | Filtered archive source and export target. |
| Explicit kubeconfig | Supplied through `backend_config`, not `KUBECONFIG` or the ambient environment. |

Operator-provided namespace:

| Component | Kind | Notes |
| --- | --- | --- |
| Run PVC | PVC, ReadWriteOnce | One per run or fanout entry; seeded from the filtered local archive. |
| Step Job | Job | One per prepared execute; `backoffLimit: 0`; digest-pinned image; no service-account token. |
| Setup Job | Job | One labelled provision Job when setup work exists. |
| Transfer pod | Pod | Short-lived; seeds and exports the PVC over an exec stream. |
| Run NetworkPolicy | NetworkPolicy | Deny ingress and egress; allow DNS and the selected proxy path only. |
| Execution Secret | Secret | Per-execution step environment; referenced with `envFrom`; deleted with its Job. |
| Egress proxy | Deployment, Service, ConfigMap | One per operator profile, keyed by profile digest; profile-scoped, not run-scoped. |
| Proxy NetworkPolicy | NetworkPolicy | Allows only the proxy's approved external targets and DNS. |

The plugin creates no Namespace, ServiceAccount, Role, RoleBinding,
ClusterRole, ClusterRoleBinding, API server, worker Deployment, run store, or
central viz. Those are outside its lifecycle.

## Operator prerequisites

Before the first plugin run, the operator provides:

1. A namespace labelled for the restricted Pod Security Standard.
2. A service account for Job pods with `automountServiceAccountToken: false`.
3. Namespace-scoped permissions for the kubeconfig identity used by the plugin:
   Jobs, pods, pods/log, pods/exec, PVCs, NetworkPolicies, Services,
   Deployments, ConfigMaps, and Secrets.
4. A storage class that supports the required ReadWriteOnce claim and, when
   expansion is needed, volume expansion.
5. A digest-pinned step image, transfer image, and proxy image, or a registry
   and image-pull configuration the operator controls.
6. At least one named egress profile for the selected run. The profile contains
   only approved host and port targets.
7. A kubeconfig path or content, context when needed, and the namespace name.

The plugin validates these before creating a PVC or Job. A missing or invalid
prerequisite fails with `BackendConfigurationError` or
`BackendAuthenticationError`; it does not fall back to the operator environment.

## Install and configure

1. Install the private `fabriek-kubernetes` distribution in the operator's
   Python environment, using the client's private registry or source.
2. Add the plugin's documented `module:Class` ref to the pipeline
   `extensions:` list. The plugin entry point is
   `fabriek_kubernetes.extension:KubernetesExtension`; the engine registry
   performs the static import audit and version check.
3. Add the backend configuration to the pipeline `backend_config` block:
   kubeconfig path or content, context, namespace, storage class, step image,
   transfer image, egress profile, and any optional resource, timeout, proxy,
   image-pull, retention, or label settings.
4. Select the backend with `--backend kubernetes` for a run or fanout. The
   plugin is not selected by default; Docker remains the default backend.
5. Run the plugin-owned `doctor` command. It checks kubeconfig reachability,
   namespace PSA labels, service account, storage class, NetworkPolicy
   capability, image pull access, and version compatibility.
6. Run the pipeline or fanout. The local engine opens one session per run or
   fanout entry and drives the plugin lifecycle.

No `az aks get-credentials` or Azure CLI call is made by the plugin. That is an
operator preparation step; the plugin consumes the explicit kubeconfig it is
given.

## Run sequence

```mermaid
sequenceDiagram
  participant OP as Operator
  participant EN as Fabriek engine
  participant PL as Kubernetes plugin
  participant API as Kubernetes API
  participant NS as Operator namespace

  OP->>EN: run pipeline with --backend kubernetes
  EN->>PL: open with explicit PluginConfig
  PL->>API: validate namespace, storage, RBAC, version
  EN->>PL: prepare
  PL->>NS: ensure PVC, NetworkPolicy, profile proxy
  PL->>NS: seed PVC through transfer pod
  loop each prepared execute
    EN->>PL: execute
    PL->>NS: create one Job
    PL->>API: stream pod logs
    PL-->>EN: BackendResult
  end
  EN->>PL: export before marked host action and at run end
  PL->>NS: stream archive back, apply to local workspace
  EN->>PL: close
  PL->>NS: delete Jobs, pods, Secrets, transfer, NetworkPolicy
  PL->>NS: delete PVC only after export or abandonment
```

Text alternative: the engine opens the plugin with explicit configuration,
validates the cluster prerequisites, prepares the PVC, per-run policy, proxy,
and seed, executes one Job per prepared step, streams logs, exports before a
marked host action and at run end, and closes by deleting run resources only
when the workspace is safe.

## Network visibility

- The plugin reaches the Kubernetes API server through the explicit kubeconfig.
  The operator machine must have network access to that API server.
- No public Service or Ingress is created for the plugin or its runs. The only
  Service is the profile egress proxy's internal Service, used by run pods.
- Run pods have deny-all ingress. They can reach DNS and the selected proxy
  only. Off-profile external egress is denied by NetworkPolicy and by the proxy
  target list.
- Pod logs and exec streams travel over the Kubernetes API connection; no
  additional listener or bastion is deployed.

## Storage and retention

- One ReadWriteOnce PVC per run or fanout entry. Step Jobs mount only their
  declared workspace paths; a no-declaration Job mounts nothing.
- The filtered seed excludes VCS metadata, gitignored paths, declared caches,
  the state dir, and sync-excludes. The policy comes from Fabriek core.
- The PVC is only a copy of the local workspace until the first Job starts.
  After a Job starts, it may hold the only copy of workspace changes.
- Export is idempotent and may be called more than once. A failed export never
  reports success and never deletes the only remote copy.
- `close` deletes the PVC only after a successful export or explicit
  abandonment. A preserved PVC can be re-adopted by the operator CLI.
- `workspace_retention` can keep a run resource set for investigation, subject
  to the operator retention policy.

## Scaling and quotas

- There is no cluster control plane to scale. The unit of compute is one Job
  per prepared execute.
- Fanout concurrency is local operator concurrency. Each fanout entry has an
  independent session, PVC, Jobs, logs, retries, and cleanup scope.
- Operator resource quotas and the cluster autoscaler govern node supply. The
  plugin defaults requests to 500m CPU and 1Gi for step Jobs, 100m and 128Mi for
  transfer pods, and 100m and 128Mi for proxies, all operator-overridable.
- The plugin does not create a fixed worker pool or reserve capacity. A pending
  Job is bounded by the configured timeout, not by a plugin queue.

## Security

- Restricted Pod Security Standard namespace, non-root containers, no privilege
  escalation, all capabilities dropped, and no host paths.
- Job pods use an operator-provided service account with the token not
  mounted. The plugin reads kubeconfig and Secrets through its namespace-scoped
  identity; it does not give Job pods its own credentials.
- Per-execution Secrets are referenced with `envFrom`, not copied into the Job
  manifest, and deleted with the Job.
- Images are digest-pinned. The proxy is the only application egress path and
  enforces a named profile target list.
- The plugin never logs kubeconfig content, tokens, certificates, keys, or
  step-secret values.

## Versioning and rollback

- The plugin version is independent of the Fabriek version. It declares Fabriek
  2.x support and public plugin API major 1, and refuses an incompatible host
  at load time.
- A plugin upgrade is an operator environment change: install the new package,
  keep the same extension ref, and run `doctor` before the next run.
- Rollback is reinstalling the previous plugin version. There is no cluster
  control plane to roll back. In-flight resources are labelled; the orphan
  reaper preserves a PVC that may hold the only workspace copy.
- The AKS production target and the kind integration target use the same
  manifests. The kind node version may lag until a matching kind image is
  published; the AKS target remains 1.36 or newer.

## Observability and operations

- Pod logs are streamed live as ordered `LogEvent` values and a final log is
  retained. There is no metrics, tracing, or alerting service in unit 15.
- `doctor` reports configuration checks as pass or fail lines. The operator
  CLI can list orphans, export a preserved workspace, abandon a preserved
  workspace, and prune a proxy only when no live run reference names the
  profile and no run Lease is held.
- Orphaned run resources are labelled with run, session, entry, and role. The
  reaper uses a bounded timeout and never touches resources outside its scope.
- Cost is cluster consumption only: Job pod time, PVC storage, proxy replicas,
  and the operator's AKS cluster. There is no always-on plugin workload.
