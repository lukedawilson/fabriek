# Unit 7 convergence blockers and residual cleanup - Plan

> **Status: IN PROGRESS - items 3, 2, 1, and 5 complete and verified; item 4 (real Docker plus LLM e2e) pending.**
>
> **Implementation result (2026-12-06):** the engine now imports shared execution values and helpers from `fabriek.core.execution`; only `engine/compose.py` and `engine/cli.py` import `fabriek.backends`; `tests/test_engine_import_direction.py` enforces that boundary. The SIGTERM test now runs the real `run_pipeline` entry point and proves the backend cancel path. The full non-Docker suite, Docker-marked suite, ASCII gate, and em-dash gate are green. Real Docker plus real LLM e2e remains pending.

**Goal:** Close the five remaining unit-7 review blockers from attempt 3 and the residual cleanup, so the branch has one production Run lifecycle, truthful Docker prepare/export/cancel behavior, a Docker backend physically relocated into its peer package, and plan/state records that match the committed code.

**Size:** Medium. The work changes the shared run model, graph lifecycle, stage attempt recording, the Docker session contract, and the AIDLC plan/state records. It adds no product capability and no Kubernetes code.

**Tech stack:** Python 3.12, LangGraph state graph, SQLite v2 checkpoints, pytest and Hypothesis, the existing local Docker backend, and the existing test-only host backend.

## Evidence

Attempt 3 is committed in the unit-7 worktree at `0940331` (`c9ad8af` implementation, `0940331` accounting). The worktree is clean apart from this untracked plan. The earlier note that attempt 3 was uncommitted at `7b1f130` is stale and must not be used as the remediation base.

The attempt-3 review returned PASS, but the five blockers below are real. The PASS is a false positive under the review's own plan-conformance and wiring rules.

### 1. Step 3 was re-scoped without an explicit decision

The approved code plan originally required moving the Docker implementation out of `src/fabriek/engine/isolation.py` into the backend package. The attempt-3 diff rewrote Step 3 at `aidlc-docs/construction/plans/unit-7-code-generation-plan.md:123` to say the sandbox implementation stays in the engine, the backend adapter is the registered boundary, and physical relocation is out of scope. The code plan status still says Part 2 has not started at `:4`.

Current code: `src/fabriek/engine/isolation.py:774` owns `DockerBackend` and `:1814` owns `startup_sandbox`; `src/fabriek/backends/docker/provider.py` and `session.py` are thin wrappers; `src/fabriek/engine/compose.py:70-72` injects the engine factory and payload adapter. The adapter package imports only `fabriek.core`, so the dependency direction is good, but the approved plan was changed without a recorded decision. This plan rejects that re-scope. Docker is a peer backend; the remediation must physically relocate the implementation into `fabriek.backends.docker`.

### 2. The Run aggregate does not own production step attempts

`src/fabriek/engine/graph.py:341` calls `Run.start`, `:359` projects it into the initial LoopState, and `:185-197` reconstructs a Run from the final state. The stage nodes in `src/fabriek/engine/stages.py` still write `step_verdicts`, `verified_state`, `artifacts`, and `notes` directly; they never call `Run.begin_step` or `Run.record_step_result`.

`src/fabriek/core/run/projection.py:65-105` builds a `RunSnapshot` from LoopState but never populates `step_results`; `src/fabriek/core/run/model.py:398-431` therefore emits an empty step-results tuple. The shared model is a start/final facade, not the production run model.

### 3. The Run model loses attempt identity and conflates retry state

`src/fabriek/core/run/model.py:253-273` `begin_step` sets `self.attempt = max(self.attempt, next_no)`. That mixes the per-step attempt number with the run retry budget carried by `LoopState.attempt`.

`src/fabriek/core/run/model.py:352-392` `_from_snapshot` reconstructs `StepAttempt` objects without `invocation_no`, `is_replay`, or a backend result. `StepResult` at `:67-90` does not carry those identity fields, nor `duration_seconds` or `wrote_workspace`, so a restored backend result is necessarily incomplete. `Run.snapshot()` at `:398-429` filters out incomplete attempts, so a crash mid-step loses that attempt on resume.

### 4. Docker prepare and export are stubs

`src/fabriek/backends/docker/session.py:54-57` `prepare` returns the sandbox export root or the request workspace and never verifies that the export was materialised. `:74-75` `export` always returns `ExportReport(exported=False, detail="container export is implicit")`, although `DockerBackend._run_profile` performs sync-back only when the mount set has rw paths, at `src/fabriek/engine/isolation.py:1044-1068`.

`src/fabriek/backends/docker/session.py:43` falls back to `default_request_adapter`, the identity function in `runtime.py`. The provider has no identity fallback of its own; it passes the adapter through. If the provider is used without the composition root's adapter, a core `ExecutionRequest` reaches `Sandbox.run`, which expects `engine.SandboxExecutionRequest`.

`DockerBackendSession.cancel` at `session.py:77-84` delegates to `sandbox.cancel`, but the engine `Sandbox` has no cancel method. The production cancellation path is therefore a no-op.

### 5. Plan and state contradict the committed code

`aidlc-docs/construction/plans/unit-7-code-generation-plan.md:4` says Part 2 has not started and all 74 checkboxes are unticked. `aidlc-docs/aidlc-state.md:6` says Part 2 was implemented and the local suite is green, but `:47` still says Part 2 has not started. `aidlc-docs/audit.md:1822` says the attempt-3 code was not committed, which is now false. The audit trail cannot tell whether the unit is approved, partial, or unstarted.

### Residual cleanup

- `src/fabriek/engine/compose.py:185-221` keeps `open_live_session` and the bare-sandbox branch in `execute_sandbox_request` and `provision_sandbox`. Production always passes `LiveBackendSession`, but the second path remains reachable from tests and contradicts plan Step 9's "no second long-lived path".
- `tests/test_host_backend.py:50` has `report = asyncio.run(session.export(None)) if False else None`, so the test does not exercise export at all.
- `src/fabriek/engine/graph.py:214-302` exports and closes on `finally`, but no production path calls `Run.cancel` or `session.cancel` on Ctrl+C. Fanout children receive SIGTERM, not KeyboardInterrupt, so the parent path is also uncovered.

## Files

**Create:**
- `planning-docs/086-unit-7-convergence-blockers.md` (this plan).
- `src/fabriek/backends/docker/backend.py` (the moved `DockerBackend`, `startup_sandbox`, `StepWorkspace`, mount resolution, egress and proxy setup, sync-back, audit, and cancellation helpers).
- `tests/test_run_production_attempts.py` (graph-level proof that production stage execution records attempts, failure attempts, terminal fields, and resumed counters in the v2 checkpoint).
- `tests/support/live_sandbox.py` (test-only live-session wrapper over the existing fake sandbox; it exposes `execute_prepared`, a writable `infra_error`, and delegates the fake's `script`, `requests`, `closed`, `handler`, and `export_root` attributes so existing stage tests keep their assertions without a production bare-sandbox branch).

**Modify:**
- `src/fabriek/core/run/model.py`: add `RunSnapshot.step_attempts` for complete and explicitly written incomplete records; separate the run retry attempt from per-step attempt numbers; allow an attempt to complete with an outcome and no fabricated backend result; preserve `invocation_no`, `is_replay`, `duration_seconds`, `wrote_workspace`, and the execution facts through `StepResult` and `_from_snapshot`; restore `_invocations`; add the `extra`, `resume_target`, `resume_prefix`, `attempt`, and `max_attempts` checkpoint fields; add checkpoint serialization that includes explicit incomplete attempts; add `hydrate_from_state` so a terminal Run is never emptier than the final LoopState.
- `src/fabriek/core/run/projection.py`: carry `step_attempts` in both directions; add `RunSnapshot.step_attempts` as the carrier for incomplete and completed attempt records, and populate `RunSnapshot.step_results` only from completed records for view use; preserve unknown keys; do not filter incomplete attempts in the checkpoint direction.
- `src/fabriek/core/run/__init__.py`: export the new attempt record/value types if the model adds a public one.
- `src/fabriek/core/orchestration/step_executor.py`: update the second `StepResult` construction site and carry the new execution-fact fields.
- `src/fabriek/core/view/read_model.py`: update the view projection for the new `StepResult` fields; do not dump raw stdout or stderr.
- `tests/test_core_view.py`: assert the view payload stays stable while the new StepResult fields round-trip.
- `src/fabriek/engine/graph.py`: declare `LoopState.step_attempts` and the append reducer with duplicate rejection; own the Run creation/resume in `_run_pipeline`, attach it to the runtime, and pass it through the graph lifecycle; hydrate the terminal Run from the final state and overlay live attempts; catch `KeyboardInterrupt` and the CLI's `SystemExit(143)`, request cancellation, update only absent attempts, and still export/close in `finally`; log the export report. Do not add a second SIGTERM handler: the CLI already converts SIGTERM to `SystemExit(143)`.
- `src/fabriek/engine/stages.py`: command, sandbox-action, agent, brief, and host-side `commit` nodes call the Run aggregate at attempt start and completion; every failure path completes the attempt with FAILED, CANCELLED, or UNVERIFIABLE; return the serialized attempt in the LoopState update; set `Run.attempt` in `make_bump_node`; change `_run_command` to return a `CommandExecution` value carrying the optional `BackendResult`, output, and timeout flag instead of flattening the result to a tuple.
- `src/fabriek/engine/agents.py`: make the outcome-only semantics explicit. Agent and brief attempts record verdict, failure class, and outcome only; they do not invent one `BackendResult` and do not claim per-command execution facts for multiple terminal commands. `AgentResult` stays the authoritative terminal result for the agent layer; user-visible facts come from notes and logs.
- `src/fabriek/engine/compose.py`: register `DockerBackendProvider` as the normal backend; remove the injected engine factory, the payload adapter, `open_live_session`, and the bare-sandbox branches; accept only the run-scoped live session in production; add the cancel facade used by the interruption path; remove the `_fabriek_live_session` duck-typing flag.
- `src/fabriek/backends/docker/session.py`: implement the core `BackendSession` over the moved peer backend; make `prepare` validate the materialised export and fail loudly when it is absent; make `export` report the per-execution sync-back truthfully; make `cancel` a real best-effort delegation; track whether any execution wrote the workspace. It must not import `fabriek.engine`.
- `src/fabriek/backends/docker/provider.py`: construct the peer backend directly for each run; remove the injected engine factory and payload adapter; fail loudly if the peer backend cannot be built. The provider must not import `fabriek.engine`.
- `src/fabriek/backends/docker/runtime.py`: keep Docker-only helpers and remove `default_request_adapter` once no provider defaults to it.
- `src/fabriek/engine/isolation.py`: remove `DockerBackend`, `startup_sandbox`, and the Docker-only helpers; keep only the shared execution value types and `Sandbox` boundary that stage nodes and tests still use. If the shared boundary keeps a cancel default, add `Sandbox.cancel` with a no-op; the Docker cancellation implementation moves with the peer backend.
- `tests/conftest.py`: give `FakeSandbox` a real temp `export_root` and return the test-only live wrapper from the fixture, so `prepare` validation and the existing `.script()`/`.requests` assertions both work.
- `tests/test_core_run_model.py`: cover the separated attempt numbers, provenance restoration, `_invocations` restore, incomplete-attempt checkpointing, and step-result round trip.
- `tests/test_run_lifecycle.py`: cover a production-shaped Run with completed attempts, a production replay marking `is_replay`, interruption cancellation, and terminal hydration.
- `tests/test_run_pipeline_backend.py`: assert the final v2 checkpoint contains step attempts and the live session was exported and closed once.
- `tests/test_stage_executor_path.py`: assert every sandbox-executed step kind records an attempt through the production path, including an incomplete/failed attempt; update `_HostSandboxBridge` so it exposes `execute_prepared` and a writable `infra_error`, and the executor interception still works.
- `tests/test_stages.py`: update `_run_command` unpacking and the four direct tests at `:436,512,518,524` after it returns a `CommandExecution` value; update the exact-dict assertions at `:183,308,457,713,830,864,880,978,987`; keep the existing command/action output assertions. `tests/test_041_brief_coverage.py:294` gets the same exact-dict update.
- `tests/test_stages.py`, `tests/test_033_brief_step.py`, `tests/test_041_brief_coverage.py`, `tests/test_unit11.py`, `tests/test_agent_error_guide.py`, `tests/test_agents.py`, `tests/test_hostboundary_integration.py`, `tests/test_stage_executor_path.py`: set `runtime.run` on every direct `Runtime` that executes a stage node, so no node silently skips attempt recording. The direct-Runtime set is exactly these files; do not add modules that never construct a Runtime or execute a stage node. `tests/test_hostboundary_integration.py:85-88` must wrap its bare `DockerBackend` in the test live-session wrapper or another object exposing `execute_prepared` before the bare production path is removed.
- `tests/test_docker_backend_package.py`: update the existing provider constructions at `:48,58,73` to construct the peer backend without an engine factory, update prepare at `:62-69` to use a real temp export, and replace the `exported is False` assertion with the written/read-only/zero-execution cases; add the core `ExecutionRequest`, missing-export, no-engine-import, and cancel-delegation assertions.
- `tests/test_host_backend.py`: replace the dead export line with a real export assertion.
- `tests/test_isolation.py`: add the `Sandbox.cancel` default and `DockerBackend.cancel` best-effort test.
- `tests/test_graph.py`: keep the existing graph coverage green while the run aggregate is threaded through the graph; assert the bump node updates `Run.attempt`.
- `tests/test_unit7_pbt.py`: add the step-attempt round-trip property and the completed-attempt terminal-outcome invariant. The property list stays the same as the current file's run, step, fanout, view, registry, and execution-request properties plus the two new step-attempt properties.
- `aidlc-docs/construction/unit-7/functional-design/domain-entities.md`: amend the StepAttempt and checkpoint statements to allow the persisted `step_attempts` list and the outcome-only attempt.
- `aidlc-docs/construction/unit-7/functional-design/business-rules.md`: amend BR-DATA, BR-STEP, and BR-SESSION for replay identity, incomplete attempts, and the outcome-only agent/brief attempt.
- `aidlc-docs/construction/unit-7/functional-design/business-logic-model.md`: record the checkpoint `step_attempts` mapping and cancellation behavior.
- `aidlc-docs/construction/plans/unit-7-code-generation-plan.md`: record the explicit Step 3 decision; certify the checkboxes that the evidence supports; leave Docker and real-e2e verification unticked until they run; update the status line.
- `aidlc-docs/aidlc-state.md`: make the Current Stage, checklist, and unit-7 section agree that Part 2 is committed at `0940331` and remediation plan 086 is in progress; keep the unit-6 history in the Current Stage line rather than replacing it with a short Part 2 sentence.
- `aidlc-docs/audit.md`: append the remediation plan, the Step 3 decision, the stale attempt-3 commit correction, and the final verification evidence.
- `CHANGELOG.md`: replace the current run aggregate and Docker contract claims with wording the final verification proves. The 2.0.0 entry must describe the live attempt record, the v2 checkpoint, and the truthful Docker export and cancel behavior; remove any claim that is not evidenced.

**Delete:**
- None. The removed helpers are deletions inside existing files, not whole-file deletions.

**Read (context only):**
- `src/fabriek/core/backend/contract.py`: the async backend contract and value objects.
- `src/fabriek/engine/isolation.py:774-1440` and `:1814-1881`: the Docker implementation that moves into `fabriek.backends.docker`.
- `src/fabriek/engine/graph.py:59-200`: reducers, graph construction, and `_terminal_run`.
- `tests/test_run_pipeline_backend.py` and `tests/test_stage_executor_path.py`: the existing end-to-end seam tests.
- `aidlc-docs/construction/unit-7/functional-design/business-rules.md` and `domain-entities.md`: the rules this plan amends.
- `tests/conftest.py:147-228`: the fake sandbox and fixture surface that must keep working.

## Design

### 1. Relocate Docker into the peer backend package

Docker is a peer backend, not a privileged implementation inside the engine. The approved architecture requires `fabriek.backends.docker` to own the Docker implementation and to implement the shared backend contract directly. The attempt-3 re-scope that left `DockerBackend` and `startup_sandbox` in `engine/isolation.py` is rejected.

The remediation physically moves the Docker runtime into `src/fabriek/backends/docker/`:

- `backend.py` owns `DockerBackend`, `startup_sandbox` (renamed to a package-local factory if needed), `StepWorkspace`, mount resolution, egress and proxy setup, sync-back, audit, and cancellation.
- `provider.py` constructs the peer backend directly. It does not receive an engine factory or a payload adapter from `engine/compose.py`.
- `session.py` implements the core `BackendSession` over the peer backend and uses core request/result types. It must not import `fabriek.engine`.
- `runtime.py` keeps Docker-only helpers and has no identity request adapter.

`src/fabriek/engine/isolation.py` keeps only the engine-facing value types and the `Sandbox` boundary that stage nodes and tests still use; it no longer owns the Docker implementation. `src/fabriek/engine/compose.py` registers the peer provider and removes the injected engine factory, the payload adapter, and the bare-sandbox branch. `src/fabriek/engine/graph.py` selects the peer provider through the registry and never calls `startup_sandbox` directly.

The Docker peer may use the core `ExecutionRequest` and `BackendResult` contract and Docker-only internal helpers. It must not import `fabriek.engine`, `fabriek.viz`, or `fabriek.reporting`. The engine composition adapter may translate the engine stage request into the core request, but that translation lives in `engine/compose.py`, not in the backend.

This is a physical relocation, not a wrapper. The previous proposal to accept the injection boundary is withdrawn. The dev agent must move the implementation, update all imports, and prove the peer package is selected by production composition.

Rejected: keeping the implementation in `engine/isolation.py` and wrapping it. That is the attempt-3 re-scope the user rejected.

### 2. Make the Run aggregate the live production attempt record

The graph creates one `Run` for a fresh run and one `Run.resume_from` for a resumed run. It attaches the run to the runtime before the graph executes. The stage nodes call the aggregate at the same boundary where they already call the backend:

- At attempt start: `Run.begin_step(step_name, is_replay=...)` returns a `StepAttempt`.
- At attempt completion: the stage completes the attempt with the backend result, or with `result=None` when no single backend result exists, and the step outcome; then calls `Run.record_step_result`.
- The stage returns a serialized attempt record in a new `step_attempts` LoopState field, so the v2 checkpoint owns the persisted record.

Every stage return path records the attempt, including provision failure, agent failure, structural failure, missing dependencies, capture error, brief coverage exhaustion, and the host-side `commit` action. A shared helper builds the failure update so the paths cannot drift. A host-side `commit` action whose verified fact reports failure is recorded as `FAILED`, not `PASSED`; the no-backend outcome helper maps failed verified facts to `FAILED`.

The terminal `Run` is hydrated from the final LoopState before status is applied. The base is `Run.from_checkpoint_state(final)`, so `extra`, `resume_target`, `resume_prefix`, `attempt`, `max_attempts`, `step_verdicts`, `artifacts`, `notes`, `mechanical_notes`, `verified_state`, `brief_hashes`, `brief_retries`, `retry_target`, `failed`, `failed_step`, `failure_class`, `outcome`, `commit_allowed`, `state_dir`, `tooling_paths`, and fanout metadata are all present. The live attempt list and terminal status are overlaid on that base. A terminal Run must never be emptier than the projection it replaces.

The stage node still decides routing, retries, and verdicts; the Run aggregate owns identity, attempt bookkeeping, and the terminal record. This preserves FR-7.7 and FR-7.8.

`step_attempts` is a new v2 checkpoint field. It is a list in the existing LoopState mapping, not a new table. The Functional Design documents are amended in the same change.

Agent and brief steps can execute several terminal commands in one attempt. Their `StepAttempt` records the step outcome and any execution facts the terminal executor exposes; it does not invent one backend result for multiple commands. Command and sandbox-action steps record the single `BackendResult` from their execution. This is a deliberate semantic difference, stated in the domain model, not a silent loss.

Rejected: keep the Run as a start/final facade and derive attempts only from `step_verdicts`. That cannot represent retries, replay identity, incomplete attempts, or execution facts, and it leaves `RunSnapshot.step_results` empty.

### 3. Separate attempt numbers, invocation numbers, and replay identity

`Run.attempt` mirrors the run retry budget (`LoopState.attempt`). The graph sets it at start and in `make_bump_node` on a retry. It is not changed by `begin_step`.

`StepAttempt.attempt_no` is the per-step counter. `invocation_no` is the global execution count. `is_replay` is true only for a step executed from the explicit `resume_prefix` replay prelude. An in-place pending-node continuation is a continuation, not a replay, and records `is_replay=False`. `StepResult` carries `invocation_no` and `is_replay` as well as the existing outcome and execution facts.

`_from_snapshot` restores all three and restores the `_invocations` counter, rebuilding a `BackendResult` from the persisted exit code, timeout, duration, workspace-write flag, and backend name. `StepResult` gains `duration_seconds` and `wrote_workspace`; `to_dict`, `to_step_result`, and `core/view/read_model.py` are updated together. Raw stdout and stderr are not persisted in the run model; they remain in the existing logs and notes, so secrets are not copied into a second store.

The `step_attempts` reducer appends records. A duplicate `(step_name, invocation_no)` is a loud error, not a replacement. A replay gets a new `invocation_no` and `is_replay = True`; it does not overwrite the prior attempt.

The checkpoint serializer includes attempts with `outcome is None` only when a stage returns an explicit failed or cancelled attempt. `RunSnapshot.step_attempts` is the checkpoint carrier for complete and explicitly written incomplete records; `RunSnapshot.step_results` remains the view-facing tuple of completed results only. `_from_snapshot` reads `step_attempts` first and falls back to `step_results` for a pre-remediation v2 checkpoint. A process kill before the node returns does not persist an attempt; the plan does not claim crash-mid-node recovery. The terminal and view snapshot filters incomplete attempts out of `step_results`.

Rejected: keep `self.attempt = max(self.attempt, next_no)`. It makes a retry of step 8 look like run attempt 8 and corrupts budget display and resume logic.

### 4. Make Docker prepare, export, and cancel truthful

`DockerBackendSession.prepare` validates the export that the peer backend factory already materialised. It returns a `PreparedWorkspace` whose root exists and is readable; if the export root is missing, it raises `BackendError` naming the request. It does not call `StepWorkspace.materialise` a second time; the factory owns materialisation and a duplicate would copy the workspace twice.

`DockerBackendSession.export` reports what the container backend actually does. It tracks whether any executed request wrote the workspace. It returns `ExportReport(exported=True, detail="workspace changes were synchronised per execution")` only when at least one execution wrote a declared-rw path. Read-only and zero-execution sessions return `exported=False` with a detail that says no workspace writes were synchronised. `run_pipeline` logs the report and includes it in the completion summary, so the production caller does not discard it.

`DockerBackendProvider` constructs the peer backend directly. It does not take a request adapter and does not receive an engine factory. The composition root's `LiveBackendSession` adapter translates the engine stage request into the core `ExecutionRequest`; that translation stays in `engine/compose.py` and never enters the Docker peer.

The peer `DockerBackend.cancel` best-effort stops its pooled containers and proxies. `DockerBackendSession.cancel` delegates to it. Close remains the resource-reaping guarantee. If the shared `Sandbox` boundary remains in `engine/isolation.py`, it gains a default no-op `cancel`. The session test proves the delegation with a fake peer backend, and the isolation test proves the Docker backend stops its tracked containers.

Rejected: make `export` call `close` or a second sync-back. `DockerBackend.close` only reaps containers; sync-back has already happened, and a second copy would duplicate the work and risk lane violations. Rejected: leave cancel as a no-op; the interruption path would still not request backend cancellation.

### 5. Remove the production bare-sandbox branch

`compose.execute_sandbox_request` and `compose.provision_sandbox` accept the run-scoped `LiveBackendSession` only. A bare sandbox is a test construction detail, not a production backend. The test helper moves to `tests/support/live_sandbox.py` and wraps the existing fake sandbox in a real session-shaped object.

`tests/conftest.py` returns that wrapper for the fake fixture. The wrapper delegates `.script()`, `.requests`, `.closed`, `.handler`, and `export_root` to the fake, so the existing stage tests keep their assertions. `FakeSandbox` itself gains a temp `export_root`, so `prepare` validation has a real directory. The wrapper's `prepare` returns that root; its `export` returns the fake's result.

Rejected: keep the bare branch and label it test-only. The plan Step 9 explicitly forbids the second path, and a production function that accepts both shapes hides a type error.

### 6. Record interruption cancellation for direct and fanout runs

`LiveBackendSession` gains a `cancel(reason)` facade that delegates to the underlying session. `_run_pipeline` catches `KeyboardInterrupt` and the CLI's existing SIGTERM path (`SystemExit(143)`), calls `Run.cancel("interrupted")`, calls `sandbox.cancel("interrupted")`, and re-raises while preserving the 143 exit code. Before re-raising it writes the cancellation into the v2 checkpoint with `graph.update_state(config, {"outcome": "CANCELLED", "failed": False, "step_attempts": ...})`; the update carries only attempts that are absent from the checkpoint by `(step_name, invocation_no)`, or uses the dedicated in-flight replace path. A blind second append of the in-flight attempt would be rejected by the duplicate rule. The live Run and the checkpoint must agree. `run_pipeline` still exports and closes in `finally`.

Fanout parents send SIGTERM to child processes at `src/fabriek/engine/fanout.py:705-728` and `repo_fanout.py:450`. The existing CLI already converts SIGTERM to `SystemExit(143)`; this plan uses that path and does not install a second handler. This makes the fanout child follow the same cancellation path instead of dying silently.

The `finally` still exports and closes; cancellation is best effort, and close remains the resource-reaping guarantee. Tests cover a direct `KeyboardInterrupt`, a SIGTERM subprocess, and the handler restore.

Rejected: treat close as cancellation. Close reaps containers but does not record the run state or request backend cancellation.

### 7. Certify the plan and state from evidence

The code plan is the single source of truth. After the remediation is green, the dev ticks the checkboxes it can prove and leaves the unproven ones unticked. The expected certification is:

- Tick Steps 1, 2, 3 (with the approved boundary decision), 4, 5, 6, 7, 8, 9, 10, and 11.
- In Step 9, tick the dependency guard, poisoned-adapter, negative registry, and composition bullets; tick the bare-path removal only after Design 5 lands.
- In Step 12, tick the focused suites, full non-Docker suite, ASCII and em-dash checks, v1-data checks, the no-new-dependency check, and the update-plan-and-state bullet; leave Docker integration and real Docker plus LLM e2e unticked until they actually run.
- Update the status line to say Part 2 is implemented at `0940331` and review remediation is in progress; mark complete only after verification.

`aidlc-state.md` must stop saying Part 2 has not started and must also remove the old `:164` statement that no code has been generated. The target Current Stage is:

`CONSTRUCTION - unit 7 Code Generation Part 2 implemented at 0940331; review remediation plan 086 in progress; local suite green; Docker and real e2e pending. NFR Requirements approved 2026-12-05T20:03:40Z; Functional Design approved 2026-12-05T19:27:25Z; Application Design approved 2026-12-05T18:49:06Z; requirements and execution plan approved. Unit 6 is COMPLETE AND SUCCESSFUL as an AKS proof of concept (2026-12-05; branch loop/fanout/unit-6, PR #3, not deployed or merged). Unit 14 public backend plugin API and unit 15 Kubernetes/AKS external plugin remain intent only.`

The checklist's Part 2 item becomes implemented and review-pending, and the unit-7 section points to this plan. The audit records the date, the exact test counts, and the stale "No commit" correction.

Step 11 is ticked only after Verification 8 checks `docs/setup.md`, the code summaries, the CHANGELOG 2.0.0 claims, and the architecture docs against the code. No release claim may exceed the verified wiring.

Rejected: leave the plan unticked and rely on the review findings as certification. The plan is the audit artifact; an uncertified plan is a false record.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (call sites passing an always-null parameter, import-time registrations the removed feature no longer reaches, tests, docs, qa fixtures, and scripts referencing it). This list is a floor, not the set.

- `src/fabriek/engine/compose.py:185-221`: `open_live_session`, the `_fabriek_live_session` branches in `execute_sandbox_request`, and the bare-sandbox branch in `provision_sandbox`. Delete after moving the test wrapper.
- `src/fabriek/backends/docker/runtime.py`: `default_request_adapter` and its import in `session.py:26,43`.
- `src/fabriek/backends/docker/session.py:43`: the `request_adapter or default_request_adapter` fallback and all request-adapter plumbing; the peer uses the core `ExecutionRequest` directly.
- `src/fabriek/backends/docker/provider.py`: the engine factory and request-adapter injection path; the provider constructs the peer backend directly.
- `src/fabriek/engine/isolation.py`: `DockerBackend`, `startup_sandbox`, and Docker-only helpers after they move to `fabriek.backends.docker`; no production `startup_sandbox` call remains in the engine.
- `src/fabriek/engine/compose.py`: `LiveBackendSession._fabriek_live_session` and the duck-typing check once only live sessions are accepted.
- `src/fabriek/core/run/model.py:272`: `self.attempt = max(self.attempt, next_no)` in `begin_step`.
- `src/fabriek/core/run/model.py:377-392`: the old `_from_snapshot` attempt reconstruction that omits provenance; replace with the full restore path.
- `src/fabriek/core/run/projection.py:65-105`: the projection path that leaves `step_results` empty; replace with the `step_attempts` mapping.
- `tests/test_host_backend.py:50`: the `if False` export line; replace with a real assertion.

## Assumptions

- Verified: the repo has no `planning-docs/backend` tier; it uses a flat `planning-docs/` convention with three-digit numeric plans. This plan is `086` after `085-qa-e2e-real-docker-llm.md`; checked by listing `planning-docs/`.
- Verified: attempt 3 is committed at `0940331`; the only untracked change is this plan; checked by `git status -sb` and `git log --oneline -5`.
- Verified: the approved code plan's Step 3 was re-scoped at `unit-7-code-generation-plan.md:123` and its status still says Part 2 has not started at `:4`; checked against the committed tree.
- Verified: `src/fabriek/engine/graph.py:341` starts a Run, `:359` projects it, and `:185-197` reconstructs only at the end; checked by reading the graph.
- Verified: `src/fabriek/engine/stages.py` command, action, agent, and brief nodes write LoopState directly and do not call `Run.begin_step`; checked by reading the node closures.
- Verified: `src/fabriek/backends/docker/session.py:54-57` prepare and `:74-75` export are stubs; checked by reading the session.
- Verified: `src/fabriek/engine/compose.py:185-221` contains the bare-sandbox branch; checked by reading compose.
- Verified: `src/fabriek/engine/isolation.py:1044-1068` performs sync-back only for rw mount paths; checked by reading `_run_profile`.
- Verified: the existing `tests/test_core_import_direction.py:113-120` already guards adapter imports; this plan verifies it and does not add a duplicate.
- Unverified: no existing production caller constructs `DockerBackend` directly; resolved by `grep -R "DockerBackend(\|startup_sandbox" src tests` in Verification 5 and the full suite.
- Unverified: the test-only live wrapper can preserve every fake-sandbox attribute used by the stage tests without editing each test module; resolved by the wrapper's `__getattr__` and the full suite.
- Verified: the approved architecture makes Docker a peer backend. The Docker implementation must move from `engine/isolation.py` into `fabriek.backends.docker`; Decision 1 and Design 1 record that required relocation.
- Accepted by user: v2 data boundary stays path-only (`loop-checkpoints-v2.sqlite`), and v1 files are ignored, not migrated. This plan does not change that.

## Tests

- `tests/test_core_run_model.py`:
  - `test_begin_step_does_not_change_the_run_retry_attempt` asserts per-step numbering and `Run.attempt` independence.
  - `test_step_result_round_trip_preserves_invocation_and_replay` asserts `invocation_no`, `is_replay`, backend facts, and outcome survive `Run.from_checkpoint_state`.
  - `test_resume_restores_the_invocation_counter` asserts the first attempt after resume uses the next global invocation number.
  - `test_checkpoint_includes_incomplete_attempts` asserts a mid-step attempt survives serialization.
  - `test_projection_round_trip_preserves_step_attempts` asserts the new `step_attempts` field and unknown keys survive.
  - `test_duplicate_attempt_and_terminal_run_rules_still_hold` keeps the existing guard behavior, including a duplicate invocation error.
- `tests/test_run_production_attempts.py`:
  - `test_graph_records_one_attempt_for_each_production_step` runs a small real pipeline through `build_graph` with the fake live session and asserts the final LoopState has one attempt per step, including the host-side commit action.
  - `test_checkpoint_step_attempts_survive_a_resumed_run` writes a v2 checkpoint, resumes, and asserts the restored Run has the same step results and counters.
  - `test_old_v2_checkpoint_without_step_attempts_resumes_with_empty_history` covers a pre-remediation v2 checkpoint that has no `step_attempts`; the run resumes with an empty attempt history and does not crash.
  - `test_commit_action_failure_is_recorded_as_failed` asserts a failed host-side commit fact becomes `FAILED`.
  - `test_in_place_continuation_is_not_a_replay` asserts a pending-node continuation has `is_replay=False`, while a `resume_prefix` replay has `True`.
  - `test_agent_and_command_attempt_semantics_are_distinct` asserts command attempts carry the single backend result and agent attempts carry verdict/outcome without a fabricated result.
  - `test_failure_paths_record_attempts` covers provision failure, agent failure, structural failure, missing dependency, capture error, and brief coverage exhaustion.
  - `test_terminal_run_hydrates_from_the_final_state` asserts verdicts, artifacts, notes, verified state, brief hashes, and retry target are not lost.
- `tests/test_run_lifecycle.py`:
  - `test_interruption_marks_the_live_run_cancelled_and_closes_the_session` asserts `Run.cancel`, `LiveBackendSession.cancel`, and close ordering.
  - `test_sigterm_takes_the_same_cancellation_path` sends SIGTERM to a subprocess running the run entry point and asserts the handler is restored.
  - `test_interruption_checkpoint_update_does_not_duplicate_an_attempt` asserts the update sends only absent attempts or uses the in-flight replace path, and a blind duplicate append is rejected.
  - `test_minimal_real_pipeline_through_registry_run_and_executor` remains the seam proof; it now asserts the attempt is recorded on the Run.
- `tests/test_run_pipeline_backend.py`:
  - `test_run_pipeline_checkpoint_contains_step_attempts` asserts the v2 checkpoint database has the attempt record and the session got one export and close.
- `tests/test_stage_executor_path.py`:
  - `test_command_stage_records_an_attempt` and the action, agent, brief, and commit equivalents assert the node returns a serialized attempt and the live Run has a matching record.
  - `test_commit_action_never_uses_shared_executor` stays unchanged; a new `test_commit_action_records_an_attempt` covers the bookkeeping.
- `tests/test_docker_backend_package.py`:
  - `test_provider_constructs_the_peer_backend` asserts the provider builds `DockerBackend` from `fabriek.backends.docker` and does not receive an engine factory.
  - `test_backend_package_does_not_import_engine` asserts a static import scan finds no `fabriek.engine`, `fabriek.viz`, or `fabriek.reporting` import in the Docker peer package.
  - `test_prepare_rejects_a_missing_export` asserts a `BackendError` naming the request.
  - `test_session_uses_the_core_execution_request` uses a fake peer sandbox that asserts the core `ExecutionRequest` and `BackendResult` types.
  - `test_export_reports_written_read_only_and_zero_execution_runs` asserts the truthful report for all three.
  - `test_cancel_delegates_to_the_peer_backend` asserts the session calls the peer backend cancel.
- `tests/test_host_backend.py`:
  - `test_session_lifecycle_prepare_provision_execute_export_close` replaces the dead line with `asyncio.run(session.export(ExportRequest()))` and asserts `exported`.
- `tests/test_isolation.py`:
  - `test_sandbox_cancel_defaults_to_noop` and `test_docker_cancel_stops_tracked_containers` cover the new cancellation.
- `tests/test_engine_composition.py`:
  - `test_production_registry_selects_the_docker_peer` asserts the normal registry contains `docker` and the production graph selects it, not an injected engine factory.
- `tests/test_core_import_direction.py`:
  - The existing adapter/core and runtime guards stay; this plan verifies them after the provider change and does not add a duplicate guard.
- `tests/test_unit7_pbt.py`:
  - Add a step-attempt round-trip property and a property that every completed attempt has a terminal outcome.
- `tests/test_graph.py`:
  - Keep existing graph coverage green; assert the bump node updates `Run.attempt`.

## Verification plan

1. Run the focused unit-7 and graph suite:
   `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m pytest tests/test_core_run_model.py tests/test_core_view.py tests/test_run_lifecycle.py tests/test_run_production_attempts.py tests/test_run_pipeline_backend.py tests/test_stage_executor_path.py tests/test_stages.py tests/test_docker_backend_package.py tests/test_host_backend.py tests/test_isolation.py tests/test_graph.py tests/test_step_executor.py tests/test_engine_composition.py tests/test_unit7_pbt.py -q`.
2. Run the full non-Docker suite:
   `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m pytest tests/ -m "not docker" -q`.
3. Run the Docker-marked suite and the existing real Docker plus LLM e2e if the environment provides the Docker daemon and `OPENAI_API_KEY`; record the exact skip or pass reason. A skip is not a pass.
4. Run `tests/test_repo_ascii.py`, `python tools/check_no_em_dash.py`, and `git diff --check`.
5. Grep proof: `grep -R -n "open_live_session\|_fabriek_live_session\|default_request_adapter\|if False" src tests` must return only intentional test-support references or nothing. `grep -R -n "startup_sandbox\|DockerBackend(" src tests` must show the moved implementation only under `src/fabriek/backends/docker` and tests; no production call under `src/fabriek/engine`. `grep -R -n "fabriek.engine" src/fabriek/backends/docker` must return nothing. Also read `aidlc-docs/aidlc-state.md:164` and verify the old "No code has been generated" sentence is gone. Prefer `grep -R` because `rg` is not installed on this machine.
6. Read back the plan and state: no "Part 2 has not started", the ticked boxes match the evidence, the Current Stage keeps the unit-6 and approval history, and the audit entry names the Step 3 decision.
7. Run a real v2 checkpoint probe: a small pipeline writes `loop-checkpoints-v2.sqlite`, contains a `step_attempts` record including a failure attempt, and leaves `loop-checkpoints.sqlite` absent and untouched.
8. Inspect the documentation and release claims: `docs/setup.md`, `CHANGELOG.md`, the unit-7 code summaries, and the architecture docs must describe only behavior the code and verification prove. Also inspect the amended Functional Design documents (`domain-entities.md`, `business-rules.md`, `business-logic-model.md`) and confirm they state the `step_attempts` carrier, incomplete-attempt persistence, replay identity, and outcome-only agent/brief semantics. Tick Step 11 only after this check.
9. Confirm no new runtime dependency, no CLI or environment backend selector, no Kubernetes import in core, and no public plugin promise.
10. Confirm the existing fanout and viz focused tests remain green after the `Runtime` change.

## Out of scope

- Further backend abstraction beyond the Docker peer relocation; no generic sandbox abstraction is added in this remediation.
- Kubernetes/AKS code, unit 14 public plugin API, unit 15 external plugin, cloud control plane, distributed queue, or multi-tenancy.
- A new persistence schema, data migration, or v1 compatibility. v2 remains path-only and v1 remains ignored.
- UI redesign, new fanout features, or changes to the local graph/stage pages.
- A public backend selector, environment variable, or plugin discovery.
- New runtime dependencies, a new agent model, or a new version bump beyond the existing 2.0.0.
- Merging or deploying the unit-6 PoC branch.
- Committing or pushing the remediation; the dev loop and the user own that step.

## Sequencing

1. **Relocation proof and failing tests:** add the peer-package import guard, the production registry assertion, and a failing test that `engine/isolation.py` no longer owns `DockerBackend` or `startup_sandbox`; then move the Docker implementation into `fabriek.backends.docker` and update the code plan, state, and audit to record the physical relocation.
2. **Core run model:** fix attempt separation, outcome-only completion, provenance, invocation counters, and incomplete-attempt serialization (red then green).
3. **Projection and Functional Design:** add `step_attempts` to the LoopState projection, amend the FD documents, and round-trip tests.
4. **Graph and stages:** set the live Run, record attempts in every stage kind and every failure path, hydrate the terminal Run, and update `Run.attempt` in the bump node.
5. **Docker session:** validate prepare, report export truth, require the adapter, add cancel, and add the fake-sandbox type assertion.
6. **Residual cleanup:** move the bare path to test support, delete the dead line, and add direct plus SIGTERM cancellation.
7. **Certification:** tick the code plan from evidence, fix the state file, run the full and Docker suites, and hand back to the user for review.

The plan is written for the unit-7 worktree, `/Users/luke/dev/work/dev-tooling/fanout-unit-7`; it is not a main-branch plan. The dev loop consumes it there.

## Decisions (recorded ready)

1. Docker is a peer backend. Physically move the Docker implementation out of `engine/isolation.py` into `fabriek.backends.docker`, construct it directly from `DockerBackendProvider`, register it through the normal backend registry, and prove production composition selects it. The attempt-3 injection-boundary re-scope is rejected; physical relocation is in scope.
2. Make the Run aggregate the live production attempt record; the v2 checkpoint persists `step_attempts` through the LoopState projection, and the terminal Run hydrates from the final state.
3. Separate the run retry attempt from per-step attempt numbers; preserve invocation numbers and replay flags in `StepResult` and on resume; append attempts and reject duplicate invocations.
4. Persist execution facts needed to rebuild a `BackendResult`, but not raw stdout/stderr; persist incomplete attempts for resume and filter them only in terminal/view snapshots.
5. Docker `prepare` validates the engine-materialised export and fails loudly if it is absent; `export` reports the per-execution sync-back only when a write happened; `cancel` delegates to the sandbox.
6. The Docker peer uses the core `ExecutionRequest` and `BackendResult` directly; no engine request adapter, identity fallback, or engine factory injection remains.
7. Remove the production bare-sandbox path; keep the test wrapper under `tests/support`, with attribute delegation for the existing fake-sandbox tests.
8. Record Ctrl+C and fanout SIGTERM cancellation on the live Run and session; close remains the resource-reaping guarantee.
9. Amend the Functional Design documents for the persisted `step_attempts` list and the outcome-only agent/brief attempt.
10. Certify the code plan and state from evidence; do not leave Part 2 marked unstarted and do not claim Step 11 without documentation verification.
11. No new runtime dependency, CLI selector, public plugin API, Kubernetes code, or storage migration.

## Review findings (recorded ready)

### User correction, 2026-12-06

User: "Why? This was not our design. Why are you proposing to change it? Docker should be a peer of other backends, this was explicit!!!!!"

Disposition: the injection-boundary proposal is withdrawn. Design 1, Files, Decisions 1, Out of scope, and Sequencing now require physical relocation of the Docker implementation into `fabriek.backends.docker`. The attempt-3 re-scope is recorded as rejected, not accepted.

### Assumptions and blind spots, round 1

Reviewer: `ses_db7b812c1ffefI8OL1StyogCNG`. Result: 5 Critical, 10 Important, 5 Minor.

- Critical, terminal Run truth: Design 2 now hydrates the terminal Run from the final LoopState and lists every copied field.
- Critical, retry attempt propagation: Design 2 and Files now name `make_bump_node` and `Run.attempt`; `tests/test_graph.py` asserts it.
- Critical, agent/brief completion without a fabricated backend result: Design 2 now allows `result=None` and records outcome-only attempts; Files and tests cover it.
- Critical, fake-sandbox prepare/export: Design 5 gives `FakeSandbox` a temp `export_root`, the live wrapper delegates its attributes, and `tests/conftest.py` is in Files.
- Critical, checkpoint schema versus Functional Design: Files now amends `domain-entities.md`, `business-rules.md`, and `business-logic-model.md`; Design 2 states the list is not a new table.
- Important, resume invocation counter: Design 3 restores `_invocations`; a dedicated test is added.
- Important, replay identity: Design 3 appends attempts, rejects duplicate invocations, and marks replay separately; no replacement reducer.
- Important, Step 3 acceptance: superseded by the user correction above. Design 1 and Decision 1 now require physical relocation, not an injection-boundary acceptance.
- Important, stale base commit: Evidence and Assumptions now use `0940331` and the committed code; the audit correction is in Files.
- Important, Ctrl+C/fanout cancellation: Design 6 covers direct KeyboardInterrupt and fanout SIGTERM; Files and tests are added.
- Important, Docker cancel no-op: Design 4 and Files add `Sandbox.cancel` and `DockerBackend.cancel`.
- Important, commit action attempt: Design 2 and Tests add the host-side commit attempt.
- Important, failure attempts: Design 2 and Tests cover every failure path.
- Important, export truth: Design 4 reports true only after a workspace write; Tests cover written, read-only, and zero-execution runs.
- Important, Step 11 evidence: Design 7 and Verification 8 require documentation and release-claim inspection before ticking.
- Important, incomplete attempts: Design 3 persists incomplete attempts and filters them only in terminal/view snapshots.
- Minor, existing Docker tests: `tests/test_docker_backend_package.py` is in Modify and covers provider construction, prepare, request type, export, and cancel.
- Minor, unverified provider assumption: Verification 5 greps `DockerBackend(` and `startup_sandbox` call sites.
- Minor, premature READY status: removed; the plan is in review until this loop closes.
- Minor, duplicate import guard: Assumptions now state the existing guard is verified and no duplicate is added.
- Minor, state-file field targets: Design 7 gives the exact Current Stage text and keeps the unit-6 history.

### Structure and coverage, round 1

Reviewer: `ses_db7b812c3ffef7o0uF1BkUVPno`. Result: no Critical; 9 Important and 7 Minor. Dispositions:

- Important, retry attempt propagation: Design 2, Files, and `tests/test_graph.py` now name `make_bump_node` and `Run.attempt`.
- Important, StepResult execution facts: Design 3 and Files now add `duration_seconds` and `wrote_workspace`, update `step_executor.py`, `core/view/read_model.py`, and `tests/test_core_view.py`.
- Important, `_run_command` flattening: Design 2 and Files now replace the tuple with a `CommandExecution` value and update `tests/test_stages.py` at the four unpack sites.
- Important, existing Docker tests: the `test_docker_backend_package.py` bullet now names the old provider constructions, prepare path, and false export assertion.
- Important, direct Runtime tests: Files now names `test_stages.py`, `test_033_brief_step.py`, `test_041_brief_coverage.py`, `test_unit11.py`, `test_agent_error_guide.py`, and `test_hostboundary_integration.py` and requires `runtime.run` on each.
- Important, fake fixture surface: Design 5 requires the wrapper to proxy the entire fake surface, and Files now names the bridge update in `test_stage_executor_path.py`.
- Important, production replay test: the `test_run_lifecycle.py` bullet now names a production replay marking `is_replay`.
- Important, state line 164: Design 7 and Verification 6 now explicitly remove and check the old sentence.
- Important, agent/brief domain model: Files already amends `domain-entities.md`; this record confirms the outcome-only attempt is written there.
- Minor, line references: corrected for `session.py:43`, `provider.py`, `model.py:398-429`, `isolation.py:1814-1881`, and `graph.py:59-200`.
- Minor, provider fallback import: Dead code now names `session.py:26,43` only.
- Minor, Docker cancel: Design 4 keeps the existing session delegation and adds the missing `LiveBackendSession.cancel` facade plus the engine `Sandbox.cancel`.
- Minor, duplicate import guard: Assumptions and Tests verify the existing guard; no duplicate is added.
- Minor, FR-7.6 rationale: Design 1 now gives scope and risk as the reason, not a false FR-7.6 claim.
- Minor, Step 12 bullets: Design 7 now includes the no-new-dependency and update-plan-and-state bullets.
- Minor, Ctrl+C split: Design 6 now puts the Run and checkpoint update in `_run_pipeline`, the session cancel in `LiveBackendSession`, and the export/close in `run_pipeline`; it names the checkpoint update.

### Structure and coverage, round 2

Reviewer: `ses_db7afa9ebffeEoSiqg2Z8dVBCm`. Result: 1 Critical, 5 Important, 6 Minor. Dispositions:

- Critical, incomplete-attempt carrier: `RunSnapshot.step_attempts` is now the checkpoint carrier for complete and incomplete records; `step_results` stays the completed-only view tuple; Design 3 and Files name the fallback.
- Important, hostboundary bare path: the direct-Runtime bullet now requires `tests/test_hostboundary_integration.py:85-88` to wrap its bare `DockerBackend` before the bare production path is removed.
- Important, exact-dict stage assertions: the `tests/test_stages.py` bullet now names the nine exact-dict assertions and `tests/test_041_brief_coverage.py:294`.
- Important, direct-Runtime list: the list now names `test_stages.py`, `test_stage_executor_path.py`, `test_agents.py`, and the other direct-Runtime modules, and removes the modules that do not construct a Runtime.
- Important, Functional Design evidence: Verification 8 now inspects the amended Functional Design documents.
- Important, Ctrl+C duplicate: Design 6 and `test_run_lifecycle.py` now require an absent-only update or the in-flight replace path, with a duplicate-rejection test.
- Minor, wrapper interface: `tests/support/live_sandbox.py` now exposes `execute_prepared` and a writable `infra_error`.
- Minor, agents.py semantics: Design 2 and Files now make the outcome-only agent/brief semantics explicit; no either-or remains.
- Minor, `_fabrik_live_session` typo: the plan uses the correct `_fabriek_live_session` spelling throughout.
- Minor, PBT list: the `test_unit7_pbt.py` bullet now names the two new properties and the existing property set.
- Minor, hydrate extra: `Run.hydrate_from_state` now includes the preserved `extra` keys.
- Minor, focused suite: Verification 1 now includes `tests/test_stages.py` and `tests/test_core_view.py`.

### Assumptions and blind spots, round 2

Reviewer: `ses_db7afa9ddffeTsGGBWBVBzI30j`. Result: 4 Critical, 6 Important, 6 Minor.

- Critical, terminal hydration omissions: Design 2 now starts from `Run.from_checkpoint_state(final)` and names `extra`, `resume_target`, `resume_prefix`, `attempt`, and `max_attempts`.
- Critical, incomplete attempts before a mid-node crash: Design 3 now persists incomplete attempts only when a stage returns an explicit failed or cancelled attempt, and states that a process kill before node return does not claim crash recovery.
- Critical, cancellation duplicate reducer: Design 6 and `test_run_lifecycle.py` require an absent-only update or the in-flight replace path, with a duplicate-rejection test.
- Critical, SIGTERM handler conflict: Design 6 now uses the existing CLI `SystemExit(143)` path and explicitly does not install a second handler.
- Important, failed commit outcome: Design 2 now records a failed host-side commit as `FAILED`, and a test covers it.
- Important, discarded export report: Design 4 requires `run_pipeline` to log the report and include it in the completion summary.
- Important, `is_replay` source: Design 3 now defines replay strictly from `resume_prefix`; an in-place continuation is not a replay, and tests cover both.
- Important, Run ownership and build_graph test: Design 2 and the graph Files bullet own Run creation/resume in `_run_pipeline`; the production test constructs the run through that path, not a bare `build_graph`.
- Important, agent/brief fact contradiction: Design 2 and the agents Files bullet now state outcome-only attempts and no per-command facts.
- Important, state history loss: Design 7's target Current Stage now keeps the unit-6 proof-of-concept history and the unit-7 approval dates.
- Important, direct-Runtime test noise: the Files bullet now lists only the direct-Runtime modules and removes the modules that never construct a Runtime.
- Important, focused gate omissions: Verification 1 now includes `test_step_executor.py` and `test_engine_composition.py`.
- Minor, old v2 checkpoints: Design 3 and `test_run_production_attempts.py` now define the empty-history fallback for a pre-remediation v2 checkpoint.
- Minor, CHANGELOG conditional: the Files bullet now requires the 2.0.0 claim correction, not a conditional edit.
- Minor, LoopState declaration: the graph Files bullet now names `LoopState.step_attempts` and the reducer.
- Minor, test-list wording: the direct-Runtime list and focused suite are now exact.
