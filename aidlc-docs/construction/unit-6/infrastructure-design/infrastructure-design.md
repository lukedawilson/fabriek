# Unit 6 Infrastructure Design - cloud-native control plane

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

## Positioning

Map the unit-6 logical components (submission API, workers, central viz,
shared sandbox, retention cron) onto Azure infrastructure for the first slice:
personal free-tier AKS for development, employer internal AKS as the target.
Local mode (the local container backend + egress proxy) is unchanged by this
design. Every factual claim below carries a provenance line naming a replayable
artifact; design decisions are marked (design).

## Topology

```mermaid
flowchart TD
  CP["fabriek-system (control plane)"] --> API["Submission API Deployment + 5Gi RWO store (SQLite)"]
  CP --> WK["Worker Deployment (API-driven autoscale, cap 30)"]
  CP --> VIZ["Central viz Deployment (per-request viewer token, run-data RO)"]
  CP --> CRON["Retention CronJob (run-data RW, API token)"]
  CP --> MAP["Tenant map ConfigMap + mapped-secret Role/Binding"]
  WK --> DATA["Explicit-class run-data claim (clones, exports, audit, logs)"]
  VIZ --> DATA
  CRON --> DATA
  API --> Q["Run store (SQLite, queue; API-only writer)"]
  SB["fabriek-sandbox (static PSA-restricted namespace)"] --> POD["Step pod (digest-pinned image)"]
  SB --> PVC["Per-run PVC workspace-<run_id>"]
  SB --> NP["Per-run NetworkPolicy fabriek-<run_id>"]
  WK --> SB
  CRON --> SB
  GHCR["GHCR (publish-image.yml)"] --> ACR["ACR (az acr import, digest parity)"]
  ACR --> POD
  GIT["Consumer git repo"] --> WK
  WK --> GIT
  LLM["LLM API (egress allowlist)"] <--> WK
```

## Key structures

| Concern | Design |
| --- | --- |
| Cluster runtime (ID-1) | Personal: AKS free tier, eastus, v1.36.5, Azure Network Policy Manager, 1 node D2s_v4 (provenance: probe cluster fabriek-probe; probe-runbook.md). Employer: internal AKS, user node pool of 4 vCPU/16GB-class nodes, cluster autoscaler enabled (design; INFRA-Q2). Target 20-30 concurrent runs (INFRA-Q7), superseding the earlier 4-loop feasibility ceiling (planning-docs/vps-dev-feasibility.md). |
| Namespaces (ID-2) | `fabriek-system` hosts API, workers, viz, and retention cron. One static `fabriek-sandbox` namespace hosts every run's step, provision, and transfer pods under PSA enforce/audit/warn `restricted` (provenance: probe 4 spike, V10-V11: a default AKS namespace permits privileged pods under namespaced RBAC). The worker never creates a namespace, ServiceAccount, Role, or RoleBinding at run time. |
| RBAC (ID-3) | Grants are split by identity and all workload grants are namespaced. In `fabriek-sandbox`, `fabriek-worker` holds only pods, pods/exec, pods/log, PVCs, and NetworkPolicies; `fabriek-retention` holds only get/list/deletecollection for labelled pods, PVCs, and NetworkPolicies. In `fabriek-system`, `fabriek-control-plane` holds namespaced `deployments`/`deployments/scale` for autoscale, and `fabriek-worker` holds a namespaced pods get/patch Role for the advisory deletion cost. The viz uses the default SA with its token off. There is no worker or retention ClusterRole, no cluster-wide Secret read, and no runtime RBAC writer. The sandbox ServiceAccount `fabriek-sandbox` has token automount disabled. |
| Tenant Secret model (ID-8) | The operator maps one tenant to one labelled Kubernetes Secret with `--tenant-secret TENANT=SECRET`. `cluster apply` emits the names-only `fabriek-tenant-map` ConfigMap and one `fabriek-tenant-secrets` Role with `get` on the exact mapped Secret names, bound to the worker ServiceAccount. The canonical map hash is a pod-template annotation on the API and workers, so map changes roll both. The per-run `KubernetesSecretProvider` resolves only the logical `tenant/<key>` locator for the authenticated tenant, requires the returned Secret's `fabriek.io/tenant-id` label to match, and refuses physical Secret names, `env`, and `file`. `LlmConfig` allows both a local env reference and a cluster Secret reference: local resolution is env-first, cluster resolution ignores env and requires the authorized Secret. |
| Storage (ID-4) | Per-run PVC `workspace-<run_id>`, provisioned size is the workspace cap: emptyDir sizeLimit and pod ephemeral limits are not enforced on this cluster (provenance: probe 3, V5-V7). The API SQLite store is a 5Gi `ReadWriteOnce` claim mounted only by the API. Run data (clones, workspace exports, audit JSONL, logs) lives on a shared claim whose storage class and access mode are mandatory `cluster apply` inputs; there is no provider default and no silent `ReadWriteMany`. Apply refuses an existing claim whose class or access-mode set differs from the request with a backup/delete/recreate/restore instruction, and never deletes the claim automatically. Kind uses `local-path`/`ReadWriteOnce`; a real RWX rollout is blocked until the selected class passes the bind/two-pod mount probe. |
| Networking (ID-5) | Per-run NetworkPolicy `fabriek-<run_id>` in the shared sandbox: empty ingress, DNS (UDP 53 AND TCP 53 to kube-dns), same-run pod selector, and ipBlock CIDRs for LLM/package registries (provenance: probe 1, V1-V4). Two runs in the shared namespace cannot reach each other's pods because the selector matches `fabriek.io/run-id`. No proxy container in cluster mode (design; FD business-rules). Exposure: viz + submission API are ClusterIP-only; no LoadBalancer Service and no Ingress of any kind is ever applied (provenance: AKS pods hold private VNet IPs only, observed on fabriek-probe 2026-11-30: node internal IP 10.224.0.4, no external IP; a public surface requires an explicitly created LoadBalancer/Ingress object). Access is kubectl port-forward / SSH tunnel through the Entra-authenticated API server (NFR-Q5). Corporate-network reachability, if the employer peers the cluster VNet with the corporate network, is employer-controlled; outside the corporate network the viz has no path at all. The control plane also carries a default-deny ingress NetworkPolicy on `fabriek-system` that allows only same-namespace pods (plan 074). |
| Image supply chain (ID-6) | publish-image.yml pushes digest-pinned images to GHCR; az acr import mirrors them into ACR byte-identically (provenance: probe 2, V13); cluster pulls digests with no imagePullSecret after az aks update --attach-acr (provenance: V14, 8.5s pull). Import is a manual per-release runbook step (design; INFRA-Q6). Employer uses its own subscription ACR (design; INFRA-Q5). |
| Compute scaling (ID-7) | API-driven worker autoscaling: the submission API owns the queue and patches the worker Deployment replicas (min 1, cap 30) on pending-run depth; no external metrics stack, no KEDA (design; INFRA-Q7). Cluster autoscaler handles node supply on the employer pool (design; INFRA-Q2). |
| Retention ownership (ID-9) | The control-plane CronJob runs as `fabriek-retention` and, for each expired run, deletes that run's labelled pods, PVCs, and NetworkPolicies through the namespaced delete-collection methods, polls the three lists to empty within a bounded timeout, then removes the run-data directory, and only then deletes the store row through the API. Any Kubernetes or filesystem failure keeps the row for the next idempotent pass. An unmarked legacy row is preserved and fails loudly; the operator marks verified legacy runs through the direct-store command. The CronJob is suspended and scaled to zero before the preserve-everything cutover so it cannot delete a legacy namespace mid-archival. |
| Delivery (ID-10) | Plain versioned YAML manifests in the repo + a small `fabriek cluster apply` CLI path; no terraform, no kustomize (design; INFRA-Q1). |

## Trust boundaries

- The worker is trusted to execute all runs and can read the union of
  explicitly approved tenant Secrets. It cannot read control-plane token
  Secrets through RBAC, and per-run authorization prevents a viewer from
  crossing tenants through the API or worker resolver.
- Submitted run data is untrusted: the API requires `submission_version = 1`,
  rejects privileged path overrides, env/file secret specs, and physical Secret
  names; the worker verifies the submitted executable payload against the
  pipeline at `git_sha` before any pod exists.
- The deployed viz uses the authenticated viewer's bearer token per request;
  there is no shared viewer service token.

## Failure modes (fail fast / fail loud)

| Failure | Behaviour |
| --- | --- |
| Worker pod dies mid-run | Run lease expires (10s heartbeat / 30s expiry); another worker re-adopts and resumes (design; NFR-6.4, FD business-logic) |
| Node eviction / preemption mid-run | Same re-adopt path; PVC survives pod deletion (provenance: PVC lifecycle, probe 3 namespace artifacts) |
| PVC provision failure | Run fails loud at PROVISIONING; store records the error |
| ACR import failure or digest mismatch | Deploy runbook step fails loud; digest comparison is part of the step (provenance: V13 method) |
| NetworkPolicy misconfiguration | Egress fails closed (deny-all is the baseline; no allowlist = no egress), matching the local proxy-down behavior (design; probe 1 V1) |
| Worker scale lag behind queue | Runs stay queued; API keeps patching replicas up to cap 30 (design; INFRA-Q7) |
| API PVC loss | Run records lost = resubmit; loud on restart (empty store). First slice accepts this (design; NFR availability) |
| Retention cleanup partial failure | Row and run-data survive; next idempotent pass retries; an unmarked legacy row stays put (design) |
| Tenant map invalid or misses a tenant | `apply` exits 1 with one clean line; a run tenant with no mapping fails at resolution |
| Run-data claim class/mode mismatch | `apply` refuses with the backup/recreate/restore instruction and never auto-deletes |

## Category applicability (mandatory evaluation)

| Category | Disposition | Justification |
| --- | --- | --- |
| Deployment Environment | Applicable | AKS personal (dev) + employer internal AKS (target); plain YAML delivery (ID-10) |
| Compute | Applicable | Control-plane Deployments + per-run step pods; API-driven autoscale + cluster autoscaler (ID-7) |
| Storage | Applicable | Per-run PVC = the workspace cap (ID-4); API SQLite PVC; explicit-class shared run-data claim; no ephemeral reliance |
| Messaging | N/A | Run store doubles as the queue; no broker (design; FD) |
| Networking | Applicable | Per-run NetworkPolicy in one shared sandbox (ID-5); internal-only exposure |
| Monitoring | N/A | Container logs + audit JSONL + viz views; no metrics stack (design; NFR-Q6) |
| Shared Infrastructure | Applicable | ACR mirror, cluster runtime, static sandbox, deploy runbook shared across runs/tenants; recorded in shared-infrastructure.md |

## Infrastructure Evidence Findings

None. All factual claims carry provenance lines to probe-runbook.md / validated-model.md (V1-V17). Residual assumptions are stated, not hidden: the shared static sandbox, per-run NetworkPolicies, unique PVCs, and strict cleanup are verified on kind before handover; the operator's real RWX storage class is unverified until it passes the bind/two-pod mount probe; and employer-cluster specifics (Azure Policy, custom RBAC, Entra wiring) are out of scope until employer access exists (FD-1 boundary).
