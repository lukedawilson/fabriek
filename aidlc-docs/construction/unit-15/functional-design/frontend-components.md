# Unit-15 Frontend Components - Kubernetes/AKS External Backend Plugin

**Status**: APPROVED (2026-12-07T18:58:34Z). User: "approved".

**Scope**: Frontend and operator-surface impact of the private
`fabriek-kubernetes` distribution. This document records what does not change,
which existing surfaces consume plugin facts, and what is explicitly out of
scope. It adds no browser UI.

## Applicability

Unit 15 adds no new browser UI, page, form, component, route, or design-system
token. It adds no plugin-specific visualization and no cluster dashboard. The
existing local graph, stage, fanout, history, and log surfaces remain the
product surface. They consume the shared run, fanout, and log projections that
Fabriek already owns.

The plugin is an execution backend behind the public session contract. It emits
ordered `LogEvent` values and returns execution facts. Fabriek records those
facts in the shared run model and projects them into the existing views. The
plugin never renders, serves, or owns a view.

## Existing Surfaces

The plugin reuses the shared view model and viz (H7 and H8) and adds no page,
component, route, stylesheet, or frontend dependency.

| Surface | Existing owner | What the plugin contributes | Frontend change |
|---|---|---|---|
| Graph view | Shared view model and viz package | Step execution facts and terminal status; backend identity as run metadata | None |
| Stage view | Shared stage projection | Ordered `LogEvent` lines with step attribution | None |
| Fanout page | Local fanout aggregate and local parent | One status per entry, entry failure isolation, cleanup and preservation outcomes | None |
| History | Shared run store and projection | Backend name, attempt facts, final status, retained log reference | None |
| Log and console capture | Existing console and log projection | Live ordered events, final retained log, lifecycle messages | None |
| Analytics | Shared run model | Duration, timeout, cancellation, and failure counts already projected by the run model | None |
| Operator CLI | Plugin-owned local command | `doctor`, orphan listing, workspace export, abandonment, egress prune | Terminal only |

No surface gains a cluster resource browser, a pod list, a Job list, a PVC list,
a NetworkPolicy viewer, a proxy dashboard, or a second run page.

## LogEvent Projection

The plugin emits `LogEvent` values with `sequence`, `message`, `timestamp`,
`level`, `step`, and optional `payload`.

Projection rules:

1. `sequence` is strictly increasing per session. The plugin emits events in that
   order; the existing log path consumes them in arrival order and does not need
   to re-sort them.
2. `step` attaches the event to the existing stage view when the event belongs
   to a step. Lifecycle events without a step attach to the run-level log.
3. `level` uses `debug`, `info`, `warning`, and `error` from the shared log
   contract. The plugin does not invent a second severity scale.
4. `payload` may carry structured diagnostic fields such as backend name, Job
   role, execution index, or resource role. It never carries a credential, a
   token, kubeconfig content, or a step environment value.
5. Readable lines are mirrored to the existing console capture. The local graph
   and stage views receive progress through that capture, not through a plugin
   UI.
6. The final log is retained for the run through the same stream. No separate
   log viewer is introduced.
7. A broken or missing log stream is a loud failure. The plugin never produces a
   silent run that renders as an empty but successful stage.

## Session Outcome Projection

The shared engine, not the plugin, decides how an outcome appears. The plugin
supplies facts through `BackendResult` and the public error taxonomy.

| Plugin fact | Shared run projection | Surface effect |
|---|---|---|
| `BackendResult(exit_code=0)` | Successful step attempt | Existing success styling on graph, stage, and history |
| `BackendResult` with a nonzero exit code | Failed step attempt; engine decides retry or failure | Existing failure styling and attempt history |
| `BackendResult(timed_out=True)` | Timed-out attempt | Existing timeout or failure presentation |
| `BackendCancelledError` | Cancelled run or cancelled entry | Existing cancellation presentation |
| `BackendExecutionError` | Failed run or failed entry with the public error code | Existing error presentation and log line |
| `BackendCleanupError` | Cleanup failure recorded without overwriting the original outcome | Existing failure or warning presentation |
| `ExportReport(exported=False)` | Completed export with no changes | No new visual state; the run continues normally |
| `ExportReport(exported=True)` | Completed export with changes | No new visual state; the run continues normally |
| Preservation outcome | Run resources retained for recovery | Existing warning or diagnostic line, not a new page |

The plugin does not add a Kubernetes status badge, a cluster health indicator, a
"remote" or "cloud" theme, or a second pass/fail model. Backend identity appears
as ordinary run metadata, the same way Docker identity does today.

## Graph and Stage Views

- The graph view continues to show the pipeline graph, step order, attempts,
  verdicts, and routing. The plugin never sees or renders the graph.
- The stage view continues to show step status and log output. `LogEvent`
  values with a `step` field attach to the existing stage stream.
- A step that becomes several Jobs through an agent terminal invocation still
  appears as one step. The Jobs are execution mechanics; the step remains the
  shared stage entry.
- A provisioning Job is setup, not a step. It may produce run-level log lines
  and a failure, but it does not create a step verdict or a separate stage.
- A retry is a new step attempt, projected by the shared engine. The plugin does
  not add an attempt counter to the UI.
- The plugin does not add a Job or pod drill-down. Resource names and Job status
  appear only as diagnostic log text, never as a new navigation surface.

## Fanout Page

- One backend selection applies to the whole invocation. The fanout page
  continues to show the one selected backend, per-entry progress, and the local
  landing page.
- Each entry has its own run, session, PVC, Jobs, log stream, retry accounting,
  and cleanup. The fanout page shows the shared per-entry facts, not a cluster
  resource tree.
- One entry failure does not stop siblings unless the operator cancels. The
  existing fanout aggregate reflects the failure per entry while the sibling
  entries continue.
- The local parent and local fanout page remain authoritative. There is no
  cluster fanout parent, no remote fanout page, and no cluster-served view.
- A preserved entry workspace is visible as an entry diagnostic and can be
  exported or abandoned through the operator CLI. It is not a new fanout page
  action.

## History and Analytics

- History reads the shared run store. The plugin adds no run record, attempt
  record, verdict, or checkpoint. It returns facts; Fabriek persists them.
- The backend name is ordinary run metadata. It is shown the same way as any
  other backend name.
- Duration, timeout, cancellation, and failure counts come from the shared run
  projection, not from a plugin-side metric store.
- The plugin retains its session log for the run. It adds no second history
  database and no cluster log browser.

## Operator CLI Surfaces

These are terminal commands owned by the plugin. They are not browser frontend
components and are not registered with Fabriek.

| Command | Purpose | Surface |
|---|---|---|
| `doctor` | Check kubeconfig, namespace, PSA labels, service account, storage class, NetworkPolicy capability, image pull access, and version matrix | Terminal pass or fail lines |
| `orphans list` | List labelled resources from an interrupted run or fanout entry | Terminal table |
| `workspace export` | Re-adopt a preserved PVC, export it, then delete the preserved run resources | Terminal progress and result |
| `workspace abandon` | Record explicit abandonment and delete the preserved run resources without an export | Terminal confirmation and result |
| `egress prune` | Remove a proxy only when no live run reference names the profile and no run Lease is held | Terminal result |

The CLI reports resource names, namespaces, and reasons. It never prints a
kubeconfig body, token, certificate, key, command text, or step environment
value.

## No New Frontend Validation

No new browser form validation is introduced. `backend_config` is validated by
the plugin at open, and the operator CLI reports configuration problems as
plain terminal output. The existing pipeline load and schema validation remain
unchanged.

A browser surface never receives a kubeconfig path or content, a cloud token, a
Job manifest, a PVC manifest, or a NetworkPolicy manifest. Those are
operator-local configuration and execution mechanics.

## Out of Scope

- Cluster UI of any kind: pod list, Job list, PVC list, NetworkPolicy viewer,
  Secret viewer, egress proxy dashboard, or namespace browser.
- A plugin-specific graph, stage, fanout, or history page.
- A remote or cluster-served fanout view.
- A second log viewer or a second run page.
- A Kubernetes health or capacity dashboard.
- A plugin theme, icon set, design-system component, or navigation entry.
- Browser calls to the Kubernetes API.
- Multi-tenant, hosted, or cloud-served visualization.
- Changes to the Docker default journey or the existing local viz behavior.

## Requirements Traceability

| Requirement | Frontend evidence |
|---|---|
| FR-15.8 | No cluster control plane, cluster viz, or cluster fanout parent |
| FR-15.9 | Plugin supplies facts only; the shared engine projects outcomes |
| FR-15.10 | Local run store, local fanout parent, and local viz remain authoritative |
| FR-15.37 | Ordered `LogEvent` values with monotonic sequence and retained final log |
| FR-15.38 | A missing or broken log stream fails loudly; no silent run |
| FR-15.39 | Log projection excludes credentials, tokens, and step environment values |
| FR-15.40 | Operator documentation covers install, configuration, cleanup, and troubleshooting; no UI documentation is added |
| FR-15.44 | Cloud fanout, cloud-served viz, and hosted UI are out of scope |
| FR-15.45 | Docker default journey and existing local viz are unchanged |
| NFR-15.11 | Ordered lifecycle and execution events feed the existing graph and stage views without a second UI |
| NFR-15.14 | Operator can install, configure, register, run, cancel, and troubleshoot from documentation and the CLI without reading source |
| NFR-15.15 | Adding the plugin does not change local fanout or local viz for Docker users |
