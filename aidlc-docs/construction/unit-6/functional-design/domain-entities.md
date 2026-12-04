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
