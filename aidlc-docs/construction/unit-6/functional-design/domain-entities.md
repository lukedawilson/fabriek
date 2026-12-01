# Unit-6 Functional Design - Domain Entities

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

- viewer_id (opaque; equals owner_id on the runs being viewed). Every viz read
  carries it (FD-6 header). No separate viewer table in the first slice; the value
  is declared at the boundary and unverified until auth lands (NFR-6.2).

## SecretRef

- name, provider (env-file in local mode; Key Vault or kubernetes secrets in
  cluster mode behind the SecretSpec seam), resolved at worker runtime, never
  stored on runs or pods.

## CommitRecord

- run_id, branch, commit_sha, pushed_at. Written by the control-plane commit
  action using tenant-scoped git credentials.

## FanoutBatch (plan-067 integration)

- batch_id, driver_identity, child_run_ids, cap (elastic cap from the fanout
  driver). The driver stays in the local CLI (FD-3); the control plane only sees
  N independent runs.
