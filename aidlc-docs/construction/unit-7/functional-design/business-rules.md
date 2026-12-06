# Unit-7 Functional Design - Business Rules

> **Status: APPROVED (2026-12-05T19:27:25Z).**
> Each rule rests on an approved requirement, an Application Design decision,
> or a Domain Exposition answer recorded in
> `aidlc-docs/construction/plans/unit-7-functional-design-plan.md`.

## Run lifecycle

- **BR-RUN-1 Identity**: One `Run` represents one local pipeline execution.
  Its identity is stable for the life of the run and is the identity used by
  the checkpoint thread. Empty or missing identity is a loud error.
- **BR-RUN-2 Start**: A run starts in `PENDING`, receives the pipeline and
  subject, and enters `RUNNING` when the first step attempt is created.
- **BR-RUN-3 Terminal states**: `SUCCEEDED`, `FAILED`, and `CANCELLED` are
  terminal. A terminal run accepts no new step attempt. Only an explicit
  operator resume of a v2 checkpoint may reopen execution, and it resumes from
  a recorded entry point rather than restarting silently.
- **BR-RUN-4 Success**: A run becomes `SUCCEEDED` only when the graph reaches
  the success terminal. A backend result alone cannot mark a run successful.
- **BR-RUN-5 Failure**: A hard stage failure moves the run to `FAILED` and
  records `failed_step` and `failure_class` when known. A retryable stage
  failure does not move the run to `FAILED`; it records the retry target and
  the next attempt.
- **BR-RUN-6 Process interruption**: Unit 7 adds no user-facing cancel command
  or UI control. The existing Ctrl+C/SIGINT interruption path remains the only
  operator stop path. It stops new step attempts, requests backend session
  cancellation for cleanup, and leaves already-written artifacts and checkpoint
  state intact.
- **BR-RUN-7 Resume**: Resume reads the latest v2 checkpoint and restores the
  recorded run state. A missing checkpoint for an explicitly resumed run is a
  `StepRunnerError`-equivalent loud failure naming the path. It is never
  treated as a fresh run.
- **BR-RUN-8 Retry budget and replay**: `max_attempts` comes from the pipeline
  config or the CLI override and bounds the graph's retry cycles. It does not
  bound resume-prelude replay or total step invocations. A resumed run may
  re-run `rerun_on_resume` steps without incrementing the retry budget. Replay
  is recorded separately from `attempt_no`; the graph decides retries and the
  aggregate only records the result.
- **BR-RUN-9 Checkpoint projection**: `Run.to_checkpoint_state()` writes the
  existing `LoopState` shape, including subject, attempt, max attempts,
  artifacts, notes, verdicts, verified state, failure class, failed step,
  retry target, brief hashes, and brief retries. Unknown v2 fields must not be
  silently dropped. `Run.from_checkpoint_state()` reverses the projection.
- **BR-RUN-10 V1 data**: V1 run history and checkpoints are outside the v2
  model. They are ignored, not migrated. V2 never automatically deletes or
  overwrites v1 files; cleanup is an explicit operator action.
- **BR-RUN-11 No backend authority**: No backend may change run status, choose
  a retry target, set a verdict, or mark a run complete. Those are engine
  decisions recorded by `Run` and the stage nodes.

## Step attempts and outcomes

- **BR-STEP-1 Attempt identity**: A step attempt is unique by
  `(step_name, attempt_no)` inside its run. A duplicate attempt is a loud
  error, not a replacement.
- **BR-STEP-2 Attempt ownership**: A `StepAttempt` owns its backend result,
  outcome, failure class, verified facts, artifact, and timestamps. The run
  owns the collection.
- **BR-STEP-3 Outcome source**: The stage node derives the step outcome from
  the backend result and the step's verdict rules. The backend result supplies
  exit code, timeout flag, output, duration, and workspace-write flag only.
- **BR-STEP-4 Verdict gate**: A step with verdict configuration passes only
  when its decision is `pass` or `unverifiable`. A step that fails, times out,
  is cancelled, or carries an unresolved retry target is not `PASSED`, even
  when it has no verdict configuration.
- **BR-STEP-5 Action and command failures**: A non-zero action or command exit
  must produce a failed or retryable result. A run must never report `PASSED`
  with exit code 0 for a step that actually exited non-zero.
- **BR-STEP-6 Retry recording**: When the graph decides to retry, the run
  records the next attempt and the retry target. Previous attempt outcomes
  remain in the active process attempt history; the checkpoint persists the
  attempt number, verdicts, artifacts, notes, and retries that are the
  existing attempt record. V2 does not add an attempt-history table.
- **BR-STEP-10 Trusted host built-ins**: A host-side built-in action (currently
  `commit`) executes as a trusted stage-layer function and never enters
  `StepExecutor`. It keeps its existing safety gates and never runs in the
  sandbox. Only sandbox action scripts, commands, agent calls, and brief calls
  use the shared executor.
- **BR-STEP-7 Failure classification**: Structural failures keep the existing
  `FailureClass` vocabulary. A step attempt records the class it was given; it
  does not invent a new class.
- **BR-STEP-8 No backend verdict**: A backend cannot return a verdict or a
  retry recommendation that the graph follows. It returns execution facts.
- **BR-STEP-9 Step result projection**: `StepAttempt.to_step_result()` yields
  the immutable step result used by the run snapshot, checkpoint projection,
  and view payload. It must be stable and serializable.

## Backend session

- **BR-SESSION-1 Run scope**: One backend session is opened per run. It is a
  run-scoped handle, not a persistent entity and not a per-step global.
- **BR-SESSION-2 Lifecycle order**: The engine drives `prepare`, zero or more
  `provision` calls, zero or more `execute` calls, optional `export`, optional
  `cancel`, and exactly one `close`. The backend does not decide the order.
- **BR-SESSION-3 Provision**: `provision` runs the step setup hook into the
  prepared workspace. Provisioning is per step and is not a run-start action.
- **BR-SESSION-4 Execution request**: `execute` receives one prepared
  `ExecutionRequest` and returns one `BackendResult`. It contains no routing,
  retry, verdict, fanout, or view data.
- **BR-SESSION-5 Typed errors**: Expected failures return typed backend errors
  or `Result` values. A backend must not throw a generic exception for an
  expected timeout, cancellation, or missing resource.
- **BR-SESSION-6 Cancellation**: `cancel` requests cancellation of active
  run-scoped work. It is idempotent. It does not delete run history or mark
  the run successful.
- **BR-SESSION-7 Close**: `close` is idempotent, runs on success and failure,
  and reaps containers, proxies, temporary files, and audit handles. A close
  failure is logged loudly but does not rewrite the run outcome.
- **BR-SESSION-8 Capabilities**: A provider declares its capabilities. The
  engine must not call an operation the provider does not declare. The local
  Docker provider supports the full local lifecycle; the test host provider
  supports the subset needed to prove the seam.
- **BR-SESSION-9 No authority**: The session cannot cancel another run, change
  another run's state, or alter the view payload. It only serves its own run.

## Fanout

- **BR-FAN-1 One aggregate**: One `Fanout` owns the entry set, backend choice,
  interruption state, final outcome, and view snapshot. It is in memory only.
- **BR-FAN-2 One backend**: Exactly one backend is selected for the whole
  fanout. Mixed-backend and per-entry backend selection are out of scope for
  v2.
- **BR-FAN-3 Entry identity**: An entry is identified by repository plus slug.
  Duplicate entries are rejected at planning time.
- **BR-FAN-4 Child failure**: A child failure marks that entry failed and that
  repository unsuccessful. It does not abort sibling entries, sibling
  repositories, or the fanout. Siblings continue to completion.
- **BR-FAN-5 Operator interruption**: Unit 7 adds no fanout cancel command or UI
  control. Ctrl+C/SIGINT interruption of the parent process marks active
  entries `CANCELLED` or `ABORTED`, requests launcher cancellation for cleanup,
  and finishes the aggregate as `CANCELLED`.
- **BR-FAN-6 Final outcome**: `Fanout.exit_code()` is 0 only when every entry
  passed and every repository reported success. Any failed, aborted, skipped,
  or missing entry yields exit code 1.
- **BR-FAN-7 Repository outcome**: A repository with no entries is not a
  success. A repository that failed before reporting entries gets a synthetic
  failed or aborted row for the page.
- **BR-FAN-8 In-memory loss**: Fanout progress is lost when the parent process
  exits or crashes. V2 does not add a fanout database or resumable fanout
  state.
- **BR-FAN-9 Snapshot safety**: `Fanout.snapshot()` takes the fanout lock and
  returns a consistent copy. The HTTP server reads only the snapshot; it never
  reads or mutates the mutable entry list.
- **BR-FAN-10 Launcher authority**: The local launcher starts and observes
  child processes. It does not decide entry states, final outcome, or page
  shape; it reports events to the aggregate.

## View reads

- **BR-VIEW-1 Read only**: `ViewReadModel` reads run and fanout snapshots and
  returns existing payload shapes. It never mutates a run, step, or fanout.
- **BR-VIEW-2 Current UI**: The fanout page, graph page, stage detail, history,
  status, verdicts, artifacts, charts, and filters keep their current visual
  and behavioral contract.
- **BR-VIEW-3 No backend reads**: A view never reads backend-specific state.
  It reads the shared run snapshot and fanout snapshot.
- **BR-VIEW-4 No metrics computation**: Reporting metrics remain in the
  reporting layer. The view read model only assembles the payload.
- **BR-VIEW-5 V2 history only**: History reads only v2-created runs. V1 run
  history and checkpoints are not exposed through the v2 view and are not
  rewritten. V1 files remain untouched for explicit operator cleanup.
- **BR-VIEW-6 Failure**: A missing run, missing fanout, or invalid filter
  returns the existing error shape; the view does not fabricate a run.

## Backend registry and composition

- **BR-REG-1 Named registration**: Providers register under a stable name.
  Duplicate names are a loud error.
- **BR-REG-2 Unknown name**: Selecting an unregistered backend is a loud
  error naming the requested backend and the registered names.
- **BR-REG-3 Docker default**: Docker is the only supported production backend
  and the default in normal CLI use.
- **BR-REG-4 Test host backend**: The host-process backend is registered only
  by explicit test or prototype injection. It is never exported from the
  runtime package and is not user-selectable.
- **BR-REG-5 Real factory**: Tests select the host backend through the real
  registry and factory path. They must not monkeypatch the old
  `startup_sandbox` function to prove the seam.
- **BR-REG-6 No discovery**: V2 performs no entry-point discovery, no runtime
  download, and no external plugin loading. That is unit 14's public contract.
- **BR-REG-7 Dependency direction**: Shared core imports no backend package.
  Docker and host adapters depend on the core port, not the reverse.

## Actors and authority

- **BR-ACTOR-1 Single operator**: One local operator acts through the existing
  CLI and local UI. V2 adds no login, remote API, tenancy, or multi-user role.
- **BR-ACTOR-2 Engine authority**: The engine owns orchestration, traversal,
  routing, retries, verdicts, fanout grouping, and view shape.
- **BR-ACTOR-3 Backend authority**: A backend executes prepared work and
  reports execution facts. It cannot start, cancel, or observe another run, and
  it cannot change the final view.
- **BR-ACTOR-4 Credentials**: The operator's existing local Docker and LLM
  credentials remain the credential source. V2 adds no credential store or
  remote credential path.

## Data and safety boundaries

- **BR-DATA-1 V2 store**: The existing SQLite run state and loop-checkpoint
  shape is the persisted store for v2-created runs. V2 writes only
  `loop-checkpoints-v2.sqlite` under `state_dir` and never opens the legacy
  `loop-checkpoints.sqlite`. No v1 migration is part of v2.
- **BR-DATA-2 V1 boundary**: V1 run history and checkpoints are ignored. They
  are not migrated, rewritten, or automatically deleted.
- **BR-DATA-3 Safety preservation**: Existing sandbox isolation, egress
  policy, secret redaction, path containment, git credential handling, and
  failure-loud behavior remain in force. A refactor must not weaken them.
- **BR-DATA-4 No new surface**: V2 adds no network listener, remote endpoint,
  plugin API, or multi-tenant control plane.
- **BR-DATA-5 Failure handling**: Expected failures return typed results.
  Unexpected failures are loud, name the affected step or resource, and do not
  silently fall back to a less safe or less correct path.


## Non-functional rules

- **BR-NFR-1 Regression gate**: The full existing suite, Docker integration,
  and real local Docker plus real LLM end-to-end journey pass. A test that
  asserted a v1 compatibility behavior replaced by v2 must be rewritten to
  assert the v2 behavior, not deleted to hide a regression.
- **BR-NFR-2 State durability**: V2 checkpoint writes are atomic enough to
  survive process interruption. Resume, interruption cleanup, and failure paths
  do not silently lose, duplicate, or corrupt run state, artifacts, verdicts,
  or the persisted attempt record.
- **BR-NFR-3 Correctness under failure**: Bounded retries, timeouts, failure
  classification, cancellation, and loud errors remain. No new silent fallback
  is introduced.
- **BR-NFR-4 Concurrency**: No quantified ceiling is added. Current local
  concurrency behavior is preserved; correctness takes priority over
  throughput.
- **BR-NFR-5 Performance**: The refactor adds no daemon, broker, network hop,
  or distributed store. The local pipeline and fanout journey are not
  materially slowed.
- **BR-NFR-6 Maintainability and internal pluggability**: Shared modules have
  one-directional dependencies. Backend conditionals do not appear inside
  orchestration. Import guards and registry tests fail on forbidden imports or
  backend-owned decisions.
- **BR-NFR-7 Testability and seam proof**: In-process tests cover orchestration,
  run-state transitions, fanout aggregation, and view projections without
  Docker. The host backend runs a minimal real pipeline through the real
  factory. Real Docker remains the production backend proof.
- **BR-NFR-8 Security**: No new listener, remote endpoint, credential store, or
  trust boundary appears. Redaction, validation, sandbox permissions, and
  egress controls remain effective and tested.
- **BR-NFR-9 Observability compatibility**: Existing console output, audit
  JSONL, run-history fields, viz endpoints, and fanout progress output keep
  their meaning. The producer may move; the contract does not.
- **BR-NFR-10 Portability and dependencies**: Python >=3.12 remains the
  runtime. No new runtime dependency is added for the local refactor.
- **BR-NFR-11 Property-based testing**: Hypothesis remains the framework.
  Round-trip and invariant properties cover the shared run, fanout, and view
  models; failures shrink to reproducible examples.
- **BR-NFR-12 Documentation**: Internal architecture and AIDLC artifacts name
  the shared-core boundary, dependency direction, and unit 14/15 deferral.
  Public docs promise no plugin API or Kubernetes backend in v2.

## Requirements traceability

| Requirement | Rules |
| --- | --- |
| FR-7.1 Local pure refactor only | BR-RUN-1, BR-REG-3, BR-DATA-4 |
| FR-7.2 V2 release and compatibility | BR-RUN-10, BR-DATA-2 |
| FR-7.3 V2 data boundary | BR-RUN-9, BR-RUN-10, BR-DATA-1, BR-DATA-2 |
| FR-7.4 Single orchestration authority | BR-RUN-3 to BR-RUN-11, BR-ACTOR-2 |
| FR-7.5 Backend execution contract | BR-SESSION-1 to BR-SESSION-9, BR-STEP-3, BR-STEP-8 |
| FR-7.6 Dependency direction | BR-REG-7 |
| FR-7.7 One step execution path | BR-STEP-1 to BR-STEP-9, BR-SESSION-2 to BR-SESSION-4 |
| FR-7.8 Shared run model and v2 persistence | BR-RUN-1 to BR-RUN-10, BR-STEP-9 |
| FR-7.9 Shared fanout model | BR-FAN-1 to BR-FAN-10 |
| FR-7.10 Shared view model | BR-VIEW-1 to BR-VIEW-6 |
| FR-7.11 In-memory fanout | BR-FAN-8 |
| FR-7.12 Local operator and credentials | BR-ACTOR-1, BR-ACTOR-4 |
| FR-7.13 Deferred external backend seam | BR-REG-6 |
| FR-7.14 Existing safety boundaries | BR-DATA-3, BR-DATA-5 |
| FR-7.15 End-to-end regression | BR-SESSION-8, BR-REG-5 |
| FR-7.16 Versioned, reversible delivery | BR-REG-7, BR-DATA-1 |
| FR-7.17 Internal backend pluggability | BR-REG-1 to BR-REG-7 |

### Non-functional coverage

| NFR | Rules |
| --- | --- |
| NFR-7.1 Regression gate | BR-NFR-1 |
| NFR-7.2 State durability | BR-RUN-7, BR-RUN-9, BR-STEP-9, BR-NFR-2 |
| NFR-7.3 Correctness under failure | BR-STEP-4 to BR-STEP-7, BR-DATA-5, BR-NFR-3 |
| NFR-7.4 Concurrency | BR-FAN-9, BR-NFR-4 |
| NFR-7.5 Performance | BR-REG-6, BR-DATA-4, BR-NFR-5 |
| NFR-7.6 Maintainability and internal pluggability | BR-REG-1, BR-REG-2, BR-REG-7, BR-NFR-6 |
| NFR-7.7 Testability and seam proof | BR-REG-4, BR-REG-5, BR-NFR-7 |
| NFR-7.8 Security | BR-DATA-3, BR-DATA-4, BR-NFR-8 |
| NFR-7.9 Observability compatibility | BR-VIEW-2, BR-VIEW-5, BR-NFR-9 |
| NFR-7.10 Portability and dependencies | BR-NFR-10 |
| NFR-7.11 Property-based testing | BR-STEP-9, BR-FAN-6, BR-FAN-9, BR-NFR-11 |
| NFR-7.12 Documentation | BR-NFR-12 |
| NFR-7.13 V2 release gate | BR-NFR-1, BR-NFR-10 |

## Remediation amendment 2026-12-06 (plan 086)

- **BR-DATA amendment**: `step_attempts` is persisted inside the existing v2
  `LoopState` mapping. Complete records and explicitly written incomplete
  records (failed or cancelled) survive serialization; a process kill before a
  node returns does not claim crash-mid-node recovery. Duplicate
  `(step_name, invocation_no)` records are a loud error, never a replacement.
- **BR-STEP amendment**: the run retry attempt (`Run.attempt`) mirrors
  `LoopState.attempt` and is updated by the bump node, never by
  `begin_step`. `_from_snapshot` restores invocation numbers, replay flags, and
  the invocation counter. Every stage return path records an attempt, including
  provision failure, agent failure, structural failure, missing dependency,
  capture error, brief coverage exhaustion, and the host-side commit action; a
  failed commit verified fact records `FAILED`, never `PASSED`.
- **BR-SESSION amendment**: `prepare` validates the export the peer backend
  factory already materialised and raises a typed error naming the request when
  it is absent. `export` reports `exported=True` only when at least one
  execution wrote a declared-rw path; read-only and zero-execution runs report
  false with an accurate detail. `cancel` is a best-effort peer delegation;
  `close` remains the resource-reaping guarantee.
