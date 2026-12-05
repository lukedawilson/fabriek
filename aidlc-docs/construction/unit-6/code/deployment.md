# Unit 6 code: deployment and CLI

Files: `src/fabriek/cluster/deploy.py`, `test_auth.py`, `cli.py`,
`submit.py`, `manifests/*.yaml`, `src/fabriek/engine/fanout.py`, tests
`test_cli_cluster.py`, `test_fanout_cluster.py`, `test_cluster_storage.py`.

## Applying the control plane

`fabriek cluster apply` loads and validates the bundled manifests, then creates
each document; on 409 it fetches the existing object and replaces it carrying
its `resourceVersion`, so re-applying is safe. A Service keeps its assigned
`clusterIP`; a PVC is create-only and a requested size/class/access-mode change
fails loud with the backup/recreate/restore instruction. The manifests carry an
engine-image placeholder because the control-plane image is built and imported
at deploy time (ACR digest, or a local tag loaded into kind); `--engine-image`
is required and its value is the one image allowed to be un-pinned. Validation
rejects Ingress, LoadBalancer/NodePort Services, tag-only images elsewhere, and
sandbox namespaces without PSA restricted.

Required inputs:

| Flag | Purpose |
| --- | --- |
| `--engine-image` | control-plane image reference (ACR digest or a kind tag) |
| `--run-data-storage-class` | storage class for the shared run-data claim |
| `--run-data-access-mode` | access mode for the shared run-data claim |
| `--tenant-secret TENANT=SECRET` | repeat per tenant; names only, never values |

There is no provider-specific default for the storage class or access mode. A
class name alone is not evidence of a usable RWX backend: a real RWX apply must
name a class that has passed the bind/two-pod mount probe. Kind uses
`--run-data-storage-class local-path --run-data-access-mode ReadWriteOnce`.
`load_manifests` refuses a missing class or mode before any object is created.

## Static restricted sandbox

`10-rbac.yaml` statically defines the sandbox trust boundary; the control plane
never creates namespaces, ServiceAccounts, Roles, or RoleBindings at run time.

- Namespace `fabriek-sandbox` with `pod-security.kubernetes.io/enforce`,
  `audit`, and `warn` all set to `restricted`.
- ServiceAccount `fabriek-sandbox` with token automount disabled. Every step,
  provision, and transfer pod uses that identity.
- A namespaced `fabriek-worker` Role in `fabriek-sandbox` with only the verbs
  the backend uses for pods, pods/exec, pods/log, PVCs, and NetworkPolicies.
- A namespaced `fabriek-retention` Role in `fabriek-sandbox` with only
  get/list/deletecollection for labelled pods, PVCs, and NetworkPolicies.
- The API autoscale Role and worker pod-deletion-cost Role remain namespaced
  to `fabriek-system` and unchanged in scope.

No worker or retention ClusterRole, ClusterRoleBinding, or broad Secret Role is
deployed. `apply` creates/replaces but does not prune, so the cutover deletes
the legacy `fabriek-worker` ClusterRole/ClusterRoleBinding,
`fabriek-secrets-read` Role/RoleBinding in `fabriek-system`, and
`fabriek-retention` ClusterRole/ClusterRoleBinding explicitly, then verifies
those exact objects are absent before restoring workloads.

## Tenant Secret map

`--tenant-secret TENANT=SECRET` emits a non-sensitive ConfigMap
`fabriek-tenant-map` (JSON names only) and one deterministic
`fabriek-tenant-secrets` Role in `fabriek-system`. The Role has `get` only and
`resourceNames` equal to the explicit Secret-name union; with no mappings it
carries `rules: []`. A same-named RoleBinding binds that Role to the worker
ServiceAccount `fabriek-worker`. Re-applying replaces the same Role,
RoleBinding, and ConfigMap so removed mappings leave no stale privilege.

`TenantSecretMap` rejects duplicate tenants, a Secret mapped to more than one
tenant, an invalid Kubernetes name, and an explicit control-plane token
Secret. `run_cluster_apply` converts those validation failures into one
`fabriek: ...` line (exit 1), never a traceback. The canonical map JSON is
hashed into the `fabriek.io/tenant-map-hash` annotation on both the API and
worker pod templates, so adding, removing, or changing a mapping rolls both
Deployments. API and worker consume the map through `FABRIEK_TENANT_MAP`; neither
uses `envFrom` against a tenant Secret bundle.

## Run resource lifecycle

`K8sBackendConfig.namespace` is always the fixed `fabriek-sandbox`; a submitted
namespace is never honoured. The per-run PVC is `workspace-<run_id>`, the
NetworkPolicy is `fabriek-<run_id>`, and every resource and pod template keeps
the `fabriek.io/run-id` label. Worker preparation is PVC then NetworkPolicy;
there is no runtime Namespace/ServiceAccount/RBAC write.

Retention calls the namespaced delete-collection methods with the exact
`fabriek.io/run-id=<run_id>` selector, pods first then PVCs and NetworkPolicies,
then polls those three lists to empty within a bounded timeout. A 401, 403,
5xx, timeout, or residual resource is a loud failure; only a real individual
404 for an already-absent resource is benign.

## Other CLI and runtime facts

- `fabriek cluster test-auth` creates a namespace, service account, namespaced
  Role/RoleBinding, requests a TokenRequest token, and prints a single-line
  base64 kubeconfig for `FABRIEK_KUBECONFIG_B64`. It never mints the production
  worker identity.
- `fabriek cluster viz` serves the central views over a run store locally. The
  deployed viz builds a per-request `RunApiStore(ApiClient(..., token=<viewer
  token>))`, so every read carries the authenticated viewer's bearer token; no
  shared service viewer token exists.
- `fabriek cluster retention` honours `--api-token` (explicit flag wins over
  the environment), and `--api-url` selects the API path while `--store`
  selects the direct-store path. It retains a store row after any Kubernetes or
  workspace cleanup failure. `--mark-legacy-retired RUN_ID` is an operator-only
  direct-store command for explicitly named, verified legacy runs; there is no
  public API route for that marker.
- The orchestrator gains `--cluster`: with tenant, owner, and API URL it
  submits one run per collected entry to the submission API and creates no
  local worktrees. Local fanout is unchanged. Every submission carries
  `overrides.submission_version = 1`, the repo-relative `pipeline_relpath`, and
  the loader entry label as its subject; `--max-attempts` rides in the shared
  overrides.
- Expected submission failures (outside/untracked/modified pipeline, missing
  tenant/owner/author/origin, env-only LLM) surface as one `fabriek: ...` line
  and exit 2 through `FanoutUsageError`; HTTP failures and programming errors
  are not swallowed.
- Manifests cover `fabriek-system`: the API with the store PVC (API only), the
  workers, viz, and retention CronJob sharing the run-data PVC, the split
  ServiceAccounts and least-privilege Roles, the tenant map, and the mapped
  Secret Role/Binding.
- The submission payload carries `git_sha`, the git author identity, and the
  git/GitHub/Teams secret refs inside `overrides`. `build_submissions` fails
  loud when a required ref or the author is absent; the CLI supplies
  `--git-author-name/--git-author-email` (or `FABRIEK_GIT_AUTHOR_*`).
- `pyproject.toml` gains the optional `[cloud]` extra pinning
  `kubernetes==36.0.3`.
- The viz Deployment uses `strategy: Recreate` because viewer sessions live in
  an in-memory `SessionMap`; a Recreate rollout briefly removes the viz endpoint
  and invalidates every session, so browsers must log in again. A rolling surge
  would otherwise run two pods with different, unusable session maps. Existing
  bearer-token cookies from before the upgrade are not valid session ids and
  redirect to `/login` once.
- The submission API Deployment uses `strategy: Recreate` (SQLite has one
  writer). `ApiClient._request` retries bounded transport failures: a
  never-sent failure retries any method with about 20s of doubling backoff,
  while a reset retries only reads. Mutating callers reconcile by re-reading
  the run or step, so a retry never duplicates a row.
- `--cluster --dry-run` builds the same submissions a real dispatch would and
  prints one line per entry without any HTTP. `repo_url` (https only),
  `git_ref`, and `overrides["git_sha"]` are validated at submission and again
  before git; a detached checkout uses `--detach --end-of-options`.

## Preserve-everything cutover

The cutover keeps every stored run row, step/event, verdict, attempt,
timestamp, tenant/owner field, log, audit file, clone, artifact, and old state.
Legacy executions become read-only history; they are never resumed under the
new trust model. Run it in order:

1. Suspend the retention CronJob and scale retention to zero before any
   inventory, so the nightly pass cannot delete a legacy namespace (and its
   workspace PVC) or store row mid-archival. Record any rows the prior pass
   already deleted by run id as deleted-before-cutover. Stop new submissions
   and prevent new step execution.
2. Inventory every legacy row's `state_dir`, worker, namespace, workspace PVC,
   and remaining pods. Let in-flight runs finish, or cancel them and wait for
   their pods to stop. Archive every legacy workspace PVC and every remaining
   pod log (including tails absent from run-data). While the owning worker pod
   still exists, copy each external/absolute legacy `state_dir` into preserved
   run-data under a per-run migration path with its original path recorded as
   provenance; an unreachable state directory blocks cutover.
3. Scale API, workers, retention, and viz to zero. Take a consistent SQLite
   backup and a full run-data backup (including every PVC/log/external-state
   archive, hidden file, and old in-clone state). Export canonical JSON for
   every `runs`, `steps`, and `events` row (sorted keys, explicit array order).
   Restore into scratch storage and compare every field, plus the per-run file
   manifest and checksums. Keep the verified backup until acceptance.
4. Enumerate every legacy `fabriek-run-<run_id>` namespace from the preserved
   rows. After the scratch restore is proven, delete those namespaces but not
   their run-data directories; verify absence and record each PV's disposition
   only after its archive is verified. With the API still down, run
   `fabriek cluster retention --store <db> --mark-legacy-retired <run_id> ...`
   to record `overrides.legacy_resources_retired = true` for each verified run.
   Namespace absence alone is insufficient; the marker requires the PV,
   PVC/log, and external-state archive checks too.
5. Recreate the existing classless run-data PVC with the explicitly chosen
   class only after the full backup and scratch restore pass; restore every
   byte and repeat the manifest/checksum and SQLite-read checks. Never delete
   run directories or recreate an empty store.
6. Delete the legacy `fabriek-worker`, `fabriek-secrets-read`, and
   `fabriek-retention` RBAC objects and verify they are absent.
7. Apply the new static namespace/RBAC and deployment manifests, restore the
   workloads, and verify every preserved run and its steps, events, logs,
   audit, artifacts, and ownership fields remains readable. A legacy row's
   in-clone state file may already have been removed by sync-back; record that
   absence with sync-back provenance instead of asserting readability.

## Verification commands

```bash
fabriek cluster apply --dry-run \
  --engine-image fabriek-engine:test \
  --run-data-storage-class local-path \
  --run-data-access-mode ReadWriteOnce \
  --tenant-secret alpha=tenant-alpha

fabriek cluster apply --engine-image fabriek-engine:test \
  --run-data-storage-class local-path \
  --run-data-access-mode ReadWriteOnce \
  --tenant-secret alpha=tenant-alpha

kubectl -n fabriek-system get configmap fabriek-tenant-map -o jsonpath='{.data.map}'
kubectl -n fabriek-sandbox get role,rolebinding
kubectl get clusterrole,clusterrolebinding | grep fabriek || true
```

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
