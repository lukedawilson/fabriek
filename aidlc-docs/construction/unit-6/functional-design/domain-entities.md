# Unit-6 Functional Design - Domain Entities

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

## Run

- run_id (uuid), tenant_id, owner_id (opaque string, set at submission), repo_url,
  git_ref, pipeline_path (discovered after clone), state (RunState), lease
  (worker_id + heartbeat, null when unclaimed), secret_refs, created_at,
  completed_at, branch (the sync-back branch, set at sync-back time).

## RunState

Enum: SUBMITTED, CLONING, PROVISIONING, READY, RUNNING, SYNC_BACK, COMMIT,
COMPLETED, FAILED, CANCELLED.

## Step

- run_id, step_name, state (StepState), pod_name, pod_namespace, image_digest,
  attempt (retry count), started_at, finished_at, exit_code, log_ref (audit JSONL
  reference), gate_verdict (from the test/review gate, same shapes as local mode).

## StepState

Enum: PENDING, POD_PENDING, POD_RUNNING, GATE_REVIEW, PASSED, FAILED, RETRYING.

## Tenant

- tenant_id, name, secret_refs (list of refs the tenant may resolve), created_at.
  One tenant exists in the first slice; the entity exists so nothing else branches
  on tenant count.

## Worker

- worker_id (pod identity), heartbeat (timestamp), current_run_id (nullable).
  HPA-managed; workers are stateless except for the lease they hold.

## SandboxNamespace

- namespace (name), run_id, tenant_id, owner_id, labels (tenant, owner, PSA
  enforce=restricted), network_policy (the deny-all + allowlist object rendered
  from the pipeline's egress policy), pvc (name, size), rbac (Role/RoleBinding
  names bound to the worker ServiceAccount).

## StepPodSpec (rendered by the K8sBackend)

- image (digest-pinned reference), command (script renderer output), mounts (PVC
  read-write, ConfigMap/emptyDir read-only inputs), resources (requests/limits from
  isolation config), securityContext (runAsNonRoot, runAsUser 1000, seccomp
  RuntimeDefault, allowPrivilegeEscalation false, drop ALL), labels (run_id,
  step_name, tenant_id).

## Viewer

- viewer identity derived from the bearer token: tenant_id, owner_id, role
  (viewer, worker, retention), and scope (tenant or all). The viz keeps the
  identity server-side in an in-memory session map; the browser's HttpOnly
  SameSite=Strict cookie holds only an opaque session id, never the bearer
  token. There is no viewer table (NFR-6.2).

## SecretRef

- name, provider (env-file in local mode; Key Vault or kubernetes secrets in
  cluster mode behind the SecretSpec seam), resolved at worker runtime, never
  stored on runs or pods.

## CommitRecord

- run_id, branch, commit_sha, pushed_at. Written by the control-plane commit
  action using tenant-scoped git credentials.

## PullRequest (cluster mode only)

- run_id, branch, base_ref, pr_number, pr_url, opened_at. One PR per branch;
  re-runs on the same branch append a comment instead of creating another PR.

## PrComment

- pr_number, run_id, comment_url, posted_at. Carries the report summary, per-step
  verdicts, and outstanding questions/issues; append-only (a run never edits an
  earlier run's comment).

## NotificationEvent (cluster mode only)

- run_id, tenant_id, event_type (run_completed / run_failed /
  gate_waiting_review), channel (teams_webhook first slice), posted_at,
  delivery (ok / failed). Delivery failure is loud-logged; the run outcome is
  the source of truth, never the notification.

## FanoutBatch (plan-067 integration)

- batch_id, driver_identity, child_run_ids, cap (elastic cap from the fanout
  driver). The driver stays in the local CLI (FD-3); the control plane only sees
  N independent runs.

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
