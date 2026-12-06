# Unit 15 Intent (draft) - Kubernetes/AKS Backend as an External Plugin

> **Status: INTENT ONLY.** Drafted 2026-12-05 and rescoped the same day. No
> code, no AI-DLC workflow, and no decisions committed. This is the deferred
> Kubernetes/AKS follow-up to the local shared-core refactor in
> `aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md`. It is delivered
> as an external backend plugin built against the public plugin API in
> `aidlc-docs/unit-14-intent-public-plugin-api.md`, not as code inside the
> fabriek core distribution.

## Raw intent (user, 2026-12-05, verbatim)

- "My intent was for AKS and local docker to be pluggable backends, with the
  rest of the product being shared"
- "This would allow us to extract these backends into new packages eventually
  if we wished"
- "for now running fanout and serving the viz from the local machine is fine, a
  future unit will move it all to the cloud"
- Scope split: "B foundational slice minus the k8s part, so a pure refactor"
- Topology preference: "B for this version (I assume B could easily be replaced
  by A in a follow-up?)"
- Fanout backend choice: "B unless there's a good reason to choose something
  else"
- Credential direction: "it should leverage the user's AKS credentials, via the
  cli, or an API key, or whatever"
- Follow-up scope: "Record a public plugin api intent as the next follow-up
  unit"
- Packaging decision: "Amend the AKS intent so that it would be an external
  plugin"

## Why this is a separate unit

Unit 6 proved real AKS execution, but only as a separate control plane with its
own worker lifecycle, run store, submission API, client UI, deployment, and
worker-provisioned sandbox resources. Unit 7 is now a local, behavior-preserving
refactor that creates the shared orchestration, run, fanout, and view seams and
makes backend selection internally pluggable without adding Kubernetes. Unit 14
publishes the external backend plugin contract.

This unit implements the first real second backend behind those seams, and it
ships as an external plugin distribution. The hard rule is that the Kubernetes
adapter must not become a second product. It may own sandbox execution,
workspace and repository materialisation, optional durable job status for remote
execution, storage, credentials, egress, and deployment. It must not own
pipeline traversal, stage routing, retries, verdicts, fanout grouping, or the
view model.

## Desired end state

1. **Unit 7 shared core is the orchestrator.** Local and Kubernetes runs use the
   same run lifecycle, step semantics, attempt model, result model, fanout
   model, and view model.
2. **Kubernetes is an external backend plugin.** A separately installed
   Kubernetes/AKS package implements the Unit 14 public plugin contract for
   sandbox execution, workspace material handling, execution submission,
   cancellation, and result collection. No Kubernetes code is added to the
   fabriek core distribution.
3. **Topology B first.** A local operator process orchestrates AKS execution
   using the operator's AKS credentials through the CLI or Kubernetes API.
   There is no long-lived Kubernetes control plane in this first version.
   AKS is used as an execution plane, not as a second application server.
4. **Topology A remains reachable through the seam.** A deployed execution
   plane with a submission API, durable queue, workers, and remote run store can
   replace topology B later without changing shared orchestration. That is a
   follow-up decision, not an assumption that the first adapter already needs a
   queue.
5. **One backend per fanout.** A fanout selects one backend at launch. The local
   parent may launch Kubernetes child runs in the cloud-backend mode. Mixed
   local/cloud fanout, a cloud fanout parent, and cloud-served viz remain later
   work.
6. **Local remains the default.** The Docker backend and the current local
   fanout and viz experience remain the default until this unit is adopted.
7. **External packaging is the delivery model.** Kubernetes-specific code lives
   in its own distribution and depends on the public plugin contract. It cannot
   move shared product logic because it cannot import it.

## Current deviation carried from unit 6

The proof-of-concept branch at `loop/fanout/unit-6` contains the only real
Kubernetes implementation. Its product fork is what this unit must not repeat:

- Shared behavior stops at the `Sandbox` ABC in
  `src/fabriek/engine/isolation.py`.
- The PoC cluster path uses `Worker.process` for run traversal instead of the
  shared engine lifecycle.
- The PoC has cluster-specific run state, clone and sync-back behavior, and a
  separate command step path.
- Cluster fanout submits independent runs and has no parent group, persisted
  fanout state, or landing page.
- The cluster viz is a separate run browser, not the local graph and stage UI.
- The cluster package bundles API, run store, workers, git, deployment, and viz,
  so it would move a whole control plane if treated as a backend package.

## Reference diagrams

### Actual unit-7 implementation

This is the local implementation at unit-7 commit `71b490a`. Docker is a peer
adapter with its own provider/session package and a lower-level container
sandbox layer. The host backend is a test-only adapter that implements the same
core contract directly. Only the composition module and CLI wiring import a
backend package.

```mermaid
flowchart TB
  subgraph Interface["Interface layer"]
    CLI["fabriek.engine.cli<br/>CLI and run-status entry"]
    VIZ["fabriek.viz.server<br/>live graph, history, fanout pages"]
  end

  subgraph Application["Application and orchestration layer"]
    GRAPH["fabriek.engine.graph<br/>LangGraph traversal, retries, resume"]
    STAGES["fabriek.engine.stages<br/>agent, brief, command, action nodes"]
    COMPOSE["fabriek.engine.compose<br/>backend registry and live session"]
    FPROG["fabriek.engine.fanout_progress<br/>local fanout progress"]
    REPO["fabriek.engine.repo_fanout<br/>local parent and child launcher"]
  end

  subgraph Shared["Shared core layer"]
    EXEC["fabriek.core.execution<br/>Sandbox boundary, request and result, mounts, egress"]
    BK["fabriek.core.backend<br/>BackendProvider, BackendSession, registry"]
    RUN["fabriek.core.run<br/>Run, StepAttempt, snapshot, v2 projection"]
    ORCH["fabriek.core.orchestration<br/>StepExecutor"]
    FANC["fabriek.core.fanout<br/>Fanout aggregate and progress"]
    VIEW["fabriek.core.view<br/>ViewReadModel"]
  end

  subgraph Adapters["Backend adapters"]
    DOCKER["fabriek.backends.docker<br/>DockerBackendProvider and DockerBackendSession"]
    DSANDBOX["DockerBackend sandbox<br/>core Sandbox.run API"]
    HOST["tests.support.host_backend<br/>host-process test adapter"]
  end

  subgraph TestSeam["Test seam"]
    TESTS["tests"]
  end

  subgraph Infra["Infrastructure"]
    DENG["Docker Engine"]
    SQL["SQLite v2 checkpoints"]
    FS["host filesystem and worktrees"]
    HOSTENV["host processes and temp dirs"]
    LLM["LLM and external APIs"]
  end

  CLI --> GRAPH
  CLI --> COMPOSE
  VIZ --> VIEW

  GRAPH --> RUN
  GRAPH --> ORCH
  GRAPH --> COMPOSE
  STAGES --> EXEC
  STAGES --> ORCH
  STAGES --> COMPOSE

  COMPOSE --> BK
  COMPOSE --> ORCH
  COMPOSE --> DOCKER

  FPROG --> FANC
  FPROG --> COMPOSE
  REPO --> FPROG

  DOCKER -. implements .-> BK
  DOCKER --> DSANDBOX
  DOCKER --> EXEC

  HOST -. implements .-> BK
  HOST --> HOSTENV
  TESTS --> COMPOSE
  TESTS --> HOST

  ORCH --> BK
  RUN --> SQL
  VIEW --> RUN
  VIEW --> FANC

  DSANDBOX --> DENG
  DSANDBOX --> FS
  STAGES --> LLM
```

### Future Kubernetes/AKS plugin fit

The Kubernetes adapter uses the same provider/session boundary as Docker and
the host test backend. It registers as `kubernetes` through the unit-14 public
discovery path. Topology B runs the shared graph locally and submits ephemeral
AKS jobs. Topology A moves the same orchestration into the cluster without
changing this contract.

```mermaid
flowchart TB
  subgraph Core["Shared core"]
    REG["BackendRegistry<br/>internal registry"]
    BK["BackendProvider and BackendSession<br/>core contract"]
    ORCH["Run lifecycle and StepExecutor"]
    RUN["Run and checkpoint projection"]
    FAN["Fanout aggregate"]
    VIEW["ViewReadModel"]
  end

  subgraph Composition["Local composition"]
    GRAPH["fabriek.engine.graph<br/>shared traversal"]
    COMPOSE["fabriek.engine.compose<br/>selects a registered backend"]
  end

  subgraph Current["Current adapters"]
    DOCKER["fabriek.backends.docker<br/>provider and session"]
    HOST["tests.support.host_backend<br/>explicit test provider"]
  end

  subgraph Public["Unit 14 public plugin API"]
    ENTRY["entry-point discovery<br/>installed distributions only"]
    K8SP["KubernetesBackendProvider<br/>external package"]
    K8SS["KubernetesBackendSession<br/>external package"]
  end

  subgraph Infra["Infrastructure"]
    DENG["Docker Engine"]
    KAPI["Kubernetes API server"]
    AKS["AKS cluster"]
    STORE["PVC or object storage"]
    HOSTENV["host processes and temp dirs"]
    SQL["SQLite v2 checkpoints"]
  end

  GRAPH --> COMPOSE
  GRAPH --> ORCH
  GRAPH --> RUN
  COMPOSE --> REG
  COMPOSE --> ORCH

  REG --> DOCKER
  REG -. explicit test registration .-> HOST
  REG -. unit 14 discovery .-> ENTRY
  ENTRY --> K8SP
  K8SP --> K8SS

  DOCKER -. implements .-> BK
  HOST -. implements .-> BK
  K8SS -. implements .-> BK
  ORCH --> BK

  RUN --> SQL
  VIEW --> RUN
  VIEW --> FAN

  DOCKER --> DENG
  HOST --> HOSTENV
  K8SS --> KAPI
  KAPI --> AKS
  K8SS --> STORE
```

## Architecture direction

### 1. Consume the public plugin contract and shared seams

The Kubernetes plugin implements the Unit 14 public backend contract and plugs
into the run model, step model, fanout model, and view model established by Unit
7. If a shared seam or public contract is insufficient, the preference is to
improve the shared contract, not to add a Kubernetes-only orchestration path or
patch fabriek internals.

### 2. Local orchestration, remote execution

For topology B, the local operator process:

- loads the pipeline and resolves shared run state;
- chooses the Kubernetes backend for the fanout or run;
- creates the required cluster workspace and execution resources;
- submits one or more Kubernetes Jobs or pods through the Kubernetes API, using
  the operator's AKS credentials;
- observes status and streams or fetches logs through the API;
- collects workspace changes, artifacts, verdicts, and terminal results;
- updates the shared local run and fanout state;
- deletes the run-scoped cluster resources or reports a loud cleanup failure.

The local run store remains authoritative for this version. Cluster resources
are execution mechanics, not a second durable run database. A distributed run
store or remote queue becomes necessary only if topology A is selected.

### 3. Workspace and repository mechanics

The Kubernetes backend must define how a run's repository and workspace are
materialised in the cluster. The likely options are:

- a per-run PersistentVolumeClaim populated by a clone or transfer job, or
- a job-local emptyDir workspace with clone at start and artifact transfer at
  the end.

The choice must preserve the shared step semantics and must not require a
cluster worker to reimplement pipeline traversal. Credentials for private
repositories must stay scoped to the clone and push operations, with no token
left in retained Git configuration.

### 4. Execution lifecycle and result collection

The backend contract is asynchronous. For topology B, the local process must
support submit, observe, cancel, and result collection without assuming a
long-lived cluster worker. The design must cover:

- run creation, job creation, and observation without duplicate execution;
- failure, timeout, cancellation, and operator interruption;
- re-adoption or explicit termination of jobs left by a crashed local process;
- log and artifact retrieval before resource deletion;
- cleanup of jobs, pods, PVCs, and network policies on success and failure;
- a clear boundary between shared retry policy and Kubernetes Job retry
  behavior.

### 5. Fanout and view behavior

- One backend is selected for the whole fanout.
- The local fanout parent orchestrates cloud child runs in this version.
- The existing local fanout page and graph/stage UI are the view. AKS-specific
  metadata is additional content, not a replacement UI.
- Cloud fanout parent state, cloud-served fanout pages, and remote viz are later
  units. They are not prerequisites for topology B.

### 6. Credentials and tenancy

This unit assumes a single operator running from the local machine and using
their own AKS access through the local CLI, kubeconfig, or an API credential.
The product does not add a new hosted authentication service in this unit.

If topology A is selected later, remote submission needs its own authentication
and authorization model. Multi-tenant execution, per-tenant cells, billing, and
hosted operations remain out of scope unless a separate unit scopes them.

### 7. Egress and secret handling

If cloud execution accepts submitted pipeline configuration, the hardened unit-6
mechanisms are candidates to reuse, not entitlements to copy blindly:

- operator-defined egress profiles instead of pipeline-supplied CIDRs;
- network policy ownership outside the execution pod;
- tenant secret mapping with logical locators rather than arbitrary Secret
  reads;
- no control-plane token or unrelated tenant secret exposed to a step pod;
- explicit cleanup and failure behavior for policies and secrets.

Whether these are required depends on how much untrusted input the first
Kubernetes adapter accepts. A single-operator proof of concept still must not
read arbitrary cluster Secrets or grant the execution identity broader
privileges than its own execution needs.

### 8. Deployment and external packaging

The first version may be a local command that applies generated Kubernetes
resources and submits Jobs. It does not need a long-lived cluster API or worker
Deployment. Any cluster-side component that is added must be justified by
topology B or by a deliberate move to topology A, not by copying the unit-6
control plane wholesale.

The Kubernetes backend is a separate distribution that depends on the fabriek
public plugin API. It registers through the documented plugin entry point and is
selected by name through the additive backend selection path. It may bring its
Kubernetes client dependency and generated manifests in its own package. It may
not add a Kubernetes import, manifest, command path, or backend-specific branch
to fabriek core.

The plugin distribution's release matrix names the fabriek and plugin API
versions it supports. An incompatible plugin must be rejected at load time with
a clear diagnostic.

## Non-goals for this unit

- Merging, deploying, or treating the unit-6 proof-of-concept branch as a
  production baseline.
- Replacing the local Docker backend or changing the default local journey.
- Cloud fanout parent, cloud-served fanout page, or cloud-served graph UI.
- Multi-tenant SaaS, billing, hosted operations, or tenant administration.
- A public plugin API, which is unit 14, or a plugin marketplace. This unit is
  the first external consumer of that API.
- A distributed run store or remote transaction protocol unless topology A is
  explicitly selected.
- Changing the pipeline format or existing local CLI behavior.
- Bundling Kubernetes code in the core distribution.

## Open questions for Functional Design

1. What is the smallest Kubernetes backend contract implementation that fits the
   Unit 7 seam without reintroducing `Worker.process`?
2. Is topology B best expressed as one Kubernetes Job per run, one Job per
   step, or a small local controller driving pods directly?
3. How is the run workspace materialised, and how are artifacts returned and
   verified before cluster resources are deleted?
4. How does the local process observe and cancel remote work reliably when it is
   interrupted or restarted?
5. What is the exact AKS credential path: kubeconfig, Azure CLI token, workload
   identity, or a scoped API credential, and what cluster RBAC does it need?
6. Which parts of the unit-6 egress, secret, and RBAC model are required for a
   single-operator adapter, and which are only needed once submission is remote
   or multi-user?
7. What is the test shape: unit tests with a fake Kubernetes API, kind
   integration, real AKS smoke, and a two-child fanout against private repos?
8. What evidence would justify moving topology B to topology A?
9. How does one backend per fanout handle failures and partial completion
   without turning the parent into a second run store?
10. What packaging and conformance conditions prove the Kubernetes plugin works
    without importing fabriek internals or moving shared orchestration or UI?

## Reuse matrix (moved from unit-7 intent, recorded 2026-12-05)

The PoC branch at `loop/fanout/unit-6` HEAD `249db68` is a reference only. Main
does not contain the cluster package, and nothing is merged or deployed from it.
The salvage decision below classifies that reference code for this unit's
external plugin package. Paths and sizes refer to the PoC tree.

The extraction rule is absolute: a backend may own sandbox execution, workspace
and repository materialisation, optional durable job status for remote
execution, storage, credentials, egress and deployment. A backend must not own
pipeline traversal, stage routing, retries, verdicts, fanout grouping or the
view model. Lifting the whole cluster package would recreate the second control
plane unit 7 exists to remove.

### Keep: move nearly unchanged as the Kubernetes backend package

| Component | Approximate size | Scope |
| --- | ---: | --- |
| `src/fabriek/cluster/k8s_backend.py` | 918 lines | Already implements `Sandbox`. Manifest builders, pod/PVC/transfer/provision paths, workspace archive and mirror, audit and log helpers, PSA and container security contexts, image digest enforcement. It imports only engine isolation types and `MountSet`. |
| `src/fabriek/cluster/egress.py` profile parser and renderers | Most of 738 lines | Strict operator profile parsing, private/loopback/link-local/metadata/NAT64/6to4/Teredo rejection, proxy Deployment/Service/NetworkPolicy rendering, profile and target hashes, DNS rule. The API-owned `RunEgress` class is control-plane code and does not move as backend code. |
| `src/fabriek/cluster/secret_provider.py` | 281 lines | Tenant Secret map, `tenant/<key>` locator resolution, control-plane Secret exclusion, tenant-label checks, Secret manifest rendering. This is the hardened replacement for the earlier unrestricted resolver. |
| `src/fabriek/cluster/deploy.py`, `cluster/manifests/`, `cluster/test_auth.py` | 749 lines plus manifests plus 241 lines | Kubernetes deployment bundle: storage and access mode handling, tenant map, egress profiles, rollout checks, removal of old RBAC objects, test identity. |
| Security-context, digest, mount and workspace helpers inside `k8s_backend.py` | Included above | PSA restricted namespace assumptions, uid 1000, RuntimeDefault, no privilege escalation, drop ALL, no hostPath, pinned images. |

The matching backend, egress, secret and deployment tests move with these
modules. They pin security behaviour and are more valuable than the code they
exercise.

### Keep: move into shared modules with little change

| Component | Approximate size | Destination |
| --- | ---: | --- |
| `src/fabriek/cluster/auth.py` | 276 lines | Shared control-plane authentication: token maps, identities, opaque sessions, per-identity session cap. Stdlib only. |
| `src/fabriek/cluster/run_store.py` | 744 lines | Backend-local durable queue and run record, not the shared lifecycle model. The SQLite schema, lease fencing, version predicates and retention markers survive; its states must be reconciled with the shared run model. |
| `src/fabriek/cluster/git_ops.py` | 245 lines | Split it. `scoped_origin`, credential-safe clone/fetch/push and input validation become shared git infrastructure. `run_workspace_dir` and workspace paths belong to the shared workspace contract. |
| `src/fabriek/cluster/notify.py`, `github_client.py`, `report.py`, `api_client.py` | About 459 lines | Generic integration clients with clear network boundaries. They are not cluster-specific. |
| `src/fabriek/cluster/retention.py` | 183 lines | Retention traversal and cleanup policy are shared. The direct-store mode and Kubernetes deletion path follow the backend contract. |

### Adapt: keep the code, change the owner

| Component | Approximate size | Disposition |
| --- | ---: | --- |
| `src/fabriek/cluster/api.py` | 816 lines | Keep payload shapes, auth wiring, submission validation, run/step/event handlers, health and autoscale endpoints. Make it the shared control-plane transport over the shared run model and backend queue, not a cluster-only API. |
| `src/fabriek/cluster/workers.py` | 1520 lines | Keep `ApiClient` transport retry, claim and lease fencing, re-adoption, clone and sync-back, cleanup, `StepSpec`, submission provenance checks, `step_request` and path validation. Retire `Worker.process` as a second pipeline orchestrator. A cluster worker executes work supplied by shared orchestration. |
| `src/fabriek/cluster/submit.py` | 355 lines | Keep provenance enforcement, per-entry subjects, the validation-only LLM auth map and the submission version marker. Retire the serialized executable graph once shared orchestration drives the work. |
| `src/fabriek/cluster/step_runner.py` | 439 lines | Fold state load/save, resume-missing-state failure, document containment, honest gate and retry propagation into shared engine state handling. Remove the second stage executor. |
| `src/fabriek/cluster/cli.py` | 63 lines | Adapt to the shared backend registry and selection path. |

### Retire: replace or leave behind

| Component | Reason |
| --- | --- |
| `Worker.process` pipeline traversal and stage routing | Duplicates the shared engine lifecycle. Keeping it preserves the product fork. |
| `EngineStepRunner` as a second stage executor | The shared stage nodes must be the only semantic path. Its useful state and containment rules move into shared code. |
| `src/fabriek/cluster/cluster_views.py` and `viz_server.py` as the product UI | Unit 7 uses the shared local graph and stage view. The cluster run browser is a smoke-test surface. |
| `_submit_cluster` as the cloud fanout story | It submits independent runs and exits. It has no fanout parent, persisted group state or landing page. |
| The shared-sandbox RBAC layout as a production tenancy model | Sound for one deployment tenant, not a per-tenant cell. Keep it as the first Kubernetes deployment profile only. |
| The cluster package boundary itself | Once the backend modules move, the remaining API, worker and UI shell must not survive as a parallel product. |

### Extraction estimate

The PoC cluster package is about 8,091 production lines and 5,936 test lines.
Roughly 3,500 production lines are close to direct extraction as the Kubernetes
backend and security tooling. Another 1,800 are reusable shared primitives with
interface work. The remaining cluster orchestration, submission and UI code is
retired or rewritten around the shared core. Backend, egress, secret, auth,
store and git tests move largely intact. Worker and API tests encode the old
control plane and require rework.

## Relationship to other units

- Unit 6 is the completed AKS proof of concept and the source of the reuse
  matrix above. It is not a production baseline and is never deployed.
- Unit 7 is the prerequisite local shared-core refactor. It defines the shared
  core, the internal backend contract, and an internally pluggable backend
  registry with a test-only host-process backend proving factory selection. It
  removes the local product fork.
- Unit 14 is the public backend plugin API. It makes the internal contract
  external, versioned, discoverable, documented, and supportable. It starts only
  after Unit 7's boundary is approved.
- Unit 15 is this Kubernetes/AKS external plugin and cloud-orchestration
  direction. It consumes Unit 14's public contract, ships as a separate package,
  starts only after Unit 14 is available, and lands topology B.
- A later cloud fanout, cloud viz, or topology A unit follows only when the
  local execution plane proves insufficient or when hosted operation is
  deliberately scoped.

## Sources

- User architecture discussion, 2026-12-05.
- Unit-6 proof-of-concept closeout:
  `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md`.
- Unit-7 intent:
  `aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md`.
- Unit-14 public plugin API intent:
  `aidlc-docs/unit-14-intent-public-plugin-api.md`.
- `src/fabriek/cluster/workers.py`, `cluster/step_runner.py`,
  `cluster/k8s_backend.py`, `cluster/api.py`, `cluster/run_store.py`.
- `src/fabriek/core/execution/`, `engine/graph.py`, `engine/stages.py`,
  `engine/fanout.py`, `engine/repo_fanout.py`.
- `qa_cloud_e2e.py` and `qa-e2e.sh` as the current cloud and local test shapes.
