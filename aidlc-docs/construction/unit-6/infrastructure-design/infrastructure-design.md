# Unit 6 Infrastructure Design - cloud-native control plane

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

## Positioning

Map the unit-6 logical components (submission API, workers, central viz, per-run sandbox namespaces, retention cron) onto Azure infrastructure for the first slice: personal free-tier AKS for development, employer internal AKS as the target. Local mode (Docker backend + egress proxy) is unchanged by this design. Every factual claim below carries a provenance line naming a replayable artifact; design decisions are marked (design).

## Topology

```mermaid
flowchart TD
  CP["control-plane namespace"] --> API["Submission API Deployment + 5Gi RWO store (SQLite)"]
  CP --> WK["Worker Deployment (API-driven autoscale, cap 30)"]
  CP --> VIZ["Central viz Deployment (API reads, run-data RO)"]
  CP --> CRON["Retention CronJob (run-data RW, API token)"]
  WK --> DATA["fabriek-run-data RWX (clones, exports, audit, logs)"]
  VIZ --> DATA
  CRON --> DATA
  API --> Q["Run store (SQLite, queue; API-only writer)"]
  WK --> NS["Per-run sandbox namespace"]
  NS --> POD["Step pod (digest-pinned image)"]
  NS --> PVC["Per-run PVC (default ~50Gi)"]
  NS --> NP["Deny-all NetworkPolicy + DNS + allowlist"]
  CRON --> NS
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
| Namespaces (ID-2) | Control-plane namespace hosts API, workers, viz, retention cron. One sandbox namespace per run, labeled tenant/owner (design; FD business-rules). Every sandbox namespace MUST be created with pod-security.kubernetes.io/enforce=restricted (provenance: probe 4 spike, V10-V11: a default AKS namespace permits privileged pods under namespaced RBAC). |

| RBAC (ID-3) | Grants are split by identity. `fabriek-worker` is the only cluster-scoped workload identity: a provisioning ClusterRole creates sandbox namespaces and writes the sandbox Role/RoleBinding (role/rolebinding update, jobs, pods/log, exec, networkpolicy update/patch, NO cluster-wide Secrets); a namespaced `fabriek-secrets-read` Role in `fabriek-system` binds Secret get/list to it (provenance: V8-V9 - namespaced Role grants work; ClusterRole grants leak secrets read cluster-wide and are rejected). `fabriek-control-plane` (API) holds only namespaced `deployments` and `deployments/scale` for autoscale. The viz uses the default SA with its token off. `fabriek-retention` holds namespaces get/delete plus its API token. The sandbox Role grants pods/jobs/PVCs/configmaps/logs/exec and NO Secrets; `ensure_rbac` replaces it on every provision. Stepping-stone CLI uses a kubeconfig-scoped identity, never cluster-admin (design; business-rules). |
| Storage (ID-4) | Per-run PVC, default ~50Gi, overridable per pipeline (design; FD-4). PVC provisioned size IS the workspace cap: emptyDir sizeLimit and pod ephemeral limits are not enforced on this cluster (provenance: probe 3, V5-V7). The API SQLite store is a 5Gi `ReadWriteOnce` claim mounted only by the API. Run data (clones, workspace exports, audit JSONL, logs) lives on a `ReadWriteMany` claim mounted read-write by workers and retention and read-only by the viz; the PVC carries `__RUN_DATA_ACCESS_MODE__`, with `ReadWriteOnce` for the one-node kind smoke and `ReadWriteMany` (Azure Files) in production. The split is a fresh-install layout: the operator deletes `runs.sqlite` (with -wal/-shm) and `/var/lib/fabriek/cluster` before the first apply. |
| Networking (ID-5) | Deny-all NetworkPolicy per sandbox namespace; egress allowlist = DNS (UDP 53 AND TCP 53 to kube-dns, kube-system k8s-app=kube-dns) + podSelector rules + ipBlock CIDRs for LLM/package registries (provenance: probe 1, V1-V4). No proxy container in cluster mode (design; FD business-rules). Exposure: viz + submission API are ClusterIP-only; no LoadBalancer Service and no Ingress of any kind is ever applied (provenance: AKS pods hold private VNet IPs only, observed on fabriek-probe 2026-11-30: node internal IP 10.224.0.4, no external IP; a public surface requires an explicitly created LoadBalancer/Ingress object). Access is kubectl port-forward / SSH tunnel through the Entra-authenticated API server (NFR-Q5). Corporate-network reachability, if the employer peers the cluster VNet with the corporate network, is employer-controlled; outside the corporate network the viz has no path at all. |

The control plane also carries a default-deny ingress NetworkPolicy on `fabriek-system` that allows only same-namespace pods (plan 074).
| Image supply chain (ID-6) | publish-image.yml pushes digest-pinned images to GHCR; az acr import mirrors them into ACR byte-identically (provenance: probe 2, V13); cluster pulls digests with no imagePullSecret after az aks update --attach-acr (provenance: V14, 8.5s pull). Import is a manual per-release runbook step (design; INFRA-Q6). Employer uses its own subscription ACR (design; INFRA-Q5). |
| Compute scaling (ID-7) | API-driven worker autoscaling: the submission API owns the queue and patches the worker Deployment replicas (min 1, cap 30) on pending-run depth; no external metrics stack, no KEDA (design; INFRA-Q7). Cluster autoscaler handles node supply on the employer pool (design; INFRA-Q2). |
| Secrets (ID-8) | Kubernetes secrets behind the existing SecretSpec seam: `from: kubernetes` specs resolve a `<secret-name>/<data-key>` locator from tenant Secrets in `fabriek-system`, while the spec ref name stays the step environment variable. The worker loads the pipeline config from its clone and resolves per step; per-tenant git/GitHub/Teams refs and the LLM API key are resolved at worker runtime and never stored in the run store (design; FR-6.10, FD domain-entities). Key Vault remains a later seam swap (design; NFR-Q3). |
| Retention (ID-9) | Control-plane CronJob runs as `fabriek-retention`, deletes each expired run's directory through its run-data mount, and then deletes the store rows through the API in one idempotent pass; never touches consumer git history (design; FD business-rules). |
| Delivery (ID-10) | Plain versioned YAML manifests in the repo + a small `fabriek cluster apply` CLI path; no terraform, no kustomize (design; INFRA-Q1). |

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
| Retention cron partial failure | Idempotent pass; next run completes the deletions (design) |

## Category applicability (mandatory evaluation)

| Category | Disposition | Justification |
| --- | --- | --- |
| Deployment Environment | Applicable | AKS personal (dev) + employer internal AKS (target); plain YAML delivery (ID-10) |
| Compute | Applicable | Control-plane Deployments + per-run step pods; API-driven autoscale + cluster autoscaler (ID-7) |
| Storage | Applicable | Per-run PVC = the workspace cap (ID-4); API SQLite PVC; no ephemeral reliance |
| Messaging | N/A | Run store doubles as the queue; no broker (design; FD) |
| Networking | Applicable | Deny-all + DNS + allowlist egress per sandbox namespace (ID-5); internal-only exposure |
| Monitoring | N/A | Container logs + audit JSONL + viz views; no metrics stack (design; NFR-Q6) |
| Shared Infrastructure | Applicable | ACR mirror, cluster runtime, deploy runbook shared across runs/tenants; recorded in shared-infrastructure.md |

## Infrastructure Evidence Findings

None. All factual claims carry provenance lines to probe-runbook.md / validated-model.md (V1-V17). Residual assumptions are stated, not hidden: default storage class name is verified at first deploy (design uses the cluster default), and employer-cluster specifics (Azure Policy, custom RBAC, Entra wiring) are out of scope until employer access exists (FD-1 boundary).
