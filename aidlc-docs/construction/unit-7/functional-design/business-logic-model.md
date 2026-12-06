# Unit-7 Functional Design - Business Logic Model

> **Status: APPROVED (2026-12-05T19:27:25Z).**
> The model is technology-agnostic. It names the existing local modules only
> where the application design already binds a component, so the implementing
> agent can map the model to code without inventing a new architecture.

## Core flows

### 1. Start a v2 run

1. The CLI or programmatic entry point loads the pipeline and resolves the
   subject through the existing document-loader path.
2. `EngineComposition` builds the internal registry, registers the Docker
   provider, and selects the requested backend. Normal CLI use selects Docker.
3. The provider opens one run-scoped `BackendSession`.
4. The session prepares the run workspace and resources.
5. `Run.start()` records identity, subject, pipeline, attempt 1, and the
   maximum attempt count.
6. The `GraphRunner` receives the active session and begins traversal.

The run is not marked successful at startup. Startup failures are loud and
close the session.

### 2. Execute one step

This flow covers sandbox execution. A host-side built-in action, currently
`commit`, runs its trusted stage-layer function instead; it never builds an
`ExecutionRequest` and never enters the backend.

1. The stage node resolves its step config, mount set, egress policy,
   companions, timeout, environment, and command.
2. The stage node builds one `ExecutionRequest` and calls `StepExecutor`.
3. `StepExecutor` calls `session.provision` for the step setup, then
   `session.execute` with the prepared request.
4. The backend returns one `BackendResult`. It contains execution facts only.
5. The stage node computes the step outcome and verdict:
   - exit code 0, not timed out, no retry target, and the verdict rule passes
     or is unverifiable: `PASSED`.
   - non-zero exit, timeout, cancellation, or a failing verdict: `FAILED` or
     the existing retry path.
6. `Run.begin_step()` created the attempt before execution. `Run` records the
   completed `StepAttempt`.
7. The graph decides routing and retries. `Run.request_retry()` records the
   target when the graph chooses to retry.
8. The checkpointer persists the projected `LoopState` after the node.

The backend never sees the verdict or the next-step decision.

### 3. Retry and resume

1. The bump node receives the retry target from the stage node.
2. The graph increments the attempt and re-enters the target step.
3. `Run` records the new attempt number and keeps previous attempts.
4. A resumed run reads the latest v2 checkpoint. If the checkpoint is missing
   or unreadable, the runner raises a loud error naming the path. It does not
   create a fresh run.
5. Existing rerun-on-resume steps remain graph concerns. Replay is recorded
   separately and does not consume the `max_attempts` retry budget.

### 4. Finish, interrupt, and close

1. On success, the graph reaches the success terminal and `Run.succeed()`.
2. On hard failure, the failing node records the failure class and
   `Run.fail()`.
3. On Ctrl+C/SIGINT interruption, `Run.cancel()` records `CANCELLED` and the
   engine requests `session.cancel` for cleanup. There is no separate CLI or UI
   cancel command.
4. The engine calls `session.export` when the run contract requires an export,
   then `session.close` exactly once. Close is idempotent.
5. The final `RunSnapshot` feeds the view read model and the local history.

### 5. Run a fanout

1. The fanout entry point parses the manifest or the in-repo entries and
   selects exactly one backend for the whole fanout.
2. `Fanout.plan()` validates entries and records the backend name.
3. The local `FanoutLauncher` starts child processes and reports planned,
   started, final, and repository-outcome events.
4. `FanoutEntry` methods record each entry transition.
5. A child failure marks that entry and repository failed. Siblings continue.
6. Ctrl+C/SIGINT interruption calls `Fanout.cancel()`, which aborts active
   entries and requests launcher cancellation for cleanup.
7. `Fanout.finish()` computes the final outcome and exit code.
8. The page reads `Fanout.snapshot()`. The aggregate is in memory only and is
   lost on process exit.

### 6. Read the UI payloads

1. The viz server asks `ViewReadModel` for the graph page, stage page, fanout
   page, history page, or stats page.
2. The read model pulls a `RunSnapshot` from the run source, a
   `FanoutSnapshot` from the fanout source, or a history record from the
   existing reporting sources.
3. The read model returns the existing payload shape. It does not render HTML,
   serve HTTP, mutate state, or compute reporting metrics.

### 7. Prove the seam with the host backend

1. A test builds the real registry through `EngineComposition`.
2. The test registers `HostProcessBackendProvider` through the same
   `register` path used by Docker.
3. The test selects the host provider by name.
4. The test runs a minimal real pipeline through the shared orchestration and
   `StepExecutor`.
5. The test asserts that the host provider was selected by the factory. It
   does not monkeypatch `startup_sandbox`.

## Algorithms

### Step outcome calculation

Inputs:

- `BackendResult` exit code, timeout flag, and backend name.
- The step's verdict configuration.
- The graph's retry target, when any.

Decision order:

1. If the attempt was cancelled: `CANCELLED`.
2. If the backend timed out or exited non-zero: `FAILED`; the stage node may
   request a retry target.
3. If a verdict is configured:
   - `pass` or `unverifiable`: `PASSED`.
   - `fail`: `FAILED`.
   - missing or ambiguous: existing retry path.
4. If no verdict is configured: `PASSED` only when exit code is 0, the attempt
   did not time out, and no retry target remains.
5. Any other case is a failure. The run never reports `PASSED` for a failed
   action or command.

### Checkpoint projection

`Run.to_checkpoint_state()` maps the aggregate to the existing `LoopState`
keys:

- `subject`
- `attempt`
- `max_attempts`
- `notes`
- `failed`
- `failed_step`
- `resume_target`
- `resume_prefix`
- `outcome`
- `step_verdicts`
- `failure_class`
- `mechanical_notes`
- `verified_state`
- `retry_target`
- `thread_id`
- `brief_hashes`
- `brief_retries`
- `artifacts`
- `state_dir`
- `commit_allowed`
- `tooling_paths`
- fanout metadata when present

`Run.from_checkpoint_state()` reverses the mapping. V2 does not need to read
v1 checkpoints; a v1 checkpoint is outside the projection contract and is not
migrated.

### Fanout final outcome

1. Start with success.
2. For every repository: no entries or a non-success repository outcome means
   failure.
3. For every entry: any state other than `PASSED` means failure.
4. An interrupted fanout is `CANCELLED`, not `SUCCEEDED`.
5. Exit code is 0 only when the fanout is successful and not cancelled.
6. Child failures do not change the sibling entries; only interruption of the
   parent process does.

### Fanout snapshot

1. Acquire the aggregate lock.
2. Copy each entry into a row with repo, source, branch, state, age, and live
   URL.
3. Count runs, passed entries, and failed, aborted, or skipped entries.
4. Compute elapsed time from the aggregate timestamps.
5. Release the lock and return the immutable snapshot.

The HTTP server may read the snapshot from another thread. It never mutates
the aggregate.

### Backend selection

1. The registry receives a provider and checks the name.
2. A duplicate name is a loud error.
3. Selection looks up the name; an unknown name is a loud error listing the
   registered names.
4. The provider opens a session. The registry does not own session lifecycle.
5. Normal CLI composition registers Docker first. Tests may pass an explicit
   registry with the host provider.

## Data flow

### Run flow

```mermaid
flowchart LR
    CLI[CLI or programmatic entry] --> COMP[EngineComposition]
    COMP --> REG[BackendRegistry]
    REG --> PROV[BackendProvider]
    PROV --> SESS[BackendSession]
    CLI --> RUN[Run aggregate]
    SESS --> RUN
    RUN --> GRAPH[GraphRunner and stage nodes]
    GRAPH --> STEP[StepExecutor]
    STEP --> SESS
    STEP --> RESULT[BackendResult]
    RESULT --> GRAPH
    GRAPH --> RUN
    RUN --> CKPT[LoopState and SQLite checkpoint]
    RUN --> VIEW[RunSnapshot and ViewReadModel]
```

### Fanout flow

```mermaid
flowchart LR
    ENT[Fanout entry point] --> FAN[Fanout aggregate]
    FAN --> LAUNCH[FanoutLauncher]
    LAUNCH --> CHILD[Child runs]
    CHILD --> EVENTS[planned, started, final, repo outcome]
    EVENTS --> FAN
    FAN --> SNAP[FanoutSnapshot]
    SNAP --> VIEW[ViewReadModel and landing page]
```

### View flow

```mermaid
flowchart LR
    RUN[RunSnapshot] --> VIEW[ViewReadModel]
    FAN[FanoutSnapshot] --> VIEW
    HIST[Reporting history sources] --> VIEW
    VIEW --> PAYLOAD[Existing page and data payloads]
```

## Error handling

- Expected conditions return typed results or typed backend errors. They do
  not throw generic exceptions.
- A missing checkpoint on resume, an unknown backend, a duplicate backend, a
  duplicate step attempt, an invalid fanout entry, or an unreadable run is a
  loud error naming the affected identity.
- A backend close failure is logged loudly, but the run outcome is not
  rewritten.
- A child failure in a fanout is recorded and does not abort siblings.
- No silent fallback may convert an error into a success, a fresh run, or a
  relaxed safety boundary.

## PBT targets (PBT-01/PBT-03)

| Property | Target | Hypothesis strategy |
| --- | --- | --- |
| Run projection round-trip | `Run.to_checkpoint_state()` then `Run.from_checkpoint_state()` | Generate v2 run fields, attempts, verdicts, artifacts, notes, and timestamps; assert equality for all persisted fields |
| Step outcome invariants | `StepAttempt.complete()` and outcome calculation | Generate exit codes, timeout flags, verdict values, and retry targets; assert `PASSED` only under the approved conditions |
| Attempt identity | `Run.begin_step()` | Generate step names and attempt numbers; assert duplicate `(step, attempt)` is rejected |
| Fanout final outcome | `Fanout.exit_code()` | Generate entry and repo outcomes; assert 0 only when all entries passed and all repos succeeded |
| Interruption isolation | `Fanout.cancel()` and child failure | Generate mixed entry sets; assert child failure leaves siblings unchanged and parent interruption aborts active entries |
| Snapshot consistency | `Fanout.snapshot()` | Generate concurrent event sequences; assert the snapshot is internally consistent and immutable |
| Registry name invariants | `BackendRegistry.register()` and `get()` | Generate names and duplicate sequences; assert duplicate and unknown names fail loudly |
| View payload stability | `ViewReadModel` | Generate run and fanout snapshots; assert the existing payload keys and values are stable for the same input |

## Key decisions (from Domain Exposition)

| Decision | Rule |
| --- | --- |
| Q-FD1 | `Run` and `Fanout` are aggregate roots; attempts and entries are dependants; `BackendSession` is a run-scoped handle |
| Q-FD2 | Existing SQLite run state and checkpoint shape remain authoritative for v2-created runs; v1 data is ignored |
| Q-FD3 | The backend session is a run-scoped execution handle; the engine drives lifecycle transitions |
| Q-FD4 | Step attempts own outcomes and backend results; stage nodes and graph decide routing, retries, and verdicts |
| Q-FD5 | One fanout aggregate; one backend per fanout; child failure does not cancel siblings; progress is in memory only |
| Q-FD6 | Single local operator; engine owns orchestration; backend executes prepared work only |

## Remediation amendment 2026-12-06 (plan 086)

- **Checkpoint `step_attempts` mapping**: `Run.to_checkpoint_state()` writes
  `step_attempts` as the serialized attempt list. `Run.from_checkpoint_state()`
  reads `step_attempts` first and falls back to the completed `step_results`
  tuple for a pre-remediation v2 checkpoint. The terminal Run hydrates from the
  final `LoopState` and overlays the live attempt list, so verdicts, artifacts,
  notes, verified state, brief hashes, and the retry target are never lost.
- **Cancellation**: `KeyboardInterrupt` and the CLI SIGTERM path
  (`SystemExit(143)`) cancel the live `Run` and backend session, write only
  attempts absent from the checkpoint (the append reducer rejects duplicates),
  and still export and close in `finally`. Close remains the
  resource-reaping guarantee; cancellation is best effort.
- **Composition**: `_run_pipeline` creates one fresh `Run` or resumes one, and
  attaches it to the runtime before the graph executes. `Docker` is a peer
  backend constructed directly by its provider; no engine sandbox factory or
  payload adapter is injected.
