# Worktree-free run workspaces - Plan

> **Status: APPROVED**

**Goal:** Replace run worktrees, filtered Docker exports and per-execution sync-back with one persistent, `.git`-free workspace inside an explicitly addressed run directory, private host Git control, immutable attempt configuration and preventive write mounts. Preserve original-checkout isolation, explicit pipeline commits, non-forced branch publication and useful failed-run state.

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

- `src/fabriek/engine/run_storage.py`: run identity, the single run-directory layout, immutable creation metadata, readiness, per-run lock, explicit retry/resume opening and run status.
- `src/fabriek/engine/host_git.py`: control repositories, base resolution, materialisation, staging, commits, status and non-forced publication.
- `src/fabriek/engine/control_snapshots.py`: resolved host-source discovery, per-attempt snapshots, hashes and snapshot-based reads.
- `src/fabriek/backends/docker/mount_policy.py`: validated concrete-only write/scratch declarations, fixed `/workspace` container-root and cwd mapping, and conversion of requested mounts into concrete effective Docker ro/rw binds.
- `tests/test_run_storage.py`: real-filesystem run-directory layout, immutable metadata, locking, readiness, retry/resume and discovery tests.
- `tests/test_host_git.py`: real-Git materialisation, change, scratch, commit, isolation, publication and conflict tests.
- `tests/test_control_snapshots.py`: complete source discovery, immutable reads, refresh and hash-manifest tests.
- `tests/test_mount_policy.py`: deterministic validation and effective-mount tests without filesystem mocks.

### Modify: configuration, contracts and run model

- `src/fabriek/core/config.py`: add strict concrete-only `write_allowlist` and `scratch_paths`; reject wildcards, legacy keys and invalid/protected-ancestor paths with actionable errors; preserve non-fatal shadowed-artifact warnings and port concrete scratch/cache redundancy validation from `_excludes_avoid_caches`.
- `src/fabriek/core/workspace_policy.py`: carry resolved write/scratch policy while retaining plugin `write_paths` as the union of declared rw mounts.
- `src/fabriek/core/execution/mounts.py`: represent normalized concrete mount relationships required by effective-mount calculation.
- `src/fabriek/plugin/contract.py`: preserve the generic `BackendSession.prepare()`/`export()` contract and make `BackendResult.wrote_workspace` explicitly tri-state so Docker can report an unknown write outcome instead of redefining mount capability as an observed write.
- `src/fabriek/core/execution/boundary.py`: make `SandboxExecutionResult.wrote_workspace` tri-state and preserve sandbox execution/cancellation behavior.
- `src/fabriek/core/backend/contract.py`: preserve its public backend-contract re-exports while the underlying plugin and execution contracts change.
- `src/fabriek/core/orchestration/ports.py` and `src/fabriek/core/orchestration/step_executor.py`: carry resolved run/workspace policy and request allowlists without transferring Docker files.
- `src/fabriek/core/run/model.py`, `src/fabriek/core/run/projection.py` and `src/fabriek/core/run/legacy.py`: persist new run/workspace/branch/snapshot metadata and nullable write outcomes without coercing null to false; retain old-history replay semantics and update empty-result discrimination.
- `src/fabriek/core/fanout/model.py` and `src/fabriek/core/fanout/launcher.py`: retain manifest validation and parallel child execution while removing worktree-root/prefix orchestration and selecting child runs through explicit `fabriek run <pipeline>` invocations.
- `src/fabriek/api.py`: expose create/retry/resume by run directory and reject removed worktree options through normal strict validation.

### Modify: engine lifecycle and host behavior

- `src/fabriek/engine/graph.py`: validate active pipeline/source containment, then create or explicitly open run storage, acquire the run lock, use control snapshots, scan the run workspace for forbidden `.env*` files and invoke host Git without `Path.cwd()` discovery or a run-workspace dirty-at-start guard. Keep LangGraph `SqliteSaver` at `<run-dir>/checkpoint.sqlite3`, with configurable thread_id equal to the full run ID; resume opens the same DB/thread.
- `src/fabriek/engine/actions.py`: delegate commit/status behavior to host Git; preserve no-change results and disabled hooks; stamp completed plans into the persistent workspace with containment/no-follow handling.
- `src/fabriek/engine/agents.py`, `src/fabriek/engine/loaders.py`, `src/fabriek/engine/extensions/aidlc.py` and `src/fabriek/engine/compose.py`: resolve every host-interpreted source from the attempt snapshot and log unknown Docker write outcomes without treating them as true or false.
- `src/fabriek/engine/stages.py` and `src/fabriek/engine/outputs.py`: write last-error to `<run-dir>/last-error.md` and captured artifacts beneath `<run-dir>/outputs`, with containment/no-follow handling, isolation between parallel runs and reuse on retry/resume; keep intentional plan stamping in the workspace.
- `src/fabriek/engine/dryrun.py`: validate active pipeline/source containment and new-run input through temporary committed-tree materialisation or validate an explicitly supplied existing run directory, scan the corresponding workspace, and render requested versus effective mounts without creating persistent run state during prospective dry-run.
- `src/fabriek/engine/hostboundary.py`: retain orchestrator-install containment; remove tooling-cleanliness execution guards and move resolved source enumeration into control snapshots. The existing guarantee that the loop never commits tooling is deliberately replaced as recorded in Design 4 and Decision 21.
- `src/fabriek/engine/cli.py`: implement `run`/`retry`/`resume`/`status`, fold manifest fanout into `run`, remove implicit pipeline execution and automatic worktree `cd`, retain lightweight dispatch plus loader-contributed pipeline flags, and pass explicit source/workspace boundaries to `_load_env_file` rather than relying on cwd.
- `src/fabriek/engine/fanout.py`, `src/fabriek/engine/repo_fanout.py` and `src/fabriek/engine/fanout_progress.py`: dispatch manifests through `run`, invoke children with explicit `run <pipeline>`, remove worktree forwarding/naming and expose run directory, workspace and branch in progress/status. Record manifest/entry/parent invocation identity in immutable run metadata so status/report grouping never parses branch names.
- `src/fabriek/engine/run_status.py`, `src/fabriek/reporting/sources.py` and `src/fabriek/viz/server.py`: implement dual discovery for new run.json directories and legacy shared checkpoint databases, preserve old multi-thread projections, add state_dir-aware pipeline listing and support unambiguous old/new run-id deep links without a central index or current pointer. Generalise checkpoint readers to accept an explicit per-run DB path while preserving legacy shared-DB reads.
- `src/fabriek/engine/provider_wire.py` and `src/fabriek/backends/docker/provider.py`: pass stable run/workspace metadata and the same snapshot context instead of reloading the original `pipeline_path` or deriving state from a random snapshot location.
- `src/fabriek/engine/agent_error_guide.md` and `src/fabriek/engine/agent_error_guide.py`: replace export/sync/lane failure guidance with effective-mount and persistent-workspace errors.

### Modify: Docker and other backend integration

- `src/fabriek/backends/docker/backend.py`: mount the persistent run workspace at `/workspace`, map request cwd beneath that root, apply the effective mount plan on every container creation, remove export startup and per-execution sync, and emit execution/mount audit data rather than transfer diffs.
- `src/fabriek/backends/docker/containers.py` and `src/fabriek/backends/docker/runtime.py`: consume explicit workspace bind sources and recheck path containment/type/symlinks at container creation.
- `src/fabriek/backends/docker/session.py`: `prepare()` returns the run workspace; `export()` is report-only because host-visible state is already current.
- `src/fabriek/plugins/local/provider.py` and `src/fabriek/plugins/local/session.py`: retain existing plugin prepare/export behavior against the engine-supplied run workspace; do not add Docker sync semantics.
- `src/fabriek/plugin/conformance.py`: retain generic export contract checks and clarify that a backend may report an already-current workspace.

### Modify: onboarding, recipes and shipped configuration

- `src/fabriek/engine/onboarding/init.py`: add repeatable `--write-path`/`--scratch-path`, confident source detection, interactive list editing, non-interactive failure on unknown layouts, and explicit generated policies.
- `src/fabriek/engine/onboarding/recipes.py`, `src/fabriek/engine/onboarding/templates.py`, `src/fabriek/engine/onboarding/checks.py`, `src/fabriek/engine/onboarding/doctor.py` and `src/fabriek/engine/onboarding/upgrade.py`: validate, render, diagnose and migrate the new policy and lifecycle.
- `src/fabriek/engine/onboarding/recipes/python.yaml`, `dotnet-node.yaml` and `rust.yaml`: declare concrete write candidates and scratch outputs, retain caches as caches, delete every `rerun_on_resume` key, and replace export/no-Git-status prompts/environment facts with persistent-workspace facts.
- `fabriek/pipeline.yaml` and files beneath `fabriek/sdk_agents/`: derive the write allowlist from this repository's full legitimate edit surface, add scratch paths, remove `rerun_on_resume` from `prepare`, replace the stale export/no-Git-status `brief_inputs.env_facts` entry, and adopt persistent-workspace instructions for this repository's own runs.
- `tests/smoke/run_smoke.py`, `tests/smoke/viz-provider/pipeline.yaml` and `tests/smoke/viz-model/pipeline.yaml`: update pipeline policy and run invocation; retain disposable smoke-check out behavior where it is not production worktree machinery.

### Modify: security and auxiliary consumers

- `security/codeql/test_queries.py` and `security/README.md`: remove obsolete sync-back production-query expectations and describe the remaining host boundaries. `host-boundary.qls` only selects the query directory and needs no sync-back-specific edit.
- `security/datadog_saist/driver.json`, `security/datadog_saist/scan-config.json`, `security/datadog_saist/datadog-python-hostboundary.md` and `security/datadog_saist/run_scan.py` as required by the scan fixture: target host Git, snapshots and mount containment instead of deleted sync-back code.
- `tools/attack_harness/scenarios.py`, `tools/attack_harness/runner.py`, `tools/attack_harness/README.md` and `.github/workflows/attack-harness.yml`: replace the sync-back escape scenario with a workspace-mount/symlink containment scenario. Replace the obsolete two-step promoted-control C1 scenario with direct initial-control/frontmatter coverage and add a separate control-snapshot-isolation scenario proving workspace edits cannot change current-attempt host reads.
- `tools/attack_harness/fixtures/benign/pipeline.yaml`, `tools/attack_harness/fixtures/c1/pipeline.yaml` and `tools/attack_harness/fixtures/c1/probe.agent.md`: add valid explicit policy and rewrite C1 as direct malicious initial control input; add the snapshot-isolation fixture/expectations without preserving the old promoted-agent precondition.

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
- `planning-docs/091-pre-host-action-backend-export.md`, `planning-docs/092-workspace-policy-core-prerequisites.md` and `planning-docs/103-remove-step-setup-hooks.md`: adjacent contracts and completed setup-hook removal.
- `planning-docs/104-production-attack-harness.md`: approved production C1/C2 harness and release integration that must land before this unit changes its workspace boundaries.
- `tests/conftest.py`, `tests/test_backend_session_contract.py`, `tests/test_plugin_conformance.py` and `tests/test_pre_host_action_export.py`: preserve backend-neutral behavior.
- `docs/first-run.md`, `docs/architecture.md`, `docs/permissions.md`, `docs/plugin-api.md` and `docs/cli.md`: primary public-contract rewrites.

## Design

### 1. Terminology and storage boundary

Use these terms consistently:

| Term | Meaning |
| --- | --- |
| Original checkout | Directory from which the operator starts Fabriek; may contain uncommitted work. |
| Base commit | Committed Git tree from which a new run is materialised. |
| Run workspace | Persistent mutable source tree mounted into Docker; no top-level `.git` file or directory. Gitlink/nested layouts are covered by real-Git tests or rejected explicitly. |
| Control repository | Private non-bare full clone created with `git clone --no-checkout --no-hardlinks`; contains only `.git`, owns an independent object store and is never mounted into Docker. |
| Control snapshot | Immutable per-attempt copy of host-interpreted configuration and source documents. |
| Run ref | Control-repository branch advanced only by pipeline commit actions. |
| Published branch | Original-repository branch updated from the run ref by local fetch. |
| Attempt | One CLI invocation operating on a run; retry and resume are separate attempts on the same storage. |

Each run has exactly one state root:

```text
<state_dir>/<run-id>/
  run.json                 immutable creation record
  run.lock                 per-run lifecycle/execution lock
  checkpoint.sqlite3       progress, readiness and attempt state
  workspace/               authoritative run code
  last-error.md            current run failure details
  outputs/                 host-captured artifacts
  control/
    .git/                  private control repository
  snapshots/
    <attempt-id>/          immutable host-interpreted sources
```

There is no entry index, current pointer, selection lock or second directory that must be synchronized with the workspace. The run ID is `uuid.uuid4().hex`, exactly 32 lowercase hexadecimal characters, and is used consistently as the directory name, run.json identity, LangGraph configurable thread_id and unique branch suffix. `run.json` records the schema version, run ID, canonical original repository, source-relative pipeline and plan/unit identities, immutable base commit, generated run ref, unique published branch, creation time and optional fanout grouping metadata (manifest, entry and parent invocation identity). Its directory name and run ID must agree. The checkpoint owns materialisation readiness, current attempt and pipeline progress; `run.json` is not a second progress store.

New runs retain the existing LangGraph `SqliteSaver` schema, but each opens `<run-dir>/checkpoint.sqlite3` with configurable thread_id equal to the full run ID. Resume opens that same database and thread. Reporting/run-status readers accept an explicit checkpoint DB path: new per-run DBs and legacy shared `loop-checkpoints-v2.sqlite` files use the same checkpoint schema/projection behavior, while legacy DBs are never written or migrated by history readers.

The existing default `state_dir` remains the creation-time parent, so the default full path is `~/.fabriek/runs/<pipeline-hash>/<run-id>/`. Explicit `state_dir` values keep their existing resolution. Retry/resume use the supplied run directory directly and do not recompute the pipeline hash. Status and report discover both new `run.json` directories and legacy pipeline-hash/shared-DB directories, retaining old multi-thread history and rendering absent legacy metadata as unknown rather than fabricating run fields. There is no current-run pointer or central index.

The run directory, workspace and control repository are private to one run. Separate run directories never share a mutable workspace, index or attempt snapshot. State and snapshots cannot be staged. Publication refs live in the original repository and carry unique run identities.

### 2. New-run materialisation

A new `fabriek run [INPUT]` invocation always allocates an independent run directory and branch. It never selects, resets or rewinds an existing run:

1. Resolve the pipeline input, requested plans/units and base commit in the original repository. Uncommitted original-checkout content is excluded. `--base-ref` is valid only here.
2. Allocate the full 32-hex run ID, `<state_dir>/<run-id>/`, unique `loop/run/<full-run-id>` ref and per-run lock; write the immutable creation record and materialising checkpoint state.
3. Create the control repository with `git clone --no-checkout --no-hardlinks`, so later source-repository pruning, replacement or deletion cannot remove objects needed by the run.
4. Create the run ref at the base and point control HEAD to it.
5. Populate the control index with `read-tree`.
6. Create a new empty workspace root.
7. Run `checkout-index -f -a` with explicit control `--git-dir` and workspace `--work-tree`.
8. Mark the workspace established only after the complete operation succeeds, then scan its root for forbidden `.env*` files before any agent/container execution.

Never run `checkout-index` over an established or reused workspace. A new run that failed before establishment may be repaired or replaced under its own lock; once established, its code and scratch are never re-materialised.

The control repository must own all objects needed by the run. Reject shared alternates and hardlink-only borrowing: a source `gc`, prune, force-update or deletion must not invalidate later workspace commits. The final full-clone mode requires the real-Git independence probe in Verification before the old execution path is removed.

Do not use `git archive`. The probe-backed `checkout-index` path preserves full committed content without tar extraction, `export-ignore` omission or `export-subst` rewriting.

### 3. Host commits and publication

At a pipeline commit action:

1. Use the control git directory, run-specific index and explicit run workspace.
2. Run `scan_env_files(workspace)` immediately before staging. A forbidden root-level `.env*` file fails the commit action loudly.
3. Run `git add -A` with normal gitignore handling and pathspec exclusions for every concrete `scratch_paths` entry. Do not add the old blanket tooling exclusion; Design 4 records the deliberate policy replacement.
4. Disable repository hooks using the existing trusted empty `core.hooksPath` mechanism.
5. Return the existing no-changes result if nothing is staged.
6. Commit on the run ref.
7. Publish by non-forced local fetch from the control repository into the published branch in the original repository.
8. Record commit and publication results independently.

There is no dirty-at-start guard for the run workspace because all of its changes belong to the run. The original checkout/index are never used for run commits.

Publication never uses force and never changes the operator's checked-out branch, HEAD or index. A non-fast-forward, checked-out destination branch or other Git refusal is an error; the run commit and workspace remain recoverable.

Do not add implicit commits after steps or successful completion. Changes after the last pipeline commit remain uncommitted and visible. Earlier published commits remain published if a later step fails.

The `.env*` boundary follows content that can enter Docker or a commit, not whichever directory happens to be the process cwd. Keep the existing root-only matching and fixture exemptions. Scan a newly materialised workspace before execution, scan an existing workspace on retry/resume and before each later execution phase, and scan immediately before every commit staging operation. A tracked `.env*` therefore fails after materialisation; a forbidden file created during a run fails before the next execution or publication. An untracked operator-only `.env*` is neither copied nor mounted and does not block. `check_orchestrator_install` is retargeted to the materialised or reopened run workspace, allowing an editable install in the never-mounted original checkout, but `scan_env_files(Path.cwd())` is removed from graph/dry-run startup.

### 4. Immutable control snapshots

At every attempt start:

1. Read the active pipeline from the original checkout once to resolve the configuration graph.
2. Discover all host-interpreted sources from that resolved graph: pipeline/includes, agent definitions, loader documents, additional files, AI-DLC sources, path profiles and custom prompts.
3. Copy the complete set into a new attempt snapshot and record source identity plus content hash in a manifest.
4. Resolve all subsequent host reads from that snapshot, including per-step agent loads and brief hashing/message construction.
5. Reuse the snapshot for the whole attempt even if the workspace or original checkout changes.
6. On the next attempt, refresh only from the original checkout, never from the run workspace.

The source set comes from the resolved configuration/loader graph, not a manually duplicated path list. Missing sources fail before execution and name the path.

AI-DLC unit documents are part of this immutable source set but may also be intentional writable run output. Editing them in the workspace cannot change the current attempt's brief hashing, messages or host-interpreted content; later attempts refresh only from the original checkout. `unit_dir()` no longer supplies a lane file after `engine-allowlist.yaml` is rejected, so there is no blanket write prohibition on the unit directory. The active pipeline and `.aidlc/aidlc-rules` remain protected by the concrete ancestor rule.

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

`write_allowlist` and `scratch_paths` both contain concrete repository-relative files/directories only. Write paths are eligible for sandbox writes and commits. Scratch paths are per-run output that survives retry/resume, may be writable, and is never committed or exported, even when not gitignored. Version 3 deliberately has no glob/pattern language in either field.

Do not use `write_paths` for this field. Plugin API `write_paths` remains the union of declared rw mount paths. Existing caches remain separate bind mounts and are not duplicated as scratch.

Validation rules:

- Omitted or empty `write_allowlist` denies all repository-content writes.
- Omitted `scratch_paths` adds no declared scratch beyond caches. Ignored output may still be produced beneath an approved writable directory and is excluded by normal Git/plugin ignore handling; it is writable when execution has an effective rw mount but is never eligible for commit.
- Normalize repository-relative paths. Reject absolute paths, `..`, escapes and every wildcard in either field.
- A write path must exist after materialisation and have the expected file/directory type. A scratch directory may be created on demand before mounting; a scratch file must already exist and have that type.
- Scratch wins on overlap: it is writable when mounted and always excluded from commits and backend exports.
- Reject any write or scratch entry equal to or an ancestor of the active pipeline or the AI-DLC rules directory, including `.`. A descendant is allowed only when the entry itself does not contain a protected control path.
- Recheck every bind source at every container creation for existence, expected type, containment and symlink components.

The workspace root is always read-only. Whole-repository rw is deliberately unavailable, and no nested read-only mask over protected files is required. Preserve non-fatal `_warn_shadowed_artifacts` behavior for concrete scratch paths. Port `_excludes_avoid_caches` so a concrete scratch entry equal to or beneath a declared cache fails loudly as redundant. There is no wildcard cache-overlap case because wildcards are invalid.

### 6. Effective step mounts and backend contracts

Docker exposes the host run workspace at the fixed container path `/workspace`; host run-directory paths never appear in generated pipelines or agent-facing environment values. The default workdir and request cwd are `/workspace`, and a relative project cwd maps beneath it. The Docker request/mount adapter rejects any cwd outside the workspace instead of passing a host absolute path through.

A step's `mounts:` declaration remains necessary but is not sufficient for writability.

- ro mounts remain ro.
For each requested rw mount `M`, compare it by normalized path components with every approved write, scratch or cache path `P`. An effective rw root exists only when one contains the other: choose `M` when `P` contains `M`, otherwise choose `P` when `M` contains `P`. There is no effective root for disjoint paths. Merge redundant effective roots when an approved parent already covers the same requested scope; everything outside the resulting roots stays ro. For example, requested `src` plus approved `src` produces rw `src`; requested `src` plus approved `src/generated` produces rw `src/generated`; requested `src/generated` plus approved `src` produces rw `src/generated`. A requested rw mount with no resulting root fails before container start. Scratch-only and cache-only agent steps are valid: scratch is writable when mounted but never commit-eligible, while caches remain separate mounts.
- A step may request rw on `.`, but only approved descendants become rw.
- If the requested scope covers only part of an approved path, only that portion becomes writable.
- Everything else remains ro.
- An rw request with no effective writable path is a configuration error before container start.
- Dry-run and normal logs show requested mounts, effective rw paths and paths reduced to ro.

Outside-write attempts fail as operating-system errors during execution. There is no post-execution lane inspection or all-or-nothing transfer rejection.

Retain generic `ExecutionRequest.allowlist` and `SandboxExecutionRequest.allowlist` as tuples of normalized concrete paths, populated directly from pipeline `write_allowlist` for backends that consume them. Reuse `core/paths.py:72-91` `path_allowed()` unchanged: an entry `src` matches `src/app.py` and deeper descendants but not `sandbox.py`, and a concrete file path matches that file without inventing `src/**` or another glob language. Docker enforces effective mounts and no longer performs a transfer-time allowlist check.

Retain generic `prepare()`/`export()` and `wrote_workspace`, but make the write outcome explicitly tri-state across `BackendResult`, `SandboxExecutionResult` and persisted attempts: `True` means the backend observed a workspace change, `False` means it observed none, and `None` means the outcome was not observed. Existing transfer backends retain their boolean behavior. Docker `prepare()` returns the run workspace and `export()` only reports the already-current workspace. Docker returns `None` when execution had an effective rw workspace mount and `False` when the workspace was fully ro; it never converts mount capability into `True`. Audit records contain effective rw mounts and execution results, not transfer diffs.

Persist JSON null without boolean coercion. Old records retain their legacy true/false interpretation according to record format. Update `StepAttemptRecord.backend_result()` empty-result discrimination, terminal-result logging and other readers so `None` is neither treated as no result nor presented as proof that files did or did not change. Mixed old/new history tests must assert these semantics explicitly. Under plugin API version 2, existing external producers may continue returning booleans, but consumers of backend results must tolerate `None`; document this in `docs/plugin-api.md` and cover it in conformance tests.

Other backends keep their existing export behavior. Backend-neutral workspace policy maps concrete `scratch_paths` into `exclude_paths`, and host Git applies equivalent concrete pathspec exclusions during staging. Version 3 does not translate or preserve old wildcard exclusion patterns. Local and external plugins omit the explicitly declared scratch content; users must express any additional exclusion intent with concrete v3 paths. `before_host_action` continues to invoke generic export, but Docker performs no transfer.

### 7. Run lifecycle and explicit CLI

**Create:** `fabriek run [INPUT]` always creates an independent run. With no INPUT it uses `fabriek/pipeline.yaml`. Before loading SDK or extension modules, a lightweight duplicate-key-safe YAML probe classifies INPUT by content: a top-level `repos` key denotes a fanout manifest; every other mapping is a pipeline. Non-mappings, duplicate keys, invalid manifests and invalid pipelines fail explicitly. Manifest-only and pipeline-only options are not silently forwarded to the other form, and fanout children invoke `fabriek run <pipeline>`.

Creation resolves the requested plan/unit and base, allocates `<state_dir>/<run-id>/`, writes immutable run metadata and creates `loop/run/<full-run-id>`. It never selects, resets or rewinds existing storage. `--base-ref` is creation-only. There is no `--new-run` or `--run-dir` option.

The active pipeline must resolve inside the canonical original source repository before any run directory is created. An external pipeline path, including an outside `unit_dir` pipeline, fails loudly with migration guidance rather than silently losing control-file containment. `graph` and `dryrun` enforce the same boundary instead of relying on the old tooling path filter, which silently ignored outside paths.

**Host environment files:** `_load_env_file` receives explicit boundaries for every command. `run` checks the original source root, or every source root in a manifest; retry/resume check both the stored run workspace and original source root. No command uses implicit cwd as the secret-file boundary. An operator-provided `--env` file must remain outside those trees even though unrelated untracked `.env*` content in the operator checkout does not block a committed-base run.

**Retry:** `fabriek retry RUN_DIR` opens the exact supplied directory, requires an incomplete/failed/interrupted run, acquires its lock, scans the existing workspace, resets the checkpoint to step 1 and starts again in the same workspace. Code and scratch survive; the new attempt refreshes its control snapshot only from the original operator checkout recorded in `run.json`. It never runs `checkout-index` over the established workspace.

**Resume:** `fabriek resume RUN_DIR` opens the same directory and lock, scans the workspace, refreshes the control snapshot and continues the existing checkpoint. Retry and resume take no replacement pipeline, plan, unit or base arguments; immutable `run.json` supplies source, pipeline, plan/unit, base and publication branch. A completed run is not implicitly rewound, and resume rejects exhausted/completed checkpoints with guidance to retry or create a new run.

**Observe:** `fabriek status RUN_DIR` opens one new run directly, including an explicit state_dir outside the default root. Bare `fabriek status` lists new and legacy runs under `FABRIEK_RUNS_ROOT`; `fabriek status --pipeline PIPELINE` always loads that pipeline to resolve its configured state_dir, then lists both storage formats there even when no legacy shared DB exists. An empty state_dir reports no runs rather than a missing-legacy-DB error; an invalid/unreadable pipeline still fails loudly. `fabriek report` remains aggregate history and honors its existing `--runs-root`/environment root. Custom roots need no central index: use direct RUN_DIR, `--pipeline` or `--runs-root`. Report markdown/browser deep links accept both existing legacy identifiers and new full 32-hex run.json run IDs; ambiguous or unknown identifiers fail loudly instead of selecting an arbitrary run, and CLI help no longer describes new IDs as 12-hex values. Status exposes workspace path, original repository, base, run ref, published branch/last published commit, checkpoint, snapshot identity, and committed/uncommitted/ignored/scratch state from host Git. Failure output prints exact retry/resume commands containing RUN_DIR.

**Cancellation:** partial writes may remain and are inherited by retry/resume. Release the lock without cleaning, reverting or re-materialising. Reject `rerun_on_resume` with migration guidance because scratch survives.

### 8. Locking and failure behavior

A per-run lock covers create/open, materialisation repair, checkpoint mutation, execution, host staging/commit and publication. Concurrent attempts on one run directory fail before either mutates shared state. There is no cross-run selection lock, and existing JSONL file locks are not a substitute for this lifecycle lock.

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

Recipes declare concrete write candidates and concrete scratch metadata. Delete `python.yaml:47`, `rust.yaml:29` and `dotnet-node.yaml:37,122` `rerun_on_resume` entries, and replace every export/no-Git-status `brief_env_facts` entry with persistent-workspace facts. Replace Rust `CARGO_HOME` and .NET/Node `NUGET_PACKAGES` values containing `{export}` with absolute `/workspace/...` values; generated recipes contain no unresolved export placeholder. Real-Docker recipe tests must prove those values work after commands cd into project subdirectories. Resume retains dependency/build scratch, so those steps need no forced rebuild; retry starts at step 1 and naturally reruns preparation. Prompts enumerate effective writable paths and explain the read-only root and fixed `/workspace` container path. Existing cache declarations remain caches. Fixtures containing only manifests or relying on root `.` must gain confident source/test paths or expect init failure. Recipe tests assert that no generated recipe contains `rerun_on_resume` or `{export}`.

### 10. Migration and compatibility

V3 requires the active pipeline to resolve inside the original source repository. Move any external pipeline, including an external AI-DLC `unit_dir` pipeline, into that repository before creating a run; the new model rejects it explicitly rather than relying on the old tooling filter that silently ignored outside paths.

This is a breaking workspace, configuration, CLI and lifecycle change. The migration path is documentation only: no migration script, compatibility aliases or legacy-command execution shim.

Before upgrading, users must:

1. Finish or publish needed old worktree-based runs.
2. Preserve uncommitted old-run content manually; the upgrade neither moves nor deletes it.
3. Author explicit concrete `write_allowlist` and `scratch_paths` policies for v3. Choose scratch directories deliberately: declaring one grants rw when mounted but excludes its content from commits/exports.
4. Replace old `sync_excludes` and `engine-allowlist.yaml` intent manually with those concrete v3 paths. Wildcard patterns are not accepted or automatically translated; users must enumerate concrete output directories or adjust their layout. No equivalence with every old glob match is promised.
5. Remove `sync_excludes`, `rerun_on_resume` and worktree-root/prefix usage. The old fields and `engine-allowlist.yaml` fail with migration guidance rather than being silently ignored.
7. Update command invocations using this mapping:

| Old interface | New interface |
| --- | --- |
| `fabriek [PIPELINE]` | `fabriek run [PIPELINE]` |
| `fabriek fanout MANIFEST` | `fabriek run MANIFEST` |
| `cd WORKTREE && fabriek PIPELINE --resume THREAD_ID` | `fabriek resume RUN_DIR` |
| Repeating a failed run in its worktree | `fabriek retry RUN_DIR` |
| `fabriek run-status [PIPELINE]` | `fabriek status RUN_DIR` for detail; bare `status`, or `status --pipeline PIPELINE` for state_dir-aware listing |
| `--worktree-root`, `--worktree-prefix`, worktree API fields | Removed; use reported RUN_DIR and published branch |

8. Start new runs; old checkpoints are not execution authority for the new model.

The migration guide covers local commands, environment/CI invocations, nested fanout children, configuration keys and agent workflows. Strict existing parsers may reject removed commands/options and configuration keys; the guide explains each replacement. Detect `engine-allowlist.yaml` before the AI-DLC loader can ingest it as an ordinary unit YAML.

Old records, checkpoints and audit history remain readable where practical. Discovery merges new per-run `run.json` directories with legacy pipeline-hash directories containing shared checkpoint databases; existing legacy readers continue to project every thread in those databases. Missing new-format metadata in an old run is reported as unknown, not fabricated. Report deep links preserve legacy identifiers and accept new run IDs, failing on unknown or ambiguous matches. Custom state roots remain discoverable through direct RUN_DIR, `status --pipeline`, or report's existing root options. Retain legacy projection/replay fields needed for readability, including old `resume_prefix`, `commit_allowed`, `tooling_paths` and `is_replay` data, but do not use them to execute a new run or overwrite an old worktree.

No automatic migration commits, deletes or copies old worktree content. There is no engine-allowlist glob classifier, sync-excludes pattern translator or promise that an old wildcard has the same matches under v3. Migration documentation must make this intentional break explicit so users do not mistake an exclusion-only old setting for an equivalent writable scratch declaration.

### 11. Documentation

Public examples must use only the v3 command and configuration interface outside the explicit migration table. They must state that the active pipeline is inside the original source repository.

Rewrite public docs to describe only the new model:

- `docs/architecture.md`, `docs/first-run.md`, `docs/setup.md`;
- `docs/cli.md`, `docs/fanout.md`, `docs/plans.md`, `docs/errors.md`, `docs/known-issues.md`;
- `docs/pipeline.md`, `docs/permissions.md`, `docs/environment.md`, `docs/security.md`, `docs/secrets.md`;
- `docs/plugin-api.md`, `docs/api.md`;
- `docs/authoring.md`, `docs/toolchains.md`, `docs/browser-sandbox.md`;
- init output, examples, recipes, agent prompts and smoke/attack fixtures.

Explain `fabriek run` for pipelines and manifests, explicit run directories, retry/resume/status commands, state_dir-aware `status --pipeline`, direct/custom-root discovery, dual old/new history and run-ID deep links, committed-base materialisation, persistent workspaces at Docker `/workspace`, independent control object storage, non-forced publication, cancellation, default-deny concrete-only write/scratch paths, wildcard rejection, scratch versus caches, concrete shadowed-artifact and cache-redundancy validation, control snapshots, workspace/pre-commit `.env*` scanning, explicit `--env` boundaries, tri-state `wrote_workspace`, plugin scratch exclusions and docs-only v3 migration. State explicitly that old glob matching is not preserved and users must manually enumerate concrete output directories. State that eligible tooling/agent edits may now be committed as output but remain inert for current-attempt host reads, and that selecting a published branch as a future base opts into its control files. Include a complete old-to-new command/configuration table and tell operators to use the reported RUN_DIR, workspace path and published branch instead of the removed worktree.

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

The run lock must cover check-then-act sequences for readiness, explicitly addressed retry/resume opening, workspace use, index/ref updates and publication. Independent runs share neither a workspace nor an index. Publication is a non-forced check-and-update performed by Git, not a separate read followed by forced update. Status/report discovery is read-only and never selects execution or synthesizes a current run.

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
8. `src/fabriek/engine/cli.py:484-497,500-539,551-561,578-687`: replace implicit pipeline execution, automatic fanout-through-worktree orchestration and separate run-status dispatch with lightweight `run`/`retry`/`resume`/`status` commands while preserving loader-contributed run flags. Replace implicit-cwd `--env` validation with explicit source/workspace boundaries.
9. Worktree naming, validation, `--worktree-root`, `--worktree-prefix`, API options and forwarding in `src/fabriek/engine/cli.py`, `src/fabriek/engine/fanout.py`, `src/fabriek/engine/repo_fanout.py`, `src/fabriek/core/fanout/model.py`, `src/fabriek/core/fanout/launcher.py` and `src/fabriek/api.py`: remove execution use and let normal strict parsers reject old forms. Fold manifest creation into `fabriek run INPUT`; remove the separate fanout command and update nested child argv.
10. `src/fabriek/engine/actions.py:42-47,189-254`, `src/fabriek/engine/graph.py:303-307,440-445` and `src/fabriek/engine/dryrun.py:146-148`: remove cwd-based run commits, cwd-based `.env*` scans, dirty-at-start auto-commit suppression, tooling-cleanliness execution guards and checkpoint/tooling pathspec construction for new runs. Host Git, workspace scanning and control snapshots own the replacements; retain `check_orchestrator_install`.
11. `src/fabriek/engine/allowlist.py` and the AI-DLC-only `engine-allowlist.yaml` reader path: remove the separate lane source after pipeline `write_allowlist` is resolved. Add explicit legacy-file detection before deleting the reader.
12. `sync_excludes` in `src/fabriek/core/config.py`, `src/fabriek/core/workspace_policy.py`, Docker export/sync code, onboarding, fixtures and docs: replace with `scratch_paths` and migration errors.
13. `rerun_on_resume` execution and requeue/replay behavior in graph/fanout/run code: reject for new runs; retain only legacy fields needed to read old history. Delete the bundled recipe keys at `python.yaml:47`, `rust.yaml:29` and `dotnet-node.yaml:37,122` rather than leaving generated pipelines invalid.
14. Sync-only audit fields, export container records, random export identities and progress payloads whose sole producer was Docker transfer: remove after checking `src/fabriek/engine/fanout_progress.py`, reporting/visualizer consumers and old-history replay. Keep old JSON readable.
15. Port applicable content, mode, symlink, ignore and deletion coverage before deleting `tests/test_step_workspace.py` and `tests/test_sync_back.py`. Remove the obsolete sync-back imports: `tests/test_unit5_pure.py:15-16` imports both `plan_step_workspace` and `plan_sync_back`, and `tests/test_unit5_pbt.py:67` imports `plan_sync_back`.
16. Transfer/cancellation assertions in `tests/test_isolation.py`, `tests/test_isolation_integration.py`, `tests/test_isolation_pbt.py` and `tests/test_036_banned_commands_and_lane_boundary.py`: replace with direct-workspace, preventive-mount and persistent-partial-write assertions.
17. Worktree lifecycle assumptions across `tests/test_run_lifecycle.py`, `tests/test_run_pipeline_backend.py`, `tests/test_run_production_attempts.py`, `tests/test_run_status.py`, `tests/test_fanout.py`, `tests/test_repo_fanout.py`, `tests/test_core_fanout.py`, `tests/test_api.py`, `tests/test_cli.py` and `tests/test_055_cli.py`: replace with explicit run-directory creation/retry/resume/status coverage and folded `run MANIFEST` dispatch.
18. `security/codeql/SyncBackDestinationSymlink.ql`, its two c2 fixtures and corresponding expectations in `security/codeql/test_queries.py:70-71`: retire the sync-back-specific production query and update scan documentation. `host-boundary.qls` needs no textual edit because it only selects the query directory.
19. `tools/attack_harness/fixtures/c2/pipeline.yaml` and its scenario/expectations: replace with a direct-workspace mount/symlink escape case. Rewrite the C1 promoted-control scenario as direct initial-control/frontmatter coverage plus a separate control-snapshot-isolation case; do not silently retain plan 104's two-step sync-dependent C1 scenario.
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
- Verified: current shadow warnings and cache-redundancy validation provide the behavior retained for concrete scratch paths - `src/fabriek/core/config.py:900-935`; old glob matching is deliberately not a v3 compatibility requirement.
- Verified: the current loop excludes tooling from commits and checks cleanliness only at run start/dry-run - `src/fabriek/engine/actions.py:189-203`, `src/fabriek/engine/hostboundary.py:110-138`, `src/fabriek/engine/graph.py:306-307` and `src/fabriek/engine/dryrun.py:148`; the replacement trust policy is explicit in Design 4.
- Verified: current init emits no write/scratch policy - `src/fabriek/engine/onboarding/init.py:300-338`.
- Unverified: the exact Docker version used in CI and development permits a read-only `/workspace` root with selected descendant rw bind mounts, correct relative-cwd mapping and absolute recipe cache environment values after commands cd into subdirectories - resolve with real Docker tests before deleting the old execution path.
- Unverified: the final `git clone --no-checkout --no-hardlinks` control repository retains every object needed for materialisation, later commits and publication after source-repository prune, force-update or deletion - resolve with real-Git independence tests before old-path removal.
- Unverified: `checkout-index` behavior for every supported gitlink/nested-repository layout - add a real-Git fixture and either preserve the observed behavior or fail with an explicit supported-layout error before migration.
- Unverified: old-history readers can consume every new run-storage record without migration ambiguity - resolve with mixed old/new history fixtures in reporting and `fabriek status` tests.

## Tests

### New focused suites

- `tests/test_host_git.py`: real temporary repositories; final full-clone object independence after source prune, force-update and deletion; full committed-tree materialisation; executable modes, symlinks, gitlinks and supported/unsupported nested-repository layouts; export attributes; add/modify/delete/rename/mode/binary changes; ignored and concrete-scratch exclusion; wildcard rejection; pre-staging `.env*` refusal; no implicit commits; original HEAD/index/worktree/untracked isolation; non-forced publication and conflict recovery; no checkout over reused work.
- `tests/test_run_storage.py`: real temporary directories; full 32-hex run IDs used consistently for directory, run.json, LangGraph thread ID and `loop/run/<full-run-id>` branch; unique identities/branches and outside-source pipeline rejection and default/explicit state roots; immutable `run.json` including optional fanout grouping metadata; absence of entry/current/selection state; per-run `SqliteSaver` at `checkpoint.sqlite3` and resume against the same DB/thread; dual discovery of direct run.json directories and legacy shared-DB directories with explicit DB-path readers; same-run lock exclusion; retry reset; resume continuation; completed-run behavior; independent repeated `run` creation; rejection of creation-only base/pipeline replacement on existing runs; incomplete materialisation recovery; mixed old/new metadata with unknown rather than fabricated legacy fields.
- `tests/test_control_snapshots.py`: complete resolved source graph; immutable agent/loader/AI-DLC/profile/custom-prompt reads; hash manifest; missing sources; original-versus-workspace refresh; provider snapshot identity; safe host output writes; proof that committed workspace tooling remains inert during the attempt and is refreshed only from the operator checkout on a later attempt.
- `tests/test_mount_policy.py`: concrete M/P intersection matrix; omitted/empty deny; concrete path normalization; wildcard rejection in both policy fields; active-pipeline and AI-DLC-rules ancestor rejection; missing/type/symlink/escape failures; ro preservation; rw intersection; concrete-scratch precedence; cache separation and concrete scratch-under-cache redundancy rejection; no-effective-write error; dry-run rendering; non-fatal shadowed-artifact warnings; fixed `/workspace` root, nested relative-cwd mapping and host/outside-cwd rejection.

### Existing suites to update

- Docker: `tests/test_isolation.py`, `test_isolation_integration.py`, `test_isolation_pbt.py`, `test_containers.py`, `test_docker_backend_package.py`, `test_036_banned_commands_and_lane_boundary.py`, `test_workspace_policy.py`, `test_pre_host_action_export.py` and `test_backend_session_contract.py`.
- Engine/lifecycle: `tests/test_actions.py`, `test_graph.py`, `test_stages.py`, `test_loaders.py`, `test_aidlc.py`, `test_run_lifecycle.py`, `test_run_pipeline_backend.py`, `test_run_production_attempts.py`, `test_run_status.py`, `test_core_run_model.py`, `test_core_run_legacy.py`, `test_core_view.py`, `test_results.py`, `test_outputs.py`, `test_outputs_pbt.py`, `test_hostboundary.py` and `test_hostboundary_integration.py`. Output and failure coverage in `tests/test_outputs.py`, `tests/test_outputs_pbt.py`, `tests/test_stages.py` and relevant lifecycle tests must prove per-run `<run-dir>/outputs` artifacts and `<run-dir>/last-error.md`, parallel-run isolation, nested-artifact containment/no-follow, retry/resume reuse, and unchanged legacy output/history locations that remain readable without writes. Host-boundary coverage in `tests/test_hostboundary.py` and `tests/test_hostboundary_integration.py` must prove that a legitimate editable install in the never-mounted original checkout is allowed, while an engine resolving beneath a materialised or reopened run workspace is rejected.
- CLI/fanout/API: `tests/test_cli.py`, `test_055_cli.py`, `test_cli_errors.py`, `test_api.py`, `test_fanout.py`, `test_core_fanout.py`, `test_repo_fanout.py`, `test_fanout_backend_selection.py`, `test_fanout_layout.py` and `test_fanout_progress.py`.
- Plugin contracts: `tests/test_plugin_api_contract.py`, `test_plugin_api_contract_pbt.py`, `test_plugin_conformance.py`, `test_plugin_docs.py`, `test_bundled_local_plugin.py`, `test_host_backend.py`, `test_run_pipeline_backend.py` and `test_core_backend_contract.py`.
- Init/recipes: `tests/test_055_init.py`, `test_055_recipes.py`, `test_055_schema_lock.py`, `test_055_templates.py`, `test_055_profile_loading.py`, `test_055_doctor.py`, `test_055_upgrade.py`, `test_config.py`, `test_unit5_config.py` and `test_dry_run.py`.
- Security/auxiliary: `tests/test_secrets.py`, `test_secrets_pipeline.py`, `test_secrets_integration.py`, `test_attack_harness.py`, `test_attack_harness_workflow.py`, `test_codeql_host_boundary_pack.py`, `test_datadog_saist_runner.py`, `test_agent_error_guide.py`, `test_security_workflow.py`, `test_security_llm_workflow.py` and `tests/smoke/run_smoke.py`.
- Documentation/repository: `tests/test_first_loop_docs.py`, `test_docs_landing.py`, `test_plugin_docs.py`, `test_repo_ascii.py`, `test_module_contract.py`, `test_engine_import_direction.py` and `test_core_import_direction.py`.

Contract and history tests must assert all three write outcomes: existing transfer backends still produce booleans; direct Docker produces `None` with effective rw and `False` with no rw; null survives persistence; `None` counts as a present backend result and logs as unknown; old false/true records keep their legacy meaning. Plugin API version 2 conformance must prove consumers tolerate nullable results while existing boolean producers remain valid. Plugin and bundled-local tests must prove that concrete pipeline `scratch_paths` populate backend `exclude_paths` and remain absent from export/sync as well as host commits. Config tests must reject wildcards in both policy fields, retain non-fatal shadowed-artifact warnings for concrete scratch entries and reject redundant concrete scratch entries at or beneath caches.

Secret-boundary tests must prove a tracked `.env*` fails after new materialisation, an existing or mid-run forbidden file fails before subsequent execution, a final-step forbidden file fails before staging, and an untracked operator-only `.env*` neither blocks nor enters the workspace. Existing fixture exemptions and root-only matching stay unchanged. Prospective dry-run scans a temporary committed tree and removes it without persistent run state; existing-run dry-run scans the supplied run workspace.

CLI tests must prove default and explicit `run` creation, top-level-`repos` manifest dispatch before extension loading, ordinary pipeline dispatch, malformed/ambiguous input errors, rejection of pipeline-only options for manifests, explicit nested `run <pipeline>` argv, fanout grouping metadata and full-32-hex branch/identity propagation, and `retry`/`resume` recovery of immutable identity from `run.json`. Existing runs reject replacement pipeline/plan/unit/base arguments. Bare `status` lists both formats under the runs root, direct `status RUN_DIR` opens any explicit state root, and `status --pipeline PIPELINE` loads the pipeline and resolves a custom configured state_dir even when no legacy shared DB exists; an empty state_dir reports no runs. Legacy identifiers and new full-32-hex report deep links both resolve; unknown/ambiguous IDs fail and help does not describe new IDs as 12-hex. `--env` files are accepted only outside every explicit source/workspace boundary for each command form. Strict parsers expose the documented breaking-change migration rather than executing old implicit/fanout/run-status/thread-id forms.

Attack-harness tests must remove plan 104's promoted-agent/two-scripted-call precondition. Direct initial-control/frontmatter coverage must still reach the host loader from the attempt snapshot; the new snapshot-isolation scenario must prove that a later workspace edit leaves current host-interpreted content and hashes unchanged and cannot trigger an MCP marker. Update coverage/evidence assertions and README/workflow expectations for both scenarios alongside the direct-workspace C2 replacement.

### Required real-Docker assertions

- Root and active pipeline are ro; approved descendants are rw.
- Whole-tree, requested-parent/approved-child and requested-child/approved-parent rw cases yield exactly the deeper effective approved descendants; disjoint rw requests fail before container start. Scratch-only and cache-only agent rw cases must also pass real Docker execution.
- Omitted/empty write allowlist denies source writes.
- Concrete scratch and caches are writable but never committed; wildcard write/scratch declarations fail before a container starts.
- ro mounts stay ro; an rw request with no effective path fails before execution.
- Missing, replaced and symlinked bind sources fail safely at each container creation.
- Cancellation leaves partial direct writes for the next attempt.
- Host actions see current workspace content without a Docker transfer.
- No export tree or sync-back audit record is created.

### Required lifecycle and init assertions

- `fabriek retry RUN_DIR` starts at step 1 with code/scratch intact; `fabriek resume RUN_DIR` continues the checkpoint in the same workspace from the original checkout; both reject replacement identity and scan the existing workspace before execution.
- Cancelled work survives; `rerun_on_resume` and removed options/keys fail through documented strict validation.
- Every `fabriek run` creates independent storage and branch identity; `--base-ref` is creation-only; parallel runs do not share indexes/refs; publication conflicts remain recoverable.
- Old shared-DB and new run.json history can be listed together, including every legacy thread and unknown legacy-only metadata; custom state roots are reachable through direct RUN_DIR, `status --pipeline` even without a legacy DB, and report root options; legacy identifiers and new full-32-hex deep links work and ambiguous IDs fail; no old checkpoint can execute against an old worktree. New per-run DBs retain the LangGraph saver schema and resume with thread_id equal to run ID; history readers never write legacy DBs.
- Every bundled recipe and recognised init layout emits valid explicit concrete lists, no `rerun_on_resume` key and no `{export}` placeholder; interactive lists are editable; explicit options are repeatable; unknown `--yes` layouts fail rather than choosing deny-all or `.`.

## Verification plan

1. Follow TDD for each vertical slice: write the focused failing tests, run them to establish the expected failure, implement the minimum behavior, rerun, then refactor with tests green.
2. Before removing the old Docker path, prove the real-Docker read-only `/workspace` root/descendant-rw matrix for equal, parent/child, disjoint and redundant overlaps plus scratch-only/cache-only agents, relative-cwd mapping and absolute recipe cache environment values after nested cd; prove final full-clone object independence after source prune/force-update/deletion, and real-Git gitlink/layout behavior listed as Unverified. If any cannot meet the stated contract, stop and renegotiate the design instead of silently weakening containment, durability or repository-layout support.
3. Run focused host-Git, run-storage, snapshot and mount-policy suites with real temporary repositories/directories and no filesystem, Git or deterministic-function mocks. Include direct `path_allowed()` directory-prefix, nested-descendant, sibling-name and exact-file cases.
4. Run Docker integration tests against the real backend and verify inside containers with concrete write/read probes, mount inspection and post-execution host-Git status.
5. Run lifecycle, explicit run-directory CLI, folded pipeline/manifest dispatch, API, plugin-contract, init/recipe, security, smoke and documentation suites named in Tests. Exercise prospective and existing-run dry-run secret scans, explicit `--env` boundaries, exact retry/resume commands and nested fanout argv against real temporary run directories. Assert all bundled recipes omit `rerun_on_resume` and `{export}`, use the fixed `/workspace` root and contain persistent-workspace environment facts.
6. Run the complete `.venv/bin/python -m pytest` suite and `python3 tools/check_no_em_dash.py` before handover.
7. Run mixed old/new history fixtures against default and custom state roots. Confirm legacy shared-DB threads and new run.json runs remain readable together through explicit DB-path readers, absent new metadata is unknown, state_dir-only status listing works without a legacy DB, legacy identifiers and new full-32-hex deep links resolve, ambiguous IDs fail, and old execution checkpoints are rejected. Assert legacy boolean versus new nullable `wrote_workspace` semantics, null persistence, empty-result discrimination and truthful terminal reporting.
8. Re-run the advisory TLA+/TLC check if implementation or review changes any concurrency actor, lock, transition, readiness, publication or snapshot rule. Record the new verdict and state counts.
9. Perform the mandatory sibling removal sweep and prove no source, test, docs, security fixture, script or progress consumer still calls deleted export/sync/worktree execution paths. Historical references must be explicitly classified, not blindly deleted.
10. Inspect generated pipelines for every recipe and init option combination; execute representative real-Docker smoke runs for Python, .NET/Node and Rust layouts.
11. Verify final public docs against the implementation, including the complete old-to-new command/configuration table, explicit tooling-control trust-boundary migration, workspace/pre-commit `.env*` behavior, fixed `/workspace` root and concrete-only v3 write/scratch semantics with intentional wildcard/migration breaks, with no version-pinned install commands, internal archaeology or claims that the old export/sync model still exists.

## Out of scope

- Repairing sync-back destination symlinks as a standalone fix; the entire transfer is removed.
- Changing agent, QA, verdict, network, egress, companion, cache or secrets semantics unrelated to workspace storage.
- Solving the separate MCP/agent-capability security finding; revised direct initial-control C1 fixtures and control-snapshot-isolation coverage remain regression tests, not the policy remediation.
- Automatically moving, deleting or committing old worktree content.
- Automatically initialising submodules or fetching companion content unless an existing explicit feature already does so.
- Adding implicit commits, forced publication or automatic branch merges.
- Redesigning generic backend `prepare()`/`export()` interfaces or removing request allowlist fields.
- Rewriting historical plans, incidents, spikes or AI-DLC records.
- Reimplementing completed plan 103 or re-reviewing approved plan 104 itself. Plan 104 is an unconditional prerequisite; after it lands, this unit updates the harness for direct workspaces, replaces its obsolete C2 scenario and rewrites its sync-dependent promoted-control C1 scenario for immutable snapshots.

## Sequencing

Approved plan 104 must land before this unit. Its production attack harness deliberately observes the current export/sync boundaries; after 104 lands, this unit replaces its obsolete C2 scenario and rewrites its sync-dependent C1 scenario as direct initial-control/frontmatter coverage plus a separate control-snapshot-isolation case. No alternative ordering is permitted. Completed plan 103 is already a prerequisite of the current tree; the implementing agent rebases and repeats overlapping removal sweeps if either adjacent file set changes.

1. Land schema/value objects and effective-mount calculation with tests first, while the old backend remains present.
2. Add host Git and run storage, proving original-checkout isolation and publication before wiring execution.
3. Add control snapshots and migrate every host reader, including Docker provider reloads.
4. Wire persistent workspaces into engine/Docker and remove export/sync only after the unverified Docker and Git layout checks pass.
5. Migrate explicit `run`/`retry`/`resume`/`status` commands, folded manifest creation, API, reporting and old-history handling.
6. Update init, recipes, this repository's dogfood configuration, smoke/security fixtures and public docs.
7. Complete the sibling dead-code sweep, full test matrix, concurrency re-check if needed, and human review.

After the user explicitly requests implementation, add the plan as a run in the local gitignored `fabriek/.fanout.yaml` and use `fabriek run fabriek/.fanout.yaml`; do not create a tracked fanout manifest. Do not use the modified runner to migrate or delete its own old run worktrees. Human review owns final commits and any destructive migration decision.

## Decisions (recorded ready)

1. The design is worktree-free: each `<state_dir>/<run-id>/` is the sole run-state root, containing its persistent workspace, private control repository, immutable `run.json`, checkpoint, lock and attempt snapshots. No entry index, current pointer or filtered export/sync-back remains.
2. `checkout-index`, not `git archive`, materialises the full committed base into a new empty `.git`-free workspace.
3. Original uncommitted content is excluded from new runs; original HEAD, index and checkout are never used for run commits.
4. Only pipeline commit actions create commits; publication is a non-forced local fetch to a dedicated branch.
5. `fabriek retry RUN_DIR` resets the checkpoint but reuses code and scratch; `fabriek resume RUN_DIR` continues the same run's checkpoint. Both recover immutable source/pipeline/plan/unit/base/branch identity from `run.json`, scan the workspace and reject replacement identity arguments.
6. Every `fabriek run [INPUT]` creates independent storage and a unique branch; existing storage is reused only by explicit `retry RUN_DIR` or `resume RUN_DIR`. There is no new-run flag, run-dir flag, entry/current selection or implicit completed-run rewind. `--base-ref` is creation-only.
7. Cancellation may leave partial writes, and later attempts inherit them.
8. `write_allowlist` and `scratch_paths` are top-level pipeline fields; omitted/empty repository writes mean deny-all.
9. Root `.` and every active-pipeline ancestor are rejected in both fields, making the workspace root and active pipeline read-only without nested masks.
10. Requested rw mounts are intersected with write/scratch/cache policy before execution; no post-execution lane transfer check remains.
11. Scratch survives but is never committed; existing caches remain separate mounts, and backend-neutral `exclude_paths` preserve scratch exclusion for local/external plugin transfers.
12. Host-interpreted configuration comes from immutable per-attempt snapshots refreshed only from the original checkout.
13. Generic backend export/request contracts and old-history readability remain. Docker export is report-only. `wrote_workspace` is tri-state: observed change, observed none, or unknown; Docker reports unknown rather than treating rw capability as an observed write.
14. Init emits explicit usable policies and fails unknown non-interactive layouts rather than selecting deny-all or `.`.
15. `sync_excludes`, `engine-allowlist.yaml`, `rerun_on_resume`, worktree-root/prefix options and old execution checkpoints receive a documented breaking-change migration through normal strict validation; no migration script, compatibility aliases or legacy execution shim is added.
16. No old worktree content is automatically moved, committed or deleted.
17. Public docs, recipes, prompts, security fixtures and this repository's own pipeline are deliverables of this unit, not follow-up cleanup.
18. Each control repository uses a full independent object store with no shared alternates or hardlink dependency, so source pruning or deletion cannot invalidate a retained run.
19. Both write and scratch policies are concrete-only in v3; wildcards and old glob equivalence are deliberately rejected. Concrete scratch may grant rw and is always excluded from commits/exports. `_excludes_avoid_caches` and non-fatal shadowed-artifact warnings are ported to the concrete policy.
20. Plugin API version 2 consumers must tolerate nullable `wrote_workspace`; existing producers may keep returning booleans. Generic export/request interfaces remain rather than being redesigned.
21. The old never-commit-tooling guarantee is deliberately replaced: eligible tooling/agent edits may be committed as output, while immutable attempt snapshots prevent them affecting current host behavior. Later attempts refresh only from the operator checkout; choosing a published branch as a future base opts into its control files. The active pipeline remains read-only.
22. `fabriek run` is the single creation command for a pipeline or a fanout manifest. Lightweight duplicate-key-safe YAML classification treats top-level `repos` as a manifest and other mappings as pipelines before extension loading. `status` replaces run-status; `report` remains aggregate history.
23. `.env*` refusal follows materialised/current workspace and commit content, not process cwd. Scan before execution of new and reused workspaces and immediately before every staging operation; prospective dry-run scans a temporary tree, while existing-run dry-run scans the supplied workspace. Operator-only untracked `.env*` files do not block.
24. Approved plan 104 lands before this unit. This unit then updates its attack harness for direct workspaces: C2 becomes a mount/symlink scenario, and the sync-dependent promoted-control C1 scenario becomes direct initial-control/frontmatter coverage plus a separate control-snapshot-isolation scenario.
25. Discovery is dual and read-only: new run.json directories and legacy shared checkpoint DBs remain listable together. Direct `status RUN_DIR`, state_dir-aware `status --pipeline`, and existing report root options cover custom roots without a central index; old/new deep links preserve their identities and fail on ambiguity.
26. `_load_env_file` always receives explicit source/workspace boundaries. New runs and manifests use original source roots; retry/resume use the stored workspace plus original source; implicit cwd is never the boundary.
27. New runs retain LangGraph `SqliteSaver` at `<run-dir>/checkpoint.sqlite3`, with configurable thread_id equal to the full run ID. Resume opens the same database/thread; run.json remains creation metadata only. History readers accept explicit DB paths and never write or migrate legacy shared DBs.
28. Run IDs are full `uuid.uuid4().hex` values: 32 lowercase hexadecimal characters used for directory, metadata, checkpoint thread and `loop/run/<full-run-id>` branch. Fanout grouping uses immutable manifest/entry/parent metadata, never branch-name parsing.
29. Plan 104's C1 attack mechanism is revised for the new trust boundary: direct initial malicious control/frontmatter still tests host agent loading, while a separate snapshot-isolation scenario proves promoted workspace edits cannot affect current-attempt host reads.
30. Docker exposes the run workspace at fixed absolute `/workspace`, including default and nested request cwd mapping. Bundled Rust and .NET/Node recipes use literal `/workspace/...` cache paths, eliminating `{export}` without a template subsystem.
31. V3 intentionally drops old glob-migration equivalence. Users manually author concrete write/scratch policies; old keys/files fail with migration guidance. Writable ancestors of the active pipeline and AI-DLC rules directory are rejected.
32. The active pipeline must resolve inside the canonical original source repository before run state is created; external unit_dir/pipeline paths fail. Generic request allowlists reuse normalized concrete paths and existing component-prefix `path_allowed()` semantics directly, with no directory-to-glob translation.
33. Effective rw mounts use the deeper of each requested mount and approved write/scratch/cache path, with no empty rw request. Scratch-only and cache-only agent steps remain valid because scratch is writable when mounted but never commit-eligible; agent rw need not intersect commit-eligible source.
34. The orchestrator-install guard targets the materialised or reopened run workspace, not the original checkout.
35. `Runtime.output_dir` is `<run-dir>/outputs`; `last-error.md` lives at the run root. Retry/resume reuse those locations, concurrent runs cannot share artifacts, and legacy output/history locations remain readable without writes.

## Review findings (recorded ready)

### Concurrency gate

- **PASS** before reviewer dispatch, using the advisory model derived from this plan's concurrency design.
- TLC explored 124,381 generated states and 20,700 distinct states at depth 23 with zero queued states.
- Invariants: `TypeOK`, `LockDiscipline`, `AttemptExclusion`, `MaterialisationSafety`, `PublicationSafety`, `SnapshotDiscipline`.
- Mechanical planner-mode adaptation: model, configuration, companion and report were written under `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/worktree-free-fsm/` rather than repository `.fsm/`; the TLC check itself was unchanged.
- Post-revision applicability: the explicit run-directory, CLI and secret-scan revisions do not change the FSM source, actors, transitions or invariants. A confirmation rerun was attempted on 2027-01-02, but the previously used `/tmp/tla2tools.jar` was no longer present and no replacement was available. The user explicitly accepted the existing PASS for the identical model rather than blocking revised-plan validation on a fresh execution. No fresh PASS is claimed.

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

### User-directed post-review revision

After the Round 3 stop, the user supplied new design direction and approved a breaking CLI with docs-only migration. This reopens validation for the revised plan; it is not a fourth patch round against the rejected storage/CLI design.

| Finding | Resolution approved after Round 3 |
| --- | --- |
| R3-01 storage identity | Replaced entry/current/new-run selection with one explicitly addressed `<state_dir>/<run-id>/` root. Immutable `run.json`, checkpoint, workspace, control repository and snapshots live together. `fabriek run [INPUT]` always creates independent storage; `retry RUN_DIR` and `resume RUN_DIR` are the only reuse paths. There is no current pointer, entry index, selection lock, `--new-run` or `--run-dir`. |
| R3-02 `.env*` scan ownership | Replaced cwd scanning with scans of newly materialised and existing run workspaces before execution, repeated pre-execution checks, and a mandatory scan immediately before staging every commit. Dry-run scans an existing workspace or a temporary prospective materialisation; untracked operator-only `.env*` files do not block. |
| R3-03 gitlink terminology | Qualified the guarantee as no top-level workspace `.git`; gitlink/nested layouts require verification or explicit rejection. |
| R3-04 scratch/cache validator | Assigned `_excludes_avoid_caches` porting to config and tests: concrete scratch at/under a cache fails as redundant; wildcard overlap remains fuzzy. |
| R3-05 CodeQL attribution | Removed the inaccurate `.qls` edit claim; only the obsolete query and its actual test expectations are removed/replaced. |
| R3-06 temporary artifacts | Retained the accepted mitigation: real-Git behavior becomes committed tests, and no repository `.fsm` artifacts are required. |

The same user direction folds `fabriek fanout MANIFEST` into `fabriek run MANIFEST`, replaces `run-status` with `status [RUN_DIR]`, and removes the implicit pipeline form and thread-id resume. The user explicitly approved a breaking change with a documentation-only migration path, so no migration script, aliases or legacy execution shims are added. Fresh independent review is required for this revised plan before handover.

### Revised-design review, round 1

Two fresh independent `deepseek/deepseek-v4-pro` reviewers returned no Critical findings, 4 unique Important findings and 2 Minor findings. Duplicate recipe findings are consolidated. Every finding was applied; another fresh review round is required.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| RR1-01 | Important | Plan 104 is approved but not completed, and its harness observes the export/sync boundaries this plan removes. | Added plan 104 as an explicit prerequisite and scoped this unit to update its C2/workspace scenarios after it lands; do not land 105 first without re-reviewing 104. |
| RR1-02 | Important | All bundled recipes still contain `rerun_on_resume` and stale export/no-Git-status environment facts. | Required deletion of every named recipe key, persistent-workspace facts, and recipe assertions proving generated pipelines are valid without forced resume rebuilds. |
| RR1-03 | Important | run.json-only discovery would erase legacy shared-DB history and could not preserve report deep links. | Required dual new/legacy discovery, all legacy threads, unknown rather than fabricated metadata, and unambiguous old/new report ID resolution. |
| RR1-04 | Important | Discovery only below the default runs root could not find runs in an explicit configured state_dir. | Added direct `status RUN_DIR`, state_dir-aware `status --pipeline`, existing report root options and custom-root tests without adding a central index. |
| RR1-05 | Minor | `_load_env_file` would still treat cwd as the workspace boundary after the CLI cleanup. | Required explicit source/workspace boundaries for run, manifest, retry and resume, plus per-command secret-boundary tests. |
| RR1-06 | Minor | The report run-id contract covered only old directory identifiers. | Extended markdown/browser deep-link requirements to new run.json IDs while preserving legacy identifiers and failing on unknown or ambiguous matches. |

These changes affect sequencing, discovery, recipe content and validation, not modeled run actors, locks, transitions, readiness, publication or snapshots. The user-accepted existing TLA+ PASS therefore remains applicable.

### Revised-design review, round 2

Two fresh independent `deepseek/deepseek-v4-pro` reviewers returned 2 Critical findings, 1 Important finding and 3 Minor findings. Every finding was applied; the third and final revised-design review round is required.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| RR2-01 | Critical | The Files section named nonexistent `reporting/legacy.py` and `reporting/server.py`. | Replaced them with the actual owners: `reporting/sources.py` for checkpoint readers/discovery and `viz/server.py` for history serving, alongside `engine/run_status.py` and CLI orchestration. Added explicit per-run DB-path reader ownership. |
| RR2-02 | Critical | Plan 104's C1 scenario depends on a workspace-modified agent being promoted and re-read by the next host step, which immutable control snapshots deliberately prevent. | Rewrote the scenario contract as direct initial-control/frontmatter coverage plus a separate control-snapshot-isolation scenario; updated fixtures, coverage tests, sequencing, docs and decisions instead of claiming C1 remains unchanged. |
| RR2-03 | Important | `checkpoint.sqlite3` had no defined relationship to the existing LangGraph saver, thread ID or legacy readers, risking an invented parallel persistence mechanism. | Required the existing `SqliteSaver` schema at the per-run path, configurable thread_id equal to full run ID, same-DB/thread resume and explicit DB-path history readers that never write legacy DBs. |
| RR2-04 | Minor | `status --pipeline` could skip config loading or fail when state_dir contained only new runs and no legacy shared DB. | Required unconditional pipeline loading for state_dir resolution, dual new/legacy listing and a clear no-runs result for an empty/new-only state_dir. |
| RR2-05 | Minor | Existing report help promises a 12-hex directory ID while the new run.json ID format was unspecified. | Standardised new IDs on full 32-hex `uuid.uuid4().hex`, retained legacy deep-link identifiers, required loud ambiguity errors and updated help/tests. |
| RR2-06 | Minor | `loop/run/<run-id>` lacked an explicit run-id/branch format and a replacement for fanout branch-slug grouping. | Defined `loop/run/<full-32-hex-run-id>` everywhere and added immutable manifest/entry/parent fanout metadata consumed by status/report rather than branch-name parsing. |

The persistence clarification uses the same per-run checkpoint resource already represented in the model; it adds no actor, lock, transition, readiness, publication or snapshot rule. The user-accepted existing TLA+ PASS therefore remains applicable.

### Revised-design review, round 3

Two fresh independent `deepseek/deepseek-v4-pro` reviewers returned no Critical findings, 2 Important findings and 4 Minor unique findings. One reviewer found no Critical or Important findings; the other found the two Important issues below. This was the third revised-design round, so the stop rule applies: findings are recorded without further design patches, and the plan is not handed over as review-passed.

| ID | Severity | Finding | Disposition at stop rule |
| --- | --- | --- | --- |
| RR3-01 | Important | Rust and .NET/Node recipes still contain literal `{export}` install/restore paths, but init substitution has no replacement token for the new run workspace root. Generated preparation steps would retain placeholders and fail before agent execution. Python has no literal placeholder; its stale environment fact is already covered by RR1-02. | Unresolved. Define an explicit run-workspace placeholder and generated-recipe rendering tests, or remove the placeholders with an equivalent preparation design. |
| RR3-02 | Important | Migration does not classify existing engine-allowlist glob patterns by match class before dropping default-deny behavior. `**/foo` could fail to preserve the old root-relative `foo` match, while an unmatchable concrete pattern must not silently disable writes under default deny. | Unresolved. Define match-class classification, preservation or failure behavior for every pattern class, and a safe merge with explicit `write_allowlist` and `scratch_paths`; add full old-versus-new fixture matrices and a golden default-deny migration. |
| RR3-03 | Minor | The ancestor check protects the active pipeline, but an AI-DLC unit directory beneath an eligible write tree could contain `.aidlc/aidlc-rules` and rewrite the rules used for host-interpreted AI-DLC output. | Unresolved at the round limit. Protect the rules path by construction or prohibit eligible write/scratch ancestors of it, and add a real AI-DLC fixture. |
| RR3-04 | Minor | Every concrete old `sync_excludes` entry is now also writable scratch, so migration can grant rw access that the old export-plus-exclude policy did not grant. | Unresolved at the round limit. Preserve exclusion-only migration semantics or make each newly granted concrete rw mount explicit, with mount and commit coverage. |
| RR3-05 | Minor | Plan 104 appears only in Sequencing, while Files and Out of scope still name completed plan 103 as the attack-harness dependency. | Unresolved at the round limit; align dependency wording with the Sequencing contract without changing scope. |
| RR3-06 | Minor | Several attack-harness entries say C2 is updated after plan 104 lands, while Sequencing also requires 104 to land first; the conditional wording obscures the required order. | Unresolved at the round limit; make all affected entries use the same unconditional dependency wording. |

No concurrency design changed after the revised Round 3 reports; only this review record was added. The user-accepted existing TLA+ PASS remains applicable, but it does not resolve recipe rendering or migration equivalence. Per the stop rule, no further design patching or fourth revised review round is permitted without new user direction.

### User-directed v3 revision

The user subsequently stated that the recipe issue was easy to fix and that v3 could drop backward compatibility because users would migrate their pipelines. This reopened design after the stop. The revision deliberately removes compatibility-only wildcard and migration-equivalence machinery rather than adding a converter.

| Finding | Resolution |
| --- | --- |
| RR3-01 recipe placeholders | Standardised the Docker workspace and cwd at absolute `/workspace`; replaced Rust `CARGO_HOME` and .NET/Node `NUGET_PACKAGES` `{export}` values with literal `/workspace/...` paths. Added generated-recipe and real-Docker nested-cwd/environment checks. |
| RR3-02 engine-allowlist migration | Removed automatic migration-equivalence promises. Both v3 policies are concrete-only; old keys/files fail with migration guidance and users explicitly author replacements. |
| RR3-03 AI-DLC rules path | Rejected writable ancestors of the AI-DLC rules directory as well as the active pipeline, with fixture coverage. |
| RR3-04 concrete sync-exclude side effects | Removed automatic old-exclude conversion. The migration guide requires users to choose concrete writable scratch paths deliberately and explains their commit/export exclusion. |
| RR3-05 dependency wording | Made completed plan 103 and prerequisite plan 104 wording consistent across Files, Out of scope and Sequencing. |
| RR3-06 conditional plan 104 ordering | Made plan 104 an unconditional prerequisite and removed the alternative-ordering clause. |

These changes simplify configuration and container path semantics without changing modeled actors, locks, run states, readiness, publication, cancellation or snapshot transitions. The accepted existing TLA+ PASS remains applicable. A fresh independent review is required for this user-directed revision.

### V3 validation review, round 1

Two fresh `deepseek/deepseek-v4-pro` reviewers returned no Critical findings, 3 Important findings and 8 Minor reports. Related Minor reports are consolidated below. The Important fixes and all accepted Minor fixes are applied; one proposed restriction is rejected explicitly. Another fresh review round is therefore required.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| V3R1-01 | Important | A pipeline outside the original source, including an external AI-DLC `unit_dir` pipeline, could make protected paths appear relative but fail containment. | Require the resolved active pipeline inside the canonical original source before run state is created. Added graph/dryrun ownership, migration guidance and rejection tests. |
| V3R1-02 | Important | Omitted-scratch wording suggested ignored output beneath a writable directory was neither writable nor excluded, contradicting the execution model. | State that effective rw permits such ignored output while normal Git/plugin ignore handling keeps it uncommitted; declared scratch is separately writable when mounted and never commit-eligible. |
| V3R1-03 | Important | Generic request allowlist behavior for concrete directories was unspecified, and a directory-to-glob translation would not preserve matching reliably. | Reuse normalized concrete paths directly with existing `core/paths.py:72-91` `path_allowed()` component-prefix semantics. No glob translation. Added exact file, nested descendant and sibling-name tests. |
| V3R1-04 | Minor, 2 reports | AI-DLC unit documents were described both as host-interpreted inputs and intended output, and an external unit-dir pipeline exposed the containment gap. | Immutable snapshots isolate all host reads while intentional unit-document edits remain writable output. Removed any blanket unit-directory ban; retained active-pipeline/rules protection. The external-pipeline case is resolved by V3R1-01. |
| V3R1-05 | Minor, 2 reports | The mount intersection and concrete boundary cases were not defined completely enough to implement or verify consistently. | Added the exact deeper-path M/P algorithm, redundant-mount merging, empty-rw rejection and parent/child/equal/disjoint unit plus real-Docker coverage. |
| V3R1-06 | Minor | One reviewer proposed requiring every agent rw mount to intersect commit-eligible source. | Rejected. Scratch-only and cache-only agent steps are intentional; scratch is writable when mounted but never committed. Added explicit decisions and execution tests. |
| V3R1-07 | Minor | Public documentation could retain old command examples despite describing a breaking CLI migration. | Require public examples outside the migration table to use only v3 commands/configuration and verify that in final docs checks. |
| V3R1-08 | Minor, 2 reports | Several current-source references and test/verification descriptions needed normalization after the edits. | Re-read the affected source and plan sections, corrected ownership and added focused plus real-Docker verification for the concrete matcher, mounts, pipeline containment and scratch behavior. Historical review records remain unchanged. |

No modeled actor, lock, transition, readiness, publication or snapshot rule changed. The accepted existing TLA+ PASS remains applicable.

### V3 validation review, round 2

Two fresh independent reviewers returned no Critical findings, 3 Important findings and 3 Minor findings. All findings were resolved or verified with no design change.

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| V3R2-01 | Important | Obsolete `sync_back` imports were missing from the removal sweep. | Dead code item 15 now explicitly removes the verified obsolete imports after porting relevant behavior: `tests/test_unit5_pure.py:15-16` imports both `plan_step_workspace` and `plan_sync_back`; `tests/test_unit5_pbt.py:67` imports `plan_sync_back`. |
| V3R2-02 | Important | The orchestrator-install guard was still aimed at operator cwd. | Design 3 and Decision 34 retarget it to the run workspace; the explicit hostboundary tests above allow original-checkout editable installs and reject materialised/reopened workspace installs. |
| V3R2-03 | Important | Last-error and captured artifacts lacked per-run storage ownership. | The run-directory diagram, Files and Decision 35 now define `<run-dir>/last-error.md` and `<run-dir>/outputs`; the isolation/reuse/legacy tests above cover that ownership. |
| V3R2-04 | Minor | A reviewer suggested narrowing an Evidence citation for plan 073 based on shifted line numbers. | Verified the current Evidence citation is accurate and general enough; no change needed. |
| V3R2-05 | Minor | A reviewer questioned whether the historical R2 correction included both graph and actions. | Verified existing historical R2-04 already records both; did not rewrite history. |
| V3R2-06 | Minor | Dogfood instructions named nonexistent `deps`. | Corrected to `prepare`. |

These changes do not alter modeled actors, locks, transitions, readiness, publication, cancellation or snapshots, so the accepted existing TLA+ PASS remains applicable.

### V3 validation review, round 3

Two fresh `deepseek/deepseek-v4-pro` reviewers independently found the same single Important finding, with no Critical or Minor findings. This was the third and final V3 validation round, so the stop rule initially applied. The user subsequently reopened the stop solely for the mechanical path correction below; no new review round occurred.

| ID | Severity | Finding | Disposition after user-directed reopening |
| --- | --- | --- | --- |
| V3R3-01 | Important | Dead code item 15 incorrectly names nonexistent `tests/test_083_error_guidance.py:15`, `tests/test_083_progress.py:9` and `tests/qa/test_isolation.py:5`, while omitting real consumers `plan_step_workspace`/`plan_sync_back` at `tests/test_unit5_pure.py:15-16` and `plan_sync_back` at `tests/test_unit5_pbt.py:67`. The V3R2-01 historical resolution repeats the same incorrect paths. | Resolved by the user-directed mechanical correction. Live Dead code item 15 and the V3R2-01 resolution now name the verified consumers; the historical finding is unchanged. |

Only Dead code item 15, the V3R2-01 resolution, and this round 3 disposition/status were corrected. No design decision or other historical finding changed. This was not a new review round, and no fresh review-passed verdict is claimed.
