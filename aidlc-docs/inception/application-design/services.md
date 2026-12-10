# Unit 15 Services - Kubernetes/AKS External Backend Plugin

**Status:** GENERATED - AWAITING APPROVAL (2026-12-07)

## Purpose

This is a descent audit, not a service catalogue. It explains where each piece
of behavior lives after unit 15, why no new service layer is introduced, and
which layer owns each decision. Unit 15 adds a remote execution adapter. It does
not add a second application, a repository layer, or a durable service.

## Descent method

The audit starts from the behaviors the unit must deliver and follows each one
down to its existing owner:

1. Pipeline traversal, step scheduling, retries, verdicts, routing, attempt
   accounting, and run state already live in the shared engine.
2. Fanout grouping, entry state, interruption, and the local parent already live
   in the shared fanout aggregate and local fanout launcher.
3. The view model, graph, stage page, history, and fanout page already live in
   the shared view and viz packages.
4. The public plugin contract already defines the provider/session boundary.
5. The only genuinely new behavior is Kubernetes execution mechanics:
   credentials, PVCs, Jobs, transfers, logs, egress, cleanup, and recovery.

The last group is deliberately not promoted to a service. It is a run-scoped
adapter behind the public session protocol. It has no independent API, no
queue, no scheduler, no durable run store, and no long-lived process.

## Behaviour ownership

| Behavior | Owner after unit 15 | Location | Why not a service |
|---|---|---|---|
| Load pipeline and resolve extensions | Fabriek engine | `fabriek.engine.graph`, `fabriek.engine.registry` | Existing application entry point. A plugin cannot import it. |
| Select one backend for a run or fanout | Fabriek engine composition | `fabriek.engine.compose`, `fabriek.engine.repo_fanout` | Existing composition and CLI behavior. The plugin only supplies a registration entry. |
| Traverse the stage graph | Fabriek engine | `fabriek.engine.graph` | Shared orchestration. The plugin never sees the graph. |
| Execute one prepared operation | Shared `StepExecutor` and the selected session | `fabriek.core.orchestration`, plugin session | The executor calls the public session. There is no second executor. |
| Decide pass, fail, retry, or route | Fabriek engine and routers | `fabriek.engine.stages`, `fabriek.engine.graph` | Verdicts and retries are core-owned. The plugin returns facts only. |
| Record attempts and run state | Shared run aggregate and SQLite checkpoints | `fabriek.core.run`, `fabriek.engine.graph` | The local run store remains authoritative. The plugin has no run store. |
| Group a fanout and track entries | Shared fanout aggregate and local parent | `fabriek.core.fanout`, `fabriek.engine.fanout_progress`, `fabriek.engine.repo_fanout` | One backend for the whole invocation; each child is an independent run. |
| Render graph, stage, history, fanout pages | Shared view and viz | `fabriek.core.view`, `fabriek.viz` | No cluster UI is added. Backend lines reach the existing console capture. |
| Open one run-scoped backend session | Plugin provider | `fabriek_kubernetes/provider.py` | A factory, not a service. No shared state between runs. |
| Serialize one run's lifecycle | Plugin run supervisor | `fabriek_kubernetes/concurrency/supervisor.py` | One command queue per session, not a durable queue or service. |
| Serialize one profile's ensure and prune | Plugin profile supervisor | `fabriek_kubernetes/concurrency/supervisor.py` | One Lease per profile, not an egress service. |
| Authenticate to Kubernetes | Plugin credential resolver | `fabriek_kubernetes/credentials.py` | An adapter concern. Fabriek never holds cloud credentials. |
| Create and size the run PVC | Plugin run volume | `fabriek_kubernetes/workspace/volume.py` | Run-scoped resource lifecycle. No independent persistence API. |
| Seed and export the workspace | Plugin archive, transfer, and export mirror | `fabriek_kubernetes/workspace/` | Execution mechanics behind the public `prepare` and `export` calls. |
| Submit and observe one Job | Plugin Job runner | `fabriek_kubernetes/execution/jobs.py` | The public `execute` call is the only entry. There is no separate scheduler. |
| Stream and retain logs | Plugin log streamer | `fabriek_kubernetes/execution/logs.py` | The public `logs` iterator is the only entry. The engine owns the consumer. |
| Render egress profiles and per-run policy | Plugin egress components | `fabriek_kubernetes/egress/` | Cluster resources, not an egress service. The trusted proxy is a data-plane Deployment. |
| Cancel the active Job | Plugin session and Job runner | `fabriek_kubernetes/session.py` | The public `cancel` call. The engine decides whether the run is cancelled. |
| Recover labelled orphans | Plugin reaper and ledger | `fabriek_kubernetes/recovery.py` | A bounded recovery path, not a controller or reconciler. |
| Clean up run resources | Plugin cleanup coordinator | `fabriek_kubernetes/cleanup.py` | Close-path bookkeeping, not a lifecycle service. |
| Conformance and release evidence | Test and release assets | `fabriek_kubernetes/tests`, plugin docs | Tests and documentation are not runtime services. |

## Why no service layer

A service layer would add an interface, lifecycle, and deployment surface
without a caller that needs it.

- There is no cluster-side API, so there is no request routing or
  authentication service to own.
- There is no durable queue, so there is no worker claim service or scheduler
  service to own. The Kubernetes Lease is a coordination primitive, not a
  service.
- There is no remote run store, so there is no repository abstraction to
  introduce.
- The session already scopes every operation to one run. A service object would
  duplicate that scope.
- The shared engine already owns the only application-level orchestration.
  Extracting it would recreate the second control plane unit 7 removed.

The plugin uses plain objects with constructor injection. `ClusterGateway` is
an infrastructure port, not a repository: it exposes Kubernetes API operations,
not domain queries. There is no ORM, no schema migration, and no database in
the plugin.

## Why no repository layer

The only durable state is:

1. The local SQLite run store and checkpoint database, owned by Fabriek.
2. The run-scoped PVC, owned by the plugin and deleted after export or
   abandonment.
3. The plugin-local recovery ledger, a small JSON file under the state dir.

None of these is a domain repository. The PVC holds a workspace, not records.
The ledger holds resource names and export state for crash recovery, not run
history. The SQLite store is untouched by unit 15 and is never opened by the
plugin.

## Application flow

1. The operator runs `fabriek <pipeline> --backend kubernetes`.
2. Fabriek loads the pipeline and the explicit `extensions:` ref.
3. `KubernetesExtension.register` calls `provider.check_version()` and
   `registry.add_backend` with `KubernetesBackendProvider`.
4. Composition resolves the one backend selection for the run or whole fanout.
5. The provider opens one `KubernetesBackendSession`.
6. Fabriek calls `prepare`. The session acquires the run Lease and the local
   workspace guard, ensures the PVC and network boundary, streams the filtered
   archive, and returns the local workspace as the prepared root.
7. Each step calls `provision` and `execute`. Each execute creates one labelled
   Job, streams logs, waits for a terminal state, and returns facts.
8. The engine records the attempt, decides the verdict, routes, and retries as
   its own policy. The plugin never retries.
9. Before a marked host action such as `commit`, the engine calls `export`. The
   session transfers the PVC archive and mirrors declared writable paths.
10. At run end, the engine calls `export` again and then `close`. Close deletes
    run resources and deletes the PVC only after a successful export or
    explicit abandonment.
11. On interruption, `cancel` deletes the active Job. The engine records the
    cancelled run. The run resource set is preserved for a later export.
12. A later attempt with the same run ID acquires the run Lease, reads the
    ledger, adopts or reaps matching resources, and never creates a second Job
    for the same work.

## Ownership matrix

| Decision | Fabriek | Plugin |
|---|---|---|
| Which steps exist and in what order | Owns | Must not know |
| Whether a step passed | Owns | Returns exit code, timeout, output |
| Whether to retry and with what attempt number | Owns | Sets Job retries to zero |
| Which backend runs a fanout | Owns | Registers one provider |
| Whether a fanout entry is passed or failed | Owns | Returns session facts |
| Run status, checkpoints, history | Owns | No run store |
| Graph, stage, history, fanout pages | Owns | No UI |
| Which namespace, image, storage class, profile | Supplies through `backend_config` | Validates and applies |
| How a Job is created, watched, and cancelled | Must not know | Owns |
| How the workspace is seeded and exported | Calls `prepare` and `export` | Owns mechanics |
| Whether the workspace copy may be deleted | Sets the export contract | Enforces preservation |
| How egress is enforced | Must not know | Owns profiles, proxy, policy |
| Where logs are displayed | Owns the view | Emits ordered events and console lines |
| Orphan recovery mechanics | Must not know | Owns ledger, reaper, bounds |

## State and persistence

| State | Store | Lifetime | Authoritative for |
|---|---|---|---|
| Run, attempts, verdicts, checkpoints | Local SQLite through the shared run model | Across resumes | Run history and routing |
| Fanout entries and outcome | In-memory shared aggregate plus local parent | One invocation | Entry state and landing page |
| Workspace under execution | Per-run ReadWriteOnce PVC | Until export or abandonment | Files changed by remote steps |
| Resource recovery index | JSON ledger under the state dir | Until cleanup completes | Re-adoption, export, abandonment |
| Retained session log | Process memory plus run output | One session | Operator diagnosis |
| Egress proxy resources | Kubernetes namespace | Profile lifetime | Shared egress path |

The plugin never writes the run store, the checkpoint database, or the fanout
aggregate. The ledger is not a second run store: it contains no step attempts,
verdicts, retry counts, or pipeline state.

## Failure paths

| Failure | Owner | Result |
|---|---|---|
| Missing kubeconfig | Plugin provider | `BackendAuthenticationError` before prepare |
| Namespace or PSA invalid | Plugin session | `BackendConfigurationError` before a Job |
| PVC too small or not expandable | Plugin run volume | `BackendConfigurationError` before a Job |
| Seed or transfer failure | Plugin transfer | `BackendExecutionError`; partial seed deleted |
| Job command failure | Engine | `BackendResult` with nonzero exit; engine routes or retries |
| Job deadline | Plugin runner | `BackendResult(timed_out=True)`; engine fails the step |
| Log stream failure | Plugin log streamer | `BackendExecutionError`; no silent run |
| Export failure | Plugin export mirror | `BackendExecutionError`; run resource set preserved; run fails |
| Cancellation | Plugin session plus engine | Active Job deleted; run recorded cancelled |
| Cleanup failure | Plugin cleanup coordinator | `BackendCleanupError`; original outcome not overwritten |
| Local process kill | Plugin ledger and reaper | Next attempt adopts or reaps labelled resources |

No failure is converted into success. No cleanup deletes the only workspace copy
without a completed export or explicit abandonment. No plugin error is reported
as a passing step.

## Result

Unit 15 introduces one adapter package, one provider, one session type, and a
set of run-scoped collaborators. It introduces no service layer, no repository
layer, no new database, no control plane, and no second view model. The shared
engine remains the only orchestrator.
