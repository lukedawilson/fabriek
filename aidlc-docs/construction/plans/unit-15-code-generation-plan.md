# Unit 15 Code Generation Plan - Kubernetes/AKS External Backend Plugin

**Status**: PLAN APPROVED FOR THE FABRIEK DEV LOOP (2026-12-07T21:47:11Z). User: "(1) then, update the plan, then continue code generation".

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
`egress_profile`, `egress_profiles`, `proxy_image`, `proxy_port`,
`workspace_retention`, `commit_archive`, `run_scope`, and `labels`.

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

`ResourceIdentity` computes deterministic names and labels for scope, run,
session, entry, role, step, and execution, within Kubernetes length and
character limits. Renderers cover PVC, Job, transfer pod, per-execution
Secret, NetworkPolicy, proxy Deployment, Service, and ConfigMap. Pods are
non-root, `allowPrivilegeEscalation: false`, drop `ALL`, use
`RuntimeDefault`, and set `automountServiceAccountToken: false` for Job pods.
The per-execution Secret is referenced with `envFrom`, never copied into the
Job manifest.

Tests: `tests/test_unit15_identity.py` and
`tests/test_unit15_manifests.py` assert stable selectors, name limits, every
manifest shape, restricted security contexts, `backoffLimit: 0`,
`restartPolicy: Never`, digest-pinned images, no Secret values in the Job,
and no public Service or Ingress.

## Step 4. Cluster gateway

Create:

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/__init__.py`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py`

`ClusterGateway` is the only module importing `kubernetes`. It exposes typed
operations for namespace facts, PVCs, Jobs, pods, logs, exec streams,
NetworkPolicies, Services, Deployments, ConfigMaps, Secrets, and list/delete
by label. It creates no Namespace or cluster-scoped RBAC. A fake client is
injected in tests; the real client is built from `ClusterCredentials`.

Tests: `tests/test_unit15_gateway.py` uses fake clients and asserts no
cluster-scoped create/update/delete call, label-scoped list and delete,
log and exec stream decoding, API errors mapped to the public taxonomy, and
redacted credential errors.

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
DNS to kube-dns over UDP and TCP 53, and the selected proxy path only.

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

`OrphanReaper` reads and writes the plugin-local recovery ledger and scope
lock, adopts or reaps labelled resources under a bounded timeout, and never
touches another run. `CleanupCoordinator` deletes Jobs, pods, Secrets,
transfer resources, and the run NetworkPolicy, and deletes the PVC only after
a successful export or explicit abandonment; otherwise it preserves the full
set and reports why. `OperatorCli` provides `doctor`, orphan listing,
workspace export, explicit abandonment, and egress proxy pruning. It is not
registered with Fabriek.

Tests: `tests/test_unit15_recovery_cleanup.py` and
`tests/test_unit15_cli.py` cover adoption, reaping, unrelated-run isolation,
cleanup ordering, preservation, cleanup failures, doctor checks, export,
abandonment, and proxy pruning.

## Step 11. Packaging, documentation, and extraction readiness

Create or complete:

- `plugins/fabriek-kubernetes/README.md`
- `plugins/fabriek-kubernetes/pyproject.toml`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/__init__.py`
- `tests/test_unit15_docs.py`

Document installation from source or a private registry, the exact
`extensions:` ref, every `backend_config` key, kubeconfig and cluster
prerequisites, storage class and workspace size, egress profiles, cleanup and
abandonment, troubleshooting, the trust boundary, and the supported Fabriek
2.x and plugin API major 1 matrix. The extraction checklist names the files
and tests that move to the private repository.

Tests: `tests/test_unit15_docs.py` asserts required headings, exact extension
ref, required and optional `backend_config` keys, version support, and the
extraction checklist.

## Step 12. Verification and release evidence

Run, in order:

1. Focused plugin test files under `tests/test_unit15_*.py`.
2. `tests/test_repo_ascii.py`, the no-em-dash check, `git diff --check`, and
   compileall.
3. Full non-Docker suite. The code generation step must not regress Docker or
   the bundled local backend.
4. Plugin conformance through `run_conformance` and a fake-client lifecycle
   test.
5. Automated kind integration in a separate credential-free CI job: create a
   kind cluster with Calico, install the pinned step, transfer, and proxy
   images, apply the generated manifests, and run the S-15-01 harness. The
   harness must record a successful external baseline before policy, then prove
   default-deny, selected allow, and off-profile denial. This job runs on every
   pull request and requires no cloud credentials.
6. Manual AKS smoke with a real LLM step and a two-child private-repo fanout.
   These remain release evidence, not loop gates, because the dev loop has no
   AKS credentials.

The code generation step is complete only when the focused suite is green,
the full non-Docker suite is green, the plugin has passed conformance, the
kind CI job is green, and the manual AKS and fanout evidence is recorded with
the exact commands and environment.

## Out of scope

- Kubernetes code in Fabriek core or a Kubernetes dependency in the root
  distribution.
- A second control plane, API server, worker deployment, run store, cluster
  viz, or cluster fanout parent.
- Docker extraction into a plugin.
- Mixed-backend fanout.
- Topology A, cloud fanout, cloud viz, hosted service, or multi-tenancy.
- ACR-specific code, image mirroring, or a marketplace.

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
- Steps 11-12: FR-15.42..FR-15.45, NFR-15.1, NFR-15.9..NFR-15.16.

## Approval

The user authorized the temporary in-repo staging option and continuation to
Code Generation with: "(1) then, update the plan, then continue code
generation". This plan is approved for the Fabriek dev loop. Implementation is
delegated to that loop; no source or test code is written by this planning
step.
