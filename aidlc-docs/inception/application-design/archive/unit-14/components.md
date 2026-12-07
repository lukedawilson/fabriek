# Unit 14 Components - Public Backend Plugin API

**Status:** GENERATED - AWAITING APPROVAL (2026-12-06)

## Component inventory

| Component | Responsibility | Visibility | Home |
|---|---|---|---|
| PluginContract | Defines the public provider and session protocols, request and result values, capabilities, configuration, log events, and error taxonomy. | Public | `src/fabriek/plugin/` |
| PluginRegistryContract | Defines the public `PluginRegistry` protocol with `add_backend(provider)`. | Public | `src/fabriek/plugin/registry.py` |
| ConformanceSeam | Exposes `run_conformance(provider)` so Fabriek CI and external authors can run the same contract checks. | Public | `src/fabriek/plugin/conformance.py` |
| PluginConfig | Carries the explicit, opaque backend configuration mapping supplied in `pipeline.yaml`. | Public | `src/fabriek/plugin/config.py` |
| PluginLoader | Loads explicit `module:Class` extension references from `extensions:`, calls `register(registry)`, and registers backends through the public registry protocol. | Internal | `src/fabriek/engine/registry.py` |
| PluginImportAudit | Rejects plugin imports of Fabriek internals and literal `importlib` or `__import__` targets outside `fabriek.plugin`. | Internal | plugin loader and conformance seam |
| BackendSelection | Implements `--backend`, `backend list`, and `backend inspect`; Docker is the default. | Internal | `src/fabriek/engine/cli.py`, `src/fabriek/engine/compose.py` |
| DockerBackendAdapter | Adapts the existing internal Docker provider and session to the public protocols while keeping Docker built in. | Internal implementation of public contract | `src/fabriek/backends/docker/` |
| BundledLocalBackend | Bundled local host-process plugin implementing the public contract, used as the shipped local execution choice. | Bundled plugin | `src/fabriek/plugins/local/` |
| EngineComposition | Builds the backend registry with Docker, the bundled local plugin, and extension-registered plugins. | Internal | `src/fabriek/engine/compose.py` |
| ContractCompatibilitySuite | Pins public imports, signatures, dataclass fields, errors, version values, and serialization round trips. | Test and release gate | `tests/plugin_contract/` |
| DocumentationSurface | Publishes `docs/plugin-api.md`, the PyPI README section, the GitHub Pages update, and the AKS-oriented walkthrough. | Public | `docs/`, `README.md`, docs site |

## Boundary notes

- `fabriek.plugin` is the only import surface a plugin may use.
- Docker remains built in for unit 14. It implements the public protocols through an adapter.
- The bundled local backend is a plugin, not an example. It proves the same registration and execution path that a future Docker plugin will use.
- The conformance seam is a public library function, not a separate package or CLI.
- The engine owns pipeline traversal, retries, verdicts, run state, fanout grouping, and view models. A backend supplies execution mechanics and execution facts only.
- Streaming logs are mandatory. A backend without a log stream fails at load or conformance time.
