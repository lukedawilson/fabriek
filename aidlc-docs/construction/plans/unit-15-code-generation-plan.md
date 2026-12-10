# Unit 15 Code Generation Plan - Kubernetes/AKS External Backend Plugin

**Status**: APPROVED FOR CODE GENERATION PART 2 (2026-12-10). Step 10A is the next implementation step.

**Stage**: CONSTRUCTION / Code Generation Part 1

**Guardrail**: This plan is the execution record for the temporary in-repo
staging package. The final deliverable remains a separate private,
client-owned `fabriek-kubernetes` distribution. Moving the directory out of
this repository after the loop is a required extraction step, not a code
change to Fabriek core.

## Inputs

- Requirements: `aidlc-docs/inception/requirements/unit-15-requirements.md`
- Application Design: `aidlc-docs/inception/application-design/`
- Functional Design: `aidlc-docs/construction/unit-15/functional-design/`
- Reuse Analysis: `aidlc-docs/construction/unit-15/reuse-analysis.md`
- NFR Requirements: `aidlc-docs/construction/unit-15/nfr-requirements/`
- Infrastructure Design: `aidlc-docs/construction/unit-15/infrastructure-design/`
- Concurrency model: the unit-15 Functional Design (`business-logic-model.md`, `domain-entities.md`, `business-rules.md`) and Step 10A below (amended 2026-12-09; supersedes the lock and scope descriptions in this plan)
- Execution plan: `aidlc-docs/inception/plans/execution-plan.md`

## Scope and temporary location

Build the plugin as a standalone Python package at:

```text
plugins/fabriek-kubernetes/
  pyproject.toml
  README.md
  src/fabriek_kubernetes/
```

The root `pyproject.toml` discovers packaged code only under `src/`, so this
staging directory is not part of the `fabriek` wheel. The plugin package name
is `fabriek_kubernetes`; the extension reference is
`fabriek_kubernetes.extension:KubernetesExtension`.

The Fabriek dev loop runs `pytest tests/`. Plugin tests therefore live under
`tests/test_unit15_*.py`, and `tests/conftest.py` adds
`plugins/fabriek-kubernetes/src` to `sys.path`. The plugin's own installable
metadata stays in `plugins/fabriek-kubernetes/pyproject.toml`. After the loop,
move the package and the `test_unit15_*.py` files into the private repository;
no Fabriek core source file moves.

The plugin imports only `fabriek.plugin`, the standard library, and the
Kubernetes client. It never imports `fabriek.core`, `fabriek.engine`,
`fabriek.backends`, `fabriek.viz`, or `fabriek.reporting`.

## Delivery strategy

Use TDD for every step: write the failing test, run it to confirm red,
implement the minimum production change, run the focused test green, then
refactor. Every step must leave the existing Docker and bundled local backend
journeys working. No new dependency is added to Fabriek core.

## Step 1. Staging package, extension, and import boundary

Create:

- `plugins/fabriek-kubernetes/pyproject.toml` (package metadata, Python
  `>=3.12`, dependency on `fabriek>=2.0.0,<3` and `kubernetes==36.0.3`)
- `plugins/fabriek-kubernetes/README.md`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/__init__.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/extension.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/provider.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/errors.py`

Modify `tests/conftest.py` to insert the staging `src` path after the Fabriek
`src` path.

Tests: `tests/test_unit15_package.py` asserts the package imports without
Fabriek internals, the extension declares `name = "kubernetes"`, registration
calls `registry.add_backend` exactly once, duplicate registration fails, and
an AST import scan rejects any `fabriek` import outside `fabriek.plugin`,
stdlib, the plugin package, and `kubernetes`.

## Step 2. Settings and credentials

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/settings.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/credentials.py`

`SettingsResolver` reads only `PluginConfig`. Required keys:
`kubeconfig` or `kubeconfig_content` (exactly one), `namespace`,
`storage_class`, `image`, and `transfer_image`. Optional keys:
`context`, `workspace_size`, `workspace_mount_path`, `service_account`,
`image_pull_secrets`, resource requests and limits, timeout values,
`lease_duration_seconds`, `lease_renew_seconds`,
`lease_acquire_timeout_seconds`, `reference_ttl_seconds`,
`reference_renew_seconds`, `drain_timeout_seconds`, `egress_profile`,
`egress_profiles`, `proxy_image`, `proxy_port`, `workspace_retention`,
`commit_archive`, and `labels`.

Reject unknown keys, duplicate kubeconfig sources, mutable image tags, invalid
Kubernetes names, invalid sizes, and missing required values with the public
error taxonomy. `ClusterCredentials.__repr__` is redacted.

Tests: `tests/test_unit15_settings.py` and
`tests/test_unit15_credentials.py` cover every required and optional key,
digest pinning, duplicate and unknown keys, `~` expansion for paths only,
missing and unreadable kubeconfig, inline content, context, redaction, and no
environment fallback.

## Step 3. Identity, manifests, and security contexts

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/identity.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/manifests.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/security.py`

`ResourceIdentity` computes deterministic names and labels for run, session,
entry, role, step, and execution, within Kubernetes length and character
limits. The run identity is the checkpoint thread ID from
`BackendOpenRequest.run_id`; no workspace scope hash or `fabriek.io/scope`
label is computed. Renderers cover PVC, Job, transfer pod, per-execution
Secret, NetworkPolicy, proxy Deployment, Service, and ConfigMap. Pods are
non-root, `allowPrivilegeEscalation: false`, drop `ALL`, use
`RuntimeDefault`, and set `automountServiceAccountToken: false` for Job pods.
The per-execution Secret is referenced with `envFrom`, never copied into the
Job manifest.

Tests: `tests/test_unit15_identity.py` and
`tests/test_unit15_manifests.py` assert stable selectors, name limits, the
absence of a scope label or workspace hash, every manifest shape, restricted
security contexts, `backoffLimit: 0`, `restartPolicy: Never`, digest-pinned
images, no Secret values in the Job, and no public Service or Ingress.

## Step 4. Cluster gateway

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/__init__.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py`

`ClusterGateway` is the only module importing `kubernetes`. It exposes typed
operations for namespace facts, PVCs, Jobs, pods, logs, exec streams,
NetworkPolicies, Services, Deployments, ConfigMaps, Secrets, and Leases,
plus list/delete by label, including Lease list for held-lease detection.
Lease and ConfigMap updates use `resourceVersion`
compare-and-swap. It creates no Namespace or cluster-scoped RBAC. A fake client
is injected in tests; the real client is built from `ClusterCredentials`.

Tests: `tests/test_unit15_gateway.py` uses fake clients and asserts no
cluster-scoped create/update/delete call, label-scoped list and delete,
log and exec stream decoding, Lease create/get/list/update/delete with
`resourceVersion`, ConfigMap get/patch with `resourceVersion`, API errors
mapped to the public taxonomy, and redacted credential errors.

## Step 5. Workspace policy, archive, and volume

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/__init__.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/policy.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/archive.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/volume.py`

`WorkspacePolicy` decodes `BackendOpenRequest.metadata["workspace_policy"]`.
It rejects missing policies for non-empty workspaces, supports the empty
conformance workspace only, validates archive paths, and preserves mount modes
and exclusions. `WorkspaceArchive` builds the filtered archive and size
estimate. `RunVolume` creates one ReadWriteOnce PVC, checks expansion, marks
dirty state, and owns the preservation decision.

Tests: `tests/test_unit15_workspace_policy.py`,
`tests/test_unit15_archive.py`, and `tests/test_unit15_volume.py` cover
policy format and exclusions, `.git` safety, absolute and traversal rejection,
size limits, no-declaration steps, RWO creation, expansion, preservation, and
no partial archive application.

## Step 6. Workspace transfer and export mirror

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/transfer.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/export.py`

`WorkspaceTransfer` creates a short-lived labelled transfer pod, seeds the PVC
from the archive over an exec stream, and streams the PVC archive back for
export. `ExportMirror` validates the archive, stages it, and applies only the
policy's writable paths. It never touches `.git`, never deletes unrelated
local files, and leaves no partial local write on failure.

Tests: `tests/test_unit15_transfer.py` and
`tests/test_unit15_export.py` cover streaming, archive validation, export
before a marked host action, repeated exports, failed and interrupted exports,
preservation of the PVC, and no partial local mirror.

## Step 7. Job execution and live logs

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/__init__.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/jobs.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/logs.py`

`StepJobRunner` renders and submits one Job per prepared `execute`, starts the
log pump before the terminal wait, waits with a bounded deadline, and returns
the pod exit facts. `LogStreamer` streams pod logs live, assigns strictly
increasing per-session sequence numbers, emits `LogEvent`, retains the final
log, and fails loudly if the stream breaks before the Job ends. It exposes the
active Job for cancellation.

Tests: `tests/test_unit15_jobs.py` and `tests/test_unit15_logs.py` cover one
Job per execute, no retries, deadline timeout, failed and pending Jobs, log
ordering, broken streams, active Job cancellation, and result mapping.

## Step 8. Egress profiles, proxy, and NetworkPolicy

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/__init__.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/profiles.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/proxy.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/network_policy.py`

`EgressProfileCatalog` parses named operator profiles, rejects raw CIDRs,
wildcards, scheme and path entries, loopback, link-local, metadata, NAT64,
6to4, and Teredo targets, and computes a stable profile digest.
`EgressProxyInstaller` ensures one trusted proxy Deployment, Service, and
ConfigMap per profile; proxy resources are profile-scoped and not deleted by a
run's close. `NetworkPolicyFactory` renders one per-run policy with deny-all,
DNS to kube-dns over UDP and TCP 53, and the selected proxy path only. The
profile supervisor, profile Lease, run references, and reference-based prune
are specified in Step 10A and replace configured-profile prune authority.

Tests: `tests/test_unit15_egress_profiles.py`,
`tests/test_unit15_egress_resources.py`, and PBT rejection cases cover valid
profiles, duplicate profiles, unsafe targets, digest stability, proxy
hardening, per-run policy shape, DNS rules, selected proxy allow, and no raw
internet egress.

## Step 9. Session and provider lifecycle

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/session.py`
- complete `plugins/fabriek-kubernetes/src/fabriek_kubernetes/provider.py`

`KubernetesBackendSession` owns one run-scoped client, namespace, PVC, active
Job, transfer handle, log stream, and cleanup state. It implements
`prepare`, `provision`, `execute`, `export`, `cancel`, and `close` exactly as
the public protocol requires. `KubernetesBackendProvider` declares
`name = "kubernetes"`, API version 1, capabilities
`cancellation=True/workspace_import=True/workspace_export=True/
remote_durable_status=False`, validates settings and credentials at open, and
returns one session. It never owns pipeline traversal or retries.

Tests: `tests/test_unit15_session.py` and `tests/test_unit15_conformance.py`
drive the real session against fakes, exercise every lifecycle method,
one-session-per-run, cancellation, close preservation, failed export, broken
logs, and `run_conformance` against the provider.

## Step 10. Recovery, cleanup, and operator CLI

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/recovery.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cleanup.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cli.py`

`OrphanReaper` reads and writes the plugin-local recovery ledger and acquires
the run Lease, adopts or reaps labelled resources under a bounded timeout, and
never touches another run. `CleanupCoordinator` deletes Jobs, pods, Secrets,
transfer resources, and the run NetworkPolicy, and deletes the PVC only after
a successful export or explicit abandonment; otherwise it preserves the full
set and reports why. `OperatorCli` provides `doctor`, orphan listing,
workspace export, explicit abandonment, and egress proxy pruning. It is not
registered with Fabriek.

Tests: `tests/test_unit15_recovery_cleanup.py` and
`tests/test_unit15_cli.py` cover adoption, reaping, unrelated-run isolation,
cleanup ordering, preservation, cleanup failures, doctor checks, export,
abandonment, and proxy pruning.

## Step 10A. Concurrency and lifecycle refactor (thread-ID model)

Run after Step 10 and before Step 11. This step replaces the current scope
lock, active-profile snapshot, and partial teardown behavior with one
ownership and lifecycle model. The public `fabriek.plugin` contract is
unchanged.

Precondition: sync the branch with `main` at `213cf5f` (PR #52) before
implementation. `git merge-base --is-ancestor 213cf5f HEAD` must succeed.
That change makes `BackendOpenRequest.run_id` the checkpoint thread ID for
fresh and resumed runs. Until the sync lands, `src/fabriek/engine/graph.py`
still passes a random UUID and the run-key tests are not meaningful.

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/__init__.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/keys.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/lease.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/state.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/references.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/supervisor.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/local_guard.py`
- `plugins/fabriek-kubernetes/CONCURRENCY.md`

`concurrency/keys.py` defines `ClusterIdentity`, `RunKey`, `ProfileKey`, and
deterministic Lease, reference, and label names. `ClusterIdentity` is
`sha256(api_server_url, ca_data, cluster_name)[:16]` from the resolved
kubeconfig. `RunKey` is `(cluster_id, namespace, run_id)`, where `run_id` is
the checkpoint thread ID from `BackendOpenRequest.run_id`; it may be a UUID,
the fixed conformance value `"conformance"`, or any existing `--resume`
thread ID. `ProfileKey` is `(cluster_id, namespace, profile_label)`. There is
no workspace scope hash, no `run_scope`, and no `fabriek.io/scope` label.
Normalize every name to 63 characters or fewer, hash long profile labels and
session IDs, and carry the same normalized value in the matching label.
Lease names are `fk-lock-run-<run-norm>` and
`fk-lock-profile-<profile-norm>`; the reference is
`fk-runref-<run-norm>-<session-norm>`, with the session hashed when the
combined length exceeds 63. Reject an empty run ID or one containing path
separators or control characters before creating any Kubernetes resource.
The ledger filename uses a hashed run ID, not the raw value.

`concurrency/lease.py` defines `LeaseGuard` with acquire, renew, release, and
loss. `holderIdentity` is `session_id` plus a random nonce, not the run ID.
Acquire handles 409 conflict and takes over an expired Lease only after
`renewTime + leaseDurationSeconds` plus a bounded five second skew. Renew and
release use `resourceVersion` compare-and-swap, and release happens only while
the holder token still matches. A lost Lease stops all mutation, preserves
the PVC and ledger, and fails the session with a retryable error. Defaults:
30 second duration, 10 second renewal, and a 75 second acquire timeout.

`concurrency/state.py` defines `ProfileState` and `RunReferenceState` with
explicit transitions and invalid-transition errors. Reference states are
preparing, active, draining, and deleted.

`concurrency/references.py` defines `RunReferenceStore` with one ConfigMap
per run and session, labelled for role, run, session, entry, and profile.
Data carries state, `expiresAt`, `profileLabel`, `profileGeneration`,
`clusterId`, `runId`, `sessionId`, and `ownerToken`. The TTL is 120 seconds
and renewal is every 30 seconds. A 404 or 409 on renewal means the reference
was deleted or replaced; the run re-acquires the profile Lease, recreates the
reference, rechecks the stack generation, and re-ensures when the stack was
pruned.

`concurrency/supervisor.py` defines `RunSupervisor`, `ProfileSupervisor`, and
`CommandQueue`. The queue serializes prepare, provision, execute, export,
cancel, and close. Cancel is a priority command that deletes the active Job;
the in-flight execute raises `BackendCancelledError`, while the public
`cancel` method still returns `None`.

`concurrency/local_guard.py` defines `LocalWorkspaceGuard`, a non-blocking
exclusive local file lock keyed by the resolved workspace path, held from
prepare through close. It is a same-machine guard, not the cross-machine run
authority.

Lease and reference ordering:

- The run Lease is held from prepare through close. The profile Lease is held
  only for reference publication, proxy ensure, reference activation, and
  proxy prune.
- `RunSupervisor` starts background renewal tasks for the run Lease and the
  run reference before prepare and stops them after close. Renewal is
  independent of the command queue, so an execute longer than 30 seconds
  keeps both alive.
- The run reference is published while the profile Lease is held, before
  proxy ensure, and marked active before the profile Lease is released.
- Prune takes the profile Lease, lists references and Jobs, and deletes an
  expired reference only with a `resourceVersion` precondition. It preserves
  the profile stack while any live reference, held run Lease, or active Job
  exists. Jobs and the run NetworkPolicy carry the profile label so the
  pruner can find active Jobs. The profile NetworkPolicy is deleted last. A
  run reference expiry never deletes a live run; the stack is deleted only
  when no live reference, no held run Lease, and no active Job remain.
- `profileGeneration` is a hash of the profile settings, proxy image, and
  proxy configuration. Ensure returns it; activation records it; prune
  compares the reference generation with the current stack generation and
  preserves a stack that a new run is preparing. Under the profile Lease, a
  generation change is rejected while any live reference uses the current
  stack generation; the existing stack is never updated in place under an
  active run.
- The run reference stays active for every export, including pre-host-action
  exports and the end-of-run export. It is marked draining on cancel or
  close only, because the public export contract carries no final-export
  signal.

Ledger and recovery:

- The local ledger is keyed by run ID and records `schema_version`,
  `cluster_id`, `settings_hash`, namespace, session, entry, PVC, policy,
  resources, export state, and abandonment. It has no `owner_pid` and it is
  recovery state, not a lock.
- Loading a ledger from another cluster or with a different settings hash is
  refused; cleanup and export refuse to act on a mismatched ledger.
- Recovery acquires the run Lease before adopting or reaping a prior attempt
  and never touches another run.
- Reset is manual and preservation-aware: enumerate each old scope resource
  set, require a successful export or recorded abandonment before deleting
  it, delete resources in cleanup order, and remove the old ledger only
  after its resources are gone. A run with a preserved PVC and no export or
  abandonment blocks reset loudly. There is no automatic migration of old
  scope ledgers.
- Conformance keeps the fixed `"conformance"` run ID; it is serialized per
  namespace and documented as retryable.

Modify:

- `session.py`: one command queue per session; acquire the run Lease and
  local workspace guard in `prepare`; publish the run reference through the
  profile supervisor; drain the reference and release both guards in
  `close`.
- `egress/proxy.py`: use the profile supervisor and profile Lease; replace
  the `active_profiles` snapshot with live references, held run Leases, and
  active Jobs; update the stack in place only when no live reference uses
  the current generation, otherwise reject the generation change with a
  retryable error naming the profile; delete the profile NetworkPolicy last.
- `cleanup.py`: call the structured teardown and supervisor; never delete
  the PVC before a successful export or explicit abandonment.
- `recovery.py`: key the ledger by run ID; record cluster and settings hash;
  take the run Lease before adoption or reaping; remove the local scope lock
  and owner-PID bookkeeping.
- `teardown.py`: return `TeardownResult(complete, remaining)`; an incomplete
  selector set never returns an empty tuple. Selectors use the full run,
  session, role, and entry identity; a label-only selector that omits the run
  is forbidden.
- `workspace/policy.py`: strict versioned decoder; require schema version,
  `format`, and `state_dir` for ordinary workspaces; reject unknown keys;
  accept the explicit, validated empty conformance workspace with no policy
  metadata; no default-to-empty policy for any other workspace.
- `workspace/archive.py`: fail on walk errors, reject non-regular entries,
  preserve backslash names, and compare the local and commit inventories.
- `workspace/export.py`: reject an incomplete or empty policy before
  replacing the local workspace, except for the explicit empty conformance
  workspace; preserve the remote copy on failure.
- `cluster/gateway.py`: add Lease and ConfigMap operations, Lease and
  reference listing, conditional ConfigMap delete for reference pruning, and
  partial-list and timeout controls.
- `manifests.py`: render Lease and run-reference RBAC and names.
- `security.py`: grant leases create/get/list/update/patch/delete and
  ConfigMaps create/get/list/patch/update/delete; no public Service or
  Ingress change.
- `identity.py`: use the checkpoint thread ID for labels; remove the scope
  label and workspace hash; normalize all names and labels.
- `settings.py`: add lease duration, renewal, acquire, reference TTL,
  reference renewal, drain, and command timeouts; remove `run_scope`; reject
  unknown keys.
- `cli.py`: maintenance commands acquire the same run and profile Leases by
  run ID and profile label; add the manual reset command for old scope
  resources. Reset requires a successful export or recorded abandonment for
  each run and retains that run's ledger until its resources are gone.
- `README.md`: document the run key, local workspace guard, Lease protocol,
  run references, recovery, and the absence of a scope lock.
- `tests/support/unit15_fake_gateway.py`: model Leases, run references,
  partial lists, latency, 404/409/500 responses, and delayed deletes.

Remove:

- `run_scope`, `compute_scope`, `workspace_hash`, the `scope` field, and
  every `fabriek.io/scope` label and selector.
- The `active_profiles` snapshot and the per-resource active filter in
  `egress/proxy.py`.
- `RecoveryLedger.acquire_scope`, `RecoveryLedger.release_scope`,
  `owner_pid`, `_pid_alive`, and the local lock helpers `_open_lock`,
  `_flock`, `self._locks`, `_PROCESS_LOCKS`, and `_LOCK_GUARD`.
- The partial-scan `teardown.wait_for_pods_absent` behavior that returns an
  empty tuple when the deadline expires.
- The permissive `WorkspacePolicyDecoder.from_snapshot` defaults.
- Configured-profile prune authority.

Tests:

- `tests/test_unit15_concurrency_keys.py`: run key uses the checkpoint thread
  ID; no scope label or workspace hash; name lengths; profile label hashing;
  cluster identity changes with server and CA.
- `tests/test_unit15_concurrency_lease.py`: acquire, 409 conflict, expiry
  takeover, holder mismatch, `resourceVersion` conflict, lost lease, release
  only by the holder, and failed acquire followed by close.
- `tests/test_unit15_concurrency_state.py`: valid transitions and rejected
  invalid transitions.
- `tests/test_unit15_concurrency_references.py`: publish, activate, drain,
  delete, TTL expiry, renewal, renewal 404 or 409 re-creates, prune keeps a
  live reference, expiry with a held run Lease, expiry with an active Job,
  conditional delete conflict, profile generation mismatch, and name limits.
- `tests/test_unit15_concurrency_supervisor.py`: command order, cancel
  priority, close idempotence, long execute keeps renewals alive, concurrent
  prepare is refused, and lease loss stops mutation.
- `tests/test_unit15_concurrency_local_guard.py`: a second process in the
  same workspace is refused, the guard is released on close, and the guard
  is local only.
- `tests/test_unit15_concurrency_faults.py`: 404, 409, 500, partial list,
  delayed delete, timeout, reference loss, and prune race paths.
- `tests/test_unit15_settings.py`: `run_scope` in `backend_config` is
  rejected with a clear unknown-key error.
- `tests/test_unit15_recovery_cleanup.py`: a ledger from another cluster or
  with a different settings hash is refused for cleanup and export; the
  reset proof refuses deletion without export or abandonment and confirms a
  new run does not adopt an old scope entry.
- `tests/test_unit15_concurrency_kind_e2e.py` and
  `tests/test_unit15_concurrency_aks_e2e.py`: opt-in end-to-end evidence for
  two sessions with the same run ID where one waits, holder kill and
  takeover, prune with an active Job, reference expiry, cleanup, and reset.

Port or delete existing tests that assume the removed model:

- `tests/test_unit15_identity.py:14,58` (`compute_scope`, `fabriek.io/scope`).
- `tests/test_unit15_settings.py:28` (`run_scope`).
- `tests/test_unit15_docs.py:24` (README `run_scope`).
- `tests/test_unit15_adversarial_lock.py:1,19,94`.
- `tests/support/unit15_adversarial.py:59,79` (`acquire_scope`).
- `tests/test_unit15_teardown.py:11,29`.
- `tests/test_unit15_cli.py:138` (`acquire_scope`).
- `tests/test_unit15_recovery_cleanup.py` scope-lock tests.
- `tests/test_unit15_session.py:172` (`owner_pid`).

TLA model:

- Replace `.fsm/unit-15-concurrency-model/fsm/LockLifecycle.tla` and its
  `.cfg` with the no-local-lock Kubernetes model. The model must report PASS
  at 183 states generated, 102 distinct, depth 28 and check `TypeOK`,
  `NoActiveRunWithoutStack`, `NoActiveRunWithoutRef`,
  `ActiveReferenceGenerationCurrent`, `NoDeleteWhileLive`,
  `NoDeleteWhileActive`, `ReferenceBeforeUse`, `RunLeaseConsistent`,
  `RunLeaseHasThreadId`, `ReferenceHasThreadId`, and
  `ProfileLeaseConsistent`. The local workspace guard is tested separately,
  not modeled. Do not commit `.fsm` artifacts.

## Step 11. Packaging, documentation, and extraction readiness

Create or complete:

- `plugins/fabriek-kubernetes/README.md`
- `plugins/fabriek-kubernetes/CONCURRENCY.md`
- `plugins/fabriek-kubernetes/pyproject.toml`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/__init__.py`
- `tests/test_unit15_docs.py`

Document installation from source or a private registry, the exact
`extensions:` ref, every `backend_config` key, kubeconfig and cluster
prerequisites, storage class and workspace size, egress profiles, cleanup and
abandonment, troubleshooting, the trust boundary, and the supported Fabriek
2.x and plugin API major 1 matrix. Document the thread-ID run key, the local
workspace guard, the Lease protocol, the reference TTL, recovery, and reset.
The extraction checklist names the files and tests that move to the private
repository.

Tests: `tests/test_unit15_docs.py` asserts required headings, exact extension
ref, required and optional `backend_config` keys, version support, the
thread-ID run key, the local workspace guard, the Lease and reference
contract, reset, and the extraction checklist.

## Step 12. Verification and release evidence

Run, in order:

1. Focused plugin test files under `tests/test_unit15_*.py`, including the
   concurrency files and the session, recovery, teardown, archive, policy,
   export, manifests, identity, settings, docs, and CLI files touched by
   Step 10A.
2. `tests/test_repo_ascii.py`, the no-em-dash check, `git diff --check`, and
   compileall.
3. Full non-Docker suite. The code generation step must not regress Docker or
   the bundled local backend.
4. Plugin conformance through `run_conformance` and a fake-client lifecycle
   test.
5. Concurrency verification: the focused concurrency suite, the source scan
   for `run_scope`, `compute_scope`, `workspace_hash`,
   `fabriek.io/scope`, `acquire_scope`, `release_scope`, `active_profiles`,
   and `owner_pid`, with `fcntl` and `flock` allowed only in
   `concurrency/local_guard.py`, and TLC on the no-local-lock model in
   `.fsm/unit-15-concurrency-model/fsm/`. The model must report PASS at 183
   states generated, 102 distinct, depth 28 and check `TypeOK`,
   `NoActiveRunWithoutStack`, `NoActiveRunWithoutRef`,
   `ActiveReferenceGenerationCurrent`, `NoDeleteWhileLive`,
   `NoDeleteWhileActive`, `ReferenceBeforeUse`, `RunLeaseConsistent`,
   `RunLeaseHasThreadId`, `ReferenceHasThreadId`, and
   `ProfileLeaseConsistent`. The local workspace guard is tested separately,
   not modeled.
6. Automated kind integration in a separate credential-free CI job: create a
   kind cluster with Calico, install the pinned step, transfer, and proxy
   images, apply the generated manifests, and run the S-15-01 harness. The
   harness must record a successful external baseline before policy, then prove
   default-deny, selected allow, and off-profile denial. This job runs on every
   pull request and requires no cloud credentials.
7. Manual AKS smoke with a real LLM step and a two-child private-repo fanout.
   These remain release evidence, not loop gates, because the dev loop has no
   AKS credentials.
8. Manual multi-process and reset proof: two plain runs from one checkout
   leave one refused by the local guard; two sessions with the same run ID
   leave one waiting on the Lease; killing the holder demonstrates takeover;
   a run with a preserved PVC and no export or abandonment blocks reset; an
   exported or abandoned old run is deleted in order, its ledger is removed
   last, and a new run does not adopt the old entry.

The code generation step is complete only when the focused suite is green,
the full non-Docker suite is green, the plugin has passed conformance, the
concurrency suite and TLC model are green, the kind CI job is green, and the
manual AKS and fanout evidence is recorded with the exact commands and
environment.

## Out of scope

- Kubernetes code in Fabriek core or a Kubernetes dependency in the root
  distribution.
- A second control plane, API server, worker deployment, run store, cluster
  viz, or cluster fanout parent.
- Docker extraction into a plugin.
- Mixed-backend fanout.
- Topology A, cloud fanout, cloud viz, hosted service, or multi-tenancy.
- ACR-specific code, image mirroring, or a marketplace.
- Changing the public `fabriek.plugin` contract or its value types.
- Automatic migration of old scope ledgers; reset is manual and documented.
- Enforcing one worktree per run in the engine; the local workspace guard
  protects the current launcher.
- Changing the fanout worktree policy or the fanout parent.
- Changing the conformance run ID in core.

## Traceability

- Steps 1-2: FR-15.1..FR-15.5, FR-15.30, FR-15.34, FR-15.35, FR-15.43,
  NFR-15.1, NFR-15.9, NFR-15.10.
- Steps 3-4: FR-15.6..FR-15.10, FR-15.18, FR-15.23, FR-15.24, FR-15.29,
  NFR-15.3, NFR-15.5, NFR-15.6.
- Steps 5-6: FR-15.11..FR-15.22, FR-15.32, FR-15.37, NFR-15.2, NFR-15.4,
  NFR-15.7, NFR-15.8.
- Steps 7-8: FR-15.25..FR-15.28, FR-15.31, FR-15.33, FR-15.36, FR-15.38,
  FR-15.39, NFR-15.3, NFR-15.5, NFR-15.6.
- Steps 9-10: FR-15.6, FR-15.7, FR-15.30..FR-15.33, FR-15.36, FR-15.40,
  FR-15.41, NFR-15.2..NFR-15.8.
- Step 10A: FR-15.6, FR-15.7, FR-15.30..FR-15.33, FR-15.36, FR-15.40,
  FR-15.41, NFR-15.2..NFR-15.8.
- Steps 11-12: FR-15.42..FR-15.45, NFR-15.1, NFR-15.9..NFR-15.16.

## Approval

The original plan was approved for the Fabriek dev loop on 2026-12-07 with:
"(1) then, update the plan, then continue code generation". The plan was
amended on 2026-12-09 for the checkpoint-thread-ID run identity and the
Step 10A concurrency refactor, and `planning-docs/096` was removed. The
amended plan, including Step 10A, is approved for Code Generation Part 2 on
2026-12-10. Implementation remains delegated to the Fabriek dev loop; no
source or test code is written by this planning step.
