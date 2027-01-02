# Worktree-free run workspaces - Plan

> **Status: APPROVED**

**Goal:** Replace run worktrees, filtered Docker exports and per-execution sync-back with one persistent, `.git`-free run workspace per plan entry, private host Git control, immutable attempt configuration and preventive write mounts. Preserve original-checkout isolation, explicit pipeline commits, non-forced branch publication and useful failed-run state.

**Size:** Large. This replaces run storage, host Git handling, Docker workspace mounting, lifecycle CLI, onboarding and migration surfaces, and removes two complete transfer implementations.

**Tech stack:** Python 3.12, Git plumbing through subprocesses, Docker bind mounts and execution profiles, YAML pipeline configuration, JSON/SQLite run state, pytest with real temporary repositories and real Docker integration tests, TLA+/TLC for lifecycle concurrency.

## Evidence

- The Docker backend explicitly keeps the real repository unmounted and uses a filtered export instead: `src/fabriek/backends/docker/backend.py:9-15`.
- `StepWorkspace` materialises that export, excluding `.git`, initially ignored paths, caches, run state and `sync_excludes`: `src/fabriek/backends/docker/step_workspace.py:1-9,53-101,122-183`.
- Docker mounts the export, including a read-only export root with selected rw descendants: `src/fabriek/backends/docker/backend.py:235-258,428-439`.
- Every profile execution with rw paths is followed by a transfer unless cancellation or close sets `_stop`: `src/fabriek/backends/docker/backend.py:794-809`.
- `_sync_back` filters and checks changes before copying them and derives audit/`wrote_workspace` data from the transfer: `src/fabriek/backends/docker/backend.py:1043-1071`; `src/fabriek/backends/docker/sync_back.py:109-239`.
- The destination copy follows an existing destination symlink even with `follow_symlinks=False`, and does not contain destination ancestors: `src/fabriek/backends/docker/sync_back.py:228-234`.
- `DockerBackendSession.prepare()` returns the export root and `export()` only reports earlier per-execution transfers: `src/fabriek/backends/docker/session.py:87-102,174-186`.
- Universal run worktrees made the original concurrent-checkout reconciliation rationale obsolete: `planning-docs/073-worktree-isolated-runs.md`; current fanout orchestration is in `src/fabriek/engine/cli.py:551-561,623-626`.
- Current lane enforcement is post-execution and all-or-nothing: `tests/test_036_banned_commands_and_lane_boundary.py:134-173`. Current cancellation deliberately drops partial export writes: `tests/test_isolation.py:1337-1379`.
- The existing source-symlink behavior that must not be lost during migration is explicit in `tests/test_sync_back.py:100-114`.
- Host configuration is not immutable today: agent files are loaded per step in `src/fabriek/engine/stages.py:217-240`, loader sources are tracked in `src/fabriek/engine/loaders.py:143-173`, AI-DLC sources in `src/fabriek/engine/extensions/aidlc.py:166-175`, and brief content is re-read in `src/fabriek/engine/stages.py:694-785`.
- Host commits currently use `Path.cwd()`, `git add -A`, checkpoint/tooling exclusions, a dirty-at-start guard and disabled hooks: `src/fabriek/engine/actions.py:20-47,189-254`; `src/fabriek/engine/graph.py:306-307,440-445`.
- The backend-neutral policy and plugin API already distinguish declared mount `write_paths` from other workspace rules: `src/fabriek/core/workspace_policy.py:89-142`; `docs/plugin-api.md:331-352`.
- Init currently detects projects and recipes but emits no repository-write or scratch policy: `src/fabriek/engine/onboarding/init.py:66-129,300-391,504-519`.
- An initial throwaway Git probe established that a non-bare control clone, `read-tree`, `checkout-index -f -a`, explicit `--git-dir`/`--work-tree`, ordinary `git commit`, and local fetch can materialise, modify, commit and publish from a workspace without `.git` while leaving the original HEAD, index and checkout unchanged. Base `cb86a13` produced run commit `8835749`; ignored scratch was not committed. The initial clone used `--shared`; the final independent full-clone mode is explicitly Unverified below. Reproducible probe repositories and outputs remain under `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/archive-only-git-probe-20270101-a/`, and the Verification plan converts the claims into committed real-Git tests.
- The same probe established that `checkout-index` preserves literal `export-subst` content and includes `export-ignore` files, avoiding `git archive` extraction semantics.
- Advisory TLA+ extraction for this plan passed with 124,381 generated states, 20,700 distinct states and depth 23. The model covered two runs, two attempts, run locks, materialisation, retry/resume, workspace changes, commit/publication, cancellation and immutable snapshots.

## Files

### Create

- `src/fabriek/engine/run_storage.py`: run identity, persistent layout, metadata, readiness, per-run lock, retry/resume/new-run selection and run status.
- `src/fabriek/engine/host_git.py`: control repositories, base resolution, materialisation, staging, commits, status and non-forced publication.
- `src/fabriek/engine/control_snapshots.py`: resolved host-source discovery, per-attempt snapshots, hashes and snapshot-based reads.
- `src/fabriek/backends/docker/mount_policy.py`: validated write/scratch declarations and conversion of requested mounts into concrete effective Docker ro/rw binds.
- `tests/test_run_storage.py`: real-filesystem run layout, locking, readiness, retry/resume/new-run and metadata tests.
- `tests/test_host_git.py`: real-Git materialisation, change, scratch, commit, isolation, publication and conflict tests.
- `tests/test_control_snapshots.py`: complete source discovery, immutable reads, refresh and hash-manifest tests.
- `tests/test_mount_policy.py`: deterministic validation and effective-mount tests without filesystem mocks.

### Modify: configuration, contracts and run model

- `src/fabriek/core/config.py`: add strict `write_allowlist` plus concrete/pattern `scratch_paths`; reject legacy keys and invalid/ancestor paths with actionable errors; preserve non-fatal shadowed-artifact warnings.
- `src/fabriek/core/workspace_policy.py`: carry resolved write/scratch policy while retaining plugin `write_paths` as the union of declared rw mounts.
- `src/fabriek/core/execution/mounts.py`: represent normalized concrete mount relationships required by effective-mount calculation.
- `src/fabriek/plugin/contract.py`: preserve the generic `BackendSession.prepare()`/`export()` contract and make `BackendResult.wrote_workspace` explicitly tri-state so Docker can report an unknown write outcome instead of redefining mount capability as an observed write.
- `src/fabriek/core/execution/boundary.py`: make `SandboxExecutionResult.wrote_workspace` tri-state and preserve sandbox execution/cancellation behavior.
- `src/fabriek/core/backend/contract.py`: preserve its public backend-contract re-exports while the underlying plugin and execution contracts change.
- `src/fabriek/core/orchestration/ports.py` and `src/fabriek/core/orchestration/step_executor.py`: carry resolved run/workspace policy and request allowlists without transferring Docker files.
- `src/fabriek/core/run/model.py`, `src/fabriek/core/run/projection.py` and `src/fabriek/core/run/legacy.py`: persist new run/workspace/branch/snapshot metadata and nullable write outcomes without coercing null to false; retain old-history replay semantics and update empty-result discrimination.
- `src/fabriek/core/fanout/model.py` and `src/fabriek/core/fanout/launcher.py`: add independent-run selection and remove worktree-root/prefix orchestration.
- `src/fabriek/api.py`: add new-run selection and reject removed worktree options explicitly.

### Modify: engine lifecycle and host behavior

- `src/fabriek/engine/graph.py`: resolve/create run storage, acquire the run lock, use control snapshots and invoke host Git without `Path.cwd()` discovery or a run-workspace dirty-at-start guard.
- `src/fabriek/engine/actions.py`: delegate commit/status behavior to host Git; preserve no-change results and disabled hooks; stamp completed plans into the persistent workspace with containment/no-follow handling.
- `src/fabriek/engine/agents.py`, `src/fabriek/engine/loaders.py`, `src/fabriek/engine/extensions/aidlc.py`, `src/fabriek/engine/stages.py` and `src/fabriek/engine/compose.py`: resolve every host-interpreted source from the attempt snapshot; preserve intentional host output writes to the workspace; log unknown Docker write outcomes without treating them as true or false.
- `src/fabriek/engine/dryrun.py`: validate the new policy and render requested versus effective mounts without creating a filtered export.
- `src/fabriek/engine/hostboundary.py`: retain orchestrator-install containment; remove tooling-cleanliness execution guards and move resolved source enumeration into control snapshots. The existing guarantee that the loop never commits tooling is deliberately replaced as recorded in Design 4 and Decision 20.
- `src/fabriek/engine/cli.py`: run from the original checkout, add `--new-run`, resolve resume by reported run identity, remove automatic worktree `cd`, and reject `--worktree-root`/`--worktree-prefix` with migration guidance.
- `src/fabriek/engine/fanout.py`, `src/fabriek/engine/repo_fanout.py` and `src/fabriek/engine/fanout_progress.py`: remove worktree forwarding/naming and expose workspace, branch and run identity in progress/status.
- `src/fabriek/engine/run_status.py` and `src/fabriek/reporting/sources.py`: discover new run storage and old history; report workspace, base, branch, checkpoint, snapshot and uncommitted/scratch state.
- `src/fabriek/engine/provider_wire.py` and `src/fabriek/backends/docker/provider.py`: pass stable run/workspace metadata and the same snapshot context instead of reloading the original `pipeline_path` or deriving state from a random snapshot location.
- `src/fabriek/engine/agent_error_guide.md` and `src/fabriek/engine/agent_error_guide.py`: replace export/sync/lane failure guidance with effective-mount and persistent-workspace errors.

### Modify: Docker and other backend integration

- `src/fabriek/backends/docker/backend.py`: mount the persistent run workspace directly, apply the effective mount plan on every container creation, remove export startup and per-execution sync, and emit execution/mount audit data rather than transfer diffs.
- `src/fabriek/backends/docker/containers.py` and `src/fabriek/backends/docker/runtime.py`: consume explicit workspace bind sources and recheck path containment/type/symlinks at container creation.
- `src/fabriek/backends/docker/session.py`: `prepare()` returns the run workspace; `export()` is report-only because host-visible state is already current.
- `src/fabriek/plugins/local/provider.py` and `src/fabriek/plugins/local/session.py`: retain existing plugin prepare/export behavior against the engine-supplied run workspace; do not add Docker sync semantics.
- `src/fabriek/plugin/conformance.py`: retain generic export contract checks and clarify that a backend may report an already-current workspace.

### Modify: onboarding, recipes and shipped configuration

- `src/fabriek/engine/onboarding/init.py`: add repeatable `--write-path`/`--scratch-path`, confident source detection, interactive list editing, non-interactive failure on unknown layouts, and explicit generated policies.
- `src/fabriek/engine/onboarding/recipes.py`, `src/fabriek/engine/onboarding/templates.py`, `src/fabriek/engine/onboarding/checks.py`, `src/fabriek/engine/onboarding/doctor.py` and `src/fabriek/engine/onboarding/upgrade.py`: validate, render, diagnose and migrate the new policy and lifecycle.
- `src/fabriek/engine/onboarding/recipes/python.yaml`, `dotnet-node.yaml` and `rust.yaml`: declare concrete write candidates and scratch outputs, retain caches as caches, and update prompts/environment facts.
- `fabriek/pipeline.yaml` and files beneath `fabriek/sdk_agents/`: derive the write allowlist from this repository's full legitimate edit surface, add scratch paths, remove `rerun_on_resume` from `deps`, replace the stale export/no-Git-status `brief_inputs.env_facts` entry, and adopt persistent-workspace instructions for this repository's own runs.
- `tests/smoke/run_smoke.py`, `tests/smoke/viz-provider/pipeline.yaml` and `tests/smoke/viz-model/pipeline.yaml`: update pipeline policy and run invocation; retain disposable smoke-check out behavior where it is not production worktree machinery.

### Modify: security and auxiliary consumers

- `security/codeql/host-boundary.qls`, `security/codeql/test_queries.py` and `security/README.md`: remove obsolete sync-back production-query coverage and describe the remaining host boundaries.
- `security/datadog_saist/driver.json`, `security/datadog_saist/scan-config.json`, `security/datadog_saist/datadog-python-hostboundary.md` and `security/datadog_saist/run_scan.py` as required by the scan fixture: target host Git, snapshots and mount containment instead of deleted sync-back code.
- `tools/attack_harness/scenarios.py`, `tools/attack_harness/runner.py`, `tools/attack_harness/README.md` and `.github/workflows/attack-harness.yml`: replace the sync-back escape scenario with a workspace-mount/symlink containment scenario and update expected execution surfaces.
- `tools/attack_harness/fixtures/benign/pipeline.yaml` and `tools/attack_harness/fixtures/c1/pipeline.yaml`: add valid explicit policy without weakening the C1 fixture.

### Delete

- `src/fabriek/backends/docker/step_workspace.py`: filtered export materialisation is obsolete.
- `src/fabriek/backends/docker/sync_back.py`: there is no second tree to transfer.
- `src/fabriek/engine/allowlist.py`: the separate AI-DLC `engine-allowlist.yaml` policy is replaced by resolved pipeline `write_allowlist`.
- `tests/test_step_workspace.py`: export-specific tests are replaced by host-Git and mount-policy tests after relevant content/mode/symlink cases are ported.
- `tests/test_sync_back.py`: transfer-specific tests are replaced after relevant symlink and deletion cases are ported.
- `security/codeql/SyncBackDestinationSymlink.ql`: its named production sink no longer exists.
- `security/codeql/test/src/c2_copy.py` and `security/codeql/test/src/c2_checked.py`: synthetic fixtures for the retired sync-back-specific query are removed with it.
- `tools/attack_harness/fixtures/c2/pipeline.yaml`: the old sync-back exploit fixture is replaced by the new mount-containment scenario.

### Read, context only

- `src/fabriek/backends/docker/__init__.py`: package exports and sibling import checks.
- `src/fabriek/core/execution/gitignore.py`: determine remaining non-Docker consumers before removing any ignore helper.
- `src/fabriek/core/run/legacy.py`: preserve old-history read compatibility.
- `planning-docs/036-banned-commands-and-lane-boundary.md`, `planning-docs/052-per-run-step-boundary-setup.md` and `planning-docs/073-worktree-isolated-runs.md`: historical rationale; do not rewrite.
- `planning-docs/091-pre-host-action-backend-export.md`, `planning-docs/092-workspace-policy-core-prerequisites.md` and `planning-docs/103-remove-step-setup-hooks.md`: adjacent contracts and independently landing removal work.
- `tests/conftest.py`, `tests/test_backend_session_contract.py`, `tests/test_plugin_conformance.py` and `tests/test_pre_host_action_export.py`: preserve backend-neutral behavior.
- `docs/first-run.md`, `docs/architecture.md`, `docs/permissions.md`, `docs/plugin-api.md` and `docs/cli.md`: primary public-contract rewrites.

## Design

### 1. Terminology and storage boundary

Use these terms consistently:

| Term | Meaning |
| --- | --- |
| Original checkout | Directory from which the operator starts Fabriek; may contain uncommitted work. |
| Base commit | Committed Git tree from which a new run is materialised. |
| Run workspace | Persistent mutable source tree mounted into Docker; contains no `.git` file or directory. |
| Control repository | Private non-bare full clone created with `git clone --no-checkout --no-hardlinks`; contains only `.git`, owns an independent object store and is never mounted into Docker. |
| Control snapshot | Immutable per-attempt copy of host-interpreted configuration and source documents. |
| Run ref | Control-repository branch advanced only by pipeline commit actions. |
| Published branch | Original-repository branch updated from the run ref by local fetch. |
| Attempt | One CLI invocation operating on a run; retry and resume are separate attempts on the same storage. |

Each plan entry owns:

```text
<run-state>/<entry-id>/
    workspace/
    git-control/
        .git/
    control-snapshots/
        <attempt-id>/
    checkpoint state
    run metadata
    run lock
```

Run metadata records original repository identity, entry identity, base commit, run ref, published branch, readiness, creation time and current attempt. State and snapshots live outside the workspace and cannot be staged.

### 2. New-run materialisation

1. Resolve the requested base commit in the original repository. Uncommitted original-checkout content is excluded.
2. Allocate a unique run identity, storage directory and published branch.
3. Create the control repository with `git clone --no-checkout --no-hardlinks`, so later source-repository pruning, replacement or deletion cannot remove objects needed by the run.
4. Create the run ref at the base and point control HEAD to it.
5. Populate the control index with `read-tree`.
6. Create a new empty workspace root.
7. Run `checkout-index -f -a` with explicit control `--git-dir` and workspace `--work-tree`.
8. Mark the workspace ready only after the complete operation succeeds.

Never run `checkout-index` over an existing or reused workspace. A half-materialised new run is repaired or replaced under its lock; an established workspace is never re-materialised.

The control repository must own all objects needed by the run. Reject shared alternates and hardlink-only borrowing: a source `gc`, prune, force-update or deletion must not invalidate later workspace commits. The final full-clone mode requires the real-Git independence probe in Verification before the old execution path is removed.

Do not use `git archive`. The probe-backed `checkout-index` path preserves full committed content without tar extraction, `export-ignore` omission or `export-subst` rewriting.

### 3. Host commits and publication

At a pipeline commit action:

1. Use the control git directory, run-specific index and explicit run workspace.
2. Run `git add -A` with normal gitignore handling and pathspec exclusions for every concrete and wildcard `scratch_paths` entry. Do not add the old blanket tooling exclusion; Design 4 records the deliberate policy replacement.
3. Disable repository hooks using the existing trusted empty `core.hooksPath` mechanism.
4. Return the existing no-changes result if nothing is staged.
5. Commit on the run ref.
6. Publish by non-forced local fetch from the control repository into the published branch in the original repository.
7. Record commit and publication results independently.

There is no dirty-at-start guard for the run workspace because all of its changes belong to the run. The original checkout/index are never used for run commits.

Publication never uses force and never changes the operator's checked-out branch, HEAD or index. A non-fast-forward, checked-out destination branch or other Git refusal is an error; the run commit and workspace remain recoverable.

Do not add implicit commits after steps or successful completion. Changes after the last pipeline commit remain uncommitted and visible. Earlier published commits remain published if a later step fails.

### 4. Immutable control snapshots

At every attempt start:

1. Read the active pipeline from the original checkout once to resolve the configuration graph.
2. Discover all host-interpreted sources from that resolved graph: pipeline/includes, agent definitions, loader documents, additional files, AI-DLC sources, path profiles and custom prompts.
3. Copy the complete set into a new attempt snapshot and record source identity plus content hash in a manifest.
4. Resolve all subsequent host reads from that snapshot, including per-step agent loads and brief hashing/message construction.
5. Reuse the snapshot for the whole attempt even if the workspace or original checkout changes.
6. On the next attempt, refresh only from the original checkout, never from the run workspace.

The source set comes from the resolved configuration/loader graph, not a manually duplicated path list. Missing sources fail before execution and name the path.

Docker provider reloads and metadata resolve the same snapshot context. They must not read the original pipeline or infer run state from a random snapshot directory.

Sandbox-modified copies can be committed as output when policy permits, but cannot affect current-attempt host behavior. Host built-ins that intentionally write run output use the workspace with repository containment and no-follow handling. Plan stamping writes the persistent workspace, not the operator checkout or control snapshot.

This deliberately replaces the old guarantee in `engine/actions.py:189-203` that the loop never commits tooling. Agent/tooling modifications may be published when the resolved write policy permits them, but current-attempt host readers use only the immutable control snapshot, and later attempts refresh only from the operator's original checkout. The active pipeline file itself remains read-only by the ancestor rule. Selecting a published branch as a later run's base is the explicit point at which its control files become operator-selected input. Public security/migration docs must explain this changed trust boundary and the inert-workspace/snapshot controls; no sandbox-modified control file is implicitly trusted during the current run.

### 5. Pipeline write and scratch policy

Add top-level configuration:

```yaml
write_allowlist:
  - src
  - tests
  - pyproject.toml

scratch_paths:
  - .venv-sandbox
  - .pytest_cache
  - htmlcov
```

This is an illustrative Python layout, not the dogfood repository's policy. Each generated or shipped pipeline derives its own complete legitimate edit surface; in particular, this repository's pipeline must include its actual documentation, planning, prompt, security, tooling and changelog destinations rather than copying this example.

`write_allowlist` names concrete repository files/directories eligible for sandbox writes and commits. `scratch_paths` names per-run output that survives retry/resume but is never committed or exported, even when not gitignored. Concrete scratch entries can also grant effective writability; wildcard entries are exclusion rules only.

Do not use `write_paths` for this field. Plugin API `write_paths` remains the union of declared rw mount paths. Existing caches remain separate bind mounts and are not duplicated as scratch.

Validation rules:

- Omitted or empty `write_allowlist` denies all repository-content writes.
- Omitted `scratch_paths` adds no scratch beyond caches and ignored output beneath an otherwise approved writable directory.
- Entries are normalized repository-relative paths. Reject absolute paths, `..` and escapes. `write_allowlist` rejects every glob; `scratch_paths` accepts the existing workspace-policy wildcard language.
- A concrete write path must exist after materialisation and have the expected file/directory type.
- A concrete scratch directory may be created on demand before mounting; a concrete scratch file must already exist and have that type.
- Scratch wins on overlap: a concrete scratch path is writable when mounted, while every matching concrete or wildcard scratch path is always excluded from commits and backend exports.
- Reject any concrete write or scratch entry equal to or an ancestor of the active pipeline, including `.`. Wildcards are invalid in `write_allowlist`; wildcard scratch entries never grant writability.
- A descendant of the pipeline directory is allowed only when the entry itself does not contain the active pipeline file.
- Recheck every bind source at every container creation for existence, expected type, containment and symlink components.

The workspace root is always read-only. Whole-repository rw is deliberately unavailable, and no nested read-only mask over the pipeline is required. Concrete and wildcard scratch entries retain the existing non-fatal `_warn_shadowed_artifacts` behavior: report shadowing without weakening write prevention or refusing otherwise valid configuration.

### 6. Effective step mounts and backend contracts

A step's `mounts:` declaration remains necessary but is not sufficient for writability.

- ro mounts remain ro.
- Requested rw scope is intersected by path relationship with `write_allowlist`, concrete `scratch_paths` and cache policy.
- A step may request rw on `.`, but only approved descendants become rw.
- If the requested scope covers only part of an approved path, only that portion becomes writable.
- Everything else remains ro.
- An rw request with no effective writable path is a configuration error before container start.
- Dry-run and normal logs show requested mounts, effective rw paths and paths reduced to ro.

Outside-write attempts fail as operating-system errors during execution. There is no post-execution lane inspection or all-or-nothing transfer rejection.

Retain generic `ExecutionRequest.allowlist` and `SandboxExecutionRequest.allowlist`, populated from resolved concrete pipeline `write_allowlist` for backends that consume them. Docker enforces effective mounts and no longer performs a transfer-time allowlist check.

Retain generic `prepare()`/`export()` and `wrote_workspace`, but make the write outcome explicitly tri-state across `BackendResult`, `SandboxExecutionResult` and persisted attempts: `True` means the backend observed a workspace change, `False` means it observed none, and `None` means the outcome was not observed. Existing transfer backends retain their boolean behavior. Docker `prepare()` returns the run workspace and `export()` only reports the already-current workspace. Docker returns `None` when execution had an effective rw workspace mount and `False` when the workspace was fully ro; it never converts mount capability into `True`. Audit records contain effective rw mounts and execution results, not transfer diffs.

Persist JSON null without boolean coercion. Old records retain their legacy true/false interpretation according to record format. Update `StepAttemptRecord.backend_result()` empty-result discrimination, terminal-result logging and other readers so `None` is neither treated as no result nor presented as proof that files did or did not change. Mixed old/new history tests must assert these semantics explicitly. Under plugin API version 2, existing external producers may continue returning booleans, but consumers of backend results must tolerate `None`; document this in `docs/plugin-api.md` and cover it in conformance tests.

Other backends keep their existing export behavior. Backend-neutral workspace policy maps concrete and wildcard `scratch_paths` into `exclude_paths` using the same matcher as current `sync_excludes`, while host Git independently applies equivalent exclusion pathspecs during staging. Wildcard scratch entries exclude matching content from commits/exports but never create effective rw mounts or make an otherwise empty rw request valid. Local and external plugins therefore retain `**/bin/**` and every other supported exclusion pattern rather than losing old `sync_excludes` behavior. `before_host_action` continues to invoke generic export, but Docker performs no transfer.

### 7. Run lifecycle

**First run:** create workspace, control repository, refs, branch name, checkpoint and metadata from the selected base.

**Ordinary retry after failure/interruption:** acquire the run lock, reset the pipeline checkpoint to step 1, create a fresh control snapshot from the original checkout, and execute in the existing workspace. Preserve source changes, uncommitted files, ignored output and scratch. Do not run `checkout-index`.

**Resume:** `--resume <run-id>` is issued from the original repository, resolves the reported persistent run identity, acquires its lock, refreshes the control snapshot and continues its checkpoint in the same workspace. No worktree `cd` or legacy thread-token lookup is required.

**Independent run:** `--new-run` always creates independent storage and a unique published branch without deleting, resetting or rewinding an older run. A changed `--base-ref` requires `--new-run`.

**Completed run:** never implicitly rewind it. Starting another independent attempt requires `--new-run`.

**Cancellation:** partial writes may remain and are inherited by retry/resume. Release the lock without cleaning, reverting or re-materialising.

**Status/report:** expose workspace path, original repository, base, run ref, published branch/last published commit, checkpoint, snapshot identity, and committed/uncommitted/ignored/scratch status from host Git.

Reject `rerun_on_resume` with migration guidance because scratch now survives resume.

### 8. Locking and failure behavior

A per-run lock covers run selection, materialisation, checkpoint mutation, execution, host staging/commit and publication. Concurrent attempts on one run fail before either mutates shared state. Existing JSONL file locks are not a substitute for this lifecycle lock.

Different runs have separate workspaces, control repositories, indexes and published branches and may execute concurrently.

Failure behavior:

- Materialisation failure leaves the new run not ready; later repair/replacement is permitted only for that incomplete new run.
- Invalid write policy fails before a container starts.
- Snapshot failure aborts the attempt before pipeline execution.
- Host staging/commit failure leaves the workspace intact and reports Git's error.
- Publication failure leaves the run commit in the control repository and does not force/reset the published branch.
- Cancellation releases the lock and preserves workspace state.

### 9. Init and bundled recipes

Add repeatable init options:

```text
--write-path <path>
--scratch-path <path>
```

Explicit options override inference for their respective list and use pipeline validation.

Interactive init proposes detected source/test/project/manifest paths and recipe scratch outputs, displays both lists, permits editing, and emits both explicitly. It rejects `.` and every other active-pipeline ancestor.

`init --yes` uses only confident detection. If no write paths are detected, it fails and requests at least one `--write-path`; it never silently emits deny-all or `.`.

Detection covers supported recipe families and derives the full set from repository contents rather than assuming one fixed layout:

- Python: source/test/package directories and project manifests; virtualenv, test and coverage output as scratch.
- .NET/Node: source/test projects, solution/project manifests, frontend source/package manifests; build and package-install output as scratch.
- Rust: source, tests and Cargo manifests; Cargo output as scratch.

Recipes declare concrete write candidates and concrete/pattern scratch metadata. Prompts and environment facts enumerate effective writable paths and explain the read-only root. Existing cache declarations remain caches. Fixtures containing only manifests or relying on root `.` must gain confident source/test paths or expect init failure.

### 10. Migration and compatibility

This is a breaking workspace, configuration and lifecycle change.

Before upgrading, users must:

1. Finish or publish needed old worktree-based runs.
2. Preserve uncommitted old-run content manually; the upgrade neither moves nor deletes it.
3. Add explicit `write_allowlist` and required `scratch_paths`.
4. Convert every applicable `sync_excludes` entry, including wildcard patterns such as `**/bin/**`, to `scratch_paths`; matching and export behavior must not change.
5. Move applicable `engine-allowlist.yaml` rules into `write_allowlist`.
6. Remove `rerun_on_resume` and replace worktree-root/prefix usage.
7. Start new runs; old checkpoints are not execution authority for the new model.

Removed keys/options fail with targeted migration messages. Detect `engine-allowlist.yaml` before the AI-DLC loader can ingest it as an ordinary unit YAML.

Old records, checkpoints and audit history remain readable where practical. Retain legacy projection/replay fields needed for that readability, including old `resume_prefix`, `commit_allowed`, `tooling_paths` and `is_replay` data, but do not use them to execute a new run or overwrite an old worktree.

No automatic migration commits, deletes or copies old worktree content.

### 11. Documentation

Rewrite public docs to describe only the new model:

- `docs/architecture.md`, `docs/first-run.md`, `docs/setup.md`;
- `docs/cli.md`, `docs/fanout.md`, `docs/plans.md`, `docs/errors.md`, `docs/known-issues.md`;
- `docs/pipeline.md`, `docs/permissions.md`, `docs/environment.md`, `docs/security.md`, `docs/secrets.md`;
- `docs/plugin-api.md`, `docs/api.md`;
- `docs/authoring.md`, `docs/toolchains.md`, `docs/browser-sandbox.md`;
- init output, examples, recipes, agent prompts and smoke/attack fixtures.

Explain committed-base materialisation, persistent workspaces, independent control object storage, non-forced publication, retry versus `--resume <run-id>`, cancellation, default-deny writes, concrete versus wildcard scratch behavior, scratch versus caches, unchanged shadowed-artifact warnings, control snapshots, tri-state `wrote_workspace`, plugin scratch exclusions and migration. State explicitly that eligible tooling/agent edits may now be committed as output but remain inert for current-attempt host reads, and that selecting a published branch as a future base opts into its control files. Tell operators to use the status-reported workspace path and published branch instead of looking for the removed per-run worktree.

Do not rewrite historical plans, incidents, spikes or contemporary AI-DLC records merely to erase old terminology.

## Concurrency model

### Actors

- Independent CLI attempts for the same run.
- Attempts for different runs.
- Docker processes writing a run workspace.
- Host commit/publication actions.
- External operators or processes that may advance a published branch.

### Shared mutable state

- Per-run readiness, checkpoint, workspace, control index and run ref.
- Original-repository published branches.
- Per-attempt immutable snapshots, which are not mutable after creation.

### Guards and transitions

```text
absent -> materialising -> ready -> running -> ready
                              |         |
                              |         +-> interrupted -> ready
                              |
                              +-> materialisation failed
```

The run lock must cover check-then-act sequences for readiness, retry/resume selection, workspace use, index/ref updates and publication. Independent runs share neither a workspace nor an index. Publication is a non-forced check-and-update performed by Git, not a separate read followed by forced update.

### Invariants

1. At most one active attempt holds a run lock.
2. Two attempts cannot execute or mutate one run concurrently.
3. `checkout-index` targets only a new, empty, not-yet-ready workspace.
4. Retry/resume never materialises over uncommitted work.
5. One run's commit advances only its own run ref and publishes only its own branch.
6. Publication never forces or rewinds a branch and never mutates original HEAD/index.
7. Cancellation releases the attempt lock without deleting or reverting the workspace.
8. Host configuration reads within an attempt resolve only its completed immutable snapshot.
9. Different runs cannot share mutable Git indexes or control repositories.

### Checked model

The advisory model used two runs and two attempts and checked `TypeOK`, `LockDiscipline`, `AttemptExclusion`, `MaterialisationSafety`, `PublicationSafety` and `SnapshotDiscipline`. Final TLC result: PASS, 124,381 generated states, 20,700 distinct states, depth 23, zero queued states. The terminal `StableIdle` self-loop represents completed or attempt-exhausted runs and avoids artificial terminal deadlock.

Artifacts and the companion/report are in `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/worktree-free-fsm/`; no repository `.fsm` files were created because planner mode restricts generated scratch to the opencode temporary directory. Any review or implementation change to actors, locks, transitions, readiness, publication or snapshot behavior invalidates this verdict and requires a fresh model run.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (error-code members whose only readers were the removed path, call sites passing an always-null parameter, import-time registrations the removed feature no longer reaches, tests, docs, qa fixtures, and scripts referencing it). This list is a floor, not the set.

1. `src/fabriek/backends/docker/step_workspace.py:1-183`: delete filtered export materialisation, ignored-path copying and export identity.
2. `src/fabriek/backends/docker/sync_back.py:109-239`: delete snapshot/diff/copy/delete planning and destination handling; preserve intended source-symlink cases first in host-Git tests.
3. `src/fabriek/backends/docker/backend.py:1512-1580`: remove ignored-path resolution and export startup.
4. `src/fabriek/backends/docker/backend.py:235-258,428-439`: replace export-root mount construction with effective run-workspace mounts.
5. `src/fabriek/backends/docker/backend.py:794-809`: remove per-execution `_sync_back` calls and cancellation's special "do not promote" branch.
6. `src/fabriek/backends/docker/backend.py:1043-1071`: remove transfer audit, lane rejection and sync-derived `wrote_workspace` calculation.
7. `src/fabriek/backends/docker/session.py:87-102,174-186`: replace export-root preparation and transfer reporting with direct-workspace behavior; do not remove the generic interface methods.
8. `src/fabriek/engine/cli.py:551-561,623-626`: remove automatic fanout-through-worktree orchestration.
9. Worktree naming, validation, `--worktree-root`, `--worktree-prefix`, API options and forwarding in `src/fabriek/engine/cli.py`, `src/fabriek/engine/fanout.py`, `src/fabriek/engine/repo_fanout.py`, `src/fabriek/core/fanout/model.py`, `src/fabriek/core/fanout/launcher.py` and `src/fabriek/api.py`: remove execution use and retain only targeted migration rejection.
10. `src/fabriek/engine/actions.py:42-47,189-254`, `src/fabriek/engine/graph.py:306-307,440-445` and `src/fabriek/engine/dryrun.py:148`: remove cwd-based run commits, dirty-at-start auto-commit suppression, tooling-cleanliness execution guards and checkpoint/tooling pathspec construction for new runs. Host Git and control snapshots own the replacements; retain `check_orchestrator_install`.
11. `src/fabriek/engine/allowlist.py` and the AI-DLC-only `engine-allowlist.yaml` reader path: remove the separate lane source after pipeline `write_allowlist` is resolved. Add explicit legacy-file detection before deleting the reader.
12. `sync_excludes` in `src/fabriek/core/config.py`, `src/fabriek/core/workspace_policy.py`, Docker export/sync code, onboarding, fixtures and docs: replace with `scratch_paths` and migration errors.
13. `rerun_on_resume` execution and requeue/replay behavior in graph/fanout/run code: reject for new runs; retain only legacy fields needed to read old history.
14. Sync-only audit fields, export container records, random export identities and progress payloads whose sole producer was Docker transfer: remove after checking `src/fabriek/engine/fanout_progress.py`, reporting/visualizer consumers and old-history replay. Keep old JSON readable.
15. `tests/test_step_workspace.py` and `tests/test_sync_back.py`: delete after porting still-applicable content, mode, symlink, ignore and deletion behavior.
16. Transfer/cancellation assertions in `tests/test_isolation.py`, `tests/test_isolation_integration.py`, `tests/test_isolation_pbt.py` and `tests/test_036_banned_commands_and_lane_boundary.py`: replace with direct-workspace, preventive-mount and persistent-partial-write assertions.
17. Worktree lifecycle assumptions across `tests/test_run_lifecycle.py`, `tests/test_run_pipeline_backend.py`, `tests/test_run_production_attempts.py`, `tests/test_run_status.py`, `tests/test_fanout.py`, `tests/test_repo_fanout.py`, `tests/test_core_fanout.py`, `tests/test_api.py`, `tests/test_cli.py` and `tests/test_055_cli.py`: replace with persistent run-storage and new-run/resume coverage.
18. `security/codeql/SyncBackDestinationSymlink.ql`, its two c2 fixtures and corresponding expectations in `security/codeql/test_queries.py`/`host-boundary.qls`: retire the sync-back-specific production query and update scan documentation.
19. `tools/attack_harness/fixtures/c2/pipeline.yaml` and its scenario/expectations: replace with a direct-workspace mount/symlink escape case. Do not remove the C1 MCP fixtures, which address a separate finding.
20. Datadog fixture references to deleted sync-back functions in `security/datadog_saist/`: retarget the intended host boundary and expected result rather than leaving a scan that silently scans nothing.
21. `tests/test_agent_error_guide.py` and agent error-guide AST/content scans: remove deleted sync/lane error names only after replacement errors are documented and discoverable.
22. Smoke and QA scripts/artifacts that invoke a run worktree or rely on sync-back: update to the new run CLI and policy. Do not classify an unrelated disposable test checkout as production worktree machinery.

Do not delete `BackendResult.wrote_workspace`, generic request `allowlist` fields, generic `prepare()`/`export()`, local-backend export behavior or legacy history fields merely because Docker no longer uses their old implementation.

## Assumptions

- Verified: explicit control gitdir/worktree materialisation and commits leave original HEAD/index/checkout unchanged - throwaway probe with base `cb86a13` and run commit `8835749`.
- Verified: local fetch publishes a run commit into the original repository without changing original HEAD/index/status - same probe.
- Verified: `checkout-index` includes `export-ignore` content and preserves literal `export-subst` placeholders - same probe.
- Verified: ignored scratch remains present but uncommitted with ordinary Git staging - same probe.
- Verified: current generic backend and request contracts have consumers beyond Docker - `src/fabriek/plugin/contract.py:190-223`, `src/fabriek/core/execution/boundary.py:74-86`, `src/fabriek/core/run/model.py:225-252`, `src/fabriek/engine/agents.py:256-258`, `src/fabriek/core/orchestration/ports.py`, `tests/test_plugin_conformance.py` and `tests/test_pre_host_action_export.py`.
- Verified: existing wildcard scratch matching and non-fatal shadow warnings must survive migration - `src/fabriek/core/config.py:813-816,920-935` and `tests/test_workspace_policy.py:183-192`, including `**/bin/**` matching `src/proj/bin/output.dll`.
- Verified: the current loop excludes tooling from commits and checks cleanliness only at run start/dry-run - `src/fabriek/engine/actions.py:189-203`, `src/fabriek/engine/hostboundary.py:110-138`, `src/fabriek/engine/graph.py:306-307` and `src/fabriek/engine/dryrun.py:148`; the replacement trust policy is explicit in Design 4.
- Verified: current init emits no write/scratch policy - `src/fabriek/engine/onboarding/init.py:300-338`.
- Unverified: the exact Docker version used in CI and development permits a read-only workspace root with selected descendant rw bind mounts for every supported file/directory/scratch case - resolve with real Docker tests before deleting the old execution path.
- Unverified: the final `git clone --no-checkout --no-hardlinks` control repository retains every object needed for materialisation, later commits and publication after source-repository prune, force-update or deletion - resolve with real-Git independence tests before old-path removal.
- Unverified: `checkout-index` behavior for every supported gitlink/nested-repository layout - add a real-Git fixture and either preserve the observed behavior or fail with an explicit supported-layout error before migration.
- Unverified: old-history readers can consume every new run-storage record without migration ambiguity - resolve with mixed old/new history fixtures in reporting and run-status tests.

## Tests

### New focused suites

- `tests/test_host_git.py`: real temporary repositories; final full-clone object independence after source prune, force-update and deletion; full committed-tree materialisation; executable modes, symlinks, gitlinks and supported/unsupported nested-repository layouts; export attributes; add/modify/delete/rename/mode/binary changes; ignored, concrete-scratch and wildcard-scratch exclusion, including `**/bin/**` matching `src/proj/bin/output.dll`; no implicit commits; original HEAD/index/worktree/untracked isolation; non-forced publication and conflict recovery; no checkout over reused work.
- `tests/test_run_storage.py`: real temporary directories; unique identities/branches; metadata/readiness; same-run lock exclusion; retry reset; resume continuation; completed-run behavior; new-run independence; changed-base rejection; incomplete materialisation recovery; mixed old/new discovery.
- `tests/test_control_snapshots.py`: complete resolved source graph; immutable agent/loader/AI-DLC/profile/custom-prompt reads; hash manifest; missing sources; original-versus-workspace refresh; provider snapshot identity; safe host output writes; proof that committed workspace tooling remains inert during the attempt and is refreshed only from the operator checkout on a later attempt.
- `tests/test_mount_policy.py`: omitted/empty deny; concrete path normalization; write-glob rejection; wildcard scratch parsing/matching without mount grants; root/pipeline ancestor rejection; missing/type/symlink/escape failures; ro preservation; rw intersection; concrete-scratch precedence; cache separation; no-effective-write error; dry-run rendering; non-fatal shadowed-artifact warnings.

### Existing suites to update

- Docker: `tests/test_isolation.py`, `test_isolation_integration.py`, `test_isolation_pbt.py`, `test_containers.py`, `test_docker_backend_package.py`, `test_036_banned_commands_and_lane_boundary.py`, `test_workspace_policy.py`, `test_pre_host_action_export.py` and `test_backend_session_contract.py`.
- Engine/lifecycle: `tests/test_actions.py`, `test_graph.py`, `test_stages.py`, `test_loaders.py`, `test_aidlc.py`, `test_run_lifecycle.py`, `test_run_pipeline_backend.py`, `test_run_production_attempts.py`, `test_run_status.py`, `test_core_run_model.py`, `test_core_run_legacy.py`, `test_core_view.py` and `test_results.py`.
- CLI/fanout/API: `tests/test_cli.py`, `test_055_cli.py`, `test_cli_errors.py`, `test_api.py`, `test_fanout.py`, `test_core_fanout.py`, `test_repo_fanout.py`, `test_fanout_backend_selection.py`, `test_fanout_layout.py`, `test_fanout_progress.py` and `test_outputs.py`.
- Plugin contracts: `tests/test_plugin_api_contract.py`, `test_plugin_api_contract_pbt.py`, `test_plugin_conformance.py`, `test_plugin_docs.py`, `test_bundled_local_plugin.py`, `test_host_backend.py`, `test_run_pipeline_backend.py` and `test_core_backend_contract.py`.
- Init/recipes: `tests/test_055_init.py`, `test_055_recipes.py`, `test_055_schema_lock.py`, `test_055_templates.py`, `test_055_profile_loading.py`, `test_055_doctor.py`, `test_055_upgrade.py`, `test_config.py`, `test_unit5_config.py` and `test_dry_run.py`.
- Security/auxiliary: `tests/test_attack_harness.py`, `test_attack_harness_workflow.py`, `test_codeql_host_boundary_pack.py`, `test_datadog_saist_runner.py`, `test_agent_error_guide.py`, `test_security_workflow.py`, `test_security_llm_workflow.py` and `tests/smoke/run_smoke.py`.
- Documentation/repository: `tests/test_first_loop_docs.py`, `test_docs_landing.py`, `test_plugin_docs.py`, `test_repo_ascii.py`, `test_module_contract.py`, `test_engine_import_direction.py` and `test_core_import_direction.py`.

Contract and history tests must assert all three write outcomes: existing transfer backends still produce booleans; direct Docker produces `None` with effective rw and `False` with no rw; null survives persistence; `None` counts as a present backend result and logs as unknown; old false/true records keep their legacy meaning. Plugin API version 2 conformance must prove consumers tolerate nullable results while existing boolean producers remain valid. Plugin and bundled-local tests must prove that concrete and wildcard pipeline `scratch_paths` populate backend `exclude_paths` and remain absent from export/sync as well as host commits, including `**/bin/**` matching `src/proj/bin/output.dll`. Config tests must retain non-fatal shadowed-artifact warnings for both concrete and wildcard scratch entries.

### Required real-Docker assertions

- Root and active pipeline are ro; approved descendants are rw.
- Whole-tree rw requests yield only effective approved descendants.
- Omitted/empty write allowlist denies source writes.
- Concrete scratch and caches are writable but never committed. Wildcard scratch rules exclude matching content from commits/exports without granting writes; `**/bin/**` must match nested output such as `src/proj/bin/output.dll`.
- ro mounts stay ro; an rw request with no effective path fails before execution.
- Missing, replaced and symlinked bind sources fail safely at each container creation.
- Cancellation leaves partial direct writes for the next attempt.
- Host actions see current workspace content without a Docker transfer.
- No export tree or sync-back audit record is created.

### Required lifecycle and init assertions

- Retry starts at step 1 with code/scratch intact; resume continues the checkpoint in the same workspace from the original checkout.
- Cancelled work survives; `rerun_on_resume` and removed options/keys fail with targeted migration text.
- New runs are independent; changed base requires new-run; parallel runs do not share indexes/refs; publication conflicts remain recoverable.
- Old and new history can be listed without allowing an old checkpoint to execute against an old worktree.
- Every bundled recipe and recognised init layout emits valid explicit lists; interactive lists are editable; explicit options are repeatable; unknown `--yes` layouts fail rather than choosing deny-all or `.`.

## Verification plan

1. Follow TDD for each vertical slice: write the focused failing tests, run them to establish the expected failure, implement the minimum behavior, rerun, then refactor with tests green.
2. Before removing the old Docker path, prove the real-Docker root-ro/descendant-rw matrix, final full-clone object independence after source prune/force-update/deletion, and real-Git gitlink/layout behavior listed as Unverified. If any cannot meet the stated contract, stop and renegotiate the design instead of silently weakening containment, durability or repository-layout support.
3. Run focused host-Git, run-storage, snapshot and mount-policy suites with real temporary repositories/directories and no filesystem, Git or deterministic-function mocks.
4. Run Docker integration tests against the real backend and verify inside containers with concrete write/read probes, mount inspection and post-execution host-Git status.
5. Run lifecycle, CLI, fanout, API, plugin-contract, init/recipe, security, smoke and documentation suites named in Tests.
6. Run the complete `.venv/bin/python -m pytest` suite and `python3 tools/check_no_em_dash.py` before handover.
7. Run mixed old/new history fixtures and confirm old data remains readable while old execution checkpoints are rejected for new execution. Assert legacy boolean versus new nullable `wrote_workspace` semantics, null persistence, empty-result discrimination and truthful terminal reporting.
8. Re-run the advisory TLA+/TLC check if implementation or review changes any concurrency actor, lock, transition, readiness, publication or snapshot rule. Record the new verdict and state counts.
9. Perform the mandatory sibling removal sweep and prove no source, test, docs, security fixture, script or progress consumer still calls deleted export/sync/worktree execution paths. Historical references must be explicitly classified, not blindly deleted.
10. Inspect generated pipelines for every recipe and init option combination; execute representative real-Docker smoke runs for Python, .NET/Node and Rust layouts.
11. Verify final public docs against the implementation, including explicit tooling-control trust-boundary migration and concrete/wildcard scratch semantics, with no version-pinned install commands, internal archaeology or claims that the old export/sync model still exists.

## Out of scope

- Repairing sync-back destination symlinks as a standalone fix; the entire transfer is removed.
- Changing agent, QA, verdict, network, egress, companion, cache or secrets semantics unrelated to workspace storage.
- Solving the separate MCP/agent-capability security finding; C1 fixtures remain.
- Automatically moving, deleting or committing old worktree content.
- Automatically initialising submodules or fetching companion content unless an existing explicit feature already does so.
- Adding implicit commits, forced publication or automatic branch merges.
- Redesigning generic backend `prepare()`/`export()` interfaces or removing request allowlist fields.
- Rewriting historical plans, incidents, spikes or AI-DLC records.
- Implementing plan 103's setup-hook removal; coordinate removal sweeps if the units land together.

## Sequencing

1. Land schema/value objects and effective-mount calculation with tests first, while the old backend remains present.
2. Add host Git and run storage, proving original-checkout isolation and publication before wiring execution.
3. Add control snapshots and migrate every host reader, including Docker provider reloads.
4. Wire persistent workspaces into engine/Docker and remove export/sync only after the unverified Docker and Git layout checks pass.
5. Migrate retry/resume/new-run CLI, fanout, API, status/reporting and old-history handling.
6. Update init, recipes, this repository's dogfood configuration, smoke/security fixtures and public docs.
7. Complete the sibling dead-code sweep, full test matrix, concurrency re-check if needed, and human review.

This unit is independent of plan 103. If both are in flight, the later landing rebases and repeats the overlapping backend/config/docs removal sweep rather than assuming the earlier file list is still complete.

After the user explicitly requests implementation, add the plan as a run in the local gitignored `fabriek/.fanout.yaml` and use `fabriek fanout fabriek/.fanout.yaml`; do not create a tracked fanout manifest. Do not use the modified runner to migrate or delete its own old run worktrees. Human review owns final commits and any destructive migration decision.

## Decisions (recorded ready)

1. The design is worktree-free: one persistent run workspace and one private control repository per plan entry, with no filtered export or sync-back.
2. `checkout-index`, not `git archive`, materialises the full committed base into a new empty `.git`-free workspace.
3. Original uncommitted content is excluded from new runs; original HEAD, index and checkout are never used for run commits.
4. Only pipeline commit actions create commits; publication is a non-forced local fetch to a dedicated branch.
5. Retry resets the checkpoint but reuses code and scratch; `--resume <run-id>` resolves the reported persistent run and continues its checkpoint in the same workspace from the original repository.
6. `--new-run` creates independent storage and a unique branch; a changed base requires it; completed runs are not implicitly rewound.
7. Cancellation may leave partial writes, and later attempts inherit them.
8. `write_allowlist` and `scratch_paths` are top-level pipeline fields; omitted/empty repository writes mean deny-all.
9. Root `.` and every active-pipeline ancestor are rejected in both fields, making the workspace root and active pipeline read-only without nested masks.
10. Requested rw mounts are intersected with write/scratch/cache policy before execution; no post-execution lane transfer check remains.
11. Scratch survives but is never committed; existing caches remain separate mounts, and backend-neutral `exclude_paths` preserve scratch exclusion for local/external plugin transfers.
12. Host-interpreted configuration comes from immutable per-attempt snapshots refreshed only from the original checkout.
13. Generic backend export/request contracts and old-history readability remain. Docker export is report-only. `wrote_workspace` is tri-state: observed change, observed none, or unknown; Docker reports unknown rather than treating rw capability as an observed write.
14. Init emits explicit usable policies and fails unknown non-interactive layouts rather than selecting deny-all or `.`.
15. `sync_excludes`, `engine-allowlist.yaml`, `rerun_on_resume`, worktree-root/prefix options and old execution checkpoints receive explicit migration treatment.
16. No old worktree content is automatically moved, committed or deleted.
17. Public docs, recipes, prompts, security fixtures and this repository's own pipeline are deliverables of this unit, not follow-up cleanup.
18. Each control repository uses a full independent object store with no shared alternates or hardlink dependency, so source pruning or deletion cannot invalidate a retained run.
19. `scratch_paths` preserves concrete and wildcard `sync_excludes` semantics. Concrete entries may grant rw mounts; wildcard entries only exclude matching content from commits/exports. Existing shadowed-artifact warnings remain non-fatal.
20. Plugin API version 2 consumers must tolerate nullable `wrote_workspace`; existing producers may keep returning booleans. Generic export/request interfaces remain rather than being redesigned.
21. The old never-commit-tooling guarantee is deliberately replaced: eligible tooling/agent edits may be committed as output, while immutable attempt snapshots prevent them affecting current host behavior. Later attempts refresh only from the operator checkout; choosing a published branch as a future base opts into its control files. The active pipeline remains read-only.

## Review findings (recorded ready)

### Concurrency gate

- **PASS** before reviewer dispatch, using the advisory model derived from this plan's concurrency design.
- TLC explored 124,381 generated states and 20,700 distinct states at depth 23 with zero queued states.
- Invariants: `TypeOK`, `LockDiscipline`, `AttemptExclusion`, `MaterialisationSafety`, `PublicationSafety`, `SnapshotDiscipline`.
- Mechanical planner-mode adaptation: model, configuration, companion and report were written under `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/worktree-free-fsm/` rather than repository `.fsm/`; the TLC check itself was unchanged.

### Round 1

Two independent `deepseek/deepseek-v4-pro` reviewers returned 2 Critical, 6 Important and 10 Minor unique findings. Duplicate reports are consolidated below. Every finding was applied; none was rejected.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| R1-01 | Critical | The dogfood inventory named nonexistent `fabriek/agents/`. | Replaced it with `fabriek/sdk_agents/` and retained explicit prompt/config migration ownership. |
| R1-02 | Critical | The cited Docker export-startup range excluded materialisation. | Corrected Evidence and Dead code to `backend.py:1512-1580`. |
| R1-03 | Important | `BackendResult.wrote_workspace` was incorrectly assigned to `core/results.py`. | Moved contract changes to `plugin/contract.py:204-212`, `core/execution/boundary.py:74-86`, persistence and terminal readers. |
| R1-04 | Important | Sync planning/entry-point ranges omitted executable code. | Corrected `sync_back.py` to 109-239, per-execution transfer to 794-809 and `_sync_back` to 1043-1071. |
| R1-05 | Minor | Docker mount helper ranges did not match current source. | Corrected Evidence and Dead code to 235-258 and 428-439. |
| R1-06 | Minor | CLI orchestration references were stale. | Corrected fanout/worktree routing to `cli.py:551-561,623-626`. |
| R1-07 | Minor | Export materialisation exceeded the cited step-workspace range. | Corrected the file-wide removal reference to 1-183. |
| R1-08 | Minor | The sync-back planning range omitted later lines. | Corrected planning/handling coverage to 109-239. |
| R1-09 | Important | The dogfood plan omitted removal of its existing `rerun_on_resume` key. | Added explicit removal and validation to dogfood and migration scope. |
| R1-10 | Important | Conservative boolean `wrote_workspace` would mislabel old and new history. | Replaced it with explicit true/false/unknown semantics, nullable persistence, reader changes and mixed-history tests. |
| R1-11 | Important | Non-Docker backends would lose old scratch exclusion behavior. | Mapped `scratch_paths` to backend-neutral `exclude_paths` and added plugin/local transfer tests. |
| R1-12 | Important | Shared control-clone objects could disappear after source pruning or deletion. | Required full independent `--no-hardlinks` control clones and real-Git durability probes before old-path removal. |
| R1-13 | Minor | Duplicate stale line references remained after local corrections. | Updated all affected Evidence and Dead code entries consistently. |
| R1-14 | Minor | Resume referred ambiguously to a thread token. | Standardised on `--resume <run-id>` and the status-reported persistent run identity. |
| R1-15 | Minor | Dogfood `env_facts` still described export and unavailable Git status. | Required replacement with persistent-workspace and direct-status facts. |
| R1-16 | Minor | The illustrative Python write list could be mistaken for dogfood policy. | Marked it illustrative and required derivation of this repository's complete legitimate edit surface. |
| R1-17 | Minor | The manual Git probe lacked a durable artifact reference and committed-proof requirement. | Added its temporary artifact path and mandatory conversion to real-Git tests. |
| R1-18 | Minor | Gitlink and nested-repository verification lacked explicit test ownership. | Added both layouts and unsupported-layout behavior to `test_host_git.py`. |

Round 1 changes clarify object ownership, result semantics and migration coverage without changing modeled actors, run locks, attempt transitions, readiness, publication or snapshot rules. The concurrency verdict therefore remains current.

### Round 2

Two fresh independent `deepseek/deepseek-v4-pro` reviewers returned no Critical findings, 3 Important findings and 6 Minor unique findings. Duplicate reports are consolidated below. Every finding was applied; none was rejected.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| R2-01 | Important | Concrete-only scratch paths would silently drop wildcard `sync_excludes` behavior such as `**/bin/**`. | Split concrete scratch mount grants from wildcard exclusion rules, reused the existing matcher for commits and plugin exports, and added nested-output regression tests. |
| R2-02 | Important | Removing tooling exclusions silently reversed the existing never-commit-tooling security guarantee. | Made the new trust policy explicit: eligible edits may be committed as inert run output, immutable snapshots isolate current host reads, later attempts refresh only from the operator checkout, and selecting a future base opts into its control files. Added hostboundary/actions/dryrun ownership, migration docs and tests. |
| R2-03 | Important | Nullable `wrote_workspace` needed explicit external-plugin compatibility treatment. | Required plugin API version 2 consumers to tolerate `None`, retained boolean producers, updated contract ownership/docs and added conformance coverage. |
| R2-04 | Minor | Dirty-at-start and tooling-guard references were stale. | Corrected them to `graph.py:306-307,440-445` and included the actual tooling exclusion path at `actions.py:189-203`. |
| R2-05 | Minor | Docker export reporting extended beyond the cited session range. | Corrected all references to `session.py:87-102,174-186`. |
| R2-06 | Minor | The empty-result method name omitted its owning record type. | Corrected it to `StepAttemptRecord.backend_result()` and retained null/legacy reader tests. |
| R2-07 | Minor | The plan did not say whether existing shadowed-artifact warnings survive. | Preserved non-fatal `_warn_shadowed_artifacts` behavior for concrete and wildcard scratch entries and added config/mount-policy tests. |
| R2-08 | Minor | Plugin, sandbox and backend re-export responsibilities were grouped ambiguously. | Split `plugin/contract.py`, `core/execution/boundary.py` and `core/backend/contract.py` ownership so only the first two define result behavior and the backend module only re-exports it. |
| R2-09 | Minor | Several rejected alternatives were visible only in design prose. | Surfaced checkout-index versus archive, preventive mounts versus transfer checks, full versus shared clones, preserved generic plugin contracts and the explicit tooling-policy replacement in Decisions 2, 10, 18, 20 and 21. |

Round 2 changes refine policy validation, result compatibility, trust documentation and exact ownership. They do not change modeled actors, locks, run states, materialisation, publication, cancellation or snapshot transitions. The concurrency verdict therefore remains current.

### Round 3

Two fresh independent `deepseek/deepseek-v4-pro` reviewers returned no Critical findings, 2 Important findings and 4 Minor unique findings. One reviewer found no Critical or Important findings; the other found the two Important issues below. This was the third permitted round, so the stop rule applies: the findings are recorded without further design patches, and the plan is not handed over as review-passed.

| ID | Severity | Finding | Disposition at stop rule |
| --- | --- | --- | --- |
| R3-01 | Important | Run storage is keyed only as `<run-state>/<entry-id>/`, while `--new-run` must create independent storage for the same entry. The run-id path component and its relationship to `default_state_dir()` are undefined. | Unresolved. Reconcile one persistent run per entry with multiple independent runs, status discovery and non-rewinding before implementation planning resumes. |
| R3-02 | Important | The host-boundary rewrite does not assign ownership or a target tree for `scan_env_files`, currently called with `Path.cwd()` at `graph.py:303-304` and `dryrun.py:146-147`. Removing the automatic worktree `cd` otherwise changes the existing `.env*` refusal behavior silently. | Unresolved. Decide and test whether the operator checkout, run workspace or both are scanned, including dry-run behavior and operator-only `.env` files. |
| R3-03 | Minor | The run-workspace definition says it contains no `.git` file or directory without qualifying possible gitlink/submodule entries. | Unresolved at the round limit; align terminology with the existing gitlink verification requirement. |
| R3-04 | Minor | `_warn_shadowed_artifacts` is preserved, but the concrete exclude/cache redundancy validator `_excludes_avoid_caches` at `config.py:900-918` has no explicit `scratch_paths` port owner. | Unresolved at the round limit; assign validator and regression-test ownership. |
| R3-05 | Minor | `security/codeql/host-boundary.qls` is described as containing sync-back-specific expectations, but it only selects the query directory and excludes the test placeholder. | Unresolved at the round limit; narrow the edit/removal attribution to the actual query and `test_queries.py` expectations. |
| R3-06 | Minor | Probe and TLA+ artifact paths are machine-local temporary paths rather than durable repository artifacts. | Accepted with the existing mitigation: Verification already requires committed real-Git tests, and the concurrency section records that no repository `.fsm` artifacts were created. |

No concurrency design changed after the Round 3 reports; only this review record was added. The existing TLA+ PASS remains current, but it does not resolve the two unspecified storage and secret-scan contracts above. Per the review-loop stop rule, no further patching or fourth review round is permitted without user scope/design direction.
