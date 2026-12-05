# Unit-7 NFR Requirements (shared core, local backend seam)

> **Status: NFR REQUIREMENTS DRAFT - AWAITING USER APPROVAL (2026-12-05).**

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-12-05. Sources:
`aidlc-docs/inception/requirements/unit-7-requirements.md`, the approved
Application Design, the approved Functional Design artifacts under
`aidlc-docs/construction/unit-7/functional-design/`, and the answers in
`aidlc-docs/construction/plans/unit-7-nfr-requirements-plan.md`.

## Positioning

Unit 7 is a local v2 refactor. It introduces no runtime service, listener,
credential store, distributed store, or public plugin API. Its non-functional
work is therefore about preserving the current local guarantees while moving
orchestration, run state, fanout, view projection, and backend selection behind
shared contracts.

The v2 boundary changes one important assumption: v1 compatibility is not
required. V2 may ignore v1 run history and loop checkpoints, but it must not
delete them automatically. Performance and reliability evidence therefore
target v2-created runs and the existing local journey, not upgrade continuity.

## NFR requirements

| ID | Category | Requirement |
| --- | --- | --- |
| NFR-7.1 | Reliability | **Regression gate.** The full existing test suite, including Docker-marked integration tests and the real local end-to-end test, shall pass without test weakening. A test that asserts a v1 compatibility behavior v2 deliberately replaces may be replaced by a v2 behavior test, with the change documented in the release notes. |
| NFR-7.2 | Reliability | **State durability for v2 runs.** SQLite run-state and loop-checkpoint writes, resume, cancellation, and process interruption shall preserve crash-resumable guarantees for v2-created runs. A defect shall not silently lose, duplicate, or corrupt run state, artifacts, verdicts, attempt history, or terminal outcomes. V1 data is left untouched. |
| NFR-7.3 | Reliability | **Correctness under failure.** Existing bounded retries, timeouts, failure classification, cancellation behavior, and loud error handling shall remain. No new silent fallback may be introduced. Backend and view failures shall be classified through the existing error surfaces. |
| NFR-7.4 | Scalability | **No concurrency ceiling.** No quantified concurrency ceiling is required. Current local concurrency behavior is preserved and correctness takes priority over throughput. The refactor shall not add a scheduler, queue, or worker pool that changes local execution semantics. |
| NFR-7.5 | Performance | **No new hop, practical evidence.** The refactor shall not add a daemon, broker, network hop, or distributed store and shall not materially slow the local journey. Practical targets are measured during development and in the real Docker plus real LLM end-to-end run, following the unit-5 precedent. No CI wall-clock gate is added. |
| NFR-7.6 | Maintainability | **Dependency discipline and internal pluggability.** An AST-based pytest guard shall scan imports against an explicit allowed-dependency matrix. Shared core shall never import a backend package. Backend code shall not own traversal, routing, retries, verdicts, fanout grouping, or view shape. The backend registry shall be deterministic, duplicate names shall fail loudly, and unknown names shall fail loudly. Adding a Fabriek-shipped backend shall not require edits to orchestration, run-state, fanout, or view code. |
| NFR-7.7 | Testability | **Seam proof without Docker.** A test-only host-process backend under `tests/support/` shall be selected through the real registry and factory and shall execute a minimal real pipeline through shared orchestration. Tests shall not prove the seam by monkeypatching `startup_sandbox`. In-process tests shall use fake launchers and injected view sources where appropriate. Real Docker remains the production-backend proof. |
| NFR-7.8 | Security | **No new security surface.** No new listener, endpoint, credential store, remote surface, or trust boundary is introduced. Existing sandbox, egress, redaction, path, and git controls shall be preserved. The asynchronous bridge shall propagate cancellation, timeout, and errors through the existing loud-failure surfaces. The v1-data warning shall not print secret values or repository content. |
| NFR-7.9 | Observability | **Existing observability compatibility.** Existing console logs, audit JSONL, event output, and live UI payloads shall remain compatible. The v1-data encounter warning is emitted once per start and names the checkpoint or run directory without content. No new telemetry backend, metrics service, or dashboard is required. |
| NFR-7.10 | Portability | **Python and dependency baseline.** Python >=3.12 remains the runtime baseline. No new runtime dependency is introduced. The async contract uses the standard library (`async def`, `asyncio.to_thread`, one `asyncio.run` bridge). Existing pins for pydantic, OpenHands SDK and tools, and other runtime packages remain unchanged. |
| NFR-7.11 | Testability | **Property-based testing.** Hypothesis remains the framework. Round-trip properties shall cover run, step-attempt, fanout, and view snapshots plus backend request/result value objects where they serialize. Invariant properties shall cover state transitions, ordering, aggregation, registry uniqueness, and idempotent mapping. Generators shall be reviewable and shrinking shall produce reproducible examples. |
| NFR-7.12 | Maintainability | **Documentation boundary.** Internal architecture and AI-DLC documentation shall name the shared-core boundary, the dependency direction, the v2 data boundary, and the deferred unit-14 and unit-15 work. Public docs shall not promise a public plugin API or a Kubernetes backend that unit 7 does not deliver. Operator documentation shall explain the v1-data warning and explicit cleanup. |
| NFR-7.13 | Compliance | **V2 release gate.** Release verification shall run the full test suite, the Docker integration suite, the real Docker plus real LLM end-to-end journey, import-direction guards, and the v2 acceptance checks. Because v1 compatibility is not required, the gate does not include upgrade-without-edit verification. Release notes shall list every intentional breaking change. |

## Category dispositions

| NFR category | Disposition |
| --- | --- |
| Scalability | N/A - no quantified ceiling and no new scheduler; NFR-7.4 preserves current local behavior |
| Performance | Applicable - NFR-7.5, practical evidence with no CI wall-clock gate |
| Availability | N/A - local on-demand tool with no service SLA |
| Security | Applicable - NFR-7.8 preserves the existing trust boundaries; no new surface |
| Reliability | Applicable - NFR-7.1, NFR-7.2, and NFR-7.3 |
| Maintainability | Applicable - NFR-7.6 and NFR-7.12 |
| Usability | Scoped - existing CLI and UI behavior preserved; v1 warning must be actionable and non-secret |
| Portability | Applicable - NFR-7.10, Python >=3.12 and no new runtime dependency |
| Compliance | Scoped - NFR-7.13 release gate; no new regulatory obligation |

## Security baseline compliance

| Rule | Status | Justification |
| --- | --- | --- |
| SECURITY-01 encryption at rest and in transit | N/A | No new storage or transport is introduced. Existing local files and LLM transport are unchanged. |
| SECURITY-02 network intermediary access logging | N/A | No network intermediary, proxy, or API is added or changed. |
| SECURITY-03 application logging without secrets or PII | Compliant | Existing redaction is preserved. The v1-data warning names paths only and never prints content or secret values. |
| SECURITY-04 web security headers | N/A | No new web endpoint or header behavior is introduced. Existing local UI routes are unchanged. |
| SECURITY-05 input validation and injection prevention | Compliant | Existing validators and path containment are preserved. Backend requests are typed value objects, not free-form command strings. |
| SECURITY-06 least privilege | Compliant | No new IAM, RBAC, or credential surface. The internal registry is code shipped in the distribution; no public plugin is exposed. |
| SECURITY-07 deny-by-default network | Compliant | Existing sandbox and egress behavior is preserved. The refactor adds no listener or outbound path. |
| SECURITY-08 authorization and object ownership | N/A | Single local operator; no new multi-user or object-ownership surface. |
| SECURITY-09 hardening and generic production errors | N/A | No deployment or production service is added. Existing local error surfaces are preserved. |
| SECURITY-10 supply chain and dependency pinning | Compliant | No new runtime dependency. Existing pins and the lock file are unchanged. |
| SECURITY-11 secure design and defense in depth | Compliant | The refactor removes duplicate orchestration and narrows backend authority. Existing defense-in-depth controls remain. |
| SECURITY-12 authentication and session management | N/A | No authentication or session surface is added. |
| SECURITY-13 integrity and safe deserialization | Compliant | Run, checkpoint, and view serialization retain round-trip checks. Existing CI change control is unchanged. |
| SECURITY-14 security alerting and log retention | N/A | Local tool with no production monitoring or security-log retention obligation. |
| SECURITY-15 fail-safe error handling and cleanup | Compliant | Async cancellation, timeout, and backend failures propagate through the existing loud error surfaces. Cleanup remains best effort and observable. |

No blocking security findings.

## Resiliency baseline compliance

The resiliency baseline is enabled with desktop-tool scope. Production
availability, multi-zone, disaster recovery, and operations handover remain out
of scope for this local v2 refactor.

| Rule | Status | Justification |
| --- | --- | --- |
| RESILIENCY-01 critical workload and impact | Compliant | The local operator journey is the workload; impact is limited to the operator's machine and active runs. |
| RESILIENCY-02 availability targets and DR | N/A | No service-level RTO or RPO is offered. |
| RESILIENCY-03 change management | Compliant | Existing pull-request, review, and release process remains. |
| RESILIENCY-04 automated deployment and rollback | Compliant | Existing CI and release process remains; v2 release notes document breaks. |
| RESILIENCY-05 metrics, logs, traces, dashboards | Compliant | Existing console, audit JSONL, event output, and viz remain. No new telemetry is required. |
| RESILIENCY-06 health checks and routing | N/A | No long-running service or load balancer is added. |
| RESILIENCY-07 alarms and capacity monitoring | N/A | No production capacity or alarm surface is added. |
| RESILIENCY-08 multi-zone topology | N/A | Local on-demand tool. |
| RESILIENCY-09 auto-scaling and quotas | N/A | No autoscaling or new capacity pool is added. |
| RESILIENCY-10 timeouts, retries, circuit breaking, degradation | Compliant | Existing bounded retries and timeouts remain; async cancellation and timeout propagate through the backend contract. |
| RESILIENCY-11 backups, retention, restore validation | N/A | No new store is introduced. V1 data is left untouched and is not migrated. |
| RESILIENCY-12 failover and failback runbooks | N/A | No failover target is added. |
| RESILIENCY-13 resiliency testing | Compliant | Full suite, Docker integration, and real Docker plus real LLM end-to-end remain the test path. |
| RESILIENCY-14 production incident process | N/A | Local tool with no production incident obligation. |
| RESILIENCY-15 operations handover | N/A | No hosted operations surface is delivered. |

No blocking resiliency findings.

## Property-based testing compliance

| Rule | Status | Evidence |
| --- | --- | --- |
| PBT-02 round-trip properties | Blocking - required | Run, step-attempt, fanout, view, backend request, and backend result serializers get round-trip properties. |
| PBT-03 invariant properties | Blocking - required | State transitions, ordering, aggregation, registry uniqueness, and idempotent mapping get invariant properties. |
| PBT-07 generator quality | Blocking - required | Generators are explicit and reviewable; invalid states are excluded by construction. |
| PBT-08 shrinking and reproducibility | Blocking - required | Hypothesis shrinking remains enabled; failures must produce reproducible examples. |
| PBT-09 framework selection | Blocking - required | Hypothesis, already in the dev dependencies. |
| PBT-01 property identification | Completed in Functional Design | Properties are recorded in `business-logic-model.md` and `business-rules.md`. |

No blocking PBT findings.

## Requirement traceability

| Requirement | NFR evidence |
| --- | --- |
| FR-7.1, FR-7.2 | NFR-7.1, NFR-7.13, and the v2 data boundary in NFR-7.2 |
| FR-7.3, FR-7.8 | NFR-7.2, NFR-7.8, and NFR-7.9 |
| FR-7.4, FR-7.5 | NFR-7.3, NFR-7.6, and NFR-7.10 |
| FR-7.6 | NFR-7.6 |
| FR-7.7 | NFR-7.6 and NFR-7.11 |
| FR-7.9, FR-7.11 | NFR-7.4 and NFR-7.11 |
| FR-7.10 | NFR-7.9 and NFR-7.11 |
| FR-7.12 | NFR-7.8 |
| FR-7.13 | NFR-7.12 |
| FR-7.14 | NFR-7.8 |
| FR-7.15 | NFR-7.1 and NFR-7.13 |
| FR-7.16 | NFR-7.6 and NFR-7.13 |
| FR-7.17 | NFR-7.6 and NFR-7.7 |
