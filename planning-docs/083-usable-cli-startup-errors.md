# Usable CLI startup errors - Plan

> **Status: COMPLETED**

**Goal:** Replace the raw Python traceback a failed `fabriek` startup prints today with one concise, actionable `fabriek: ...` error and a stable exit code, while keeping the full traceback behind `FABRIEK_TRACEBACK=1` for bug reports.

**Size:** Medium. One new error-rendering module, one boundary wrapper in `cli.main`, one typed LLM error change, targeted test updates across seven files, and one docs section. No graph, sandbox, fanout protocol, or execution behavior changes.

**Tech stack:** Python 3.12 CLI (`src/fabriek/engine/cli.py`), argparse, PyYAML, pydantic v2, pytest, and the existing fanout child entry point (`python -m fabriek`).

## Evidence

The user reported: "Whenever the loop fails to start (or crashes), you get a stacktrace rather than a usable error."

Local probes on 2026-12-04 with `.venv/bin/python` and a temp cwd reproduced three distinct failures:

- Invalid YAML (`steps: [unclosed`): a full traceback in both CLI paths. In-place: `cli.py:523` -> `_run_single` -> `cli.py:541` `_registry_for` -> `config.py:981` `yaml.safe_load`. Normal top-level: `cli.py:522` -> `run_fanout` -> `fanout.py:1041` `_registry_for` -> the same `safe_load`.
- Missing explicit pipeline (`absent.yaml`) with the fanout token set: a traceback ending `FileNotFoundError: [Errno 2] No such file or directory: 'absent.yaml'`.
- Pipeline missing required fields: the verbose pydantic dump, `pydantic_core._pydantic_core.ValidationError: 3 validation errors for PipelineConfig`, with `input_value={...}` and a `For further information visit https://errors.pydantic.dev/...` line per error.

Current code facts:

- `src/fabriek/engine/cli.py:477-523` `main` dispatches subcommands and calls `run_fanout` or `_run_single`; it has no top-level `try`/`except`. `_run_single` at `cli.py:526-576` calls `_registry_for(pipeline)` at `cli.py:541` and `dry_run` / `run_pipeline` with no catch. Its only friendly missing-pipeline case is the default at `cli.py:529-532`. An explicit `pipeline` is never existence-checked.
- `src/fabriek/engine/cli.py:150-160` `_registry_for` calls `load_config`, `default_registry`, and `load_extensions` with no catch. `build_parser` at `cli.py:455` uses the same helper.
- `src/fabriek/core/config.py:979-1011` `load_config`: `yaml.safe_load` at `:981` (FileNotFoundError and YAMLError uncaught), non-mapping `ValueError` at `:982-985`, profile failures re-raised as `ValueError` at `:995-1001`, and `PipelineConfig.model_validate` at `:1005` (pydantic `ValidationError`, verbose by default).
- `src/fabriek/engine/graph.py:196-243` `run_pipeline` loads config, checks the orchestrator install, scans workspace env files, resolves secrets, checks tooling integrity, loads extensions, resolves companions, and starts the sandbox. Every one of those calls raises a typed exception with no catch at this layer: `HostBoundaryError` (`hostboundary.py:38`), `SecretResolutionError` (`secrets.py:25`), `CompanionError` (`companions.py:28`), `SandboxError` (`isolation.py:106`).
- `src/fabriek/engine/fanout.py:1016-1025` `run_fanout` catches only `FanoutUsageError` (exit 2) and `CompanionError` (exit 1). `_run_fanout` calls `_registry_for` at `fanout.py:1041` with no catch.
- `src/fabriek/engine/repo_fanout.py:668-675` `run_repo_fanout` catches only `RepoFanoutUsageError` (exit 2) and `CompanionError` (exit 2). `load_manifest` at `repo_fanout.py:203` already wraps all manifest errors into `RepoFanoutUsageError`.
- `src/fabriek/engine/llm.py:156-167` `resolve_api_key` raises plain `RuntimeError` for a missing `api_key_env` and converts a file-secret `SecretResolutionError` into a plain `RuntimeError`.
- `src/fabriek/engine/dryrun.py:149` says "any load failure propagates as the existing loud error"; today "loud" means a traceback. `_validate_agents` at `dryrun.py:44` raises `FileNotFoundError("Agent file not found: ...")` with no `filename` attribute.
- Stage-level crashes already have a diagnostics path: `stages.py:279`, `:800`, `:977`, `:1103`, and later sites print `redact_values(traceback.format_exc(), ...)` and write `last-error.md`. The gap this unit closes is startup, config, and graph-level failures before or outside a stage.
- `planning-docs/069-fanout-plan-path-existence-check.md:44-45` records that `run_fanout` maps `FanoutUsageError` to exit 2 and "any other exception produces a raw traceback"; `:114-116` rejects letting `FileNotFoundError` propagate for the same reason. The gap is known and previously documented.
- `src/fabriek/engine/cli.py:564` prints `fabriek: pipeline failed - exiting with code 1` when a pipeline returns `success=False`; that post-run message is unchanged. This unit covers exceptions, not a normal failed run.
- `pyproject.toml:79` installs `fabriek = "fabriek.engine.cli:main"`; `src/fabriek/__main__.py:5` runs `raise SystemExit(main())`. Both fanout parents spawn `sys.executable -P -m fabriek` children (`fanout.py:291`, `repo_fanout.py:263`), so a boundary in `main` covers the console script, `python -m fabriek`, single-run children, and fanout children.
- `docs/cli.md:12` documents only `0` on success and `1` otherwise. The fanout section at `docs/cli.md:139-149` has its own usage-code text. There is no error-output section and no `~/.fabriek/logs` convention; only run state under `~/.fabriek/runs/<hash>/` and stage-written `last-error.md`.
- `tests/conftest.py:30-35` sets `FABRIEK_FANOUT_TOKEN=test-token` for in-process tests, so `main([...])` takes the `_run_single` path. Orchestrator tests delete it explicitly.

## Files

**Create:**
- `src/fabriek/engine/cli_errors.py` (render known startup/config exceptions, render unexpected exceptions, print the secret-safe error and optional traceback, return exit code 1).
- `tests/test_cli_errors.py` (unit tests for formatting, classification, hint, traceback opt-in, and truthiness).

**Modify:**
- `src/fabriek/engine/cli.py` (rename the current `main` body to `_dispatch`; add a thin `main` wrapper that reports exceptions; add the explicit missing-pipeline check in `_run_single`).
- `src/fabriek/engine/llm.py` (`resolve_api_key` raises `SecretResolutionError` at both sites at `llm.py:156-167`).
- `tests/test_cli.py` (boundary integration tests; switch in-process exception sentinels to `BaseException`; create the files the new existence check needs).
- `tests/test_055_cli.py` (switch the unknown-subcommand probe sentinel and give it a real file).
- `tests/test_e2e_fixtures.py` (the empty-unit-dir failure now returns 1 and prints a concise error).
- `tests/test_dry_run.py` (assert no traceback in the subprocess dry-run failures; assert `invalid YAML`).
- `tests/test_run_status.py` (add an invalid-YAML `run-status` case).
- `tests/test_llm.py` (tighten the two missing-secret tests to `SecretResolutionError`).
- `docs/cli.md` (rewrite the exit-code sentence at line 12 to name exit `2`, then add `## Errors`).
- `CHANGELOG.md` (one consumer-facing `Unreleased` entry).

**Delete:** none.

**Read (context only):**
- `src/fabriek/core/config.py:979-1011` (the exact load/validate exceptions the renderer formats).
- `src/fabriek/engine/graph.py:173-243` (the startup chain that raises typed errors).
- `src/fabriek/engine/fanout.py:1016-1041` and `src/fabriek/engine/repo_fanout.py:668-675` (existing typed catches that must remain).
- `src/fabriek/engine/secrets.py:179` (`redact_values`; the existing redaction convention).
- `tests/conftest.py:30-35` (the token that selects `_run_single` in tests).

## Design

### 1. Put one boundary at the `main` entry point

Rename the current `main` body to `_dispatch(argv, *, keep_alive)` unchanged. Add:

```python
def main(argv=None, *, keep_alive=True):
    try:
        return _dispatch(argv, keep_alive=keep_alive)
    except (SystemExit, KeyboardInterrupt):
        raise
    except Exception as exc:
        return report_error(exc)
```

`SystemExit` must pass through so `--version`, `--help`, and argparse usage errors keep their current codes. `KeyboardInterrupt` must pass through so ctrl+c is not reported as an internal error. Everything else that escapes dispatch is translated exactly once at the process boundary.

This is entry-point translation, not a domain catch-all: no other blanket catch is added, and `load_config`, `run_pipeline`, `dry_run`, `run_fanout`, and `run_repo_fanout` keep raising their existing exceptions. The single boundary is what guarantees every CLI path, including future subcommands, gets the same error contract.

Rejected alternatives:

- A per-subcommand `try`/`except`: duplicates the formatter, misses `_run_single`, and new subcommands silently bypass it.
- A boundary in `src/fabriek/__main__.py`: the installed console script (`pyproject.toml:79`) calls `cli:main` directly and would bypass it.
- Catch `BaseException`: would swallow ctrl+c and argparse's `SystemExit`.
- Catch only the currently known exception types: a missed type would still print a traceback, contradicting the requirement.

### 2. Add a small, cycle-free `cli_errors` module

`src/fabriek/engine/cli_errors.py` owns:

```python
TRACEBACK_ENV = "FABRIEK_TRACEBACK"
TRACEBACK_HINT = f"set {TRACEBACK_ENV}=1 for the full traceback"

@dataclass(frozen=True)
class RenderedError:
    message: str
    hint: bool = False

def traceback_requested(environ: Mapping[str, str] | None = None) -> bool: ...
def render_known_error(exc: BaseException) -> RenderedError | None: ...
def render_error(exc: BaseException) -> RenderedError: ...
def report_error(exc: BaseException, *, environ=None, stream=None) -> int: ...
```

`report_error` resolves `stream=None` to `sys.stderr` at call time (so `capsys` and monkeypatched streams work), prints `fabriek: <message>` (prefixing the first line only), prints the hint line when `RenderedError.hint` is true, appends the traceback when `traceback_requested(environ)` is true, and returns `1`. The traceback is built with `traceback.format_exception(type(exc), exc, exc.__traceback__)`, not `format_exc()`, so unit tests can pass an exception outside an `except` block.

The module imports only stdlib, `yaml`, `pydantic.ValidationError`, and the four typed engine errors. It must not import `cli`, `fanout`, or `repo_fanout`: `fanout` already imports `cli` helpers (`fanout.py:1029`), so importing fanout here would create a cycle.

Rejected alternative: put the formatting in `cli.py`. It would grow an already large module, and the renderer is independently unit-testable.

### 3. Classify errors in a fixed order

`render_known_error` returns `None` for an unrecognized type. `render_error` wraps that as `internal error: <Type>: <message>` with `hint=True`.

First match wins, in this order:

| Exception | Rendered message | Hint |
| --- | --- | --- |
| `pydantic.ValidationError` | `invalid pipeline config:` plus one indented `loc: msg` line per error | no |
| `yaml.YAMLError` | `invalid YAML at line N, column M: <problem>` | no |
| `FileNotFoundError` | `file not found: <filename>` when `filename` is set, else `str(exc)` | no |
| `IsADirectoryError` | `not a file: <filename>` when set, else `str(exc)` | no |
| `PermissionError` | `permission denied: <filename>` when set, else `str(exc)` | no |
| `HostBoundaryError`, `SecretResolutionError`, `SandboxError`, `CompanionError` | `str(exc)` | no |
| `ValueError` | `str(exc)` | no |
| `type(exc) is RuntimeError` | `str(exc)` | yes |
| `ImportError` | `str(exc)` | yes |
| `OSError` (remaining kinds) | `str(exc)` | yes |
| anything else | `internal error: <Type>: <message>` | yes |

Why this order:

- `ValidationError` and `CompanionError` are `ValueError` subclasses; they must be matched first.
- `HostBoundaryError`, `SecretResolutionError`, and `SandboxError` are `RuntimeError` subclasses; they must be matched before the plain `RuntimeError` row. Use exact type equality for the plain row so a new unclassified `RuntimeError` subclass is treated as unexpected, not as an operational error.
- `ValueError` is the codebase's established signal for user-fixable configuration and extension errors (`config.py:982`, `registry.py:267`, `dryrun.py` action validation). Treating it as known is deliberate: these messages already say what to fix, and a traceback hint would be noise on every typo. Residual risk: a genuine internal bug raised as a plain `ValueError` prints no hint. Accepted because every current `ValueError` site is a user-fixable message, and the `## Errors` documentation still advertises `FABRIEK_TRACEBACK=1` to anyone who needs it.
- A plain `RuntimeError` is the codebase's signal for an operational failure that the operator may need the traceback for (for example `loaders.py:157-159` "returned no docs" and `egress_proxy.py:90-93` bind failure). It gets a concise message plus the traceback hint.
- `ImportError` gets a hint because a missing optional dependency at startup is often a packaging problem the traceback explains.
- A remaining `OSError` (disk full, connection refused, broken pipe) is operational, so it gets the message plus the hint rather than being mislabeled "internal error".

Reproduction errors (the three probes above) all hit a known row: `YAMLError`, `FileNotFoundError`, and `ValidationError`.

Rejected alternative: classify every `Exception` as a known error. That would hide genuine bugs behind a clean message with no traceback.

### 4. Make validation and parse errors readable

Pydantic:

- Iterate `exc.errors()`.
- Format `loc` with `".".join(str(part) for part in error["loc"])`; use `<config>` when `loc` is empty (model-level errors).
- Use only `msg`. Never include `input`, `ctx`, or `url`, so the `input_value={...}` dump and the `For further information visit https://errors.pydantic.dev/...` line disappear.
- Indent each error two spaces under `invalid pipeline config:`. If `msg` contains newlines, indent the continuation lines to the same level.

Example:

```text
fabriek: invalid pipeline config:
  steps.0.command: Field required
  routes.0.to: unknown route target 'nope'
```

YAML:

- Use `exc.problem_mark` when present. PyYAML marks are zero-based, so print `mark.line + 1` and `mark.column + 1`.
- Use `exc.problem` when present; otherwise fall back to `str(exc).strip()`.
- Without a mark, print `invalid YAML: <problem>`.

Example:

```text
fabriek: invalid YAML at line 2, column 1: expected ',' or ']', but got '<stream end>'
```

Path errors:

- `FileNotFoundError` with a `filename` becomes `file not found: <path>`. Without a `filename` (for example `dryrun.py:44`'s `Agent file not found: <path>`), use `str(exc)` unchanged so the message keeps its context.
- `IsADirectoryError` and `PermissionError` follow the same pattern.

Rejected alternative: print `str(exc)` for pydantic errors. It is the verbose dump the user reported, and it includes `input_value` which can be large.

### 5. Check an explicit pipeline before using it

In `_run_single`, after the default-or-explicit selection and before `--env` loading:

```python
if not pipeline.is_file():
    if pipeline.exists():
        print(f"fabriek: pipeline path is not a file: {pipeline}", file=sys.stderr)
    else:
        print(f"fabriek: pipeline file not found: {pipeline}", file=sys.stderr)
    return 1
```

The default missing case keeps its existing message at `cli.py:529-532`; that check already uses `is_file()` and is not changed. The new check covers an explicit positional in a loop worktree or a child process, where `_run_single` is the active path and the boundary would otherwise only say `file not found: <path>` after loading the env file.

Rejected alternative: let `load_config` raise and format it at the boundary. That loses the "pipeline" noun, prints the error after env-file processing, and cannot distinguish a directory from a missing path.

### 6. Make missing LLM secrets typed

Change `src/fabriek/engine/llm.py:156-167` so both failures raise `SecretResolutionError`:

- The file-secret path keeps its message: `raise SecretResolutionError(f"llm api_key_secret: {e}") from e`.
- The missing env path keeps its message: `raise SecretResolutionError(f"{cfg.api_key_env} environment variable is required")`.

`SecretResolutionError` subclasses `RuntimeError`, so every existing `except RuntimeError` caller and test keeps working. The change lets the boundary classify this as a known, user-fixable startup error with no traceback hint, consistent with the other secret errors.

Rejected alternatives:

- Leave the plain `RuntimeError` and special-case its message text in the renderer. Message matching is brittle.
- Add a new exception type. A subclass that already exists and already carries the right semantics is enough.

`resolve_api_key` still reads `os.environ`, not its `environ` argument, for the env-var path. That existing behavior is out of scope.

### 7. Opt-in traceback, secret-safe by default

`traceback_requested` reads `FABRIEK_TRACEBACK` at error time, not import time, so a wrapper or test can set it. Values are stripped and compared case-insensitively: unset, empty, `0`, `false`, `no`, and `off` mean off; every other value means on. `1` and `true` are the documented values.

When on, append the full Python traceback to stderr after the concise message and hint, for both known and unexpected errors. This is the escape hatch for bug reports.

Secret safety:

- Known messages name environment variables and file paths, never secret values. The new renderer adds no value interpolation.
- A standard Python traceback prints source lines, not local variable values, so it does not dump resolved secrets.
- The boundary does not read resolved secrets, so it cannot call `redact_values` on them; adding a redaction layer here would require resolving secrets before the error path and would risk its own failures.
- Any future crash-log writer must use `redact_values` (`secrets.py:179`), the same helper the stage handlers use at `stages.py:279` and elsewhere.

Rejected alternatives:

- Always print the traceback: defeats the request.
- Write a crash log file: there is no existing log convention, and the user chose the environment-variable escape hatch instead.

### 8. Preserve the exit-code contract

Exit codes stay:

- `0` on success.
- `1` for a known startup/config error and for an unexpected internal error.
- `2` for the existing usage errors from `fanout`, `repo_fanout`, `report`, and argparse.

`run_fanout` and `run_repo_fanout` keep their typed catches; a caught usage error returns before the boundary, so it is never reformatted. `report`, `run-status`, `init`, `doctor`, and `upgrade` keep their own handling; the boundary is only the outermost net for what escapes them. No exit code `70` is introduced: it would add a new CLI contract and docs surface for no user benefit.

Rejected alternative: exit `70` for internal errors. The user asked for a usable message, not a new code, and existing scripts already treat nonzero as failure.

### 9. Document the error contract

Replace the exit-code sentence at `docs/cli.md:12` with: "Exit code is `0` on pipeline success, `1` on a pipeline or startup error, and `2` on a usage error." Then add `## Errors` immediately after it:

- On the single-pipeline path (`fabriek <pipeline>` and `fabriek --dry-run`), a startup or configuration error prints one `fabriek: ...` line to stderr and exits `1`; no Python traceback by default.
- The covered classes are a missing pipeline on the single-pipeline path, invalid YAML, schema validation, a missing secret or API key, an in-workspace engine install, dirty tooling, and sandbox startup.
- `fabriek fanout` keeps its existing usage contract: a missing pipeline is a usage error with exit `2`, not a `fabriek: pipeline file not found` line. `fabriek run-status` keeps its own `run-status: pipeline not found` message and exit `1`.
- An unexpected internal error prints `fabriek: internal error: <type>: <message>` and exits `1`.
- `FABRIEK_TRACEBACK=1` includes the full traceback for any CLI error; unset, empty, `0`, `false`, `no`, and `off` keep it off.
- Usage errors keep exit `2`.

Add one `CHANGELOG.md` bullet under `Unreleased` -> `Changed`: "CLI startup and configuration failures now print one actionable error instead of a Python traceback; set `FABRIEK_TRACEBACK=1` to restore the full traceback." No planning-doc IDs, no archaeology.

`_TOP_HELP` is unchanged: the help text lists commands and flags, and the error contract belongs in the CLI reference.

### 10. Keep the in-process test seam out of the boundary

Several tests intercept `_registry_for` by raising an exception to prove control reached that point (`tests/test_cli.py:547-561`, `:574-586`, `:589-597`, and the env tests at `:601-613`, `:615-625`, `:655-662`; `tests/test_055_cli.py:256-266`). Once `main` catches `Exception`, those tests would see a return code instead of the sentinel.

Replace `RuntimeError("registry reached")` with a module-level `class _Stop(BaseException)` and `pytest.raises(_Stop)`. `BaseException` bypasses the boundary's `except Exception`, and unlike `SystemExit` it cannot be confused with argparse. The fake registry still raises after the env-file side effects, so the env assertions remain valid.

Two tests need a real file for the new existence check:

- `test_explicit_positional_wins_over_default` must create `named.yaml` in its temp cwd before calling `main`.
- `test_unknown_subcommand_falls_through_to_probe` must create a `doctorx` file in a temp cwd and chdir there, so the unknown subcommand still reaches the probe registry instead of the missing-pipeline check.

Rejected alternatives:

- Catch `BaseException` in `main`: wrong, because it would swallow ctrl+c and argparse exits.
- Assert only on the return code: loses the proof that `_registry_for` was reached, and the env tests need the post-sentinel assertions.

## Assumptions

- Verified: `main` has no top-level exception handler and `_registry_for` is uncaught in both `_run_single` and `_run_fanout` - checked against `cli.py:477-523`, `cli.py:541`, `fanout.py:1016-1041`.
- Verified: `load_config` lets `FileNotFoundError`, `YAMLError`, and pydantic `ValidationError` propagate - checked against `config.py:981-1010` and the three probes.
- Verified: `run_pipeline` startup calls have no catch at that layer - checked against `graph.py:196-243`.
- Verified: `run_fanout` and `run_repo_fanout` catch only their usage and companion errors - checked against `fanout.py:1016-1025` and `repo_fanout.py:668-675`.
- Verified: `resolve_api_key` raises plain `RuntimeError` for both missing-key cases - checked against `llm.py:156-167`; its tests at `tests/test_llm.py:20-23` and `:252-254` expect `RuntimeError`.
- Verified: all fanout children run `python -m fabriek` - checked against `fanout.py:291` and `repo_fanout.py:263`, so the `main` boundary covers children.
- Verified: stage-level failures already redact and write `last-error.md` - checked against `stages.py:279` and the later `redact_values` sites; this unit does not change them.
- Verified: no test asserts on raw traceback text today - `grep -rn "Traceback" tests/ --include='*.py'` returned nothing.
- Verified: in-process `main` tests use the fanout token, so they take `_run_single` - checked against `tests/conftest.py:30-35`.
- Verified: `docs/cli.md:12` is the only exit-code paragraph and has no error-output section; there is no `~/.fabriek/logs` convention.
- Verified: the next plan number is 083; the highest existing numbered plan is `082-unified-fanout-landing-page.md`.
- Unverified: none. The only UX choice that was not derivable from the code (concise message plus opt-in traceback, rather than always-on traceback or a crash log) was put to the user and answered; it is recorded in Decisions.

## Tests

New `tests/test_cli_errors.py` (unit, calls `report_error` directly with `io.StringIO` or `capsys`):

- `test_validation_error_is_condensed`: build a real `ValidationError` from `PipelineConfig.model_validate({})` (or a minimal invalid mapping); assert `invalid pipeline config:`, a `loc: msg` line, no `input_value`, no `For further information`, no `errors.pydantic.dev`, and return code 1.
- `test_validation_error_lists_every_error`: a mapping with several missing required fields produces one indented line per `exc.errors()` entry (at least two).
- `test_yaml_error_reports_line_and_column`: `yaml.safe_load("steps: [unclosed\n")`; assert `invalid YAML at line` and `column`.
- `test_file_not_found_uses_filename`: `FileNotFoundError(2, "No such file or directory", "pipeline.yaml")` -> `file not found: pipeline.yaml`.
- `test_file_not_found_without_filename_uses_message`: `FileNotFoundError("Agent file not found: x")` -> `Agent file not found: x`.
- `test_permission_error_uses_filename` and `test_directory_error_says_not_a_file`.
- `test_known_typed_errors_keep_their_message`: parameterized over `HostBoundaryError`, `SecretResolutionError`, `SandboxError`, `CompanionError`; assert the message is present and the hint is absent.
- `test_plain_value_error_has_no_hint`: `ValueError("unknown route target 'nope'")` -> message, no hint.
- `test_plain_runtime_error_has_hint`: `RuntimeError("loader returned no docs")` -> message plus `FABRIEK_TRACEBACK=1`.
- `test_unexpected_error_is_internal_error_with_hint`: `AttributeError("boom")` -> `internal error: AttributeError: boom` plus hint.
- `test_traceback_opt_in`: `report_error(exc, environ={"FABRIEK_TRACEBACK": "1"})` includes `Traceback (most recent call last)`; with `"0"`, `"false"`, `"no"`, `"off"`, `""`, and unset it does not.
- `test_traceback_env_is_case_insensitive`: `"TRUE"` enables it.
- `test_report_error_returns_one`.

`tests/test_cli.py`:

- `test_explicit_missing_pipeline_is_a_concise_error`: monkeypatch `_registry_for` to record calls; `main(["absent.yaml"])` returns 1; stderr contains `pipeline file not found: absent.yaml`; no `Traceback (most recent call last)`; no registry call.
- `test_explicit_pipeline_directory_is_a_concise_error`: a directory named like a pipeline returns 1 with `pipeline path is not a file`.
- `test_invalid_yaml_is_concise`: write a bad pipeline in `repo`; `main(["bad.yaml", "--dry-run"])` returns 1; stderr contains `invalid YAML`; no traceback.
- `test_schema_error_is_concise`: write a pipeline missing required fields; assert `invalid pipeline config`, no `input_value`, no `errors.pydantic.dev`, no traceback.
- `test_startup_secret_error_is_concise`: monkeypatch `fabriek.engine.graph.run_pipeline` to raise `SecretResolutionError("TEST_KEY environment variable is required")`; `main(["pipeline.yaml", "--no-viz"])` returns 1; stderr contains the message and no hint.
- `test_unexpected_internal_error_is_concise`: monkeypatch `_registry_for` to raise `AttributeError("boom")`; returns 1; stderr contains `internal error: AttributeError: boom` and the hint; no traceback.
- `test_traceback_env_reveals_the_traceback`: same `AttributeError`, with `FABRIEK_TRACEBACK=1`; stderr contains `Traceback (most recent call last)`.
- Update `test_default_pipeline_is_used`, `test_explicit_positional_wins_over_default`, `_capture_registry`, and the three env tests to the `_Stop` sentinel. Create `named.yaml` in the positional test.

`tests/test_055_cli.py`:

- Update `test_unknown_subcommand_falls_through_to_probe` to chdir into a temp dir, create `doctorx`, and expect `_Stop` from the fake registry.

`tests/test_e2e_fixtures.py`:

- Update `test_empty_unit_dir_fails_fast`: add `capsys`; assert `main(...) == 1`; assert stderr contains `yielded no docs` and no `Traceback (most recent call last)`; keep `fake_agents.calls == []`.

`tests/test_dry_run.py`:

- In `test_invalid_yaml`, `test_missing_agent_file`, `test_unknown_route_target`, and `test_empty_isolation_image_fails_fast`, add `assert "Traceback (most recent call last)" not in result.stderr`.
- In `test_invalid_yaml`, also assert `invalid YAML` in stderr.

`tests/test_run_status.py`:

- `test_invalid_yaml_is_a_concise_error`: write `steps: [unclosed`, call `main(["run-status", str(bad)])`; assert 1, stderr contains `invalid YAML`, no traceback.

`tests/test_llm.py`:

- Change `test_missing_api_key_env_raises_naming_the_var` and `test_missing_secret_file_names_login_command` to `pytest.raises(SecretResolutionError, match=...)`. Import `SecretResolutionError` from `fabriek.engine.secrets`.

Unchanged: `tests/test_fanout.py` and `tests/test_repo_fanout.py` call `run_fanout` / `run_repo_fanout` directly and still expect their typed exceptions. `tests/test_graph.py` and `tests/test_aidlc.py` call `run_pipeline` / `run_docs` directly and still expect their `RuntimeError`s.

## Verification plan

1. Targeted suite:

```text
python -m pytest tests/test_cli_errors.py tests/test_cli.py tests/test_055_cli.py \
  tests/test_dry_run.py tests/test_e2e_fixtures.py tests/test_llm.py \
  tests/test_run_status.py -q
```

2. Repo fast suite (the documented gate):

```text
python -m pytest tests/ -q -m "not docker"
```

3. Manual probe, in-place path. In a temp dir with `bad.yaml` containing `steps: [unclosed`:

```text
FABRIEK_FANOUT_TOKEN=probe PYTHONPATH=<repo>/src <repo>/.venv/bin/python -m fabriek bad.yaml --dry-run
```

Expect exit `1`, one `fabriek: invalid YAML at line ...` first line, and no `Traceback (most recent call last)`.

4. Manual probe, fanout path. In a temp `git init` directory with the same `bad.yaml`, run the same command without `FABRIEK_FANOUT_TOKEN`. Expect the same concise `invalid YAML` line and exit `1`, not a traceback.

5. Manual probe, missing explicit pipeline. With `FABRIEK_FANOUT_TOKEN=probe`, run `... -m fabriek absent.yaml --dry-run`. Expect `fabriek: pipeline file not found: absent.yaml` and exit `1`.

6. Manual probe, traceback opt-in. Repeat step 3 with `FABRIEK_TRACEBACK=1`. Expect the concise line plus `Traceback (most recent call last)`.

7. Exit-code check. Run `fabriek fanout` with an unknown flag or a missing manifest and confirm exit `2`; run `fabriek report --markdown --port 1` (or the existing usage case) and confirm exit `2`. The boundary must not change these.

8. Confirm the full suite, including `tests/test_repo_ascii.py`, passes; every committed line is ASCII.

## Out of scope

- A crash log file or a new `~/.fabriek/logs/` convention.
- Ctrl+C handling, exit code 130, or signal behavior.
- A new exit code (for example 70) for internal errors.
- Redesigning the fanout parent table or the child output protocol.
- Retrofitting result objects through `load_config`, `run_pipeline`, or the stage runners.
- Redacting tracebacks at the CLI boundary; stage redaction is unchanged.
- Changing `doctor`, `init`, `upgrade`, `report`, or `run-status` error handling beyond what the outer boundary already covers.
- Rewriting `_TOP_HELP` or adding an archaeology section to `docs/cli.md`.
- Consumer names, planning-doc IDs in public docs, and em dashes.

## Sequencing

Single independent unit. It does not depend on another plan and should land as one commit. Run the targeted suite, then the fast suite, then the manual probes. The public-facing `CHANGELOG.md` entry and `docs/cli.md` section ship in the same commit. No tooling-path human commit is required by this plan; all deliverables are ordinary source, test, and docs files.

## Decisions (recorded ready)

1. Use one outermost boundary in `cli.main`; every subcommand and both entry points inherit it.
2. Keep `SystemExit` and `KeyboardInterrupt` untouched.
3. Render known startup/config errors as one `fabriek: ...` line with exit 1 and no traceback by default.
4. Render unexpected errors as `fabriek: internal error: <type>: <message>` plus a hint, with exit 1.
5. Add `FABRIEK_TRACEBACK=1` as the opt-in full traceback, with `0`, `false`, `no`, and `off` meaning off.
6. Condense pydantic `ValidationError` to `loc: msg` lines and drop `input_value` and the pydantic URL.
7. Show YAML line and column numbers as 1-based human coordinates.
8. Add the explicit missing-pipeline check in `_run_single`, before env loading.
9. Raise `SecretResolutionError` for both missing LLM key cases.
10. Keep exit codes 0, 1, and 2; add no new code.
11. Do not add a crash log file.
12. Add the `## Errors` section to `docs/cli.md` and one `CHANGELOG.md` entry.

## Review findings (recorded ready)

Round 1, structure reviewer (`ses_dbeabb62cffeNp84SdX69G5cqd`): no Critical or Important. Four Minor line-reference fixes applied: `build_parser` moved to `cli.py:455`; `_registry_for` range widened to `150-160`; `run_fanout` range widened to `1016-1025`; `resolve_api_key` range corrected to `156-167` throughout.

Round 1, assumptions reviewer (`ses_dbeabb62affeitrITjp55sxg49`): no Critical or Important. Three Minor findings fixed: (1) the `## Errors` contract now scopes the missing-pipeline `fabriek:` line to the single-pipeline path and states that `fabriek fanout` keeps exit `2` and `run-status` keeps `run-status: pipeline not found`; (2) `docs/cli.md:12` is now rewritten to name exit `2`, so the sentence above the new section no longer contradicts it; (3) Design 3 records the residual risk that a genuine bug raised as a plain `ValueError` prints no hint, and notes that the docs still advertise `FABRIEK_TRACEBACK=1`.

No Critical or Important findings in either review, so no second review round was run.
