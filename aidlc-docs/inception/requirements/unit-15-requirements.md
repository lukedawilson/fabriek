# Unit-15 Requirements - Kubernetes/AKS External Backend Plugin

> **Status: REQUIREMENTS APPROVED (2026-12-07T15:29:59Z).** User: "3" (Approve & Continue).
> **Amendment 2026-12-07:** export may also run before a host-side built-in that reads the workspace, currently `commit`. Export is idempotent and is not called after every step. `close` must preserve the only workspace copy after a failed, missing, or capability-absent export until an operator explicitly abandons it.

## Intent Analysis Summary

**User request:** "Ok, let's not do any direct copy then. Instead, continue with functional requirements, and we'll use fanout-unit-6 like a spike to inform the design and highlight solved problems"

**Supporting user direction:**
- "A / Orchestration is local for this version, fabriek runs locally and orchastrates the AKS pods, with its locally stored credentials / So it needs to run from a machine that can access the cluster, which is perfectly viable"
- "We want something as close to the Docker approach as is feasible"
- "kind is fine, no need for minikube"

**Request type:** External Kubernetes/AKS backend plugin and a local-operator execution topology.

**Scope estimate:** Large. The unit delivers a separate Python distribution that implements the public `fabriek.plugin` contract, provisions and manages Kubernetes execution resources, materialises and exports workspaces, enforces egress, streams logs, handles cancellation and orphan recovery, and proves itself on kind and real AKS.

**Complexity estimate:** High. The unit combines a remote execution lifecycle, per-run persistent storage, native Kubernetes network policy, credential handling, per-fanout-entry isolation, cleanup, and real-cluster release evidence. It must add a second backend without adding a second orchestrator or a second product.

## Functional Requirements

### Delivery and contract boundary

- **FR-15.1** The Kubernetes/AKS backend shall be a separate Python distribution that depends on `fabriek` for the public `fabriek.plugin` module. It shall not be vendored into the main Fabriek distribution.
- **FR-15.2** The plugin shall import only `fabriek.plugin`. It shall not import `fabriek.engine`, `fabriek.core`, `fabriek.backends`, `fabriek.viz`, or `fabriek.reporting`.
- **FR-15.3** The plugin shall carry its own Kubernetes client dependency and Kubernetes manifests. Fabriek core shall gain no Kubernetes import, client dependency, manifest, or backend-specific command path.
- **FR-15.4** The plugin shall register through explicit `module:Class` refs in the pipeline `extensions:` list and the public `add_backend(provider)` registry method. It shall not use Python entry-point discovery.
- **FR-15.5** The plugin shall declare its supported Fabriek version and public plugin API version. Fabriek shall refuse an incompatible plugin at load time with a diagnostic naming the plugin and the incompatibility.
- **FR-15.6** The plugin shall implement the unit-7 run-scoped asynchronous lifecycle: `prepare`, `provision`, `execute`, `export`, `cancel`, and `close`, with the public request, result, capability, log-event, and error types from `fabriek.plugin`.

### Topology and orchestration ownership

- **FR-15.7** The first release shall use topology B only: Fabriek runs on the operator machine and orchestrates AKS execution using locally stored AKS credentials. The operator machine must have network and credential access to the cluster.
- **FR-15.8** There shall be no long-lived Kubernetes control plane in the first release: no submission API, worker claim loop, durable cluster queue, remote run store, cluster viz, or cluster fanout parent.
- **FR-15.9** Fabriek's shared engine shall remain the only orchestrator. The plugin shall supply execution mechanics and execution facts only. It shall not own pipeline traversal, stage routing, retries, verdicts, run state, checkpoint projection, fanout grouping, or the view model.
- **FR-15.10** The local run store, local fanout parent, and local viz shall remain authoritative for this version.

### Per-step execution

- **FR-15.11** One Kubernetes Job shall execute one prepared step. `execute` shall create the Job, wait for its terminal state, stream its logs, and return a `BackendResult`.
- **FR-15.12** `prepare` shall create the run-scoped workspace and the resources needed for step execution. `close` shall remove run-scoped resources only after a successful export of a changed workspace or explicit operator abandonment. It shall not delete the only workspace copy after a failed, capability-absent, or never-completed export.
- **FR-15.13** Kubernetes Job retries shall be set to zero. The shared Fabriek engine shall own all retries, attempt accounting, verdicts, and routing. A Job failure shall be returned as a backend result, and the engine shall decide whether to retry as a new step attempt.
- **FR-15.14** A failed, timed-out, or cancelled Job shall never be reported as a successful result.

### Workspace materialisation

- **FR-15.15** Each run or fanout entry shall use one per-run PersistentVolumeClaim with ReadWriteOnce access. Step Jobs shall mount the same claim sequentially, so step changes persist without per-step copies or per-step git commits.
- **FR-15.16** `prepare` shall seed the claim from the local prepared workspace through a filtered archive. The archive shall exclude `.git`, gitignored paths, declared caches, the run state directory, and sync-excludes.
- **FR-15.17** When the local tree is clean and the exact commit is reachable on the remote, `prepare` may download that commit archive from GitHub instead of uploading the local tree. This is an optimisation, not the default source of truth for a dirty or local-only workspace.
- **FR-15.18** `backend_config` may supply an explicit `workspace_size`. The plugin shall estimate the filtered workspace size plus build headroom, fail loudly when the requested size is too small, and require a storage class that supports expansion.
- **FR-15.19** Caches and object storage are out of scope for the first release. A very large repository may later use object storage or a cache volume; the first release shall not claim that support.
- **FR-15.20** `export` shall return the full run workspace as one logical archive at run end and before any host-side built-in action that reads the workspace, currently `commit`. It is not called after every step. Export shall be idempotent and may be called more than once. It shall apply the local mirror through the existing shared sync-back declared-rw paths and excludes, shall not delete untracked local files outside that policy, and shall never touch `.git`.
- **FR-15.21** The plugin shall not use GitHub branches or pull requests as the step-to-step workspace transport. Per-step state persists on the PVC. Final commit, push, and pull-request workflow remains the host-side Fabriek workflow.
- **FR-15.22** Export shall run after the pipeline and before `close`, and before a marked host-side action such as `commit`, including failure and cancellation paths when the local operator process survives. A hard local kill leaves cleanup and recovery to the labelled orphan path.

### Credentials and authentication

- **FR-15.23** The plugin shall receive Kubernetes credentials only through explicit `backend_config` in `pipeline.yaml`: a kubeconfig path or kubeconfig content, plus an optional context and namespace. The plugin shall load and validate them with the Kubernetes client.
- **FR-15.24** The plugin shall fail loudly when the kubeconfig is missing, unreadable, invalid, or points at an inaccessible cluster. It shall not fall back to an inherited environment, a worker environment, or a Fabriek control-plane token.
- **FR-15.25** The plugin shall own backend authentication and credential lifetime. Fabriek shall not authenticate to AKS, hold cloud credentials, refresh tokens, or log credential values.
- **FR-15.26** Kubernetes credentials, tokens, and kubeconfig content shall not appear in logs, error messages, command output, or exported workspace files.

### Egress and network boundary

- **FR-15.27** The plugin shall reimplement the operator-profile and trusted-proxy model using native Kubernetes resources: strict operator profiles, one trusted egress proxy per profile, and one per-run NetworkPolicy that denies by default and allows only DNS and the selected proxy path.
- **FR-15.28** The first release shall not introduce a raw CIDR or arbitrary host allowlist controlled by a submitted pipeline. Pipeline input may select only a named operator profile.
- **FR-15.29** The plugin shall use the unit-6 spike as a design reference only. No code is copied from the PoC branch.

### Cancellation, cleanup, and recovery

- **FR-15.30** The plugin shall use one session per run. `cancel` shall delete the active Job or pod.
- **FR-15.31** All Jobs, pods, PVCs, NetworkPolicies, proxies, and transfer resources shall carry run and session identity labels.
- **FR-15.32** `close` shall delete run-scoped resources only after a successful export of a changed workspace or explicit operator abandonment. A failed, capability-absent, or never-completed export shall preserve the workspace. A later attempt shall be able to re-adopt or clean up matching orphaned resources within a bounded timeout, preserving or explicitly abandoning the workspace before deletion.
- **FR-15.33** Cleanup shall never delete resources belonging to another run or another fanout entry. Re-adoption shall not create a second Job for the same work.

### Fanout behavior

- **FR-15.34** The local fanout parent shall launch independent child sessions through the plugin. Each entry shall have its own run, BackendSession, PVC, labelled Jobs, log stream, retry accounting, and cleanup scope.
- **FR-15.35** One backend shall apply to the whole fanout invocation. Mixed-backend fanout remains out of scope.
- **FR-15.36** One child failure shall not stop sibling entries unless the operator cancels the fanout.

### Logs and progress

- **FR-15.37** The plugin shall stream Kubernetes pod logs live, convert them into ordered `LogEvent` values with monotonic sequence numbers, and retain the final log for the run.
- **FR-15.38** A backend that cannot stream logs shall fail loudly rather than produce a run with no log stream.
- **FR-15.39** Logs shall not include Kubernetes credentials, tokens, or other secrets.

### Packaging, documentation, and release evidence

- **FR-15.40** The plugin shall be installable and versioned independently. Its documentation shall cover installation, registration through `extensions:`, `backend_config`, kubeconfig and cluster prerequisites, storage class and workspace size, egress profiles, cleanup, troubleshooting, and the supported Fabriek/plugin API versions.
- **FR-15.41** Release evidence shall include unit tests with a fake Kubernetes client, kind integration tests, a real AKS smoke test with a real LLM step, and a two-child private-repository fanout.
- **FR-15.42** The existing `/qa-regression` command shall be adapted for the local checks. Kind is the required local Kubernetes environment; minikube is not required.

### Scope boundary

- **FR-15.43** The first release shall be topology B only: local operator, local fanout parent, local viz, local run store authoritative, and a single operator role across one or more machines. The run Lease is the cross-machine authority; the local workspace guard is same-machine only.
- **FR-15.44** Cloud fanout, cloud-served viz, a hosted service, multi-tenancy, topology A, and a remote durable queue are out of scope for this unit.
- **FR-15.45** The existing Docker default journey, pipeline format, local fanout, and local viz behavior shall remain unchanged.

## Non-Functional Requirements

- **NFR-15.1 Contract compatibility:** The plugin shall consume the public `fabriek.plugin` contract without importing internals. It shall declare and enforce its supported API major version, and all supported minor releases on that major shall remain usable.
- **NFR-15.2 Dependency discipline:** Fabriek core shall not gain a Kubernetes dependency. The plugin shall own its Kubernetes client, manifests, and packaging. No new core runtime dependency shall be added for this unit.
- **NFR-15.3 Credential security:** Kubernetes credentials shall be supplied only through explicit `backend_config`, scoped to the plugin, and never inherited from the environment or Fabriek control plane. Credentials shall not appear in logs or exported files.
- **NFR-15.4 Least privilege:** The plugin shall use namespace-scoped Kubernetes permissions for Jobs, pods, PVCs, NetworkPolicies, logs, and exec/transfer operations. It shall not require cluster-admin, cluster-wide Secret access, or cluster-wide resource deletion.
- **NFR-15.5 Pod hardening:** Execution pods shall run non-root, disallow privilege escalation, drop capabilities, use a read-only root filesystem where feasible, and satisfy the restricted Pod Security Standard.
- **NFR-15.6 Deny-by-default network:** Run pods shall have no unrestricted egress. NetworkPolicy and the trusted proxy shall enforce the selected operator profile, DNS, and the documented proxy path.
- **NFR-15.7 Workspace integrity:** Only declared writable paths shall be mirrored back. `.git`, ignored paths, caches, the state directory, and sync-excludes shall not be exported. Cleanup and export shall never delete unrelated local files.
- **NFR-15.8 Storage behavior:** The plugin shall use one ReadWriteOnce PVC per run, tolerate attach and detach delays between sequential Jobs, and fail loudly on insufficient workspace size or an incompatible storage class.
- **NFR-15.9 Failure correctness:** Job failure, timeout, cancellation, missing credentials, missing logs, failed export, and cleanup failure shall produce explicit failures. A failed export shall not be reported as successful. No partial run shall be reported as successful.
- **NFR-15.10 Bounded operations:** Job waits, log collection, export, cancellation, and orphan cleanup shall have bounded waits. A stuck remote resource shall not hang the local operator indefinitely.
- **NFR-15.11 Observability:** The plugin shall expose ordered lifecycle and execution events, Job status, and retained logs. The existing local graph and stage views shall continue to receive progress without a second UI.
- **NFR-15.12 Testability:** The plugin shall be testable with a fake Kubernetes client for unit tests and with kind for integration tests. The real AKS smoke and two-child fanout are release evidence, not optional examples.
- **NFR-15.13 Portability:** Storage class, namespace, context, egress profile, and workspace size shall be explicit configuration. The plugin shall not hardcode AKS-only resource names or storage behavior beyond documented defaults.
- **NFR-15.14 Documentation:** The plugin documentation shall let an operator install, configure, register, run, cancel, and troubleshoot the backend without reading Fabriek or plugin source.
- **NFR-15.15 Local compatibility:** Docker remains the default. Adding the Kubernetes plugin shall not change existing pipeline files, CLI invocations, local fanout, or local viz for Docker users.
- **NFR-15.16 Property-based tests:** Hypothesis shall cover pure mappings, profile parsing, label and resource identity invariants, and workspace export round trips where applicable.

## Security Compliance

| Rule | Disposition |
|---|---|
| SECURITY-01 Encryption at rest and in transit | Compliant. Kubernetes API traffic uses TLS. PVC encryption is inherited from the operator-selected storage class; the plugin does not create unencrypted storage. |
| SECURITY-02 Network intermediary logging | Compliant. The egress proxy emits ordered events without logging payload contents or credentials. |
| SECURITY-03 No secrets or PII in logs | Compliant. Kubeconfig, tokens, and credential values are never logged; errors are redacted. |
| SECURITY-04 Web security headers | N/A. The plugin adds no web surface. |
| SECURITY-05 Input validation | Compliant. Backend config, profile names, Kubernetes names, labels, paths, and workspace size are validated. |
| SECURITY-06 Least privilege | Compliant. Namespace-scoped permissions only; no cluster-admin or cluster-wide secret access. |
| SECURITY-07 Deny-by-default network | Compliant. Per-run NetworkPolicy plus the trusted proxy, with no unrestricted egress. |
| SECURITY-08 Authentication and authorization | Compliant. Kubernetes API authorization uses the operator kubeconfig; the plugin does not broaden it. |
| SECURITY-09 Hardening | Compliant. Non-root pods, no privilege escalation, dropped capabilities, restricted Pod Security Standard, pinned images. |
| SECURITY-10 Supply chain | Compliant. The plugin pins its Kubernetes client and images and ships its own lock file. |
| SECURITY-11 Security separation | Compliant. The plugin is trusted in-process code; execution pods are isolated by Kubernetes security controls and egress policy. |
| SECURITY-12 Credential handling | Compliant. Credentials enter only through explicit `backend_config`; no inherited environment or Fabriek control-plane token. |
| SECURITY-13 Integrity | Compliant. Workspace export uses declared paths and excludes; image and template integrity are pinned. |
| SECURITY-14 Alerting and retention | N/A for the local operator tool. Job and run logs are retained with the run; no hosted alerting service is added. |
| SECURITY-15 Fail-safe error handling | Compliant. Job, credential, log, export, and cleanup failures fail loudly and are never reported as success. |

No non-compliant security findings.

## Resiliency Compliance

Unit 15 is a local operator tool with a remote execution plane, not a hosted service. Production HA, multi-zone, disaster recovery, and formal incident response remain out of scope, consistent with the desktop-tool scope.

- **RESILIENCY-01 Workload criticality:** Local operator tool with remote Job execution. Documented.
- **RESILIENCY-02 RTO/RPO and DR:** N/A. No service is deployed; the local run store remains authoritative.
- **RESILIENCY-03 Change management:** Existing PR and release process applies.
- **RESILIENCY-04 CI/CD and rollback:** Plugin versioning, contract conformance, kind tests, and the release rollback path apply.
- **RESILIENCY-05 Observability:** Ordered logs, Job status, and the existing local viz.
- **RESILIENCY-06 Health checks:** N/A for a long-running service. Job terminal state is the execution health signal.
- **RESILIENCY-07 Alarms and capacity:** N/A for the local tool. Cluster quotas are operator-managed.
- **RESILIENCY-08 Multi-zone or multi-region:** N/A in the first release.
- **RESILIENCY-09 Auto-scaling and quotas:** N/A for the plugin. One Job per step, bounded by the shared engine.
- **RESILIENCY-10 Timeouts and graceful degradation:** Bounded waits, cancellation, orphan recovery, and explicit failures.
- **RESILIENCY-11 Backups and restore:** N/A. The PVC is run-scoped and deleted; no new durable store is introduced.
- **RESILIENCY-12 Failover:** No failover. Re-adoption or bounded orphan cleanup on the next attempt.
- **RESILIENCY-13 Resiliency testing:** Fake-client unit tests, kind integration, real AKS smoke, and two-child fanout.
- **RESILIENCY-14 Incident response:** N/A for a local operator tool. Documentation covers cleanup and troubleshooting.
- **RESILIENCY-15 Operations handover:** Plugin documentation covers install, configuration, cleanup, and supported versions.

No non-compliant resiliency findings in the local scope.

## Property-Based Testing Compliance

Hypothesis remains the framework.

- **PBT-02 Round trips:** Workspace archive metadata, resource labels, and profile configuration shall round-trip where a serialized form exists.
- **PBT-03 Invariants:** Run and session labels uniquely identify resources; one Job maps to one step attempt; cleanup selects only matching labels; profile selection cannot widen beyond the operator set.
- **PBT-07 Generator quality:** Generators shall cover names, paths, labels, profile entries, and workspace sizes with realistic constraints.
- **PBT-08 Shrinking and reproducibility:** Hypothesis shrinking and recorded examples shall be enabled for failing properties.
- **PBT-09 Framework:** Hypothesis is the project standard.

## Key Requirements Summary

Unit 15 delivers a separate Kubernetes/AKS backend plugin for the unit-14 public contract. It runs topology B only: the local Fabriek operator uses locally stored AKS credentials, creates one Kubernetes Job per step, and keeps the local run store, fanout parent, and viz authoritative. Each run or fanout entry gets one ReadWriteOnce PVC seeded from a filtered local workspace, with no per-step git commits or GitHub-as-transport. Jobs mount the claim sequentially, stream ordered logs, and return execution results to the shared engine. Fabriek owns retries, verdicts, routing, and fanout grouping; Kubernetes Job retries are zero.

The plugin owns Kubernetes credentials through explicit `backend_config`, enforces egress with native NetworkPolicies and a trusted proxy, labels all resources, cancels and reaps orphans within bounds, and exports the workspace both before a marked host-side action and at the end through the existing sync-back policy. Export is idempotent, and close preserves the only workspace copy until a successful export or explicit abandonment. It is a separate distribution with its own Kubernetes client and manifests, registered through explicit `module:Class` refs. Release evidence is fake-client unit tests, kind integration, a real AKS smoke with a real LLM step, and a two-child private-repository fanout. Docker remains the default, and existing local behavior is unchanged.

## Scope Boundaries and Deferred Work

- No direct code copy from the `fanout-unit-6` proof of concept. It is a design spike only.
- No long-lived Kubernetes control plane, submission API, worker claim loop, cluster queue, remote run store, cluster viz, or cloud fanout.
- No topology A in the first release.
- No mixed local/cloud or mixed-backend fanout.
- No per-step GitHub branches or pull requests as the workspace transport.
- No cache volume or object-storage workspace in the first release.
- No multi-tenancy, hosted service, billing, or production SaaS obligations.
- No change to the Docker backend, pipeline format, local fanout, or local viz.
