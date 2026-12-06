# Unit-14 Functional Design Plan - Public Backend Plugin API

**Stage**: CONSTRUCTION - Functional Design

**Status**: APPROVED (2026-12-06). User: "approved".

**Inputs**:
- `aidlc-docs/inception/requirements/unit-14-requirements.md` (approved 2026-12-06T18:51:56Z)
- `aidlc-docs/inception/application-design/application-design.md` (approved 2026-12-06T19:55:50Z)
- `aidlc-docs/inception/application-design/components.md`
- `aidlc-docs/inception/application-design/component-methods.md`
- `aidlc-docs/inception/application-design/component-dependency.md`
- `aidlc-docs/unit-14-intent-public-plugin-api.md`

**Scope note**: Functional Design defines the domain model for the public
plugin API. It does not move code, change the Docker backend, or implement the
Kubernetes/AKS plugin. The public module is `fabriek.plugin` inside the main
distribution. The bundled local backend plugin lives under
`src/fabriek/plugins/local/`. Docker remains built in for unit 14 and may be
extracted into a bundled plugin in a follow-up unit.

## Design Plan Checklist

- [x] Q-FD1 answered: domain identity and aggregate boundaries
- [x] Q-FD2 answered: plugin loading, registration, and validation order
- [x] Q-FD3 answered: configuration and authentication invariants
- [x] Q-FD4 answered: execution facts, logs, and capability invariants
- [x] Q-FD5 answered: conformance seam and contract invariants
- [x] Q-FD6 answered: bundled plugin and Docker extraction boundary
- [x] Generate `domain-entities.md`
- [x] Generate `business-rules.md`
- [x] Generate `business-logic-model.md`
- [x] Record frontend applicability
- [x] Validate every FR-14.x and NFR-14.x
- [x] Present the Functional Design approval gate

## Domain Exposition Questions (Phase 1)

### Q-FD1. Domain identity and aggregate boundaries

The public plugin API needs a domain vocabulary that does not leak the current
engine internals. The requirements and application design already fix the
public module, explicit registration, and the run-scoped lifecycle.

A) `PluginDescriptor` is an immutable value object describing a registered
plugin. `PluginRegistry` is the aggregate of registered descriptors.
`BackendProvider` is a factory for sessions. `BackendSession` is a run-scoped
transient execution handle, not persisted. `PluginConfig` is an immutable value
object. There is no database aggregate for plugins or sessions. (Recommended)

B) `BackendProvider` is the aggregate root and `BackendSession` is a child
entity with a persisted lifecycle.

C) There are no domain aggregates. The public API is only a set of protocols
and value objects, with no registry or descriptor identity.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. PluginDescriptor is an immutable value object, PluginRegistry is the aggregate of registered descriptors, BackendProvider is a factory for sessions, BackendSession is a run-scoped transient execution handle with no persistence, and PluginConfig is an immutable value object. No database aggregate exists for plugins or sessions.

### Q-FD2. Plugin loading, registration, and validation order

A plugin must fail at load time when it is incompatible, not after a run has
started.

A) The loader resolves explicit `module:Class` refs from the pipeline
`extensions:` list, imports them, instantiates them, checks the declared API
version and required capabilities, and only then registers the descriptor. All
failures are load-time errors naming the plugin and the mismatch. (Recommended)

B) Register the plugin first, then validate version and capabilities on first
use.

C) Validate version and capabilities per run, immediately before opening a
session.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The loader resolves explicit module:Class refs from the pipeline extensions list, imports them, instantiates them, checks the declared API version and required capabilities, and only then registers the descriptor. All failures are load-time errors naming the plugin and the mismatch.

### Q-FD3. Configuration and authentication invariants

The plugin owns backend authentication. Fabriek owns the configuration envelope
and the run lifecycle.

A) `PluginConfig` is an immutable string-keyed mapping. The plugin defines and
validates its own keys. Fabriek checks only that the value is a mapping and
passes it to the selected plugin when opening a session. Missing or invalid
credentials raise a public backend error before any execution. Fabriek does not
read `os.environ`, resolve backend credentials, or pass its control-plane token.
(Recommended)

B) Fabriek validates a fixed schema for every plugin, including credential
fields, before passing configuration.

C) The plugin may read `os.environ` and the operator's credential stores
directly; Fabriek documents reserved variable names.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. PluginConfig is an immutable string-keyed mapping. The plugin defines and validates its own keys. Fabriek checks only that the value is a mapping, passes it to the selected plugin when opening a session, and never reads os.environ, resolves backend credentials, or passes its control-plane token. Missing or invalid credentials raise a public backend error before execution.

### Q-FD4. Execution facts, logs, and capability invariants

The existing viz streams logs, so logs are part of the first public contract.
Cancellation, workspace import, workspace export, and remote durable status are
optional capabilities.

A) `BackendSession` emits an ordered stream of log events. `BackendCapabilities`
is immutable and checked by core before attempting an optional operation.
Unsupported optional operations fail loudly. A session moves through prepared,
provisioned, executing, exported or closed states; close is idempotent.
(Recommended)

B) Logs are optional. Capabilities are advisory, and unsupported operations may
be ignored.

C) Core synthesizes logs and derives capabilities from the provider name.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. BackendSession emits an ordered stream of log events. BackendCapabilities is immutable and checked by core before attempting an optional operation. Unsupported optional operations fail loudly. The session exposes an informational status (prepared, provisioned, executing, exported, closed); transitions may skip stages when the backend has no setup, core never gates scheduling on status, and close is idempotent.

### Q-FD5. Conformance seam and contract invariants

The conformance seam is public code in the main distribution, not a separate
package or CLI.

A) `run_conformance(provider)` accepts a provider or provider factory and runs
the public lifecycle assertions: registration, version, capabilities, prepare,
provision, execute, log stream, export, cancel, close, and a missing-credential
failure case. It returns a structured result. It does not require a live cloud
identity; provider-specific live checks stay in that plugin's own tests.
(Recommended)

B) Conformance is documentation only; each plugin writes its own tests.

C) Conformance is a standalone CLI that shells out to a provider.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. run_conformance(provider) accepts a provider or provider factory and runs the public lifecycle assertions: registration, version, capabilities, prepare, provision, execute, log stream, export, cancel, close, and a missing-credential failure case. It returns a structured result. It does not require a live cloud identity; provider-specific live checks stay in that plugin's own tests.

### Q-FD6. Bundled plugin and Docker extraction boundary

The public API must be usable by the bundled local backend plugin now and by a
future Docker plugin without changing the domain model.

A) The bundled local backend plugin is a normal plugin under
`src/fabriek/plugins/local/`, implementing `fabriek.plugin` and registering
through the normal plugin path. Docker remains a built-in adapter that
implements the same public protocols. Extracting Docker into
`src/fabriek/plugins/docker/` later does not change the domain model or public
types. (Recommended)

B) The bundled local plugin shares internal engine types with Docker so the two
can reuse implementation details.

C) Docker must be extracted into a bundled plugin in unit 14, so the public
domain model must include a persistent plugin installation lifecycle.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The bundled local backend plugin is a normal plugin under `src/fabriek/plugins/local/`, implementing `fabriek.plugin` and registering through the normal plugin path. Docker remains a built-in adapter that implements the same public protocols. Extracting Docker into `src/fabriek/plugins/docker/` later does not change the domain model or public types.
