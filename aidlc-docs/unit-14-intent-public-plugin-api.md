# Unit 14 Intent (draft) - Public Backend Plugin API

> **Status: INTENT ONLY.** Drafted 2026-12-05. No code, no AI-DLC workflow, and
> no decisions committed. This unit turns the internal backend seam from unit 7
> into a supported external package contract. It precedes unit 15, the
> Kubernetes/AKS backend, which is the first external plugin built against it.

## Raw intent (user, 2026-12-05, verbatim)

- "Ok, make the backend internally pluggable"
- "Record a public plugin api intent as the next follow-up unit"
- "Amend the AKS intent so that it would be an external plugin"

## Why this is a separate unit

Unit 7 makes backend selection internally pluggable inside the fabriek
distribution. That is an internal extension point: fabriek owns every backend
it can select, and no code outside the distribution can add one.

A public plugin API is a larger commitment. It lets a separately installed
package supply a backend, which brings versioning, discovery, compatibility,
documentation, support, and trust obligations. Those obligations should be
designed deliberately rather than appearing accidentally in an internal
refactor.

Unit 15 is the first real external consumer: the Kubernetes/AKS backend will
ship as a plugin distribution, not as code inside the fabriek package. That
gives the public contract a concrete test and stops the API from being
designed only against an imagined consumer.

## What public adds beyond unit 7

| Concern | Unit 7 internal registry | Unit 14 public plugin API |
| --- | --- | --- |
| Who supplies the backend | Fabriek ships every registered backend | A separately installed package |
| Discovery | Explicit registration in fabriek code | Package entry points discovered from installed distributions |
| Interface stability | Internal, may change during refactors | Versioned contract with compatibility promises |
| Documentation | Internal architecture notes | Public author guide, examples, and deprecation policy |
| Security | Trusted code shipped and reviewed with fabriek | External code receives workspaces, credentials, and execution authority |
| Support | No third-party support promise | Supported API with lifecycle and breaking-change rules |

A public API is not a plugin marketplace. It does not require auto-install,
remote download, automatic upgrades, or a hosting service.

## Desired end state

1. **One public backend contract.** A separately installed distribution can
   implement the documented backend protocol without importing fabriek
   internals or copying orchestration code.
2. **Stable value types and lifecycle.** The contract exposes only versioned
   request, result, capability, error, cancellation, and cleanup types. Those
   types carry no pipeline traversal, routing, retry, verdict, fanout, or view
   authority.
3. **Package discovery.** An installed backend distribution advertises itself
   through a documented Python packaging entry point. Fabriek lists and selects
   installed backends by name, with Docker remaining the default.
4. **Explicit version compatibility.** The plugin API has a major version and a
   compatibility policy. Fabriek rejects an incompatible plugin at load time
   with a clear diagnostic instead of failing during a run.
5. **Trust is explicit.** Installing a backend plugin is installing code that
   runs with the operator's privileges. The plugin model must say that plainly,
   constrain what credentials and workspace access are handed to the plugin,
   and avoid claiming that in-process plugin code is sandboxed.
6. **A conformance path.** Public tests, examples, and a conformance suite let
   an external author prove the contract before publishing. The AKS plugin is
   the first package that must pass it.
7. **No core Kubernetes knowledge.** The public API is backend-neutral. Unit 15
   supplies Kubernetes and AKS behaviour from its own distribution.

## Architecture direction

### 1. Public contract surface

The public surface should be deliberately small and separate from engine
internals. It should include:

- a backend protocol with initialization, capability reporting, execution,
  cancellation, workspace or artifact transfer, and cleanup;
- value types for one prepared execution request and its result;
- value types for capability and version negotiation;
- one documented error taxonomy that lets the shared core classify failures
  without parsing backend-specific exception text;
- an API version constant and a compatibility range.

The contract must state that the backend owns execution mechanics only.
Pipeline loading, step semantics, traversal, attempt counting, retries, gates,
verdicts, run state transitions, fanout grouping, and the view model remain in
the shared core. A plugin that needs one of those decisions must ask for a
contract improvement, not recreate the decision locally.

The public contract must not expose engine-internal modules by import. Shared
value types need a stable public module, or a dedicated plugin SDK package,
rather than re-exporting implementation details.

### 2. Discovery and selection

An external package should declare a documented entry point, for example a
`fabriek.backends` group with a named factory. Fabriek should:

- discover only already-installed distributions, never download or install a
  backend at runtime;
- reject duplicate backend names loudly, including a built-in versus plugin
  collision;
- list installed plugins with name, distribution, version, API version, and
  capabilities for operator diagnosis;
- select a backend by name through the additive backend selection path from
  unit 7;
- keep Docker as the default when no backend is named.

Entry-point discovery must not give a broken or incompatible plugin the power
to stop unrelated fabriek commands from starting. Discovery errors should be
reported when the plugin is listed or selected, not by crashing every command
before a backend is needed.

### 3. Versioning and compatibility

The public API needs a written policy before the first external release:

- semantic versioning for the plugin API itself;
- the range of fabriek versions a plugin release supports;
- a minimum deprecation window for public fields or lifecycle methods;
- a rule for additive changes versus breaking changes;
- a startup check that refuses an incompatible major version with an actionable
  error naming the plugin and both versions;
- a support matrix in the public documentation.

The internal backend protocol can evolve freely in unit 7. Once unit 14
publishes the external contract, changes that break third-party implementations
need the public process.

### 4. Lifecycle and capabilities

Backends differ in what they can do. The contract should negotiate capabilities
rather than have the shared core inspect backend type names. Candidate
capabilities include cancellation, streaming logs, artifact export, workspace
import, and remote status observation. Capability names and their semantics are
part of the public contract.

The lifecycle must define startup, one-run or one-step execution, cancellation,
cleanup on success and failure, and shutdown. It must also define what happens
when the operator interrupts fabriek, when the plugin raises, and when cleanup
fails. No plugin failure may silently mark a run successful.

### 5. Trust, credentials, and isolation

Installing an external backend is a trust decision by the operator. The first
public version can run plugin code in the fabriek process, but it must say so.
The model should include:

- a clear warning in the install and selection documentation that plugin code
  is trusted code running with the operator's privileges;
- no implicit inheritance of unrelated environment variables, secret stores, or
  control-plane credentials;
- only the execution inputs documented by the contract, with secret resolution
  still owned by the shared core where possible;
- no claim that the plugin is sandboxed by fabriek;
- log redaction that does not depend on the plugin remembering to redact;
- a documented path for a future out-of-process or stronger isolation mode if
  untrusted third-party plugins become a requirement.

The AKS plugin will need workspace materialisation, cluster credentials, and
artifact transfer. Those are exactly the capabilities that make an explicit
trust boundary necessary rather than treating a plugin as a harmless helper.

### 6. Packaging, documentation, and conformance

The unit should decide whether the public types live in the main fabriek
distribution under a stable public module or in a small separate plugin SDK
package. Either way:

- a backend distribution depends on the public contract, not internal modules;
- the distribution name and example package layout are documented;
- the author guide covers discovery, version checks, capabilities, lifecycle,
  error handling, cancellation, cleanup, credentials, and testing;
- a conformance suite is runnable by an external author;
- the release process documents API version changes.

### 7. Relationship to the Kubernetes plugin

Unit 15 must be able to implement the contract without patching fabriek core.
If the AKS implementation needs a new public capability, that is a deliberate
change to unit 14's contract, not a Kubernetes-specific branch inside the
shared orchestrator. Unit 14 is complete only when an external package can be
installed, discovered, selected, executed, cancelled, and cleaned up through the
public contract.

## Non-goals for this unit

- A plugin marketplace, remote package installation, auto-update service, or
  plugin hosting.
- Untrusted plugin isolation, out-of-process plugin sandboxing, or a plugin
  permission model beyond the documented trusted-plugin boundary.
- Public extension points for document loaders, actions, agents, LLM providers,
  or view components. The first public plugin API is for execution backends.
- Shipping the Kubernetes/AKS backend itself. That is unit 15.
- Changing Docker into a plugin package or changing the default local journey.
- A cloud control plane, hosted execution service, or multi-tenant plugin
  service.
- Breaking the unit 7 compatibility guarantees for pipeline format, CLI, local
  history, fanout, or viz.

## Open questions for Functional Design

1. What is the smallest public protocol that supports the AKS backend and the
   Docker backend without exposing engine internals?
2. Do public types live in a stable module inside the fabriek distribution or in
   a separate plugin SDK distribution?
3. What exact entry-point group, factory signature, and naming convention are
   published?
4. What is the plugin API versioning and deprecation policy, and how is it
   enforced at load time?
5. Which capabilities are negotiated, and how does the shared core behave when a
   backend lacks one?
6. How are errors, cancellation, interruption, cleanup failures, and partial
   results represented without leaking backend-specific exceptions?
7. What is the credential and environment handoff model, and how is it kept
   least-privilege and redacted?
8. What diagnostics and `backend list` or `backend inspect` surface is needed to
   debug an installed plugin?
9. What conformance suite and example plugin ship with the API, and which tests
   run in fabriek CI?
10. Which requirements from the AKS plugin are API blockers, and which can be
    deferred until a later external backend?

## Relationship to other units

- Unit 6 is the completed AKS proof of concept and the source of the reuse
  matrix held by unit 15. It is not a production baseline.
- Unit 7 establishes the shared core, the internal backend contract, and the
  internal registry. Its host-process backend proves internal factory selection
  but is not a public plugin.
- Unit 14 is this public plugin API. It makes the backend contract external,
  versioned, discoverable, documented, and supportable.
- Unit 15 is the Kubernetes/AKS backend, delivered as the first external plugin
  built against unit 14. It must not add Kubernetes code to fabriek core.
- A later unit may cover cloud fanout, cloud viz, topology A, or stronger
  plugin isolation if the product needs it.

## Sources

- User directive, 2026-12-05: "Ok, make the backend internally pluggable",
  "Record a public plugin api intent as the next follow-up unit", and "Amend the
  AKS intent so that it would be an external plugin".
- Unit-7 intent:
  `aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md`.
- Unit-7 requirements:
  `aidlc-docs/inception/requirements/unit-7-requirements.md`.
- Unit-15 Kubernetes/AKS external plugin intent:
  `aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`.
- Existing registry precedent: `src/fabriek/engine/registry.py` and
  `src/fabriek/engine/loaders.py`.
- Existing execution seam: `src/fabriek/engine/isolation.py`.
