# Unit-6 Functional Design - Business Logic Model

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

## Scope

Cluster mode only. Local mode (Docker backend + egress proxy) is unchanged and sits
behind the same Sandbox interface. This model describes how a fabriek run flows
through the control plane, workers, and step pods in cluster mode.

## The cast

- **Client**: the unified fanout orchestrator (plan 073): every CLI invocation runs
  the orchestrator, which collects work entries with the same loaders local mode
  uses. In cluster mode the orchestrator is the submitter, sending one run per entry
  to the submission API (FD-2: manual triggers only in the first slice). A direct
  submission API call is equivalent.
- **Submission API**: control-plane ingress endpoint that accepts run requests and
  writes them to the run store.
- **Run store**: the database of runs, doubling as the queue (no broker in the first
  slice). Workers claim runs by lease.
- **Worker**: HPA-scaled Deployment in the control-plane namespace. Each worker
  process drives the existing engine loop (graph: dev -> test -> review -> qa ->
  commit) with the K8sBackend swapped in for the Docker backend. LLM calls happen
  from the worker process, never from step pods.
- **Sandbox namespace**: a per-run namespace created by the control plane, labeled
  with tenant and owner, with PSA restricted enforcement and a per-run NetworkPolicy.
- **Step pod**: one pod per engine step, created by the worker in the run's sandbox
  namespace via its scoped ServiceAccount, using the same digest-pinned GHCR image
  and the same script renderer as local mode.
- **Central viz**: control-plane service with the landing page, per-run live view,
  and reporting view, all scoped by the viewer id (FD-6).

## Run lifecycle

```mermaid
flowchart TD
    S(["submission (CLI or API)"]) --> C[CLONING]
    C --> P[PROVISIONING]
    P --> R[READY]
    R --> X[RUNNING]
    X --> SB[SYNC-BACK]
    SB --> CM["COMMIT (control-plane side)"]
    CM --> PR{cluster mode?}
    PR -->|yes| PO[PR-OPEN]
    PO --> PC[PR-COMMENT]
    PC --> D[COMPLETED]
    PR -->|no| D
    X --> F[FAILED]
    C --> F
    P --> F
    X --> K[CANCELLED]
    SB --> F
```

1. **Submission**: the orchestrator submits one run per work entry; the request
   carries the entry context (its document path and resolved options) plus the
   consumer repo URL, a git ref, the owner id, secret refs (never values), and
   optional pipeline overrides. The ref is resolved to a commit SHA at
   submission time, and the overrides carry `git_sha`, the git author identity,
   the git/GitHub/Teams secret refs, `doc_paths`, `aidlc_unit`, and `subject`;
   top-level payload fields are never the carrier. The API validates the run id
   (1-51 DNS-1123 label characters) and writes a SUBMITTED run with tenant id
   attached.
2. **Clone**: a worker claims the run (lease plus fencing token), clones the
   consumer repo at the submitted SHA into a fresh clone under the run-data
   volume and discovers pipeline.yaml. The worker exports the working tree into
   the run's workspace volume, the only volume step pods mount; the clone
   holding .git stays control-plane side (the local workspace-vs-export split).
   A re-adoption keeps the existing workspace PVC and does not re-export the
   clone over the run's edits.
3. **Provision**: the worker asks the control plane for a sandbox namespace
   (namespace, NetworkPolicy, PVC, RBAC bindings), then runs the provision phase as
   an init-style setup pod; the venv lives on the per-run PVC.
4. **Run**: for each step the worker renders the step pod spec (image digest,
   mounts, requests/limits, securityContext) and creates the pod in the sandbox
   namespace. Command steps whose command carries shell metacharacters run under
   `sh -c` with the step timeout translated to the pod deadline, and Docker memory
   quantities are translated (`4g` to `4Gi`). The worker streams the pod's output
   into the run's log file while the pod runs, records the log reference, and
   appends the final pod identity to the audit JSONL. `EngineStepRunner` persists
   a `LoopState` (artifacts, step verdicts, verified state) in the run workspace
   between steps, so artifacts and verdicts flow forward exactly as local mode.
   Docs resolve against the clone (the AIDLC loader is rebuilt with
   `docs_dir = <clone>/aidlc-docs`), and a step that names `llm:` builds its own
   LLM profile. The test/review gates apply exactly as local mode.
5. **Sync-back**: results land as a branch (FD-3: each fanout child run syncs back
   as its own branch, `loop/fanout/<slug>`). Sync-back is conflict-free by
   construction: plan 073 made the run worktree engine-owned and sync-back its only
   writer, so the `merge_on_conflict` option no longer exists.
6. **Commit**: the commit action executes control-plane side with tenant-scoped git
   credentials.
7. **Pull request and report** (cluster mode only): after the commit, the worker
   opens a PR from the run's branch and posts a report comment (run summary,
   per-step verdicts, QA outcomes, outstanding questions/issues, link to the
   per-run viz view). If a PR already exists for the branch (re-run or re-adopt),
   a new comment is appended; a second PR is never created. Local mode ends at
   the branch.
8. **Notifications** (cluster mode only): the worker posts a Teams webhook
   message on run completed, run failed, and gate waiting-for-review. The
   webhook URL is a per-tenant secret ref resolved at worker runtime. Delivery
   failure is loud-logged; it never changes the run outcome.
9. **Retention**: a control-plane cron job applies the retention policy; local-mode
   retention config maps to the cron job's schedule.

## Worker adoption and failure

A worker claims a run with a lease (heartbeat) and receives a fencing token stored
on the run. Every non-terminal heartbeat, step record, and transition presents the
token, so a delayed worker from an expired lease cannot overwrite a newer owner;
only the API cancel route is exempt. If a worker pod dies mid-run, the lease
expires and another worker re-adopts the run and resumes from the last completed
step (NFR-6.4). Step pods already finished keep their results; a step pod killed
mid-flight is retried with the same idempotent step semantics as local mode. A
retry resets the target step and every later step through
`POST /runs/{id}/steps/clear`, which removes their PASSED rows and drops their
artifacts from the persisted `LoopState`.

## Secret resolution

`SecretSpec` accepts `from: kubernetes`. The spec `name` (the step ref) remains the
step environment variable, while the provider locator is `<secret-name>/<data-key>`;
the locator is never used as an env-var name. The worker loads the run's pipeline
config from its clone, maps each step ref to its `SecretSpec`, and resolves through
the env/file/kubernetes providers at step execution. The resolved map is keyed by
the spec name, and a missing value fails the step loudly. Tenant Secrets live in
`fabriek-system`; the worker reads them through its namespaced `fabriek-secrets-read`
Role, never a cluster-wide Secret grant.

## Volume layout

`fabriek-run-store` is a single-writer `ReadWriteOnce` claim mounted only by the
submission API. `fabriek-run-data` is `ReadWriteMany` for the per-run clone,
workspace export, audit JSONL, and logs: workers mount it read-write, the viz
read-only, and retention read-write. The API never mounts run data. The PVC carries
`__RUN_DATA_ACCESS_MODE__`; a kind smoke applies `ReadWriteOnce` on its single node,
while production renders `ReadWriteMany` (Azure Files).

## Tenancy seam

Every run carries tenant id and owner id from submission. Namespaces are per-run,
labeled tenant=<tenant-id>, owner=<owner-id>. Per-tenant secrets live behind the
SecretSpec seam. One tenant is built in the first slice, but nothing in the flow
branches on "which tenant is the cluster operator" (FR-6.3, FR-6.11).

## Viewer scoping

Every viz read is scoped by the token identity: the read path filters on tenant id
and owner id derived from the viewer identity, which is held server-side. The
browser's HttpOnly session cookie carries only an opaque session id; the viz
resolves it through an in-memory `SessionMap` to the stored identity, so the bearer
token never reaches the browser. No request header or query parameter declares the
viewer. The submission API applies the same rule to every route (NFR-6.2).

## Stepping stone

Before the full control plane exists, the local CLI drives the remote cluster
directly (K8sBackend + kubeconfig + RBAC). The lifecycle above is the target shape;
the stepping stone exercises steps 3-6 (provision, run, sync-back, commit) with the
CLI playing the worker role.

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
