# Unit-14 Tech Stack Decisions

> **Status: NFR REQUIREMENTS APPROVED (2026-12-06T20:29:59Z). User: "approve and continue".**

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-12-06. Sources: the
answers in `aidlc-docs/construction/plans/unit-14-nfr-requirements-plan.md`,
the approved unit-14 requirements, the approved Application Design, and the
approved Functional Design.

| ID | Decision | Choice | Rationale |
| --- | --- | --- | --- |
| TS-14.1 | Public module location | The public contract lives in `fabriek.plugin` inside the main `fabriek` distribution. No separate plugin-api distribution in unit 14. | Fabriek is installed with its plugins. A separate distribution adds packaging and release overhead without a current consumer. Q1 B. |
| TS-14.2 | Contract shape | `typing.Protocol` interfaces plus frozen dataclasses for requests, results, capabilities, configuration, errors, and log events. | No plugin must subclass a Fabriek base class. Q-AD2 A. |
| TS-14.3 | Import audit | Static AST scan of the plugin module tree, including literal `importlib.import_module` and `__import__` targets. Standard library only. | Catches accidental internal coupling without adding a runtime import hook or a new dependency. Q-NFR1 A. |
| TS-14.4 | Conformance seam | In-repo `fabriek.plugin.conformance` with `run_conformance(provider)`. No separate package or CLI. | Gives external authors one seam and keeps CI and local use on the same path. Q-AD6 A. |
| TS-14.5 | Contract test stack | Existing pytest plus Hypothesis; clean-venv wheel install and minimal plugin import test. | No new test framework. The clean-venv test proves the published wheel contains the public module. Q-NFR4 A. |
| TS-14.6 | Observability | Structured core lifecycle events and the mandatory public `LogEvent` stream. Configuration key names and presence only, never values. | Gives useful diagnostics without leaking credentials or plugin-provided values. Q-NFR5 A. |
| TS-14.7 | Plugin configuration | Top-level backend configuration mapping in `pipeline.yaml`, passed as immutable `PluginConfig`. Existing YAML and Pydantic loading. | One canonical operator location; the plugin owns its schema and authentication. Q-AD8 A. |
| TS-14.8 | Adapter implementation | Built-in Docker adapter behind the public protocols; bundled local host-process plugin under `src/fabriek/plugins/local/`. Existing `core/backend` and subprocess primitives. | Reuses the unit-7 seam and proves a second adapter without a new runtime dependency. Q-AD4 A, Q-AD5 A. |
| TS-14.9 | Runtime baseline | Python >=3.12. No new runtime dependency. Existing pins and lock file remain. | Preserves the supported setup and supply chain. NFR-14.4. |
| TS-14.10 | Documentation stack | `docs/plugin-api.md`, PyPI README, GitHub Pages update, bundled local plugin walkthrough, and complete AKS-oriented walkthrough. | Documentation is a release blocker and must be usable by an external agent without Fabriek source. Q-AD9 A. |

## Carried-over existing decisions

- Python >=3.12; pydantic for configuration and validation.
- OpenHands SDK and tools remain pinned at `~=1.17.0` under `COMPAT-SHIMS.md`.
- Docker remains the built-in default backend and the current local journey.
- SQLite run state and loop checkpoints remain the persistence path.
- Hypothesis remains the property-based testing framework.
- The viz consumes the shared view model; unit 14 adds no new UI.

## Deferred

- Extracting the public module into a separate `fabriek-plugin-api` distribution.
- Extracting Docker into `src/fabriek/plugins/docker/` as a bundled plugin.
- The Kubernetes/AKS external plugin and cloud orchestration in unit 15.
- Entry-point discovery, a plugin marketplace, and untrusted out-of-process plugin sandboxing.
