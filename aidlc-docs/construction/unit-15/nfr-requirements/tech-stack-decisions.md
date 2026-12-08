# Unit-15 Tech Stack Decisions

> **Status: NFR REQUIREMENTS APPROVED (2026-12-07T21:19:41Z). User: "approve and continue".**

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-12-07. Sources: the
answers in `aidlc-docs/construction/plans/unit-15-nfr-requirements-plan.md`,
the approved unit-15 requirements, the approved Application Design, and the
approved Functional Design.

| ID | Decision | Choice | Rationale |
| --- | --- | --- | --- |
| TS-15.1 | Distribution boundary | A separate private, client-owned `fabriek-kubernetes` Python distribution in its own repository. It depends on `fabriek` for the embedded `fabriek.plugin` module and carries its own Kubernetes client, manifests, and lock file. No Kubernetes code enters Fabriek core. | Q1 A, Q-AD1 A, Q-NFR2. The plugin can be released and owned separately without becoming a public package. |
| TS-15.2 | Runtime baseline | Python 3.12 or newer, a pinned Kubernetes Python client, and no other runtime dependency. The plugin declares the supported Fabriek range and refuses an incompatible host at load time. | Q-NFR5 A with the correction that the plugin API is embedded in Fabriek, not a separate distribution. |
| TS-15.3 | Lifecycle contract | One `KubernetesBackendProvider`; one `KubernetesBackendSession` per run or fanout entry; one ReadWriteOnce PVC per session; one Kubernetes Job per prepared execute; public prepare, provision, execute, export, cancel, close, and logs. | Q-AD2 A, Q-FD2 A, Q-FD4 A. The shared engine keeps orchestration, retries, verdicts, and routing. |
| TS-15.4 | Configuration and credentials | `PluginConfig` from the top-level `backend_config` mapping in `pipeline.yaml`. Kubeconfig path or content plus context and namespace. The plugin validates the schema, owns authentication, and never reads the environment or a Fabriek control-plane credential. | Q-AD3 A, Q-AD8 A, Q-NFR3. No ambient credential path. |
| TS-15.5 | Workspace transport | A filtered local archive streams into the per-run PVC. A full run workspace archive streams back before marked host actions and at run end. The local mirror uses declared writable paths and the shared policy exclusions. | Q-AD4 A, Q-FD3 A, Q-NFR7. One logical import and export API; streaming is internal. |
| TS-15.6 | Storage | One ReadWriteOnce PVC per run or entry, using an operator-supplied storage class and workspace size. Expansion is required when the claim must grow. No implicit default storage class. | Q2 A, Q-AD5 A, Q-NFR8. Storage stays explicit and portable across clusters. |
| TS-15.7 | Egress and pod security | Operator-supplied egress profiles, a trusted proxy, and per-run NetworkPolicies. Restricted Pod Security Standard, non-root, no privilege escalation, dropped capabilities, and no host paths. | Q4 A, Q-AD6 A, Q-NFR6 and NFR-15.5. Native Kubernetes enforcement, not a core proxy. |
| TS-15.8 | RBAC | The operator pre-provisions the namespace, service account, RBAC, storage class, and egress prerequisites. The plugin uses namespace-scoped permissions and never creates cluster-scoped resources or RBAC. | Q-NFR2 A, NFR-15.4. Least privilege and a clear operator boundary. |
| TS-15.9 | Logging | The public `LogEvent` stream with monotonic sequence, live streaming, a retained final log, and plugin-side credential and environment redaction. No metrics endpoint, tracing service, or second UI. | Q-NFR3 A, NFR-15.11. The existing graph and stage views consume the stream. |
| TS-15.10 | Timeouts | Operator-overridable defaults: prepare, transfer, and provision 30 minutes; execute uses the request timeout with a 60-minute fallback; log idle 2 minutes; cancel and cleanup 2 minutes; orphan recovery 10 minutes. | Q-NFR1 A, NFR-15.10. Bounded waits with a documented operator override. |
| TS-15.11 | Test stack | Fake Kubernetes client for unit tests, kind in a separate CI job, and real AKS plus two-child private-repo fanout as recorded manual release evidence. The plugin repository adapts `/qa-regression` for the kind phase. | Q-NFR4 A, NFR-15.12. No cloud credentials in normal CI. |
| TS-15.12 | Documentation and release | Plugin-owned install, registration, `backend_config`, storage, egress, cancellation, cleanup, troubleshooting, and version-support documentation. The plugin is released separately from Fabriek. | Q-NFR5, NFR-15.14. Operators must not need Fabriek or plugin source. |

## Carried-over existing decisions

- Fabriek 2.x is the host; the public plugin API is the embedded
  `fabriek.plugin` module, not a separate public distribution.
- `fabriek.plugin` uses `typing.Protocol` and frozen dataclasses.
- Docker remains the default backend and the current local journey.
- SQLite run state and loop checkpoints remain authoritative.
- The local fanout parent, `Fanout` aggregate, local viz, and `ViewReadModel`
  remain the operator view.
- The pre-host-action export hook from plan 091 and the final export ordering
  are unchanged.
- Hypothesis remains the property-based testing framework.
- No code is copied from the unit-6 AKS proof of concept.

## Deferred

- Cloud fanout, cloud viz, a hosted service, multi-tenancy, and topology A.
- A separate public plugin-api distribution.
- Extracting Docker into `src/fabriek/plugins/docker/`.
- Out-of-process plugin sandboxing.
- Plugin-specific metrics, tracing, alerting, or a second UI.
- Object storage or cross-cluster workspace caching.
