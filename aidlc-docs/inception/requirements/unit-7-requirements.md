# Unit-7 Requirements (shared core, local backend)

> **Status: REQUIREMENTS COMPLETE - AWAITING USER APPROVAL (2026-12-05).**
> Unit 7 is a behavior-preserving local refactor. It establishes the shared
> orchestration, run/state, fanout, and view seams around the existing local
> Docker backend and makes backend selection internally pluggable. The public
> plugin contract is deferred to
> `aidlc-docs/unit-14-intent-public-plugin-api.md`; the Kubernetes/AKS backend
> is deferred to unit 15 at
> `aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`.

## Intent Analysis Summary

- **User request**: "My intent was for AKS and local docker to be pluggable
  backends, with the rest of the product being shared." Later clarified:
  "This would allow us to extract these backends into new packages eventually
  if we wished", and "Ok, let's continue the intent". The requirements task was
  requested as: "Do it, then continue to aidlc functional requirements".
  The scope answers then narrowed unit 7 to "B foundational slice minus the
  k8s part, so a pure refactor".
- **Request type**: Architecture refactor (brownfield). No new product
  capability. The unit changes internal ownership and dependency direction
  while preserving all current local behavior.
- **Scope estimate**: System-wide within the local execution path. Touches
  orchestration, stage dispatch, run state, fanout, view data access, CLI
  wiring, and tests. It does not touch the unmerged unit-6 PoC branch, add a
  Kubernetes adapter, or change the pipeline format.
- **Complexity estimate**: Medium-high. The affected modules are central and
  heavily tested, but the change is constrained by strict behavioral
  compatibility, no storage migration, and no Kubernetes scope.

The requirements consolidate the intent and salvage matrix in
`aidlc-docs/unit-7-intent-shared-core-pluggable-backends.md` and the fifteen
answers in `unit-7-requirement-verification-questions.md`.

## Functional Requirements

### Scope, compatibility, and data safety (FR-7.1 - FR-7.3)

- **FR-7.1 Local pure refactor only**: Unit 7 shall refactor the existing local
  execution path into a shared core with a local Docker backend. It shall not
  port, merge, rebuild, or support the Kubernetes/AKS backend. The unit-6 PoC
  branch remains unmerged reference code and is not a dependency.
- **FR-7.2 Zero breaking changes on upgrade**: Unit 7 shall be a
  zero-breaking-change release. A user upgrading from the current supported
  release with `fabriek upgrade` shall be able to keep running every supported
  setup without editing `pipeline.yaml`, agent files, profile or recipe files,
  env files, `.engine-version` semantics, or CLI invocations, and without any
  data migration. Supported setups are the host and Docker combinations
  documented in `docs/setup.md`: macOS with Docker Desktop; Windows with WSL2
  and Docker; and Linux with Docker Engine, OrbStack, Colima, or a podman
  docker-compat machine, each with Engine API >= 1.43 and a Linux OSType.
  Existing CLI invocations, exit codes, console output contracts, local fanout,
  graph and stage UI, environment overrides, and current release behavior shall
  remain compatible. Internal backend selection may be additive, but the only
  supported production backend in this unit is the existing Docker path.
  Dropping or changing a supported setup, user configuration surface, or
  default behavior is a release blocker and requires an explicit approved scope
  change.
- **FR-7.3 No storage or data migration**: The existing SQLite run state and
  loop checkpoints remain the authoritative local persistence. The refactor
  shall not introduce a distributed store, change the checkpoint schema,
  rewrite existing run history, or require an operator migration. Existing
  local runs and checkpoints shall remain readable in place. If a genuine
  incompatibility is discovered, the unit stops and asks before discarding any
  data.

### Shared orchestration and backend boundary (FR-7.4 - FR-7.7)

- **FR-7.4 Single orchestration authority**: One shared orchestration component
  shall own run initialization, step traversal, stage selection, routing,
  attempt counting, retry decisions, gate and verdict evaluation, resume
  entry, lifecycle transitions, outcome classification, and fanout grouping.
  A backend shall not own any of these decisions.
- **FR-7.5 Backend execution contract**: One internal backend contract shall
  cover sandbox startup and shutdown, environment provisioning, execution of a
  single prepared request, workspace or artifact export, and cancellation
  semantics. The existing Docker implementation shall satisfy this contract.
  A thin synchronous adapter inside the Docker backend is acceptable where the
  shared lifecycle is asynchronous, provided the Docker implementation itself
  is not rewritten.
- **FR-7.6 Dependency direction**: The shared orchestration, run model, fanout
  model, and view model shall not import Docker, Kubernetes, or other backend
  implementations. Backends may import shared contracts and value types, but
  shall not import orchestration traversal, routing, retry, verdict, fanout, or
  view logic. Unit 7 remains one `fabriek` distribution, but the module
  boundary shall be enforceable so packages can be separated later.
- **FR-7.7 One step execution path**: Command, action, agent, brief, and any
  other supported local step kind shall use the same shared stage dispatch and
  the same backend execution contract. The backend receives a prepared
  execution request and returns a result; it does not choose stages, parse
  verdicts, decide retries, or alter run outcomes.

### Run state, fanout, and view models (FR-7.8 - FR-7.11)

- **FR-7.8 Shared run model without storage change**: The shared core shall
  expose one internal run model for identity, subject, status, attempts,
  failure class, step verdicts, artifacts, verified facts, retry state,
  timestamps, and terminal outcome. The model shall serialize to and from the
  existing local checkpoint and run-history shapes without loss. No new
  database or schema migration is permitted.
- **FR-7.9 Shared fanout model and local launcher**: Fanout shall use one
  shared model for repos, entries, planned and started states, progress,
  outcomes, aggregation, and display rows. The current local parent/child
  process model and protocol remain the launcher implementation. Unit 7 shall
  support exactly one backend for the whole fanout, selected at launch. The
  manifest format and current fanout behavior shall not change, and mixed
  backend fanout is out of scope.
- **FR-7.10 Shared view model with current UI**: The current local fanout page,
  graph page, stage detail, run history, status, verdicts, artifacts, charts,
  and filters shall remain visually and behaviorally compatible. Their data
  shall be supplied through one internal view model rather than through
  backend-specific or orchestration-specific reads. No UI redesign is in scope.
- **FR-7.11 In-memory fanout behavior preserved**: Existing local fanout
  progress remains in memory for the life of the parent process. Unit 7 shall
  not add a fanout state database or claim resumable fanout persistence. When a
  later backend or cloud unit requires persisted fanout state, that is a new
  requirement against the shared model.

### Operator, boundary, and verification requirements (FR-7.12 - FR-7.16)

- **FR-7.12 Local operator and credentials**: Unit 7 remains a single-operator
  localhost tool. It shall use the existing Docker runtime, LLM configuration,
  env-file handling, and secret resolution. It shall not add authentication,
  remote access, multi-user tenancy, or Kubernetes/AKS credential handling.
- **FR-7.13 Deferred external backend seam**: The backend contract and internal
  registry shall be shaped so a future public plugin API and an external
  Kubernetes plugin can be added without changing shared orchestration or
  product models. Unit 7 itself shall not promise external package discovery, a
  published versioned plugin contract, a cluster command path, or a Kubernetes
  runtime topology. Unit 14 owns the public plugin API, and unit 15 owns the
  external Kubernetes/AKS plugin. A future Kubernetes plugin may choose
  ephemeral jobs first and later move to a deployed control plane.
- **FR-7.14 Existing safety boundaries preserved**: The Docker sandbox,
  egress policy and proxy, environment allowlists, git guards, file and path
  containment, secret redaction, and fail-loud error handling shall remain in
  force. The refactor shall not weaken a boundary or introduce a new external
  network service.
- **FR-7.15 End-to-end regression**: The existing local real Docker plus real
  LLM end-to-end test, following the `qa-e2e.sh` pattern, shall continue to
  pass. No AKS smoke test is required for this unit.
- **FR-7.16 Versioned, reversible delivery**: Changes shall be delivered in
  reviewable refactor slices that keep the suite green. The existing CI and
  release process remains the rollback mechanism. No database, artifact, or
  checkpoint format change may make a rollback unsafe.
- **FR-7.17 Internal backend pluggability and host seam proof**: Backend
  selection shall be a first-class internal extension point through a named
  registry and factory, not a hardcoded Docker branch. Unit 7 shall register
  the existing Docker backend and a test-only host-process backend that runs
  prepared requests on the developer's laptop without Docker. Adding another
  Fabriek-shipped backend shall require implementing the internal contract and
  registering it, with no edits to shared orchestration, run-state, fanout, or
  view code. The registry is production code, not test-only scaffolding; the
  host adapter is the test-only proof. The host adapter shall prove the seam
  through the real shared orchestration and factory selection, not by
  monkeypatching the Docker startup function. It is not a supported production
  backend and shall not weaken isolation or become selectable by users. The
  registry shall reject duplicate and unknown names loudly. Complexity impact:
  the registry, selection mechanics, and a second registered implementation are
  Low to Medium, because the document-loader registry provides a direct
  precedent; the test-only host adapter and lifecycle parity are Medium; the
  incremental complexity to unit 7 is therefore Low to Medium. A public plugin
  API is High, out of scope for unit 7, and deferred to unit 14. Here, public
  plugin API means
  a supported contract for an external package to supply a backend: third-party
  discovery and installation, a versioned interface with compatibility
  promises, public documentation and deprecation policy, and a security and
  trust model for code that receives workspaces, credentials, and execution
  authority. Unit 7 has only an internal registry over code shipped in the
  fabriek distribution.

## Non-Functional Requirements

- **NFR-7.1 Compatibility gate**: The full existing test suite, including
  Docker-marked integration tests and the real local end-to-end test, shall
  pass without test weakening. Any test changed to fit the refactor must prove
  the same externally observable behavior.
- **NFR-7.2 State durability**: Checkpoint writes, resume, cancellation, and
  process interruption shall preserve the existing crash-resumable guarantees.
  A refactor defect shall not silently lose, duplicate, or corrupt run state,
  artifacts, verdicts, or attempt history.
- **NFR-7.3 Correctness under failure**: Existing bounded retries, timeouts,
  failure classification, cancellation behavior, and loud error handling shall
  remain. No new silent fallback may be introduced.
- **NFR-7.4 Concurrency**: No quantified concurrency ceiling is required.
  Current local concurrency behavior is preserved and correctness takes
  priority over throughput.
- **NFR-7.5 Performance**: The refactor shall not add a daemon, broker,
  network hop, or distributed store to the local path. It shall not materially
  slow the existing local pipeline or fanout journey.
- **NFR-7.6 Maintainability and internal pluggability**: Shared modules shall
  have one-directional dependencies, small explicit contracts, and no backend
  conditionals inside orchestration. The boundary shall be guarded by tests that
  fail on forbidden imports or on backend-owned orchestration decisions. The
  internal backend registry shall reject duplicate and unknown backend names
  loudly, resolve registrations deterministically, and prove that an additional
  built-in or test backend can be added and selected without editing shared
  orchestration, run-state, fanout, or view modules.
- **NFR-7.7 Testability and seam proof**: Orchestration, run-state transitions,
  fanout aggregation, and view-model projections shall be testable in process
  without Docker. A test-only host-process backend shall run a minimal real
  pipeline through the shared orchestration and backend factory, proving the
  seam without replacing `startup_sandbox` with a monkeypatch. A registry test
  shall also add a second non-production backend through the documented internal
  registration path and select it by name without changing orchestration code.
  Real Docker integration tests remain the proof of the production backend,
  consistent with the repo's mock policy.
- **NFR-7.8 Security**: No new listener, remote endpoint, credential store, or
  trust boundary is introduced. Existing secret redaction, input validation,
  sandbox permissions, and egress controls remain effective and tested.
- **NFR-7.9 Observability compatibility**: Existing console logs, audit JSONL,
  run history fields, viz endpoints, and fanout progress output remain
  compatible. The refactor may move the producer but not change the meaning.
- **NFR-7.10 Portability and dependencies**: Python >=3.12 remains the runtime.
  No new runtime dependency is required for the local refactor. Existing
  pinned dependencies remain unchanged unless a separate, approved requirement
  justifies a change.
- **NFR-7.11 Property-based testing**: Hypothesis remains the property-based
  testing framework. The shared run, fanout, and view models shall have
  round-trip properties for their serialized forms and invariant properties for
  aggregation, status transitions, and fanout ordering. Failing properties must
  shrink to reproducible examples.
- **NFR-7.12 Documentation**: Internal architecture documentation and AIDLC
  artifacts shall name the shared-core and backend boundary, the dependency
  direction, and the deferred Kubernetes work. Public docs shall not promise a
  plugin API or a Kubernetes backend that this unit does not deliver.
- **NFR-7.13 Upgrade compatibility gate**: Release verification shall install
  the latest released fabriek, run a representative supported pipeline and
  fanout/viz journey, upgrade in place with `fabriek upgrade`, and rerun the
  same journey without editing user files or migrating data. The gate shall
  cover every supported setup that the test environment can exercise, and any
  setup that cannot run in CI shall have recorded manual release evidence. Any
  required file edit, configuration change, or behavior break is a release
  blocker.

## Key Requirements Summary

Unit 7 is a local, behavior-preserving refactor that turns the current local
engine and fanout path into a shared core with one internal backend contract,
an internally pluggable backend registry, and a Docker implementation. It also
ships a test-only host-process backend that runs a minimal pipeline on the
developer's laptop to prove factory selection and the backend seam without
Docker. It preserves the pipeline format, CLI, local fanout and viz experience,
existing run history, SQLite checkpoints, current concurrency behavior, and all
existing safety boundaries. It is a zero-breaking-change release: every setup
documented in `docs/setup.md` upgrades with `fabriek upgrade` and keeps its
existing pipeline, profile or recipe, agent, env, and CLI configuration
without data migration. It adds no Kubernetes adapter, AKS verification,
distributed storage, fanout persistence, authentication, remote access, or
public plugin API. Unit 14 publishes the public plugin contract, and unit 15
ships the Kubernetes/AKS backend as its first external plugin. The output is a
stronger module boundary and a five-model core: orchestration, run state,
fanout, view, and backend execution, with the existing real Docker plus real LLM
end-to-end test as the primary regression proof.

## Security Compliance

The Security Baseline is enabled. Unit 7 is a local refactor with no new
network interface, credential path, data store, authentication surface, or
deployment target. Existing controls are preserved by FR-7.14 and NFR-7.8.

| Rule | Status | Justification |
| --- | --- | --- |
| SECURITY-01 encryption at rest and in transit | N/A | No new storage or transport is introduced. Existing local files and LLM transport are unchanged. Production encryption obligations belong to the cloud unit. |
| SECURITY-02 network intermediary access logging | N/A | No network intermediary, proxy, or API is added or changed. |
| SECURITY-03 application logging without secrets or PII | Compliant | Existing redaction is preserved and remains covered by tests. No log sink or format change is permitted. |
| SECURITY-04 web security headers | N/A | The local viz server and its response headers are unchanged. |
| SECURITY-05 input validation and injection prevention | Compliant | Existing pipeline, CLI, manifest, path, and request validation is preserved. Refactored boundaries retain the same validators. |
| SECURITY-06 least privilege and no wildcard permissions | Compliant | No IAM, RBAC, role, or permission model exists in the local path, and none is added. Existing Docker capabilities and sandbox permissions are unchanged. |
| SECURITY-07 deny-by-default network | Compliant | Existing sandbox egress policy and local proxy behavior are unchanged. No new network path is added. |
| SECURITY-08 deny-by-default authorization and object ownership | N/A | Unit 7 has no multi-user service, no remote endpoint, and no new object authorization surface. It remains a single-operator localhost tool. |
| SECURITY-09 production hardening | N/A | No new deployed service, container image, default credential, or public storage is introduced. |
| SECURITY-10 supply chain and dependency resolution | Compliant | No new runtime dependency is planned. Existing pins and lock files remain in force. Any dependency change needs separate approval. |
| SECURITY-11 security separation, rate limiting, and misuse cases | N/A | No new externally reachable surface is created. Existing sandbox and egress separation is preserved. |
| SECURITY-12 authentication, sessions, and credential handling | N/A | No authentication or session system is added. Existing local credential handling and secret providers are unchanged. |
| SECURITY-13 integrity, safe deserialization, and change control | Compliant | Existing checkpoint and artifact integrity behavior is preserved. Shared serializers require round-trip tests before adoption. Changes follow the existing CI and review process. |
| SECURITY-14 security alerting and log retention | N/A | No production monitoring or security-log retention obligation is created by this local unit. Local logs and audit output remain compatible. |
| SECURITY-15 fail-safe error handling | Compliant | Existing loud failures, cleanup behavior, bounded retries, and redacted errors are preserved. No new silent fallback is allowed. |

No security rule is marked non-compliant. No blocking security exception is
requested.

## Resiliency Compliance

The Resiliency Baseline is enabled with the desktop-tool scope. The user chose
option A for the production-oriented rules in Question 13. Unit 7 is not a
deployed service and does not own cloud availability, backup, or incident
response.

| Rule | Status | Justification |
| --- | --- | --- |
| RESILIENCY-01 workload criticality and impact | Compliant | The affected workload is the local developer loop. Impact is local and reversible through the existing release and checkout process. |
| RESILIENCY-02 RTO, RPO, and disaster recovery strategy | N/A | No production service, SLA, or durable shared service is introduced. The cloud unit owns these targets. |
| RESILIENCY-03 change management | Compliant | Changes use the existing branch, pull request, review, CI, and release process. No new production change procedure is created. |
| RESILIENCY-04 CI/CD, rollback, and deployment style | Compliant | Existing CI remains the gate and the existing release process is the version-pinned rollback path. There is no new deployment target. |
| RESILIENCY-05 metrics, logs, traces, and dashboards | Compliant | Existing console logs, audit JSONL, and viz observability remain compatible. No new telemetry backend is required. |
| RESILIENCY-06 shallow and deep health checks | N/A | No new long-running service or load balancer is introduced. |
| RESILIENCY-07 resiliency alarms and capacity monitoring | N/A | No production capacity, alarm, or on-call surface is added. |
| RESILIENCY-08 multi-zone and multi-region topology | N/A | Unit 7 has no deployed topology. |
| RESILIENCY-09 auto-scaling and quotas | N/A | No server fleet or autoscaling exists in the local path. |
| RESILIENCY-10 timeouts, retries, circuit breaking, and degradation | Compliant | Existing timeouts, bounded retries, cancellation, and failure handling are preserved by FR-7.14 and NFR-7.3. |
| RESILIENCY-11 backup and restore validation | N/A | No new durable store or schema is introduced. Existing local files and checkpoints are kept in place and remain readable. |
| RESILIENCY-12 failover and failback runbooks | N/A | No failover topology exists. Local restart and resume remain covered by existing behavior. |
| RESILIENCY-13 resiliency and disaster recovery testing | Compliant | The existing full suite, Docker integration suite, and real local end-to-end test remain the resiliency proof for this unit. No chaos or DR test applies locally. |
| RESILIENCY-14 incident response and corrective actions | N/A | No production incident response process is created. Existing issue and release handling remains. |
| RESILIENCY-15 operational readiness sign-off | N/A | No production operations handover is part of this unit. |

No resiliency rule is marked non-compliant. Production availability, DR,
backup, multi-zone, formal change management, and incident-response obligations
are explicitly deferred to the external Kubernetes/AKS plugin unit, per the
recorded user decision and the follow-up intent at
`aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`.

## Property-Based Testing Compliance

- **PBT-09 framework selection**: Compliant. Hypothesis is already the
  repository framework and remains the selected framework for unit 7.
- **PBT-02 round-trip properties**: Required for shared run, fanout, and view
  model serialization. Every supported serialized form must round-trip without
  data loss.
- **PBT-03 invariant properties**: Required for terminal status transitions,
  attempt monotonicity, fanout row ordering and aggregation, and artifact or
  verdict preservation across model projection.
- **PBT-07 generator quality**: Generators must produce valid domain values
  and realistic edge cases, not arbitrary dictionaries that bypass validation.
- **PBT-08 shrinking and reproducibility**: Every failing property must shrink
  to a minimal reproducible example, with the seed and example recorded.

PBT-01 property identification is deferred to Functional Design, where the
shared model properties and serializers are specified.

## Scope Boundaries and Deferred Work

Out of scope for unit 7:

- Any Kubernetes or AKS adapter, runtime topology, deployment, credential path,
  or smoke test.
- Porting, merging, or deploying the unit-6 PoC branch.
- Mixed-backend fanout or per-entry backend selection.
- Distributed run storage, a new central store, or a checkpoint schema change.
- Persisted or resumable fanout parent state.
- Authentication, remote access, multi-user tenancy, or a public plugin API.
- Redesigning the local fanout page, graph UI, stage view, history, or charts.
- Changing `pipeline.yaml` or non-additive CLI behavior.
- A package split into separately published distributions.

Deferred to unit 14
(`aidlc-docs/unit-14-intent-public-plugin-api.md`):

- A supported public backend plugin contract with external package discovery.
- Plugin API versioning, compatibility, deprecation, documentation, and
  conformance requirements.
- The trust and credential model for external backend code.

Deferred to unit 15
(`aidlc-docs/unit-15-intent-kubernetes-aks-backend.md`):

- A Kubernetes/AKS backend plugin built against the public contract, initially
  using ephemeral jobs and later optionally a deployed execution plane.
- Backend selection and mixed local/cloud fanout.
- Persisted fanout state and cloud-served view.
- Production security, resiliency, backup, and tenancy requirements for the
  hosted or self-hosted service.
