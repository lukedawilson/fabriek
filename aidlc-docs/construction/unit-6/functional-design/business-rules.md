# Unit-6 Functional Design - Business Rules

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Each rule names the probe or requirement fact it rests on.

## Run state transitions

- SUBMITTED -> CLONING -> PROVISIONING -> READY -> RUNNING -> (SYNC-BACK -> COMMIT)
  -> COMPLETED | FAILED | CANCELLED. CLONING, PROVISIONING, RUNNING, and SYNC-BACK
  may each end in FAILED.
- A transition table rejects a move out of a terminal state (COMPLETED, FAILED,
  CANCELLED) and rejects a backwards or skipped move. Cancel and failure are legal
  from every non-terminal state, and a same-state write is legal because
  re-adoption appends a resume event.
- A run is CANCELLED only by an explicit cancel request (client or retention).
- The run store is append-only for step results; a state transition never rewrites
  a previous state.

## Leasing (worker adoption, NFR-6.4)

- A worker claims a run by writing a lease (worker id + heartbeat timestamp) plus a
  fencing token stored on the run, when the run is non-terminal and its lease is
  expired or absent.
- Heartbeat interval: 10s; lease expiry: 30s. If a worker dies, the lease expires
  and another worker re-adopts within at most 30s.
- Every non-terminal heartbeat, step record, and transition presents the fencing
  token; a stale token is a 409. Only the API cancel route is exempt. A worker
  failure transition presents the token too, so a stale worker cannot mark a
  re-adopted run FAILED.
- Re-adoption resumes from the last completed step recorded in the run store; an
  in-flight step pod's results are discarded and the step re-runs. Re-adoption
  keeps the existing workspace PVC and does not re-export the clone, which would
  discard the run's step edits.

## Namespace and RBAC rules (probe 4: V8-V11)

- Grants are split by identity. `fabriek-worker` (the workers Deployment) is the
  only cluster-scoped workload identity: a provisioning ClusterRole grants
  namespaces get/create, serviceaccounts, roles/rolebindings get/list/create/update
  (replace needs update), pods/jobs/PVCs/configmaps get/list/watch/create/delete,
  `pods/exec` create, `pods/log` get, and networkpolicies
  create/get/list/watch/update/patch, and NO Secrets. The worker creates the
  sandbox Role, so the ClusterRole carries every verb that Role needs (a Role
  cannot grant more than its creator holds).
- A namespaced `fabriek-secrets-read` Role in `fabriek-system` binds Secret
  get/list to `fabriek-worker`; this is the only Secret access and it is not
  cluster-wide.
- `fabriek-control-plane` (the submission API) is namespaced: a Role allows
  `deployments` and `deployments/scale` get/patch/update in `fabriek-system` for
  API-driven autoscale. The viz runs as the default ServiceAccount with
  `automountServiceAccountToken: false`.
- `fabriek-retention` is a dedicated ServiceAccount with its token automounted and
  a ClusterRole for namespaces get/delete, because cleanup deletes sandbox
  namespaces. The FD rule that the worker holds no cluster-scoped grants is
  amended accordingly: the worker is the only cluster-scoped workload identity, it
  holds no cluster-wide Secret read, and cluster-wide `pods/exec` is the deliberate
  cost of exporting and importing sandbox workspaces.
- The sandbox Role grants pods/jobs/PVCs/configmaps/logs/exec and NO Secrets;
  `ensure_rbac` reconciles (replaces) that Role on every provision, so a re-adopted
  namespace loses any old Secrets grant.
- Every sandbox namespace created by the control plane MUST carry the label
  pod-security.kubernetes.io/enforce=restricted (probe 4 spike: on default AKS,
  RBAC alone does not stop a namespace-empowered SA from running a privileged pod).
- The K8sBackend MUST set on every step pod: runAsNonRoot=true, runAsUser=1000,
  seccompProfile RuntimeDefault, allowPrivilegeEscalation=false, capabilities drop
  ALL. The K8sBackend never emits privileged or hostPath volumes.

## Egress allowlist rules (probe 1: V1-V4)

- Every sandbox namespace gets a deny-all NetworkPolicy (podSelector matching the
  run's pods, policyTypes Ingress+Egress, no rules).
- DNS egress MUST allow UDP 53 AND TCP 53 to the kube-system pods labeled
  k8s-app=kube-dns. Probe 1: omitting either blocks resolution entirely.
- The pipeline's egress policy (engine/egress_policy.py) renders into ipBlock CIDR
  egress rules; pod-to-pod step communication, where the pipeline allows it, renders
  into podSelector rules.
- The allowlist model is: deny all, allow DNS to kube-dns, allow podSelector
  internal, allow ipBlock CIDRs from the egress policy. No proxy container exists
  in cluster mode.

## Workspace storage rules (probe 3: V5-V7; FD-4)

- The run workspace lives on a per-run PVC whose size comes from the pipeline
  config with a default of ~50Gi, overridable per pipeline (FD-4).
- The PVC's provisioned size IS the workspace cap. The K8sBackend never relies on
  emptyDir sizeLimit or pod ephemeral-storage limits for enforcement: probe 3
  showed both are not reliably enforced on this AKS cluster.
- The venv from the provision phase lives on the same PVC; step pods mount it
  read-write with fsGroup so files are writable by uid 1000.
- The control plane splits storage into two claims. `fabriek-run-store` stays a 5Gi
  `ReadWriteOnce` claim mounted only by the API (SQLite over a network filesystem
  is unsafe). `fabriek-run-data` is `ReadWriteMany` for clones, workspace exports,
  audit JSONL, and logs: workers read-write, viz read-only, retention read-write.
  The PVC carries `__RUN_DATA_ACCESS_MODE__`; kind applies `ReadWriteOnce` on its
  single node and production renders `ReadWriteMany`.

## Image rules (probe 2: V13-V14; NFR-6.5)

- Step pods reference the same digest-pinned GHCR images as local mode. Digest
  references are mandatory (tag-only references are rejected by the K8sBackend).
- The cluster pulls via attach-acr or equivalent registry identity; no
  imagePullSecret in step pod specs (probe 2 confirmed digest pulls work without
  one after az aks update --attach-acr).
- ACR import preserves digests byte-identically (V13), so a mirrored registry can
  serve the exact same references.

## Tenant scoping rules

## Pull request and report rules (FR-6.12, cluster mode only)

- PR and report steps run in cluster mode only; the local path ends at the
  pushed branch (NFR-6.1).
- One PR per branch: the worker looks up an existing PR for the branch and
  appends a comment per run instead of creating a second PR.
- The report comment carries: run summary (pipeline, ref, duration), per-step
  verdicts, QA outcomes, outstanding questions/issues, and a link to the
  per-run viz view.
- The tenant PAT must cover the consumer repo (contents) plus pull-request
  comment scopes; a PAT lacking pull-request scope is a loud configuration
  error at the PR step.
- PR or comment failures are loud and fail the run; the branch and commit
  already pushed are left intact (reporting the failure is the run's job,
  not rolling anything back).
- Report content is generated from the run store + audit JSONL + gate
  verdicts; the same sources feed the central viz reporting view.

## Notification rules (FR-6.13, cluster mode only)

- Notifications fire on run completed, run failed, and gate waiting-for-review;
  cluster mode only, first slice (local mode sends nothing).
- The Teams webhook URL is a per-tenant secret ref resolved at worker runtime
  via the SecretSpec seam; the pipeline config never carries webhook values.
- Delivery failure is loud-logged (worker log + audit JSONL) and does not
  change the run outcome; the PR comment and viz remain the durable record.
- The provider renders the message card (run id, repo, ref, outcome, viz
  link); the card schema follows the Teams webhook type the tenant has
  configured.

- Every run request must carry a tenant id (the control plane rejects requests
  without one). Owner id is opaque, set at submission (CLI --owner or API field),
  stored on the run, and used by every viz read (FD-6).
- Secrets: run requests name secret refs, never values (FR-6.10). The cluster-mode
  provider resolves refs at worker runtime via the SecretSpec seam. A
  `from: kubernetes` spec keeps its ref name as the step env variable and uses a
  `<secret-name>/<data-key>` locator; the locator is never used as an env-var name,
  a bare ref fails loudly, and a missing key fails the step.

## Retention rules

- Retention policy from the pipeline config maps to a control-plane cron job; a run
  whose retention window has passed is deleted (namespace, PVC, store rows, logs)
  in one pass. Retention never deletes the consumer repo or its git history.
- Retention runs as `fabriek-retention`, deletes the run directory through its
  run-data mount first, and then deletes the store row through the API
  (`DELETE /runs/{id}` removes store rows only). A cleanup failure leaves the row
  discoverable so the next idempotent pass retries. The deployed CronJob requires
  its API token and fails fast when it is absent.

## Stepping-stone rules (FR-6.8)

- When the local CLI drives the remote cluster, it acts under the same RBAC rules
  as a worker: a kubeconfig-scoped identity with namespaced grants in the sandbox
  namespace only. The CLI never uses cluster-admin credentials to run a pipeline.
