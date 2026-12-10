# Unit 15 Infrastructure Design - Kubernetes/AKS External Backend Plugin

**Status**: APPROVED (2026-12-07T21:47:11Z). User: "approve".

## Positioning

Unit 15 maps the approved Kubernetes/AKS backend plugin onto operator-provided
cluster infrastructure. Fabriek remains a local operator process: it owns
orchestration, the run store, fanout, and the view. The plugin is a separate
private, client-owned `fabriek-kubernetes` distribution that depends only on
the public `fabriek.plugin` module and owns the Kubernetes client, manifests,
credentials, and run-scoped resources.

This design adds no Kubernetes code to Fabriek core and does not deploy a
second control plane, API server, worker deployment, run store, or central viz.
The cluster is an execution target for one prepared step at a time.

## Topology

```mermaid
flowchart TB
  OP["Operator workstation: fabriek CLI, engine, plugin"]
  KC["kubeconfig supplied through backend_config"]
  WS["Local workspace and RunStore"]
  API["Kubernetes API server"]
  NS["Operator-provided namespace, PSA restricted"]
  PVC["One ReadWriteOnce PVC per run"]
  JOB["One Job per prepared execute"]
  XFER["Labelled transfer pod"]
  NP["One NetworkPolicy per run"]
  PROXY["Profile-scoped egress proxy Deployment, Service, ConfigMap"]
  SEC["Per-execution Secret"]
  IMG["Digest-pinned step image"]
  NET["Approved external targets"]
  LOG["Pod logs"]

  OP --> KC
  OP --> WS
  KC --> API
  API --> NS
  NS --> PVC
  NS --> JOB
  NS --> XFER
  NS --> NP
  NS --> PROXY
  NS --> SEC
  JOB --> IMG
  JOB --> PVC
  XFER --> PVC
  JOB --> SEC
  NP --> PROXY
  PROXY --> NET
  JOB --> LOG
  LOG --> OP
```

Text alternative: the local operator uses an explicit kubeconfig to reach the
Kubernetes API. Inside one operator-provided namespace, the plugin creates a
run PVC, transfer pod, per-run NetworkPolicy, per-execution Secret, and one Job
per prepared execute. The Job mounts only its declared workspace paths and uses
a digest-pinned image. Logs stream back to the local operator. A profile-scoped
egress proxy is the only allowed egress path.

## Key structures

| Concern | Design |
| --- | --- |
| Deployment target (ID-15-1) | AKS 1.36 or newer with Azure Network Policy Manager is the production target. kind is the local integration target; the S-15-01 probe used kind 1.35.0 because a 1.36.0 node image was unavailable, and the matrix must be re-run when 1.36 is published. Provenance: `spike-s-15-01.md`; unit-6 validated model V1-V4. |
| Namespace and identity (ID-15-2) | One operator-provided namespace labelled for restricted Pod Security Standards. The plugin creates no Namespace or cluster-scoped RBAC. The operator identity behind the kubeconfig has namespace-scoped permissions for Jobs, pods, PVCs, NetworkPolicies, Services, Deployments, ConfigMaps, Secrets, Leases (create/get/list/update/patch/delete), logs, and exec. Job pods use an operator-provided service account with `automountServiceAccountToken: false`. Provenance: BR-CONF-09/10; unit-6 V8-V11. |
| Compute (ID-15-3) | One Kubernetes Job per prepared `execute` call. `backoffLimit: 0`, `restartPolicy: Never`, `completions: 1`, bounded `activeDeadlineSeconds`. No long-lived step pod and no second orchestration service. Agent steps produce one Job per terminal invocation. Provenance: BR-JOB-01/02; `StepJobRunner`. |
| Storage (ID-15-4) | One ReadWriteOnce PVC per run or fanout entry, `volumeMode: Filesystem`, operator-selected storage class. Default requested size is a documented value; an explicit `workspace_size` below the filtered estimate fails before creation. Expansion is used only when the storage class supports it. No shared cache volume in the first release. Provenance: BR-WS-03, FR-15.17/18. |
| Workspace transfer (ID-15-5) | A labelled short-lived transfer pod seeds the PVC from the filtered local archive and streams the archive back on export. `.git`, gitignored paths, declared caches, the state dir, and sync-excludes are excluded. The public `prepare` and `export` calls are single lifecycle operations; bytes may stream internally. Provenance: FR-15.15/16/20; spike S-15-01 did not test transfer. |
| Networking (ID-15-6) | One NetworkPolicy per run denies ingress and egress by default, allows DNS to kube-dns over UDP and TCP 53, and allows only the selected profile's proxy path. No public Service or Ingress is created. The plugin reaches the API server through the explicit kubeconfig. Provenance: spike S-15-01; unit-6 V1-V4; BR-SEC-04. |
| Egress (ID-15-7) | One trusted proxy Deployment, Service, and ConfigMap per operator egress profile, keyed by the profile digest. The proxy is non-root, drops `ALL`, uses a read-only root filesystem, and enforces the profile target list. Run pods cannot reach raw internet targets. Proxy resources are profile-scoped and are not deleted by a run's `close`. Provenance: BR-SEC-03; S-15-01 proves the NetworkPolicy side, not proxy application behavior. |
| Logs (ID-15-8) | The plugin streams pod logs live through the Kubernetes API, assigns strictly increasing per-session sequence numbers, emits public `LogEvent` values, retains the final log, and fails loudly if the stream breaks before the Job ends. No metrics stack, tracing backend, or second UI is deployed. Provenance: BR-LOG-01..06; NFR-15.7. |
| Secrets (ID-15-9) | The plugin reads the kubeconfig from `backend_config` and never from the ambient environment. Per-execution step secrets are projected as a labelled Secret referenced with `envFrom`, never copied into the Job manifest, and deleted with the Job. Kubeconfig content and tokens never appear in logs or errors. Provenance: BR-CONF-05/06; BR-JOB-03. |
| Images (ID-15-10) | Step, transfer, and proxy images are digest-pinned and operator-supplied through `backend_config`. The plugin provides overridable defaults for resource requests: step Job 500m CPU and 1Gi memory; transfer pod 100m CPU and 128Mi memory; proxy 100m CPU and 128Mi memory. No ACR-specific code or image mirroring. Provenance: Q-INFRA3 A; BR-CONF-04. |
| Packaging and version (ID-15-11) | A private `fabriek-kubernetes` Python distribution installed from the client's registry or source. It depends on `fabriek` for `fabriek.plugin` only and registers through an explicit `extensions:` ref. It declares Fabriek 2.x support and public plugin API major 1, and refuses an incompatible host at load time. Provenance: FR-15.1..5; NFR-15.1. |
| Operator preflight (ID-15-12) | The plugin-owned `OperatorCli doctor` validates kubeconfig reachability, namespace PSA labels, storage class, service account, NetworkPolicy capability, image pull access, and version compatibility before execution. Fabriek core `doctor` gains no Kubernetes branch. Provenance: BR-CONF-13; C21. |
| Shared infrastructure (ID-15-13) | No shared control plane is deployed by unit 15. The AKS cluster, namespace, service account, storage class, and egress proxy profile set are operator-provided foundations shared by runs. They are external prerequisites, not a unit-15 shared service. No new `shared-infrastructure.md` entry is required. |

## Lifecycle and resource order

1. `open`: validate settings and credentials, resolve the operator namespace,
   service account, storage class, and profile.
2. `prepare`: create or adopt the run PVC, apply the run NetworkPolicy, ensure
   the selected profile proxy, and seed the PVC from the filtered archive.
3. `provision`: run one labelled setup Job on the run PVC when setup work is
   declared.
4. `execute`: render and submit one Job, start the log pump before the terminal
   wait, wait for the terminal condition, collect the pod result, and return
   `BackendResult`.
5. `export`: stream the PVC archive back and apply it to the local workspace
   only inside the policy's writable paths and exclusions. Export runs before a
   marked host-side action such as `commit` and at run end.
6. `cancel`: delete the active Job and pod with a bounded foreground delete;
   the in-flight execute raises `BackendCancelledError`.
7. `close`: delete Jobs, pods, per-execution Secrets, transfer resources, and
   the run NetworkPolicy, then delete the PVC only after a successful export or
   explicit abandonment. A PVC that may hold the only workspace copy is
   preserved.

## Failure modes

| Failure | Behaviour |
| --- | --- |
| Missing or invalid kubeconfig | `BackendAuthenticationError` before any Job; not retried as transient. |
| Namespace not PSA restricted, missing storage class, or unsupported CNI | `BackendConfigurationError` before the first Job; `doctor` names the check. |
| PVC cannot bind or is smaller than the filtered estimate | Loud failure before seeding; no partial archive is applied. |
| Step image cannot be pulled | Job pod stays pending, then the bounded wait fails with the Job and pod named. |
| NetworkPolicy unsupported | Configuration failure before execution; the design does not silently run without egress control. |
| Job fails or exceeds its deadline | The plugin returns a failed result or timed-out result; the shared engine decides whether to retry as a new step attempt. |
| Log stream breaks before the Job ends | The execution fails with a log failure; a broken stream is never treated as success. |
| Export fails or is interrupted | No success is reported; the PVC is preserved; the local mirror is not left as a partial write. |
| Operator cancels | Active Job and pod are deleted; the PVC is preserved unless the workspace is already saved or explicitly abandoned. |
| Orphaned resources after a crash | The labelled recovery ledger and reaper adopt or delete matching resources under a bounded timeout; unrelated runs are untouched. |

## Category applicability

| Category | Disposition | Justification |
| --- | --- | --- |
| Deployment Environment | Applicable | AKS 1.36 production target; kind local integration; local operator machine with cluster access. |
| Compute | Applicable | One Job per prepared execute; no long-lived cluster control plane. |
| Storage | Applicable | One ReadWriteOnce PVC per run; operator-selected storage class. |
| Messaging | N/A | The local Fabriek engine is the queue and orchestrator; no broker or cluster queue. |
| Networking | Applicable | Per-run NetworkPolicy, DNS allow, profile proxy, no public ingress. |
| Monitoring | Applicable but scoped | Ordered pod logs and `LogEvent`; no metrics, tracing, or alerting service in unit 15. |
| Shared Infrastructure | N/A to unit 15 | The operator provides the cluster, namespace, service account, storage class, and profile prerequisites. Unit 15 deploys no shared service. |

## Infrastructure Evidence Findings

No blocking evidence findings. The EVI-01 survey and EVI-02 S-15-01 probe
support the design. Residual evidence note: the kind node image used for
S-15-01 was v1.35.0 because v1.36.0 was unavailable; AKS 1.36 remains the
production target and the kind matrix must be repeated when a 1.36 image is
published. EVI-03 Coolify delta is N/A because the repository contains no
Coolify terraform.
