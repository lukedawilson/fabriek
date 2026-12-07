# Public document loader contract - Plan

> **Status: COMPLETED**

**Goal:** Publish the document-loader path through `fabriek.plugin`, move the engine's `FanoutEntry` and `default_slug` behind that public path, and validate plugin-supplied fanout entries before any worktree is created.

**Size:** Medium. One new public module, two moved definitions, one protocol split, one public usage error, one validation function, docs and tests. No new subsystem, migration, secret, or service.

**Tech stack:** Python 3.12, `src/fabriek/plugin/`, `src/fabriek/engine/`, pytest, Markdown docs.

## Evidence

- The reported consumer error names `loader.py:349` importing `FanoutEntry` and `default_slug` from `fabriek.engine.fanout`. The consumer repo is not on this machine, so that path is reported, not verified (see Assumptions). `plugin_audit.py:16-22` forbids `fabriek.engine`, and `registry.py:315-325` audits every non-engine-bundled extension before import. `tests/test_plugin_loader.py::test_document_only_extension_internal_import_is_rejected` pins that document-only extensions are audited too.
- The public package exports backend symbols only: `src/fabriek/plugin/__init__.py:48-81`; `PluginRegistry` declares only `add_backend` (`contract.py:346-355`). The loader registration path exists only as `Registry.add_document_loader` (`registry.py:227-238`), which the public contract does not declare.
- `FanoutEntry` (`fanout.py:82-88`) and `default_slug` (`fanout.py:120-130`) are internal. The built-in loaders reach into the engine for them (`engine/loaders.py:77-98`, `engine/extensions/aidlc.py:151-164`), so the public contract has no supported loader entry point.
- The engine accepts any object with `.slug`, `.label`, and `.invocation` today: `collect_fanout_entries` only extends the list (`fanout.py:197-210`), and `validate_entries` only checks duplicate slugs (`fanout.py:213-222`).
- A plugin-supplied slug can escape the worktree root before git rejects the branch ref. Probe on 2026-12-07: `root / "fanout-x/../../escape"` resolves to a sibling of `root`; `create_worktree` calls `worktree.parent.mkdir(parents=True)` before `git worktree add` (`fanout.py:464-488`).
- `docs/plugin-api.md` says "Document-only extensions keep working unchanged", which is false for a fanout-capable loader that needs these symbols and is still audited.
- The `v2.0.0a1` tag has no `src/fabriek/plugin/` (verified with `git ls-tree`); the CHANGELOG's 2.0.0a1 attribution is a separate release-only bug.
- A feature PR must not change `pyproject.toml` or `CHANGELOG.md`; the release guard treats those as release metadata (`planning-docs/087-release-guard.md:5`).

## Files

**Create:**

- `src/fabriek/plugin/loaders.py` - the public loader contract: `DocumentLoader`, `FanoutCapableLoader`, `DocumentLoaderRegistry`, `FanoutEntry`, `default_slug`, `PluginUsageError`. Standard library only.
- `planning-docs/089-public-document-loader-contract.md` - this plan.

**Modify:**

- `src/fabriek/plugin/__init__.py` - re-export the loader symbols and add them to `__all__`; update the module docstring from backend-only to the two public surfaces.
- `src/fabriek/plugin/contract.py` - update the `PluginRegistry` docstring to say a document loader uses `DocumentLoaderRegistry` instead of "may ignore the argument"; no method changes.
- `src/fabriek/engine/fanout.py` - import `FanoutEntry`, `default_slug`, and `PluginUsageError` from the public module; delete the local definitions and the now-unused `_SLUG_INVALID`; make `FanoutUsageError` subclass `PluginUsageError`; add `normalize_entry`; validate in `collect_fanout_entries` and `validate_entries`; catch `PluginUsageError` in `run_fanout`.
- `src/fabriek/engine/registry.py` - import `DocumentLoader` from the public module, delete the local protocol, keep the re-export for internal callers.
- `src/fabriek/engine/plugin_audit.py` - change the module docstring from "backend plugin modules" to "plugin modules" and update the error message to say `fabriek.plugin` (including its submodules).
- `src/fabriek/engine/loaders.py` - import `FanoutEntry` and `default_slug` from `fabriek.plugin.loaders`; keep `FanoutUsageError` from `.fanout`.
- `src/fabriek/engine/extensions/aidlc.py` - import `FanoutEntry` and `default_slug` from `fabriek.plugin.loaders`.
- `src/fabriek/engine/cli.py` - catch `PluginUsageError` in `main`, print `fabriek: {exc}`, return 2; import it from `fabriek.plugin.loaders`.
- `docs/plugin-api.md` - retitle to `# Plugin API`; add the loader symbols to the public import surface; add a `## Document loaders` section with registration, entry shape, and the exit-2 contract; replace the false document-only sentence.
- `tests/test_plugin_api_contract.py` - extend `PUBLIC_NAMES` with the new symbols; add `FanoutEntry` to the frozen-value check.
- `tests/test_plugin_loader.py` - the incident rejection test and two public acceptance tests.
- `tests/test_fanout.py` - entry-validation table, duck-typed coercion, loader-named errors, and a `run_fanout` exit-2 test with no worktree.
- `tests/test_cli.py` - a single-run `--dry-run` test where a loader's `resolve` raises `PluginUsageError` and `main` returns 2.

**Delete:**

- `src/fabriek/engine/fanout.py:71` `_SLUG_INVALID`, `:82-88` `FanoutEntry`, `:120-130` `default_slug` (moved to the public module; keep the names importable from `fabriek.engine.fanout` through the re-export).
- `src/fabriek/engine/registry.py:31-59` `DocumentLoader` (moved; keep the name importable from `fabriek.engine.registry` through the re-export).
- No other deletions.

**Read (context only):**

- `src/fabriek/engine/repo_fanout.py` - it shells child `fabriek fanout` processes, so only the child `run_fanout` maps loader errors.
- `tests/test_plugin_docs.py` - the required doc sections, so the retitle and new section do not break it.
- `tests/sample_ext.py` and `tests/test_registry.py` - a loader without `fanout_entries` must remain valid.

## Design

1. **Public leaf module.** Put the loader contract in `src/fabriek/plugin/loaders.py`, re-exported from `fabriek.plugin`. It defines `FanoutEntry` (frozen dataclass, fields in order `slug`, `label`, `invocation`), `default_slug`, `DocumentLoader`, `FanoutCapableLoader`, `DocumentLoaderRegistry`, and `PluginUsageError`. It imports only `argparse`, `dataclasses`, `re`, and `typing`. Rejected: adding the loader symbols to `contract.py`; that module is the backend contract, and a leaf module keeps the public package free of engine imports.

2. **Move, do not copy.** `engine/fanout.py` imports `FanoutEntry`, `default_slug`, and `PluginUsageError` from `fabriek.plugin.loaders` and deletes the local definitions. `engine/registry.py` imports `DocumentLoader` and deletes the local protocol. The engine re-exports keep internal callers (`engine/loaders.py`, `engine/extensions/aidlc.py`, `engine/repo_fanout.py`, tests) working. The re-export is internal only: the audit still rejects `fabriek.engine.fanout` for consumer plugins. Rejected: a compatibility import from the public module into the engine (a cycle) or two `FanoutEntry` classes (the engine's duck typing would hide the difference until validation).

3. **Do not widen `PluginRegistry`.** `PluginRegistry` is `@runtime_checkable` (`contract.py:346`), and `BackendRegistry` satisfies it through `add_backend` alone. Adding `add_document_loader` to it would break `tests/test_plugin_registry.py:41` (`isinstance(registry, PluginRegistry)`). Add `DocumentLoaderRegistry` as a `@runtime_checkable` `Protocol` in `loaders.py` with `add_document_loader(loader: DocumentLoader) -> None`; the engine `Registry` satisfies it, and `BackendRegistry` does not need to. A loader types `register(registry: DocumentLoaderRegistry)`, a backend types `PluginRegistry`, and an extension that does both can accept both. Rejected: widening `PluginRegistry` (breaks the runtime check) and adding a no-op loader method to `BackendRegistry` (a backend registry must not own document loaders).

4. **Split the loader protocol.** `DocumentLoader` requires `name`, `defaultable`, `add_cli_args(parser, *, multi=False)`, and `resolve(args)`. `FanoutCapableLoader(DocumentLoader)` adds `fanout_entries(args)`. `default_source_slug()` and `sources()` stay documented optional hooks because `resolve_default_entries` and `resolve_docs` probe them at runtime (`fanout.py:224-237`, `engine/loaders.py:142-169`). This keeps `tests/sample_ext.py::EmptyDocsLoader`, which has no `fanout_entries`, valid. Rejected: one protocol with every method; it would declare a working loader invalid and misstate the runtime.

5. **Public usage error.** `PluginUsageError(Exception)` has `code = "plugin-usage"`. `FanoutUsageError` subclasses it. `run_fanout` catches `PluginUsageError` and returns 2. `main` catches `PluginUsageError` before `Exception`, prints `fabriek: {exc}`, and returns 2, so a loader's `resolve` usage error is a clean exit 2 instead of a traceback. Do not catch arbitrary plugin exceptions as usage errors. `RepoFanoutUsageError` stays separate because `run_repo_fanout` shells child processes and the child's `run_fanout` maps the error. Rejected: treating every plugin exception as a usage error; that would hide bugs.

6. **Validate entries by attribute.** Add `normalize_entry(value, *, loader_name, index)` in `engine/fanout.py`. It reads `.slug`, `.label`, and `.invocation` without an `isinstance` check, so a vendored or copied dataclass keeps working. Rules:
   - `slug` is a non-empty `str` and already equals `default_slug(slug)`; a `ValueError` from `default_slug` is caught. This rejects `/`, `\`, NUL, `..`, a leading `-`, a trailing `.` or `-`, an absolute path, and every character outside `[A-Za-z0-9._-]`.
   - `label` is a non-empty `str` after `strip()`; keep the original text.
   - `invocation` is a tuple or list of `str`, never a bare `str`; normalize it to a tuple. An empty tuple is valid.
   - `collect_fanout_entries` normalizes each item immediately and names the loader and index on failure. `validate_entries` normalizes again (idempotent), keeps the duplicate-slug check, and returns the normalized list. `_run_fanout` assigns `entries = validate_entries(entries)`.
   - Validation runs before `plan_fanout`, so `create_worktree` never creates a directory for a bad slug.
   - Refuse loudly, matching `validate_worktree_prefix` (`fanout.py:133-164`). Rejected: silently normalizing a bad slug (`default_slug` would make it work, but a plugin bug should fail visibly) and `isinstance(entry, FanoutEntry)` (it would reject the consumer's vendored entry today).

7. **Keep the audit strict.** `FORBIDDEN_PREFIXES` stays unchanged; do not narrow the audit to backends. Change the module docstring from "backend plugin modules" to "plugin modules" and the error message to `plugins may import only 'fabriek.plugin' (including its submodules) and their own package`. `fabriek.plugin.loaders` is already allowed because `_is_forbidden` checks only the forbidden prefixes. Rejected: a special allow for `fabriek.engine.fanout`; it re-opens the coupling and contradicts the existing document-only audit test.

8. **Built-ins use the public path.** `engine/loaders.py` and `engine/extensions/aidlc.py` import `FanoutEntry` and `default_slug` from `fabriek.plugin.loaders`; they keep `FanoutUsageError` from `.fanout`. This proves the public import path against the engine's own loaders.

9. **Docs tell the truth.** `docs/plugin-api.md` becomes `# Plugin API`; its public import surface includes `DocumentLoader`, `FanoutCapableLoader`, `DocumentLoaderRegistry`, `FanoutEntry`, `PluginUsageError`, and `default_slug`; a `## Document loaders` section shows a minimal loader and `registry.add_document_loader`, explains the entry fields and `default_slug`, and states that a loader usage error exits 2. Replace "Document-only extensions keep working unchanged" with "Document-only extensions are audited too: a loader imports from `fabriek.plugin` (including `fabriek.plugin.loaders`), never `fabriek.engine.*`." Keep the backend sections and the `run_conformance` references so `tests/test_plugin_docs.py` passes. Do not touch `CHANGELOG.md` or `pyproject.toml` (release guard). The 2.0.0a1 correction is out of scope.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify this list: for every moved symbol, grep for its definition, imports, and docs, and for siblings of the same kind. This list is a floor, not the set.

- `src/fabriek/engine/fanout.py:71` `_SLUG_INVALID` (moves with `default_slug`; no unused regex left behind).
- `src/fabriek/engine/fanout.py:82-88` `FanoutEntry` (moved; keep the re-export).
- `src/fabriek/engine/fanout.py:120-130` `default_slug` (moved; keep the re-export).
- `src/fabriek/engine/registry.py:31-59` `DocumentLoader` (moved; keep the re-export).
- `docs/plugin-api.md` sentence "Document-only extensions keep working unchanged: an extension that does not call `add_backend` registers no backend." (false; replace).

## Assumptions

- Verified: the audit rejects `fabriek.engine.fanout` on a document-only extension (`registry.py:315-325`; `tests/test_plugin_loader.py::test_document_only_extension_internal_import_is_rejected`).
- Verified: the engine accepts duck-typed entries today (`fanout.py:197-210`, `:213-222`).
- Verified: a slug `x/../../escape` escapes the worktree root before git rejects it (probe 2026-12-07; `fanout.py:464-488`).
- Verified: `PluginRegistry` is `@runtime_checkable`, and `BackendRegistry` satisfies it through `add_backend` only (`contract.py:346`; `tests/test_plugin_registry.py:41`).
- Verified: `v2.0.0a1` has no `src/fabriek/plugin/` (`git ls-tree -r --name-only v2.0.0a1`).
- Verified: a feature PR must not change `pyproject.toml` or `CHANGELOG.md` (`planning-docs/087-release-guard.md:5`).
- Unverified: the consumer's exact `loader.py` contents; the consumer repo is not on this machine. The incident is taken from the reported error and the user's description. Accepted: this plan changes Fabriek only; the consumer migration is a one-line import change after release.
- Unverified: whether the consumer wants `FanoutCapableLoader` or only `DocumentLoader` for typing. Accepted: both are exported, so either works.

## Tests

- `tests/test_plugin_api_contract.py`: add `DocumentLoader`, `FanoutCapableLoader`, `DocumentLoaderRegistry`, `FanoutEntry`, `PluginUsageError`, and `default_slug` to `PUBLIC_NAMES`; assert each is in `__all__`. Add `FanoutEntry` to `test_public_values_are_frozen`. The existing standard-library-only scan (`:147-161`) covers `loaders.py` automatically.
- `tests/test_plugin_loader.py`:
  - `test_document_only_extension_engine_fanout_import_is_rejected`: the body imports `from fabriek.engine.fanout import FanoutEntry, default_slug`; expect `PluginImportError` matching `fabriek.engine.fanout` and the audit message.
  - `test_document_only_extension_public_loader_import_is_accepted`: the body imports `FanoutEntry`, `default_slug`, `DocumentLoader`, `FanoutCapableLoader`, `DocumentLoaderRegistry`, and `PluginUsageError` from `fabriek.plugin`; defines a loader; `register` calls `registry.add_document_loader(...)`; `_load` returns a registry containing it, and `isinstance(registry, DocumentLoaderRegistry)` is true.
  - `test_document_only_extension_public_loaders_submodule_import_is_accepted`: the same import from `fabriek.plugin.loaders`; the audit passes.
- `tests/test_fanout.py`:
  - `TestValidateEntries` table: a valid `FanoutEntry`; duplicate slugs still raise; bad slugs `x/../../escape`, `a/b`, `a\\b`, `a@b`, `..`, `-a`, `a-`, `a..b`, `""`, and a non-string; bad labels; bad invocations (bare string, non-string item, non-sequence); an empty tuple is accepted; a list normalizes to a tuple.
  - `test_collect_fanout_entries_coerces_duck_typed_entry`: a `SimpleNamespace` or local dataclass with `slug`, `label`, and `invocation` becomes a `FanoutEntry` with a tuple invocation; no `isinstance` rejection.
  - `test_collect_fanout_entries_bad_entry_names_loader`: a loader returns a bad slug; `PluginUsageError` names the loader and the slug.
  - `test_run_fanout_plugin_usage_error_is_exit_2_without_worktree`: a temp extension outside the repo (pipeline `extensions_dir` points to it) returns a bad slug or raises `PluginUsageError`; `run_fanout` returns 2; stderr starts with `fabriek: `; no `fanout-*` directory and no `loop/fanout/*` branch.
- `tests/test_cli.py`:
  - `test_single_run_plugin_usage_error_is_exit_2`: a temp extension outside the repo whose loader `resolve` raises `PluginUsageError`; set `FABRIEK_FANOUT_TOKEN` and ensure `FABRIEK_FANOUT_PARENT_TOKEN` is unset so `_runs_in_place()` chooses `_run_single` (otherwise `main` dispatches to `run_fanout`, which never calls `resolve`); `main([pipeline, "--bad", "--dry-run"]) == 2`; stderr names the error; no traceback hint.
- `tests/sample_ext.py` and `tests/test_registry.py`: no source change; the base `DocumentLoader` protocol and `add_document_loader` keep `EmptyDocsLoader` and `_Loader` working.

## Verification plan

- Run `python -m pytest tests/test_plugin_api_contract.py tests/test_plugin_loader.py tests/test_fanout.py tests/test_cli.py tests/test_registry.py tests/test_plugin_docs.py -q`.
- Run `python -m pytest tests/ -m "not docker" -q`.
- Run `python -m pytest tests/test_repo_ascii.py -q`.
- Manual imports: `from fabriek.plugin import FanoutEntry, default_slug, DocumentLoader, FanoutCapableLoader, DocumentLoaderRegistry, PluginUsageError`; `from fabriek.plugin.loaders import ...`; `from fabriek.engine.fanout import FanoutEntry, default_slug` (internal re-export).
- Grep `class FanoutEntry` only in `src/fabriek/engine/fanout.py` and `src/fabriek/plugin/loaders.py`: the public definition appears once, and the engine keeps only the re-export. `src/fabriek/core/fanout/model.py:49` has a separate aggregate `FanoutEntry` (fields `repo`, `slug`, `label`, `branch`, `state`) that this plan does not touch; do not confuse or remove it. Grep `def default_slug` and `class DocumentLoader` the same way: one public definition each, engine re-export only. Grep `Document-only extensions keep working unchanged`: zero hits.
- End-to-end: a temp consumer-style extension importing from `fabriek.plugin` passes the audit and `fabriek fanout --dry-run` prints its entry; a temp extension importing `fabriek.engine.fanout` is rejected.
- Confirm `git diff --name-only` contains no `pyproject.toml` or `CHANGELOG.md`.

## Out of scope

- Consumer repo changes. The one-line import change lives there; pin 1.1.0 or vendor the two symbols as a one-release shim until this ships.
- Exporting `FanoutPlan`, the worktree executor, the token protocol, or fanout grouping.
- Narrowing the audit to backends or adding a compatibility allow for `fabriek.engine.fanout`.
- Requiring `api_version` on document loaders.
- Plugin discovery or entry points, tools/actions registration, or a generic extension registry.
- `CHANGELOG.md` or `pyproject.toml` edits, including the 2.0.0a1 attribution fix (release-only PR).
- Historical docs/specs and the `aidlc-docs` unit-14 record.

## Sequencing

- TDD order: add the failing tests for the incident rejection, public acceptance, entry validation, and exit codes; then add `src/fabriek/plugin/loaders.py` and the public re-exports; then move the definitions in `engine/fanout.py` and `engine/registry.py`; then wire validation and the exit codes; then update the built-in imports and docs; then run the gates.
- This is a normal Fabriek PR, not a tooling path; no human commit is needed for implementation. Do not commit, push, or merge without explicit instruction.
- Before running this plan through the fanout: commit the plan on the base ref the run uses (`--base-ref`, default `HEAD`) and make sure that commit contains `planning-docs/089-public-document-loader-contract.md`. The fanout worktree is a checkout of that commit, so an untracked plan fails in the child with `Plan doc not found: <worktree>/planning-docs/089-public-document-loader-contract.md`. The plan document itself is committed; that is not an implementation commit.
- A failed fanout leaves `../fanout-<slug>` and `loop/fanout/<slug>`. Remove both before rerunning: `git worktree remove ../fanout-<slug>` and `git branch -D loop/fanout/<slug>`. The failed run creates no implementation work, so both are safe to delete after checking `git -C ../fanout-<slug> status --short` is empty.
- If the consumer needs an immediate unblock before this ships, pin fabriek 1.1.0 (verified: it has `fanout`, `--env`, and the cross-repo manifest) or vendor `FanoutEntry` and `default_slug` as a one-release shim. The durable route is this plan, then the consumer changes one import line.

## Decisions (recorded ready)

1. Publish the loader contract from `fabriek.plugin.loaders`, re-exported from `fabriek.plugin`.
2. Move `FanoutEntry` and `default_slug`; keep engine re-exports for internal callers, not for consumer plugins.
3. Add `DocumentLoaderRegistry` rather than `PluginRegistry.add_document_loader`.
4. Split `DocumentLoader` and `FanoutCapableLoader`; keep `default_source_slug` and `sources` as optional hooks.
5. Add `PluginUsageError`; `FanoutUsageError` subclasses it; `run_fanout` and `main` map it to exit 2.
6. Validate plugin entries by attribute: an already-safe slug, a non-empty label, and a string-sequence invocation; return normalized `FanoutEntry`; no `isinstance` check.
7. Keep the audit strict; update its wording and the false doc claim.
8. Built-ins import the public path; internal engine imports stay internal.
9. Do not touch `CHANGELOG.md` or `pyproject.toml`; the release guard owns release metadata.
10. Consumer migration is a separate PR; pin 1.1.0 is the immediate unblock.

## Review findings (recorded ready)

Round 1, 2026-12-07, two reviewers under `deepseek/deepseek-v4-pro`. No Critical findings.

- Important: `src/fabriek/engine/plugin_audit.py` was missing from the Files list although design 7 requires its docstring and error-message edits. Applied: added to Modify and removed from Read-only context.
- Important: the verification grep "`class FanoutEntry` appears once" was false because `src/fabriek/core/fanout/model.py:49` defines a separate aggregate `FanoutEntry`. Applied: scoped the grep to `engine/fanout.py` and `plugin/loaders.py`, and added the explicit note that the core model is untouched.
- Important: the single-run exit-2 test would route through `run_fanout` because `_runs_in_place()` is false in a normal checkout, so `loader.resolve` would never run. Applied: the test now sets `FABRIEK_FANOUT_TOKEN` and clears `FABRIEK_FANOUT_PARENT_TOKEN` to force `_run_single`.
- Minor: line references drifted from the tree. Applied: `_SLUG_INVALID` 74 to 71, `FanoutEntry` 82-90 to 82-88, `default_slug` 120-131 to 120-130, `DocumentLoader` 31-64 to 31-59.
- Minor: `DocumentLoaderRegistry` needs `@runtime_checkable` for the acceptance test's `isinstance` assertion. Applied: design 3 states it.
- Minor: the Evidence section stated the consumer's file:line as fact while Assumptions marked it unverified. Applied: Evidence now says the path is reported, not verified.

Round 2, same reviewers. Both re-read the updated plan and the tree. No Critical or Important findings; all round 1 fixes verified (the `plugin_audit.py` Modify entry, the scoped definition greps, the corrected line references, `@runtime_checkable` on `DocumentLoaderRegistry`, the token prerequisite for the single-run exit-2 test, and the unverified consumer path). The reviewers also confirmed the audit message edit is not pinned by a test that would break, and that the `validate_entries` return-type change has no identity-based test dependants. No re-review after round 2.
