# Application Design Plan - Unit 7 (Shared Core with a Local Backend Seam)

**Stage**: INCEPTION - Application Design
**Status**: APPROVED (2026-12-05T18:49:06Z). User: "approve and continue".
**Inputs**: approved `aidlc-docs/inception/requirements/unit-7-requirements.md`, approved `aidlc-docs/inception/plans/execution-plan.md`, reverse-engineering artifacts, current code in `src/fabriek/`

**Scope note**: Domain Standards is blocking. This stage runs Domain Exposition before proposing component models. `services.md` is generated as a descent audit (helper -> value object -> entity method -> new entity -> domain service -> application service), not a service-layer proposal. No Repository, DAO, generic persistence abstraction, or new deployment topology is proposed. Detailed business rules and the ERD belong to Functional Design.

## Artifact Handling

The prior Oct 25 Application Design artifacts are archived at
`aidlc-docs/inception/application-design/archive/unit-1-3/`. The prior plan is
archived at
`aidlc-docs/inception/plans/application-design-plan-unit-1-3-archived.md`.
They are historical context only.

## Design Plan Checklist

- [x] Read the Application Design rules, approved requirements, approved execution plan, and current architecture
- [x] Inspect and archive the prior unit-1-3 Application Design artifacts and plan
- [x] Domain Exposition Q&A (questions below, answers recorded here)
- [x] Analyze answers for ambiguity, contradictions, missing decisions, or merged options; ask follow-ups if needed
- [x] Generate `components.md` - component definitions and responsibilities
- [x] Generate `component-methods.md` - signatures and high-level purpose (business rules remain in Functional Design)
- [x] Generate `services.md` - descent audit under Domain Standards
- [x] Generate `component-dependency.md` - dependency matrix, allowed direction, communication patterns
- [x] Generate `application-design.md` - consolidated design and requirements traceability
- [x] Validate completeness and consistency, including every FR-7.x and NFR-7.x requirement
- [x] Present the Application Design approval gate
- [x] Application Design approved by the user 2026-12-05T18:49:06Z

## Domain Exposition Questions (Phase 1)

### Q-AD1 - Shared-core ownership and package boundary

Unit 7 needs one shared core that owns orchestration, run state, fanout, and
view projections without importing a backend. Choose where those components
live and how the dependency direction is made clear.

A) Expand `fabriek/core` into the dependency-safe shared layer, with focused
submodules for backend contract, orchestration, run model, fanout, and view
projections. `fabriek/engine` keeps the Docker adapter and concrete stage
implementations but imports the shared contract; `fabriek/viz` consumes the
shared view projections. (Recommended)

B) Create a new top-level package such as `fabriek/runtime` for the shared
components, leaving `fabriek/core` as configuration and value objects only.

C) Keep the shared abstractions inside `fabriek/engine` and enforce the
dependency direction with import tests, without introducing a new package
boundary.

D) Other (please describe after [Answer]: tag below)

[Answer]: A, with one refinement: the Docker adapter lives in its own
internal package, for example `fabriek.backends.docker`, loaded and registered
by the engine. It is not a public plugin API yet, but the package boundary and
loader shape should be ready for entry-point discovery later. Every backend is
a sibling at the same adapter boundary and goes through the same engine loader
and registry. A future external distribution uses entry points or an explicit
module override, and tests must be able to monkey-patch an external provider
in through that loader without core knowing about it.

### Q-AD2 - Backend lifecycle and async contract shape

Requirements Q5 selects one asynchronous backend contract with a thin shim
for the existing synchronous Docker path. Choose what a backend instance owns.

A) A run-scoped backend session created by the factory. The session exposes
asynchronous prepare, execute, export, cancel, and close operations; the
Docker adapter implements them as a thin shim over the current per-run sandbox
and startup path. (Recommended)

B) A stateless backend with async operations per step; the orchestration layer
creates and disposes any runtime resources around each step.

C) Keep the current `Sandbox` lifecycle as the contract and put async,
cancellation, and export orchestration in a separate adapter above it.

D) Other (please describe after [Answer]: tag below)

[Answer]: A, with one addition: the session lifecycle also keeps a per-step
`provision` phase alongside prepare, execute, export, cancel, and close, so the
existing setup semantics stay behavior-preserving.

### Q-AD3 - Backend registry and selection surface

Requirements FR-7.17 and Q8 require an internal registry, Docker as the
default, and additive selection without changing existing invocations.

A) A named registry and factory in the shared core. Docker is registered as
the built-in default; an additive CLI flag and environment override select a
registered backend by name; unknown or duplicate names fail loudly; the
test-only host backend is registered only in test support. No external plugin
discovery. (Recommended)

B) The same internal registry and factory, but selection stays code-only for
unit 7; the additive user-facing selector is deferred.

C) Select the backend in pipeline configuration rather than an invocation
flag or environment override.

D) Other (please describe after [Answer]: tag below)

[Answer]: B. Keep the internal registry and factory, and keep backend
selection code-only for unit 7. The engine composition takes an explicit
registry and backend name so tests can register and select the host backend
through the real factory. The CLI flag and environment selector are deferred.

### Q-AD4 - Shared run model and persistence projection

Requirements FR-7.8 requires a shared run model that serializes to the
existing checkpoint and history without loss, while FR-7.3 keeps the current
SQLite checkpoint and run history authoritative.

A) Add immutable shared run and step-result value objects in the shared core.
The existing `LoopState` and checkpoint schema remain the persistence
projection; explicit mappers prove lossless round trips in both directions.
Historical readers and the view model consume the shared model through those
mappers. (Recommended)

B) Move `LoopState` and the checkpoint schema into the shared run model so
there is one model rather than a model plus projection.

C) Define only a shared protocol over the existing per-surface records and
leave all concrete run models where they are.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Add immutable shared run and step-result value objects in the
shared core. Keep LoopState and the checkpoint schema as the authoritative
persistence projection, with explicit lossless mappers in both directions.
Historical readers and the view model consume the shared model through those
mappers.

### Q-AD5 - One step execution path

Requirements FR-7.7 requires command, action, agent, and brief steps to use one
execution path, while retries, routing, and verdicts stay in the shared
orchestration layer.

A) Add a shared `StepExecutor` that all stage-node kinds call with a common
prepared execution request. The graph and stage nodes keep traversal,
routing, retry, and verdict semantics; the backend only executes the prepared
request; agent and brief terminal paths use the same executor. (Recommended)

B) Move the command, action, agent, and brief stage implementations into the
shared orchestration package, leaving only graph wiring in `engine`.

C) Share only the request and result value objects and keep the current
per-step-kind execution branches.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Add a shared StepExecutor called by every stage-node kind with a
common prepared execution request. Traversal, routing, retries, and verdicts
stay in the shared orchestration and stage layer. The backend only executes
the prepared request, and the agent and brief terminal paths use the same
executor.

### Q-AD6 - Fanout model and local launcher ownership

Requirements FR-7.9 requires one shared fanout model and a local
parent/child launcher, with one backend selected for the whole fanout. The
codebase already has a stdlib-only thread-safe `FanoutProgress` model.

A) Promote `FanoutProgress` into the shared fanout component and add a small
`FanoutOrchestrator` for launch, child observation, cancellation, and final
result assembly. The existing local parent/child process launcher becomes an
adapter behind that component; all entries use the backend selected once at
fanout start. (Recommended)

B) Keep `repo_fanout` and `FanoutProgress` where they are and define only an
internal fanout interface for a future backend.

C) Build a new fanout model and orchestrator and leave the existing progress
model as a compatibility view.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Promote FanoutProgress into the shared fanout component. Add a
small FanoutOrchestrator for launch, child observation, cancellation, and
final result assembly. The local parent/child process launcher becomes an
adapter behind it, and one backend is selected for the whole fanout at launch.

### Q-AD7 - Shared view-model boundary

Requirements FR-7.10 requires a shared view model behind the current local
graph, stage, fanout, and history experience, without a UI redesign.

A) Add a shared read-model component that produces the existing page payloads
from injected run and fanout sources. The viz server and page adapters consume
it; existing `runs_view` projections move behind the same component where they
fit; the UI markup and asset pipeline stay unchanged. (Recommended)

B) Keep `viz/runs_view.py` as the shared view layer, adding only the fanout
projection needed for the shared fanout model.

C) Define a new shared UI contract and adapt each current view separately,
allowing markup changes where necessary.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Add a shared read-model component that produces the existing
page payloads from injected run and fanout sources. The viz server and page
adapters consume it, existing runs_view projections move behind it where they
fit, and the UI markup and asset pipeline stay unchanged.

### Q-AD8 - Test-only host backend placement

Requirements FR-7.17 and NFR-7.7 require a non-production host-process backend
that proves the real factory and shared orchestration without Docker and
without monkeypatching `startup_sandbox`.

A) Put the adapter under `tests/support/`, register it through the real
internal registry in tests, and run a minimal real pipeline through the real
orchestration and factory. It is never exported from the runtime package and
is not user-selectable. (Recommended)

B) Ship it in the runtime package under an explicit development-only backend
name that is absent from production help and defaults.

C) Provide it as a standalone example script that constructs the shared
components directly and does not use the production factory.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Put the host-process adapter under `tests/support/`, register
it through the real internal registry in tests, and run a minimal real
pipeline through the real orchestration and factory. It is never exported
from the runtime package and is not user-selectable.

### Q-AD9 - Dependency enforcement and removal sequencing

Requirements FR-7.6 and FR-7.16 require an enforced dependency direction and
reversible slices, while FR-7.2 requires zero user-facing breakage. Internal
module movement may still require temporary adapters.

A) Add import-direction tests and an explicit allowed-dependency matrix. In
each slice, prove the new shared path while the old path is still present,
switch the production call site, remove the duplicate path, and keep no
long-lived compatibility shims. (Recommended)

B) Allow internal compatibility shims and deprecation windows across releases
to reduce short-term churn, then remove them later.

C) Replace the old paths in one change after the full shared suite passes,
with no intermediate compatibility adapters.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Add import-direction tests and an explicit allowed-dependency
matrix. In each slice, prove the new shared path while the old path is still
present, switch the production call site, remove the duplicate path, and keep
no long-lived compatibility shims.

### Q-AD10 - Domain model and ERD staging

Application Design must name components and signatures; Functional Design
owns the detailed domain model and ERD.

A) Application Design defines only the value objects and ports needed to make
component signatures precise. Functional Design then produces the domain
model, invariants, relationships, and ERD for run, step, fanout, and backend
session concepts. (Recommended)

B) Define the full domain model and ERD in Application Design so Functional
Design only records business rules.

C) Keep all domain concepts in Functional Design, including the value objects
used by Application Design signatures.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Application Design defines only the value objects and ports
needed to make component signatures precise. Functional Design produces the
domain model, invariants, relationships, and ERD for run, step, fanout, and
backend session concepts.
