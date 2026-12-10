# Per-run fanout environment - Plan

> **Status: COMPLETED**

**Goal:** Add an immutable per-run environment mapping to the public fanout API so concurrent meta-orchestrator phases can give each child its own document root and other consumer-specific values without mutating the fabriek process environment.

**Size:** Small.

**Tech stack:** Python 3.12 standard library, pytest, existing fanout process launcher.

## Evidence

- `src/fabriek/api.py:48-62` `ManifestFanoutOptions` exposes `env_file` but no per-run environment mapping.
- `src/fabriek/api.py:196-199` `ManifestFanoutRun.start()` calls `_load_env_file`, which writes into `os.environ`.
- `src/fabriek/api.py:249-251` `_run_worker()` calls `LocalFanoutLauncher.run()` without any per-run environment.
- `src/fabriek/engine/repo_fanout.py:284-310` `build_child_env()` copies `os.environ` and then sets the fanout protocol variables.
- `src/fabriek/engine/repo_fanout.py:435-468` `LocalFanoutLauncher.run()` forwards only the existing process arguments.
- `src/fabriek/engine/repo_fanout.py:471-527` `execute_repos()` builds each child environment through `build_child_env()` at 521 and spawns at 527.
- `tests/test_api.py:148` asserts the current options shape; `:180` covers an unreadable env file; `:348` and `:447` cover concurrent handle close/wait.
- `tests/test_repo_fanout.py:36` imports `build_child_env`; `:297-319` exercises it; `:831` covers concurrent mutators.
- The cited consumer script `fabriek/fanout-orchestrator-api.py:492` is not present in this checkout. This plan fixes the fabriek-side primitive the consumer needs; the consumer script must pass its per-story document root through the new mapping.

## Files

**Create:** none.

**Modify:**

- `src/fabriek/api.py` (options field, validation, worker pass-through).
- `src/fabriek/engine/repo_fanout.py` (reserved-key set, `build_child_env`, launcher, executor).
- `docs/api.md` (per-run environment contract and precedence).
- `brainstorming/meta-orchestrator-migration.md` (per-story document roots through `env`).
- `tests/test_api.py` (concurrent handles, no global mutation, precedence, reserved keys).
- `tests/test_repo_fanout.py` (`build_child_env`, launcher, executor).

**Delete:** none.

**Read:**

- `tests/test_api.py` and `tests/test_repo_fanout.py` for fixture seams.
- `docs/api.md` and the migration guide section 6.
- `src/fabriek/engine/fanout.py` for the protocol environment constants.
- `pyproject.toml` for test commands.

## Design

1. **Add `env` to the public options.** `ManifestFanoutOptions.env: Mapping[str, str] | None = None` is appended last, after `fanout_id`, so every existing positional constructor keeps its current meaning. A frozen dataclass cannot deep-freeze a mapping, so `__post_init__` rejects non-string keys or values, rejects reserved protocol names, and stores `MappingProxyType(dict(self.env))`; an empty mapping normalizes to `None`. A test constructs every field positionally through `fanout_id` and then `env`.

2. **Reserve the fanout protocol variables.** Define `RESERVED_CHILD_ENV` in `repo_fanout.py` as the set of `TOKEN_ENV`, `PARENT_TOKEN_ENV`, `RUNS_ENV`, `FANOUT_ID_ENV`, `FANOUT_LANDING_ENV`, `FANOUT_AUTO_OPEN_ENV`, `FANOUT_REPO_ENV`, `FANOUT_REPO_ID_ENV`, `FANOUT_BRANCH_ENV`, and `FANOUT_SLUG_ENV`. The API rejects an `env` mapping that names any of them. `build_child_env` rejects them again at the process boundary with `RepoFanoutUsageError`, so a direct engine caller cannot bypass the contract.

3. **Apply the mapping to the child, not the process.** `build_child_env(..., extra_env: Mapping[str, str] | None = None)` starts from `{**os.environ}`, applies `extra_env`, then pops and sets the protocol variables. The protocol assignments happen last, so they always win. The function never writes `os.environ` and never mutates `extra_env`.

4. **Thread the mapping through the launcher.** `LocalFanoutLauncher.run(..., extra_env=None)` and `execute_repos(..., extra_env=None)` accept the mapping and pass it to `build_child_env`. Existing callers keep the current behavior because the default is `None`.

5. **Thread the mapping through the public handle.** `ManifestFanoutRun` stores `self._extra_env = options.env` and `_run_worker()` passes `extra_env=self._extra_env` to `launcher.run()`. The child environment is built independently for each repo, so two concurrent handles cannot merge their mappings.

6. **Keep `env_file` compatibility.** `env_file` still loads into the process environment before the run, as today. A per-run `env` value overrides an inherited value for that run's children. Two concurrent handles with different `env_file` values remain unsafe; the migration guide names `env` as the supported isolation path.

7. **Update the consumer guidance.** Section 6 of the migration guide already requires one temporary docs root per story and rejects a shared root with per-story links; keep that root model. Replace only its three-option workaround list with the supported in-process path: each phase passes its root through `ManifestFanoutOptions.env`, for example the consumer's docs-directory variable. State that `env` values are passed verbatim to child processes only, are not consulted by manifest `${VAR}` expansion, and path values must be absolute because each child runs with its repo root as cwd. The guide also requires every task path to resolve inside its own root.

8. **Rejected alternatives.** A shared docs root with per-story links is rejected because a task can resolve through the common path and read another story's plans. Mutating `os.environ` before each phase is rejected because concurrent phases race. A per-child env file is rejected because it changes the manifest and file-loading contract. Silently ignoring reserved keys is rejected because it hides a protocol conflict.

## Concurrency model

**Actors:** the caller thread constructing a handle, one worker thread per handle, and the child processes. The history server and page readers do not read this mapping.

**Shared state:** none is added. `options.env` is immutable after construction; every `build_child_env` call receives a read-only mapping and returns a new dictionary. The new `env` path reads but never writes `os.environ`. The retained `env_file` path still writes `os.environ` through `_load_env_file` (`src/fabriek/api.py:196-199`), so the isolation claim below holds only when no concurrent handle uses `env_file`.

**Invariants:**

- Two handles with different `env` mappings never see each other's values when neither handle uses `env_file`.
- The fanout protocol variables always take precedence over `env`.
- A reserved key in `env` is rejected before any child starts.
- `build_child_env` never mutates `os.environ` or the caller's mapping.
- A child's environment is a copy; changing it cannot affect another child.
- An entry task inherits the repo child's environment through `_child_env` (`src/fabriek/engine/fanout.py:637`, used at `:940`), so the per-run value reaches entry grandchildren.

**TLA+:** N/A. This unit adds no shared mutable state, lock, or state machine; the mapping is immutable per handle and copied per child. The retained `env_file` process-global write is an accepted limitation documented in Assumptions, not a new concurrency mechanism.

## Dead code to remove

None. No function is replaced or deleted.

## Assumptions

**Verified:**

- `ManifestFanoutOptions` has no `env` field and `_load_env_file` mutates `os.environ` (`src/fabriek/api.py:48-62`, `196-199`).
- `build_child_env` copies `os.environ` and sets protocol variables (`src/fabriek/engine/repo_fanout.py:284-310`).
- `execute_repos` calls `build_child_env` at `src/fabriek/engine/repo_fanout.py:521`.
- `_child_env` copies the repo child environment for entry children (`src/fabriek/engine/fanout.py:637`, used at `:940`).
- `load_manifest` expands `${VAR}` from `os.environ` before children are spawned (`src/fabriek/engine/repo_fanout.py:196,216-220`).
- Each repo child runs with `cwd=repo.path` (`src/fabriek/engine/repo_fanout.py:528`), so relative document roots resolve per repo.
- Docs builds use the `docs` extra: `uv run --frozen --extra docs mkdocs build --strict` (`pyproject.toml:94-96`).
- Existing env-file and concurrency tests are at `tests/test_api.py:148,180,348,447` and `tests/test_repo_fanout.py:297-319,831`. The wait-plus-close case is `tests/test_api.py:348`; the concurrent-close case is `:447`.

**Unverified:**

- The consumer script's exact line and document-root variable are outside this checkout. The consumer must use the new `env` mapping; its script is not changed by this plan.

**Accepted:**

- `env_file` remains process-global. Concurrent handles with different env files are unsupported; per-run `env` isolates children only when no concurrent handle uses a different env_file. Old-style env_file handles need a separate process.
- The public API adds one optional field; no existing callers change.

## Tests

**`tests/test_api.py`:**

- `test_per_run_env_reaches_only_its_own_children`: start two handles with different values for a child-visible variable; each child prints its value; assert each handle sees its own and neither sees the other's.
- `test_per_run_env_does_not_mutate_process_environment`: snapshot `os.environ` before and after start/wait; assert the key is absent or unchanged.
- `test_per_run_env_overrides_inherited_value_but_not_protocol`: set an inherited value, pass a different `env` value, and attempt a reserved key; assert the child sees the per-run value and the reserved key is rejected.
- `test_manifest_fanout_options_reject_reserved_env_keys`: construct options with `FABRIEK_FANOUT_ID`; assert `ValueError`.
- `test_manifest_fanout_options_store_env_read_only`: pass a dict, mutate the original, assert the options mapping did not change, and assert assignment through `options.env` raises `TypeError`.
- `test_manifest_fanout_options_default_env_is_none`: construct without `env`; assert `options.env is None`.
- `test_manifest_fanout_options_reject_non_string_env`: reject non-string keys and values with `ValueError`.
- `test_manifest_fanout_options_normalize_empty_env`: an empty mapping becomes `None`.
- `test_manifest_fanout_options_positional_construction_through_fanout_id`: build options positionally through `fanout_id`; assert the mapping and fields are intact.
- `test_per_run_env_reaches_entry_grandchild`: with a real repo child whose entry prints the value, assert the entry grandchild inherits the per-run value through `_child_env`.

**`tests/test_repo_fanout.py`:**

- `test_build_child_env_applies_extra_env`: assert the extra value is present and `os.environ` is unchanged.
- `test_build_child_env_rejects_reserved_extra_env`: assert `RepoFanoutUsageError`.
- `test_execute_repos_passes_extra_env`: a fake child prints the value; assert it reached the child.
- `test_local_launcher_forwards_extra_env`: assert the launcher passes the mapping to `execute_repos`.

## Verification plan

1. Run `uv run --frozen --extra dev python -m pytest -q tests/test_api.py tests/test_repo_fanout.py`.
2. Run `uv run --frozen --extra dev python -m pytest -q -m "not docker"`.
3. Run `uv run --frozen --extra dev python -m pytest -q tests/test_repo_ascii.py`.
4. Run a manual two-handle probe with different document-root values and confirm each child sees its own root.
5. Run `uv run --frozen --extra docs mkdocs build --strict` after `docs/api.md` changes.
6. Confirm `git diff --check` and no em dash.

## Out of scope

- Changing `env_file` loading or precedence.
- A per-child env file or a new manifest field.
- The consumer script's docs copy, QA, publish, worktree, or audit code.
- Secret management or authentication.
- A shared docs root or symlink layout.

## Sequencing

1. Add `RESERVED_CHILD_ENV` and the `build_child_env` `extra_env` path.
2. Add `extra_env` to the launcher and executor.
3. Add `ManifestFanoutOptions.env` validation and worker pass-through.
4. Add the focused API and engine tests.
5. Update `docs/api.md` and the migration guide section 6.
6. Run the focused and full verification.

## Decisions (recorded ready)

1. The per-run mapping is public and optional; existing callers are unchanged.
2. The mapping is immutable after options construction.
3. Protocol variables are reserved and rejected, not silently ignored.
4. The mapping applies only to child processes; fabriek's own process environment is not changed.
5. `env_file` remains the shared compatibility path; per-run `env` is the concurrent isolation path.
6. The migration guide uses one docs root per story, not a shared root with links.
7. No new route, page, manifest field, or service is added.
8. TLA+ is N/A because the unit adds no shared mutable state.

## Review findings (recorded ready)

- Concurrency: no shared mutable state; TLA+ N/A with the evidence above.
- Structure/coverage: two Important and three Minor findings applied. `env` is appended last so positional construction is unchanged; migration-guide section 6 keeps its per-story root model and replaces only the workaround list; tests cover non-string keys/values, empty normalization, default `None`, read-only mapping, positional construction, and exact `RepoFanoutUsageError`; the `os.environ` claim is qualified; test citations are corrected.
- Assumptions/blind spots: four Important and three Minor findings applied. Entry-grandchild inheritance via `_child_env` is verified and tested; manifest `${VAR}` expansion, absolute path guidance, and `env_file` isolation limits are documented; the docs build uses the `docs` extra; the analysis-doc `base_env` sketch is accepted as a non-blocking follow-up.
- Review loop: one round complete; no Critical findings; all Important and Minor findings applied or explicitly accepted.
