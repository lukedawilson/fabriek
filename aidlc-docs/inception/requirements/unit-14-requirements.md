# Unit-14 Requirements - Public Backend Plugin API

> **Status: REQUIREMENTS APPROVED (2026-12-06T18:51:56Z).** User: "3" (Approve & Continue).

## Intent Analysis Summary

**User request:** "Next, a public surface for slotting in backends (e.g. AKS). We have an intent already, start functional requirements"

**Supporting user direction:**
- "For consistency, the mechanism for registering a new backend should mirror the one for registering a docs extension"
- "Will also need to be properly documented so an agent can build against it if I point them to https://pypi.org/project/fabriek/ and say 'go build me an AKS backend for this'"
- "Versioning now becomes a thing, so we need extra tests to verify we don't break the contract"
- "But should support all minor releases on this major"
- "Do you mean, what must it prove to us? Nothing, it's their funeral. We're not SaaS, we don't approve or support anything"
- "Do we leave authentication to the plugin? I think we should"

**Request type:** Public extension contract and plugin packaging for fabriek backends.

**Scope estimate:** Medium to large. The unit defines and publishes a versioned plugin API, adds explicit backend registration through the existing extension mechanism, introduces backend selection and diagnostics, updates the built-in Docker backend to implement the public contract, ships one usable bundled local backend plugin, and adds contract and conformance tests. It does not implement the Kubernetes/AKS backend, which is unit 15.

**Complexity estimate:** High. The public surface becomes a compatibility commitment. The work crosses packaging, dependency direction, registration, lifecycle, error handling, authentication boundaries, documentation, and tests.

## Functional Requirements

### Public API package and versioning

- **FR-14.1** Fabriek shall publish a stable public module named `fabriek.plugin` inside the main `fabriek` distribution. External plugins shall depend on `fabriek` but shall import only `fabriek.plugin`, never `fabriek.core` or `fabriek.engine`. A separate `fabriek-plugin-api` distribution is deferred until there is a real need.
- **FR-14.2** The public module shall expose the backend provider protocol, the run-scoped backend session protocol, execution request and result values, capability values, and the public backend error taxonomy. It shall not expose internal engine modules or backend adapter packages.
- **FR-14.3** Each plugin shall declare its public API major version. Fabriek shall accept the same major version, support all minor releases on that major version, and refuse an incompatible plugin at load time with a diagnostic naming both the plugin version and the fabriek API version.
- **FR-14.4** Unit 14 shall add contract-compatibility tests that pin the public import surface, public value types, lifecycle method signatures, capability and error taxonomy, version compatibility, and serialization or round-trip behavior of public values.

### Registration and selection

- **FR-14.5** Backend registration shall mirror document-extension registration. A pipeline shall list explicit `module:Class` refs in its existing `extensions:` list. The loaded extension's `register(registry)` call shall be able to call a public `add_backend(provider)` registry method. There shall be no Python entry-point auto-discovery.
- **FR-14.6** The public registry protocol shall be defined in `fabriek.plugin`, not in an engine-internal module. The engine registry may implement it, but plugins shall not import engine internals.
- **FR-14.7** Duplicate backend names and unknown backend names shall fail loudly. Backend name resolution shall be deterministic.
- **FR-14.8** Fabriek shall add `--backend NAME` to run and fanout commands and shall add `fabriek backend list` and `fabriek backend inspect NAME`. Docker shall remain the default backend. The commands shall not require a backend selector for existing Docker users.
- **FR-14.9** One backend shall apply to a whole fanout invocation. Mixed-backend fanout is out of scope.

### Public lifecycle and capabilities

- **FR-14.10** The public backend contract shall be the unit-7 asynchronous run-scoped lifecycle: `prepare`, `provision`, `execute`, `export`, `cancel`, and `close`. Every operation shall be asynchronous at the public boundary.
- **FR-14.11** Cancellation, workspace import, workspace export, and remote durable status shall be optional capabilities. The shared core shall check advertised capabilities and fail loudly when a required operation is not supported.
- **FR-14.12** Streaming logs or an equivalent execution-event stream shall be mandatory in the first public contract. The existing viz streams logs, and a backend shall not silently produce a run with no log stream. A backend that cannot stream logs shall fail loudly.
- **FR-14.13** A plugin shall supply execution mechanics and execution facts only. Fabriek core shall retain pipeline traversal, stage routing, retries, verdicts, run state, checkpoint projection, fanout grouping, and the shared view model. Plugins shall not provide a second orchestration path or a second viz.

### Plugin environment and authentication

- **FR-14.14** A plugin shall receive only explicit plugin configuration, the workspace or prepared input described by the contract, and the documented execution request. It shall not receive inherited environment variables, direct secret-store access, or fabriek control-plane credentials.
- **FR-14.15** Backend authentication shall be plugin-owned. Fabriek core shall not authenticate to AKS or any other backend service, hold cloud credentials, refresh tokens, or broker backend credentials. The plugin shall acquire, refresh, and expire its credentials and shall fail loudly when authentication is missing or invalid.
- **FR-14.16** The plugin shall document its authentication model, including whether it uses a kubeconfig, workload identity, API key, operator-supplied credential file, or no authentication. Fabriek shall not interpret, log, or persist backend credentials.
- **FR-14.17** Plugin failures shall be wrapped in the public backend error taxonomy. The run shall fail, cleanup shall be attempted, and a plugin failure shall never be reported as success. Cancellation and cleanup shall be deterministic and bounded where the contract can enforce them.

### Trust and sandboxing

- **FR-14.18** Plugins shall be documented as trusted in-process code that runs with the operator's privileges. The plugin owns its sandboxing and production support. Fabriek is the driver only and shall not claim to sandbox a plugin.
- **FR-14.19** A plugin may run on the local system for an operator who does not want sandboxing and wants a mechanical orchestrator. The bundled local backend plugin is trusted local execution, not a production default.

### Built-in and bundled backends

- **FR-14.20** Docker shall remain the built-in default backend, shall implement the public contract, and shall run the public conformance suite.
- **FR-14.21** Fabriek shall ship one usable local host-process backend plugin bundled with Fabriek. It shall execute a real pipeline locally, stream logs, pass the conformance suite, and be selected by name. It shall be documented as a trusted local executor without sandboxing.

### Conformance and compatibility help

- **FR-14.22** Fabriek shall ship a pytest-based conformance suite and the bundled local backend plugin. Fabriek CI shall run the suite against Docker and the bundled local backend plugin to protect the public contract.
- **FR-14.23** The conformance suite is self-service compatibility help. It is not an approval, certification, or support gate. External authors may run it themselves. Unit 15's AKS plugin shall run it as our own release check, not as a support promise.
- **FR-14.24** The only technical gates shall be the load-time major-version check and the capability checks. Fabriek shall not maintain an approved-plugin list or provide production support for external plugins.

### Documentation

- **FR-14.25** The public PyPI page and linked public documentation shall be sufficient for an external agent, given only the PyPI URL and the instruction to build an AKS backend, to implement, package, register, test, and select a backend without reading fabriek source.
- **FR-14.26** The public documentation shall cover the public import surface, API version declaration and compatibility, registration through the pipeline `extensions:` list, lifecycle and capabilities, request and result types, error taxonomy, credentials and environment boundaries, cancellation and cleanup, log streaming, conformance testing, packaging and distribution, and a complete AKS-oriented example or walkthrough.

## Non-Functional Requirements

- **NFR-14.1 Compatibility:** Within a public API major version, all supported minor releases shall remain usable by plugins built against that major. Removing or changing a public symbol, signature, value type, capability, or error member requires a major-version bump.
- **NFR-14.2 Contract tests:** Contract-compatibility tests shall fail when the public surface changes incompatibly. They shall cover imports, signatures, value round trips, error taxonomy, and version checks.
- **NFR-14.3 Dependency direction:** `fabriek.plugin` shall be self-contained and shall not import `fabriek.engine`, `fabriek.viz`, `fabriek.reporting`, or a concrete backend adapter. Plugins shall import only `fabriek.plugin`; a loader-time import audit shall reject internal imports and literal dynamic-import targets.
- **NFR-14.4 No new runtime dependency:** Unit 14 shall not add a new runtime dependency. The plugin API package shall use the Python standard library.
- **NFR-14.5 Failure correctness:** A plugin exception, missing capability, missing log stream, or incompatible version shall produce a clear failure, not a silent success or a partial run reported as successful.
- **NFR-14.6 Bounded cancellation:** Cancellation and cleanup shall have bounded waits where the contract can enforce them. A cancelled run shall not be reported as successful.
- **NFR-14.7 Security:** No inherited environment, secret store, or control-plane credential shall be passed to a plugin. Credentials shall not appear in logs or error messages.
- **NFR-14.8 Trust clarity:** Documentation shall state plainly that plugins are trusted in-process code with operator privileges and that the plugin owns sandboxing and support.
- **NFR-14.9 Diagnostics:** Backend selection errors, duplicate names, unknown names, incompatible versions, and missing capabilities shall name the backend and the reason.
- **NFR-14.10 Documentation gate:** The external-agent acceptance criterion in FR-14.25 is a release blocker. Documentation is not optional follow-up work.
- **NFR-14.11 Property-based tests:** Hypothesis shall remain the framework. Public value types and version or capability mappings shall have round-trip and invariant properties where applicable.
- **NFR-14.12 Local compatibility:** Existing Docker users shall keep the current default journey, pipeline format, and CLI behavior. Backend selection and diagnostics are additive.
- **NFR-14.13 Packaging:** The public module shall ship in the main `fabriek` distribution and remain versioned with it. External plugins depend on `fabriek`; no separate plugin-api install is required. Extraction to a separate distribution is deferred.

## Security Compliance

| Rule | Disposition |
|---|---|
| SECURITY-01 Encryption at rest and in transit | N/A. Unit 14 adds no store or transport. Backend transport security belongs to the plugin. |
| SECURITY-02 Network intermediary logging | N/A. No intermediary is added. |
| SECURITY-03 No secrets or PII in logs | Compliant. Plugin credentials shall not be logged; error output is redacted. |
| SECURITY-04 Web security headers | N/A. The public API is a Python plugin contract, not a web surface. |
| SECURITY-05 Input validation | Compliant. Backend names, versions, capabilities, and configuration are validated. |
| SECURITY-06 Least privilege | Compliant. No wildcard permissions or ambient credential grant is introduced. |
| SECURITY-07 Deny-by-default network | N/A. Unit 14 adds no network listener. |
| SECURITY-08 Authentication and authorization | N/A for backend services. Fabriek's own CLI and submission API authentication are unchanged. Backend authentication is explicitly plugin-owned. |
| SECURITY-09 Hardening | Compliant. No default credentials and no stack-trace or path leakage in public errors. |
| SECURITY-10 Supply chain | Compliant. The plugin API uses pinned Python packaging and no new runtime dependency. |
| SECURITY-11 Security separation | Compliant. Trusted in-process plugin execution is documented; sandboxing is plugin-owned. |
| SECURITY-12 Credential handling | Compliant. No inherited environment or control-plane credentials; plugin credentials are not logged. |
| SECURITY-13 Integrity | Compliant. Version compatibility and contract tests gate incompatible changes. |
| SECURITY-14 Alerting and retention | N/A. No new security log stream is introduced. |
| SECURITY-15 Fail-safe error handling | Compliant. Plugin errors fail the run, cleanup is attempted, and success is never fabricated. |

No non-compliant security findings.

## Resiliency Compliance

Unit 14 is a local-first library and plugin contract. Production HA, multi-zone, disaster recovery, and formal incident response are out of scope, consistent with the desktop-tool scope in `aidlc-state.md`.

- **RESILIENCY-01 Workload criticality:** Local operator tool. Documented.
- **RESILIENCY-02 RTO/RPO and DR:** N/A. No service is deployed.
- **RESILIENCY-03 Change management:** Existing PR and release process applies.
- **RESILIENCY-04 CI/CD and rollback:** Contract tests and the release rollback path apply.
- **RESILIENCY-05 Observability:** Existing logs, audit, and viz remain. Plugins must stream logs.
- **RESILIENCY-06 Health checks:** N/A. No long-running service is added.
- **RESILIENCY-07 Alarms and capacity:** N/A.
- **RESILIENCY-08 Multi-zone or multi-region:** N/A.
- **RESILIENCY-09 Auto-scaling and quotas:** N/A.
- **RESILIENCY-10 Timeouts and graceful degradation:** Plugin failures and cancellation are bounded and fail loudly.
- **RESILIENCY-11 Backups and restore:** N/A. No new store is introduced.
- **RESILIENCY-12 Failover:** N/A.
- **RESILIENCY-13 Resiliency testing:** Contract, conformance, and failure-path tests apply.
- **RESILIENCY-14 Incident response:** N/A for a local library.
- **RESILIENCY-15 Operations handover:** Documentation covers plugin author responsibilities.

No non-compliant resiliency findings in the local scope.

## Property-Based Testing Compliance

Hypothesis remains the framework.

- **PBT-02 Round trips:** Public request, result, capability, version, and error values shall round-trip through their documented forms where a serialized form exists.
- **PBT-03 Invariants:** Backend name uniqueness, capability consistency, version compatibility, and lifecycle ordering shall have invariant properties.
- **PBT-07 Generator quality:** Generators shall produce meaningful names, versions, capabilities, and error values.
- **PBT-08 Shrinking and reproducibility:** Failures shall shrink and reproduce.
- **PBT-09 Framework:** Hypothesis is selected.
- **PBT-01 Property identification** is a Functional Design obligation.

## Key Requirements Summary

Unit 14 publishes a stable `fabriek.plugin` module inside the main `fabriek` distribution. External backends import only that module and register through the existing pipeline `extensions:` list using explicit `module:Class` refs and a public `add_backend` registry method, with no entry-point discovery. A loader-time import audit and contract-compatibility tests enforce the boundary. Fabriek adds `--backend`, `backend list`, and `backend inspect`, with Docker remaining the default and one backend per fanout.

The public contract is the unit-7 asynchronous run-scoped lifecycle. Streaming logs are mandatory; cancellation, workspace import, workspace export, and remote durable status are optional capabilities checked by core. Plugins receive only explicit configuration, workspace or prepared input, and the execution request. They do not receive inherited environment, direct secret-store access, or control-plane credentials. Backend authentication is plugin-owned, and fabriek does not hold, refresh, broker, or log backend credentials.

Plugins are trusted in-process code with operator privileges and own their sandboxing and support. Docker implements the public contract and remains the default. A usable bundled local backend plugin demonstrates real execution and conformance. The pytest conformance suite is self-service compatibility help, not an approval or support gate. Documentation sufficient for an external agent to build an AKS backend from the PyPI URL alone is a release blocker, as are contract-compatibility tests for the public API.

## Deferred and Out of Scope

- A Kubernetes/AKS backend implementation. Unit 15 owns the external plugin.
- A plugin marketplace, auto-install, or auto-update.
- Sandboxing of plugin code.
- Approval, certification, or production support for external plugins.
- Mixed-backend fanout.
- A second orchestration path or a plugin-provided viz.
- Changes to Fabriek's local CLI authentication or submission API authentication.
- Moving Docker out of the main distribution. Docker remains bundled and built in.
- Python entry-point auto-discovery.
