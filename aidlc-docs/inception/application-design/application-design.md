# Unit 14 Application Design - Public Backend Plugin API

**Status:** GENERATED - AWAITING APPROVAL (2026-12-06)

## Purpose

Define a stable public surface for backend plugins while keeping Fabriek's orchestration, run state, fanout, and view models shared and backend-agnostic.

## Design decisions

1. `fabriek.plugin` lives inside the main Fabriek distribution. A separate plugin API distribution is deferred. Plugins import only `fabriek.plugin`; the loader audits imports and contract tests pin the surface.
2. Public contracts use `typing.Protocol` plus frozen dataclasses. Plugins do not subclass a Fabriek base class.
3. Registration mirrors document extensions: explicit `module:Class` refs in the pipeline `extensions:` list, `Extension.register(registry)`, and a public `PluginRegistry.add_backend(provider)`. There is no entry-point discovery.
4. Docker remains built in and is the default. It implements the public provider and session protocols through an adapter. A future unit may extract it to `src/fabriek/plugins/docker/`.
5. The shipped local backend is a bundled plugin under `src/fabriek/plugins/local/`, not an example. It proves the same registration path a future Docker plugin will use.
6. Conformance is an in-repo seam, `fabriek.plugin.conformance.run_conformance(provider)`. It is not a separate package or CLI. Fabriek CI runs it against Docker and the bundled local plugin.
7. Version negotiation uses one public API-version constant and a declared major on each provider. Fabriek accepts the same major, supports every minor on that major, and refuses incompatible plugins at load with both versions named.
8. Backend configuration is one explicit `PluginConfig` mapping in `pipeline.yaml`. The plugin owns its schema and authentication. Core never injects inherited environment variables, control-plane credentials, or secret-store access.
9. Documentation is a release gate: `docs/plugin-api.md`, the PyPI README section, the GitHub Pages site, the bundled local plugin, and a complete AKS-oriented walkthrough must let an external agent build and select an AKS backend without reading Fabriek source.
10. Contract compatibility uses explicit snapshot tests plus Hypothesis properties for serialization round trips, mapping and idempotence invariants, signature and field invariants, and generator quality. It is a release blocker.

## Component view

```text
Operator/pipeline
  -> CLI --backend + pipeline backend config
  -> EngineComposition
  -> PluginRegistry
  -> Docker (built in) or bundled local plugin or extension plugin
  -> BackendProvider.open
  -> BackendSession lifecycle and log stream
  -> shared orchestration, run state, fanout, view
```

## Logging boundary

Streaming logs are mandatory. The public session exposes an async log stream of `LogEvent` values. Core consumes the stream and feeds the existing live view and history path. A provider that cannot stream logs fails conformance and is refused for unit 14.

## Authentication boundary

The plugin owns backend authentication. It receives only `PluginConfig` and documented execution inputs. It may read a kubeconfig path, use workload identity, use an API key, or use a credential file. Core does not acquire cloud credentials, refresh tokens, or pass its control-plane token. Missing or invalid credentials raise the public backend error taxonomy and fail the run before execution.

## Requirements traceability

| Requirement area | Design evidence |
|---|---|
| Public module and import surface | PluginContract, dependency matrix, loader audit |
| Registration | PluginRegistry, PluginLoader, explicit `extensions:` refs |
| Selection and diagnostics | BackendSelection, `--backend`, `backend list`, `backend inspect` |
| Lifecycle and execution facts | BackendProvider, BackendSession, request and result values |
| Mandatory logs | `LogEvent` and `BackendSession.logs` |
| Capabilities | `BackendCapabilities`; core fails loudly on unsupported required operations |
| Version compatibility | API-version constant, declared major, load-time refusal |
| Configuration and auth | `PluginConfig` in `pipeline.yaml`; plugin-owned auth |
| Bundled plugin | `src/fabriek/plugins/local/`; Docker remains built in |
| Conformance and documentation | `run_conformance`, plugin-api docs, PyPI README, GitHub Pages, AKS walkthrough |
| Contract stability | snapshot tests and Hypothesis properties as release blockers |


### Requirement IDs

| Requirement | Design evidence |
|---|---|
| FR-14.1 | Public module `fabriek.plugin`; PluginContract; dependency matrix and loader audit |
| FR-14.2 | PluginContract value types, protocols, capabilities, and error taxonomy |
| FR-14.3 | Version compatibility rule; API-version constant; load-time refusal |
| FR-14.4 | Contract stability; snapshot and Hypothesis tests |
| FR-14.5 | Registration; PluginRegistry; PluginLoader; explicit `extensions:` refs |
| FR-14.6 | PluginRegistry in `fabriek.plugin`; no engine internals |
| FR-14.7 | PluginRegistry deterministic lookup; duplicate and unknown names fail |
| FR-14.8 | BackendSelection; `--backend`; `backend list`; `backend inspect`; Docker default |
| FR-14.9 | BackendSelection fanout rule; one backend per invocation |
| FR-14.10 | BackendProvider and BackendSession async lifecycle |
| FR-14.11 | BackendCapabilities; optional import, export, cancel, remote status |
| FR-14.12 | LogEvent and BackendSession.logs; mandatory stream |
| FR-14.13 | PluginContract boundary; core owns traversal, retries, verdicts, fanout, view |
| FR-14.14 | PluginConfig; explicit inputs; no inherited environment or core credentials |
| FR-14.15 | Plugin-owned authentication; no core cloud credentials or token broker |
| FR-14.16 | Plugin documentation of kubeconfig, workload identity, API key, or credential file |
| FR-14.17 | Public backend error taxonomy; fail, cleanup, no false success, bounded cancellation |
| FR-14.18 | Trust documentation; in-process operator privileges; plugin owns sandboxing |
| FR-14.19 | Bundled local backend; trusted unsandboxed local execution |
| FR-14.20 | Docker adapter; built-in default; public conformance suite |
| FR-14.21 | Bundled local plugin under `src/fabriek/plugins/local/`; real execution and logs |
| FR-14.22 | Conformance seam; CI runs Docker and the bundled local plugin |
| FR-14.23 | Conformance is self-service, not approval or support |
| FR-14.24 | Only technical gates are version compatibility and capabilities |
| FR-14.25 | PyPI and linked docs acceptance criterion for an external AKS backend |
| FR-14.26 | Documentation coverage: imports, registration, lifecycle, errors, auth, logs, packaging, AKS walkthrough |
| NFR-14.1 | Version compatibility: same major, all minor releases |
| NFR-14.2 | Contract-compatibility tests: imports, signatures, round trips, errors, versions |
| NFR-14.3 | Dependency direction; self-contained `fabriek.plugin`; loader AST audit |
| NFR-14.4 | No new runtime dependency; standard library only |
| NFR-14.5 | Failure correctness; no silent success or partial success |
| NFR-14.6 | Bounded cancellation and cleanup; cancelled runs never succeed |
| NFR-14.7 | No inherited environment, secret store, or control-plane credential; no credential logs |
| NFR-14.8 | Trust clarity in documentation |
| NFR-14.9 | Diagnostics name backend and reason for selection, registry, version, and capability errors |
| NFR-14.10 | Documentation gate is a release blocker |
| NFR-14.11 | Hypothesis round trips and invariants for public values and mappings |
| NFR-14.12 | Existing Docker default journey, pipeline format, and CLI behavior are additive |
| NFR-14.13 | Public module ships in the main `fabriek` distribution; no separate install |

## Out of scope

- Kubernetes/AKS backend implementation, which belongs to unit 15.
- Extracting Docker into a plugin in this unit.
- A separate plugin API distribution.
- Entry-point discovery or a plugin marketplace.
- Plugin-specific UI or a second view model.
