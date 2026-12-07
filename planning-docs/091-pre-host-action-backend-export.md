# Pre-host-action backend export - Plan

> **Status: APPROVED**

**Goal:** Before a host-side built-in action reads the workspace, ask the live backend to export its workspace back to the local workspace, so a remote backend's changes are visible to `commit` without per-step copying and without Kubernetes code in Fabriek core.

**Size:** Medium. One internal registry marker, one Runtime field, one live-session method, one stage-node call, focused tests, and one hook wiring test. No new service, storage, secret, or public type/signature change; one documented lifecycle obligation.

**Tech stack:** Python 3.12, `src/fabriek/engine/`, `fabriek.plugin` contract types, pytest.

## Evidence

- `src/fabriek/engine/graph.py:342-355` prepares the live session, runs `_run_pipeline`, then calls `live.export()` in the `finally`. The export happens after the pipeline has already run every step.
- `src/fabriek/engine/actions.py:206-254` `commit` is a host-side action. It runs `git add` and `git commit` in the local process working directory and does not push.
- `src/fabriek/engine/stages.py:1222-1240` `make_action_node` detects a registered host-side action and calls `fn(state, step.params)` directly. It has no export point before the call.
- `src/fabriek/engine/registry.py:273-284` `default_registry` registers `commit` as the only host-side action and seals the host-action path. Consumer extensions cannot add host actions.
- `src/fabriek/engine/compose.py:328-335` `LiveBackendSession.export()` checks `workspace_export`, calls `BackendSession.export(ExportRequest())`, and wraps failures.
- `src/fabriek/backends/docker/backend.py:921-922` Docker calls `_sync_back` during `DockerBackend.run`, so declared read-write changes are already local before a later host-side action. Its session `export` reports that fact and does not need another sync.
- The AKS plugin will keep changes in its per-run PVC until `export`. If `commit` runs before export, the host worktree is stale and the commit is empty or wrong. This plan closes that gap generically.

## Files

**Create:**

- `tests/test_pre_host_action_export.py` - one focused end-to-end stage-node test for hook ordering and the action-outcome path, plus the missing-hook failure case.

**Modify:**

- `src/fabriek/engine/registry.py` - add `workspace_actions: set[str]`; extend `add_action(name, fn, *, requires_workspace=False)`; record the marker; register `commit` with `requires_workspace=True`; keep the seal and duplicate-name checks.
- `src/fabriek/engine/stages.py` - add `Runtime.before_host_action: Callable[[], None] | None`; in the host-side action branch call it before `fn(state, step.params)` when the action is marked as workspace-reading.
- `src/fabriek/engine/compose.py` - add `LiveBackendSession.before_host_action()`; require `workspace_export`, call the existing `export()`, and raise `BackendCapabilityError` when the backend cannot export.
- `src/fabriek/engine/graph.py` - pass `before_host_action=getattr(sandbox, "before_host_action", None)` into `Runtime` in `_run_pipeline`.
- `tests/test_registry.py` - pin the marker on `commit`, the default false marker for other actions, and duplicate behavior.
- `tests/test_stages.py` - pin that a marked host action calls the hook first, an unmarked action does not, and a hook failure prevents the action from running.
- `tests/test_backend_session_contract.py` - pin that `LiveBackendSession.before_host_action()` calls `export()` when supported and raises `BackendCapabilityError` when `workspace_export` is false.
- `tests/test_run_pipeline_backend.py` - pin that `_run_pipeline` wires the live session hook into the runtime and that the final end-of-run export still fires after a marked action.
- `tests/test_docker_backend_package.py` - add a hook-with-Docker-session test proving `LiveBackendSession.before_host_action()` uses the Docker export report and does not invoke `Sandbox.run` again.
- `aidlc-docs/construction/unit-14/functional-design/business-logic-model.md` - add a note that export may be called before a host-side action; unit-14 design records are historical and `docs/plugin-api.md` is normative.
- `tests/test_plugin_docs.py` - pin the corrected public documentation: export may run before a host-side built-in and may be called more than once; export is idempotent; a backend must not delete its only workspace copy when export fails; `ExportReport(exported=False)` is not an error; the one-shot finalization wording and capability row are corrected.
- `docs/plugin-api.md` - state that a host-side built-in that reads the workspace triggers `BackendSession.export()` first, that a backend with a host-side workspace action must advertise `workspace_export`, and that the run fails with `BackendCapabilityError` otherwise. Export may be called before a host-side built-in and again at run end, may be called more than once, is idempotent, must not delete the only workspace copy on failure, and must not report success after a partial local mirror write. The replacement must keep the still-true promises that export is not per step and `close` is called once. Also correct the one-shot export and close wording and the capability row at `docs/plugin-api.md:174`.

**Delete:**

- None.

**Read (context only):**

- `src/fabriek/engine/actions.py` - the `commit` action's cwd and side effects.
- `src/fabriek/backends/docker/backend.py` - the per-execution sync that makes the hook unnecessary for Docker file synchronisation.
- `src/fabriek/backends/docker/session.py` - the truthful `ExportReport` behavior.
- `src/fabriek/plugin/contract.py` - `BackendCapabilities.workspace_export` and `BackendSession.export`.
- `tests/test_actions.py` - existing real-git commit tests, so the new hook does not duplicate them.

## Design

1. **Mark workspace-reading host actions on the registry, not by name in the stage node.** Add `Registry.workspace_actions: set[str]` and `requires_workspace` to `add_action`. `default_registry` registers `commit` with `requires_workspace=True`. The stage node asks the registry whether the action is marked. Rejected: checking `step.action == "commit"` in `stages.py`, because the hook is then not generic and a future built-in would need another special case. Rejected: moving `commit` to the sandbox, because that changes its trust boundary and credentials.

2. **Give `Runtime` one optional hook.** Add `Runtime.before_host_action: Callable[[], None] | None = None`. `_run_pipeline` sets it from `getattr(sandbox, "before_host_action", None)`. The production `LiveBackendSession` supplies the hook. A bare legacy sandbox may keep it `None`, but any marked host action that executes with no hook must fail loudly rather than silently skip the export. This keeps runtime construction simple and avoids a new protocol class.

3. **Call the hook before the host function, not around it.** In the host-side action branch, if the action is marked, require and call the hook, then call `fn(state, step.params)`. A missing hook is a programming/configuration error and fails the step before the action runs. The existing exception handling in `make_action_node` converts a hook failure into `failed: True` and `failed_step`. The action function must not run after a failed export. The hook runs before the action's internal early returns, including the dirty-at-start `commit` skip; that is intentional because the export is a workspace mirror, not a commit. The commit still skips, and the alternative of action-specific ordering is rejected.

4. **Make the live session enforce the capability.** `LiveBackendSession.before_host_action()` checks `workspace_export`. If unsupported, it raises `BackendCapabilityError` naming the backend and the action boundary. If supported, it calls its own `export()`, which calls the public `BackendSession.export(ExportRequest())`. `LiveBackendSession.export()` itself returns `ExportReport(exported=False)` for an unsupported capability, so the hook must do the capability check first rather than relying on the export return. It must not call `DockerBackend._sync_back` directly and must not know Kubernetes. Docker already synced during execution, so this call is an early, safe report, not a new sync. For AKS, the plugin performs the real PVC export. No public symbol, signature, value type, capability, or error code changes. It does add a documented lifecycle obligation: export may be called more than once, and the docs must say so. An existing plugin that treated export as one-shot finalization could consume state, so the docs must carry a compatibility note. Whether the release treats that as a documentation clarification or a compatibility event is a release-versioning decision, not part of this plan.

5. **Do not fail just because `exported` is false.** An export can legitimately report no changes, for example a read-only run or a commit with nothing staged. The capability check is the hard gate. A truthful `ExportReport(exported=False)` proceeds and the action decides whether there is anything to do. The hook must not convert a false report into an error.

6. **Do not export for every step.** The hook runs only before host-side built-ins marked as workspace-reading. Sandbox actions, commands, agents, briefs, and unmarked host actions do not call it. The final `live.export()` in `graph.py` remains in place for the end-of-run export and cleanup path.

7. **Repeat calls are safe.** A retry of a workspace-reading action calls the hook again. Export is a read/copy operation from the backend's perspective; it must not mutate the run state, consume one-shot resources, or delete cluster resources. The AKS plugin owns the export idempotence in unit 15. The core cannot provide an atomic staging tree across a remote backend, so the backend contract is: export is idempotent, and a backend must not delete its only workspace copy when an export fails. The core also makes no local-mirror atomicity guarantee. The backend must either stage the local destination and swap only after a successful export, or fail before writing any local file; it must never report success after a partial local write. Core calls `close()` unconditionally, so the backend must not interpret close as permission to delete the only copy after a failed export. `docs/plugin-api.md` must state this, and unit 15 must verify the failed-export path. The final export and close remain in place; a failed final export is not permission to destroy the only remote copy. Unit 15 FR-15.12 and FR-15.32 must be amended so close does not delete the PVC after a failed export until the workspace is preserved or the operator explicitly abandons it. No preserve-resources flag is added here. Docker does not perform an additional file sync in the hook; its existing export reporting still runs.

8. **Document the new plugin obligation.** `docs/plugin-api.md` must say that `workspace_export` is not just an end-of-run convenience: when a host-side built-in needs the workspace, Fabriek calls `export()` before it. A backend with a host-side workspace action must advertise `workspace_export`; otherwise the run fails with `BackendCapabilityError` before the action. A backend that advertises the capability must return with the local destination updated before the call resolves. It must also correct the current statement at `docs/plugin-api.md:150-151` that export and close happen only once at finalization: export may be called more than once, including before a host-side built-in, and `ExportReport(exported=False)` is not an error. The replacement must keep two still-true promises: export is not per step, and `close` is called once. It must also say that `close` after a failed export must not delete the only workspace copy, and that a failed export must not leave a partial local mirror.

9. **This plan amends the unit-15 requirement wording, not the public contract.** Unit-15 FR-15.20, FR-15.22, FR-15.12, and FR-15.32, and the Q7 answer, must be amended when unit 15 resumes. FR-15.20 currently says no between-step export; FR-15.22 currently says export runs after the pipeline and before close; FR-15.12 and FR-15.32 currently say close deletes run resources after export or failure. The amendment must allow an additional pre-host-action export before `commit` while keeping the full-run export at the end, and must prevent close from deleting the only workspace copy after a failed export until preservation or explicit abandonment. The pre-commit call is an explicit lifecycle event, not per-step export. This plan is the authority for the core behavior until that amendment lands. Unit-14 functional design records are historical; add a note there that export may be called before a host-side action, without treating that record as normative.

## Dead code to remove

None. This plan adds one call point and one capability check; it removes no production surface.

## Assumptions

- Verified: `commit` is the only host-side built-in in `default_registry` (`registry.py:281`).
- Verified: Docker syncs declared read-write paths during execution (`backend.py:921-922`), so a pre-commit export cannot lose changes and is not the primary sync mechanism.
- Verified: `LiveBackendSession` is the object passed as `Runtime.sandbox` in the production graph (`graph.py:340-383`).
- Verified: `BackendCapabilities.workspace_export` defaults to true (`contract.py:86-90`). `LiveBackendSession.export()` does not raise for an unsupported capability; it returns `ExportReport(exported=False, detail="...")` (`compose.py:328-332`). The new hook must check the capability itself before calling export.
- Verified: no public symbol, signature, value type, capability, or error code changes (`src/fabriek/plugin/contract.py:34-72`).
- Unverified: whether existing plugins treat the one-shot export wording in `docs/plugin-api.md:150-151` as a contract. The plan changes the documented call count and adds idempotence and preserve-on-failure obligations. Docs must carry a compatibility note; release versioning is a separate decision resolved in Verification 6.
- Verified: a failed or partial remote export has no atomic staging guarantee in core; the backend contract must make export idempotent and must not delete its only workspace copy on failure.
- Unverified: the AKS plugin's export implementation will actually update the local workspace before returning. That is unit 15 work; this plan only guarantees that the core calls it at the right time and fails loudly when the capability is absent.

## Tests

- `tests/test_registry.py`: `default_registry().workspace_actions == {"commit"}`; a custom `add_action("x", fn)` is not in the set; `add_action("x", fn, requires_workspace=True)` is in the set; duplicate names still raise; the marker does not change the existing host-action seal.
- `tests/test_pre_host_action_export.py`: the single owner for the hook contract. A marked host action records `["hook", "action"]`; an unmarked host action records only `["action"]`; a hook that raises `BackendCapabilityError` returns a failed update and the action body does not run; a marked action with no hook fails loudly; a marked action with a hook recorder and `commit_allowed=False` asserts the hook ran and `verified_state["commit"]` is the dirty-at-start skip string; one end-to-end stage-node test asserts the same ordering. Keep the ordering and failure contract here.
- `tests/test_stages.py`: ordinary host action exception behavior stays as today; update `test_commit_action_never_routed` to provide a recording hook and assert the hook ran before the skip; add a real commit outcome test with a temporary git repository, a marked host action whose hook writes a file into the repository, then `commit` runs and the resulting commit contains that file.
- `tests/test_backend_session_contract.py`: a live session with a recording backend calls `export` exactly once from `before_host_action`; a live session with `workspace_export=False` raises `BackendCapabilityError` before calling `export`; an export exception is surfaced, not swallowed; a session whose export returns `ExportReport(exported=False)` proceeds without raising.
- `tests/test_run_pipeline_backend.py`: a minimal pipeline with a marked host action receives a runtime whose `before_host_action` is the live session hook and the marked action triggers one pre-action export plus the final end-of-run export; a bare legacy sandbox leaves the hook `None`; a marked action with no hook fails loudly.
- `tests/test_docker_backend_package.py`: a hook-with-Docker-session test wraps `DockerBackendSession` in `LiveBackendSession`, calls `before_host_action`, asserts the Docker export report is used and `Sandbox.run` is not invoked again.
- `tests/test_plugin_docs.py`: assert the public docs no longer claim export happens only once at finalization; they state export may be called before a host-side built-in and at run end, is not per step, may be called more than once, is idempotent, must not delete the only workspace copy on failure, must not report success after a partial local write, and `close` is called once; `exported=False` is not an error; the capability row says a host-action pipeline requires `workspace_export`; and a compatibility note tells existing plugins not to treat export as one-shot finalization.
- Existing `tests/test_actions.py` commit tests must stay green unchanged.

## Verification plan

1. Run `tests/test_registry.py tests/test_stages.py tests/test_backend_session_contract.py tests/test_run_pipeline_backend.py tests/test_pre_host_action_export.py tests/test_actions.py` with the main `.venv`.
2. Run the full non-Docker suite.
3. Run the Docker-marked suite to preserve existing local-backend behavior. It does not cover the hook. `tests/test_docker_backend_package.py::test_live_session_before_host_action_uses_the_docker_export_report` proves the hook path with a Docker session wrapped in `LiveBackendSession` and asserts one export plus no extra `Sandbox.run`; the real commit outcome is proven by the temporary-repository stage test.
4. Run `python tools/check_no_em_dash.py`, `tests/test_repo_ascii.py`, `compileall`, and `git diff --check`.
5. Inspect the final diff for accidental import of `fabriek.backends` into core or engine outside the existing composition boundary.
6. Verify `docs/plugin-api.md` no longer contradicts itself: export is not per step, close is called once, export may be called more than once including before a host-side action, the capability is required for host-action pipelines, and a failed export preserves the only workspace copy and does not leave a partial local mirror. Verify the unit-14 business-logic-model note. The unit-15 amendment is an entry condition, not just a note: before unit-15 construction starts, FR-15.20, FR-15.22, FR-15.12, FR-15.32, and the Q7 answer must be amended and unit 15 must include a failed-export preservation test.

## Out of scope

- Implementing the Kubernetes/AKS plugin, its PVC export, or its Job lifecycle.
- Per-step export after every execution.
- Moving `commit` into the sandbox or adding push/PR behavior.
- Changing public `BackendSession` types, signatures, or capabilities beyond documenting the existing `export()` lifecycle obligation.
- GitHub remote branches, PR creation, or credential handoff.
- Release metadata; this is a core behavior change for a later release, not a release PR.

## Sequencing

This plan is preliminary work for unit 15. It must land before the Kubernetes plugin implementation so the plugin can rely on the core calling `export()` before `commit`. It is independent of the plugin repository and can be implemented and reviewed on its own PR. Docker file behavior and existing export reporting must stay unchanged. The premature unit-15 workflow plan is not a dependency of this work and must not be treated as approved. When unit 15 resumes, its requirements and Q7 answer must be amended to permit the additional pre-host-action export while keeping the full-run export at the end.

## Decisions (recorded ready)

1. Mark workspace-reading host actions with `requires_workspace` on `Registry.add_action`; do not hardcode `commit` in the stage node.
2. `Runtime.before_host_action` is optional and is sourced from the live session via `_run_pipeline`.
3. `LiveBackendSession.before_host_action()` calls the existing public `export()` path and enforces `workspace_export` with `BackendCapabilityError`.
4. A false `ExportReport.exported` is not an error; the capability check is the hard gate.
5. The hook runs only for marked host-side built-ins, never for sandbox actions, commands, agents, or briefs.
6. The final end-of-run `live.export()` remains unchanged.
7. Docker's per-execution sync remains the primary local sync; the hook adds no additional file sync, though the existing Docker export reporting may still run.
8. `docs/plugin-api.md` documents the export-before-host-action obligation, that export may be called more than once, and that `ExportReport(exported=False)` is not an error.
9. This plan amends the unit-15 requirement wording for FR-15.20, FR-15.22, FR-15.12, and FR-15.32 and the Q7 answer when unit 15 resumes. It changes no public type, signature, or capability; the call-count change needs a compatibility note for existing plugins, and release versioning is a separate decision.
10. A backend must make export idempotent, must not delete its only workspace copy when export fails, and must stage-and-swap the local mirror or fail before any local write; core does not add an atomic staging tree or a preserve-resources flag.

## Review findings (recorded ready)

### Round 1 - assumptions and blind spots

Reviewer session `ses_daecf0674ffe220dmmd1rW8kF7`. Verdict: NEEDS CHANGES. No Critical findings.

- Important: unit-15 requirements say export runs once at run end; plan added a mid-run export without recording the amendment. Applied: Design 9, Assumptions, Sequencing, Decisions 9.
- Important: docs still say export and close happen once at finalization. Applied: Files, Design 8, Tests, Verification 6.
- Important: the claimed verified behavior was wrong; `LiveBackendSession.export()` returns a false report rather than raising for an unsupported capability. Applied: Assumptions, Design 4, test for false report.
- Important: failed pre-commit export had no preservation/atomicity decision. Applied: Design 7 and Decision 10, backend idempotence/preservation obligation.
- Important: tests pinned calls, not commit outcome. Applied: Tests now include a real temporary-repository commit test.
- Important: a missing hook could silently skip. Applied: Design 2 and 3, missing-hook failure test.
- Minor: docs and compatibility wording. Applied: Design 9 and Decisions 9.

### Round 1 - structure and coverage

Reviewer session `ses_daecf0663ffeJ7UpykOSAT38A2`. Verdict: NEEDS CHANGES. No Critical findings.

- Important: unit-15 requirement conflict. Applied: Design 9, Assumptions, Sequencing, Decisions 9.
- Important: Decision 4 had no test for a false export report. Applied: Tests, `test_backend_session_contract.py`.
- Important: the Docker verification claim was false; no Docker-marked commit test. Applied: Verification 3 and Tests now distinguish the recording-session proof from a real commit outcome.
- Important: docs decision was incomplete and left contradictory docs. Applied: Files `test_plugin_docs.py`, Design 8, Verification 6.
- Minor: the focused test file description was too broad. Applied: Files entry narrowed.
- Minor: the hook-not-for-other-step-kinds decision had no direct test. Applied: Tests now name the unmarked host action case; the step kinds do not enter this branch.
- Minor: the final export had no post-hook test. Applied: `test_run_pipeline_backend.py` now asserts the final export still fires.
- Minor: the hook runs before the dirty-at-start commit skip. Applied: Design 3 states this is intentional; the commit still skips.
- Minor: the focused test file's description was broader than its contents. Applied: the Files entry is narrowed to one end-to-end stage-node test plus the missing-hook case.
- Minor: the claim that the hook never runs for other step kinds had no direct test. Applied: the Tests section names the unmarked host-action case; sandbox actions, commands, agents, and briefs do not enter the host-action branch.

### Round 2 - structure and coverage

Reviewer session `ses_daec87ed1ffeMjJMQubmi10tjG`. Verdict: NEEDS CHANGES. No Critical findings.

- Important: the unit-15 amendment list omitted FR-15.12 and FR-15.32, the close and resource-deletion rules, so the plugin could delete the only PVC after a failed export. Applied: Design 7 and 9, Assumptions, Sequencing, Decisions 9 and 10 now name all four requirements and forbid deletion before preservation or explicit abandonment.
- Important: the new export idempotence and preservation obligation had no Files, Tests, or docs coverage and contradicted the plan's "no plugin contract" claim. Applied: Size, Files, Design 8, Tests, Decision 10, and Out of scope now describe the documented lifecycle obligation and the docs/test coverage without claiming a public type or capability change.
- Important: no test covered the deliberate hook-before-dirty-skip behavior. Applied: `tests/test_stages.py` now includes a marked action with `commit_allowed=False` that asserts the hook ran and the skip string was recorded.
- Important: the "no major-version bump" claim was unverified and contradicted the public one-shot export wording. Applied: Design 4, Assumptions, Decision 9, and Verification 6 now treat release versioning as a separate decision and require the docs/release review to resolve the one-shot compatibility question.
- Minor: Verification 3's Docker proof was not traceable. Applied: it names `tests/test_docker_backend_package.py::test_export_reports_written_read_only_and_zero_execution_runs`.
- Minor: action, registry, and stage line ranges were loose. Applied: tightened to `actions.py:206-254`, `registry.py:273-284`, and `stages.py:1222-1240`.

### Round 2 - assumptions and blind spots

Reviewer session `ses_daec87ed3ffegLLzTQIMq1m2nq`. Verdict: NEEDS CHANGES. No Critical findings.

- Important: the no-major-bump claim was unverified and changed a documented lifecycle promise. Applied: Assumptions now mark the compatibility question Unverified; Design 4, Design 8, Decision 9, and Verification 6 require a plugin-facing compatibility note and leave release versioning to the release owner.
- Important: preserve-on-failure and idempotence were not in the docs test, while core close is unconditional. Applied: Design 8 and Decision 10 now require docs to state that close after a failed export must not delete the only workspace copy; `tests/test_plugin_docs.py` pins it.
- Important: the docs correction could delete the still-true not-per-step and close-once promises. Applied: Design 8 and Verification 6 require the replacement to keep both.
- Important: Verification 3 cited a Docker test that does not cover the hook. Applied: added `tests/test_docker_backend_package.py::test_live_session_before_host_action_uses_the_docker_export_report`.
- Important: `workspace_export` was documented as optional while host-action pipelines require it. Applied: Design 8 and the docs test now state the capability requirement and the `BackendCapabilityError` failure mode.
- Important: local-mirror failure atomicity was undefined. Applied: Design 7 and Decision 10 require stage-and-swap or failure before any local write; Verification 6 requires the unit-15 failed-export preservation test.
- Minor: the dirty-at-start test would skip before reaching the skip behavior. Applied: the focused test owns a recording-hook dirty-skip case; `test_commit_action_never_routed` is updated to provide a hook.
- Minor: the unit-15 amendment was only a note. Applied: Verification 6 makes it an explicit unit-15 entry condition.
- Minor: the unit-14 functional design still said export is called once. Applied: Files adds the historical design-note amendment; Design 9 records it.
- Minor: ordering and failure tests were duplicated. Applied: Tests now assign the hook contract to `tests/test_pre_host_action_export.py`; `test_stages.py` keeps the real commit outcome and ordinary host-action behavior.
- Minor: capability-absent failed with the wrong public error type. Applied: the plan now uses `BackendCapabilityError`.
- Minor: stale line citations. Applied: `actions.py:206-254`, `registry.py:273-284`, `stages.py:1222-1240`, and the Runtime-field wording.
