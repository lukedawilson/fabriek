# Unit 14 Requirement Verification Questions - Public Backend Plugin API

> **Status:** Q1-Q12 answered. Answers are recorded after each `[Answer]:` tag.
>
> **Scope:** Unit 14 turns the unit-7 internal backend seam into a supported
> public plugin contract for separately installed execution backends. The first
> external consumer is the unit-15 Kubernetes/AKS plugin. This unit does not
> ship Kubernetes code and does not change Docker from the default backend.
>
> **Extensions:** The repository extension configuration is already recorded in
> `aidlc-docs/aidlc-state.md`; extension opt-in questions are not repeated here.
>
> **Source intent:** `aidlc-docs/unit-14-intent-public-plugin-api.md`.
>
> **Registration direction (recorded 2026-12-06):** the user requires backend
> registration to mirror document-extension registration: explicit
> `module:Class` refs, no entry-point auto-discovery. Q2 records the remaining
> choice between sharing the existing `extensions:` list and adding a separate
> `backends:` list.

## Q1. Where do the public API types live?

A separately installed plugin needs a stable import surface that does not expose
engine internals.

A) Ship a separate small `fabriek-plugin-api` distribution with a versioned
`fabriek.plugin` module. External plugins depend only on that distribution, not
on the main `fabriek` package. (Recommended)

B) Publish a stable `fabriek.plugin` module inside the main `fabriek`
distribution. External plugins depend on `fabriek`, but the documented import
surface is restricted to that module.

C) Keep the public types in `fabriek.core.backend` and declare that module
stable.

D) Other (please describe after [Answer]: tag below)

[Answer]: B. Publish a stable `fabriek.plugin` module inside the main `fabriek` distribution. External plugins depend on `fabriek`, but the documented import surface is restricted to that module. A loader-time import audit and contract-compatibility tests enforce the boundary; a separate distribution is deferred until there is a real need.

> **Contract-compatibility acceptance criterion:** unit 14 must ship tests that pin the public import surface, value types, lifecycle signatures, capability and error taxonomy, version compatibility, and serialization or round-trip behavior, so a change that breaks a published plugin fails CI.

## Q2. How are backend plugins registered?

The user direction is explicit: mirror document-extension registration. Docs
extensions are `module:Class` refs in the pipeline `extensions:` list, loaded
from `extensions_dir`, with no auto-discovery. A backend plugin should use the
same explicit, local registration path.

A) Use the existing pipeline `extensions:` list. Add
   `Registry.add_backend` so an extension's `register(registry)` can register a
   backend exactly as it registers a document loader. No entry-point discovery.
   (Recommended)

B) Add a separate `backends:` list of explicit `module:Class` refs, loaded by
   the same extension loader and security checks, to keep backend declarations
   distinct from document loaders.

C) Keep entry-point discovery for backends while leaving document extensions
   unchanged. This contradicts the consistency direction and is kept only as a
   documented rejected alternative.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Use the existing pipeline `extensions:` list with explicit `module:Class` refs. The extension's `register(registry)` calls a public registry protocol method `add_backend`; there is no entry-point discovery.

## Q3. What selection and diagnostic surface should operators get?

A) Add `--backend NAME` to run and fanout commands, plus `fabriek backend list`
and `fabriek backend inspect NAME`. Docker remains the default. (Recommended)

B) Add `backend list` and an environment variable for selection, with no CLI
backend flag.

C) Add a pipeline configuration field for selection and `backend list`, with no
CLI flag.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Add `--backend NAME` to run and fanout, plus `fabriek backend list` and `fabriek backend inspect NAME`. Docker remains the default.

## Q4. Which lifecycle should the public contract publish?

A) Publish the unit-7 async run-scoped provider and session lifecycle:
prepare, provision, execute, export, cancel, and close, with public request,
result, capability, and error value types. (Recommended)

B) Design a new, smaller public lifecycle separate from the unit-7 contract.

C) Publish only execute and close publicly; keep preparation and export
internal.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Publish the unit-7 async run-scoped lifecycle: prepare, provision, execute, export, cancel, and close, with public request, result, capability, and error value types.

> **Clarification (agreed 2026-12-06):** publishing the execution lifecycle does not require plugins to build a viz. The plugin supplies execution mechanics and facts; fabriek core keeps pipeline traversal, retries, verdicts, run state, fanout grouping, checkpoint projection, and the shared ViewReadModel/UI. Plugin-specific visual treatments are out of scope.

## Q5. What may a plugin receive from the operator environment?

A) Only explicit plugin configuration, the workspace or prepared input, and the
documented execution request. No inherited environment, secret store, or
control-plane credentials. Secret resolution stays in the shared core where
possible. (Recommended)

B) A restricted environment plus explicit configuration.

C) Direct access to the operator environment and secret stores.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Explicit plugin configuration, the workspace or prepared input, and the documented execution request only. No inherited environment, secret store, or control-plane credentials; secret resolution stays in shared core where possible.

## Q6. How is plugin trust stated and enforced?

A) Plugins are trusted in-process code with the operator's privileges. Document
that plainly, do not claim sandboxing, and leave a future out-of-process mode as
a separate design. (Recommended)

B) Require out-of-process plugin isolation before any public plugin ships.

C) Run in process now, but require a plugin permission manifest that limits
filesystem, network, and credential access.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Plugins are trusted in-process code with the operator's privileges. A plugin is responsible for its own sandboxing; fabriek is the driver only. A plugin may run on the local system for an operator who does not want sandboxing and wants a mechanical orchestrator.

## Q7. Which capabilities are part of the first public contract?

A) Cancellation, workspace import, workspace export, and remote durable status
as optional capabilities. The shared core checks capabilities and fails loudly
when a needed operation is not supported. (Recommended)

B) Execute and cancel are the only public capabilities; all other lifecycle
operations are mandatory.

C) Add streaming logs and remote status now; defer the remaining capabilities.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Cancellation, workspace import, workspace export, and remote durable status are optional capabilities. Streaming logs are mandatory in the first public contract and must not be lost: the existing viz streams logs, so every backend must provide a log or event stream or fail loudly. Docker and the local host runner stream stdout and stderr; Kubernetes streams pod or Job logs. The shared core checks advertised capabilities and fails loudly when a required operation is unsupported.

## Q8. What compatibility policy applies to the public API?

A) Each plugin declares its public API major version. Fabriek accepts the same
major version, supports all minor releases on that major version, and refuses an
incompatible plugin at load time with a clear diagnostic naming both versions.
(Recommended)

B) Require an exact API version match.

C) Do not enforce versions at load time; rely on documentation.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Each plugin declares its public API major version. Fabriek accepts the same major, supports all minor releases on that major version, and refuses an incompatible plugin at load time with a diagnostic naming both versions.

## Q9. What is the Docker and conformance relationship?

A) Keep Docker as the built-in default, make it implement the public contract,
and run the public conformance suite against it. Ship one small bundled local backend plugin
in the repository. (Recommended)

B) Keep Docker internal; only external plugins use the public API.

C) Convert Docker into an external plugin now.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Keep Docker as the built-in default, make it implement the public contract, and run the public conformance suite against it. Ship one usable local host-process backend plugin bundled with Fabriek in the repository.

## Q10. What compatibility help should fabriek ship for plugin authors?

Fabriek does not approve, certify, or support external plugins. A plugin author
is responsible for their own backend, including sandboxing and production
support.

A) Ship a pytest-based conformance suite and a usable bundled local backend plugin.
Fabriek CI runs the suite against Docker and the example to protect the public
contract. External authors can run it themselves; it is not an approval or
support gate. Unit 15's AKS plugin runs it as our own release check, not as a
support promise. (Recommended)

B) Ship documentation only.

C) Provide a separate conformance CLI, but no in-repo bundled local backend plugin.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Ship a pytest-based conformance suite and a usable bundled local backend plugin. Fabriek CI runs the suite against Docker and the example to protect the public contract. External authors can run it themselves; it is not an approval or support gate. Unit 15's AKS plugin runs it as our own release check, not as a support promise.

## Q11. How do plugin failures and cancellation affect a run?

A) Wrap plugin exceptions in the public backend error taxonomy, fail the run,
attempt cleanup, and never report success for a plugin failure. Cancellation and
cleanup are deterministic and bounded where the contract can enforce them.
(Recommended)

B) Treat plugin exceptions as transient and retry them.

C) Let each plugin decide how failures and cancellation map to run state.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Wrap plugin exceptions in the public backend error taxonomy, fail the run, attempt cleanup, and never report success for a plugin failure. Cancellation and cleanup are deterministic and bounded where the contract can enforce them.

## Q12. Does backend selection apply to fanout?

A) One backend applies to a whole fanout invocation; mixed-backend fanout stays
out of scope. (Recommended)

B) Each fanout entry may select its own backend.

C) Keep fanout on Docker only; `--backend` applies to single runs only.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. One backend applies to the whole fanout invocation; mixed-backend fanout is out of scope.

