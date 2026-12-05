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

Both clusters run the same manifests; the only per-cluster differences are the
ACR attachment, the node pool, and the explicit run-data storage class and
access mode chosen at apply time (design; INFRA-Q2).

## Network visibility model

- Pods hold private VNet IPs only. On AKS there is no path to a pod from the
  public internet unless a LoadBalancer Service or an Ingress is explicitly
  created (observed on fabriek-probe 2026-11-30: node internal IP 10.224.0.4, no external IP).
- The manifests contain no LoadBalancer Service and no Ingress, for any
  component, ever. Viz and the submission API are ClusterIP-only (ID-5).
- A default-deny ingress NetworkPolicy on `fabriek-system` admits only
  same-namespace pods, so the control plane is reachable pod-to-pod only from
  within the namespace; `kubectl port-forward` remains the operator path.
- Access from a laptop is kubectl port-forward / SSH tunnel through the
  Entra-authenticated API server (NFR-Q5).
- Corporate-network visibility, where desired, comes from the employer peering
  the cluster VNet with the corporate network. That is employer-controlled
  infrastructure, not a manifest concern; adding a public surface later is a
  design change requiring a new unit, not a manifest edit.

## Component map

Control-plane namespace (`fabriek-system`):

| Component | Kind | Notes |
| --- | --- | --- |
| submission-api | Deployment + Service | stdlib ThreadingHTTPServer; owns SQLite; patches worker replicas (ID-7); runs as `fabriek-control-plane` |
| run-store | PVC 5Gi `ReadWriteOnce` + SQLite file | mounted only by the API (ID-4); the API is the only writer |
| run-data | PVC with explicit storage class and access mode | clones, workspace exports, audit JSONL, and logs; workers rw, viz ro, retention rw; the class and mode are required apply inputs |
| workers | Deployment (min 1, cap 30 via API-driven autoscaling) | drives the existing engine loop with K8sBackend (ID-7); runs as `fabriek-worker` |
| viz | Deployment + Service | central landing page + per-run views + reporting; internal-only (ID-5); default SA with token off, reads through the API and run-data ro |
| retention | CronJob | idempotent per-run cleanup (ID-9); runs as `fabriek-retention` with its API token |
| control-plane ingress | NetworkPolicy | default-deny ingress + same-namespace allow (plan 074) |
| identity split | ServiceAccounts + Roles | `fabriek-worker` (namespaced sandbox Role), `fabriek-retention` (namespaced labelled cleanup Role), `fabriek-control-plane` (deployments and deployments/scale) (ID-3) |
| tenant map | ConfigMap + Role + RoleBinding | `fabriek-tenant-map` holds names only; `fabriek-tenant-secrets` grants `get` on the exact mapped Secret names and binds to `fabriek-worker` |

Shared sandbox namespace (`fabriek-sandbox`, statically provisioned):

| Component | Kind | Notes |
| --- | --- | --- |
| sandbox namespace | Namespace | PSA enforce/audit/warn all `restricted` (ID-2) |
| sandbox ServiceAccount | ServiceAccount | `fabriek-sandbox`, token automount disabled; every step, provision, and transfer pod uses it |
| worker Role | Role + RoleBinding | pods, pods/exec, pods/log, PVCs, NetworkPolicies only; no Secrets, Namespaces, ServiceAccounts, RBAC, ConfigMaps, or Jobs |
| retention Role | Role + RoleBinding | get/list/deletecollection for labelled pods, PVCs, and NetworkPolicies only |
| per-run workspace | PVC `workspace-<run_id>` | one per run, labelled `fabriek.io/run-id` |
| per-run policy | NetworkPolicy `fabriek-<run_id>` | deny-all + DNS UDP/TCP 53 + allowlist; same-run pod selector only |
| step pods | Pod (per step) | digest-pinned images, runAsNonRoot, seccomp, dropped capabilities (ID-6 + probe 4) |

The control plane never creates a Namespace, ServiceAccount, Role, or
RoleBinding at run time. A submitted namespace or privileged path override is
rejected at the API and again by the worker.

## Bootstrap order

0. Preserve-everything cutover first: suspend the retention CronJob and scale
   retention to zero before inventory, stop new submissions and step execution,
   archive every legacy workspace PVC, pod log, and external/absolute
   `state_dir`, then quiesce API/workers/retention/viz. Take a consistent
   SQLite backup plus a complete run-data backup, export canonical JSON for
   every `runs`, `steps`, and `events` row, restore into scratch storage, and
   compare every field, manifest, and checksum. Only then may legacy namespaces
   be deleted and the legacy rows marked through the operator direct-store
   command. See `code/deployment.md` for the ordered checklist.
1. Create `fabriek-system` and the static `fabriek-sandbox` namespaces
   (manifest).
2. Apply RBAC: the `fabriek-control-plane`, `fabriek-worker`,
   `fabriek-retention`, and `fabriek-sandbox` ServiceAccounts; the namespaced
   worker and retention Roles in `fabriek-sandbox`; the API autoscale Role; the
   worker pod-deletion-cost Role; and the `fabriek-tenant-secrets` Role/Binding
   in `fabriek-system`. No worker or retention ClusterRole is deployed.
3. Create the control-plane token Secrets, one `kubectl create secret generic`
   per Secret:
   `fabriek-viewer-tokens` (key `tokens`, mounted as `FABRIEK_API_TOKENS` in the API and the viz),
   `fabriek-system-tokens` (key `tokens`, mounted as `FABRIEK_SYSTEM_TOKENS` in the API only),
   `fabriek-worker-token` (key `token`, mounted as `FABRIEK_API_TOKEN` in workers), and
   `fabriek-retention-token` (key `token`, mounted as `FABRIEK_API_TOKEN` in retention).
   The single-token Secrets must hold a token that also appears in
   `fabriek-system-tokens` with the matching role and tenant: the API authenticates
   the worker and retention requests against its merged map, so a token present only
   in `fabriek-worker-token` or `fabriek-retention-token` produces a 401 loop. Create
   the system map first, then copy one worker entry and one retention entry into
   their single-token Secrets. No component receives every tenant Secret through
   `envFrom`; only `FABRIEK_TENANT_MAP` (names only) reaches the API and workers.
   No control-plane container starts without its Secret; a missing one fails loudly
   as `CreateContainerConfigError`.
4. Create one labelled Kubernetes Secret per tenant (for example `tenant-alpha`
   with `fabriek.io/tenant-id=alpha`) holding only that tenant's keys, and pass
   `--tenant-secret TENANT=SECRET` for each mapping. The map is emitted as the
   `fabriek-tenant-map` ConfigMap and the mapped-secret Role; its canonical hash
   rolls both the API and worker pod templates on any change.
5. Apply the 5Gi `ReadWriteOnce` store PVC (API only), the explicit-class
   run-data PVC, the API Deployment, the workers Deployment (replicas 1), the
   viz Deployment, and the retention CronJob. `fabriek cluster apply` is
   create-or-replace, so re-applying is safe; a PVC is create-only and a
   requested size/class/access-mode change fails loud with the
   backup/recreate/restore instruction.
6. Attach ACR: `az aks update --attach-acr` (or equivalent for the employer ACR) (provenance: V14).
7. For kind, apply with `--run-data-storage-class local-path` and
   `--run-data-access-mode ReadWriteOnce`. A real RWX rollout requires a class
   that has passed the bind/two-pod mount probe; no provider-specific class is
   selected by this design.

## Deploy runbook (per release)

1. `az login` and `az aks get-credentials` for the target cluster.
2. Import the new digests: `az acr import` per published image, then compare the imported manifest digest against the GHCR digest (must be byte-identical; provenance: V13).
3. Build and import the control-plane image (`Dockerfile.engine`), then run
   `fabriek cluster apply --engine-image <acr>/fabriek-engine@sha256:<digest> --run-data-storage-class <class> --run-data-access-mode <mode> --tenant-secret <tenant>=<secret> ...`.
   The manifests carry a placeholder; the flags are required, and for kind a
   local tag (`fabriek-engine:test`) is the throwaway build.
4. If the release changes the tenant map, confirm both the API and worker pod
   templates rolled to the new `fabriek.io/tenant-map-hash`.
5. Verify: submission API health endpoint, one smoke run end-to-end, viz
   reachable via port-forward, and the live negative checks in the runbook.
6. Park the dev cluster with `az aks stop --no-wait` when probes are done.

## Scaling configuration

- Workers: API-driven, min 1, cap 30, step up on pending-run depth, step down on idle (design; INFRA-Q7).
- Employer node pool: cluster autoscaler, 4 vCPU/16GB-class nodes (design; INFRA-Q2). Concurrency target 20-30 runs; per-run isolation means step pods are the horizontal unit.
- Storage growth: one per-run PVC; retention cron reclaims labelled resources (ID-9).
- Control-plane volumes: the store claim is fixed at 5Gi and single-writer; the
  run-data claim grows with retained runs and is reclaimed through retention.

## Rollback

- Manifests are versioned; rollback = apply the previous manifest set. Per-run
  PVCs and NetworkPolicies of finished runs are deleted by the labelled
  retention pass; an in-flight run fails loud and resubmits. The run store is
  append-only; no destructive schema changes without the backward-compat
  delete/recreate instruction (repo rule).

## Cost notes (dev environment)

Free-tier cluster management is $0; the D2s_v4 node bills ~$0.10/hr only while running; the OS disk and any PVC disks bill while parked; ACR Basic ~$5/month (provenance: probe-session pricing checks, 2026-11). Stop the cluster between probe sessions.

## Hardening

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
  `controller.kubernetes.io/pod-deletion-cost` (via `FABRIEK_POD_NAMESPACE` and
  a namespaced pods get/patch Role) and clears it to `0` on release; the hint
  is advisory and lease fencing stays the correctness backstop.
- The deployed viz builds a request-scoped `RunApiStore(ApiClient(...,
  token=<viewer token>))` from the authenticated identity, so every API read
  carries that viewer's bearer token and the API remains the owner-scope
  authority. Unauthenticated routes (login, logout, static assets, health)
  never create an API client or require a service token.
- Test processes that run against a real cluster use `FABRIEK_TEST_NAMESPACE`
  to name an operator-prepared namespace. When it is unset, the tests create
  and delete their own namespace. The test-auth identity writes only the
  resources it needs and never production RBAC.

## Cluster egress trust boundary (current)

Cluster submissions do not carry egress authority. A submission selects exactly
one operator-published, hostname-based egress profile for the whole run; every
step that declares `egress:` must name the same profile, and a step with no
`egress:` inherits the run profile. A submission cannot supply classes,
presets, targets, raw hosts, ports, IPs, or CIDRs. Local execution keeps its
existing class, preset, target, and built-in profile behavior.

Ownership:
- The submission API owns the per-run NetworkPolicy. It creates exactly one
  policy, `fabriek-run-<hash(run_id)>` in `fabriek-sandbox`, labeled
  `fabriek.io/run-id` and `app.kubernetes.io/managed-by=fabriek-api`, before
  storing the run row, and deletes it before the row on the API delete path.
  Startup reconciles managed policies against store rows and deletes orphans.
- The worker, retention, and test-auth identities have no NetworkPolicy verbs.
  `fabriek-control-plane` gets a namespaced Role in `fabriek-sandbox` with
  create, get, list, delete, and deletecollection only.
- Retention deletes pods and PVCs through the API path and never deletes a
  NetworkPolicy directly.

Proxy namespace and stack:
- Step proxies and the worker proxy live in the static PSA-restricted
  `fabriek-egress` namespace with a token-free ServiceAccount.
- One entry in the operator profile file generates one proxy ConfigMap, one
  Deployment, one headless Service on 3128, and one proxy NetworkPolicy. Proxy
  pods carry `app.kubernetes.io/name=fabriek-egress-proxy` plus the profile
  label; step pods carry only the profile label and never match a proxy policy.
- The worker proxy `fabriek-worker-egress` uses `--allow-public` and a distinct
  name label; its NetworkPolicy allows ingress only from worker pods. The
  worker receives uppercase and lowercase proxy variables and NO_PROXY entries,
  and its generated egress NetworkPolicy allows only DNS, the submission API
  Service, the Kubernetes API Service, and the worker proxy. A client that
  ignores the proxy variables fails closed.
- Proxies are `Recreate`, use an exec loopback readiness probe, run non-root
  read-only with all capabilities dropped and `seccompProfile: RuntimeDefault`.

Apply order and default-deny:
- The static `16-sandbox-egress-deny.yaml` sorts after
  `15-control-plane-ingress.yaml` and before the workload manifests, so a
  normal apply creates the sandbox default-deny before any workload.
- `fabriek cluster apply --egress-profile-file` creates the namespace, config,
  profile config maps, proxy Deployments, Services, and proxy NetworkPolicies;
  waits for proxy readiness (updated replicas available); applies the static
  deny and worker egress policy; then rolls the API and worker and waits.
  Omitting the profile file means an empty profile set and no step proxy stack;
  a supplied file must contain at least one profile.
- Removal is explicit: freeze submissions through maintenance mode, drain or
  cancel active runs, verify no active run or pod uses the profile, remove it
  from the file and apply, delete the old stack, verify absence.

Version and cutover:
- `CURRENT_SUBMISSION_VERSION = 2`; the exact current predicate is
  `submission_version == 2`. Absent, version 1, and unknown future versions are
  read-only history and are never claimed by a version-2 worker; the queue
  claim returns `{"run": null}`, not 409.
- Cutover: enter maintenance mode (reject new submissions, keep serving
  claims, state, heartbeats, cancels, and reads), drain or cancel v1 runs, stop
  API/workers/retention, archive v1 pods/PVCs/workspaces and external state
  with capacity and checksum proof under
  `FABRIEK_CLUSTER_WORKSPACES/legacy-archive/<run_id>/`, delete v1 pods, PVCs,
  and worker-created NetworkPolicies by label and verify absence, run the
  one-off retirement Job to set `legacy_resources_retired=true`, then apply v2
  and start the API and workers.

Audit dependency:
- Proxy `--events -` writes JSONL to stdout and retains a bounded in-memory
  list (1024 events). Durable proxy-log retention is a deployment logging
  concern, not a claimed per-run audit stream.
