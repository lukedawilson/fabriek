# Workspace policy core prerequisites - Plan

> **Status: COMPLETED**

**Goal:** Add the core workspace-policy metadata that a remote backend needs, and move the shared command-runner and gitignore helpers into core so the policy and Docker use one implementation.

**Size:** Medium. Two small core modules, one policy builder, one graph metadata key, and test/import cleanup. No new service, credential path, migration, public plugin type, or runtime dependency.

**Tech stack:** Python 3.12, `fabriek.core`, `fabriek.engine`, Docker backend, pytest.

## Evidence

- Unit-15 Functional Design and Keep it DRY make H11 and H12 prerequisites:
  - `aidlc-docs/construction/unit-15/functional-design/domain-entities.md` defines `WorkspacePolicy` with `format`, `state_dir`, `exclude_paths`, `cache_paths`, `write_paths`, and `steps`.
  - `aidlc-docs/construction/unit-15/reuse-analysis.md` H11 requires core to populate `BackendOpenRequest.metadata["workspace_policy"]`; H12 requires one shared gitignore helper.
  - `aidlc-docs/inception/application-design/application-design.md:193-201` and `component-dependency.md:147-148` record the same JSON handoff.
- `src/fabriek/plugin/contract.py:144-151` defines `BackendOpenRequest` and `metadata: Mapping[str, str]`.
- `src/fabriek/engine/graph.py:331-335` currently builds that request with only `metadata={"pipeline_path": str(cfg_path)}`. There is no `workspace_policy` key anywhere in `src` or `tests`.
- `src/fabriek/core/config.py:713` defines `PipelineConfig`; `caches` and `sync_excludes` are declared at `:750-751` and normalized at `:793-806`. `StepConfig` is at `:437`; `mounts: list[MountSpec]` is at `:476`.
- `src/fabriek/core/execution/mounts.py:43` has `MountSet.rw_paths()`, the existing source of declared read-write paths.
- `src/fabriek/backends/docker/backend.py:552-584` defines `CmdResult`, `CommandRunner`, `_run_subprocess`, `SubprocessRunner`, and `_default_runner`.
- The same file defines `resolve_ignored_paths` at `:1640-1682`; its call sites are `:1169` and `:1723`.
- `src/fabriek/backends/docker/containers.py:15` imports `CommandRunner` and `_default_runner` from the Docker backend.
- `tests/test_isolation.py:25,36` imports command and gitignore helpers from the Docker backend. `tests/test_containers.py:15-16` imports `CmdResult`; `tests/test_isolation_integration.py:19-22`, `tests/test_hostboundary_integration.py:15-16`, and `tests/test_secrets_integration.py:12-14` import `SubprocessRunner`.
- The Docker backend must remain behavior-identical. This plan moves definitions and adds one metadata field; it does not change CLI, pipeline, storage, or public plugin classes.

## Files

**Create:**
- `src/fabriek/core/execution/command.py` (the shared `CmdResult`, `CommandRunner`, `_run_subprocess`, `SubprocessRunner`, and `_default_runner`).
- `src/fabriek/core/execution/gitignore.py` (the single shared `resolve_ignored_paths` implementation).
- `src/fabriek/core/workspace_policy.py` (the backend-neutral policy builder and JSON encoder).
- `tests/test_core_command.py` (real subprocess runner behavior).
- `tests/test_core_gitignore.py` (real temporary git repository and ignore resolution).
- `tests/test_workspace_policy.py` (policy shape, determinism, exclusions, per-step mounts, and JSON handoff).

**Modify:**
- `src/fabriek/core/execution/__init__.py` (re-export the command and gitignore helpers).
- `src/fabriek/backends/docker/backend.py` (remove the moved definitions; import and re-export them from core; keep the Docker behavior unchanged).
- `src/fabriek/backends/docker/containers.py` (import `CommandRunner` and `_default_runner` from core).
- `src/fabriek/engine/graph.py` (populate `BackendOpenRequest.metadata["workspace_policy"]` using the core builder).
- `tests/test_isolation.py` (import moved command/gitignore helpers from core).
- `tests/test_containers.py` (import `CmdResult` from core; `process_start` stays backend).
- `aidlc-docs/construction/unit-15/functional-design/domain-entities.md` (correct the no-declaration mount, Job root-mount, `wrote_workspace`, policy example, and `state_dir` wording so it matches strict-by-default mounts and the state-dir rule).
- `aidlc-docs/construction/unit-15/functional-design/business-rules.md` (correct BR-JOB-05: a no-declaration step mounts nothing).
- `aidlc-docs/construction/unit-15/functional-design/business-logic-model.md` (remove the instruction that the plugin runs its own `git check-ignore`; state that caches and state dir are never seeded; correct the Job root-mount and no-mount write facts).
- `aidlc-docs/inception/application-design/components.md` (remove plugin `git check-ignore`; correct C13 and C18 so Jobs mount only declared paths and never an implicit PVC root).
- `aidlc-docs/inception/application-design/component-methods.md` (allow absolute host `state_dir` and fnmatch sync-excludes in the decoder; define the empty-workspace `state_dir == workspace` decoder rule).
- `tests/test_plugin_conformance.py` (pin that `run_conformance` sends no workspace policy and that unit-15 conformance must use the default empty workspace with `state_dir == workspace`; the plugin must not create its ledger before the emptiness check).
- `aidlc-docs/inception/application-design/application-design.md` (replace the stale policy example with one the builder can emit: `write_paths` excludes read-only-only paths and `exclude_paths` includes `.git`).
- `tests/test_core_import_direction.py` (reject a bare `kubernetes` or `kubernetes.*` import in core, not only `fabriek_kubernetes`).
- `tests/test_isolation_integration.py` (import `SubprocessRunner` from core).
- `tests/test_hostboundary_integration.py` (import `SubprocessRunner` from core).
- `tests/test_secrets_integration.py` (import `SubprocessRunner` from core).
- `tests/test_run_pipeline_backend.py` (assert the policy metadata is present and decodes).
- `tests/test_plugin_docs.py` (pin the public metadata documentation).
- `docs/plugin-api.md` (document `workspace_policy` under `BackendOpenRequest.metadata`).
- `CHANGELOG.md` (record the additive metadata field; no public class or capability change).

**Delete:** none.

**Read (context only):**
- `aidlc-docs/construction/unit-15/functional-design/domain-entities.md` and `business-logic-model.md` for the policy contract and H11/H12 names.
- `aidlc-docs/construction/unit-15/reuse-analysis.md` for the reuse decisions.
- `planning-docs/091-pre-host-action-backend-export.md` for the prerequisite sequencing and plan style.
- `src/fabriek/core/paths.py` for existing path normalization and exclusion rules.
- `src/fabriek/backends/docker/sync_back.py` and `step_workspace.py` for the current filtered-copy behavior.

## Design

### 1. H12: one core command runner

Create `src/fabriek/core/execution/command.py` with the exact current behavior:

- `CmdResult(exit_code, stdout, stderr)`.
- `CommandRunner` protocol with `run(argv, *, timeout, check, input)`.
- `_run_subprocess` using `subprocess.run(capture_output=True, text=True, timeout=..., check=..., input=...)`.
- Timeout returns `CmdResult(exit_code=None, ...)`.
- `FileNotFoundError` returns `CmdResult(exit_code=127, ...)`.
- `SubprocessRunner` delegates to `_run_subprocess`.
- `_default_runner = SubprocessRunner()`.

The Docker backend imports these names and keeps module-level re-exports so existing internal imports and tests do not silently break. The definitions exist once, in core.

### 2. H12: one core gitignore resolver

Create `src/fabriek/core/execution/gitignore.py` with `resolve_ignored_paths(repo, runner=None, walk_root=None, *, strict=True)`.

Move the current algorithm unchanged:

- Walk the workspace, never descend into `.git`.
- Batch candidate paths over stdin to `git -C <repo> check-ignore --stdin -z`.
- Treat exit 0 and exit 1 as success; any other exit raises `SandboxError` with the git message.
- Return a `frozenset` of normalized forward-slash paths.
- Keep the `walk_root` distinction so a later export copy can resolve ignored paths created mid-run.
- A repository is detected by walking from the workspace up to the filesystem root for a `.git` directory or file. A workspace nested inside a repository is therefore a repository, preserving the current `git -C <repo> check-ignore` behavior for subdirectories. Do not parse git stderr and do not add a `git rev-parse` probe. With `strict=True` (the Docker default), a non-empty non-repository workspace raises `SandboxError("workspace is not a git repository: ...")`. With `strict=False` (the policy builder), a non-repository workspace, including a non-empty one, returns an empty set without invoking git. If a repository is detected and the walk produced candidates, a missing git executable or a failing `git check-ignore` raises in both modes. An empty candidate set returns before invoking git, so an empty repository workspace returns an empty set in both modes. The resolver returns raw descendant paths; collapsing belongs to H11.

`resolve_ignored_paths` imports `CommandRunner`, `_default_runner`, and `SandboxError` from core. Docker imports the function from core; no second implementation and no backend import from the new module.

### 3. H12: Docker import and re-export boundary

`src/fabriek/backends/docker/backend.py` must:

- Delete its local definitions of `CmdResult`, `CommandRunner`, `_run_subprocess`, `SubprocessRunner`, `_default_runner`, and `resolve_ignored_paths`.
- Import those names from `fabriek.core.execution.command` and `fabriek.core.execution.gitignore`.
- Keep the names importable from `fabriek.backends.docker.backend` for existing tests and internal callers.
- Keep the two `resolve_ignored_paths` call sites unchanged in behavior.

`src/fabriek/backends/docker/containers.py` imports `CommandRunner` and `_default_runner` from core. It keeps `_pid_alive_matches` and `_read_registry` from the backend because they are Docker-specific.

### 4. H11: policy shape

`src/fabriek/core/workspace_policy.py` owns one builder:

```text
build_workspace_policy(cfg, *, workspace, state_dir, runner=None) -> dict
workspace_policy_json(cfg, *, workspace, state_dir, runner=None) -> str
```

The policy has exactly these fields:

- `format`: the integer `1`.
- `state_dir`: the same resolved state directory value passed to `BackendOpenRequest.state_dir`, converted to `str`. `graph.py` resolves a relative config value against the pipeline base before this call, so the value is absolute. If the resolved state dir is a strict descendant of the workspace, its workspace-relative prefix is added to `exclude_paths`; it is never seeded. If it is outside, it is not an archive member. If it equals the workspace, the builder raises `SandboxError`: the workspace cannot be both the archive root and an exclusion, and silently seeding or emptying it is forbidden.
- `exclude_paths`: `.git`, the workspace-relative state-dir prefix only when `state_dir` is a strict descendant of the workspace, the pipeline's normalized `sync_excludes`, and, when the workspace is a git worktree, the `resolve_ignored_paths(workspace)` result de-duplicated in stable order. Ignored-directory descendants are collapsed to the directory prefix in `workspace_policy.py`, not in the resolver. `sync_excludes` may contain fnmatch patterns and is preserved after config normalization; consumers apply `path_excluded` semantics.
- `cache_paths`: the pipeline's normalized `caches`.
- `write_paths`: the union of every step's read-write mount paths, in first-declaration order, de-duplicated. The list may be empty. This is a run-level export union, not per-step authorization; per-step mounts remain in `steps`. Docker sync-back remains per-step and is not changed.
- `steps`: a mapping from step name to `{"mounts": [{"path": ..., "mode": "rw"|"ro"}]}` for every configured step.

`exclude_paths` mixes three kinds: literal component-prefix paths such as `.git`, fnmatch patterns from `sync_excludes` preserved after config normalization, and normalized gitignored paths from the workspace walk after ignored-directory descendants are collapsed. `cache_paths` and `steps` are validated repo-relative paths. Consumers must apply `path_excluded` or fnmatch semantics to all three kinds and must not treat every exclude as an exact file. The policy does not claim that gitignored entries passed `MountSpec` or the declared-path validators. `state_dir` is the resolved absolute path. It is not exempt from the archive rule: when it is a strict descendant of the workspace, it is an exclude prefix and is never seeded; when it lies outside, it is not an archive member; when it equals the workspace, the builder fails loudly. No public `fabriek.plugin` type is added or changed.

Strict-by-default: a step with no `mounts` contributes no entries and no write paths. This matches `resolve_mount_set` and the pipeline reference. The unit-15 Functional Design and Application Design text saying a no-declaration step mounts the workspace root read-write, that every Job mounts the PVC, or that the PVC root is implicitly read-write is corrected in `domain-entities.md`, `business-rules.md` BR-JOB-05, `business-logic-model.md`, `components.md`, and the stale `application-design.md` policy example. A no-declaration step mounts nothing and exports nothing; a Job mounts only the paths its step declares.

### 5. H11: deterministic JSON

`workspace_policy_json` serializes with sorted keys, compact separators, and ASCII output, so the same pipeline and workspace produce the same string. The builder calls `resolve_ignored_paths(..., strict=False)`: a non-git workspace, including a non-empty one, yields an empty gitignored set. A git worktree with missing git or a failing `git check-ignore` raises `SandboxError`; the graph open catches it and wraps it as `BackendExecutionError`, matching the existing open failure path. The policy is never silently partial.

The policy intentionally does not contain run-specific artifacts, ledger state, Kubernetes settings, or backend names. It is the same neutral contract for every backend.

### 6. H11: graph handoff

At the existing `BackendOpenRequest` construction in `src/fabriek/engine/graph.py`, keep `pipeline_path` and add:

```text
workspace_policy = workspace_policy_json(
    cfg, workspace=Path.cwd(), state_dir=state_dir)
```

Pass it as `metadata["workspace_policy"]`.

This happens once per open, before `provider.open`, for every backend. Docker ignores the key and pays one additional `git check-ignore` scan. If a git worktree fails that scan, the graph open fails with `BackendExecutionError` before Docker startup; Docker would otherwise fail later with its own `SandboxError`. Local and host backends also pay the scan and can encounter that git-worktree failure even though they ignore the policy. This is an accepted behavior change: the failure is still at open, and a non-git local/host workspace yields an empty policy. A focused graph test pins the error type and timing.

### 7. Empty and failure behavior

- A policy with no read-write mounts has `write_paths: []`; the plugin must not export anything from it.
- A policy with no declared steps is invalid at the pipeline validation layer, so the builder never sees one.
- An empty workspace still produces a policy with `.git`, `sync_excludes`, caches, and steps; the state-dir prefix is added when inside, and only the gitignored list may be empty.
- `run_conformance` remains unchanged and sends no `workspace_policy` key. The unit-15 plugin must treat an absent policy as an empty policy only when the workspace is empty, and as `BackendConfigurationError` for a non-empty workspace. Unit-15 conformance evidence must use the default empty workspace; a non-empty conformance workspace without a policy is rejected. In the empty conformance case `workspace == state_dir == root`; the decoder's empty-policy rule must not treat `state_dir` as an archive exclusion, and the plugin must not create its recovery ledger before the emptiness check. Docs and a public conformance test pin the absence.
- `exclude_paths` is bounded by collapsing ignored-directory descendants to the directory prefix. Verification 11 records serialized JSON byte size as well as path count, because the policy is stored in the plugin ledger.
- An open-time policy cannot see files created later. A file created during the run that matches `.gitignore` is not in `exclude_paths`; if it is under `write_paths`, the plugin may export it. This is an accepted limitation of the open-time contract; no second gitignore resolver is added.

### 8. Rejected alternatives

- Plugin parses `pipeline.yaml`: rejected because the plugin only depends on `fabriek.plugin` and must not know the pipeline schema.
- A second gitignore implementation in the plugin: rejected by H12 and DRY-04.
- A new public `WorkspacePolicy` class in `fabriek.plugin`: rejected for this prerequisite; the metadata is a string mapping and the plugin owns its decoder.
- Per-step policy written into multiple metadata keys: rejected; one JSON policy with a `steps` map is the unit-15 contract.
- Keeping `CommandRunner` in the Docker package and having core import it from Docker: rejected because core cannot import a backend.

## Dead code to remove

The dev agent MUST run its own sweep, not only check this list. For every moved symbol, grep `src` and `tests` for direct imports and sibling definitions.

- `src/fabriek/backends/docker/backend.py:552-584`: remove the duplicate `CmdResult`, `CommandRunner`, `_run_subprocess`, `SubprocessRunner`, and `_default_runner` definitions; replace with core imports.
- `src/fabriek/backends/docker/backend.py:1640-1682`: remove the duplicate `resolve_ignored_paths`; replace with the core import.
- `src/fabriek/backends/docker/containers.py:15`: replace the backend import of `CommandRunner` and `_default_runner` with core.
- `tests/test_isolation.py:24-40`: remove moved names from the backend import and import them from core.
- `tests/test_containers.py:15-16`: remove `CmdResult` from the backend import and import it from core; `process_start` stays in the backend import.
- `tests/test_isolation_integration.py:19-22`, `tests/test_hostboundary_integration.py:15-16`, `tests/test_secrets_integration.py:12-14`: import `SubprocessRunner` from core.
- No `workspace_policy` key exists in `src` today; the only new reference is the graph handoff and the core builder.

## Assumptions

- Verified: `BackendOpenRequest.metadata` is a string mapping and is the existing public handoff: `src/fabriek/plugin/contract.py:151`.
- Verified: `PipelineConfig.caches` and `sync_excludes` are declared at `src/fabriek/core/config.py:750-751` and normalized at `:793-806`.
- Verified: step mounts are normalized repo-relative paths with `rw` or `ro` modes: `src/fabriek/core/config.py:295-316`.
- Verified: `MountSet.rw_paths()` is the existing declared-rw source: `src/fabriek/core/execution/mounts.py:43`.
- Verified: `resolve_ignored_paths` currently lives in the Docker backend and raises `SandboxError` on git failure: `src/fabriek/backends/docker/backend.py:1640-1682`.
- Unverified: the exact cost and serialized size of one extra `git check-ignore` at open on a very large workspace. Accepted residual: the helper is the existing single git subprocess, runs once per open, and ignored-directory descendants are collapsed. Verification 11 records wall-clock time, path count, and serialized JSON bytes on a representative repository; there is no CI wall-clock gate. Revisit if open latency or ledger size regresses.
- Verified: Docker startup already resolves ignored paths; this plan does not change Docker's sync-back behavior.
- Accepted: `write_paths` is the union of declared read-write mounts, not a default `.`. A pipeline that declares no writable output has no exportable paths, matching the existing declared-rw sync-back model.
- Accepted: `.git` is included in `exclude_paths` and the plugin also hard-excludes VCS metadata.
- Verified: `run_conformance` builds metadata with only `pipeline_path` or `{}`; no `workspace_policy` key (`src/fabriek/plugin/conformance.py:132-137,338-342`).

## Tests

### `tests/test_core_command.py`

- Real `SubprocessRunner` runs `sys.executable -c "print('ok')"` and returns exit 0, stdout, empty stderr.
- A missing executable returns exit 127.
- A short timeout returns `exit_code=None` and does not raise.
- `check=True` behavior is preserved through the existing subprocess call.

### `tests/test_core_gitignore.py`

- Create a real temporary git repository with `.gitignore`, one tracked file, one ignored file, and one ignored directory.
- `resolve_ignored_paths(repo)` returns the ignored paths and never `.git`.
- `walk_root` resolves ignores for an exported tree while using the repository's ignore rules.
- A fake runner returning exit 128 raises `SandboxError` naming git.
- A non-repository workspace with `strict=True` fails with `SandboxError` naming `workspace is not a git repository`, including a non-empty workspace.
- A non-repository workspace with `strict=False` returns an empty set, including a non-empty workspace, without invoking git.
- A workspace nested inside a git repository is detected as a repository; `resolve_ignored_paths` applies the parent repository's ignore rules.
- A git repository with `.git` present and a fake runner returning 127 raises in both modes.
- A git repository with `.git` present and a fake runner returning 128 raises in both modes, including `strict=False`.
- A `.git` file pointing at a missing gitdir raises in both modes; this is the deterministic graph failure mechanism.
- An empty git repository returns an empty set in both modes before invoking git.
- Move only the `TestResolveIgnoredPaths` class from `tests/test_isolation.py:2010-2094` into this file. The module-level `FakeRunner`, `ok`, and `fail` helpers at `tests/test_isolation.py:43,60,64` are shared by 77 other tests and stay there. Define equivalent small helpers locally in `tests/test_core_gitignore.py` for the moved class; do not edit the shared helpers. Remove `resolve_ignored_paths` from the `test_isolation.py` backend import, since the class no longer uses it.

### `tests/test_workspace_policy.py`

- Build a policy from a pipeline with `caches`, `sync_excludes`, two steps, and both `rw` and `ro` mounts.
- Assert `format`, `state_dir` as an absolute string outside the workspace (the default `~/.fabriek/runs/<hash>/` case), `.git` and sync-excludes in `exclude_paths`, caches in `cache_paths`, exact `write_paths`, and per-step mounts.
- Assert `exclude_paths` order is `.git`, the state-dir prefix when inside, normalized sync-excludes in declaration order, then sorted collapsed gitignored paths.
- A relative `state_dir` that resolves inside the workspace is passed as an absolute path, appears in `exclude_paths` as a workspace-relative prefix, and is never seeded. A `state_dir` equal to the workspace raises `SandboxError`; it does not silently seed or empty the workspace.
- An empty workspace builder still emits `.git`, sync-excludes, caches, steps, and the inside state-dir prefix when present.
- Create a real git workspace with a tracked file and an ignored `node_modules` tree; assert the collapsed ignored root is present in `exclude_paths` and no descendant is present.
- Assert serialized JSON byte size is recorded and remains small for the collapsed tree.
- Assert JSON is deterministic for repeated calls.
- Assert the JSON loads to the same mapping and contains no non-ASCII escaping surprises.
- A workspace with no read-write mounts yields `write_paths: []`.
- A no-mount step contributes `{"mounts": []}` and no write path.
- A non-git workspace, including a non-empty one, yields a policy with `exclude_paths` containing `.git` and no gitignored entries; it does not raise.
- A git worktree with a failing resolver raises `SandboxError` from the builder; `graph.run_pipeline` wraps it as `BackendExecutionError` at open.
- The policy records per-step mounts separately; `write_paths` is the run-level union and does not change Docker sync-back.
- A wildcard `sync_excludes` entry survives config normalization in `exclude_paths` and matches through `path_excluded`.

### `tests/test_run_pipeline_backend.py`

- The recording provider receives `metadata["pipeline_path"]` and `metadata["workspace_policy"]`.
- The policy decodes to a mapping with `format == 1`, the run state dir, and the expected step names.
- Existing prepare/execute/export/close assertions stay green.
- The non-git host and bundled local pipeline tests in `tests/test_cli_backend.py`, `tests/test_bundled_local_plugin.py`, `tests/test_secrets_pipeline.py`, and `tests/test_run_pipeline_backend.py` still open a backend and receive a policy with no gitignored entries.
- A graph open with a `.git` file pointing at a missing gitdir asserts `BackendExecutionError`; the `.git` file makes the resolver fail deterministically.
- The unit-15 conformance path uses an empty workspace with no policy; the plugin-side decoder test must use `workspace == state_dir == root` and prove no ledger is created before the empty-workspace acceptance. The core test pins that `run_conformance` sends no policy.

### Existing suites

- `tests/test_isolation.py` and `tests/test_containers.py` continue to pass with the moved imports.
- `tests/test_isolation_integration.py`, `tests/test_hostboundary_integration.py`, and `tests/test_secrets_integration.py` continue to pass using core `SubprocessRunner`.
- `tests/test_core_import_direction.py` and `tests/test_engine_import_direction.py` remain green; core imports no backend, no non-composition engine module imports Docker, and the changed `graph.py` path stays backend-neutral.
- `tests/test_plugin_docs.py` asserts `docs/plugin-api.md` documents the field name, `format` version, JSON schema, literal-prefix versus fnmatch matching, state-dir handling (outside means not an archive member; inside means an exclude prefix and never seeded), the fact that `cache_paths` is never seeded, the mid-run ignore caveat, and the absence of the key under `run_conformance`.

## Verification plan

1. Focused: `pytest tests/test_core_command.py tests/test_core_gitignore.py tests/test_workspace_policy.py tests/test_run_pipeline_backend.py tests/test_isolation.py tests/test_containers.py -q`.
2. Full non-Docker: `pytest tests/ -m "not docker" -q`.
3. Docker-marked: `pytest tests/ -m docker -q`.
4. ASCII gate: `tests/test_repo_ascii.py` and `tools/check_no_em_dash.py`.
5. Compile check: `python -m compileall -q src tests`.
6. Diff hygiene: `git diff --check`.
7. Duplicate sweep: `git grep -n -e "def resolve_ignored_paths" -e "class CommandRunner" -e "class CmdResult" -e "class SubprocessRunner" -e "def _run_subprocess" -e "_default_runner =" -- src tests` must find only the core definitions.
8. Metadata probe: the recording backend test prints and asserts the decoded policy; the real `graph.run_pipeline` path is exercised by the focused `test_run_pipeline_backend.py` suite.
9. No new runtime dependency: `pyproject.toml` is unchanged.
10. No Kubernetes code in core and no `fabriek_kubernetes` or bare `kubernetes` import; `tests/test_core_import_direction.py` is extended to cover both, the changed `graph.py` path stays backend-neutral, and the existing engine import guard remains green.
11. Cost probe: record wall-clock open time, candidate path count, and serialized `workspace_policy` JSON bytes on one representative repository of roughly 10,000 paths. There is no pass/fail threshold; the measurement is recorded so the accepted risk is visible.

## Out of scope

- Implementing the unit-15 Kubernetes plugin.
- Changing the public `fabriek.plugin` contract classes or capabilities.
- Per-step egress, Kubernetes manifests, PVC lifecycle, Job execution, logs, or fanout.
- Changing the pipeline format, CLI, storage schema, or Docker behavior.
- Migrating existing run state or checkpoints.
- Any new runtime dependency or package split.

## Sequencing

1. Land H12: core command and gitignore modules, Docker imports, and import/test cleanup.
2. Land H11: policy builder, graph metadata, docs, and metadata tests.
3. Run the full verification gate.
4. Only then start unit-15 Code Generation. Unit 15 must not duplicate the policy builder or gitignore resolver.

This is an independent core change. It is not part of the private `fabriek-kubernetes` distribution and must not be implemented inside it.

## Decisions (recorded ready)

1. H12 creates one command-runner module and one gitignore module in `fabriek.core.execution`; the Docker backend imports and re-exports them.
2. H11 creates one policy builder in `fabriek.core.workspace_policy`; no public plugin type is added.
3. The policy format is `1`.
4. `write_paths` is the de-duplicated union of declared read-write mount paths, in first-declaration order.
5. `exclude_paths` starts with `.git`, then the state-dir prefix when it is a strict descendant of the workspace, then normalized sync-excludes, then collapsed and sorted gitignored paths when the workspace is a git worktree. Sync-excludes may be fnmatch patterns and are preserved after config normalization.
6. `cache_paths` is the normalized pipeline `caches` list.
7. `steps` maps every configured step to its declared mounts and modes.
8. The graph always populates `metadata["workspace_policy"]` for every backend; Docker ignores it and pays one additional gitignore scan for a git worktree. A git-worktree scan failure fails at open as `BackendExecutionError`; local and host backends also pay the scan.
9. A failed gitignore resolution in a git worktree fails the run loudly; a non-git workspace, including a non-empty one, yields an empty gitignored set. No partial policy is emitted.
10. `write_paths` is a run-level export union; per-step mounts remain in `steps`, and Docker per-step sync-back is unchanged.
11. Strict-by-default mounts are authoritative: no declaration means no mount and no write path. The unit-15 FD, business logic, business rules, components, and application-design example are corrected; C13 and C18 no longer imply an implicit PVC root mount.
12. `run_conformance` omits `workspace_policy`; the plugin treats absence as empty only for an empty workspace and rejects it for a non-empty workspace. Unit-15 conformance uses the default empty workspace.
13. Open-time ignore resolution cannot see files created later; that limitation is documented and accepted, with no second resolver.
14. `exclude_paths` collapses ignored-directory descendants. `state_dir` is the resolved absolute path; when it is a strict descendant of the workspace it is an exclude prefix and is never seeded, when it lies outside it is not an archive member, and when it equals the workspace the builder raises `SandboxError`. `sync_excludes` is preserved after config normalization.
15. Docker CLI, pipeline schema, storage, and public plugin classes remain unchanged.

## Review findings (recorded ready)

### Round 1 - structure and coverage (ses_dae085f4cffePPYimg3ggUCi34)

- Critical: unconditional open-time policy would make git a requirement for every backend. Applied: non-git workspaces are allowed to yield an empty ignored set; only a git worktree with missing git or a failing `git check-ignore` raises. Added non-git and empty-workspace tests.
- Important: unit-15 FD says a no-declaration step mounts the workspace root rw, contradicting strict-by-default. Applied: the plan records strict-by-default as authoritative, adds the FD correction, and adds a no-mount test.
- Important: `sync_excludes` may contain fnmatch patterns. Applied: patterns are preserved after config normalization, matching semantics are documented, and a wildcard test is required.
- Important: the large-workspace gitignore cost was claimed resolved by a test that does not exist. Applied: recorded as accepted unverified cost with a concrete verification measurement and no CI gate.
- Minor: test line ranges, duplicate-symbol sweep, Docker e2e wording, exact exclude order, conformance missing/empty policy, rejected-alternative wording, engine import claim, and empty non-git wording. All applied.

### Round 1 - assumptions and blind spots (ses_dae085f4dffeZ5hwRoBZML4yNN)

- Critical: the unconditional policy build would break non-git host, bundled local, secrets, and run-pipeline tests. Applied: `resolve_ignored_paths` gains `strict`; the builder uses `strict=False`; non-git non-empty workspaces return an empty ignored set; all four test modules are named.
- Important: `exclude_paths` mixes wildcard patterns, literal subtrees, and walked gitignored entries. Applied: the policy contract now states all three kinds and their matching semantics, and docs/tests pin them.
- Important: the unit-15 business logic still tells the plugin to run `git check-ignore`. Applied: `business-logic-model.md` is added to Files and is amended to read the policy from core; no second resolver.
- Important: `write_paths` union versus the FD no-mount invariant and Docker per-step sync. Applied: strict-by-default is authoritative, `write_paths` is explicitly a run-level export union, per-step mounts stay in `steps`, and Docker sync-back is unchanged.
- Important: open-time policy cannot see files created later. Applied: the limitation is stated in Design 7 and Decision 13, documented, and accepted; no second resolver is added.
- Important: non-git raises versus empty workspace. Applied: `strict=True` raises for non-empty non-repositories; `strict=False` returns empty; empty workspaces return empty in both modes.
- Important: `run_conformance` sends no policy, not an empty policy. Applied: conformance remains unchanged; the plugin treats absence as empty only for an empty workspace and rejects it for a non-empty workspace; docs/tests pin absence.
- Minor: `CmdResult` line range, `test_containers` import, duplicate `TestResolveIgnoredPaths`, `SandboxError` versus `BackendExecutionError`, `state_dir` resolution, docs content, and cost measurement. All applied.

### Round 2 - structure and coverage (ses_dae01660fffeyFFn1SekiMfNWX)

- Important: the policy tests never asserted that a git workspace's gitignored paths land in `exclude_paths`. Applied: added a real temporary git workspace test, collapsed ignored-directory root assertion, and serialized-size check.
- Important: no test covered a git repository plus `strict=False` plus a 127 or 128 resolver failure. Applied: added both cases and a main-case missing-git case.
- Important: the FD still said every policy path must be workspace-relative or absolute inside the workspace, while `state_dir` is an absolute host path. Applied: `domain-entities.md` and `component-methods.md` are in Files; round 3 later refined the inside-workspace case.
- Minor: the engine import claim was false because `compose.py` and `cli.py` import Docker. Applied: reworded to no non-composition engine module and a backend-neutral graph path.
- Minor: the rejected alternative described the chosen design. Applied: corrected to keeping `CommandRunner` in Docker and having core import it from Docker.
- Minor: the Evidence import list overstated which files import which helper. Applied: named `CmdResult` versus `SubprocessRunner` per file.
- Minor: Decisions 12-14 preceded 10-11. Applied: renumbered 8-15 in order.
- Minor: Hypothesis was listed with no property test. Applied: removed from Tech stack.
- Minor: config normalization was cited at the field declarations. Applied: cited `:793-806` and changed "verbatim" to "after config normalization."

### Round 2 - assumptions and blind spots (ses_dae015522ffeoRpc5KLZgZNf1K)

- Important: strict-by-default correction stopped at `domain-entities.md`; BR-JOB-05 and `components.md` still required a root-rw mount. Applied: both are in Files and the plan records the correction.
- Important: the emitted policy could conflict with the unit-15 decoder because `state_dir` is an absolute host path and sync-excludes are patterns. Applied: FD and component-method amendments, decoder handling, and a default-state-dir test; round 3 later added the inside-workspace case.
- Important: `strict=False` had no non-repository discriminator. Applied: repository detection by `<repo>/.git`; no git stderr parsing and no `git rev-parse` probe.
- Important: `run_conformance` with a non-empty workspace conflicts with the plugin rule. Applied: conformance remains unchanged; unit-15 conformance uses the default empty workspace; docs and a public conformance test pin the absence.
- Important: the unconditional policy build changes Docker and local/host open behavior. Applied: Design 6 records the new failure timing/type and the extra local/host scan; a focused graph test is required.
- Important: `exclude_paths` size and ledger impact are unbounded. Applied: ignored-directory descendants are collapsed; Verification 11 records serialized JSON bytes.
- Minor: docs did not pin seed-exclusion or mid-run caveats. Applied: docs test now covers state dir, caches, mid-run ignore limits, and conformance absence.

### Round 3 - assumptions and blind spots (ses_dadf7e8abffe5Dr5e3hfurWmId)

- Critical: the no-declaration correction was incomplete; the unit-15 FD and Application Design still said every Job mounts the PVC, the PVC root was implicitly read-write, and `wrote_workspace` was mount-based. Applied: strict-by-default is now the single model across `domain-entities.md`, `business-rules.md` BR-JOB-05, `business-logic-model.md`, `components.md` C13/C18, and the stale `application-design.md` example. No-declaration Jobs mount no PVC path and export nothing.
- Important: `components.md` C9 still assigned gitignore resolution to the plugin. Applied: C9 now consumes the core-supplied exclusions; the plugin never runs `git check-ignore`.
- Important: `state_dir` ordering and the `state_dir == workspace` case were inconsistent. Applied: Design 4, Decisions 5 and 14, and the unit-15 FD wording now use a strict-descendant exclude prefix; equality raises `SandboxError`; the inside-state-dir test is added.
- Important: the empty conformance workspace shares its root with `state_dir`, and the plugin ledger could be created before the emptiness check. Applied: `component-methods.md` defines the empty-policy decoder rule; docs/tests pin that the plugin must not create its ledger before accepting the empty workspace.
- Minor: the Application Design and FD policy examples were stale. Applied: `write_paths` drops read-only-only paths, `exclude_paths` includes `.git`, and `application-design.md` is in Files.
- Minor: Verification 10 did not reject a bare `kubernetes` import in core. Applied: `tests/test_core_import_direction.py` is extended to reject `kubernetes` and `kubernetes.*`.
- Minor: `state_dir` type and error wrapping were undecided. Applied: builder converts to `str`; a failing builder at graph open wraps as `BackendExecutionError`, with a test.
- Minor: decision numbering and empty-workspace wording. Applied: renumbered and narrowed to the gitignored list.
- Minor: moving `TestResolveIgnoredPaths` left helper ownership and missing-git coverage unclear. Round 3 structure review C1 corrected this: only the class moves; the shared `FakeRunner`, `ok`, and `fail` helpers stay in `test_isolation.py`, and the new test file defines local equivalents. Missing-git cases are added.

Round 3 structure and assumptions findings were applied. No review finding is unresolved.


### Round 3 - structure and coverage (ses_dadf7e8aaffeMoOY42b8a7JBnq)

- Critical: `TestResolveIgnoredPaths` could not move with its `FakeRunner`, `ok`, and `fail` helpers because those helpers are module-level and shared across `test_isolation.py`. Applied: only the class moves; the shared helpers stay; the new test file defines local equivalents; the now-unused `resolve_ignored_paths` import is removed from `test_isolation.py`.
- Important: `.git` presence only at the workspace root misclassified a workspace nested inside a git repository and contradicted the Docker behavior-identical claim. Applied: repository detection walks from the workspace to the filesystem root for `.git`, preserving the current `git -C <repo> check-ignore` behavior for subdirectories; a nested-repository test is added.
- Important: the moved non-repository test asserted the old `git check-ignore failed` message. Applied: the strict non-repository error is now specified as `SandboxError` naming `workspace is not a git repository`; the test assertion is updated.
- Important: `state_dir` was treated as always outside the workspace. Applied: the resolved state dir may be inside; when inside it is a workspace-relative exclude prefix and is never seeded; an inside-state-dir test is added.
- Minor: removed the now-unused `resolve_ignored_paths` import from `test_isolation.py`; added an exact `exclude_paths` order assertion; added an empty-workspace builder test; recorded that an empty candidate set returns before invoking git; clarified that collapsing happens in `workspace_policy.py`; fixed the Decision 13 reference; corrected the helper-ownership record; added the deterministic `.git` file pointing at a missing gitdir for the graph failure test.
