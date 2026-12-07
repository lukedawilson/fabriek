# Unit-14 Business Logic Model - Public Backend Plugin API

**Status**: GENERATED - AWAITING USER APPROVAL (2026-12-06).

## Loading and Registration Flow

1. Fabriek reads the pipeline `extensions:` list.
2. For each explicit `module:Class` ref, the loader applies the public import
   audit and rejects internal or workspace-resident imports.
3. The loader imports the module and instantiates the extension.
4. The loader calls the extension's `register(registry)`. Document-only
   extensions keep working; a backend extension submits providers through
   `add_backend`.
5. For each submitted provider, `add_backend` checks the declared public API
   major version against the Fabriek API version. A mismatch fails at load time
   and names both versions.
6. `add_backend` checks the provider's declared capabilities and applies the
   public import audit to the provider module. Registration checks provider
   metadata only.
7. `add_backend` creates an immutable `PluginDescriptor` and registers it
   atomically. A duplicate name or a failed check leaves no partial descriptor.

Docker is registered as the built-in default. The bundled local backend plugin
is registered through the same loader path when the pipeline lists it.

## Backend Selection Flow

1. The CLI `--backend NAME` value takes precedence.
2. If absent, the pipeline default applies.
3. If absent, Docker is selected.
4. A fanout selects one backend for the whole invocation. Each entry uses the
   same selection.
5. An unknown name fails before any run is created. The diagnostic names the
   requested backend and the registered names.

## Session Open and Preparation

1. Core resolves the selected `PluginDescriptor`.
2. Core constructs `PluginConfig` from the explicit pipeline backend
   configuration. It does not merge `os.environ`.
3. Core calls `provider.open(open_request)` with the run identity, workspace,
   state directory, and explicit config.
4. The provider returns a run-scoped `BackendSession`.
5. Core checks that the session exposes the mandatory ordered log stream. A
   missing stream fails before prepare or execution.
6. Core calls `prepare` with the prepared workspace or input request.
7. If setup work exists, core calls `provision`. Provision is a lifecycle
   method, not an advertised capability.
8. A missing or invalid credential raises `BackendError` before execution.
   Core fails the run and does not retry authentication as transient.

## Step Execution Flow

1. Core builds an `ExecutionRequest` with the prepared command or operation,
   cwd, explicit environment, mounts or input, timeout, network values,
   pipeline and step identity, and config reference.
2. Core checks the required capability before calling an optional operation.
3. Core calls `session.execute(request)`.
4. The session emits ordered `LogEvent` values while it executes.
5. The session returns `BackendResult` with exit code, output, duration,
   timeout, and workspace-write facts.
6. Core records the result and applies stage routing, retry, verdict, and
   fanout rules. The plugin does not decide those rules.
7. Core returns the step result to the stage. Export and close are not
   per-step operations.
8. At run finalization, after the final step or terminal failure or
   cancellation, core calls `export` once if the provider supports it, then
   calls `close` once. Close is idempotent.

> Historical note: this design record predates the pre-host-action export.
> `docs/plugin-api.md` is the normative contract. Core may also call `export`
> before a host-side built-in action that reads the workspace (such as
> `commit`), so export may be called more than once per run, and a backend
> without `workspace_export` fails that action with `BackendCapabilityError`.

## Failure and Cancellation Flow

1. A plugin exception is wrapped in `BackendError`.
2. Core marks the run failed and attempts cleanup through `cancel` and
   `close`.
3. A cancellation request calls `session.cancel` with a bounded wait where the
   contract can enforce it.
4. A cancelled run is never reported as successful.
5. A missing capability, missing log stream, incompatible version, or missing
   credential fails before success is recorded.
6. If close fails, core records the cleanup failure and preserves the original
   run failure.

## Log Flow

- `LogEvent` carries a per-session sequence, timestamp, level, message or
  structured payload, and step identity when known.
- The session stream is mandatory. A backend without a log stream fails
  loudly.
- The existing viz consumes the shared run and log projection. A plugin does
  not provide its own viz.

## Conformance Flow

1. An author calls `run_conformance(provider)` from their own tests.
2. The seam checks the public API version, descriptor shape, capabilities,
   lifecycle operations, mandatory log stream, export and cancel behavior, and
   a missing-credential failure case.
3. The seam returns a structured `ConformanceResult`.
4. The seam does not require a live cloud identity. Provider-specific live
   checks remain in the plugin's own tests.
5. Fabriek CI runs the same seam against Docker and the bundled local backend
   plugin.

## Fanout Flow

1. The fanout parent selects one backend for the whole invocation.
2. Each fanout entry opens its own run-scoped session through the same
   provider.
3. Sessions are never shared across entries.
4. Fanout progress and outcome aggregation stay in the shared fanout model.
5. The plugin does not group, route, or aggregate fanout entries.

## Docker and Bundled Local Backend

- Docker is a built-in provider implementing the public protocols.
- The bundled local backend plugin is a normal descriptor under
  `src/fabriek/plugins/local/`, registered through the same extension path.
- The local plugin executes on the host, streams logs, and is documented as
  trusted local execution without sandboxing.
- A future extraction of Docker to `src/fabriek/plugins/docker/` preserves the
  same descriptors, protocols, and session behavior.

## Error Handling

- Load errors: public API version mismatch, duplicate name, unknown name,
  import audit failure, malformed descriptor.
- Configuration errors: missing mapping, plugin validation failure.
- Authentication errors: missing or invalid credentials, raised before
  execution.
- Execution errors: non-zero exit, timeout, backend transport failure.
- Capability errors: unsupported optional operation.
- Cancellation errors: cancellation requested but not completed in the bounded
  window.
- Cleanup errors: close or resource release failure.
- Every error names the backend and the reason. No error leaks credential
  values.

## Property-Based Test Targets

- Public value serialization round trips.
- `PluginConfig` mapping immutability and equality.
- Capability set round trips and membership invariants.
- Descriptor registration idempotence and duplicate rejection.
- Conformance result determinism for the same provider.
- Backend selection determinism.
