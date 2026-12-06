# Unit 14 Services - Public Backend Plugin API

**Status:** GENERATED - AWAITING APPROVAL (2026-12-06)

## Descent audit

This unit does not introduce a service layer. The existing graph, stage nodes, `StepExecutor`, run aggregate, fanout aggregate, and view read model remain the application services. The new public plugin surface is a set of ports and value types, plus one conformance library function.

| Candidate service | Decision | Reason |
|---|---|---|
| Plugin conformance orchestration | Library function, not a service | `run_conformance(provider)` is a test and release helper. It has no persistence, routing, or lifecycle of its own. |
| Backend selection | Composition concern | The CLI and `EngineComposition` resolve a provider. They do not own run state or pipeline traversal. |
| Plugin loading and import audit | Infrastructure | `PluginLoader` is an extension loader. It registers providers and rejects unsafe imports. |
| Docker conformance bridge | Adapter | The Docker provider and session implement the public protocols. They do not gain service responsibilities. |
| Bundled local backend | Adapter plugin | It supplies local execution mechanics and facts. It does not own orchestration or view shape. |
| Contract compatibility | Test and release gate | Snapshot and property-based tests are not runtime services. |

## Application flow

1. The operator selects a backend with `--backend` or accepts the Docker default.
2. The engine loads explicit extension refs from `extensions:` and calls `register(registry)`.
3. A plugin calls `registry.add_backend(provider)`.
4. `EngineComposition` registers Docker, the bundled local plugin, and extension providers.
5. The selected provider opens one run-scoped session.
6. The shared orchestration drives the session lifecycle and consumes its log stream.
7. The plugin returns execution facts. Core owns routing, retries, verdicts, run state, fanout, and views.

No repository or ORM abstraction is introduced. No database schema is changed by this unit.
