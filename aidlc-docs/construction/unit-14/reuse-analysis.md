# Reuse Analysis - unit-14 - Public Backend Plugin API

Date: 2026-12-06. Stage: CONSTRUCTION / Keep it DRY.

- Unit: unit-14 - Public Backend Plugin API
- Intent: `aidlc-docs/unit-14-intent-public-plugin-api.md`
- Requirements: `aidlc-docs/inception/requirements/unit-14-requirements.md`
- Functional Design: `aidlc-docs/construction/unit-14/functional-design/`
- Execution plan: `aidlc-docs/inception/plans/execution-plan.md`
- Template: `aidlc-docs/construction/reuse-analysis-template.md`

## Capability and Component Inventory

| Capability | Source (intent / requirement / FD) | Existing candidate(s) (file:line) | Decision | Exact files / flow | Integration point | Justification for new | Tests / verification |
|------------|------------------------------------|-----------------------------------|----------|--------------------|-------------------|-----------------------|----------------------|
| Public plugin module and import surface | FR-14.1, FR-14.2, NFR-14.3, NFR-14.13; FD domain entities | `src/fabriek/core/backend/contract.py:1-162` is internal; no `fabriek.plugin` module exists | New | `src/fabriek/plugin/__init__.py`, `src/fabriek/plugin/contract.py`; public re-exports only | External plugins import `fabriek.plugin`; engine imports public types for compatibility | The only existing contract is internal and imports engine-facing names; exposing it directly would leak `fabriek.core` and add a second public path. The public module is a thin facade over the generalized contract. | `tests/test_plugin_api_contract.py`, import-surface snapshot |
| Public value types and protocols | FR-14.2, FR-14.10, NFR-14.2; FD domain entities | `BackendCapabilities` `src/fabriek/core/backend/contract.py:31`, `src/fabriek/core/backend/contract.py:46`, `src/fabriek/core/backend/contract.py:74`, `src/fabriek/core/backend/contract.py:94`, `src/fabriek/core/backend/contract.py:125`, `src/fabriek/core/backend/contract.py:144` | Generalize | Move public-safe definitions to `src/fabriek/plugin/contract.py`; keep compatibility imports from `src/fabriek/core/backend/contract.py` | Core uses the public definitions through the re-export; engine does not define a parallel contract | N/A - generalized, not new | Existing contract tests plus public alias tests |
| Plugin descriptor identity | FR-14.1, FR-14.3, FR-14.7; FD `PluginDescriptor` | `BackendProvider` at `src/fabriek/core/backend/contract.py:144` has name and capabilities only; `BackendRegistry` stores providers, not descriptors | New | `src/fabriek/plugin/contract.py` `PluginDescriptor` frozen value object | Loader creates descriptor before registration; registry stores it for `backend list` and `backend inspect` | No existing type carries `module_ref`, API version, capabilities, factory, and source together. A descriptor is required for load-time diagnostics and deterministic inspection. | `tests/test_plugin_registry.py` descriptor fields and duplicate rejection |
| Plugin registry | FR-14.5, FR-14.6, FR-14.7; FD `PluginRegistry` | `src/fabriek/core/backend/registry.py:13` `BackendRegistry` already registers, rejects duplicates, resolves names, and lists them | Generalize | Extend `BackendRegistry` with `add_backend(provider)` and descriptor metadata; make it implement the public `PluginRegistry` protocol | The engine extension loader calls `add_backend`; CLI list and inspect read descriptors | N/A - generalized existing registry; no second registry | `tests/test_core_backend_registry.py`, `tests/test_plugin_registry.py` |
| Explicit registration bridge | FR-14.5, FR-14.6, NFR-14.3 | `src/fabriek/engine/registry.py:185` `add_document_loader`, `:245` `load_extensions`; `src/fabriek/core/config.py:717` `extensions` | Extend | Add `Registry.add_backend` delegating to the backend registry; `load_extensions` calls it after import and version checks | Pipeline `extensions:` refs load through the existing extension path; no new `backends:` list | N/A - extended existing path | `tests/test_extension_backend_registration.py`, existing extension tests |
| Public import audit | NFR-14.3, FR-14.1; FD `PluginLoader` | `load_extensions` workspace refusal at `src/fabriek/engine/registry.py:245`; `tests/test_core_import_direction.py`, `tests/test_engine_import_direction.py` | Extend | Add public-module import audit to the loader; reuse the existing workspace-resident refusal and import-guard test pattern | Loader rejects internal imports and literal dynamic-import targets before registration | N/A - extended existing guards | New public import audit tests plus existing import-direction tests |
| Backend CLI selection and diagnostics | FR-14.8, FR-14.9, NFR-14.9 | `src/fabriek/engine/cli.py` has no `--backend`; `src/fabriek/engine/compose.py:33` `build_backend_registry`, `:57` `select_backend` | New | Add `--backend` to run and fanout; add `backend list` and `backend inspect`; reuse argparse and compose selection | CLI selects the backend; fanout passes one selection to all entries | No existing user-facing backend selector or diagnostics command exists. The internal `select_backend` is a composition function, not a CLI surface. | `tests/test_cli_backend.py`, `tests/test_cli_cluster.py` compatibility |
| Backend composition and selection | FR-14.8, FR-14.9; FD `BackendSelection` | `src/fabriek/engine/compose.py:33` `build_backend_registry`, `:57` `select_backend` | Reuse | Reuse the existing composition root and selection function; add a selection value object at the CLI boundary | Engine composition builds the registry; CLI and fanout call `select_backend` | N/A - reused | `tests/test_engine_composition.py`, `tests/test_fanout_backend_selection.py` |
| Session lifecycle | FR-14.10, FR-14.11; FD `BackendSession` | `src/fabriek/backends/docker/session.py` `DockerBackendSession`; `tests/support/host_backend.py` host session; `src/fabriek/core/backend/contract.py:125` protocol | Extend | Add public `logs` and informational status to the shared protocol; keep Docker and local sessions implementing the same operations | Engine drives prepare, provision, execute, export, cancel, close; plugin supplies mechanics | N/A - extended existing lifecycle | Existing backend session tests plus public lifecycle tests |
| Execution log stream | FR-14.12; FD `LogEvent` | `BackendResult.stdout` and `stderr` at `src/fabriek/core/backend/contract.py:94`; viz log readers consume text, not public events | New | `src/fabriek/plugin/contract.py` `LogEvent`; session `logs` stream | Sessions emit ordered events; existing viz projection consumes them | No incremental public event type exists. `BackendResult` is terminal and cannot represent progress or ordered events. | `tests/test_plugin_logs.py`, conformance log assertions |
| Plugin configuration value | FR-14.14, FR-14.15; FD `PluginConfig` | `BackendOpenRequest.metadata` at `src/fabriek/core/backend/contract.py:46` is an internal untyped mapping | New | `src/fabriek/plugin/contract.py` immutable `PluginConfig`; `BackendOpenRequest` carries it | Loader/CLI passes explicit config; plugin validates its own keys | `metadata` is internal, mutable in practice, and carries no public immutability or validation contract. A public value object is required. | `tests/test_plugin_config.py`, immutability and round-trip properties |
| Docker conformance adapter | FR-14.20; FD `DockerBackendProvider` | `src/fabriek/backends/docker/provider.py:38` `DockerBackendProvider`; `src/fabriek/backends/docker/session.py` `DockerBackendSession` | Extend | Implement public `api_version`, descriptor metadata, and logs; keep existing provider and session behavior | Built-in registry registers Docker as the default; conformance runs against it | N/A - extended existing adapter | `tests/test_docker_backend_package.py`, `tests/test_plugin_conformance.py` |
| Bundled local backend plugin | FR-14.19, FR-14.21; FD bundled plugin | `tests/support/host_backend.py` is a test-only host processor with bounded timeouts and logs | Generalize | Move the execution implementation to `src/fabriek/plugins/local/`; tests use the bundled plugin or a thin test wrapper | The plugin registers through the normal extension path and is selected by name | N/A - generalized the test host backend into the shipped bundled plugin; no second host implementation | `tests/test_bundled_local_plugin.py`, `tests/test_host_backend.py`, `tests/test_run_lifecycle.py` |
| Conformance seam | FR-14.22, FR-14.23; FD `run_conformance` | No `run_conformance` in `src`; existing backend tests are internal at `tests/test_run_pipeline_backend.py`, `tests/test_docker_backend_package.py` | New | `src/fabriek/plugin/conformance.py`; `run_conformance(provider)` returns structured result | External authors call it from their tests; Fabriek CI calls it against Docker and the bundled plugin | Existing tests are not a public library and cannot be imported by external authors. A public seam is required; it reuses the same lifecycle assertions and provider contracts. | `tests/test_plugin_conformance.py`, CI conformance run |
| Contract compatibility tests | FR-14.4, NFR-14.2, NFR-14.11 | `tests/test_core_backend_contract.py`, `tests/test_core_backend_registry.py`, `tests/test_engine_composition.py`, `tests/test_unit7_pbt.py` | Extend | Add public import, signature, dataclass field, error, version, and serialization tests; reuse Hypothesis suite patterns | CI release gate | N/A - extended existing tests | New tests plus existing contract tests |
| Property-based tests | NFR-14.11 | `tests/test_unit7_pbt.py`, `tests/test_unit5_pbt.py` use Hypothesis | Extend | Add public value round-trip, config mapping, capability, registration, and selection properties | CI | N/A - extended existing PBT suite | New PBT module |
| Version compatibility check | FR-14.3, NFR-14.1, FD version rules | `pyproject.toml` package version and `fabriek/.engine-version` are release versions, not a plugin API version | New | `src/fabriek/plugin/__init__.py` `API_VERSION`; descriptor major check in loader | Loader refuses incompatible major at load | No plugin API version exists. Release versions cannot express the plugin contract major/minor policy. | `tests/test_plugin_version.py` |
| Documentation surface | FR-14.25, FR-14.26, NFR-14.10 | `docs/pipeline.md`, `docs/authoring.md`, `docs/setup.md`; no `docs/plugin-api.md` | New | `docs/plugin-api.md` plus PyPI README, GitHub Pages update, AKS walkthrough | Release documentation gate | No existing document covers the public plugin contract or the AKS author journey. Existing docs describe pipeline/runtime use, not plugin authoring. | Documentation checklist, external-agent walkthrough |
| One backend per fanout | FR-14.9; FD `BackendSelection` | `src/fabriek/engine/fanout.py` local parent/child launcher; `engine/compose.py` selection | Extend | Add one selection value to the fanout entry point and pass it to every child | Fanout parent selects once; no per-entry backend | N/A - extended existing fanout | `tests/test_fanout_backend_selection.py` |
| Existing import guards | NFR-14.3 | `tests/test_core_import_direction.py`, `tests/test_engine_import_direction.py` | Extend | Add public-module direction checks and relative/aliased import resolution | CI dependency gate | N/A - extended existing guards | New public guard tests |

## Search Log

| Area searched | Search / command | Candidates found |
|---------------|------------------|------------------|
| Core backend contract | `git grep -n -E 'class BackendRegistry|class BackendProvider|class BackendSession|class BackendOpenRequest|class BackendResult|class BackendCapabilities|class ExecutionRequest' -- src tests` | `src/fabriek/core/backend/contract.py:31,46,74,94,125,144`; `src/fabriek/core/backend/registry.py:13` |
| Extension registration | `git grep -n -E 'def add_document_loader|def load_extensions|class Registry' -- src tests` | `src/fabriek/engine/registry.py:137,185,245` |
| Backend composition | `git grep -n -E 'build_backend_registry|select_backend' -- src tests` | `src/fabriek/engine/compose.py:33,57`; `src/fabriek/backends/docker/backend.py:540` |
| Docker adapter | `git grep -n -E 'class DockerBackendProvider|class DockerBackendSession' -- src tests` | `src/fabriek/backends/docker/provider.py:38`; `src/fabriek/backends/docker/session.py` |
| Host backend | `git grep -n 'host_backend' -- src tests` | `tests/support/host_backend.py`; `tests/test_host_backend.py`; `tests/test_run_lifecycle.py`; `tests/test_run_pipeline_backend.py`; `tests/test_stage_executor_path.py` |
| Plugin API names | `git grep -n -E 'LogEvent|PluginConfig|PluginRegistry|run_conformance|add_backend|backend list|--backend|plugin-api' -- src tests docs frontend fabriek tools qa` | None |
| Existing registries | `git grep -n -E 'class .*Registry' -- src tests` | `src/fabriek/core/backend/registry.py:13`; `src/fabriek/engine/registry.py:137`; test-only registries at `tests/test_isolation.py:2153`, `tests/test_provider_wire.py:39` |
| Existing docs | `git grep -n 'plugin-api' -- docs` | None |
| Pipeline extensions | `git grep -n 'extensions:' -- src/fabriek/core/config.py fabriek/pipeline.yaml` | `src/fabriek/core/config.py:717`; `fabriek/pipeline.yaml` extension entry |
| PBT | `git grep -n 'Hypothesis\|hypothesis' -- tests pyproject.toml` | `tests/test_unit7_pbt.py`; `tests/test_unit5_pbt.py`; `pyproject.toml` dev dependency |
| Import guards | `git grep -n 'import_direction' -- tests src` | `tests/test_core_import_direction.py`; `tests/test_engine_import_direction.py` |

## Decision Summary

| Decision | Count | Notes |
|----------|-------|-------|
| Reuse | 1 | `engine/compose.py` composition and selection |
| Extend | 8 | registry bridge, import audit, session lifecycle, Docker adapter, contract tests, PBT, fanout selection, import guards |
| Generalize | 3 | public contract types, backend registry, test host backend into bundled plugin |
| New | 8 | public module, PluginDescriptor, CLI diagnostics, LogEvent, PluginConfig, conformance seam, API version, docs |
| Delete/merge | 0 | No duplicate implementation remains; the test host backend is generalized, not deleted. |

## Reuse Findings

| Rule | Finding | Resolution |
|------|---------|------------|
| DRY-01 | None. Every capability is sourced from FR-14.x, NFR-14.x, or the FD artifacts. | N/A - no finding. |
| DRY-02 | None. Every component has one decision. Every new item names the candidates examined and the specific mismatch. | N/A - no finding. |
| DRY-03 | The execution plan still described a separate `fabriek-plugin-api` distribution and a local example plugin, contradicting Q1 B and Q-AD5. | Updated the execution plan to the in-distribution `fabriek.plugin` module and bundled local backend plugin; FD `business-rules.md` now records the reuse points. |
| DRY-04 | Potential duplicates: a second `PluginRegistry` beside `BackendRegistry`, and a bundled local plugin beside `tests/support/host_backend.py`. | Resolved by generalizing `BackendRegistry` to implement the public registry protocol and generalizing the test host backend into `src/fabriek/plugins/local/`. No duplicate remains. |

## Duplicate Implementations

| Capability | Existing implementation (file:line) | Competing implementation (file:line) | Resolution |
|------------|-------------------------------------|--------------------------------------|------------|
| Named backend registry | `src/fabriek/core/backend/registry.py:13` `BackendRegistry` | Proposed `PluginRegistry` | Generalize: `BackendRegistry` implements the public `PluginRegistry` protocol; no second registry. |
| Host process execution | `tests/support/host_backend.py` test host backend | Proposed bundled local plugin | Generalize: move the implementation to `src/fabriek/plugins/local/`; tests use the bundled plugin or a thin wrapper. |
| Extension loader | `src/fabriek/engine/registry.py:245` `load_extensions` | Proposed separate backend loader | Extend: `load_extensions` calls `add_backend`; no second loader. |
| Conformance assertions | Existing backend tests | Proposed `run_conformance` | New public seam, but it reuses the same lifecycle contracts and is the only public conformance entry point. No duplicate test suite. |

## Plan and Functional Design Updates

- **Execution plan**: `aidlc-docs/inception/plans/execution-plan.md` - updated to remove the separate distribution, name the in-distribution public module, and add the reuse points to the module sequence and success criteria.
- **Functional Design**: `aidlc-docs/construction/unit-14/functional-design/business-rules.md` - added `## Files and Reuse Points` naming the registry, contract, loader, Docker adapter, bundled local plugin, conformance seam, and test/guard reuse. Design amendments: none beyond the reuse points; Q1 B and Q-AD5 were already recorded.
- **Audit**: `aidlc-docs/audit.md` - Keep it DRY entry with the review gate and the DRY-03/DRY-04 resolutions.

## Approval

- **Reviewed by**: Fabriek planning agent (tree and path review)
- **Approved at**: 2026-12-06T20:22:05Z (user: "approved")
- **Audit entry**: `aidlc-docs/audit.md` - 2026-12-06T20:22:05Z Keep it DRY approval.
