# Upgrade version argument and pin removal - Plan

> **Status: APPROVED**

**Goal:** Let `fabriek upgrade` install a named exact engine version, and remove the engine pin (`.engine-version`) everywhere because it was a declaration that doctor compared against the installed version, never something that selected which engine ran.

**Size:** Medium. One optional positional argument in `upgrade.py`, removal of the pin write from `init.py` and `upgrade.py`, removal of the doctor pin check, removal of the pin from the host-boundary tooling set and the release guard, deletion of the repo's pin file, six test files updated, four docs and the README updated. No new module and no migration.

**Tech stack:** Python 3.12 (`argparse`, `subprocess` driving pipx, `fabriek.core.profiles.parse_version`), pytest with real stub executables on PATH, Markdown docs.

## Evidence

- `src/fabriek/engine/onboarding/upgrade.py` defines `_upgrade_parser()` with the optional positional `VERSION` and `run_upgrade(argv, *, env=None)`. It validates a supplied version with `parse_version` before resolving pipx, builds `fabriek==VERSION` when one is named, keeps `--force` and `--pip-args=--pre`, reads the installed version from `fabriek --version`, and rejects a requested-versus-installed mismatch. It no longer writes a pin.
- `src/fabriek/engine/onboarding/init.py` wrote `fabriek/.engine-version` in `_write` and passed `installed` down from `run_init`. `_installed_version()` remains because `load_profile` needs the installed version for profile `engine_min` substitution.
- `src/fabriek/engine/onboarding/checks.py` had a pin block: a missing pin file was hard, and `pin == installed` was hard. The pin-latest check had already been removed. `FIX_UPGRADE` had no readers after both pin checks were deleted.
- `src/fabriek/engine/hostboundary.py` listed `fabriek/.engine-version` in `TOOLING_FILE_NAMES`, so it was covered by the tooling-integrity check and excluded from the loop commit pathspec. It was the only entry in that tuple.
- `tools/release_guard.py` had `REPAIR_FILES = RELEASE_FILES | {"fabriek/.engine-version"}` and a repair-PR validation that the pin matched the restored version.
- The repo carried `fabriek/.engine-version` at `2.0.0a1` (with an uncommitted local change to `0.10.2` at removal time). Nothing in the run path selects an engine by the pin; the binary on PATH runs.
- Plan 055 designed the pin for a generated trigger script that ran `doctor --fast` and auto-upgraded once. `ls src/fabriek/engine/onboarding/templates/` shows only `dev.agent.md`, `qa.agent.md`, `review.agent.md`, and `env.example`; no trigger script ships.
- Live probe on 2026-12-07: `pipx run --spec "fabriek==1.2.1" fabriek --version` printed `fabriek 1.2.1` while the global install stayed at `2.0.0a1`. The first run downloads about 49 MB; pipx caches the environment for up to 14 days. This is the documented route for running a version different from the global install.
- `docs/specs/2026-11-03-consumer-onboarding-design.md` records the old pin design. It is a historical design record, not current user documentation, and is left untouched.

## Files

**Create:** none.

**Modify:**

- `src/fabriek/engine/onboarding/upgrade.py` - optional positional `VERSION`, pre-pipx validation, exact requirement, requested-versus-installed comparison, no pin write, output `installed fabriek {version}`.
- `src/fabriek/engine/onboarding/init.py` - remove the `.engine-version` write and `_write`'s `installed` parameter.
- `src/fabriek/engine/onboarding/checks.py` - remove the pin check block and `FIX_UPGRADE`.
- `src/fabriek/engine/hostboundary.py` - remove `TOOLING_FILE_NAMES` and its use.
- `tools/release_guard.py` - `REPAIR_FILES = RELEASE_FILES`, remove the pin validation block, and narrow the subset error message.
- `src/fabriek/engine/cli.py` - top-level help line matches the parser description exactly.
- `tests/test_055_upgrade.py` - no pin assertions; exact version, rejection before pipx, mismatch.
- `tests/test_055_doctor.py` - no pin helper or pin tests; a no-pin-check assertion.
- `tests/test_055_init.py` - init leaves no `.engine-version`.
- `tests/test_hostboundary.py` - the pin is not a tooling path.
- `tests/test_release_guard.py` - repair fixtures no longer write a pin; a repair PR that changes one fails.
- `docs/setup.md`, `docs/cli.md`, `docs/authoring.md`, `README.md` - remove pin wording, keep both upgrade forms, add the `pipx run --spec` route to the README.
- `planning-docs/088-upgrade-version-argument-and-pin-policy.md` - this plan, rewritten to the removal scope.

**Delete:**

- `fabriek/.engine-version` - the repo pin file.

**Read (context only):**

- `src/fabriek/core/profiles/__init__.py` - `parse_version` grammar and tuple comparison.
- `planning-docs/087-release-guard.md` - plan and sequencing conventions.
- `docs/specs/2026-11-03-consumer-onboarding-design.md` - historical record, not edited.

## Design

1. **Argument shape.** `fabriek upgrade` keeps one optional positional `VERSION`. With no argument it installs the latest release; with an argument it installs exactly that version. `--version` is not reused because it already prints the CLI version. Pip specifiers (`>=`, `~=`) are rejected because `parse_version` defines the engine's exact version grammar.

2. **Validate before touching pipx.** A supplied version is parsed before resolving pipx or spawning a subprocess. A malformed value exits 1 with `error: unparseable version "X"; expected X.Y.Z or X.Y.Z[a|b|rcN]`. This runs before the pipx-presence check, so a typo is reported even on a host without pipx.

3. **Exact requirement, unconditional `--pre`.** The requirement is `fabriek` or `fabriek==VERSION`. `--force` and `--pip-args=--pre` stay unconditional; `--pre` is inert for an exact final version and required for the latest path because the release process yanks superseded releases.

4. **Verify the installed version matches the request.** After install, the command reads `fabriek --version` and compares parsed tuples with the request. On mismatch it exits 1, names both versions, and writes nothing. This catches a shadowed `fabriek` earlier on PATH instead of silently accepting a different engine.

5. **Remove the pin write from upgrade.** `run_upgrade` takes no `workspace` parameter, creates no directory, writes no file, and prints `installed fabriek {version}`. Rejected keeping the pin and only stopping the doctor gate: then `init` and `upgrade` would keep writing a file with no consumer, and the release guard would keep enforcing it.

6. **Remove the pin write from init.** `init` no longer writes `.engine-version`, and `_write` loses its `installed` parameter. `_render` and `run_init` keep the installed version for profile substitution and `engine_min`.

7. **Remove the doctor pin check.** Delete the missing-pin and equality checks and the now-unused `FIX_UPGRADE` constant. `doctor` keeps the informational line when a newer release exists; that line is advisory and never affects the exit code. `HostProbes.latest_release` and its helpers stay because the notice uses them.

8. **Remove the pin from the tooling boundary.** `TOOLING_FILE_NAMES` existed only for the pin, so it goes, along with its candidate entry in `tooling_rel_paths`. The pin is no longer treated as a tooling path because it no longer exists.

9. **Remove the pin from the release guard.** `REPAIR_FILES` becomes `RELEASE_FILES`, the repair validator no longer reads the pin, and a repair PR that changes `fabriek/.engine-version` fails as an unexpected changed file.

10. **Delete the repo pin file.** `git rm fabriek/.engine-version`. The local uncommitted value is irrelevant because the file is removed.

11. **Document the per-version route.** README gains a "Running a specific version" section using `pipx run --spec "fabriek==<version>" fabriek ...`, with `<version>` rather than a concrete release so the docs never pin an obsolete version. `docs/cli.md` mentions the same route in the upgrade section.

## Dead code to remove

The removal surface was swept before deletion. `grep -rn "engine-version\|engine_version\|TOOLING_FILE_NAMES\|FIX_UPGRADE\|_pin(" src tests tools docs README.md` found only the locations below, plus the historical spec (left untouched). Removed:

- `src/fabriek/engine/onboarding/checks.py` - the pin block (missing file and equality check) and `FIX_UPGRADE`.
- `src/fabriek/engine/hostboundary.py` - `TOOLING_FILE_NAMES` and its entry in `tooling_rel_paths`.
- `tools/release_guard.py` - the pin entry in `REPAIR_FILES`, the pin validation block, and the pin name in the subset error message.
- `fabriek/.engine-version` - the file.
- `tests/test_055_doctor.py` - the `_pin` helper, every `_pin(...)` call, and the pin-mismatch test.
- `tests/test_055_init.py` - the pin assertion and the now-unused `importlib.metadata` import.
- `tests/test_hostboundary.py` - the pin from the expected rel list; the pin-is-tooling test inverted.
- `tests/test_release_guard.py` - the pin writes in the repair fixtures and tests; the pin-mismatch test replaced by a pin-change-fails test.

## Assumptions

**Verified:**

- `parse_version` accepts exactly `X.Y.Z` and `X.Y.Z[a|b|rcN]` (`src/fabriek/core/profiles/__init__.py`).
- pipx 1.17.2 accepts a package spec and passes it to the backend; `--force` and `--pip-args` are supported (`pipx install --help` on this host).
- Nothing in the run path selects an engine by the pin; the binary on PATH runs.
- `pipx run --spec "fabriek==1.2.1" fabriek --version` runs that exact version in a temporary cached environment (live probe).
- No test, script, workflow, or QA fixture reads the pin outside the locations listed under Dead code.

**Unverified:**

- An end-to-end `pipx install --force "fabriek==<version>"` for an arbitrary old version was not run; the stub tests prove argv construction, and the pipx `run --spec` probe proves exact-version resolution. A final upgrade run against the already-installed version is safe but side-effecting.

## Tests

`tests/test_055_upgrade.py`:

- Existing latest-install, pre-release, failure, and missing-pipx tests, with no pin assertions.
- `test_upgrade_installs_latest_without_pin` - asserts the pipx argv and no `.engine-version`.
- `test_upgrade_leaves_existing_pin_untouched` - a pre-existing pin keeps its bytes.
- `test_upgrade_with_version_installs_that_version` - argv ends `fabriek==0.10.2`, output `installed fabriek 0.10.2`.
- `test_upgrade_rejects_unparseable_version_before_pipx` - no pipx on PATH; the parse error wins and no install is attempted.
- `test_upgrade_requested_version_mismatch_is_loud` - names both versions, writes nothing.

`tests/test_055_doctor.py`:

- `test_collect_checks_emits_no_pin_check` - no check is named `pin`.
- The release-notice tests (behind-latest info, JSON omission, unreachable index, missing installed version) keep passing without a pin file.

`tests/test_055_init.py`:

- `test_python_init_renders_loadable_pipeline` asserts `.engine-version` is absent.

`tests/test_hostboundary.py`:

- The expected rel list has no pin, and `test_engine_pin_is_not_tooling` asserts the pin is absent.

`tests/test_release_guard.py`:

- `test_repair_engine_pin_change_fails` - a repair PR that adds the pin fails as an unexpected changed file.

`tests/test_cli.py` needs no edit; the top-help drift test compares the parser description with the help line.

## Verification plan

1. `python -m pytest tests/test_055_upgrade.py tests/test_055_doctor.py tests/test_055_init.py tests/test_hostboundary.py tests/test_release_guard.py tests/test_cli.py -q`
2. `python -m pytest tests/ -m "not docker" -q`
3. `python -m pytest tests/test_repo_ascii.py -q`
4. `python -m fabriek upgrade --help` shows `[VERSION]` and the latest-or-named description.
5. `grep -rn "engine-version\|TOOLING_FILE_NAMES\|FIX_UPGRADE" src tests tools` returns no live references.

## Out of scope

- A launcher or dispatcher that selects an engine per branch or per PR. `pipx run --spec` is documented as the interim route.
- Migrating or deleting consumer pins outside this repo. Consumers delete their own `fabriek/.engine-version` when they upgrade.
- A stable/beta channel switch, yanked-release filtering, or any other change to `latest_release`.
- Profile `engine_min` enforcement. It stays.
- Editing `CHANGELOG.md`; release sections are generated by the release tooling.
- Rewriting the historical design record under `docs/specs/`.

## Sequencing

1. Work on `feat/upgrate-specific-version` from the existing PR branch; the version-argument commit is already on it.
2. Rewrite the upgrade tests first (no pin, new output), then remove the pin write from `upgrade.py` until green.
3. Update the init test, then remove the pin write and `_write`'s `installed` parameter until green.
4. Add the no-pin-check doctor test, remove the `_pin` helper and calls, then delete the pin block and `FIX_UPGRADE` until green.
5. Invert the host-boundary test, then remove `TOOLING_FILE_NAMES` until green.
6. Add the repair-pin-change test, then update `REPAIR_FILES` and remove the validation until green.
7. Update the help line, docs, README, and this plan. Delete `fabriek/.engine-version`.
8. Run the focused tests, the non-Docker suite, and the ASCII guard. Commit, push, and update PR #31. Do not merge without an explicit instruction from the user.

## Decisions (recorded ready)

1. `fabriek upgrade` takes one optional positional `VERSION`; no argument means latest.
2. A supplied version must pass `parse_version` before any pipx lookup or subprocess.
3. A supplied version becomes the exact requirement `fabriek==VERSION`; `--force` and `--pip-args=--pre` stay unconditional.
4. A requested-versus-installed mismatch exits 1, names both versions, and writes nothing.
5. The engine pin is removed entirely: no write in `init`, no write in `upgrade`, no doctor check, no tooling-boundary entry, no release-guard enforcement, and the repo file is deleted.
6. Any version may be installed; `doctor` only prints an informational line when a newer release exists.
7. `pipx run --spec "fabriek==<version>" fabriek ...` is the documented way to run a version different from the global install.
8. Consumer pins are not migrated by this unit; consumers delete their own pin file.
9. `CHANGELOG.md` is not edited by this unit.

## Review findings (recorded ready)

The original scope (keep the pin, drop only the pin-latest gate, add the version argument) passed a three-round review: two Important findings were fixed (a `None` installed version crashing the notice helper; missing tests for an unreachable index and for the `None` guard), one Minor was fixed inline in round 3, and the assumptions reviewer reported clean. That record is in the PR history.

After that review the user changed the scope: remove the pin entirely because it does not select a version, and document `pipx run --spec` instead. The removal scope above was not re-reviewed; it was directed by the user and implemented directly. No finding from the original review is open against the current scope except the pin-retention decisions, which the user overrode.

## Superseded scope note

The plan title and path still say "pin policy" because the plan number is already referenced by the PR. The body above is the current scope: the pin is removed, not kept.
