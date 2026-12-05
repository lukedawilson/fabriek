# Unit 7 Intent (draft) - Shared Core with a Local Backend Seam

> **Status: INTENT ONLY.** Drafted 2026-12-05 and rescoped the same day. No
> code, no AI-DLC construction, and no decisions committed. Unit 7 is now a
> local, behavior-preserving refactor with an internally pluggable backend
> registry. The public plugin API is recorded separately at
> `aidlc-docs/unit-14-intent-public-plugin-api.md`. The Kubernetes/AKS backend
> is recorded as an external plugin at
> `aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`. The earlier unit-7
> Linux-native intent remains as history at
> `aidlc-docs/unit-7-intent-linux-native-sandboxing.md`.

## Raw intent (user, 2026-12-05, verbatim)

- "B foundational slice minus the k8s part, so a pure refactor"
- "for now running fanout and serving the viz from the local machine is fine, a
  future unit will move it all to the cloud"
- "Ok, make the backend internally pluggable"
- "Record a public plugin api intent as the next follow-up unit"
- "Amend the AKS intent so that it would be an external plugin"

The original broader intent was "My intent was for AKS and local docker to be
pluggable backends, with the rest of the product being shared", with the long
term option to "extract these backends into new packages eventually". That
context now belongs to the Unit 14 public plugin API and unit 15 external
Kubernetes plugin follow-ups.

## Why this unit is local only

Unit 6 proved the AKS execution path, but it did so as a second control plane.
Trying to fix the local architecture and land a new Kubernetes backend in the
same unit would mix a behavior-preserving refactor with a new runtime surface.
Unit 7 establishes the shared seams against the existing Docker backend first,
and makes backend selection internally pluggable. Unit 14 then publishes the
public plugin contract, and unit 15 implements the Kubernetes/AKS adapter as an
external plugin behind that contract.

## Desired end state

1. **One shared local product core.** Pipeline loading, agents, LLM and secret
   resolution, step semantics, run lifecycle, state model, fanout model,
   artifact/verdict model, and view model are shared within the local path.
2. **Internally pluggable backends with one supported production backend.**
   Docker remains the only supported production backend. Backend selection is a
   first-class internal extension point: a named registry and factory, not a
   hardcoded Docker branch. Adding another Fabriek-shipped backend requires only
   implementing the internal contract and registering it, with no edits to
   orchestration, run-state, fanout, or view code. A test-only host-process
   backend registers through the same path, runs prepared requests on the laptop
   without Docker, and proves factory selection and the seam. The contract stays
   shaped so a public plugin and an external Kubernetes backend can be added
   later without moving orchestration into them.
3. **Local fanout and viz remain the operator experience.** The current local
   fanout parent, live graph page, stage view, history, and charts keep their
   behavior and appearance.
4. **Extractable packaging remains possible.** The dependency direction between
   shared core and backend code is enforced now, so a future package split does
   not have to unwind orchestration hidden inside a backend.
5. **No auth or public plugin changes.** V2 uses the existing local SQLite
   run store and loop-checkpoint shape for v2-created runs. V1 run history and
   loop checkpoints are not required to be read or migrated. There is no new
   service boundary, external package discovery, or public extension API.
6. **V2 release.** Unit 7 targets a v2 release. Backwards compatibility with
   v1 configuration, CLI usage, pipeline format, or persisted run state is not
   a requirement. Breaking changes are permitted when they serve the shared
   core refactor, must be documented, and must not weaken safety, security, or
   correctness. V2 may start fresh and does not need to read or migrate v1 run
   history or checkpoints.

## Current local shape

The shared part today stops at the sandbox boundary:

- `Sandbox` is an ABC in `src/fabriek/engine/isolation.py`.
- `DockerBackend` is the only local implementation.
- Pipeline config, loaders, agents, LLM construction, secrets, mounts, and most
  stage semantics are shared.

Above that boundary the local product still has seams to clarify:

- `graph.run_pipeline` owns local run lifecycle and LangGraph checkpointing.
- Step semantics are split across independent stage node factories in
  `engine/stages.py`.
- `repo_fanout` spawns local child processes and keeps parent progress in
  memory.
- The live graph page and run history view consume separate data paths.
- A future Kubernetes adapter would otherwise need to duplicate all four
  concerns, which is the outcome this unit prevents.

## Workstreams (direction only)

### 1. Define the backend contract for local execution

Separate three concerns that must remain outside shared orchestration:

- **Sandbox execution:** run one prepared step, stream logs, provision, destroy,
  and cancel. The existing `Sandbox` interface is the starting point.
- **Workspace and repository mechanics:** local worktree creation, mount
  preparation, export, and cleanup. One contract must let shared orchestration
  operate on a workspace without knowing its implementation.
- **Execution lifecycle:** submit, observe, cancel, and collect a result. The
  contract is asynchronous, but a thin adapter may wrap the existing local
  Docker flow rather than forcing a large Docker rewrite.

The contract must state that retries, routing, verdicts, run state, and
idempotency belong to shared orchestration. A backend supplies execution
mechanics only.

Backend implementations are selected through a small internal registry, in
the same spirit as the existing document-loader registry. The registry is a
production internal extension point: Docker registers by name and remains the
default, and any additional Fabriek-shipped backend registers through the same
contract without touching orchestration. Unit 7 also registers a test-only
host-process backend; it runs a minimal real pipeline through the shared
orchestration and factory, so the seam is exercised rather than monkeypatched.
The registry is internal: no public plugin discovery, versioned external
contract, or third-party compatibility promise. Unit 14 owns the public API and
unit 15 owns the first external Kubernetes plugin.

### 2. Make local orchestration the single authority

Move local run lifecycle, attempt handling, state transitions, and the result
model above the backend seam. There must be one semantic path for a local run.
Existing checkpoint behavior and resume semantics must be preserved.

### 3. Unify local step execution

Ensure every local step kind uses the same stage-node path, including command
steps, action steps, agent steps, and brief steps. The backend supplies the
execution environment; it does not define step semantics.

### 4. Share the local fanout model

Define one local fanout model and one parent orchestrator:

- The local launch adapter keeps spawning local child runs.
- The fanout parent owns entry state, child links, retries, and terminal
  outcomes.
- One backend is selected for the whole fanout. Mixed-backend fanout is out of
  scope.
- In-memory fanout progress remains in memory. Persisted and resumable fanout
  state is deferred with cloud orchestration.
- The current local fanout page remains the UI.

### 5. Share the local view model

Define the smallest view-model seam that lets the existing live graph,
stage view, fanout page, and run history render from shared projections. The
seam must be able to carry future remote metadata as extra content, without
redesigning the current UI now.

### 6. Preserve backend-only concerns

Kubernetes namespaces, pods, PVCs, NetworkPolicies, ACR, AKS deployment, tenant
credentials, and worker scaling must not leak into the shared orchestrator,
fanout model, or view model. They are not implemented in this unit, but the
backend contract must leave room for them.

## Non-goals for this unit

- Any Kubernetes or AKS adapter, runtime topology, deployment, credential path,
  or smoke test.
- Porting, merging, or deploying the unit-6 proof-of-concept branch.
- Mixed-backend fanout or per-entry backend selection.
- Distributed run storage, a new central store, or a checkpoint schema change.
- Persisted or resumable fanout parent state.
- Authentication, remote access, multi-user tenancy, or a public plugin API.
- An external Kubernetes/AKS plugin; that is unit 15 and depends on unit 14.
- Redesigning the local fanout page, graph UI, stage view, history, or charts.
- Changing `pipeline.yaml` or non-additive CLI behavior.
- A package split into separately published distributions.

## Open questions for Functional Design

1. What is the smallest backend contract that covers local Docker without
   forcing a large rewrite of `DockerBackend`, and how is it selected through
   the internal registry so a second Fabriek-shipped backend can be added
   without orchestration edits?
2. Which module owns the shared run lifecycle, and how does it delegate changes
   without changing checkpoint compatibility or resume behavior, or should
   v2 adopt a new authoritative run store?
3. How do command, action, agent, and brief nodes converge on one stage path
   without changing their existing outputs?
4. What is the shared fanout model, and how does the current local parent map
   onto it while preserving child process behavior and the current page?
5. What is the smallest shared view-model projection that serves the live
   graph, stage view, fanout page, and history without a UI redesign?
6. Which tests enforce the dependency direction so shared core never imports
   backend code and backend code never owns routing, retries, verdicts, fanout,
   or the view model?
7. How is the internal registry kept non-public, with no external discovery,
   versioned public contract, or compatibility promise, while still being a
   real internal extension point and allowing the test-only host backend to
   prove the seam?
8. What is the rollback boundary for this refactor, given that the pipeline
   format, CLI, storage, and user-visible behavior must remain unchanged?

## Relationship to other units

- Unit 6 is closed as a successful AKS proof of concept. Its implementation
  remains on `loop/fanout/unit-6` and is never deployed or merged.
- Unit 7 removes the local product fork that would make a backend package drag
  a second control plane with it. It does not add the Kubernetes backend.
- Unit 14 is the public backend plugin API. It turns the internal contract into
  a versioned external package contract with discovery, compatibility,
  documentation, support, and trust requirements.
- Unit 15 carries the deferred Kubernetes/AKS architecture as an external
  plugin, plus the cloud topology, credential handling, cloud fanout and
  serving direction, and the full unit-6 Keep/Adapt/Retire reuse matrix.
- The earlier unit-7 Linux-native intent is superseded history, not current
  scope.

## Sources

- User scope decision, 2026-12-05, including: "Ok, make the backend internally
  pluggable", "Record a public plugin api intent as the next follow-up unit",
  and "Amend the AKS intent so that it would be an external plugin".
- Unit-7 requirement answers, 2026-12-05.
- Unit-6 proof-of-concept closeout:
  `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md`.
- `src/fabriek/engine/isolation.py`, `engine/graph.py`, `engine/stages.py`,
  `engine/fanout.py`, `engine/repo_fanout.py`,
  `engine/fanout_progress.py`.
- `src/fabriek/viz/page.py`, `viz/server.py`, `viz/runs_view.py`.
- `tests/test_graph.py`, `tests/test_repo_fanout.py`, `tests/test_viz.py`,
  `tests/test_isolation.py`, `tests/test_stages.py`, `tests/test_qa_e2e.py`.
