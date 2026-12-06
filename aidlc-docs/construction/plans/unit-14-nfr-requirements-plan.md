# Unit 14 NFR Requirements Plan - Public Backend Plugin API

**Stage**: CONSTRUCTION / NFR Requirements

**Status**: APPROVED (2026-12-06T20:29:59Z). User: "approve and continue". Q-NFR1 to Q-NFR6 answered; NFR artifacts generated.

**Inputs**

- Requirements: `aidlc-docs/inception/requirements/unit-14-requirements.md`
- Application Design: `aidlc-docs/inception/application-design/`
- Functional Design: `aidlc-docs/construction/unit-14/functional-design/`
- Reuse Analysis: `aidlc-docs/construction/unit-14/reuse-analysis.md`
- Execution plan: `aidlc-docs/inception/plans/execution-plan.md`

## Scope

Unit 14 publishes a public backend plugin contract inside the main `fabriek`
distribution. Plugins are trusted in-process code, own their sandboxing and
authentication, and receive only explicit configuration. The NFR work turns
the approved NFR-14.x statements into concrete decisions for the import
boundary, loading performance, conformance execution, contract testing,
observability and redaction, and the local-tool resiliency scope.

NFR Design and Infrastructure Design are skipped by the approved execution
plan. NFR Requirements therefore records the decisions that Code Generation
will implement and verify.

## NFR Requirements Checklist

- [x] Q-NFR1 answered: public import-audit depth
- [x] Q-NFR2 answered: plugin load and conformance performance
- [x] Q-NFR3 answered: conformance execution environment
- [x] Q-NFR4 answered: contract test matrix
- [x] Q-NFR5 answered: observability and redaction
- [x] Q-NFR6 answered: security and resiliency scope
- [x] NFR requirements artifact generated
- [x] Tech stack decisions artifact generated
- [x] Security, resiliency and PBT compliance recorded
- [x] NFR Requirements approval gate presented

## Context Questions

### Q-NFR1. How strict should the public-module import audit be?

The loader must reject accidental imports of Fabriek internals, but plugins are
trusted in-process code and cannot be sandboxed by an import check.

A) Run a static AST scan of the plugin module tree for imports and literal
`importlib.import_module` or `__import__` targets. Reject `fabriek.core`,
`fabriek.engine`, `fabriek.backends`, `fabriek.viz` and `fabriek.reporting`;
allow only `fabriek.plugin` plus the Python standard library and the plugin's
own package. Add runtime import tests for the bundled local plugin and the
public contract suite. Document the audit as a best-effort accidental-coupling
guard, not a security boundary. (Recommended)

B) Install a runtime import hook or meta path finder that blocks internal
Fabriek imports while plugin code executes.

C) Do both static AST scanning and a runtime import hook.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Static AST scan of the plugin module tree for imports and literal importlib/__import__ targets, rejecting fabriek.core/engine/backends/viz/reporting and allowing only fabriek.plugin, stdlib, and the plugin package. Runtime import tests cover the bundled local plugin and contract suite. The audit is a best-effort accidental-coupling guard, not a security boundary.

### Q-NFR2. What performance policy applies to plugin load and conformance?

A trusted in-process plugin can block the process. A hard timeout cannot safely stop arbitrary Python code.

A) Do not impose a hard wall-clock timeout on plugin import or execution. Record plugin load time and full conformance runtime in CI. Fail only on a documented regression threshold, for example more than 2x the recorded baseline. Document that a trusted plugin can block startup. (Recommended)

B) Enforce a hard 2 second import/load timeout using a thread.

C) Do not measure plugin load or conformance runtime.

D) Other (please describe after [Answer]: A. No hard wall-clock timeout for trusted in-process plugin code. Measure plugin load and full conformance runtime in CI and fail only on a documented regression threshold, for example more than 2x the recorded baseline. Document that a plugin can block startup.

### Q-NFR3. What execution environment must the conformance suite support?

A conformance run must be usable by an external plugin author without Fabriek's cloud or network setup.

A) Run in CI and locally with no network or cloud dependency. Use temporary directories, a deterministic echo or short command for execute, real Docker and the bundled local backend plugin, explicit per-operation timeouts, and missing-credential plus unsupported-capability cases. (Recommended)

B) Allow network and cloud calls in conformance, with live AKS optional.

C) Provide documentation-only conformance.

D) Other (please describe after [Answer]: A. Run in CI and locally with no network or cloud dependency. Use temporary directories, a deterministic echo or short command for execute, real Docker and the bundled local backend plugin, explicit per-operation timeouts, and missing-credential plus unsupported-capability cases.

### Q-NFR4. What contract test matrix is a release blocker?

A) Run in CI on every pull request: snapshot tests for the public `__all__`, protocol and method signatures, dataclass fields and defaults, capability and error taxonomy, and version constants; Hypothesis round-trip and invariant properties; plus a clean-venv test that installs the built wheel, imports only `fabriek.plugin`, and builds and loads a minimal plugin against it. Treat all of it as a release blocker. (Recommended)

B) Run the snapshot and Hypothesis tests but not the clean-venv wheel test.

C) Rely on the conformance suite only.

D) Other (please describe after [Answer]: A. Run the contract matrix in CI on every pull request. Snapshot tests pin the public `__all__`, protocol and method signatures, dataclass fields and defaults, capability and error taxonomy, and version constants. Hypothesis properties cover round trips and invariants. A clean-venv test installs the built wheel, imports only `fabriek.plugin`, and builds and loads a minimal plugin against it. All of it is a release blocker.

### Q-NFR5. What observability and redaction policy applies to plugins?

A) Emit structured core lifecycle events with plugin name, session id, run id, operation, outcome, and duration. Log configuration key names and presence, never values. The plugin owns redaction of its own log output. The public LogEvent stream is mandatory. (Recommended)

B) Core logs raw plugin stdout/stderr and configuration values.

C) No core observability; rely entirely on the plugin.

D) Other (please describe after [Answer]: tag below)

[Answer]: tag below)

[Answer]: tag below)

[Answer]: tag below)

[Answer]: A. Core emits structured lifecycle events with plugin name, session id, run id, operation, outcome, and duration. Core logs configuration key names and presence, never values. The plugin owns redaction of its own log output. The public LogEvent stream is mandatory.

### Q-NFR6. What are the security and resiliency boundaries?

Unit 14 is a local plugin API, not a hosted service. It must not add production availability or incident-response obligations that the unit cannot meet.

A) Local trusted in-process plugin model: no new listener, network service, credential store, or production HA/DR commitment. Core still enforces bounded cancellation and cleanup, no false success, the mandatory log stream, and fail-loud authentication, version, and capability errors. Production HA/DR, backup, multi-zone, incident-response and formal change rules are N/A for this unit. (Recommended)

B) Add production HA/DR, multi-zone and incident response for plugin execution.

C) Defer all resiliency decisions to unit 15.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Local trusted in-process plugin model. No new listener, network service, credential store, or production HA/DR commitment. Core still enforces bounded cancellation and cleanup, no false success, the mandatory log stream, and fail-loud authentication, version, and capability errors. Production HA/DR, backup, multi-zone, incident-response, and formal change rules are N/A for this local tool.
