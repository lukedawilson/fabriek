# Unit 7 Intent (draft) - Shared Core with Pluggable Local and Cloud Backends

> **Status: INTENT ONLY.** Drafted 2026-12-05. No code, no AI-DLC workflow, and
> no decisions committed. This reuses the unit-7 slot after the earlier
> Linux-native intent was superseded. The earlier intent remains as history at
> `aidlc-docs/unit-7-intent-linux-native-sandboxing.md`.

## Raw intent (user, 2026-12-05, verbatim)

- "My intent was for AKS and local docker to be pluggable backends, with the
  rest of the product being shared"
- "This would allow us to extract these backends into new packages eventually
  if we wished"
- "for now running fanout and serving the viz from the local machine is fine, a
  future unit will move it all to the cloud"

Unit 6 proved the AKS execution path, but it did so as a second control plane.
Unit 7 is the architecture correction: one shared product with two execution
backends, not two products sharing an engine.

## Current deviation

The shared part today stops at the sandbox boundary:

- `Sandbox` is an ABC in `src/fabriek/engine/isolation.py`.
- `DockerBackend` and `K8sBackend` implement it.
- Pipeline config, loaders, agents, LLM construction, secrets, mounts, and most
  stage semantics are shared.

Above that boundary the product forks:

- Local runs use `graph.run_pipeline`; cluster runs use `Worker.process`.
- Local state is the host state directory and worktrees; cluster state is a
  clone under the run-data volume with sync-back.
- Cluster command steps use a separate `step_request` path instead of the
  shared stage command node.
- Local fanout uses `repo_fanout` and an in-memory parent; cluster mode submits
  independent runs and has no fanout parent.
- Local viz uses the live graph and stage page; cluster viz is a separate run
  browser.
- The `cluster` package contains the API, run store, workers, git layer,
  deployment, and its own viz, so extracting a backend package today would
  move a whole control plane.

## Desired end state

1. **One shared product core.** Pipeline loading, agents, LLM and secret
   resolution, step semantics, run lifecycle, state model, fanout model,
   artifact/verdict model, and view model are shared.
2. **Two backend adapters.** Local Docker and Kubernetes/AKS implement the
   same backend contract. They provide sandbox execution, workspace and
   storage mechanics, cluster submission, and deployment concerns. They do not
   own a separate product UI or a separate fanout model.
3. **Local fanout and viz for now.** The existing local fanout parent and live
   graph page remain the operator experience in this unit. Moving fanout and
   serving into the cloud is a later unit.
4. **Extractable packaging later.** The long-term shape is a small shared core
   plus optional local-Docker and Kubernetes backend distributions. This unit
   does not have to split the packages yet, but it must not make the split
   harder by leaving orchestration inside a backend.

## Workstreams (direction only)

### 1. Define the backend contract

Separate three concerns that are currently mixed:

- **Sandbox execution:** run one step, stream logs, provision, destroy. The
  existing `Sandbox` interface is the starting point.
- **Workspace and repository mechanics:** local worktree versus clone and
  sync-back. Both need to satisfy one contract used by shared orchestration.
- **Submission and control plane:** local process launch versus submission to a
  cluster API. This is a backend capability, not a second orchestrator.

The contract must say which side owns retries, cancellation, run state, and
idempotency. Those decisions belong to the shared orchestrator, not each
backend.

### 2. Make orchestration shared

Move the run lifecycle, attempt handling, state transitions, and result model
above the backend seam. Local and cluster runs should execute the same
orchestration code with different backend implementations.

The cluster worker may remain a process adapter around the shared orchestrator,
but it must not reimplement the lifecycle. The local `graph.run_pipeline` path
and cluster `Worker.process` path must converge on one model of a run.

### 3. Unify step execution

Ensure every step kind uses the same stage node, including command steps.
Cluster command execution currently builds its own `SandboxExecutionRequest`
through `workers.step_request`; the shared command node should be the only
semantic path, with the backend supplying the execution environment.

### 4. Share fanout

Define one fanout model and one orchestrator:

- A local launch adapter spawns local child runs.
- A cluster launch adapter submits child runs to an API.
- Parent state, entry status, child links, retries, and terminal outcomes are
  persisted, not held only in memory.
- The local fanout page remains the UI for now. The model must be ready for a
  later cloud-served fanout page.

### 5. Share the view layer

The local live graph and stage UI is the product design. The cluster viz must
reuse the same components and view model, with cluster-specific metadata
presented as additional content, not as a replacement UI. A thin data adapter
can read local state or API state behind the same view.

### 6. Preserve backend-only concerns

Kubernetes namespaces, pods, PVCs, NetworkPolicies, ACR, AKS deployment,
tenant credentials, and worker scaling remain backend concerns. They should
not leak into the shared orchestrator, fanout model, or view model.

## Non-goals for this unit

- Moving fanout or viz serving into AKS. That is a later cloud-orchestration
  unit.
- Multi-tenant SaaS substrate, billing, or hosted-service operations.
- Replacing the local Docker path or changing pipeline format.
- Merging or deploying the unit-6 proof-of-concept branch.
- A full package split into separately published distributions. The unit must
  make that split possible, not complete it.

## Open questions for Functional Design

1. What is the shared run/state model, and where is it persisted for local and
   cluster runs?
2. Does the shared orchestrator live in the engine package, a new core package,
   or a small new module that both local and cluster entry points call?
3. Which backend operations are synchronous versus asynchronous, and how does
   the orchestrator handle backend failure, cancellation, and re-adoption?
4. Is cluster submission a backend adapter around the shared orchestrator, or
   does the cluster API own a queue that the orchestrator uses?
5. How does fanout choose a backend per entry, and how are child runs launched
   and observed without a local parent process in the future?
6. What is the smallest shared view-model seam that lets the local live page
   and a deployed cluster page render the same graph and stages?
7. Which unit-6 components are salvaged as backend code, and which are replaced
   by shared orchestrator or UI code?
8. What migration and compatibility rules apply to existing unit-6 cluster
   data, if any, given that the branch is a proof of concept and is not
   deployed?

## Relationship to unit 6

Unit 6 is closed as a successful AKS proof of concept. It proved the
Kubernetes execution surface, tenant secret flow, egress, worker execution,
private repository clone/push, real model calls, and central authenticated
viz. It did not prove a shared product architecture.

Unit 7 keeps the useful unit-6 backend pieces and removes the duplicate
orchestration, fanout, and UI. The proof-of-concept branch remains a reference
and is never deployed.

## Sources

- User architecture discussion, 2026-12-05.
- Unit 6 proof-of-concept closeout:
  `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md`.
- `src/fabriek/engine/isolation.py`, `engine/graph.py`, `engine/stages.py`,
  `engine/fanout.py`, `engine/repo_fanout.py`.
- `src/fabriek/cluster/workers.py`, `cluster/step_runner.py`,
  `cluster/k8s_backend.py`, `cluster/api.py`, `cluster/run_store.py`.
- `src/fabriek/viz/page.py`, `viz/server.py`, `viz/cluster_views.py`.
- `qa-e2e.sh` and `qa_cloud_e2e.py` as the current local and cloud test shapes.
