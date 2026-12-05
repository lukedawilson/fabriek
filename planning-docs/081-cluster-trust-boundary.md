# Cluster trust boundary and execution fidelity - Plan

> **Status: COMPLETED**

**Goal:** Close all thirty findings in Copilot review `6176805272` by making
submitted run data untrusted at every worker boundary, replacing runtime
namespace/RBAC provisioning with a restricted shared sandbox, and making cluster
execution preserve the same source, state, verdict, credential, and viewer
identity semantics as local execution.

**Size:** Large. This changes the sandbox authorization and retention model,
tenant-secret resolution, submission validation, step-runner state, git
credential lifetime, deployment inputs, and viz authentication. The changes
share one trust boundary and must land together with a cutover, but they are
split into reviewable TDD slices below.

**Tech stack:** Python 3.12 (`src/fabriek/cluster/`,
`src/fabriek/engine/`), Kubernetes manifests and the pinned
`kubernetes==36.0.3` client, SQLite run state, PyYAML deployment substitution,
stdlib-served viz plus one shadow-DOM asset, setuptools package data, pytest,
kind, and a target-cluster storage/RBAC probe.

## Evidence

Review `6176805272` was submitted against PR #3 head `9fc18b8`. All thirty
comments were checked against that tree; none was discarded as a false
positive. The findings form these groups rather than thirty independent patch
requests.

### 1. Submitted configuration is resolved with control-plane privilege

- `workers._secret_provider_from_run` constructs an unrestricted
  `KubernetesSecretProvider` (`workers.py:1120-1123`), while
  `resolve_step_secrets` also accepts `env` and `file` providers
  (`secret_provider.py:130-157`). Submission overrides and token refs are
  persisted unchanged (`api.py:73-92`, `run_store.py:397-420`). Findings
  `4790137909`, `4790138223`, `4790138270`, and `4790138343` therefore allow a
  submitter to name control-plane Secrets, worker environment values, or
  worker files and have the worker resolve them.
- The same unrestricted provider is registered globally for LLM secret
  resolution (`workers.py:1281-1286`). `engine.llm.resolve_api_key` reads
  `api_key_env` directly from `os.environ` (`llm.py:156-171`), so an
  `api_key_env: FABRIEK_API_TOKEN` pipeline bypasses step-secret resolution.
  This is a sibling path found by the required sweep, not a separate Copilot
  finding.
- The worker ClusterRole grants Namespace writes, ServiceAccount/RBAC writes,
  and pod/PVC/exec/job/NetworkPolicy writes cluster-wide
  (`manifests/10-rbac.yaml:22-65`). A separate Role grants every Secret in
  `fabriek-system` (`:67-91`). Finding `4790137823` is therefore mandatory to
  fix, not an accepted first-slice tradeoff.
- Both API and worker import `fabriek-tenant-secrets` with `envFrom`; the API
  never reads those values. Finding `4790138074` is unnecessary privilege on
  the HTTP parser, and finding `4790139045` shows that credential wiring must
  be designed from actual consumers rather than copied between workloads.

### 2. Worker-owned namespace provisioning also breaks cleanup

- `K8sBackend.ensure_namespace` and `ensure_rbac` create a namespace and its
  RBAC at run time (`k8s_backend.py:778-836`). The worker uses its own broad
  identity for these calls; the per-run sandbox Role does not constrain the
  worker.
- `delete_namespace` returns without acting for `manage_namespace=False` and
  swallows every exception otherwise (`k8s_backend.py:1172-1183`). Retention
  then deletes the store row, so finding `4790138155` leaves resources without
  a record that can retry them. `cleanup_run_resources` also uses
  `shutil.rmtree(..., ignore_errors=True)` (`workers.py:1240-1263`), the same
  false-success class on the shared volume.
- All run resource builders already carry `fabriek.io/run-id`, and the
  NetworkPolicy selects that label (`k8s_backend.py:42-43`, `:512+`). Only the
  PVC name is fixed as `workspace` (`workers.py:1093-1111`), so per-run naming
  plus label-scoped cleanup can replace namespace lifecycle ownership.

### 3. Submission source, host paths, and persisted engine state diverge

- `submit.pipeline_overrides` serializes the working-tree pipeline
  (`submit.py:105-142`), but the worker loads agent content from the submitted
  commit. Cluster dispatch bypasses `plan_fanout`'s existing tracked-file
  check (`fanout.py:259-278` in `plan_fanout`; cluster dispatch bypasses it at `:991-1054`). Finding `4790138857` can therefore
  route commands from one pipeline version and execute agents from another.
- The same function silently drops `pipeline_relpath` for an outside-repo
  pipeline and defaults the subject to `cfg.name`; `_submit_cluster` supplies
  neither a per-entry subject nor `--max-attempts`. Findings `4790139566`,
  `4790138948`, and `4790139644` are submission-boundary omissions. Finding
  `4790139717` shows that expected `ValueError`s escape the CLI's normal usage
  error boundary.
- `EngineStepRunner.for_run` trusts submitted workspace, pipeline, pod
  workspace,
  and state paths (`step_runner.py:96-126`). It passes the pod path as
  `Runtime.workspace`, although host-side brief includes read from that field.
  Findings `4790138424`, `4790138488`, and `4790139430` share this confusion
  between the worker filesystem and the step-pod filesystem.
- `_clone_doc_path`, `additional_files`, and the no-loader early return do not
  preserve containment or loader behavior (`step_runner.py:252-315`,
  `loaders.py:142-172`). Findings `4790138758` and `4790139510` are both lost
  or unsafe document resolution.
- `_load_state` converts unreadable JSON into fresh state, `_save_state`
  writes directly, and `run_step` shallow-merges reducer-owned values
  (`step_runner.py:154-214`). Its gate also ignores a failed decision when the
  step has no verdict configuration. Findings `4790138552`, `4790138617`, and
  `4790138690` can lose prior work or report failed work as PASSED.

### 4. Credentials and identity do not have explicit lifetimes

- `git_ops.clone_workspace` restores a clean origin only on success; existing
  fetch is unauthenticated (`git_ops.py:121-136`). `ensure_branch` performs
  another unauthenticated `fetch --all --prune` (`:139-158`), and its worker
  caller has no credential arguments (`workers.py:1197-1204`). Findings
  `4790137758`, `4790139288`, and `4790139793` require one credential scope
  and real-git verification, not another argv-only assertion.
- Five `TokenConfigError` branches interpolate raw tokens (`auth.py:123-153`),
  finding `4790137672`. `RunApiStore.get_run` searches the rendered exception
  for `"404"`, finding `4790139211`. Retention parses but ignores
  `--api-token`, finding `4790139372`.
- The viz authenticates a browser into an `Identity` that retains the bearer
  token, then constructs one API client from an absent `FABRIEK_API_TOKEN`
  (`viz_server.py:18-31`, `cluster_views.py:111-130`). A single static viewer
  credential would not represent the existing multi-owner viewer map. The
  authenticated viewer's token must accompany each API read instead.

### 5. Deployment and runtime assets need explicit contracts

- `25-run-data-pvc.yaml` requests RWX without a `storageClassName`; `deploy.py`
  has no storage-class input. Finding `4790137992` is valid.
- `cluster_views` serves `assets/text-input.js` at runtime, but
  `pyproject.toml:115-118` packages only `vendor/*`, finding `4790139131`.
  The shadow label in that asset is not associated with its input, finding
  `4790139879`.

### Validated external model

A disposable probe against the personal AKS cluster (v1.36.5) used the pinned
`kubernetes==36.0.3` client and dummy resources, then removed every probe
resource:

- A namespaced Role with `secrets get` and
  `resourceNames: [tenant-alpha]` allowed `read_namespaced_secret` for that
  Secret, returned its `fabriek.io/tenant-id: alpha` label, rejected
  `tenant-beta` with 403, and rejected Secret list with 403.
- Namespaced `deletecollection` with
  `label_selector='fabriek.io/run-id=alpha'` succeeded through the pinned
  client's pod, PVC, ConfigMap, Job, and NetworkPolicy methods. Alpha
  resources were removed while beta resources and `kube-root-ca` remained.
- `azurefile-csi` exists, but two 1Gi RWX probe PVCs remained Pending. The
  provisioner reported `authorized requests are not permitted for non-TLS
  protected (https) endpoints`. The class name alone is therefore not evidence
  of a usable RWX backend and must not become a silent default.

## Files

**Create:**
- `planning-docs/081-cluster-trust-boundary.md` (this plan; copy it into the
  implementation worktree only when implementation is authorised).

**Modify:**
- `src/fabriek/cluster/manifests/10-rbac.yaml` (static restricted sandbox
  Namespace, ServiceAccount, namespaced worker/retention Roles and bindings,
  mapped-secret Role and worker RoleBinding, non-sensitive tenant map
  ConfigMap; delete broad ClusterRoles and bindings).
- `src/fabriek/cluster/manifests/25-run-data-pvc.yaml` (storage-class
  placeholder).
- `src/fabriek/cluster/manifests/30-submission-api.yaml` (remove tenant
  `envFrom`; consume only the non-sensitive tenant map and its rollout-hash
  pod annotation).
- `src/fabriek/cluster/manifests/40-workers.yaml` (remove tenant `envFrom`;
  consume the tenant map and rollout-hash annotation; retain only the worker's
  own API credential).
- `src/fabriek/cluster/deploy.py` (tenant map/hash and storage-class
  substitution, validation, existing-PVC class-mismatch refusal, apply errors,
  static namespace validation).
- `src/fabriek/cluster/k8s_backend.py` (static sandbox configuration, unique
  per-run PVCs, no runtime namespace/RBAC provisioning, strict labelled
  cleanup).
- `src/fabriek/cluster/workers.py` (backend construction, run-scoped secret
  resolution, no global unrestricted provider, scoped LLM construction,
  authenticated branch fetch, strict resource/workspace cleanup).
- `src/fabriek/cluster/secret_provider.py` (tenant map value object and
  tenant-scoped Kubernetes resolution; local env/file providers remain).
- `src/fabriek/cluster/api.py` (require submission version 1; reject privileged
  override paths and non-Kubernetes secret specs; authorize submitted
  default/profile LLM and other locators against the run tenant).
- `src/fabriek/cluster/run_store.py` (shared validation helpers plus an
  operator-only direct-store method that marks explicitly named legacy runs
  after their old resources are verified absent; preserve every existing field
  and never trust caller-supplied migration markers).
- `src/fabriek/cluster/submit.py` (tracked pipeline/source equality, mandatory
  repo-relative pipeline path, entry subjects, submission version, cluster
  secret shape checks, and validation-only default/profile LLM auth map).
- `src/fabriek/cluster/step_runner.py` (clone-only inputs, local/pod workspace
  split, external state, shared reducers, strict resume, retry/gate results,
  scoped LLM calls).
- `src/fabriek/cluster/git_ops.py` (one scoped-origin credential helper for
  clone, fetch, checkout, and branch synchronization).
- `src/fabriek/cluster/auth.py` (position-based token-map errors without raw
  credentials).
- `src/fabriek/cluster/api_client.py` (status-based 404 handling).
- `src/fabriek/cluster/retention.py` (honour the explicit API token, retain
  rows for every failed cleanup, gate unmarked legacy rows in both store/API
  modes, and expose the explicit direct-store legacy-retirement command).
- `src/fabriek/cluster/viz_server.py` (request-scoped API clients using the
  authenticated viewer token).
- `src/fabriek/cluster/test_auth.py` (reduce the test-only Role to the remaining
  live-test resources; remove production sandbox provisioning grants).
- `src/fabriek/viz/cluster_views.py` (per-identity store selection while local
  SQLite behavior stays unchanged).
- `src/fabriek/core/config.py` (optional clone-root constraint enforced before
  custom-prompt reads; cluster LLM credential schema and bundled-profile rule).
- `src/fabriek/core/profiles/__init__.py` (reject path-shaped cluster profile
  references before filesystem resolution; local profile loading unchanged).
- `src/fabriek/engine/fanout.py` (cluster max-attempts and clean usage errors).
- `src/fabriek/engine/agents.py` (optional clone containment for agent files;
  cluster frontmatter capability allowlist and no host file-editor/MCP/profile
  loading).
- `src/fabriek/engine/extensions/aidlc.py` (optional clone containment for unit,
  inception, plan, and AI-DLC state reads; validate unit path components).
- `src/fabriek/engine/registry.py` (cluster-only packaged extension module
  restriction before import; local extension loading unchanged).
- `src/fabriek/engine/graph.py` (one shared loop-state update helper used by
  local and cluster execution; effective retry budget parity).
- `src/fabriek/engine/llm.py` (optional run-scoped resolver/environment for
  cluster LLMs; local defaults unchanged).
- `src/fabriek/engine/secrets.py` (one local env-first/cluster-secret selection
  rule shared by run-start secret resolution and LLM construction).
- `src/fabriek/engine/loaders.py` (optional clone containment for additional
  files and subject propagation; local behavior unchanged by default).
- `src/fabriek/engine/stages.py` (cluster host-read containment for brief
  includes and `_resolved_loader_docs` source rereads while `sandbox_cwd`
  remains the pod path; cluster conversation disables SDK file-agent/plugin
  discovery).
- `src/fabriek/viz/assets/text-input.js` (associated shadow label/input).
- `fabriek/pipeline.yaml` (preserve local OpenAI environment behavior while
  declaring the logical `tenant/OPENAI_API_KEY` Secret reference for cluster
  execution).
- `pyproject.toml` (package exactly `assets/text-input.js` in addition to the
  vendor assets).
- `tests/test_cli_cluster.py` (manifest, RBAC, storage, tenant-map, and viz
  assertions; replace the deleted sandbox-builder coupling).
- `tests/test_k8s_backend.py` (static sandbox, unique names, labelled cleanup,
  strict errors, two-run isolation).
- `tests/test_workers.py` (new preparation/cleanup, secret and LLM scoping,
  authenticated sync-back, no privileged overrides).
- `tests/test_cluster_secret_provider.py` (map parsing, exact tenant/label/key
  authorization, env/file refusal, real resourceNames behavior).
- `tests/test_submission_api.py` (valid tenant refs plus cross-tenant,
  env/file, direct locator, and privileged-path rejection).
- `tests/test_fanout_cluster.py` (tracked identical pipeline, in-repo fixtures,
  subject, max-attempts, CLI usage errors, token-ref transport).
- `tests/test_cluster_step_runner.py` (state, reducers, gates, retry targets,
  workspace/doc containment, additional-files-only, LLM bypass).
- `tests/test_llm.py` (run-scoped resolver and no cluster worker-environment
  read; local env behavior remains).
- `tests/test_config.py`, `tests/test_055_profile_loading.py`, and
  `tests/test_055_profiles.py` (local custom-prompt/profile contracts plus
  cluster pre-read rejection and LLM schema cases).
- `tests/test_agents.py` and `tests/test_aidlc.py` (optional clone containment
  without changing local loader behavior; cluster frontmatter, SDK tool,
  file-agent discovery, and AI-DLC source restrictions).
- `tests/test_registry.py` (reject an external module before import and accept
  the packaged AI-DLC extension in cluster mode).
- `tests/test_secrets.py` and `tests/test_secrets_pipeline.py` (dual default
  and profile LLM credentials preserve local env-first and file-secret
  behavior through run-start resolution, not only `build_llm`).
- `tests/test_033_brief_step.py` (brief document rereads reject a symlink
  retargeted outside the clone).
- `tests/test_cluster_git_ops.py` (real temporary-git branch assertions and
  credential cleanup on every success/failure path).
- `tests/test_cluster_auth.py` (all five token-error branches redact a sentinel
  credential while retaining their useful messages).
- `tests/test_cluster_retention.py` (explicit token precedence and row
  retention for Kubernetes/workspace cleanup failures).
- `tests/test_cluster_views.py` (per-viewer bearer forwarding and real-status
  404 behavior).
- `tests/test_cluster_storage.py` (required class substitution and kind/AKS
  examples).
- `tests/test_viz_wheel_contents.py` (the wheel contains the runtime shim).
- `tests/test_vendor_carbon_wc.py` (shadow label association regression).
- `aidlc-docs/construction/unit-6/code/deployment.md` (static sandbox, tenant
  map, explicit storage class, cutover, and verification commands).
- `aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md` (kind values,
  tenant Secret labels/map, old-run cleanup, and live negative checks).
- `aidlc-docs/construction/unit-6/infrastructure-design/deployment-architecture.md`
  (supersede per-run namespace/RBAC provisioning and request-scoped viz
  credentials).
- `aidlc-docs/construction/unit-6/infrastructure-design/infrastructure-design.md` (shared sandbox,
  trust boundaries, retention ownership, and tenant Secret model).

**Delete:**
- `src/fabriek/cluster/manifests/templates/per-run-namespace.yaml`
  (runtime namespace templating is replaced by the static restricted namespace
  in `10-rbac.yaml`; confirm the template has no remaining reader before
  deletion).

**Read (context only):**
- `src/fabriek/cluster/manifests/50-viz.yaml` (must continue to carry only the
  browser viewer map, not a shared service token).
- `src/fabriek/cluster/manifests/60-retention-cronjob.yaml` (retention identity
  and run-data mount).
- `tests/conftest.py` (prepared-namespace behavior for the test-only identity;
  do not treat this identity as production RBAC).
- `src/fabriek/cluster/github_client.py` and
  `src/fabriek/cluster/notify.py` (existing outbound token consumers).
- `planning-docs/078-remaining-cluster-threads.md` (completed predecessor; do
  not reopen or rewrite it).

## Design

### 1. Replace runtime namespace provisioning with a static restricted sandbox

- `10-rbac.yaml` defines Namespace `fabriek-sandbox` with PSA `restricted`
  enforce, audit, and warn labels. It also defines ServiceAccount
  `fabriek-sandbox` with token automount disabled. Step, transfer, provision,
  pods use that static identity; no pod receives the worker or retention
  identity.
- A namespaced worker Role in `fabriek-sandbox` contains only the resource
  verbs the backend uses for pods, pods/exec, pods/log, PVCs, and
  NetworkPolicies. ConfigMaps and Jobs have no runtime consumer at `9fc18b8`,
  so neither the worker nor retention Role grants them. A separate namespaced
  retention Role has only the get/list/deletecollection access needed for
  labelled pod, PVC, and NetworkPolicy cleanup. Neither Role grants Secrets,
  Namespaces, ServiceAccounts, Roles, RoleBindings, ConfigMaps, or Jobs.
- Remove the worker ClusterRole/ClusterRoleBinding, retention ClusterRole/
  ClusterRoleBinding, and broad `fabriek-secrets-read` Role and RoleBinding
  from the manifest. Because apply creates/replaces but never prunes, the
  cutover must explicitly delete the existing ClusterRole and
  ClusterRoleBinding named `fabriek-worker`, the existing Role and RoleBinding
  named `fabriek-secrets-read` in `fabriek-system`, and the existing
  ClusterRole and ClusterRoleBinding named `fabriek-retention`. The API
  autoscale Role and worker pod-deletion-cost Role remain independent and
  unchanged in scope.
- `K8sBackendConfig.namespace` comes from the fixed `fabriek-sandbox` sandbox,
  never from `run.sandbox_namespace` or an override. `manage_namespace` is
  removed. The PVC name is `workspace-<run_id>` and the existing run-id label
  is required on every PVC, pod template, and NetworkPolicy.
  Existing generated pod names remain; the NetworkPolicy name remains
  run-unique.
- Worker preparation becomes PVC then NetworkPolicy creation. There is no
  runtime Namespace, ServiceAccount, Role, or RoleBinding write. Required
  create/read/replace failures propagate; no broad `except Exception: pass`
  survives in these paths.
- The existing per-run NetworkPolicy remains mandatory: empty ingress, DNS and
  explicitly allowed egress, and same-run internal pod selection. Two runs in
  the shared namespace must not gain pod-to-pod access merely because they
  share a namespace.
- Rejected: retaining cluster-wide pod/exec and documenting the exposure. That
  leaves the finding unresolved. Rejected: cluster-wide RoleBinding writes
  plus `bind` on one sandbox ClusterRole. `bind` restricts the roleRef, not the
  destination namespace, so a worker could bind that Role in `fabriek-system`
  or `kube-system` unless a second admission control were added. The static
  namespace removes that privilege instead of adding a webhook or admission
  policy.

### 2. Make retention a strict per-run resource cleanup, not a namespace delete

- `K8sBackend` gains a run cleanup operation that uses the pinned client's
  namespaced delete-collection methods with the exact
  `fabriek.io/run-id=<run_id>` selector. Delete pods first, then PVCs and
  NetworkPolicies; close backend exec connections in `finally`. No ConfigMap or
  Job cleanup is added because production creates neither resource.
- Deletion is asynchronous. Poll the same three resource lists by the exact
  label with a bounded timeout and raise a cleanup error until every list is
  empty. Only a real 404 for an already absent individual resource is benign.
  A 401, 403, 5xx, timeout, or unexpected response is not success.
- `cleanup_run_resources` removes the run-data directory only after Kubernetes
  cleanup succeeds. Replace `ignore_errors=True` with real deletion that
  tolerates only an already absent directory. Any failure leaves the API store
  row untouched for the next retention pass. `apply_retention_via_api` already has
  the required row-retention control flow; tests must prove it for both
  Kubernetes and filesystem failures.
- The retention Role cannot touch another namespace, and label selectors must
  preserve another run and unlabelled sandbox objects. The AKS probe validated
  this mechanism; kind verification repeats it with real backend code.
- Cutover preserves all existing content, by explicit user decision. Stored
  runs may contain legacy namespaces, `manage_namespace`, in-clone state, and
  env/file secret specs, but their run rows, step/event history, verdicts,
  attempts, timestamps, tenant/owner fields, logs, audit files, clones,
  artifacts, and old state are not disposable:
  1. Freeze retention first: suspend the retention CronJob and scale retention
     to zero before any inventory, so the nightly pass cannot delete a legacy
     namespace (cascading its workspace PVC) or store row while archival is in
     progress. Rows the running CronJob already deleted before the cutover
     began are documented by run id in the cutover record as
     deleted-before-cutover; they are not part of the preserved set and must
     not be silently re-created. Then stop new submissions and prevent new step
     execution. Inventory every
     legacy row's `state_dir`, worker, namespace, workspace PVC, and remaining
     pods before scaling anything down. Let in-flight runs finish, or cancel
     them and wait for their executing pods to stop. A failed, cancelled, or
     crashed run can have its newest artifacts only on its legacy workspace PVC
     because the current worker imports that PVC only after a successful graph.
     Archive every legacy workspace PVC and every remaining pod log, including
     log tails not present in run-data. While the owning worker pod still
     exists, copy each external or absolute legacy `state_dir` into preserved
     run-data under a per-run migration path with its original path recorded as
     provenance; an unreachable state directory blocks cutover. Do not assume
     the shared run-data mount contains the latest or only copy.
  2. Scale the API, workers, retention, and viz to zero so SQLite and run-data
     are quiescent. Take a consistent SQLite backup and a full run-data backup
     that now includes every PVC/log/external-state archive, hidden file, and
     old in-clone state. Export canonical JSON for every row in `runs`, `steps`,
     and `events`, with object keys sorted and array order explicit, before
     migration. Restore the database and files into scratch storage and compare
     every field, including run ids, repo URL/ref, branch, lease fields,
     `secret_refs`, all remaining overrides, commit SHA, tenant/owner, verdicts,
     attempts, timestamps, complete step history, and event details. Verify the
     per-run file manifest and checksums before any deletion. Keep the verified
     backup until final acceptance.
  3. Enumerate every legacy `fabriek-run-<run_id>` namespace from the preserved
     rows. After the full scratch restore is proven, delete those legacy
     Kubernetes namespaces but not their run-data directories. Verify namespace
     absence and record each former workspace PV's disposition; its archive
     must be present and verified before release by the reclaim policy is
     accepted. With the API still scaled down, an operator-only direct-store
     retention command accepts explicit run ids and records
     `overrides.legacy_resources_retired = true` through a `RunStore` method
     only after namespace absence, PV disposition, PVC/log archive, and
     external-state archive checks all pass for that run. Namespace absence
     alone is insufficient. There is no public API route for this mutation, and
     submission validation rejects that marker from callers. Refresh the
     consistent SQLite backup and canonical exports so the only before/after
     field difference is this explicit marker on the named legacy rows. An
     unmarked legacy row fails retention cleanup and remains instead of
     guessing a namespace or touching the new shared sandbox; both direct-store
     and API retention entry points enforce this guard. A marked legacy row
     skips only the obsolete namespace cleanup; normal expiry rules still
     apply later.
  4. Migrate the existing classless run-data PVC only after the full backup and
     scratch restore pass. Delete/recreate that PVC with the explicitly chosen
     class, restore every byte, and repeat the file manifest/checksum and
     SQLite-read checks. Never delete run directories or recreate an empty
     store as part of this cutover. If any restore or comparison fails, stop
     and recover from the retained backup.
  5. Explicitly delete the legacy ClusterRole and ClusterRoleBinding named
     `fabriek-worker`, the `fabriek-secrets-read` Role and RoleBinding in
     `fabriek-system`, and the legacy ClusterRole and ClusterRoleBinding named
     `fabriek-retention`; apply does not prune omitted objects. Verify those
     exact objects are absent before restoring any workload.
  6. Apply the new static namespace/RBAC and deployment manifests and restore
     the workloads. Verify every preserved run and its steps, events, logs,
     audit, artifacts, and ownership fields remains readable. Legacy executions
     are read-only history: `submission_version` is required before any worker
     derives a path, resolves a secret, or loads state, so a missing or
     unsupported version fails loudly and is never resumed under the new trust
     model. New work is submitted as new runs, not used to replace old history.
- Rejected: forcing `manage_namespace=True` only in retention. That would keep
  the worker's cluster-wide provisioning privilege and would still swallow
  non-404 failures elsewhere. The shared namespace and strict labelled cleanup
  remove both causes.

### 3. Authorize every cluster secret against the authenticated run tenant

- `cluster apply` accepts repeated `--tenant-secret TENANT=SECRET`. It emits a
  non-sensitive JSON ConfigMap and one deterministic `fabriek-tenant-secrets`
  Role in `fabriek-system`. The Role has `get` only and `resourceNames` equal
  to the explicit Secret-name union; it has `rules: []` when there are no
  mappings. A same-named RoleBinding in `fabriek-system` binds that Role to
  the worker ServiceAccount `fabriek-worker`; without it the mapped read is
  unauthorized. Re-applying replaces the same Role, RoleBinding, and ConfigMap,
  so removed mappings do not leave stale privileges.
- The target map is one distinct Secret per tenant. Reject duplicate tenants, a
  Secret mapped to multiple tenants, invalid Kubernetes names, and an explicit
  control-plane token Secret. Before mapping, inventory the existing shared
  Secret's keys and references without printing values and record which tenant
  owns each key. If one existing Secret serves multiple tenants, the runbook
  splits it into per-tenant Secrets: copy each authorized key's decoded value
  byte-for-byte, including a shared key needed by more than one tenant, and
  compare decoded values without logging them. Add
  `fabriek.io/tenant-id=<tenant>` to each mapped Secret and keep the original
  Secret untouched until every mapped read and value comparison succeeds. The
  map itself contains names, never secret data.
- API and worker read the map through a ConfigMap-backed environment value.
  Hash the canonical non-sensitive JSON into a pod-template annotation on both
  Deployments so added, removed, or changed mappings roll API and worker pods;
  parsing once at startup must not leave an old map in use. Remove
  `envFrom: fabriek-tenant-secrets` from both workloads. No component receives
  every tenant value in its process environment.
- A `TenantSecretMap` value object parses and validates the JSON once at the
  entry point. `KubernetesSecretProvider` is constructed per run with the
  authenticated tenant and exact mapped Secret name. It refuses `env` and
  `file` and accepts only the reserved logical locator `tenant/<key>`,
  directly or through a named Kubernetes SecretSpec. A physical Secret name in
  a submitted locator is rejected even when it happens to equal the mapped
  name. The provider resolves `tenant/<key>` to the run tenant's mapped Secret,
  reads it with the resourceNames Role, and requires the returned Secret's
  tenant label to match before extracting the key. Cache entries are
  run/tenant scoped and a missing key fails loudly.
- `SubmissionApi.submit` performs the same authorization before storing data:
  the body tenant must match the bearer Identity as today, every cluster
  SecretSpec must use `from: kubernetes`, every direct locator must use the
  `tenant/<key>` alias, and every named token ref must refer to a validated
  spec or alias. Reject `state_dir`, `workspace`, `pod_workspace`,
  `manage_namespace`, absolute `pipeline_path`, and equivalent worker-path
  overrides rather than persisting them. `submit.pipeline_overrides` also
  serializes a validation-only `llm_auth` map with the default and every
  profile's `api_key_env` and `api_key_secret`; the API never authorizes an env
  reference for cluster use, requires a Kubernetes Secret reference whenever an
  env reference is present, and applies the same tenant locator/spec rules to
  both default and profile `api_key_secret` values. The worker revalidates the
  actual cloned `LlmConfig` objects rather than trusting the validation map.
  CLI-side shape
  validation gives an earlier error, but API authorization remains
  authoritative.
- The worker applies the run-scoped resolver uniformly to direct command env,
  the engine's secret map, `git_token_ref`, `github_token_ref`,
  `teams_webhook_ref`, clone/fetch/push, and notification paths. Remove the
  worker's global unrestricted provider registration.
- `LlmConfig` validation changes from exactly one credential reference to at
  least one, allowing both during migration. Local execution keeps its current
  env-first behavior; cluster execution ignores any env reference and requires
  the authorized Secret reference. The tracked `fabriek/pipeline.yaml` default
  and flash profiles keep `api_key_env: OPENAI_API_KEY` for local use and add
  `api_key_secret: {from: kubernetes, key: tenant/OPENAI_API_KEY}` for cluster
  use, resolved through the run tenant's mapped Secret at apply time. The
  cutover maps the key to the owning tenant and preserves the existing value;
  it does not invent a tenant id.
- `engine.llm.build_llm`/`resolve_api_key` accept an optional secret resolver
  and environment. Cluster construction passes the run-scoped resolver and an
  empty environment, for default/profile LLMs and reasoning-effort rebuilds.
  A cluster pipeline with only `api_key_env` fails with an instruction to add
  an authorized `api_key_secret`; it can never read `FABRIEK_API_TOKEN` or any
  other worker variable. Local calls omit these arguments and keep single-
  reference behavior unchanged. For a local dual config, `resolve_api_key`
  (today secret-first at `llm.py:159-164`, a preference that only existed
  because dual configs were invalid) becomes env-first, matching
  `resolve_secrets`; this is a deliberate preference change, not a preservation
  of current behavior.
- Run-start secret resolution keeps local behavior intact while the dual
  reference exists: `engine/secrets.resolve_secrets` (invoked at
  `graph.py:201` before `build_llm`) uses the same local env-first rule, so a
  local run with both `api_key_env` and a cluster-only `api_key_secret` never
  fails on a provider the local engine cannot resolve. A local single-secret
  reference keeps its current file/env resolution, and the cluster path never
  passes worker environment into LLM construction.
- Trust boundary after this change: the worker remains trusted to execute all
  runs and, if compromised, can still read the union of explicitly approved
  tenant Secrets. It cannot read control-plane token Secrets through RBAC.
  Per-run authorization prevents a viewer from crossing tenants through the
  API or worker resolver. Separating worker identities by tenant is not
  required for this finding and is out of scope.
- Rejected: a label-only check with unrestricted Secret get, which still lets
  a compromised worker read every Secret; and prefix-only naming, which is a
  convention rather than authorization. Explicit resourceNames plus the
  runtime tenant/label check provides both layers.

### 4. Submit one immutable source and preserve CLI semantics

- Every new submission carries `overrides.submission_version = 1`. The API
  requires that exact value, and the worker checks it before deriving a path,
  resolving a secret, or loading state. A missing or unsupported version is a
  legacy/incompatible row and fails with an instruction to preserve it as
  read-only history and submit new work as a version-1 run; it never reaches
  the new state path. This marker is the compatibility predicate,
  not the presence or absence of an old override. No SQLite schema migration is
  needed, and valid submission fixtures must set the marker explicitly.
- Before `build_submissions`, resolve the pipeline inside `repo_root`, require
  it to exist at the submitted `git_sha`, and compare the working-tree bytes
  with `git show <git_sha>:<pipeline_relpath>`. Reject outside-repo,
  untracked, or modified pipelines before any POST. Always submit
  `pipeline_relpath`; delete the silent `ValueError` pass. The worker loads
  only that contained path, never a submitter's absolute host path.
- The committed pipeline is the authority for execution, not the serialized
  steps. Before any pod is created, the worker loads the cloned pipeline at
  `git_sha` and either rebuilds the executable graph, isolation image and
  resource values, and top-level secret declarations from it, or canonical-
  compares every submitted executable field (kind, commands, routing, retry,
  verdicts, setup, env, cwd, mounts, egress, action/shell/timeout, artifact,
  image, memory, cpus, secrets) against the
  committed configuration and rejects any difference. A direct API submission
  can no longer pair a valid committed pipeline with forged commands, routing,
  an image, or resources. Direct-API tests cover each forged field.
- Version-1 submissions reject non-empty `companions` at submission and again
  before execution. The cluster currently never instantiates companions, and
  companion sources are host-directory mounts with environment expansion, so
  silent acceptance would either ignore pipeline semantics or expose worker
  paths; neither is acceptable. A non-empty companions config fails loudly
  with an instruction rather than being resolved against the worker host.
  Local companion behavior is unchanged.
- Cluster tests use real temporary git repositories and commit the pipeline
  inside the repo. The existing `plan_fanout` invariant is reused as the
  behavior contract, but cluster mode does not create local worktrees.
- Do not serialize `cfg.name` as the entry subject. The submission carries the
  existing `FanoutEntry.label`, which is already derived from the loader.
  `_resolve_clone_docs` also returns the subject produced by `resolve_docs`;
  `EngineStepRunner.for_run` prefers that loader-resolved subject, then the
  entry label. Two different plans or units in one fanout must retain distinct
  subjects.
- `_submit_cluster` copies a supplied `--max-attempts` into the shared
  overrides before per-entry submission. `for_run` computes one effective
  budget from that override or `cfg.max_attempts`, uses it in initial state,
  and reapplies it to resumed state just as local graph resume does.
- Convert expected `ValueError`s from repository, pipeline, and submission
  preparation into `FanoutUsageError` at the `_submit_cluster` boundary. The
  existing CLI handler then emits one `fabriek: ...` line and exit 2. Do not
  wrap HTTP failures or programming errors in a blanket catch.
- Rejected: accepting a dirty pipeline and letting the worker choose a version;
  and serializing an out-of-repo file into the request. The submitted commit
  is the single source for both routing and agent content.

### 5. Separate worker paths from pod paths and contain every host read

- `Runtime.workspace` is the worker-local `<run>/repo` clone. `sandbox_cwd` is
  the pod's `/workspace`. Existing `_step_sandbox` already uses `sandbox_cwd`
  for pod cwd/mounts and environment export roots, so host brief/document reads
  and pod execution no longer share one path value.
- State defaults to `<run>/state/cluster-loop-state.json`, beside the clone
  under `run_workspace_dir(run_id)`. It is not exported, committed, or replaced
  by workspace mirror import. The API rejects a submitted state path. The
  worker enforces `submission_version` before any path derivation, then derives
  its own path for valid version-1 rows; a legacy or hand-crafted row without
  that marker fails before state loading rather than starting fresh here.
- Add one resolved-path containment rule for the clone. It rejects absolute
  submitted paths and any path whose resolved target escapes the clone,
  including `..` and symlink escapes. Lexical `..` is allowed only when the
  resolved target remains inside the clone, preserving the dogfood pipeline's
  `../README.md` include from `fabriek/pipeline.yaml`.
- Containment begins before `load_config`, not after it returns. Cluster config
  loading receives the clone root and `resolve_custom_prompt` rejects an
  absolute or escaping candidate before `is_file` or `read_text`; its content
  must never reach `build_context` (stages.py:446-513, called at :808-814). Path-shaped profile references are rejected
  before profile resolution, so cluster runs can use packaged profile names
  such as `python` but cannot anchor a profile to a worker file. Local absolute
  custom-prompt and profile-path behavior remains unchanged by default.
- `agents_dir` and every discovered agent definition must resolve inside the
  clone before `AgentDefinition.load` reads them. Cluster extension loading
  never honors `extensions_dir` or imports a path outside the installed engine
  package, because that is host code execution, not just file disclosure;
  packaged refs such as `fabriek.engine.extensions.aidlc:AidlcExtension` remain
  supported and an external cluster extension fails loudly. Local extension
  behavior is unchanged.
- Agent definitions are validated as SDK capability boundaries, not just
  contained files. Before `AgentDefinition.load` or factory construction, the
  cluster rejects agent `mcp_servers` (the pinned OpenHands 1.17.0 schema
  expands `$VAR`/`${VAR}` from the worker `os.environ`), `skills`, `hooks`,
  `profile_store_dir`, non-inherited models, and every tool without a
  validated sandbox executor. `file_editor` is rejected in cluster mode: the
  pinned tool executor provably views and creates files outside its workspace
  root, so no submitted definition may register host file tools. Project and
  user file-based agent discovery (`~/.agents/agents`, `~/.openhands/agents`,
  and project equivalents) and plugins are disabled for cluster conversations,
  pinned by tests that instantiate the cluster conversation adapter with
  plugins None and assert no file-agent discovery occurs. Existing dogfood
  agents use only terminal and record_verdict and keep working.
- AI-DLC `aidlc_unit` is one path component, never a separator or dot
  traversal. The clone's `aidlc-docs` root and every unit, inception,
  application-design, construction/plan, and aidlc-state source is contained at
  initial load and at every source reread. Apply the same rule to
  `pipeline_relpath`, explicit `doc_paths`, `additional_files`, and every brief
  include. Document and additional-file validation occurs before loading;
  `_resolved_loader_docs` and brief includes are checked again at each host-side
  read because an earlier step can retarget a symlink. Local mode retains its
  existing path behavior.
- `_resolve_clone_docs` always reaches `resolve_docs`, using an empty argument
  namespace when neither `doc_paths` nor `aidlc_unit` is present. A pipeline
  with only `additional_files` gets its context and missing files fail; the
  loader's subject and sources are preserved.
- Rejected: moving state to another location inside the clone, which still
  reaches `git add -A` and workspace export; and validating only
  `additional_files`, which leaves explicit docs and brief includes as sibling
  escapes.

### 6. Preserve state reducers and make retry/gate outcomes truthful

- Extract the existing LoopState update semantics into one helper used by both
  local graph code and `EngineStepRunner`: dictionary merge for `artifacts`,
  `verified_state`, `brief_hashes`, and `brief_retries`; list append for
  `notes` and `mechanical_notes`; ordinary replacement for scalar updates.
  Do not implement a second cluster-only reducer table.
- `_load_state` returns initial state only when no state file exists for a new
  run. An existing unreadable, truncated, or invalid file raises
  `StepRunnerError` with its path; it never silently discards artifacts while
  the store skips PASSED steps. The worker passes an explicit new-versus-resumed
  signal to `EngineStepRunner`; a missing state file is initial state only for
  a new run, and a resumed run whose state file is absent fails with the same
  path-naming error instead of starting fresh under the store's PASSED steps.
  `_save_state` writes a temporary file in the same run-state directory and
  atomically replaces the target.
- `EngineStepResult` carries `retry_target`. A step passes only when it is not
  failed, has no retry request, its decision is not `fail`, and, when verdicts
  are configured, the decision is `pass` or `unverifiable`. This covers action
  failures with no verdict config and brief/capture retry requests with no
  decision.
- Worker failure routing prefers the engine-returned `retry_target` over the
  serialized spec route, resets the same downstream `passed` set, and advances
  the attempt before re-execution. Unknown targets and exhausted budgets fail
  loudly. A failing action can never be recorded as PASSED with exit 0.
- Tests prove two captured artifacts/facts/notes survive, malformed state
  blocks resume, action exit 1 becomes FAILED, brief and empty-capture retries
  route correctly, and the CLI retry budget is honoured by both worker and
  engine state.

### 7. Scope git credentials and classify errors by structure, not text

- Add one `git_ops` scoped-origin helper that attaches the credential-bearing
  URL only for the operation and restores the clean URL in `finally`, following
  the existing `push_branch` pattern. Use it for re-adoption fetch, initial
  clone plus checkout, and `ensure_branch` fetch. If initial clone fails after
  Git creates metadata, clean that metadata's origin as part of the same
  failure path; never leave a token in `.git/config` on retained run-data.
- `ensure_branch` accepts the clean repo URL and optional token, and
  `_sync_back_from_run` resolves the run's existing authorized `git_token_ref`
  before calling it. Re-adoption and branch sync therefore work for private
  repositories without expanding the credential's lifetime.
- Replace the fully faked branch test with real `_seed` repositories: assert
  the selected branch and start commit, not only argv. Separate failure-injection
  tests cover clone, checkout, fetch, and restore-in-finally; `_run` continues
  to redact credentials from errors.
- `TokenConfigError` entries are numbered from one and identify the malformed
  entry by position. No branch includes the token. Existing message substrings
  `more than once`, `tenant_id`, and `viewer token` remain, and every branch
  asserts a sentinel credential is absent.
- `RunApiStore.get_run` inspects the real `urllib.error.HTTPError` cause and
  returns None only for status 404. A run id or body containing `404`, a
  401/403/500, or a transport error propagates normally.
- `retention._main` passes `args.api_token`; its parser already supplies the
  environment default. An explicit flag wins over a different environment
  value, and absence of both still fails fast.

### 8. Forward viewer identity instead of inventing a service viewer

- `ClusterViewData` selects its store per authenticated Identity. Local SQLite
  serving uses a constant factory and preserves current behavior. The deployed
  viz uses a factory that builds `RunApiStore(ApiClient(...,
  token=identity.token))` for each request.
- Every list/get/steps/events call therefore reaches the API with the same
  viewer token that authenticated the browser, and the API remains the owner
  scope authority. Login, logout, static assets, and health routes never create
  an API client or require a service token.
- Do not add `FABRIEK_API_TOKEN` to `50-viz.yaml` and do not mint an all-viewer
  static credential. Tests use two viewer tokens, assert the exact bearer value
  forwarded for each request, and prove each viewer receives only its permitted
  runs.

### 9. Require explicit storage and ship the complete login asset

- `25-run-data-pvc.yaml` gains `storageClassName:
  __RUN_DATA_STORAGE_CLASS__`. `cluster apply` requires
  `--run-data-storage-class`; there is no provider-specific default, and the
  silent `ReadWriteMany` access-mode default (`deploy.py:22,43-44`) is removed:
  `--run-data-access-mode` is required explicitly whenever a class is supplied.
  The kind
  runbook explicitly combines `--run-data-storage-class local-path` with
  `--run-data-access-mode ReadWriteOnce`. A real RWX apply must name a class
  that has passed the target-cluster bind/mount probe. This changes only the
  shared run-data claim, not the API store claim or per-run workspace claims.
  Apply compares the existing claim's complete `accessModes` set and
  `storageClassName` with the requested values and refuses any mismatch with
  the backup/recreate/restore instruction; a same-class wrong-mode claim is
  refused the same way. Its current create/replace path cannot mutate those
  fields and must never delete the claim automatically.
- `pyproject.toml` adds `assets/text-input.js` to `fabriek.viz` package data,
  not the entire assets directory. The existing wheel test builds/inspects the
  wheel and asserts that exact member.
- In the shadow root, set a stable input id and the label's `for` to that id.
  The id is scoped to each shadow root, so repeated login controls do not
  collide. Add a regression for label association and label-click focus; no
  CSS, new class, vendor manifest, or generated-page change is needed.

### Finding coverage

| Finding | Decision |
| --- | --- |
| `4790137672` token errors | 7 |
| `4790137758` clone cleanup | 7 |
| `4790137823` cluster-wide worker privilege | 1 |
| `4790137909` control-plane Secret reads | 3 |
| `4790137992` RWX storage class | 9 |
| `4790138074` API tenant env | 3 |
| `4790138155` false-success retention | 2 |
| `4790138223` tenant Secret authorization | 3 |
| `4790138270` worker env provider | 3 |
| `4790138343` env/file/direct locators | 3 |
| `4790138424` arbitrary state path | 3, 5 |
| `4790138488` state inside clone | 5 |
| `4790138552` corrupt state reset | 6 |
| `4790138617` reducer loss | 6 |
| `4790138690` false PASSED verdict | 6 |
| `4790138758` additional-file containment | 5 |
| `4790138857` pipeline provenance | 4 |
| `4790138948` per-entry subject | 4 |
| `4790139045` viz API credential | 8 |
| `4790139131` missing wheel asset | 9 |
| `4790139211` substring 404 | 7 |
| `4790139288` private re-adoption fetch | 7 |
| `4790139372` ignored retention token | 7 |
| `4790139430` local versus pod workspace | 5 |
| `4790139510` skipped additional files | 5 |
| `4790139566` outside pipeline fallback | 4 |
| `4790139644` ignored max attempts | 4 |
| `4790139717` raw CLI tracebacks | 4 |
| `4790139793` fake-only git test | 7 |
| `4790139879` inaccessible login label | 9 |

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for
every removed symbol, grep for siblings of the same kind (error-code members
whose only readers are the removed path, call sites passing an always-null
parameter, import-time registrations the removed feature no longer reaches,
tests, docs, qa fixtures, and scripts referencing it). This list is a floor,
not the set.

- `k8s_backend.py`: `build_namespace_manifest` (:368),
  `build_service_account` (:405), `build_worker_role` (:420),
  `build_worker_role_binding` (:450), `worker_role_binding_manifest`
  (:717-727), `ensure_namespace` (:778-800), `ensure_rbac` (:802-836), and
  `delete_namespace` (:1172-1183) are replaced by static manifests and
  labelled cleanup. Remove `manage_namespace` from `K8sBackendConfig` and all
  worker/test forwarding.
- `k8s_backend.py`: remove the `RbacAuthorizationV1Api` client and RBAC imports if the
  sweep confirms no remaining runtime RBAC writer. Remove unused client
  imports and template constants in the same change.
- `manifests/templates/per-run-namespace.yaml`: delete after a repo-wide
  reader sweep, including the assertion at `tests/test_cli_cluster.py:88-94`;
  replace template tests with static Namespace/PSA assertions.
- `manifests/10-rbac.yaml`: delete the worker and retention ClusterRoles/
  ClusterRoleBindings and unrestricted Secret Role and RoleBinding, not merely
  their comments. Cutover separately deletes the existing server objects.
- `workers.py`: delete `tenant_namespace_from_env` if no caller remains, the
  unrestricted provider factory, and the global `register_cluster_provider`
  call. Replace every consumer in the same slice, and remove the direct global
  registration tests at `tests/test_cluster_secret_provider.py:98-106`; do not
  leave an unused fallback.
- `workers.py`: remove `ignore_errors=True` from run-data cleanup and delete
  test doubles whose only contract was a no-op namespace deletion.
- `step_runner.py`: remove the no-loader empty-context return and the silent
  unreadable-state fallback. Remove support for submitted workspace/state/
  manage-namespace paths rather than retaining dead compatibility branches.
- `submit.py`: remove the `pipeline_relpath` exception/pass branch and the
  `cfg.name` subject fallback.
- `retention.py`: remove now-unused `TokenConfigError`/`api_token_from_env`
  imports after switching to `args.api_token`.
- `test_auth.py` `ROLE_RULES` (:28-47) and `tests/test_cli_cluster.py:634-652`:
  remove the production `build_worker_role` superset coupling and the
  ServiceAccount/Role/RoleBinding write grants needed only for runtime sandbox
  provisioning. Replace that assertion with the exact remaining live-test
  resources and a no-production-RBAC-write check.
- `api_client.py`: delete substring-based 404 classification and any test that
  treats rendered message text as an HTTP status.

## Assumptions

- Verified: every implementation and test path cited above was read at
  `9fc18b8` in the `fanout-unit-6` worktree.
- Verified: `Runtime` already separates `workspace` from optional
  `sandbox_cwd` (`stages.py:119-141`), and `_step_sandbox` uses
  `sandbox_cwd or workspace` (`:337-346`). The new cluster assignment uses an
  existing distinction rather than a new execution abstraction.
- Verified: `FanoutEntry` has slug/label/invocation and no subject field;
  loader fanout labels already contain the resolved plan/unit subject. The
  loader result remains authoritative at worker execution.
- Verified: the AKS resourceNames and run-label deletecollection mechanisms in
  Evidence were exercised with `kubernetes==36.0.3`, including preservation of
  a second label set. These are probe results, not assumptions about SDK docs.
- Verified: with pinned OpenHands 1.17.0, `AgentDefinition.load` expanded a
  `${FABRIEK_PROBE_SENTINEL}` in `mcp_servers` from `os.environ`, and the
  pinned `FileEditorExecutor` viewed and created files outside its workspace
  root in scratch. These probe results drive the SDK capability boundary.
- Verified: `azurefile-csi` did not provision the probe RWX claims on the
  personal AKS cluster; the exact provisioner error is recorded above.
- Unverified: the static shared sandbox, per-run NetworkPolicies, unique PVCs,
  and strict cleanup work end to end on kind. The Verification plan deploys
  two runs and tests isolation and cleanup before handover.
- Unverified: the operator's real RWX StorageClass and provisioner are usable.
  No class is selected by this plan. A real RWX apply is blocked until the
  explicit class passes the bind/two-pod mount check in Verification.
- Unverified: browser accessibility tooling announces the shadow label in each
  supported browser. The DOM regression is mandatory and Verification includes
  an accessibility-tree/label-click check.
- Accepted cutover, by explicit user decision: preserve every existing run row,
  step/event record, verdict, attempt, timestamp, tenant/owner field, log,
  audit file, clone, and artifact. Legacy old state files are preserved where
  they still exist; for legacy runs that reached sync-back, the mirror import
  already removed the in-clone state file before this cutover, so that absence
  is recorded with sync-back provenance instead of asserted readable. Legacy
  executions become
  read-only history; they are not resumed under the new trust model. Tenant
  Secret values and tracked source content are also preserved.

## Tests

TDD is mandatory for every slice: write the focused failing test, observe the
failure for the stated reason, implement the minimum change, rerun green, then
refactor with the same tests green. File I/O and git tests use temporary real
implementations; mocks are confined to Kubernetes/HTTP/LLM network boundaries.

- `test_cli_cluster.py`: static restricted Namespace and SA; no worker/
  retention ClusterRole or runtime RBAC grants; worker has no Secrets rule;
  mapped-secret Role has exact resourceNames, a worker RoleBinding, and
  `rules: []` for no mappings; ConfigMap contains names only; canonical map
  changes alter both API/worker pod-template hashes; API/worker have no tenant
  envFrom; viz has no shared API token; storage class substitution is required
  and exact; test-auth rules no longer write production RBAC.
- `test_k8s_backend.py`: backend always uses `fabriek-sandbox` and
  `workspace-<run_id>`; no Namespace/SA/Role/RoleBinding call occurs; every
  resource and pod template has the run label; two runs cannot collide;
  NetworkPolicy still denies unspecified traffic; cleanup calls the three real
  client methods with the exact selector, waits for empty lists, preserves
  another run, and raises on 403/5xx/timeout or residual resources.
- `test_workers.py`: new prepare order; no submitted namespace/path override
  reaches config; every secret/token consumer receives the run-scoped
  resolver; worker env is never consulted; default and profile LLMs plus
  reasoning rebuilds use it too; sync-back passes clean URL/token; Kubernetes
  and filesystem cleanup failures propagate; legacy rows remain preserved and
  fail with read-only-history/new-submission instructions rather than resume.
- `test_cluster_secret_provider.py`: malformed/duplicate/ambiguous maps fail;
  valid tenant + Secret + key succeeds; wrong tenant, wrong Secret, missing
  label, mismatched label, missing key, env provider, file provider, and direct
  control-plane locator fail. Real kind coverage uses a resourceNames-limited
  identity and proves list/other Secret 403. Physical Secret names in
  submitted locators are rejected; only `tenant/<key>` resolves.
- `test_submission_api.py`: a version-1 authenticated tenant with a valid
  mapped ref is accepted; missing/unsupported submission versions, cross-tenant
  Secret, unmapped Secret, env/file specs, arbitrary direct locators, absolute
  pipeline, state/workspace/pod/manage overrides, and forged migration markers
  are rejected. Default and every profile LLM config are covered for valid
  Kubernetes refs and for env/file/cross-tenant refs; a dual local-env plus
  cluster-secret config never authorizes the env half. Owner/tenant matching
  existing tests remain green.
- `test_fanout_cluster.py`: clean tracked pipeline submits; outside,
  untracked, and byte-different pipeline files fail before HTTP; two entries
  retain their loader subjects; max-attempts appears in every submission;
  missing tenant/owner/author/origin and outside plan produce exit 2 without a
  traceback; existing dry-run and token-ref transport remain correct.
- `test_submission_api.py` and `test_workers.py` (direct-API trust): a benign
  committed pipeline paired with a forged serialized command, route, retry,
  mount, egress, action/shell/timeout, image, memory, cpus, or secret is
  rejected before any pod exists, and the worker-rebuilt graph from the clone
  matches the committed configuration.
- `test_cluster_step_runner.py` and `test_submission_api.py` (companions and
  SDK boundary): non-empty companions are rejected at submission and before
  execution; agent `mcp_servers`, `skills`, `hooks`, `profile_store_dir`,
  non-inherited models, `file_editor`, and unvalidated tools are rejected
  before `AgentDefinition.load` or factory construction; a pinned OpenHands
  1.17.0 sentinel test proves `$VAR`/`${VAR}` in `mcp_servers` never reaches
  worker environment; the cluster conversation adapter instantiates with
  plugins None and registers no project/user file-based agents.
- `test_cluster_step_runner.py`: local clone is Runtime.workspace and
  `/workspace` is sandbox cwd; state is beside the clone; a missing/unsupported
  submission version fails before path, secret, or state access; absolute/
  traversal/symlink docs and brief includes fail, while contained
  `../README.md` works; additional-files-only pipelines load and missing files
  fail; loader subject wins; malformed state raises; atomic save preserves
  prior state on failure; reducer parity with local graph; action/brief/capture
  gates and retry targets; initial and resumed max-attempts; a resumed run
  whose state file is missing fails naming the path instead of starting fresh;
  cluster agents_dir, custom_prompt, profile, extensions_dir, and AI-DLC
  escapes fail before any outside read/import.
- `test_config.py`, `test_055_profile_loading.py`, and
  `test_055_profiles.py`: local absolute custom prompts and profile paths keep
  their current behavior; cluster containment rejects absolute/outside/symlink
  custom prompts before `is_file`/read, permits only packaged profile names,
  accepts a dual env/Secret LLM config, and still requires at least one
  credential reference.
- `test_agents.py`: optional clone containment leaves local loading unchanged
  and rejects an outside agents directory, agent file, or symlink in cluster
  mode.
- `test_aidlc.py`: a unit slug is one path component and every unit, inception,
  application-design, construction, plan, and state source remains under the
  clone at load and reread; existing local content remains populated.
- `test_033_brief_step.py`: `_resolved_loader_docs` rechecks containment when
  it rereads sources and rejects a symlink retargeted after the initial load.
- `test_llm.py`: cluster `api_key_secret` uses the supplied run resolver,
  `api_key_env` cannot read a sentinel worker variable, and local calls keep
  their existing env/file behavior. `test_secrets.py` and
  `test_secrets_pipeline.py` add the run-start regression: a local config with
  both `api_key_env` and a cluster `api_key_secret` resolves through
  `resolve_secrets` env-first and never fails on an unresolvable cluster
  provider, while single-secret local configs keep their current behavior.
- `test_cluster_git_ops.py`: real `_seed` repository proves branch and start
  commit; authenticated existing fetch and branch fetch succeed; checkout,
  clone, and fetch failures all restore clean origin; no credential appears in
  retained config or rendered errors.
- `test_cluster_auth.py`: each of the five malformed map branches keeps its
  useful message and omits the raw token.
- `test_cluster_retention.py`: explicit token wins, environment fallback works,
  neither fails fast; expired row survives Kubernetes/list/workspace errors
  and is deleted only after verified empty resources plus removed run-data;
  unmarked legacy rows remain in both store/API modes, the operator direct-store
  command marks only explicitly named verified runs, and marked rows skip only
  obsolete namespace cleanup.
- `test_cluster_views.py`: two identities forward their own bearer tokens and
  preserve owner scoping; unauthenticated routes do not call the API; real 404
  returns None while 401/403/500/body/id containing 404 and transport failures
  propagate.
- `test_cluster_storage.py`: missing class fails before apply, kind values
  render `local-path`/RWO, an explicit RWX class renders unchanged, an existing
  PVC with a different or absent class is refused with migration instructions
  and is never auto-deleted, unrelated PVCs are untouched.
- `test_viz_wheel_contents.py`: built wheel includes both vendor modules and
  `fabriek/viz/assets/text-input.js`.
- `test_vendor_carbon_wc.py`: label `for` matches the shadow input id and
  clicking the label focuses the input.
- `tests/test_repo_ascii.py` remains the whole-repo ASCII gate.

## Verification plan

1. Run each new test red before its implementation and record the expected
   failure in the slice notes. Then run the targeted cluster, engine, git,
   retention, viz, wheel, and storage suites green.
2. Run the full non-docker suite from the implementation worktree with the
   main checkout's virtualenv and `PYTHONPATH=src`; run the docker-marked suite
   where Docker is available. Run `tests/test_repo_ascii.py`, `git diff
   --check`, and the viz lint:
   `node frontend/scripts/lint-figma-primitives.mjs --assets
   src/fabriek/viz/assets --register frontend/viz-register.md`.
3. Build the engine wheel/image and inspect the installed
   `fabriek/viz/assets/text-input.js`; start the viz and verify the login input
   upgrades, has an accessible name, and receives focus from its label.
4. Clean-kind apply uses `--run-data-storage-class local-path` and
   `--run-data-access-mode ReadWriteOnce`, two dummy tenant Secrets with exact
   labels, and the corresponding map. With real ServiceAccount tokens prove:
   worker cannot create/exec pods in `default`, `fabriek-system`, or
   `kube-system`; cannot write Namespaces/RBAC; cannot list Secrets or get an
   unmapped/control-plane Secret; can manage only sandbox resources; mapped
   tenant A resolves and tenant B/unmapped/wrong-label refs fail.
5. Run two isolated kind runs concurrently. Assert unique PVCs and labels, no
   cross-run pod network access, no state file in either clone or commit, and
   correct per-entry subjects. Submit a dirty pipeline and confirm no run is
   created; submit a clean pipeline with additional files and a contained
   `../` include and confirm both load.
6. Execute failing action, brief retry, and empty-capture retry pipelines.
   Confirm none is PASSED, engine retry targets and max-attempts are honoured,
   artifacts/facts/notes survive successive steps, corrupt state blocks
   re-adoption with its path, and a resumed run with a missing state file
   fails naming the path. Run the SDK sentinel suite proving agent frontmatter
   cannot read worker environment and host file tools cannot escape the
   workspace; the dogfood terminal/record_verdict agents keep working.
7. Resume a private-repository run through existing fetch and branch sync.
   After success and each induced failure, inspect `.git/config` and retained
   run-data to prove no credential remains.
8. Create alpha/beta labelled resources in the shared sandbox. Run real
   retention for alpha; beta and static objects must remain, all alpha lists
   must be empty before its store row disappears, and run-data must be gone.
   Repeat with induced 403, timeout, and workspace deletion failure; the row
   and resources remain discoverable for retry.
9. Drive the deployed viz with two viewer identities and a recording API:
   each request carries that viewer's bearer token and returns only permitted
   runs; no static service token is present. Exercise a run id containing
   `404` with 401/500 responses and confirm the UI reports the error rather
   than "not found".
10. Before any real RWX rollout, create a 1Gi claim with the explicitly chosen
    class, wait for Bound, and mount it read-write from two pods. Record the
    class, provisioner events, and mount results. If it does not pass, keep the
    rollout blocked; do not substitute a class by name alone. Verify apply
    refuses both a class mismatch and a same-class accessModes mismatch on the
    existing claim.
11. Exercise the tenant-map rollout and migration checks: add, remove, and
    change a mapping and prove both API/worker pod templates roll and only the
    new map is effective. Inventory a populated shared Secret without printing
    values, split/copy it into per-tenant Secrets, compare every decoded value
    byte-for-byte without logging it, and retain the original until all mapped
    reads pass.
12. Complete the written preserve-everything cutover checklist: submissions
    stopped; API/workers/retention/viz quiesced; consistent SQLite and complete
    run-data backups restored into scratch storage; table/row counts, per-run
    manifests and checksums matched; legacy Kubernetes namespaces deleted only
    after backup proof; explicit legacy-retirement markers written through the
    direct-store command and included in the refreshed SQLite backup; run-data
    PVC recreated with the selected class only after proven undo; every byte
    restored and rechecked; exact legacy RBAC objects confirmed absent; tenant
    Secret data preserved; new negative checks passed. Finally verify every old
    run's steps, events, verdicts, attempts, timestamps, ownership, logs, audit,
    clone, and artifacts remain readable, and each legacy state file is either
    readable or recorded absent with the sync-back provenance described in
    Assumptions. Legacy rows are read-only. Keep the backups until the user
    accepts the result.
13. Reconcile every finding in the coverage table to its test and live check.
    No all-clear is based only on unit intent or manifest text.

## Out of scope

- An admission webhook or ValidatingAdmissionPolicy for dynamic namespace and
  RoleBinding provisioning. Static operator provisioning replaces it.
- Per-tenant worker deployments or separate sandbox namespaces per tenant.
  The first slice's worker is trusted with run execution and explicitly
  approved tenant Secrets, but not control-plane credentials.
- Changing local-mode env/file secret providers or local workspace path rules.
- Executing legacy in-flight engine state under the new layout. The old state
  and all other history remain preserved and read-only; only new version-1
  submissions execute under the new trust model.
- Selecting or repairing a particular AKS storage provisioner. The code makes
  the class explicit and Verification proves the selected backend.
- Multi-user impersonation, Entra, TLS, billing, or SaaS control-plane work.
- Public-facing release/docs rewrites, PR review replies/resolution, merging PR
  #3, or any deployment. These require separate user instruction.

## Sequencing

Land in four reviewable slices from this plan, with TDD inside each slice:

Binding for the tracked dogfood pipeline: the `fabriek/pipeline.yaml` dual
credential edit lands only in or after slice 2, the slice that changes the
`LlmConfig` exactly-one validator (`core/config.py:703-711`) to at-least-one
and makes run-start `resolve_secrets` plus local `resolve_api_key` env-first
for dual configs (`engine/secrets.py:151-163`, `engine/llm.py:159-164`).
Landing the pipeline edit before that slice would fail every local dogfood run
at load or run start.

1. **Sandbox and cleanup:** static namespace/RBAC, unique resources, strict
   labelled retention, storage-class input, backend/worker tests, and the
   cutover runbook. This slice must land as one coherent authorization and
   lifecycle change.
2. **Tenant secrets and identity:** map/validation, all secret and LLM
   consumers, envFrom removal, request-scoped viz identity, token redaction,
   and status-based API errors.
3. **Submission and execution fidelity:** immutable pipeline provenance, CLI
   errors/max-attempts/subjects, workspace/doc containment, external state,
   reducers, gates, and retry routing.
4. **Credential and asset closure:** scoped git credentials with real-git
   tests, retention flag precedence, wheel asset, and login accessibility.
   Run the complete verification matrix across the combined slices.

The plan file lives untracked in the implementation worktree at
`planning-docs/081-cluster-trust-boundary.md`, as the user directed. When the
user explicitly authorizes implementation, work on `loop/fanout/unit-6` at the
then-current PR head with this plan present. Planning approval is not
implementation permission.

Integration remains rebase/fast-forward only; no merge commits. Do not run the
fabriek loop, push, reply to/resolve review threads, deploy, or merge as part of
this planning task.

## Decisions (recorded ready)

1. The worker loses cluster-wide namespace, RBAC, ServiceAccount, pod, and exec
   privilege. A static PSA-restricted `fabriek-sandbox` namespace and static
   no-token sandbox SA replace runtime provisioning.
2. Per-run resources use unique names and existing run-id labels. Retention
   uses strict namespaced deletecollection, waits for verified absence, and
   keeps store rows after any Kubernetes or workspace cleanup failure.
3. Cutover preserves every stored run field, step/event, log, audit file,
   clone, artifact, and old state. Backups and scratch restores precede any
   deletion; legacy executions are read-only, and only an operator direct-store
   command can retire their old cluster resources for later retention.
4. Cluster secrets require an exact operator tenant-to-Secret mapping,
   resourceNames RBAC plus a worker RoleBinding, a matching Secret tenant label,
   and run-tenant authorization at both API and worker. Existing shared Secret
   values are inventoried and split/copied byte-for-byte where tenancy requires;
   map changes roll API and worker pods. Version-1 submissions use only the
   logical `tenant/<key>` locator; physical Secret names are rejected. Env/file
   specs and privileged path overrides are rejected.
5. Every secret consumer, including default/profile/reasoning LLM construction
   and git/notification refs, uses the run-scoped resolver. An LLM config may
   carry both local env and cluster Kubernetes Secret references: local keeps
   env-first behavior, cluster ignores env and requires the authorized Secret.
   The tracked dogfood pipeline declares both, using the logical
   `tenant/OPENAI_API_KEY` locator for cluster use. Run-start local secret
   resolution keeps the same env-first rule so dual configs never break local
   runs.
6. Submission version 1 is mandatory and checked before worker path, secret, or
   state access. Submitted pipeline bytes must equal the tracked file at
   `git_sha`; routing and agent execution use that one source. Before any pod,
   the worker derives the executable graph, isolation, and secret declarations
   from that committed pipeline or canonical-compares every submitted
   executable field against it, and non-empty companions are rejected. Loader
   subjects, CLI usage errors, and max-attempts match local semantics.
7. Worker-local clone paths and pod `/workspace` are distinct. State lives
   beside the clone. Custom prompts, profiles, agents, extensions, AI-DLC
   sources, loader documents, additional files, and brief includes are all
   contained before every cluster host read/import; local path behavior remains
   unchanged. Cluster agent definitions additionally reject SDK capabilities
   that read worker environment, host files, or external tools, and cluster
   conversations disable plugin and file-based agent discovery.
8. Local and cluster execution share loop-state reducers. Corrupt state fails,
   saves are atomic, failed/retrying steps never pass, and engine retry targets
   drive worker routing.
9. Git credentials exist only within scoped operations and origin is restored
   in `finally` across clone, fetch, checkout, and sync-back. Real git tests
   prove branch behavior and credential removal.
10. Deployed viz forwards each authenticated viewer's bearer token per API
    request; no shared viewer service token is introduced.
11. Run-data storage class is mandatory and explicit. Kind uses `local-path`
    with RWO; a real RWX rollout requires a successful bind/two-pod mount
    probe. The login shim is packaged and accessibly labelled.
12. All thirty findings and the LLM/global-provider and sync-back sibling
    paths are covered by the tests and Verification matrix. No finding is
    converted into an accepted cluster-wide privilege tradeoff.

## Review findings (recorded ready)

### Round 1

Structure and coverage reviewer (`ses_dc258d61cffe5PEPY5CyZkUnHL`):

- Critical: the mapped-secret Role had no binding to the worker. Fixed in
  Files, Design 3, Tests, and kind Verification with a same-named RoleBinding
  to `fabriek-worker`.
- Critical: deleting broad RBAC from YAML would not delete existing objects
  because apply does not prune. Fixed with explicit cutover deletion and
  absence checks for the `fabriek-worker` ClusterRole/Binding,
  `fabriek-secrets-read` Role/Binding, and `fabriek-retention`
  ClusterRole/Binding.
- Critical: a mandatory class does not change an existing classless run-data
  PVC. Fixed with apply-time mismatch refusal and a full backup, scratch-restore,
  delete/recreate, restore, and checksum verification sequence; automatic PVC
  deletion is forbidden.
- Critical: the infrastructure-design path and per-run namespace template name
  did not exist. Fixed to
  `infrastructure-design/infrastructure-design.md` and
  `templates/per-run-namespace.yaml`, with the template test enumerated.
- Critical: several symbols were misnamed. Fixed to
  `resolve_step_secrets`/`KubernetesSecretProvider.resolve` in their correct
  roles, `apply_retention_via_api`, `RbacAuthorizationV1Api`, and
  `register_cluster_provider`; the direct registration tests are explicitly
  removed.
- Important: `test_auth.py` was read-only despite a required Role reduction.
  Moved to Modify, with its old RBAC grants and the old superset assertion in
  `test_cli_cluster.py` included in Dead code and Tests.
- Important: legacy-row rejection had no compatibility predicate and conflicted
  with path derivation. Fixed with mandatory `overrides.submission_version = 1`
  at API and worker, before any path/secret/state access, plus legacy fixtures.
- Important: submission authorization omitted default/profile LLM SecretSpecs.
  Fixed with a validation-only `llm_auth` map, API validation of both blocks,
  worker revalidation of cloned `LlmConfig`, and positive/negative tests.
- Important: loader documents could be reread after a symlink retarget. Fixed
  by requiring containment in `_resolved_loader_docs` at every reread and a
  mutation-between-reads regression test.

Assumptions and blind-spots reviewer (`ses_dc258d60cffeOZjW061XAuquwV`):

- Critical: custom prompts, path-shaped profiles, agents directories, extension
  imports, and AI-DLC sources were additional host-read/import paths not closed
  by SecretSpec or document checks. Fixed by whole-set containment before
  custom-prompt/profile/agent/AI-DLC reads, packaged-only cluster profiles and
  extension imports, local behavior preservation, and targeted regressions.
- Critical: existing broad RBAC would survive apply. Duplicate of the structure
  finding; fixed by the same explicit deletion and absence verification.
- Critical: legacy rows had no version marker. Duplicate of the structure
  finding; fixed by the same submission-version gate.
- Critical: the original cutover discarded populated run history and files.
  The user explicitly chose **Preserve everything**. Fixed with complete SQLite
  and run-data backup/restore verification, read-only legacy history,
  operator-only legacy-resource retirement markers, and a final field/content
  readability checklist. No run row, step/event, log, audit, clone, artifact,
  or old state is intentionally emptied.
- Important: the tracked dogfood pipeline's default and flash LLMs use
  `api_key_env: OPENAI_API_KEY`, so env-only rejection would break them. Fixed
  by allowing dual credential references, local env-first/cluster Secret-only
  resolution, and adding the authorized Secret to `fabriek/pipeline.yaml` while
  retaining local env behavior.
- Important: one Secret per tenant could discard or misassign values in the
  populated shared tenant Secret. Fixed with key/reference inventory without
  value logging, operator key ownership, byte-preserving per-tenant split/copy,
  decoded-value comparison without printing, and retention of the original
  until every mapped read passes.
- Important: a ConfigMap-backed environment value would remain stale after
  reapply until restart. Fixed with a canonical map hash in both API/worker
  pod-template annotations and added/removed/changed-map rollout verification.
- Minor: the wrong template, infrastructure-doc, and retention-function names
  duplicated the structure findings and are fixed as recorded above.

Round 1 returned Critical and Important findings, so a fresh round-2 pair is
required after these fixes.

### Round 2

Structure and coverage reviewer (`ses_dc21a5594ffeCbV0WKFSwn6KMg`):

- Critical: dual LLM credentials would break local dogfood because
  `graph.py:201` resolves secrets before `build_llm` env-first selection, and
  the local engine has no Kubernetes provider. Fixed: run-start resolution
  shares the local env-first rule; `engine/secrets.py`,
  `tests/test_secrets.py`, and `tests/test_secrets_pipeline.py` moved to
  Modify with a dual default/profile `resolve_secrets` regression.
- Important: the external-extension prohibition had no owner or test;
  `engine/registry.py` performs the actual import. Fixed: registry (or an
  explicit step_runner wrapper) is in Files; tests reject an external module
  ref before import and accept the packaged `aidlc:AidlcExtension` ref.
- Important: missing state on re-adoption had no new-versus-resumed signal or
  test. Fixed: the worker passes an explicit signal; a resumed run with a
  missing state file raises `StepRunnerError` naming the path; Verification 6
  covers it.
- Minor: Evidence cited `secret_provider.resolve`, `step_runner.for_run`, and
  a nonexistent `_agent_message`. Fixed to `resolve_step_secrets`,
  `EngineStepRunner.for_run`, and `build_context`.

Assumptions and blind-spots reviewer (`ses_dc21a5592ffeouK090QXwPhrVw`):

- Critical: the cutover backed up only shared run-data, but legacy workspace
  PVCs, pod logs, and external/absolute state dirs on worker ephemeral disks
  can hold the only copy. Fixed: pre-quiesce inventory, stop-and-wait, PVC/log
  archival, and external-state copying with provenance are cutover steps;
  retirement markers require namespace absence plus PV disposition and
  verified archives.
- Critical: agent loading could still read worker environment and files and
  execute MCP tools. Fixed: cluster SDK capability boundary rejects
  `mcp_servers`, `skills`, `hooks`, `profile_store_dir`, non-inherited models,
  unvalidated tools, and `file_editor`; project/user file-based agent
  discovery and plugins are disabled; pinned 1.17.0 probes are recorded in
  Assumptions with sentinel tests.
- Critical: mapping the shared tenant Secret directly would expose other
  tenants' keys, and renaming breaks the hardcoded locator. Fixed: version-1
  submissions use the logical `tenant/<key>` locator; the original shared
  Secret stays unmapped and preserved; per-tenant destination Secrets contain
  only owned keys with whole-set key reconciliation before any retirement.
- Critical: the worker still executed the submitted step graph rather than the
  committed pipeline, so a direct API caller could pair a valid committed
  pipeline with forged commands, routing, image, resources, or secrets. Fixed:
  before any pod, the worker loads the committed pipeline and rebuilds the
  executable graph/isolation/secret declarations or canonical-compares every
  executable field and rejects differences; direct-API forge tests added.
- Important: companions were silently neither supported nor rejected. Fixed:
  version-1 submissions reject non-empty companions at submission and before
  execution; local companion behavior is unchanged.
- Important: preserve-everything verification needed field-level comparisons.
  Fixed: canonical JSON export and field-by-field comparison of every
  runs/steps/events row, with only the explicit `legacy_resources_retired`
  marker as an allowed difference, plus whole-set tenant Secret key
  reconciliation.
- Important: the worker Role granted unsupported ConfigMap/Job privileges.
  Fixed: worker and retention Roles cover only pods, PVCs, and
  NetworkPolicies; cleanup polls the three real resource lists.
- Important: apply ignored accessModes mismatches. Fixed: apply refuses a
  complete accessModes set or storageClassName mismatch on the existing claim
  with the same backup/recreate/restore instruction; regression test added.

Round 2 returned Critical and Important findings; all are fixed as recorded.
A fresh round-3 pair is required.

Round 3, structure/coverage reviewer (ses_dc1ed0a8dffeeN3er2n5Xb7enT): no
Critical or Important findings. Every referenced file and symbol resolves at
the review tree, manifest facts match, all thirty finding IDs map to
decisions with Files/Tests/Verification, and all Unverified assumptions are
resolved in the Verification plan. Two Minor line-reference fixes applied:

- Minor: `fanout.py:195-214` and `:567-602` had shifted; the tracked-file
  check now lives at `fanout.py:259-278` and the cluster dispatch bypass at
  `:991-1054`. Fixed.
- Minor: `graph.py:193` does not hold the `resolve_secrets` call at the review
  tree; it is `graph.py:201`. Fixed; the mechanism claim holds.

Round 3, assumptions/blind-spots reviewer (ses_dc1ed0a8affedH8wfm9tsd6uEb):
one Critical, two Important, two Minor. This is the workflow's final allowed
round; all findings are fixed and recorded here, and the plan is handed over.

- Critical: the canonical-compare field list omitted execution-deciding fields
  the worker routes on serialized values (`kind`, per-step `verdicts`, `setup`,
  per-step `env`, `cwd`). Fixed: Design 4's compare list and the direct-API
  forge test matrix now enumerate kind, commands, routing, retry, verdicts,
  setup, env, cwd, mounts, egress, action/shell/timeout, artifact, image,
  memory, cpus, and secrets; the worker rejects any difference before a pod.
- Important: the tracked `fabriek/pipeline.yaml` dual-credential edit was not
  pinned to the slice that makes it loadable. Fixed: Sequencing now binds the
  pipeline edit to slice 2 or later, the slice that relaxes the
  `LlmConfig` exactly-one validator and makes run-start plus local
  `resolve_api_key` env-first for dual configs.
- Important: cutover step 1 did not suspend the retention CronJob, so the
  nightly pass could delete a row whose namespace/PVC holds the only artifact
  copy before archival. Fixed: freezing retention (suspend CronJob, scale
  retention to zero) is the first cutover act, before any inventory, and rows
  deleted by the running CronJob before cutover began are documented by run id
  as deleted-before-cutover.
- Important: the blanket old-state readability check is unmeetable for legacy
  runs that reached sync-back, whose in-clone state file the mirror import
  already removed. Fixed: Assumptions and Verification 12 record absence with
  sync-back provenance for those runs instead of asserting readability.
- Minor: the silent `ReadWriteMany` access-mode default survived. Fixed: Design
  9 removes it; `--run-data-access-mode` is required explicitly whenever a
  class is supplied.
- Minor: 'local keeps its current env-first behavior' was wrong, since today
  `resolve_api_key` prefers the secret spec and dual configs did not exist.
  Fixed: the wording states local `resolve_api_key` becomes env-first for dual
  configs as a deliberate preference change.
