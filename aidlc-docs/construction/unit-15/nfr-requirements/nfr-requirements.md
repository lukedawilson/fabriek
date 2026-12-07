# Unit-15 NFR Requirements (Kubernetes/AKS external backend plugin)

> **Status: NFR REQUIREMENTS APPROVED (2026-12-07T21:19:41Z). User: "approve and continue".**

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-12-07. Sources:
`aidlc-docs/inception/requirements/unit-15-requirements.md`, the approved
Application Design, the approved Functional Design, the approved Keep it DRY
reuse analysis, and the answers in
`aidlc-docs/construction/plans/unit-15-nfr-requirements-plan.md`.

## Positioning

Unit 15 is a private, client-owned Kubernetes/AKS backend plugin. It is a
separate distribution that depends on `fabriek` only for the public
`fabriek.plugin` contract embedded in the main distribution. The local
operator process owns pipeline traversal, the run store, fanout grouping,
verdicts, and the view model. The plugin owns Kubernetes credentials, the
run-scoped PVC, Jobs, logs, egress resources, cancellation, and cleanup.

This is topology B only: a local operator with local AKS credentials launches
and observes cluster work. There is no long-lived cluster control plane, no
cloud fanout parent, no hosted service, and no multi-tenancy.

## NFR requirements

| ID | Category | Requirement | Verification |
| --- | --- | --- | --- |
| NFR-15.1 | Compatibility | The plugin consumes the embedded `fabriek.plugin` API major version 1 in Fabriek 2.x. All supported Fabriek 2.x minor releases remain usable. The plugin declares its supported Fabriek range and refuses an incompatible host at load time. There is no separate plugin-api distribution. | Version declaration, load-time refusal, and plugin conformance tests. |
| NFR-15.2 | Dependency discipline | Fabriek core gains no Kubernetes import, client dependency, manifest, or backend branch. The plugin owns its Kubernetes client, manifests, and lock file. No new core runtime dependency is added. | Core import guard, plugin wheel inspection, and dependency review. |
| NFR-15.3 | Credential security | Kubernetes credentials come only from explicit `backend_config`. The plugin never reads `os.environ`, a worker environment, or a Fabriek control-plane credential. Credentials never appear in logs, error messages, exported files, labels, or annotations. | Credential tests, sentinel redaction tests, and manifest snapshots. |
| NFR-15.4 | Least privilege | The operator pre-provisions the namespace, service account, RBAC, storage class, and egress prerequisites. The plugin uses namespace-scoped permissions for Jobs, pods, PVCs, NetworkPolicies, logs, and exec or transfer. It never requires cluster-admin, cluster-wide Secret access, or cluster-wide deletion, and never creates cluster-scoped resources or RBAC. | RBAC manifest review, permission probes, and kind negative tests. |
| NFR-15.5 | Pod hardening | Execution pods run non-root, disallow privilege escalation, drop all capabilities, use a read-only root filesystem where the image allows it, and satisfy the restricted Pod Security Standard. No privileged mode or host path is used. | Manifest snapshots, PSA admission in kind, and AKS smoke. |
| NFR-15.6 | Deny-by-default network | Run pods have no unrestricted egress. NetworkPolicy and the trusted proxy enforce exactly the selected operator profile, DNS, and the documented proxy path. Raw CIDRs, wildcards, and private or metadata targets are rejected. | NetworkPolicy tests, profile rejection tests, and kind egress allow and deny checks. |
| NFR-15.7 | Workspace integrity | Only declared writable paths are mirrored back. `.git`, gitignored paths, caches, the state directory, and sync-excludes are never exported. Export and cleanup never delete unrelated local files. A failed export preserves the only remote copy. | Export mirror tests, policy conformance tests, and failure preservation tests. |
| NFR-15.8 | Storage behavior | One ReadWriteOnce PVC is used per run or fanout entry. Sequential Jobs tolerate attach and detach delays. Insufficient workspace size or an incompatible storage class fails loudly. The configured storage class must support the requested size and expansion when growth is required. | Volume tests, kind PVC and expansion checks, and AKS storage evidence. |
| NFR-15.9 | Failure correctness | Job failure, timeout, cancellation, missing credentials, missing logs, failed export, and cleanup failure all produce explicit failures. A failed export is never reported as success. No partial run is reported as successful. | Failure-path tests, conformance cases, and preserved-workspace tests. |
| NFR-15.10 | Bounded operations | Job waits, provision, transfer, log idle, export, cancellation, and orphan cleanup have bounded waits. Operator-overridable defaults are prepare, transfer, and provision 30 minutes; execute uses the request timeout with a 60-minute fallback; log idle 2 minutes; cancel and cleanup 2 minutes; orphan recovery 10 minutes. A stuck remote resource never hangs the local operator indefinitely. | Timeout and cancellation tests plus kind orphan-recovery tests. |
| NFR-15.11 | Observability | The plugin exposes ordered lifecycle and execution events through the public `LogEvent` stream and retains the final log in the local run output. Core emits structured plugin load and session events. Configuration key names and presence may be logged, never values. No metrics endpoint, tracing service, or second UI is added. | Log ordering tests, retained-log checks, redaction tests, and existing view tests. |
| NFR-15.12 | Testability | Fake-client unit tests run in normal CI. Kind integration runs in a separate CI job with no cloud credential. The real AKS smoke with a real LLM step and the two-child private-repo fanout are recorded manual release evidence. The plugin repository adapts the existing `/qa-regression` command for the kind phase. | CI jobs, QaRegression command, release evidence records. |
| NFR-15.13 | Portability | Namespace, context, storage class, egress profile, workspace size, images, and service account are explicit configuration. The plugin does not hardcode AKS-only resource names or storage behavior beyond documented defaults. | Settings tests and kind plus AKS runs. |
| NFR-15.14 | Documentation | Plugin documentation lets an operator install, configure, register, run, cancel, and troubleshoot the backend without reading Fabriek or plugin source. It names the supported Fabriek range and the embedded `fabriek.plugin` contract. | Documentation review and operator acceptance. |
| NFR-15.15 | Local compatibility | Docker remains the default. Adding the Kubernetes plugin does not change existing pipeline files, CLI invocations, local fanout, local viz, run history, or local Docker execution. | Existing full suite plus Docker and QA e2e regression. |
| NFR-15.16 | Property-based tests | Hypothesis covers settings parsing, egress profile parsing and rejection, label and resource identity invariants, archive and export round trips, and workspace size calculations. | Hypothesis suite in plugin CI. |

## Category dispositions

| NFR category | Disposition |
| --- | --- |
| Scalability | Scoped - one run-scoped session per run or fanout entry; no concurrent cluster scheduler target |
| Performance | Applicable - bounded operations, recorded kind and AKS durations, 2x regression investigation |
| Availability | N/A - local operator tool; no service SLA or production availability commitment |
| Security | Core - namespace-scoped RBAC, plugin-owned credentials, hardened pods, deny-by-default network |
| Reliability | Core - bounded waits, cancellation, orphan recovery, export preservation, no false success |
| Maintainability | Applicable - separate distribution, pinned client, plugin-owned tests and docs |
| Usability | Applicable - explicit configuration and operator diagnostics |
| Portability | Applicable - explicit namespace, context, storage class, profile, size, and images |
| Compliance | Scoped - local operator and external cluster; no new regulatory obligation |

## Security baseline compliance

| Rule | Status | Justification |
| --- | --- | --- |
| SECURITY-01 encryption at rest and in transit | Scoped | Kubernetes API traffic uses TLS. PVC encryption at rest is the configured storage class's responsibility. The plugin persists no credentials. |
| SECURITY-02 network intermediary access logging | Compliant | The trusted egress proxy logs connection metadata, never payload contents or credentials. |
| SECURITY-03 application logging without secrets or PII | Compliant | The plugin redacts credentials and environment values. Core logs configuration key names and presence, never values. |
| SECURITY-04 web security headers | N/A | The plugin adds no web endpoint. |
| SECURITY-05 input validation and injection prevention | Compliant | Settings are schema-validated, archive members are validated, and values are not interpolated into Kubernetes object names or labels. |
| SECURITY-06 least privilege | Compliant | Namespace-scoped permissions are operator-provisioned. No cluster-admin, cluster-wide Secret access, or cluster-wide deletion. |
| SECURITY-07 deny-by-default network | Compliant | NetworkPolicy denies by default and allows only DNS and the selected trusted proxy path. |
| SECURITY-08 authorization and object ownership | Scoped | Single local operator. Kubernetes authentication and authorization are plugin-owned and namespace-scoped. |
| SECURITY-09 hardening and generic production errors | Compliant | No default credentials, no hidden fallback, digest-pinned images, and loud failure on missing authentication or configuration. |
| SECURITY-10 supply chain and dependency pinning | Compliant | Pinned Kubernetes client, lock file, private package source, and digest-pinned execution and transfer images. |
| SECURITY-11 secure design and defense in depth | Compliant | RBAC, NetworkPolicy, restricted PSA, credential redaction, archive validation, and bounded cleanup are layered. |
| SECURITY-12 authentication and session management | N/A | No user authentication or session surface is added. The plugin uses the operator's kubeconfig. |
| SECURITY-13 integrity and safe deserialization | Compliant | Archives are validated before extraction, configuration is typed, and the plugin uses no unsafe object deserialization. |
| SECURITY-14 security alerting and log retention | Scoped | Final logs are retained in the local run output. No production alerting service is added. |
| SECURITY-15 fail-safe error handling | Compliant | Job, credential, log, export, and cleanup failures are explicit; cleanup is attempted; no failure is reported as success. |

## Resiliency baseline compliance

| Rule | Status | Justification |
| --- | --- | --- |
| RESILIENCY-01 workload criticality and impact | Scoped | Local operator tool. A cluster or plugin failure fails the affected run; no shared service is taken down. |
| RESILIENCY-02 availability and recovery targets | N/A | No SLA or production availability commitment. |
| RESILIENCY-03 change management | Compliant | Changes flow through the repository PR, CI, and release process; the plugin declares supported Fabriek versions. |
| RESILIENCY-04 automated deployment and rollback | N/A | No deployment target is added. Package rollback uses the pinned plugin version. |
| RESILIENCY-05 observability | Compliant | Ordered LogEvent stream, retained final log, structured core events, and existing console and run-history output. |
| RESILIENCY-06 health checks | N/A | No long-running service or listener is added. |
| RESILIENCY-07 alarms and capacity monitoring | N/A | No production alerting or capacity surface. |
| RESILIENCY-08 multi-zone and regional topology | N/A | The plugin does not choose a regional topology; the operator's cluster does. |
| RESILIENCY-09 auto-scaling and quotas | N/A | No service autoscaling. Kubernetes resource limits and quotas are operator configuration. |
| RESILIENCY-10 timeouts, circuit breaking, graceful degradation | Compliant | Bounded timeouts, cancellation, log idle handling, and orphan recovery prevent indefinite hangs. |
| RESILIENCY-11 backups, retention, restore validation | Scoped | The run PVC is preserved on failed export or abandonment. No backup service or durable plugin store is added. |
| RESILIENCY-12 failover and disaster recovery | N/A | No production failover or DR commitment. |
| RESILIENCY-13 resiliency testing | Compliant | Kind covers cancellation and orphan recovery; AKS smoke and two-child fanout are recorded release evidence. |
| RESILIENCY-14 incident response | N/A | Local operator tool; no production incident process. |
| RESILIENCY-15 corrective actions and post-incident review | N/A | Local operator tool; no production incident process. |

## Property-based testing compliance

| Rule | Status | Evidence |
| --- | --- | --- |
| PBT-02 round-trip | Compliant | Hypothesis round trips cover workspace policy decoding, archive metadata, export plans, and settings values. |
| PBT-03 invariants | Compliant | Properties cover label and resource identity invariants, size calculations, egress rejection, and monotonic log sequence. |
| PBT-07 generator quality | Compliant | Generators produce realistic names, sizes, paths, profiles, labels, and archive members. |
| PBT-08 shrinking and reproducibility | Compliant | Hypothesis default shrinking and example database are retained. |
| PBT-09 framework selection | Compliant | Hypothesis remains the selected framework; no new PBT dependency. |

## Performance evidence

- Prepare, transfer, provision, execute, log idle, cancel, cleanup, and orphan recovery are bounded by the defaults recorded in NFR-15.10 and are operator-overridable.
- Kind and AKS release evidence records the observed durations.
- A regression above 2x the recorded baseline is investigated.
- No CI wall-clock gate is added for cluster work.
- A stuck remote resource fails through a bounded timeout rather than hanging the local operator.

## Verification evidence

- Fake Kubernetes client unit suite.
- Kind integration suite, including PVC, Job, NetworkPolicy, cancellation, orphan recovery, and no-credential failure.
- Real AKS smoke with a real LLM step and a verified export.
- Two-child private-repo fanout with independent sessions and a local landing page.
- Plugin wheel and clean-venv install.
- Contract, conformance, and Hypothesis suites.
- ASCII and em-dash checks.

## Approval

- **Reviewed by**: Fabriek planning agent (NFR and tree review)
- **Approved at**: PENDING USER APPROVAL
