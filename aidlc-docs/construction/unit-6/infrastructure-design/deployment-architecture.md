# Unit 6 Deployment Architecture - cloud-native control plane

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

## Environments

| Environment | Cluster | Purpose |
| --- | --- | --- |
| dev | Personal AKS free tier (fabriek-probe, eastus, v1.36.5, Azure NPM, D2s_v4 x1) | development, integration tests, EXTSRF probes |
| target | Employer internal AKS (user pool 4 vCPU/16GB-class, cluster autoscaler) | first-slice self-loop runs |

Both clusters run the same manifests; the only per-cluster differences are the ACR attachment and the node pool (design; INFRA-Q2).

## Network visibility model

- Pods hold private VNet IPs only. On AKS there is no path to a pod from the public internet unless a LoadBalancer Service or an Ingress is explicitly created (observed on fabriek-probe 2026-11-30: node internal IP 10.224.0.4, no external IP).
- The manifests contain no LoadBalancer Service and no Ingress, for any component, ever. Viz and the submission API are ClusterIP-only (ID-5).
- A default-deny ingress NetworkPolicy on `fabriek-system` admits only same-namespace pods, so the control plane is reachable pod-to-pod only from within the namespace; `kubectl port-forward` remains the operator path.
- Access from a laptop is kubectl port-forward / SSH tunnel through the Entra-authenticated API server (NFR-Q5).
- Corporate-network visibility, where desired, comes from the employer peering the cluster VNet with the corporate network. That is employer-controlled infrastructure, not a manifest concern; adding a public surface later is a design change requiring a new unit, not a manifest edit.

## Component map

Control-plane namespace (`fabriek-system`):

| Component | Kind | Notes |
| --- | --- | --- |
| submission-api | Deployment + Service | stdlib ThreadingHTTPServer; owns SQLite; patches worker replicas (ID-7); runs as `fabriek-control-plane` |
| run-store | PVC 5Gi `ReadWriteOnce` + SQLite file | mounted only by the API (ID-4); the API is the only writer |
| run-data | PVC `ReadWriteMany` | clones, workspace exports, audit JSONL, and logs; workers rw, viz ro, retention rw |
| workers | Deployment (min 1, cap 30 via API-driven autoscaling) | drives the existing engine loop with K8sBackend (ID-7); runs as `fabriek-worker` |
| viz | Deployment + Service | central landing page + per-run views + reporting; internal-only (ID-5); default SA with token off, reads through the API and run-data ro |
| retention | CronJob | idempotent per-run cleanup (ID-9); runs as `fabriek-retention` with its API token |
| control-plane ingress | NetworkPolicy | default-deny ingress + same-namespace allow (plan 074) |
| identity split | ServiceAccounts + Roles | `fabriek-worker` (provisioning ClusterRole, no cluster-wide Secrets), `fabriek-secrets-read` (namespaced Secret get/list for the worker), `fabriek-control-plane` (deployments and deployments/scale), `fabriek-retention` (namespaces get/delete) (ID-3) |
| sandbox role | Role + RoleBinding | pods/jobs/PVCs/configmaps/logs/exec, NO Secrets; written into each sandbox namespace by the worker and replaced on every provision (ID-3) |

Per-run sandbox namespace (created at run time by the control plane):

| Component | Kind | Notes |
| --- | --- | --- |
| sandbox namespace | Namespace | labels: tenant id, owner id, PSA enforce=restricted (ID-2) |
| workspace PVC | PVC ~50Gi | the workspace cap (ID-4) |
| step pods | Pod (per step) | digest-pinned images, runAsNonRoot, seccomp, dropped capabilities (ID-6 + probe 4) |
| network policy | NetworkPolicy | deny-all + DNS UDP+TCP 53 + allowlist (ID-5) |

## Bootstrap order

0. Fresh-install cutover on an existing cluster: delete `runs.sqlite` (with its
   `-wal`/`-shm` files) and `/var/lib/fabriek/cluster` from the old claim before
   the first apply. The volume split and the v1 store schema are not migrated in
   place; the probe cluster carries no production data.
1. Create `fabriek-system` namespace (manifest).
2. Apply RBAC: the `fabriek-worker`, `fabriek-control-plane`, and
   `fabriek-retention` ServiceAccounts; the worker provisioning ClusterRole; the
   `fabriek-secrets-read` Role; the API autoscale Role; the retention namespace
   ClusterRole and bindings.
3. Create the four token Secrets, one `kubectl create secret generic` per Secret:
   `fabriek-viewer-tokens` (key `tokens`, mounted as `FABRIEK_API_TOKENS` in the API and the viz),
   `fabriek-system-tokens` (key `tokens`, mounted as `FABRIEK_SYSTEM_TOKENS` in the API only),
   `fabriek-worker-token` (key `token`, mounted as `FABRIEK_API_TOKEN` in workers), and
   `fabriek-retention-token` (key `token`, mounted as `FABRIEK_API_TOKEN` in retention).
   The single-token Secrets must hold a token that also appears in
   `fabriek-system-tokens` with the matching role and tenant: the API authenticates
   the worker and retention requests against its merged map, so a token present only
   in `fabriek-worker-token` or `fabriek-retention-token` produces a 401 loop. Create
   the system map first, then copy one worker entry and one retention entry into
   their single-token Secrets.
   No control-plane container starts without its Secret; a missing one fails loudly
   as `CreateContainerConfigError`.
4. Apply the 5Gi `ReadWriteOnce` store PVC (API only) and the `ReadWriteMany`
   run-data PVC; the API Deployment; the workers Deployment (replicas 1); the viz
   Deployment; the retention CronJob. `fabriek cluster apply` is create-or-replace,
   so re-applying is safe; a PVC is create-only and a requested size change fails
   loud with the delete instruction.
5. Attach ACR: `az aks update --attach-acr` (or equivalent for the employer ACR) (provenance: V14).
6. Store secrets: LLM API key, per-tenant git/GitHub/Teams refs (ID-8).
7. For kind, apply with `--run-data-access-mode ReadWriteOnce` (local-path is
   `ReadWriteOnce` on one node); production renders `ReadWriteMany`. If the
   employer AKS has no `ReadWriteMany` Azure Files class, the fallback is a
   single-node control plane recorded as a deviation.

## Deploy runbook (per release)

1. `az login` and `az aks get-credentials` for the target cluster.
2. Import the new digests: `az acr import` per published image, then compare the imported manifest digest against the GHCR digest (must be byte-identical; provenance: V13).
3. Build and import the control-plane image (`Dockerfile.engine`), then run
   `fabriek cluster apply --engine-image <acr>/fabriek-engine@sha256:<digest>`.
   The manifests carry a placeholder; the flag is required, and for kind a
   local tag (`fabriek-engine:test`) is the throwaway build.
4. Verify: submission API health endpoint, one smoke run end-to-end, viz reachable via port-forward.
5. Park the dev cluster with `az aks stop --no-wait` when probes are done.

## Scaling configuration

- Workers: API-driven, min 1, cap 30, step up on pending-run depth, step down on idle (design; INFRA-Q7).
- Employer node pool: cluster autoscaler, 4 vCPU/16GB-class nodes (design; INFRA-Q2). Concurrency target 20-30 runs; per-run isolation means step pods are the horizontal unit.
- Storage growth: one ~50Gi PVC per run; retention cron reclaims (ID-9).
- Control-plane volumes: the store claim is fixed at 5Gi and single-writer; the
  run-data claim grows with retained runs and is reclaimed through retention.

## Rollback

- Manifests are versioned; rollback = apply the previous manifest set. Workspace PVCs of finished runs are deleted by retention; an in-flight run fails loud and resubmits. The run store is append-only; no destructive schema changes without the backward-compat delete/recreate instruction (repo rule).

## Cost notes (dev environment)

Free-tier cluster management is $0; the D2s_v4 node bills ~$0.10/hr only while running; the OS disk and any PVC disks bill while parked; ACR Basic ~$5/month (provenance: probe-session pricing checks, 2026-11). Stop the cluster between probe sessions.


## Hardening (plan 078)

- The control-plane image runs as uid/gid 1000 (pinned base digest,
  `HOME=/home/fabriek`, `USER 1000`); every control-plane pod sets
  `securityContext.fsGroup: 1000`. Before the first non-root apply the operator
  scales the four workloads to zero, deletes the root-owned store file plus its
  WAL/SHM siblings from the run-store PVC, and deletes the root-owned
  `cluster/` directory from the run-data PVC.
- The submission API is `Recreate` (single SQLite writer). Workers and the
  shared `ApiClient` retry never-sent transport failures and reconcile a reset
  on a mutating call by re-reading, never by replaying a POST.
- A leasing worker annotates its own pod with a high
  `controller.kubernetes.io/pod-deletion-cost` (via
  `FABRIEK_POD_NAMESPACE` and a namespaced pods get/patch Role) and clears it
  to `0` on release; the hint is advisory and lease fencing stays the
  correctness backstop.
- Retention cleanup builds its backend with `strict=False`, so a run whose
  submitter set an out-of-workspace `audit_path` is still deleted. A shared
  namespace (`manage_namespace: false`) is never deleted by retention.
- Test processes that run against a real cluster use `FABRIEK_TEST_NAMESPACE`
  to name an operator-prepared namespace (the namespaced minted Role cannot
  create or delete the cluster-scoped Namespace). When it is unset, the tests
  create and delete their own namespace.
