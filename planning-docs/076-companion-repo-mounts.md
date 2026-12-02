# Companion repositories (read-only sibling mounts) - Plan

> **Status: COMPLETED**

**Goal:** Let a pipeline declare named sibling repository checkouts as
`companions:` and let agent, command, and sandbox-action steps opt in, so dev,
review, and qa steps can read shared service code at `/companions/<name>`
instead of re-inventing the types and helpers it already defines.

**Size:** Medium. One new engine module, a schema addition, and threading a new
value object through the existing mount, container-profile, stage, run-start,
and dry-run paths. No change to the existing `mounts:` semantics.

**Tech stack:** Python 3.12, pydantic v2 config models, Docker isolation
backend, LangGraph stage runtime, pytest. All touched files are under
`src/fabriek/core/`, `src/fabriek/engine/`, `docs/`, `tests/`.

## Evidence

- A consumer run with microservices checked out as sibling repositories had
  dev and review agents re-invent shared-service types and helpers because the
  shared repositories were not visible inside the sandbox. This plan is the
  engine-side fix; the consumer-side planner and review-prompt changes are
  separate.
- Step `mounts:` is repo-relative only. `_validate_mount_path` rejects empty,
  absolute, drive-prefixed, `..`, and `.git` paths
  (`src/fabriek/core/config.py:50-72`), and `MountSpec` exposes only
  `{path, mode}` (`:293-314`). A sibling path is therefore rejected at load.
- Docker mount flags are built only over the export root
  (`src/fabriek/engine/isolation.py:333-356`), so even a hand-built mount
  cannot reach a host path outside it.
- Mounts are resolved for every step kind
  (`src/fabriek/engine/stages.py:330-338`), and the agent terminal passes the
  resolved set into the sandbox request
  (`src/fabriek/engine/agents.py:176-181`). The blocker is path scope,
  not step type.
- `additional_files:` reads outside the pipeline directory
  (`src/fabriek/engine/loaders.py:166-170`) and its documents reach every
  agent message, not only the brief (`src/fabriek/engine/stages.py:459-460`,
  brief context at `:986`). It is inline text keyed by basename
  (`loaders.py:170`), so agents cannot search the repository and same-named
  files silently collide. It is not a substitute for a mount.
- The brief digest hashes only configured sections, loader documents,
  `additional_files`, and env facts (`src/fabriek/engine/stages.py:639-663`).
  It does not hash companion contents, so a brief step that mounted a
  companion could reuse a stale digest.
- `load_config` is used by `run-status` and `doctor`
  (`src/fabriek/engine/run_status.py:352`,
  `src/fabriek/engine/onboarding/doctor.py:84`) as well as by runs and dry
  runs. Resolution must not happen at load time or those commands would fail
  when a companion checkout is absent.
- Every run now executes in an engine-owned git worktree (CHANGELOG
  `1.0.0rc3`), so a relative companion path resolves inside that worktree.
  An environment-rooted path is the reliable form.

## Files

**Create:**

- `src/fabriek/engine/companions.py` (new value objects, path resolution,
  Docker flag rendering, prompt section)
- `tests/test_companions.py` (resolution, validation, flags, prompt section)

**Modify:**

- `src/fabriek/core/config.py` (`COMPANION_NAME_RE`; `CompanionSpec`;
  `PipelineConfig.companions`; `StepConfig.companions`; `_check_shape`
  kind restriction; `_check_graph` ref validation)
- `src/fabriek/engine/registry.py` (`validate_action_companions` for
  host-side built-in actions, mirroring `validate_action_mounts_egress`)
- `src/fabriek/engine/isolation.py` (`SandboxExecutionRequest.companions`;
  `container_profile_key`; `ContainerProfile`; `_run_profile`;
  `_start_profile`; `docker_create_payload`; module docstring)
- `src/fabriek/engine/agents.py` (`SandboxTerminalExecutor` and
  `register_sandbox_terminal` pass the companion set)
- `src/fabriek/engine/stages.py` (`Runtime.companions`; `_step_sandbox`
  4-tuple; `run_agent`; `_run_command`; `build_context`; `make_agent_node`;
  `make_command_node`; `make_action_node` sandbox-action path)
- `src/fabriek/engine/graph.py` (resolve at run start, announce, pass into
  `_run_pipeline` and `Runtime`; call `validate_action_companions`)
- `src/fabriek/engine/dryrun.py` (compute both state dirs, resolve and
  validate, print companions and per-step refs; call
  `validate_action_companions`)
- `docs/pipeline.md` (field reference row, a `## Companion repositories`
  section, and the `doctor`/`run-status` limitation)
- `docs/authoring.md` (one checklist item)
- `CHANGELOG.md` (Unreleased `### Added`)
- `tests/test_config.py` (schema and graph-reference tests)
- `tests/test_registry.py` (host-side action rejection, sandbox action
  acceptance)
- `tests/test_isolation.py` (profile key and payload flag tests)
- `tests/test_stages.py` (command and sandbox-action requests, agent context
  section)
- `tests/test_graph.py` (run-start resolution and failure)
- `tests/test_dry_run.py` (summary and preflight failures)
- `tests/test_isolation_integration.py` (docker-marked read-only proof)

**Delete:** none. This unit removes no code.

**Read (context only):**

- `src/fabriek/engine/mounts.py` (why companions stay out of `MountSet`)
- `src/fabriek/engine/sync_back.py` (confirm no companion path enters it)
- `tests/conftest.py` (`FakeSandbox` request recording)
- `src/fabriek/engine/fanout.py` (worktree child cwd, relative-path warning)

## Design

### 1. Top-level `companions:` is a strict name -> spec mapping

```yaml
companions:
  platform:
    path: ${FABRIEK_COMPANIONS}/platform
    description: Canonical request and event types shared by the services

steps:
  - name: dev
    agent: dev
    companions: [platform]
```

`PipelineConfig.companions: dict[str, CompanionSpec]` defaults to empty.
`CompanionSpec` has `path: str` and optional `description: str = ""`, with
`extra="forbid"`. A `PipelineConfig` field validator checks every mapping key
against `^[a-z0-9][a-z0-9_-]{0,63}$`. `path` is stripped and must be
non-empty; `description` is stripped, may be empty, and rejects embedded
newlines so the rendered prompt bullet stays one line. There is no `mode`
field: every companion is read-only, and a `mode` key is rejected by the
strict schema. Rejected alternative: a list of `{name, path}` entries, which
needs duplicate-name validation and makes step references read as objects
rather than names.

### 2. Steps opt in by name, on agent, command, and sandbox-action steps

`StepConfig.companions: list[str] = []`. In `_check_shape`, reject a non-empty
list unless `step.kind` is `agent`, `command`, or `action`, naming the step
and the kind. Reject duplicate names in one step. In `_check_graph`, reject
any name not declared under top-level `companions`, naming the step and the
unknown name. A declared companion with no step referencing it is allowed (it
still resolves, so a typo in the declaration is caught early).

The schema cannot tell a host-side built-in action from a sandbox action, so
the same post-registry split that exists for mounts applies. A new
`validate_action_companions(step_name, action, companions, registry)` in
`registry.py` rejects companions when `action` is in `registry.actions`
(host-side built-ins) and does nothing for sandbox actions, mirroring
`validate_action_mounts_egress` (`registry.py:311-323`). It is called where
the registry is known, next to the existing action validators in
`graph.build_graph` (`graph.py:96-99`) and `dryrun._validate_actions`
(`dryrun.py:62-64`). Sandbox actions keep companions because they already
execute through `_step_sandbox` and `_run_command`, the same path command
steps use (`stages.py:1163`, `:1182`); excluding them would drop a consumer
that legitimately needs shared types for a type-check or codegen action.

Brief steps are excluded because their digest does not hash companion
contents, so a mounted companion could change without re-running the brief.
Setup hooks are excluded because they run in the one-shot provision container
(`docker_provision_payload`, `isolation.py:630-657`), not the exec container;
they are trusted install steps, not reference-reading code. Both exclusions
are documented.

### 3. Resolution happens at run start and dry run, never at load

`resolve_companions(cfg, pipeline_dir, *, workspace, state_dirs, environ)`
lives in `engine/companions.py`. It resolves every declared companion in
declaration order, including unused ones.

Path expansion rules:

- Expand `${VAR}` references only, using the process environment (injectable
  for tests). An unset or empty variable is a loud error naming the companion
  and the variable. A leftover `${` is a malformed-path error. Other `$`
  characters are literal.
- `~` expands via `Path.expanduser()`.
- A relative path resolves against the pipeline file's directory, matching
  the existing `custom_prompt:` convention (`load_config`,
  `config.py:899-932`). Absolute paths pass through.
- Resolve to an absolute host path with `Path.resolve()`.

Rejections, each with a message naming the companion:

- a path that does not exist or is not a directory;
- the filesystem root and the resolved home directory;
- the path is inside the run workspace, or the workspace is inside the path;
- overlap in either direction with the run state directory or
  `isolation_state_dir(cfg)`;
- a path containing `:`, a newline, a carriage return, or any control
  character (Docker `-v` splits on `:` and control characters produce
  unreadable errors).

The workspace and the two state directories are resolved with
`Path.resolve()` before the containment tests, as is each companion path.
`isolation_state_dir` currently returns
`Path(iso.state_dir).expanduser()` without resolving (`isolation.py:1753-1756`),
and the run state directory is resolved only relative to the pipeline
directory (`graph.py:165-167`), so both must be resolved explicitly or a
symlinked state directory evades the check. Containment is two-way: reject
when the companion is inside the directory and when the directory is inside
the companion.

`graph.run_pipeline` calls the resolver after it has resolved `state_dir` and
before `startup_sandbox`, so a bad companion fails before any container is
created. It passes the resulting `CompanionSet` into `_run_pipeline`, which
passes it to `Runtime`. The resolver also returns the companion set for the
console announcement:

```
[companions] platform -> /companions/platform (read-only from /abs/path)
```

`dry_run` computes both state directories: `Path(cfg.state_dir).expanduser()`
resolved against `base`, mirroring `graph.py:165-167`, plus
`isolation_state_dir(cfg)`. It passes both to the resolver and fails on the
same path errors as a run. Without the run state directory, a companion
overlapping `~/.fabriek/runs/<hash>/` would pass dry run and fail at run
start, breaking the preflight guarantee.

`run-status` and `doctor` never call the resolver; they call only
`load_config`. That keeps them working without companion checkouts, but it
also means they do not validate companions; the signals are `--dry-run` and
the run-start announcement. Document that consequence in `docs/pipeline.md`.

Rejected alternative: resolving in `load_config`. It is simpler to call, but
it would make every `load_config` caller depend on companion checkouts and
would turn `run-status` and `doctor` into commands that fail when a sibling
repository is not checked out.

### 4. Companions are a separate `CompanionSet`, not part of `MountSet`

`engine/companions.py` defines:

```python
@dataclass(frozen=True)
class Companion:
    name: str
    host_path: Path
    container_path: str      # always /companions/<name>
    description: str = ""

@dataclass(frozen=True)
class CompanionSet:
    companions: tuple[Companion, ...] = ()

    def for_step(self, names: list[str]) -> "CompanionSet": ...
    def to_dict(self) -> list[dict[str, str]]: ...
```

`for_step` preserves declaration order and raises `CompanionError` (a
`ValueError` subclass) for an undeclared name. `to_dict` returns
`{name, host_path, container_path}` only, never host file contents, for the
container-profile key.

Companions are deliberately not `Mount` entries. `MountSet` drives export
copying, sync-back, cache overlap checks, and state-dir validation; a host
path there would either be rejected by those rules or, worse, bypass them.
The separate type makes "never synced back" structural rather than a flag
someone can flip. The user requirement is explicit: companions are read-only
and are never modified.

### 5. Container plumbing mounts each companion read-only

- `SandboxExecutionRequest.companions: CompanionSet = CompanionSet()`
  (frozen dataclass field, after `mount_set`).
- `container_profile_key(mount_set, policy, companions=None)` includes a
  `"companions"` entry only when the set is non-empty, so existing profiles
  keep their key. This function is the runtime collision guard: the pool keys
  off it directly at `isolation.py:1017`. `ContainerProfile` is not
  instantiated anywhere in `src/` today (it is exercised only by tests); its
  `key()` is updated with the same optional companion set only to keep the
  value object consistent, not because the pool uses it.
- `_run_profile` reads `request.companions or CompanionSet()`, includes it in
  the pool key, and passes it to `_start_profile`.
- `_start_profile` passes it to `docker_create_payload`.
- `docker_create_payload` gains a keyword-only
  `companions: CompanionSet | None = None`. After the export mount flags and
  cache mounts, and before `--workdir`, it appends the output of
  `companion_mount_flags(companions)`:

```
-v /abs/shared/platform:/companions/platform:ro
```

  One pair per companion. The function returns `[]` for an empty set, so
  every existing call site is unchanged.
- The base export container (`_create_base_export_container`,
  `isolation.py:941-961`) and `docker_provision_payload` are unchanged and
  never receive companions.
- `_run_profile`'s sync-back branch still keys only off
  `mount_set.rw_paths()`. Because companions are not in `MountSet`, no
  companion can enter `sync_back`. Do not add a companion-to-workspace copy
  path later without changing this invariant.

Failure to start the container with a companion mount is a normal
`SandboxError` from `_start_profile`; there is no silent fallback to running
without it.

### 6. Agent context names the mounted paths

`build_context` gains
`companions: CompanionSet | None = None`. When the set is non-empty it
appends, after the docs and before the dependency policy:

```markdown
## Companion repositories (read-only)

These sibling repositories are mounted read-only for this step. Search them
before implementing shared types, protocols, or helpers; reuse the existing
definition rather than re-inventing it.

- `platform` at `/companions/platform` (read-only): Canonical request and
  event types shared by the services.

Do not modify these trees. Nothing under `/companions` is part of the task
repository, its diff, or its commits.
```

The description is omitted when empty. `make_agent_node` passes
`runtime.companions.for_step(step.companions)` into `build_context`.
`run_agent` does not add prompt text; it only registers the sandbox terminal
with the companion set. Review and qa steps are agent steps and receive the
same section, which is the point of the feature.

Command steps get no prompt. Their command can read `/companions/<name>`
directly; the dry-run summary and docs name the path. Sandbox action steps are
command-shaped scripts and likewise get no prompt. `_run_command` gains a
`companions` parameter and passes it into `SandboxExecutionRequest`; both
command and sandbox-action nodes pass their resolved set through it.

The section is not added to brief steps or setup hooks because those cannot
mount companions. Host-side actions cannot mount them either, and sandbox
actions have no prompt to add it to.

### 7. Dry run is a true preflight

`dry_run` resolves companions and fails on the same path errors as a run,
using both state directories as described in section 3.
`_print_summary` gains a `companions` argument and prints, only when
non-empty:

```
Companions:
  - platform: /abs/shared/platform -> /companions/platform (ro)
```

`_step_summary` appends `companions=platform` (comma-joined, declaration
order) only when the step declares them. Existing dry-run output for
pipelines without companions is unchanged.

### 8. Documentation and compatibility

`docs/pipeline.md` gains one field-reference row and a
`## Companion repositories` section after mounts and egress. It documents:
the mapping form; `${VAR}` expansion and the recommendation to use it
because runs execute in worktrees; `~`, absolute, and pipeline-relative
forms; existence and containment rules; `/companions/<name>`; agent,
command, and sandbox-action steps only; read-only and never synced back; and
the warning that the whole directory, including `.git`, is visible, so a
companion must not contain secrets. It also states that `doctor` and
`run-status` do not resolve companions and that `--dry-run` is the
preflight. `docs/authoring.md` gains item 11 in the adaptation checklist.
`CHANGELOG.md` gains an `### Added` entry under `[Unreleased]`.

Compatibility: an older engine rejects the new `companions:` keys because
both config models are strict. Consumers must install an engine with this
feature before adding companions to a pipeline. No existing pipeline changes
and no shipped template changes.

### 9. Rejected alternatives

- **Widen `mounts:` to host paths.** Mixes sync-back, cache, and state-dir
  validation with host reference trees; a `rw` typo could write to a shared
  checkout.
- **Use `additional_files:`.** Inline text only, no search, basename
  collisions, stale hand-maintained list, and it inflates every agent
  message.
- **Git submodules.** The export strips `.git`; submodule init, commit, and
  sync-back add complexity for a tree the agents must not modify.
- **Copy companions into the export.** Expensive, stale, and would make the
  copies part of the task repo.
- **Auto-discover sibling checkouts.** Implicit host reads are surprising and
  impossible to review; declaration stays explicit.
- **Writable companions.** Explicitly rejected by the user: companions are
  reference trees, never modified.
- **Hash companion HEAD or dirty state into the brief digest.** Dirty trees
  have no stable digest and the brief would re-run unpredictably; brief steps
  stay excluded.

## Assumptions

- Verified: step mounts are repo-relative and reject absolute and `..` paths
  - `_validate_mount_path` at `src/fabriek/core/config.py:50-72`.
- Verified: Docker flags only cover the export root
  - `mount_set_docker_flags` at `src/fabriek/engine/isolation.py:333-356`.
- Verified: mounts are resolved for all step kinds and reach the agent
  sandbox - `_step_sandbox` at `src/fabriek/engine/stages.py:330-338`;
  `_run_profile` at `src/fabriek/engine/isolation.py:1006-1043`.
- Verified: `additional_files` reads outside the repo and is inline text
  keyed by basename - `src/fabriek/engine/loaders.py:166-170`; included in
  every agent message at `src/fabriek/engine/stages.py:459-460`.
- Verified: the brief digest does not hash companion contents
  - `brief_inputs_hash` at `src/fabriek/engine/stages.py:639-663`.
- Verified: `load_config` is shared by run, status, and doctor
  - call sites `src/fabriek/engine/run_status.py:352`,
  `src/fabriek/engine/onboarding/doctor.py:84`,
  `src/fabriek/engine/graph.py:146`,
  `src/fabriek/engine/dryrun.py:145`.
- Verified: config models are strict and reject unknown keys
  - `ConfigDict(extra="forbid")` at `src/fabriek/core/config.py:654` and
  `:411`.
- Verified: the sandbox request is a frozen dataclass whose fields are
  passed explicitly to the backend
  - `src/fabriek/engine/isolation.py:113-145`,
  `src/fabriek/engine/agents.py:176-181`.
- Verified: sync-back runs only for `mount_set.rw_paths()`
  - `src/fabriek/engine/isolation.py:1035-1043`.
- Verified: `ContainerProfile` is not instantiated in `src/`; the pool keys
  directly off `container_profile_key` at `src/fabriek/engine/isolation.py:1017`.
- Verified: sandbox actions execute through `_step_sandbox` and
  `_run_command` (`src/fabriek/engine/stages.py:1163`, `:1182`), while
  host-side actions are rejected for mounts at
  `src/fabriek/engine/registry.py:311-323`.
- Unverified: Docker creates the `/companions/<name>` bind target under a
  `--read-only` rootfs and enforces `:ro` for a non-root container user.
  This is standard Docker behavior; the verification plan proves it with a
  docker-marked integration test (`cat` succeeds, redirect fails).
- Unverified: agents will reliably search `/companions` when the prompt says
  so. Prompt compliance is probabilistic; the consumer-side review checklist
  remains the backstop.
- Unverified: no existing consumer pipeline already uses a top-level or step
  key named `companions`. A pipeline that does would already be failing
  strict schema validation today, so the risk is a previously invalid
  pipeline becoming valid with different meaning. Accepted: consumer
  pipelines are outside this repo and cannot be inspected here; the docs
  state that the engine must be upgraded before companions are added.

## Tests

**`tests/test_companions.py` (new):**

- `TestResolve.test_absolute_path`: absolute dir resolves; container path is
  `/companions/<name>`; description is preserved.
- `TestResolve.test_env_expansion`: `${ROOT}/platform` resolves with an
  injected environ.
- `TestResolve.test_relative_resolves_against_pipeline_dir`.
- `TestResolve.test_tilde_expands`.
- `TestResolve.test_declaration_order_is_preserved`.
- `TestResolve.test_all_declared_resolve_even_when_unused`.
- `TestResolveErrors.test_unset_env_names_companion_and_var`.
- `TestResolveErrors.test_malformed_expansion`.
- `TestResolveErrors.test_missing_path`, `test_path_is_a_file`.
- `TestResolveErrors.test_path_inside_workspace`,
  `test_workspace_inside_path`.
- `TestResolveErrors.test_run_state_dir_overlap`,
  `test_isolation_state_dir_overlap`.
- `TestResolveErrors.test_refuses_root`, `test_refuses_home`.
- `TestResolveErrors.test_refuses_colon_and_control_characters`.
- `TestCompanionSet.test_for_step_filters_and_keeps_order`;
  `test_for_step_unknown_name_raises`.
- `TestCompanionSet.test_to_dict_has_no_file_contents`.
- `TestMountFlags.test_flags_end_with_ro` asserts the exact
  `["-v", "<host>:/companions/<name>:ro"]` list;
  `test_empty_set_has_no_flags`.
- `TestPromptSection.test_section_lists_name_path_and_description`;
  `test_section_warns_read_only_and_not_part_of_repo`;
  `test_empty_set_returns_empty_string`.

**`tests/test_config.py`:**

- `test_companions_parse_with_defaults`: a minimal spec loads; description
  defaults to empty.
- `test_companion_spec_rejects_unknown_key` (for example `mode: rw`).
- `test_companion_path_must_be_nonempty`.
- `test_companion_description_rejects_newline`.
- `test_companion_name_rejects_uppercase_dot_and_leading_dash`.
- `test_step_companions_reject_duplicates`.
- `test_brief_step_rejects_companions`.
- `test_action_step_accepts_companions_at_schema` (the host-side rejection
  happens once the registry is known).
- `test_step_companions_reject_undeclared_name` names the step and name.
- `test_declared_companion_with_no_step_is_allowed`.
- `test_command_step_accepts_companions`.

**`tests/test_registry.py`:**

- `test_host_side_action_rejects_companions`: `commit` with a companion ref
  raises a `ValueError` naming the action and saying host-side actions cannot
  declare companions.
- `test_sandbox_action_accepts_companions`: a registered sandbox action with
  a companion ref does not raise.

**`tests/test_isolation.py`:**

- `test_profile_key_differs_with_companions`: same mounts and policy,
  different companion host path -> different key; same set -> same key.
- `test_docker_create_payload_mounts_companions_read_only`: every companion
  flag is `-v <host>:/companions/<name>:ro`; payload with no companions has
  no `/companions` entry.

**`tests/test_stages.py`:**

- `test_command_step_passes_companions_to_sandbox`: a command step with
  `companions: [platform]` produces a recorded
  `SandboxExecutionRequest.companions` containing that name.
- `test_sandbox_action_step_passes_companions_to_sandbox`: a registered
  sandbox action with a companion ref produces the same recorded set.
- `test_agent_context_lists_companion_repositories`: the built message
  contains `## Companion repositories (read-only)`, the container path, and
  the description.
- `test_agent_context_without_companions_has_no_section`.

**`tests/test_graph.py`:**

- `test_run_resolves_and_announces_companions`: pipeline with an env-rooted
  companion and a command step; run succeeds, the sandbox request carries
  the companion, stdout contains `[companions] platform -> /companions/platform`,
  and the request's companion host path is the real checkout.
- `test_run_fails_before_start_on_unset_companion_env`: `run_pipeline` raises
  a `ValueError` naming the companion and variable, and no sandbox request is
  recorded.

**`tests/test_dry_run.py`:**

- `test_companion_prints_resolved_paths_and_step_ref`: summary contains the
  `Companions:` block, host path, container path, and `companions=platform`
  on the step line.
- `test_missing_companion_fails_dry_run`: nonzero exit and stderr names the
  companion.
- `test_companion_overlapping_run_state_dir_fails_dry_run`: a companion
  pointing at the pipeline's resolved `state_dir` fails dry run, proving both
  state directories are checked.
- `test_companion_overlapping_isolation_state_dir_fails_dry_run`.

**`tests/test_isolation_integration.py` (docker-marked):**

- `TestCompanionMount.test_companion_is_readable_and_not_writable`: create a
  sibling dir with a file; construct a `CompanionSet` and a request; run
  `cat /companions/<name>/file` (exit 0, content matches) and
  `printf x > /companions/<name>/file` (nonzero, file unchanged on the
  host).

## Verification plan

1. Write each test above red first and run it to confirm it fails for the
   expected reason.
2. `pytest tests/test_companions.py -q` passes.
3. Targeted suites pass: `pytest tests/test_config.py tests/test_registry.py
   tests/test_isolation.py tests/test_stages.py tests/test_graph.py
   tests/test_dry_run.py -q`.
4. Docker-marked integration test passes when a daemon and the test image are
   available: `pytest tests/test_isolation_integration.py -q -m docker -k
   companion`.
5. Full gate: `pytest tests/ -q -m "not docker"` stays green (baseline before
   this unit: 1696 passed, 1 skipped, 15 deselected).
6. `pytest tests/test_repo_ascii.py -q` passes (ASCII and em-dash guard).
7. Manual dry run on a temp pipeline with a real sibling checkout prints the
   companion block and step ref; the same pipeline with the env var unset
   exits nonzero with a message naming the variable.
8. No companion path appears in `sync_back` or export code: grep the final
   diff for `companions` and confirm every use is mount, key, prompt, config,
   or test code, and that `sync_back.py` is untouched.

## Out of scope

- Writable companions or any sync-back from a companion. The mount is always
  `:ro`, and no copy path into the export exists.
- Companion support on brief, setup, and action steps.
- Per-file or subdirectory companion mounts; the declared path is the mount.
- Auto-discovery of sibling checkouts, globbing under an env root, or
  registering companions without a step opt-in.
- Hashing companion contents or HEAD into the brief digest.
- Companion-specific egress, secrets, env, or caches.
- Windows host paths (`C:\...`); the engine's Docker path handling is POSIX
  and paths containing `:` are rejected.
- Changing `mounts:`, `additional_files:`, or the export/sync-back model.
- Consumer-side planner and review prompt changes. Those remain the durable
  behavioural fix and are tracked outside this plan.

## Sequencing

1. Add `CompanionSpec`, the pipeline and step fields, and their validators;
   add the config tests.
2. Add `engine/companions.py` with resolution, `CompanionSet`, mount flags,
   and the prompt section; add `tests/test_companions.py`.
3. Thread companions through `SandboxExecutionRequest`, the profile key, the
   Docker payload, and the terminal executor; add isolation tests.
4. Thread through `Runtime`, `_step_sandbox`, `_run_command`, `build_context`,
   graph run start, and dry run; add stage, graph, and dry-run tests.
5. Update `docs/pipeline.md`, `docs/authoring.md`, and `CHANGELOG.md`.
6. Add the docker-marked read-only integration test.
7. Run the full non-docker gate and the ASCII guard; hand over for review.

This unit is independent of unit-6 and of `planning-docs/074`. It touches the
same config and isolation modules, so if both land in the same batch, rebase
the later one; there is no semantic conflict.

## Decisions (recorded ready)

1. Companions are read-only host directories, always mounted `:ro`. No
   writable mode, no sync-back, no copy into the export. This is the user's
   requirement and the default for the feature.
2. Companions are declared top-level as `name -> {path, description}` and
   opted into per step by name.
3. Agent, command, and sandbox-action steps may declare companions.
   Host-side built-in actions reject them once the registry is known, through
   `validate_action_companions`, mirroring the existing mounts rule. Brief
   steps are excluded, and a step's `setup:` provision container never
   receives companions.
4. All declared companions resolve at run start and dry run, never at load.
5. Resolution supports `${VAR}` expansion, `~`, absolute, and
   pipeline-relative paths, with strict validation and loud errors.
6. Companions mount at the stable container paths `/companions/<name>`,
   independent of the host checkout location.
7. Companions are a separate `CompanionSet`, not `MountSet` entries, so
   sync-back and cache/state validation cannot treat them as workspace paths.
8. The container-profile key includes the resolved companion set, so pooled
   containers never share a profile with different companion mounts.
9. Agent messages list every opted-in companion with its container path,
   description, and a read-only warning. Command and sandbox-action steps read
   the path directly and get no prompt injection.
10. Dry run resolves and prints companions, checking both the run state dir
    and the isolation state dir, making it a true preflight. Run start prints
    one announcement line per companion.
11. `doctor` and `run-status` do not resolve companions; the preflight signal
    is `--dry-run`. This keeps those commands working without checkouts and is
    documented as a limitation.
12. Docs and changelog describe the feature without consumer names, plan IDs,
    or version-pinned installs.

## Review findings

### Round 1

Reviewer A (structure and coverage) found no Critical or Important issues.
Minor fixes applied:

- `_create_base_export_container` cited 946-968; corrected to 941-961.
- `_run_profile` cited 1006-1050; corrected to 1006-1043.
- Sync-back branch cited 1035-1045; corrected to 1035-1043.
- Basename keying cited `loaders.py:169`; corrected to `:170`.
- The consumer-key Unverified assumption is now explicitly accepted.

Reviewer B (assumptions and blind spots) found:

- Critical: the action-step exclusion claimed "the same exclusion already
  exists for mounts", which is false. Sandbox actions already receive mounts
  through `_step_sandbox` and `_run_command`. Fixed by allowing companions on
  action steps at schema level, adding `validate_action_companions` to reject
  only host-side built-ins once the registry is known, and threading the
  sandbox-action path. Files, design, tests, assumptions, and decisions were
  updated.
- Important: dry run computed only the isolation state dir, so a companion
  overlapping the run state dir would pass dry run and fail at run start.
  Fixed by requiring dry run to compute both directories, mirroring
  `graph.py:165-167`, with two new dry-run tests.
- Minor: `ContainerProfile` was presented as load-bearing though it is unused
  in `src/`. Fixed by stating that `container_profile_key` is the runtime
  guard and the `ContainerProfile` update is consistency-only.
- Minor: state directories were not resolved before containment checks.
  Fixed by requiring `Path.resolve()` for the workspace and both state
  directories, naming `isolation_state_dir` specifically.
- Minor: `doctor` and `run-status` get no companion validation signal. Fixed
  by documenting the limitation and naming `--dry-run` as the preflight in
  the design, docs, and decisions.

Because round 1 returned one Critical and one Important finding, round 2
re-reviews the changed plan.

### Round 2

Both reviewers re-ran the full checklist against the changed plan and found no
Critical or Important issues. Two Minor citation fixes were applied:

- The action-validator call ranges were corrected to `graph.py:96-99` and
  `dryrun.py:62-64`; the previous ranges stopped one line early but pointed at
  the correct validator.
- The Evidence bullet about the agent terminal cited `_run_profile`
  (`isolation.py:1006-1043`), which consumes the mount set, instead of the
  request construction in `SandboxTerminalExecutor.__call__`
  (`agents.py:176-181`). Corrected to the latter.

Reviewer B also noted that nested companion mounts and companion-to-companion
containment are not addressed; Docker handles nested read-only bind mounts, so
this has no consequence for the unit. Because round 2 returned no Critical or
Important findings, the loop stops here. No round 3.
