# Unit-14 NFR Requirements (public backend plugin API)

> **Status: NFR REQUIREMENTS APPROVED (2026-12-06T20:29:59Z). User: "approve and continue".**

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-12-06. Sources:
`aidlc-docs/inception/requirements/unit-14-requirements.md`, the approved
Application Design, the approved Functional Design, the approved Keep it DRY
reuse analysis, and the answers in
`aidlc-docs/construction/plans/unit-14-nfr-requirements-plan.md`.

## Positioning

Unit 14 publishes a stable backend plugin contract inside the main `fabriek`
distribution. It adds no runtime service, listener, credential store, remote
surface, or production deployment. Plugins are trusted in-process code with the
operator's privileges; they own their sandboxing, authentication, and support.
Fabriek remains the driver and keeps pipeline traversal, run state, fanout
grouping, verdicts, and the shared view model.

The non-functional work is therefore about contract stability, honest failure,
bounded cleanup, clear diagnostics, and documentation sufficient for an
external agent to build an AKS backend without reading Fabriek source.

## NFR requirements

| ID | Category | Requirement | Verification |
| --- | --- | --- | --- |
| NFR-14.1 | Compatibility | Within a public API major version, all supported minor releases remain usable by plugins built against that major. Removing or changing a public symbol, signature, value type, capability, or error member requires a major-version bump. | Version policy tests and load-time refusal tests. |
| NFR-14.2 | Testability | Contract-compatibility tests fail when the public surface changes incompatibly. They cover imports, signatures, value round trips, error taxonomy, and version checks. | CI contract matrix and Hypothesis properties. |
| NFR-14.3 | Maintainability | `fabriek.plugin` is self-contained and does not import `fabriek.engine`, `fabriek.viz`, `fabriek.reporting`, or a concrete backend adapter. Plugins import only `fabriek.plugin`; a loader-time import audit rejects internal imports and literal dynamic-import targets. | Static AST audit, runtime import tests, and the public contract suite. |
| NFR-14.4 | Portability | Unit 14 adds no new runtime dependency. The public plugin module uses the Python standard library. | Dependency review and clean-venv wheel test. |
| NFR-14.5 | Reliability | A plugin exception, missing capability, missing log stream, or incompatible version produces a clear failure, not a silent success or a partial run reported as successful. | Failure-path tests and conformance cases. |
| NFR-14.6 | Reliability | Cancellation and cleanup have bounded waits where the contract can enforce them. A cancelled run is not reported as successful. | Cancellation and cleanup tests in the conformance suite. |
| NFR-14.7 | Security | No inherited environment, secret store, or control-plane credential is passed to a plugin. Credentials do not appear in logs or error messages. | Configuration tests, sentinel tests, and log redaction checks. |
| NFR-14.8 | Security | Documentation states plainly that plugins are trusted in-process code with operator privileges and that the plugin owns sandboxing and support. | Documentation review and external-agent acceptance. |
| NFR-14.9 | Usability | Backend selection errors, duplicate names, unknown names, incompatible versions, and missing capabilities name the backend and the reason. | CLI and loader diagnostic tests. |
| NFR-14.10 | Compliance | The external-agent documentation acceptance criterion is a release blocker. Documentation is not optional follow-up work. | Documentation gate in release verification. |
| NFR-14.11 | Testability | Hypothesis remains the framework. Public value types and version or capability mappings have round-trip and invariant properties where applicable. | Hypothesis suite in CI. |
| NFR-14.12 | Compatibility | Existing Docker users keep the current default journey, pipeline format, and CLI behavior. Backend selection and diagnostics are additive. | Existing suite plus additive CLI tests. |
| NFR-14.13 | Packaging | The public module ships in the main `fabriek` distribution and remains versioned with it. External plugins depend on `fabriek`; no separate plugin-api install is required. Extraction to a separate distribution is deferred. | Wheel contents, clean-venv install, and import test. |

## Category dispositions

| NFR category | Disposition |
| --- | --- |
| Scalability | N/A - local on-demand tool; no scheduler, queue, or concurrency target |
| Performance | Applicable - plugin load and conformance runtime measured in CI; no hard in-process timeout |
| Availability | N/A - no service SLA or production availability commitment |
| Security | Applicable - trusted plugin model, explicit configuration, no inherited secrets, fail-loud diagnostics |
| Reliability | Applicable - bounded cancellation and cleanup, no false success, mandatory logs |
| Maintainability | Applicable - self-contained public module, AST import audit, contract tests |
| Usability | Applicable - actionable diagnostics and external-agent documentation gate |
| Portability | Applicable - Python >=3.12, no new runtime dependency |
| Compliance | Scoped - public API version policy and documentation gate; no new regulatory obligation |

## Security baseline compliance

| Rule | Status | Justification |
| --- | --- | --- |
| SECURITY-01 encryption at rest and in transit | N/A | No new storage or transport is introduced. |
| SECURITY-02 network intermediary access logging | N/A | No network intermediary or proxy is added. |
| SECURITY-03 application logging without secrets or PII | Compliant | Core emits structured lifecycle events and logs configuration key names and presence, never values. Plugins own their log redaction. |
| SECURITY-04 web security headers | N/A | No web endpoint is added by this unit. |
| SECURITY-05 input validation and injection prevention | Compliant | Public requests and results are typed value objects; plugin configuration is validated by the plugin; the import audit rejects internal imports and literal dynamic-import targets. |
| SECURITY-06 least privilege | Compliant | No IAM or RBAC surface is added. The plugin receives only explicit configuration and documented execution inputs. |
| SECURITY-07 deny-by-default network | N/A | The unit adds no listener or network policy. A plugin's own network behavior is its responsibility and is documented. |
| SECURITY-08 authorization and object ownership | N/A | Single local operator. Backend authentication is plugin-owned; Fabriek does not assert a backend identity. |
| SECURITY-09 hardening and generic production errors | Compliant | No default credentials or hidden fallback. Missing authentication, version, or capability fails loudly. |
| SECURITY-10 supply chain and dependency pinning | Compliant | No new runtime dependency. Existing pins and the lock file remain. |
| SECURITY-11 secure design and defense in depth | Compliant | Trust is documented; import audit, contract tests, conformance, and version checks provide layered accidental-failure detection. |
| SECURITY-12 authentication and session management | N/A | No new authentication or session surface. Fabriek local CLI and submission API authentication remain unchanged. |
| SECURITY-13 integrity and safe deserialization | Compliant | Public value types have serialization round trips; version and contract tests pin the surface. |
| SECURITY-14 security alerting and log retention | N/A | Local tool, no production security monitoring or log-retention service. |
| SECURITY-15 fail-safe error handling | Compliant | Plugin exceptions are wrapped in the public error taxonomy, cleanup is attempted, and no plugin failure is reported as success. |

## Resiliency baseline compliance

| Rule | Status | Justification |
| --- | --- | --- |
| RESILIENCY-01 workload criticality and impact | Scoped | Local operator tool. A plugin failure fails the run; no shared service is taken down. |
| RESILIENCY-02 availability and recovery targets | N/A | No SLA or production availability commitment. |
| RESILIENCY-03 change management | Compliant | Changes flow through the repository PR, CI, and release process; the public contract has an explicit version policy. |
| RESILIENCY-04 automated deployment and rollback | N/A | No deployment target is added. Package rollback uses the existing release version. |
| RESILIENCY-05 observability | Compliant | Structured lifecycle events, mandatory LogEvent stream, and existing console and run-history output. |
| RESILIENCY-06 health checks | N/A | No service or long-running listener is added. |
| RESILIENCY-07 alarms and capacity monitoring | N/A | No production capacity or alerting surface. |
| RESILIENCY-08 multi-zone and regional topology | N/A | Local tool; no regional deployment. |
| RESILIENCY-09 auto-scaling and quotas | N/A | No service capacity or autoscaling. |
| RESILIENCY-10 timeouts, circuit breaking, graceful degradation | Scoped | Cancellation, cleanup, and conformance operations have bounded waits where the contract can enforce them. A trusted plugin can block startup; this is documented rather than hidden behind an unsafe thread timeout. |
| RESILIENCY-11 backups, retention, restore validation | N/A | No new store or durable plugin state. |
| RESILIENCY-12 failover and disaster recovery | N/A | No production failover or DR commitment. |
| RESILIENCY-13 resiliency testing | Compliant | Conformance covers failure, cancellation, missing credentials, and unsupported capabilities; the full suite and Docker tests remain. |
| RESILIENCY-14 incident response | N/A | Local tool; no production incident process. |
| RESILIENCY-15 corrective actions and post-incident review | N/A | Local tool; no production incident process. |

## Property-based testing compliance

| Rule | Status | Evidence |
| --- | --- | --- |
| PBT-02 round-trip | Compliant | Hypothesis round trips cover public request, result, configuration, capability, and log-event serialization. |
| PBT-03 invariants | Compliant | Properties cover registry uniqueness, version mapping, capability checks, and idempotent close. |
| PBT-07 generator quality | Compliant | Generators produce realistic plugin names, versions, capabilities, configuration mappings, and request values. |
| PBT-08 shrinking and reproducibility | Compliant | Hypothesis's default shrinking and example database are retained. |
| PBT-09 framework selection | Compliant | Hypothesis is the selected framework; no new PBT dependency. |

## Performance evidence

- Plugin load time and full conformance runtime are recorded in CI.
- A regression beyond a documented 2x baseline fails the relevant check.
- No hard wall-clock timeout is imposed on in-process plugin code; a trusted plugin can block startup and this is documented.
- Conformance runs with no network or cloud dependency, temporary directories, a deterministic echo or short command, real Docker and the bundled local backend plugin, and explicit per-operation timeouts.

## Verification evidence

- Public import audit tests.
- Contract snapshot, Hypothesis, and clean-venv wheel tests.
- Docker and bundled local backend conformance runs.
- Missing-credential and unsupported-capability cases.
- Cancellation, cleanup, and no-false-success tests.
- External-agent documentation gate.
- ASCII and em-dash checks.

## Approval

- **Reviewed by**: Fabriek planning agent (NFR and tree review)
- **Approved at**: PENDING USER APPROVAL
