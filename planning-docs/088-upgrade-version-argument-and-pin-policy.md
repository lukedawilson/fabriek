# Upgrade version argument and pin policy - Plan

> **Status: APPROVED**

**Goal:** Let `fabriek upgrade` install a named exact engine version, and stop treating an older pinned version as a doctor failure while keeping one informational line when a newer release exists.

**Size:** Small. One optional positional argument and one post-install comparison in `upgrade.py`, one deleted check block in `checks.py`, one informational print in `doctor.py`, three new upgrade tests, four new doctor tests, and four doc or help edits. No new module, no migration, no new external interface beyond the optional argument.

**Tech stack:** Python 3.12 (`argparse`, `subprocess` driving pipx, `fabriek.core.profiles.parse_version`), pytest with real stub executables on PATH, Markdown docs.

## Evidence

- `src/fabriek/engine/onboarding/upgrade.py:27-32` defines `_upgrade_parser()` with only `prog` and `description`; it accepts no arguments. `run_upgrade` at `:35-84` parses argv at `:37`, requires pipx on PATH at `:40-44`, and runs exactly `[pipx, "install", "--force", "--pip-args=--pre", "fabriek"]` at `:50-52`. It reads the installed version from `fabriek --version` at `:58-69`, parses the last whitespace token at `:71-78`, then writes `fabriek/.engine-version` verbatim at `:80-82`.
- `tests/test_055_upgrade.py:41-56` asserts the pipx argv is exactly `install --force --pip-args=--pre fabriek` and that an empty argv installs latest. All upgrade tests use real stub executables on PATH (`_make_stub`, `_env_with`, `_stub_env` at `:18-38`); no network and no mock of the upgrade logic. The existing suite already covers pipx failure, version-read failure, unparseable `--version` output, and missing pipx at `:92-143`.
- `src/fabriek/engine/onboarding/checks.py:284-310` is the pin block. A missing pin file is hard at `:290-292`; `pin == installed` is hard at `:294-297`; `probes.latest_release()` runs at `:298`; an unreachable index passes at `:299-301`; and `pin < latest` is hard at `:302-310` with the message `pin {pin} is behind latest release {latest}`. The `fast` flag does not skip this block; `fast` is read only at `:349` and `:391`.
- Live probe on 2026-12-07: this repo has `fabriek/.engine-version` = `2.0.0a1`, the pipx install is `2.0.0a1`, and `pipx list --short` agrees, so the equality check passes. PyPI's JSON index advertises `2.0.0a1` and `2.0.0rc1` among other releases, and `latest_release()` returns `2.0.0rc1`. `fabriek doctor --fast` exits 1 with exactly:
  ```
  HARD: pin-latest: pin 2.0.0a1 is behind latest release 2.0.0rc1
    fix: run fabriek upgrade
  ```
  A deliberate pin to any older release therefore fails every doctor run today.
- `src/fabriek/engine/onboarding/doctor.py:34-42` prints only non-pass checks in severity order hard, warn, action. `run_doctor` at `:68-107` calls `collect_checks` at `:97`, prints JSON at `:100-101`, otherwise prints failures and optional fixes at `:102-105`, and returns 1 only when a hard check fails at `:106-107`. The module docstring at `:1-5` states the hard-only exit contract.
- `src/fabriek/core/profiles/__init__.py:33` defines the only accepted version grammar: `^(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?$`. `parse_version` at `:70-82` returns a five-tuple `(major, minor, patch, rank, num)` with rank a=0, b=1, rc=2, final=3, and raises `ProfileError` otherwise. Dev releases, local versions, and a `v` prefix are not accepted.
- pipx 1.17.2 on this host documents `package_spec [package_spec ...]` and says "Package specs are passed to the selected backend"; `--force` and `--pip-args` are supported flags. An exact requirement such as `fabriek==2.0.0a1` is therefore passed through to the installer unchanged.
- The original reason for the check is gone. Plan 055 designed `pin-latest` for a generated trigger script that ran `doctor --fast` and auto-upgraded once. `ls src/fabriek/engine/onboarding/templates/` shows only `dev.agent.md`, `qa.agent.md`, `review.agent.md`, and `env.example`; no trigger script ships. A `build/lib/agentic_dev_loop/` copy is stale build output, not source.
- No test references `pin-latest` by name. `grep` across `src/`, `tests/`, `tools/`, `docs/`, and the workflows finds `latest_release` only in `checks.py` and in `FakeProbes` in `tests/test_055_doctor.py:47-48`; no script, QA fixture, or CI job calls it.
- Current docs that state the old policy: `docs/setup.md:134-140` lists "the pin is not behind the latest release" as a hard check and says the pin-vs-latest check stays in `--fast`; `docs/setup.md:142-145`, `docs/cli.md:265-269`, `docs/authoring.md:28-33`, and the top help line at `src/fabriek/engine/cli.py:55` all describe `upgrade` as installing only the latest release. `README.md:37-38` says only that `upgrade` converges the install and the pin, so it needs no edit.
- `docs/specs/2026-11-03-consumer-onboarding-design.md:200,215,223` records the old hard-check and auto-upgrade design. It is a historical design record, not current user documentation, and is left untouched.

## Files

**Create:**

- `planning-docs/088-upgrade-version-argument-and-pin-policy.md` - this plan.

**Modify:**

- `src/fabriek/engine/onboarding/upgrade.py` - add the optional positional `VERSION`, validate it before resolving pipx, build `fabriek==VERSION` when supplied, keep `--pip-args=--pre` unconditionally, and fail loudly without writing the pin when the installed version differs from the requested one. Update the module docstring.
- `src/fabriek/engine/onboarding/checks.py` - delete the `pin-latest` check block at `:298-310`. The pin equality check at `:294-297` and the rest of the function are unchanged. `HostProbes.latest_release`, `_parseable`, `PYPI_URL`, and the `urllib` and `json` imports stay because `doctor.py` still uses the probe.
- `src/fabriek/engine/onboarding/doctor.py` - import `parse_version`, add `_print_release_notice(installed, probes)`, and call it in the human-output branch after `_print_failures` and before `_run_fixes`. Update the module docstring to mention the informational line and that it never affects the exit code.
- `src/fabriek/engine/cli.py` - update the top-level help line for `upgrade` at `:55` to name both forms.
- `tests/test_055_upgrade.py` - add three tests: exact version installs that version, an unparseable version fails before pipx runs, and a requested-versus-installed mismatch fails without writing the pin. Existing tests stay unchanged.
- `tests/test_055_doctor.py` - add four tests: a pin behind the latest release exits 0 and prints one `info:` line with both versions and no `HARD` or `WARN`; `--json` omits the release notice; an unreachable index prints no notice; and `_print_release_notice(None, ...)` completes without output. Existing tests stay unchanged.
- `docs/setup.md` - remove the pin-latest hard item at `:135`, rewrite the `--fast` sentence at `:139-140`, and document the version form and the informational notice at `:142-145`.
- `docs/cli.md` - show `fabriek upgrade VERSION` in the upgrade block at `:265-269` and state that an older pin is not a failure.
- `docs/authoring.md` - update the upgrade sentence at `:28-33` to mention the optional version and the informational notice.

**Delete:** none.

**Read (context only):**

- `src/fabriek/core/profiles/__init__.py` - `parse_version` grammar and tuple comparison.
- `tests/test_cli.py` - `TOP_HELP_COMMANDS` at `:495` and `SUBCOMMAND_PARSERS` at `:506`; both check command names and parser importability, not help wording.
- `planning-docs/087-release-guard.md` - plan section and sequencing conventions.
- `docs/specs/2026-11-03-consumer-onboarding-design.md` - historical design record, not edited.

This unit touches only `src/`, `tests/`, `docs/`, and `planning-docs/`, so it contains no tooling-path changes and needs no separate human commit.

## Design

1. **Argument shape.** Add one optional positional argument to `_upgrade_parser`: `parser.add_argument("version", nargs="?", metavar="VERSION", help="engine version to install (default: latest release)")`. `fabriek upgrade` behaves exactly as today and installs the latest release. `fabriek upgrade 2.0.0a1` installs exactly `2.0.0a1`. Rejected `--version`: the top-level CLI already uses `fabriek --version` to print its own version, and reusing the name inside a subcommand invites confusion. Rejected pip specifiers such as `>=` or `~=`: the pin model stores one exact engine version and `parse_version` validates that grammar, so accepting a range would create pins the rest of the engine cannot interpret.

2. **Validate before touching pipx.** If a version is supplied, call `parse_version` before resolving pipx or spawning any subprocess. On `ProfileError`, print `error: unparseable version "X"; expected X.Y.Z or X.Y.Z[a|b|rcN]` to stderr and return 1. Bad input must fail before an install attempt, so a typo cannot start a network install or leave the host and pin in different states. Rejected relying on pipx or pip to reject the requirement: that costs a network round trip and produces an installer-specific error instead of the engine's own grammar. Validation also runs before the pipx-presence check, so a malformed argument is reported even on a host without pipx.

3. **Exact requirement, unchanged `--pre`.** Build `requirement = "fabriek" if args.version is None else f"fabriek=={args.version}"` and pass it in the existing pipx argv, keeping `--force` and `--pip-args=--pre` unconditionally. `--pre` is inert for an exact final version and still required for the latest path because the release process yanks superseded releases and the newest release can be a pre-release. Rejected making `--pre` conditional: two command shapes to test for no behavioural gain, and the existing comment at `upgrade.py:46-49` already explains why it must stay.

4. **Verify the installed version matches the request.** Keep the existing `fabriek --version` read and `parse_version` call. When a version was requested, compare `parse_version(installed)` with `parse_version(requested)` as tuples, not raw strings, so `rc01` and `rc1` compare equal. On mismatch, print an error naming both versions, do not create or write `fabriek/.engine-version`, and return 1. Rationale: `_resolve("fabriek", env)` finds the first `fabriek` on PATH, which can be a pip-installed or shadowed copy rather than the executable pipx just installed. Writing the pin from a different binary would silently pin the wrong engine, which the repository's no-silent-fallback rule forbids. Rejected trusting pipx's exit code alone: it proves an install succeeded, not that the version the user asked for is the one that will run.

5. **Remove the pin-latest check.** Delete `checks.py:298-310` entirely. Keep the `pin == installed` hard check at `:294-297`. Any published version is a legitimate pin: freshness is not correctness, and a deliberate pin must not fail a gate. The user explicitly rejected a warning, so no `_warn` is added and the notice is not modelled as a non-ok `Check` (it is not a failure). The unreachable-index branch at `:299-301` goes with the block; a network failure now produces no output rather than a passing placeholder check. Rejected keeping a warn-severity check: warnings are still noise on every run for a legitimate choice.

6. **One informational release line in doctor.** In the human-output branch of `run_doctor`, after `_print_failures` and before `_run_fixes`, call `_print_release_notice(installed, probes)`. The helper returns silently when `installed` is falsy or when `probes.latest_release()` is `None`, and otherwise compares `parse_version(installed) < parse_version(latest)` inside a `ProfileError` guard. When the installed version is older, print exactly one line: `info: a newer fabriek release is available: {latest} (installed {installed}); run fabriek upgrade`. The notice compares the installed version; whenever the pin check passes, `pin == installed`, so this is the pinned version too. The exit code stays 0. `--json` output remains the bare list of `Check` dictionaries and omits the notice, preserving the existing machine contract; the notice is human-facing. The network probe stays in `HostProbes`, so no probe code or imports become dead. Rejected printing from `collect_checks`: that function returns checks, and an advisory message is not a check result. Rejected a `latest` field in the JSON payload: it changes the documented shape for an advisory line.

7. **Docs and help describe the policy.** The top-level help and all three docs gain the `fabriek upgrade [VERSION]` form. `docs/setup.md` drops the pin-latest hard item, says any version is a valid pin, and describes the `info:` line as non-failing. `docs/cli.md` and `docs/authoring.md` state that an older pinned version is not a failure and that doctor only notes a newer release. The historical spec under `docs/specs/` is not rewritten.

## Dead code to remove

The only removed machinery is the `pin-latest` check block. Before deleting it, run the sibling sweep again against the implementation worktree: `grep -rn "pin-latest\|latest_release\|PYPI_URL\|_parseable" src tests tools docs .github fabriek` and `grep -rn "release=" tests`. Confirm that no source, test, script, QA fixture, workflow, or doc reads the check or its passing placeholder. Then remove:

- `src/fabriek/engine/onboarding/checks.py:298-310` - the `latest = probes.latest_release()` block, including the unreachable-index placeholder at `:299-301` and the `pin < latest` hard check at `:302-310`.
- `docs/setup.md:135` - the words "the pin is not behind the latest release" from the hard-check list.
- `docs/setup.md:139-140` - the clause "the pin-vs-latest check stays in"; replace it with the informational-notice sentence.

Do not remove `HostProbes.latest_release` (`checks.py:78-91`), `_parseable` (`:169-174`), `PYPI_URL` (`:31`), or the `json` and `urllib.request` imports: `doctor.py` uses the probe for the new notice. Do not remove `FakeProbes.release` (`tests/test_055_doctor.py:25`; its `latest_release` method at `:47-48` reads it): the new notice test uses it. Do not edit `docs/specs/2026-11-03-consumer-onboarding-design.md`; it is a historical record. The stale `build/lib/agentic_dev_loop/` tree is not source and is not part of this unit.

## Assumptions

**Verified:**

- `parse_version` accepts exactly `X.Y.Z` and `X.Y.Z[a|b|rcN]` and returns a comparable five-tuple (`src/fabriek/core/profiles/__init__.py:33,70-82`).
- pipx 1.17.2 accepts a package spec and passes it to the backend; `--force` and `--pip-args` are supported (`pipx install --help` on this host).
- `latest_release()` returns the maximum parseable release key, falls back to `info.version`, and returns `None` on any exception (`checks.py:78-91`).
- Doctor exits 1 only for a non-ok hard check (`doctor.py:106-107`), and `--json` prints only the check list (`:100-101`).
- No test, script, workflow, or QA fixture references `pin-latest` or calls `latest_release` outside `checks.py` and `FakeProbes` (grep across the tree).
- The upgrade tests drive the real function with stub executables on PATH, so the new tests need no mocks (`tests/test_055_upgrade.py:18-38`).

**Unverified:**

- An end-to-end `pipx install --force fabriek==<version>` resolves and installs that exact release from PyPI. Only the argv construction is proved by the stub tests. Verification plan step 5 covers this with one real run at the version already installed.

## Tests

`tests/test_055_upgrade.py`:

- `test_upgrade_with_version_installs_that_version` - stub pipx logs `$*`, stub `fabriek` prints `fabriek 0.10.2`; call `run_upgrade(["0.10.2"], ...)`. Assert exit 0, the log equals `install --force --pip-args=--pre fabriek==0.10.2`, the pin equals `0.10.2\n`, and stdout contains `upgraded fabriek to 0.10.2`.
- `test_upgrade_rejects_unparseable_version_before_pipx` - call `run_upgrade(["not-a-version"], workspace=tmp_path, env=_env_with())` with no pipx on PATH. Assert exit 1, stderr names the bad value and the expected grammar and does not contain `pipx is not on PATH`, and the pin file does not exist. This proves validation runs before both the pipx presence check and any subprocess.
- `test_upgrade_requested_version_mismatch_is_loud` - request `0.10.2` while the stub CLI reports `fabriek 0.10.4`. Assert exit 1, stderr names both versions, and the pin file does not exist.
- Existing tests remain unchanged and continue to assert the latest-install argv, pre-release pins, failure paths, and missing pipx.

`tests/test_055_doctor.py`:

- `test_pin_behind_latest_prints_info_and_exits_zero` - pin and installed `0.10.0`, `FakeProbes(release="0.11.0")`; assert exit 0, stdout contains `info:`, `0.11.0`, and `0.10.0`, and contains neither `HARD` nor `WARN`.
- `test_json_omits_release_notice` - same versions with `--json`; parse stdout as JSON, assert it is a list and no entry is named `pin-latest`.
- `test_unreachable_latest_release_prints_no_notice` - pin and installed `0.10.0`, `FakeProbes(release=None)`; assert exit 0 and no `info:` line.
- `test_release_notice_skips_missing_installed_version` - import `_print_release_notice` and call `_print_release_notice(None, FakeProbes(release="0.11.0"))` directly, because `run_doctor` passes `None` to the helper when `_installed_version()` finds no distribution. Assert it returns without raising and prints nothing to stdout or stderr. This is the only path that exercises `parse_version(None)`, which the `ProfileError` guard would not catch.
- Existing tests remain unchanged. `test_happy_path_exits_zero_with_no_output` still asserts empty output because its fake release equals the installed version; `test_installed_pin_mismatch_is_hard_with_fix_text` still asserts the hard pin failure.

`tests/test_cli.py` needs no edit: it imports `_upgrade_parser` and checks command names, not argument or help text.

## Verification plan

1. Run the focused tests: `pytest tests/test_055_upgrade.py tests/test_055_doctor.py tests/test_cli.py -q`.
2. Run the non-Docker suite: `pytest tests/ -m "not docker" -q`.
3. Run the ASCII guard: `pytest tests/test_repo_ascii.py -q`.
4. Run `python -m fabriek upgrade --help` from the worktree and confirm the usage line shows `[VERSION]` and the description names both the latest and exact-version forms.
5. Optional real-path check for the exact requirement: from the repo root, run `python -m fabriek upgrade 2.0.0a1`. This reinstalls the version already installed and pinned, so the pin stays `2.0.0a1\n` and the output reports that version. It proves pipx resolves the `==` spec against the real index. Do not use a different version for this check.
6. Do not use `.venv/bin/python -m fabriek doctor` for a live doctor check. Verified on 2026-12-07: that interpreter's distribution metadata reports `1.0.0rc1`, so the pin equality check fails for a reason unrelated to this unit. The deterministic proof of the notice and the exit code is the doctor test; a live `fabriek doctor --fast` check applies only to an environment whose installed metadata matches the pin.

## Out of scope

- Pip requirement specifiers (`>=`, `~=`, `!=`, extras, environment markers) and any non-exact version request.
- Dev releases (`2.0.0.dev1`), local versions (`2.0.0+local`), and `v`-prefixed tags; `parse_version` does not accept them and this unit does not widen the grammar.
- Filtering yanked releases inside `latest_release`. The notice names the maximum parseable release even if all of its files are yanked; it is advisory only and never gates a run. Changing that probe is a separate unit.
- Automatic upgrades, generated trigger scripts, or rewriting the pin outside the explicit `fabriek upgrade` command.
- Editing `CHANGELOG.md`. The release tooling generates release sections.
- Changing the `pin` check's fix text, the `pin` equality rule, or any other doctor check.
- Adding the release notice to `--json` output or to the `Check` model.
- Rewriting the historical design record under `docs/specs/`.

## Sequencing

1. Start from a clean worktree at `origin/main` in a new branch. Copy this plan file into the worktree and commit it with the code PR.
2. Write the three upgrade tests and the four doctor tests first. Run them: the upgrade tests fail red because the parser rejects the positional argument; the behind-latest notice test fails red because doctor still exits 1 with a hard check; the JSON-omission test fails red because `--json` still emits a `pin-latest` entry. The unreachable-index test passes before and after the change. The missing-installed test fails at import until `_print_release_notice` exists, then passes and proves the `None` guard.
3. Implement `upgrade.py` until the upgrade tests are green: parser argument, pre-install validation, exact requirement, and the requested-versus-installed comparison.
4. Remove the `pin-latest` block from `checks.py` and add `_print_release_notice` to `doctor.py` until the doctor tests are green.
5. Update `src/fabriek/engine/cli.py`, `docs/setup.md`, `docs/cli.md`, and `docs/authoring.md` with the version form and the pin policy.
6. Run the focused tests, the non-Docker suite, and the ASCII guard. Run the manual help check from the verification plan.
7. Open one PR containing the plan document, the source changes, the tests, and the docs. Do not merge it without an explicit instruction from the user.

## Decisions (recorded ready)

1. `fabriek upgrade` takes one optional positional `VERSION`. With no argument it installs the latest release; with an argument it installs exactly that version. `--version` is not used for this because it already means print the CLI version.
2. A supplied version must pass `parse_version` before any pipx lookup or subprocess. A malformed value exits 1 with the accepted grammar and writes nothing.
3. A supplied version becomes the exact pipx requirement `fabriek==VERSION`. `--force` and `--pip-args=--pre` stay unconditional; `--pre` is inert for an exact final version and required for the latest path.
4. After install, the command reads `fabriek --version` as today. If a version was requested and the parsed installed tuple differs from the parsed requested tuple, the command exits 1, names both versions, and does not write the pin.
5. The `pin-latest` hard check is deleted. Any version may be pinned; being older than the newest release is not a failure and is not a warning.
6. `doctor` prints one `info:` line when the installed version is older than `latest_release()`, and still exits 0. It compares the installed version, which equals the pin whenever the pin check passes. The line is human output only and is omitted from `--json`; an unreadable installed version or an unreachable index produces no line.
7. The `pin == installed` hard check, the `HostProbes.latest_release` probe, and its helpers stay. The probe now serves only the informational line.
8. The top-level help and `docs/setup.md`, `docs/cli.md`, and `docs/authoring.md` describe both upgrade forms and state that an older pin is valid. `README.md` needs no edit.
9. `CHANGELOG.md` is not edited by this unit; release sections are generated by the release tooling.

## Review findings (recorded ready)

Round 1 used two reviewers: structure and coverage, and assumptions and blind spots. No Critical findings. Each finding below was verified against the tree before the fix.

1. **Minor, structure:** the version grammar and `parse_version` references were stale. `_VERSION_RE` is at `src/fabriek/core/profiles/__init__.py:33` (line 38 is `ProfileError`) and `parse_version` spans `:70-82`. Corrected in Evidence and Assumptions.
2. **Minor, structure:** the pin-block edge references were off by one line. The missing-pin check spans `checks.py:290-292` and the equality check spans `:294-297`; the deletion range `:298-310` was already correct. Corrected in Evidence, Files, and Design 5.
3. **Minor, structure:** `FakeProbes.release` was cited at `tests/test_055_doctor.py:47-48`, which is the `latest_release` method. The attribute is at `:25`. Corrected, with a note that the method reads it.
4. **Minor, structure:** Design 2 claims a malformed version is reported even on a host without pipx, but the test used a pipx stub and proved only that pipx was not spawned. The unparseable-version test now runs with no pipx on PATH and asserts the parse error, which proves the ordering.
5. **Important, assumptions (also raised as Minor by the structure reviewer):** the notice helper could receive `installed=None`, and `parse_version(None)` raises `AttributeError`, which the `ProfileError` guard does not catch. Design 6 now requires an early return when `installed` is falsy, and a guard test covers it (corrected in round 2 to call the helper with `None` directly).
6. **Important, assumptions:** no test covered an unreachable index, so the no-notice behavior could regress. Added `test_unreachable_latest_release_prints_no_notice` with `FakeProbes(release=None)`.
7. **Minor, assumptions:** `_parseable` was cited as `:169-173`; the function ends at `:174`. Corrected in Dead code to remove.
8. **Minor, assumptions:** the plan did not say whether the notice keys on the pin or the installed version. Design 6 and Decision 6 now state that it compares the installed version and that this equals the pin whenever the pin check passes.

No finding was rejected. Round 2 is required because round 1 contained Important findings.

Round 2: the structure reviewer confirmed all five round-1 findings resolved and raised one new Minor: `Size`, `Files`, and `Sequencing` still said two doctor tests and two red tests. The assumptions reviewer confirmed the line-reference, unreachable-index, and installed-versus-pin fixes, but found one Important: `test_missing_installed_version_does_not_crash` used `installed=""`, which raises the caught `ProfileError`, so it would pass without the guard and would not catch the `None` crash. Fixed by calling `_print_release_notice(None, ...)` directly; the plan now lists four doctor tests, distinguishes the red tests from the two guards, and the round-1 test name is corrected above. No finding was rejected. Round 3 is required because round 2 contained an Important finding.

Round 3: the assumptions reviewer reported clean. The structure reviewer confirmed all round-2 fixes and raised one Minor: the `Sequencing` red/guard wording did not explain the JSON-omission red reason and described both guards as green. Corrected in place: the JSON-omission test now has its own red reason, and the text separates the unreachable-index test (green before and after) from the missing-installed test (red until the helper exists, then green). No finding was rejected. The loop stopped at the three-round cap with no Critical or Important findings outstanding.
