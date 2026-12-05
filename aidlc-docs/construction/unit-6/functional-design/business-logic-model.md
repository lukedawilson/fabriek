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
   optional pipeline overrides. The API writes a SUBMITTED run with tenant id
   attached.
2. **Clone**: a worker claims the run (lease), clones the consumer repo at the ref
   into a fresh clone volume (the local .git-blindness rule becomes a fresh-clone
   volume in cluster mode), and discovers pipeline.yaml. The worker exports the
   working tree into the run's workspace volume, the only volume step pods mount;
   the clone volume holding .git stays control-plane side (the local
   workspace-vs-export split).
3. **Provision**: the worker asks the control plane for a sandbox namespace
   (namespace, NetworkPolicy, PVC, RBAC bindings), then runs the provision phase as
   an init-style setup pod; the venv lives on the per-run PVC.
4. **Run**: for each step the worker renders the step pod spec (image digest,
   mounts, requests/limits, securityContext) and the control plane creates the pod
   in the sandbox namespace. The worker streams pod logs into the audit JSONL with
   pod identity tags, applies the test/review gates exactly as local mode, and moves
   to the next step.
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

A worker claims a run with a lease (heartbeat). If a worker pod dies mid-run, the
lease expires and another worker re-adopts the run and resumes from the last
completed step (NFR-6.4). Step pods already finished keep their results; a step pod
killed mid-flight is retried with the same idempotent step semantics as local mode.

## Tenancy seam

Every run carries tenant id and owner id from submission. Namespaces are per-run,
labeled tenant=<tenant-id>, owner=<owner-id>. Per-tenant secrets live behind the
SecretSpec seam. One tenant is built in the first slice, but nothing in the flow
branches on "which tenant is the cluster operator" (FR-6.3, FR-6.11).

## Viewer scoping

Every viz read carries the viewer id (FD-6 header). The read path filters on owner
id. In the first slice the value is self-declared at the network boundary and
nothing verifies it (NFR-6.2); when Entra auth lands, the ingress overwrites the
declared value with the verified identity and nothing downstream changes.

## Stepping stone

Before the full control plane exists, the local CLI drives the remote cluster
directly (K8sBackend + kubeconfig + RBAC). The lifecycle above is the target shape;
the stepping stone exercises steps 3-6 (provision, run, sync-back, commit) with the
CLI playing the worker role.
