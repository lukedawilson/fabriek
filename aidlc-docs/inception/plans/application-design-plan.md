# Unit-14 Application Design Plan - Public Backend Plugin API

**Stage**: INCEPTION - Application Design

**Status**: IN PROGRESS - Q-AD1 to Q-AD10 answered; generating artifacts (2026-12-06).

**Inputs**:
- `aidlc-docs/inception/requirements/unit-14-requirements.md` (approved 2026-12-06T18:51:56Z)
- `aidlc-docs/inception/requirements/unit-14-requirement-verification-questions.md`
- `aidlc-docs/unit-14-intent-public-plugin-api.md`
- `aidlc-docs/inception/plans/execution-plan.md` (approved 2026-12-06T19:00:19Z)
- Current code under `src/fabriek/core`, `src/fabriek/engine`, `src/fabriek/backends/docker`, and tests.

**Scope note**: Domain Standards requires exposition before model proposals.
This plan asks only the decisions needed for component boundaries, contracts,
and dependency direction. Detailed business rules, persistence, and the ERD
remain in Functional Design. `services.md` is a descent audit, not a proposal
for a service layer.

## Artifact Handling

The approved unit-7 application-design artifacts were archived to
`aidlc-docs/inception/application-design/archive/unit-7/`. The unit-7
application-design plan was archived to
`aidlc-docs/inception/plans/application-design-plan-unit-7-archived.md`.

Unit-14 artifacts will be generated in
`aidlc-docs/inception/application-design/` after all questions are answered.

## Design Plan Checklist

- [x] Q-AD1 answered: public API package and dependency direction
- [x] Q-AD2 answered: public contract shape
- [x] Q-AD3 answered: registration bridge
- [x] Q-AD4 answered: Docker conformance relationship
- [x] Q-AD5 answered: bundled local backend plugin
- [x] Q-AD6 answered: in-repo conformance seam
- [x] Q-AD7 answered: version negotiation
- [x] Q-AD8 answered: configuration and authentication handoff
- [x] Q-AD9 answered: documentation deliverable
- [x] Q-AD10 answered: contract compatibility tests and release gate
- [ ] Generate `components.md`
- [ ] Generate `component-methods.md`
- [ ] Generate `services.md` as a descent audit
- [ ] Generate `component-dependency.md`
- [ ] Generate `application-design.md`
- [ ] Validate every FR-14.x and NFR-14.x
- [ ] Present the Application Design approval gate

## Domain Exposition Questions (Phase 1)

### Q-AD1. Public API package and dependency direction

The public API must be a stable module inside the main Fabriek distribution,
and plugins must not reach into the Fabriek implementation. Unit 14 also needs
one source of truth for the public protocols, value types, and error taxonomy.

A) Keep the public API inside the main Fabriek distribution under
`fabriek.plugin`, and make that module self-contained: protocols, frozen value
types, capabilities, and errors. Fabriek core may import it; plugins import only
`fabriek.plugin`, never `fabriek.core` or `fabriek.engine`. A loader-time import
audit, conformance checks, and contract tests enforce the boundary. A separate
distribution is deferred. (Recommended)

B) Ship a separate `fabriek-plugin-api` distribution that owns the
`fabriek.plugin` package; Fabriek core imports it and external plugins depend
only on it.

C) Publish a separate top-level `fabriek_plugin` package name rather than a
`fabriek.plugin` namespace, and have core import it.

D) Other (please describe after [Answer]: tag below)

[Answer]: B. Keep the public API inside the main Fabriek distribution under fabriek.plugin. Core may import it; plugins import only fabriek.plugin and never fabriek.core or fabriek.engine. A loader-time import audit, conformance checks, and contract tests enforce the boundary; a separate distribution is deferred.

### Q-AD2. Public contract shape

The public contract needs a lifecycle that existing Docker and future
Kubernetes implementations can satisfy without inheriting engine internals.

A) Use `typing.Protocol` interfaces plus frozen dataclasses for requests,
results, capabilities, configuration, and errors. No plugin must subclass a
Fabriek base class. (Recommended)

B) Use abstract base classes for providers and sessions, with Fabriek-owned
base classes that plugins subclass.

C) Use protocols for providers but abstract base classes for sessions.

D) Other (please describe after [Answer]: A. Use typing.Protocol interfaces plus frozen dataclasses for requests, results, capabilities, configuration, and errors. No plugin must subclass a Fabriek base class. tag below)

[Answer]: A. Add pytest contract-compatibility tests pinning the public import surface, protocol and method signatures, dataclass fields and defaults, capability and error taxonomy, version constants, and serialization round trips, as a release blocker. Also add Hypothesis property-based tests for serialization round trips, mapping and idempotence invariants, signature and field invariants, and generator quality.

### Q-AD3. Registration bridge

The extension loader already imports explicit `module:Class` references and
calls `Extension.register(registry)`. The internal backend registry is separate
and currently registers only Docker in composition.

A) Define a small public `PluginRegistry` protocol with `add_backend(provider)`.
The engine registry adapts to it, so an extension can register a backend the
same way it registers a document loader. No entry-point discovery.
(Recommended)

B) Expose the engine `Registry` directly to plugins and add `add_backend` on it.

C) Add a separate `backends:` pipeline list with its own loader and validation
path.

D) Other (please describe after [Answer]: A. Public `PluginRegistry` protocol with `add_backend(provider)`; the engine registry adapts it; registration uses the existing pipeline `extensions:` list and `Extension.register`, with no entry-point discovery.

[Answer]:

### Q-AD4. Docker conformance relationship

Docker remains the default backend. Unit 14 also needs to prove that the
public contract is implementable and that conformance is real.

A) Wrap the existing internal Docker provider behind the public provider and
session protocols. Keep Docker built in and default. Run the public conformance
suite against it and against the bundled local backend plugin. (Recommended)

B) Move Docker out into an external plugin distribution now, and make the
built-in default a tiny internal bootstrap that loads it.

C) Keep Docker entirely internal and test the public contract only through the
bundled local backend plugin.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Wrap the existing internal Docker provider behind the public provider and session protocols, keep Docker built in and the default, and run the public conformance suite against Docker and the bundled local backend plugin.

### Q-AD5. Bundled local backend plugin

The local host-process backend is a bundled plugin, not an example. It proves
the same registration and conformance path that a future extracted Docker
plugin will use.

A) Ship a bundled local host-process backend plugin inside the main
distribution under `src/fabriek/plugins/local/`. It implements the public
`fabriek.plugin` API, registers through the normal plugin path, streams logs,
executes a real pipeline, and passes conformance. It is selected by name,
documented as trusted local execution without sandboxing, and is not a
production default. Docker remains built in for now and may become a bundled
plugin in a later unit. (Recommended)

B) Ship the bundled local backend as a separately installable distribution that
is still packaged and released with Fabriek.

C) Keep the local backend under `tests/support/` only and do not ship it as a
plugin.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Ship a bundled local host-process backend plugin inside the main distribution under `src/fabriek/plugins/local/`; implement the public `fabriek.plugin` API, register through the normal plugin path, stream logs, execute a real pipeline, pass conformance, and select by name. Document it as trusted local execution without sandboxing, not a production default.

Docker extraction note: design `fabriek.plugin` against Docker's current needs now; keep Docker built in for unit 14 and extract it to `src/fabriek/plugins/docker/` in a follow-up unit.

### Q-AD6. In-repo conformance seam

External authors need a way to check compatibility themselves. Fabriek CI also
needs to protect the published contract without a separate package or CLI.

A) Expose the conformance suite in the main distribution, for example
`fabriek.plugin.conformance`, with a public `run_conformance(provider)` or
`assert_conforms(provider)` seam that accepts the plugin provider or its
session factory. Fabriek CI calls it against Docker and the bundled local
backend plugin. External authors call the same seam from their own tests with
their plugin. It is not an approval or support gate. (Recommended)

B) Keep the conformance tests in the main repository and tell authors to
copy them.

C) Ship a standalone conformance CLI instead of a callable seam.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Expose an in-repo conformance seam such as `run_conformance(provider)` in `fabriek.plugin.conformance`. Fabriek CI runs it against Docker and the bundled local backend plugin; external authors pass their own plugin from their tests. No separate package or CLI. It is not an approval or support gate.

### Q-AD7. Version negotiation

Plugins are installed packages, not entry-point-discovered services. Fabriek
must refuse an incompatible plugin before it can affect a run.

A) The public package defines one API-version constant and a declared major
version on the provider. Fabriek accepts the same major, supports all minor
releases on that major, and refuses an incompatible plugin at load time with a
diagnostic naming both versions. (Recommended)

B) Rely on Python package metadata and let import errors surface naturally.

C) Check only advertised capabilities, with no API-version handshake.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Define one API-version constant in fabriek.plugin and a declared major version on each provider. Fabriek accepts the same major, supports all minor releases on that major, and refuses an incompatible plugin at load time with a diagnostic naming both plugin and Fabriek versions.

### Q-AD8. Configuration and authentication handoff

The plugin owns backend authentication. Fabriek core must not read the
operator environment, acquire AKS credentials, or pass its control-plane token.

A) Pass a public `PluginConfig` mapping supplied explicitly by the operator or
pipeline. The plugin owns credential acquisition, refresh, expiry, and clear
failure. Core never injects inherited environment variables or secrets.
(Recommended)

B) Let plugins read `os.environ` directly, but document which variables are
reserved.

C) Have core resolve backend credentials and pass resolved values to the
plugin.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Pass the explicit backend configuration mapping from pipeline.yaml to the plugin. The plugin owns credential acquisition, refresh, expiry, and clear failure. Core does not inject inherited environment variables or secrets.

### Q-AD9. Documentation deliverable

The PyPI page and linked public docs are the product surface for an external
agent building an AKS backend.

A) Ship `docs/plugin-api.md` plus the PyPI README, a complete local example,
and an AKS-oriented walkthrough covering imports, registration, lifecycle,
value types, errors, capabilities, config, auth, packaging, conformance, and
selection. The acceptance test is an external agent building a working backend
from the PyPI URL without reading Fabriek source. (Recommended)

B) Rely on public docstrings and a short README.

C) Publish a separate documentation site with no repository-level guide.

D) Other (please describe after [Answer]: A. Ship docs/plugin-api.md and the PyPI README, plus a complete local example and an AKS-oriented walkthrough; update the GitHub Pages docs site with the same material. Acceptance is an external agent can build and select an AKS backend from the PyPI page and linked docs without reading Fabriek source.

[Answer]:

### Q-AD10. Contract compatibility tests and release gate

The public contract is now versioned. A release must fail if the published
import surface or value shapes change unexpectedly.

A) Add pytest contract-compatibility tests that pin the public import surface,
protocol and method signatures, dataclass fields and defaults, capability and
error taxonomy, version constants, and serialization round trips. They are a
release blocker for unit 14. (Recommended)

B) Rely on the conformance suite alone.

C) Rely on manual API review before each release.

D) Other (please describe after [Answer]: tag below)

[Answer]:
