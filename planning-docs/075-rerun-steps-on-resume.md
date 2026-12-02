# Rerun environment steps on resume - Plan

> **Status: COMPLETED**

**Goal:** A resumed run re-executes command steps marked `rerun_on_resume` that rebuild gitignored workspace state before re-entering the step that was interrupted or hard-failed, so a resume never assumes build output that the fresh export does not contain. The fabriek pipeline's `deps` step is the motivating case; enabling it there is a separate operator change.

**Size:** Medium. Touches the step schema, the state graph entry and routing, the resume planner, operator docs and tests. No data migration.

**Tech stack:** Python engine (LangGraph state graph and SQLite checkpointer, Pydantic config), pytest, YAML pipeline config, operator docs.

## Evidence

- Every process invocation materialises a fresh export: `src/fabriek/engine/isolation.py:1828` builds `Path(state_dir) / "exports" / uuid.uuid4().hex`. Nothing from a previous process's export survives into a resume.
- The export copies only files that are not gitignored (`src/fabriek/engine/step_workspace.py:82`, `:91`). `.gitignore:4` lists `.venv-sandbox/`, so the virtualenv built by `deps` is never exported.
- `deps` builds that virtualenv once per run (`fabriek/pipeline.yaml:82-90`). `restore` (`fabriek/pipeline.yaml:133`) and `test` (`:142`) invoke `.venv-sandbox/bin/python`, and the brief's environment facts point the dev agent at the same interpreter (`fabriek/pipeline.yaml:67`).
- A resume reads its state from the checkpoint (`src/fabriek/engine/graph.py:216-217`). A hard-failed run re-enters at the failed step (`graph.py:266-282`); a run interrupted mid-step leaves the interrupted node pending and replays it. Neither path re-runs `deps`, so the checkpointed `deps` pass outlives the export that produced it.
- The observed failure: resuming thread `8433f33a4ea340639d9681e487edf74e` re-entered `restore`, which ran `/bin/sh: 1: .venv-sandbox/bin/python: not found`.
- No step field currently expresses "run this again on resume": `StepConfig` (`src/fabriek/core/config.py:406-448`) has no rerun or always-run field, and the START edge (`graph.py:115-117`) and bump edge (`graph.py:113`) know only `resume_target` and `retry_target`.

## Files

**Create:** None.

**Modify:**

- `src/fabriek/core/config.py` (add `rerun_on_resume` to `StepConfig`; add a `_check_shape` validator restricting it to command steps).
- `src/fabriek/engine/graph.py` (add `resume_prefix` to `LoopState`; prefix-aware START and bump edges; resume prelude planning in `_run_pipeline`; pass a delta on resume; use checkpoint state for the viz start state).
- `src/fabriek/engine/stages.py` (prefix-aware verdict-pass routing in `make_router`; wrap each step node so the resume entry step clears the prelude).
- `tests/test_graph.py` (crash and hard-failure resume tests with a rerun step; fresh-run test).
- `tests/test_config.py` (accept the field on a command step; reject it on an agent step).
- `docs/cli.md` (state that steps marked `rerun_on_resume` run first on resume).
- `docs/pipeline.md` (`rerun_on_resume` field row and prose; tooling path, operator commit).
- `CHANGELOG.md` (`## [Unreleased]` entry; tooling path, operator commit).

**Delete:** None.

**Read (context only):**

- `src/fabriek/engine/isolation.py` (fresh export creation per process).
- `src/fabriek/engine/step_workspace.py` (gitignored files excluded from the export).
- `src/fabriek/engine/hostboundary.py` (tooling paths and the commit boundary).
- `tests/conftest.py` (`FakeSandbox` scriptable handler and `FakeAgents`).
- `fabriek/pipeline.yaml` (the current `deps` step; read-only context, not modified by this plan).

## Design

### 1. `rerun_on_resume` is a step field, command steps only

Add `rerun_on_resume: bool = False` to `StepConfig`. The existing `_check_shape` method (`src/fabriek/core/config.py:506-621`) gains a kind check that rejects the field on agent, action and brief steps with a message naming the step and the field, alongside its existing `setup` kind clause (`config.py:611-615`). The only need is to rebuild workspace-local build output, which is a command-step job; agent steps write tracked artifacts and actions are bookkeeping.

Rejected: hardcoding the step name `deps` in the engine. It puts pipeline vocabulary in engine code and fixes one pipeline only. Also rejected: allowing the field on every step kind. There is no use case for an agent or action step, and the wider surface would need its own semantics for artifacts and verdicts.

### 2. A resume computes a prelude of rerun steps before the entry target

`_run_pipeline` computes `target` as today: `failed_step`, else `retry_target`, else the first step for a hard failure; the pending step for a crash. It then computes the prelude in pipeline order:

```
[step.name for step in cfg.steps before target if step.rerun_on_resume]
```

Add `resume_prefix: list[str]` to `LoopState` and set `[]` in the fresh-run initial state. No config cross-validation is needed: a rerun step that is first, or that sits after the target, contributes nothing to that resume.

When the prelude is non-empty, print one line naming the rerun steps and the entry target (for example `Resuming: re-running deps before restore`), so an operator can see why a step whose checkpointed verdict says pass runs again. This is the log line Verification item 6 checks.

### 3. Routing: START enters the prelude, each prelude step jumps forward, the target clears the prelude

- START (`graph.py:115-117`): use `resume_prefix[0]` when the list is non-empty, else `resume_target`, else the first step.
- `make_router` (`stages.py:1223-1277`): when a step passed and its name is in `resume_prefix`, return the next prelude entry, or `resume_target` when it is the last entry. This bypasses the step's configured `on_pass`, so `deps` does not pull the run back through `dev` when the target is `test`.
- Bump edge (`graph.py:113`): use `resume_prefix[0]` when the list is non-empty, else `retry_target`.
- Wrap every step node so that, when it executes the step named by `resume_target` and a prelude is present, its update also sets `resume_target: None` and `resume_prefix: []`. The wrapper update is applied before the node's router runs, so the target's own `on_pass`, `on_fail` and retry bumps behave normally after entry.

A prelude step's own failure keeps the prelude, so a retrying `on_fail` sends the bump back to the prelude step and the attempt counter still bounds it. A non-retrying failure ends the run as it does today.

### 4. Resume passes a delta, not the full checkpoint state

The existing hard-failure path passes `{**values, ...}` (`graph.py:280-282`). `notes` and `mechanical_notes` use `operator.add`, so that duplicates them on re-entry (probe: a state with notes `["seed", "from-a"]` ends with `["seed", "from-a", "seed", "from-a", "from-a"]`). Build only the resume fields and pass that dict; the checkpoint already holds every other field. `resume_prefix` is written in the same delta.

### 5. Crash resumes with a non-empty prelude clear the pending task

A hard-failed checkpoint has no pending task (`next == ()`). A killed run does: `graph.get_state(config).next` names the node that was running. LangGraph applies an input dict to the state but keeps the pending task, so the prelude cannot start through `invoke` alone.

- Pending node is a configured step, prelude non-empty: set `target` to that step, call `graph.update_state(config, delta, as_node="success")` to clear the pending task, then `graph.invoke(delta, config)`. Because `next` is now empty, the invoke starts from START and enters `resume_prefix[0]`. `success` is added to every graph (`graph.py:114-118`) and is a reserved step name.
- Pending node is `bump` (a kill between a failure and its retry): set `target` to `values["retry_target"]`, call `graph.update_state(config, {"resume_target": target, "resume_prefix": prelude})` without `as_node` so the pending bump is preserved, and leave `initial=None`. The replay runs bump and its edge routes to `resume_prefix[0]`.
- Prelude empty, pending `success`, or no pending task: follow the existing path unchanged.

### 6. Existing behavior is unchanged when no step opts in

Every new branch keys off a non-empty `resume_prefix`, which only occurs when a step before the target has `rerun_on_resume: true`. Existing pipelines, including the reference pipelines in `tests/test_graph.py`, compute an empty prelude, so START, routing, bump and pending replay are identical. The hard-failure path now passes a delta instead of the full state, which changes only the duplicated-notes side effect.

### 7. The pipeline opt-in is a separate operator change

This plan does not edit `fabriek/pipeline.yaml`. The field is inert until a pipeline opts in, and the opt-in must come after the new engine is installed. `StepConfig` uses `extra="forbid"`, so an engine that predates the field rejects the key at load, before any step runs. The operator's `fabriek` is an installed package, not the repo source, so reinstalling is what makes the key understood. After that, the operator adds `rerun_on_resume: true` to `deps` in a separate one-line change.

`deps` is the only step in this pipeline that builds workspace-local, gitignored output. `restore` and `test` consume the environment and must not carry the flag.

Rejected: editing the pipeline in this plan. The construction loop would carry a tooling-path edit whose key the installed engine may not understand, and the loop does not commit tooling paths anyway.

### 8. Documentation and changelog

- `docs/pipeline.md`: add a `rerun_on_resume` row to the step field table (`:83-98`) and a short paragraph near the setup prose. State that it applies to command steps only; that on a resumed run, marked steps before the resumed step run first and control then jumps to the resumed step; and that it is for build output that lives outside git.
- `docs/cli.md`: update the `--resume` row (`:19`) to state that steps marked `rerun_on_resume` run first.
- `CHANGELOG.md`: add an `### Added` entry under `## [Unreleased]`. No `### Consumer adoption` section: the field is opt-in and no consumer pipeline edit is required.

Public docs describe current behavior only: no incident narrative, no plan IDs, no version-pinned commands.

## Assumptions

- Verified: the export directory is fresh per process, and gitignored paths are excluded - `isolation.py:1828`, `step_workspace.py:82,91`, `.gitignore:4`.
- Verified: a resumed process starts with `initial=None` and reads the checkpoint - `graph.py:216-217`; a hard-failed run re-enters at `failed_step` - `graph.py:266-282`.
- Verified: `next` names the pending node, `invoke(input)` keeps pending tasks, and `update_state(..., as_node=<terminal>)` clears them - probed against the installed `langgraph` 1.2.12 and `langgraph-checkpoint` 4.2.0.
- Verified: `operator.add` fields duplicate when the full checkpoint state is passed as input, and do not duplicate when only a delta is passed - same probe.
- Verified: existing crash resume replays a pending node - `tests/test_graph.py:365-381`.
- Verified: `success` is added to every graph and reserved from step names - `graph.py:114-118`, `PipelineConfig._check_graph` in `config.py`.
- Unverified: `update_state(config, delta, as_node="success")` behaves the same on the production graph with `SqliteSaver` as on the probe graph with `InMemorySaver` - resolved by the new crash-resume test, which uses the real SQLite checkpointer.
- Unverified: a real process kill leaves the same checkpoint shape as the test's interrupted command - resolved by the operator dogfood check in the Verification plan; the new crash test also exercises the resume path end to end.

## Tests

`tests/test_graph.py`: add a resume suite with a pipeline shaped `deps` (command, `rerun_on_resume: true`, writes `.pr/deps.marker`) -> `dev` (agent) -> `test` (command, exits 0 only when `.pr/deps.marker` exists) -> `commit`.

- `test_crash_resume_reruns_prelude_step`: the `FakeSandbox` handler raises `KeyboardInterrupt` on the first `test` invocation. Delete `.pr/deps.marker` after the crash. Resume. Assert the run succeeds, `deps` ran twice, `test` ran twice, `agents_called == ["dev"]`, and commit was reached.
- `test_hard_failure_resume_reruns_prelude_step`: `test` exits 1 on the first run and has no `on_fail`, so the run hard-fails. Delete the marker. Resume. Assert success, `deps` ran twice, `agents_called == ["dev"]`. Also read the final checkpoint through `SqliteSaver.get_tuple` from `.pr/loop-checkpoints.sqlite` and assert `notes` and `mechanical_notes` hold no duplicated copy of their pre-resume values, pinning the delta-input decision.
- `test_resume_runs_multiple_prelude_steps_in_order`: two rerun command steps before `dev`; after a failure downstream, both run in pipeline order before the target.
- `test_crash_during_bump_resume_reruns_prelude_step`: a second pipeline variant gives `test` a retrying `on_fail` (`goto: dev`) and `on_pass: success`, so the first run completes without a commit. After that run, build a runtime the same way `TestTopology` does and compile the graph with a `SqliteSaver` on `.pr/loop-checkpoints.sqlite`, then inject a fail state for `test` that mirrors the retrying-failure update `make_command_node` writes - `failed: False`, `step_verdicts: {test: "fail"}`, `retry_target: "dev"`, and `attempt` below `max_attempts` - with `update_state(..., as_node="test")` so `next == ("bump",)`. Resume. Assert `deps` runs before `dev`, the run completes, and the attempt counter advanced from the bump.
- `test_fresh_run_runs_prelude_step_once`: a normal first run executes `deps` exactly once; the prelude is empty on a fresh run.

`tests/test_config.py`:

- `test_rerun_on_resume_rejected_on_agent_step`: an agent step carrying the field raises `ValueError` naming the step and field.
- `test_rerun_on_resume_accepted_on_command_step`: a command step loads with the field `True`.

Existing resume tests (`test_resume_from_crash`, `test_resume_after_hard_failure_reenters_failed_step`, `test_resume_via_stream_continues`, `test_resume_applies_max_attempts_override`) stay unchanged and must pass: their pipelines have no rerun step, so the prelude is empty.

## Verification plan

1. Red first: the new resume tests (crash-at-step, hard failure, multiple prelude, bump-pending, fresh-run prelude) and the config tests fail before the engine change. Run `pytest tests/test_graph.py -q -k "resume or prelude"` and `pytest tests/test_config.py -q -k rerun_on_resume`.
2. `pytest tests/test_graph.py -q` and `pytest tests/test_config.py -q`.
3. Full suite: `pytest tests/ -q -m "not docker"`, which includes `tests/test_repo_ascii.py`.
4. Unverified item: the production `SqliteSaver` accepts `update_state(..., as_node="success")` and clears the pending task - proved by the crash test passing with the real checkpointer.
5. Unverified item: `update_state` without `as_node` preserves a pending bump and the replayed bump edge routes into the prelude - proved by the bump-pending test passing with the real checkpointer.
6. Unverified item: a real kill leaves the same checkpoint shape - operator check after the engine is installed: in a scratch worktree, run a scratch copy of the pipeline that marks `deps` with `rerun_on_resume: true`, kill it during `restore`, confirm the resume log names `deps` as re-run, and confirm the run proceeds past `restore`. Manual check, not a dev-agent step, and it does not edit the repository's pipeline.
7. Tooling-path commits: `docs/pipeline.md` and `CHANGELOG.md` are not committed by the loop. The operator commits them after installing the new engine. `fabriek/pipeline.yaml` is not part of this plan.

## Out of scope

- Reusing or preserving a previous process's export, or copying gitignored build output into a new export. The export lifecycle stays as it is.
- Rerun support for agent, action or brief steps.
- Automatic resume; resume stays an explicit `--resume`.
- Runs that ended without `failed=True`, for example attempt exhaustion. `graph.py:266-282` re-enters only hard-failed runs, while `docs/cli.md:19` also claims exhaustion resumes. That mismatch predates this plan and is unchanged.
- Changing `restore` or `test` semantics.
- Adding `rerun_on_resume: true` to `fabriek/pipeline.yaml`. The engine field and docs land here; the operator opts `deps` in as a separate change after the engine is installed.
- Any change to unit-6 or the consumer's application code. This plan changes the fabriek engine only; unit-6 is the run that exposed the defect, not part of the fix.

## Sequencing

1. Red first: write the new resume and config tests and confirm they fail - the config rejects the unknown field, and the resume tests fail on the missing prelude behavior. Run `pytest tests/test_graph.py -q -k "resume or prelude"` and `pytest tests/test_config.py -q -k rerun_on_resume`.
2. Add the config field and validator (`config.py`).
3. Add the state field, START and bump edges, resume prelude planning and delta input (`graph.py`); add prefix routing and target clearing (`stages.py`).
4. Green: `pytest tests/test_graph.py -q` and `pytest tests/test_config.py -q`.
5. Docs (`docs/cli.md`, `docs/pipeline.md`, `CHANGELOG.md`).
6. Install the updated engine in the operator environment.
7. Operator commit of the tooling paths (`docs/pipeline.md`, `CHANGELOG.md`).
8. Operator dogfood resume using the scratch pipeline copy from Verification item 6. The repository's `fabriek/pipeline.yaml` is not edited by this plan.

## Decisions (recorded ready)

1. A step opts into resume re-execution with `rerun_on_resume: true`, and the field is limited to command steps.
2. On resume, every rerun step before the entry target runs first in pipeline order, then control jumps directly to the target; intervening steps do not run.
3. The prelude clears when the target is entered, so the target's retries follow its configured `on_fail` path.
4. Crash resumes with a non-empty prelude clear the pending task and start from START; crash resumes without a prelude keep the existing replay.
5. Resume passes a delta to the graph, never the full checkpoint state.
6. This plan does not edit `fabriek/pipeline.yaml`; the operator opts `deps` in as a separate change after the new engine is installed.
7. `docs/pipeline.md`, `docs/cli.md` and `CHANGELOG.md` describe the field; the pipeline docs and changelog are tooling paths committed by the operator.

## Review findings (recorded ready)

Round 1 (two reviewers, parallel):

- Important (structure/coverage): the delta-input decision had no test that would fail if the full checkpoint state were passed again. Applied: `test_hard_failure_resume_reruns_prelude_step` now reads the final checkpoint through `SqliteSaver.get_tuple` and asserts `notes` and `mechanical_notes` hold no duplicated pre-resume values.
- Important (assumptions/blind spots): the bump-pending crash branch had no test. Applied: added `test_crash_during_bump_resume_reruns_prelude_step`, which fabricates `next == ("bump",)` through the public `update_state` API (probed: `update_state(as_node=<step>)` evaluates the step's conditional edge and schedules the bump), and added the matching Verification item.
- Minor (both reviewers): the plan called the existing kind check a "setup validator". Applied: it now cites `StepConfig._check_shape` (`config.py:506-621`) and the setup clause (`config.py:611-615`).
- Minor (assumptions/blind spots): Sequencing put implementation before the red tests, contradicting Verification item 1 and the repo's TDD rule. Applied: Sequencing now writes and runs the failing tests first, then the config change, then the engine change, then green.
- Minor (assumptions/blind spots): the Evidence bullet said the dev agent invokes `.venv-sandbox/bin/python` without a citation. Applied: it now cites `fabriek/pipeline.yaml:67` (the brief's environment facts).

No Critical findings in round 1. Round 2 re-review dispatched because round 1 carried Important findings.

Round 2 (both reviewers, parallel):

- Important (assumptions/blind spots): the bump test's injected fail state did not pin `retry_target`, but the pending-bump resume path reads it; without it the resume target is `None` and the branch never runs. Applied: the test now injects the same update `make_command_node` writes on a retrying failure - `failed: False`, `step_verdicts: {test: "fail"}`, `retry_target: "dev"`, `attempt` below `max_attempts`.
- Minor (structure/coverage): Verification item 1's `-k resume` did not select the fresh-run prelude test, and the "exactly as TestTopology" wording implied a checkpointer `TestTopology` does not use. Applied: the selection is now `-k "resume or prelude"`, and the test says to build the runtime as `TestTopology` does and attach its own `SqliteSaver`.
- No Critical findings in round 2. Round 3 re-review of the assumptions checklist was dispatched because round 2 carried an Important finding.

Round 3 (assumptions reviewer):

- No Critical or Important findings. Confirmed the injected fail state is the necessary and sufficient set to reproduce a real crash-during-bump checkpoint, and the resume trace routes bump -> `deps` -> `dev` correctly.
- Minor: the mirrored Sequencing step 1 still used `-k resume`, omitting the fresh-run test from the red-first pass. Applied: it now uses `-k "resume or prelude"`, matching Verification item 1.

Post-review scope change (user request): the plan no longer edits `fabriek/pipeline.yaml`. The engine field, tests and docs remain; the pipeline opt-in is a separate operator change made after the new engine is installed. This removes the only functional ordering constraint from the plan's own deliverables, and the plan's own run cannot leave a tooling-path edit in the worktree.
