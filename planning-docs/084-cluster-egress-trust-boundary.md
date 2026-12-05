# Cluster egress trust boundary - Plan

> **Status: COMPLETED**

**Goal:** Remove egress authority from cluster-submitted pipelines and workers. A
cluster submission selects one operator-owned, hostname-based egress profile for
its run; the API owns the per-run NetworkPolicy and one trusted L7 proxy per
profile enforces the allowlist. A separate trusted worker egress proxy keeps
submitted repo and LLM endpoints away from cluster-internal and metadata
addresses. Local execution keeps its existing egress declaration and proxy
behavior.

**Size:** Large. This changes the cluster submission contract, execution path,
NetworkPolicy ownership, RBAC, proxy deployment, version cutover, retention, and
operator docs. It deliberately excludes multi-tenant cells and a cluster
rewrite.

**Tech stack:** Python 3.12 (`src/fabriek/engine/`, `src/fabriek/cluster/`),
Kubernetes manifests (`src/fabriek/cluster/manifests/`), the existing
`EgressPolicy` and `EgressProxy`, pytest, kind, and the repo's
`kubectl`-based cluster runbook.

## Evidence

The current cluster path gives a submitted pipeline direct egress authority:

- `cluster/submit.py:139-174` resolves each step's `EgressSpec` and serializes
  its class and target list into the run overrides.
- `cluster/workers.py:265-294` rebuilds an `EgressPolicy` from those overrides.
- `cluster/k8s_backend.py:257-300` merges the submitted class and targets into a
  NetworkPolicy. `class: browser` maps to `0.0.0.0/0` at
  `k8s_backend.py:269-270`.
- The worker has the Kubernetes identity that creates and deletes those
  policies, so a pipeline author controls the cluster enforcement object, not
  just a proxy allowlist.
- The worker itself has unrestricted outbound network access. A submitted
  `repo_url` or LLM `base_url` can therefore target cluster Services, RFC1918
  hosts, or the cloud metadata endpoint; a git token is sent to that submitted
  HTTPS host during clone.
- `core/config.py:349-386` defines `EgressSpec` with class, presets, and targets.
  `engine/presets.py:17-35` defines `package-registries` as 15 bare hostnames,
  with no ports. `fabriek/pipeline.yaml:92` and `:142` use that preset directly.
- The local proxy (`engine/egress_proxy.py`) is about 359 lines and the local
  policy module about 130. Local tests intentionally allow loopback and
  `dial_rewrites` mapping `host.docker.internal` to `127.0.0.1`
  (`tests/test_egress_proxy.py:40,65-66,73,113,237,263,305,399`; Docker
  integration at `tests/test_isolation_integration.py:322-358`).

The execution profile does not currently reach every step kind:

- `engine/isolation.py:117-138` defines `SandboxExecutionRequest` without an
  egress-profile field.
- `engine/stages.py:359-368` always calls `assemble_egress_policy(step.egress)`.
  A cluster-only profile name would be rejected by the local built-in preset
  lookup before a pod exists.
- `engine/stages.py:371-383` calls `Sandbox.provision(step.setup, env=...)`
  without a profile.
- `engine/stages.py:407-445` builds the sandbox request without a profile.
- `engine/agents.py:303-308` builds the terminal request with only
  `egress_policy`.
- `engine/isolation.py:796-800` and `:1051-1053` define
  `Sandbox.provision` and `DockerBackend.provision` with only `env`.
- `cluster/workers.py` passes `step_request` only for command steps; agent,
  brief, and action steps go through `EngineStepRunner`.

The version and claim path needs an exact predicate:

- `cluster/run_store.py:152-158` currently treats version 1 as current and
  every other value as legacy.
- `cluster/run_store.py:515-543` `claim_run` selects all claimable rows without
  a version filter.
- `cluster/api.py:402-409` returns any non-terminal run from the claim route.
- `cluster/api.py:122-200` `validate_submission` requires version 1 at
  `:133-136`; `cluster/step_runner.py:110-145` and
  `cluster/workers.py:119-132` repeat version-1 checks.
- `cluster/submit.py:203` and `:290` write version-1 overrides.
- `cluster/workers.py:1451-1477` cleans run resources; `cluster/retention.py:48`
  and `:51-65` decide legacy cleanup; `run_store.py:612-638` writes the
  retirement marker.
- Existing retention fixtures use version 1 at
  `tests/test_cluster_retention.py:26-31` and `:97`; the version-1 marker test
  at `:244-250` must be inverted.
- `deploy.py:32-67` loads manifests in sorted order, so a static
  `16-sandbox-egress-deny.yaml` sorts after `15-control-plane-ingress.yaml` and
  before the workload manifests.

The proxy's local compatibility matters:

- `engine/egress_proxy.py:151-159` and `:165-219` call `match_target` before
  `_open`; `_open` at `:210-219` applies the local dial rewrites.
- `EnforcementEvent` (`:28-34`) carries hostname, allowed, and timestamp only.
  It has no reason field.
- A global private-address rejection inside the shared proxy would break the
  local loopback tests and Docker integration. The cluster filter must be
  selected by `--policy-file` mode only.

The dogfood profile cannot copy the preset literally: the preset has bare
hostnames while the cluster profile contract requires explicit ports. The
tracked dogfood file must add `:443` to all 15 hosts.

## Files

**Create:**
- `src/fabriek/cluster/egress.py` (profile parser, generated proxy stack
  renderer, DNS policy helper, `RunEgress` API policy owner, worker-egress
  policy renderer)
- `src/fabriek/cluster/manifests/05-egress-namespace.yaml` (static PSA
  restricted `fabriek-egress` namespace and its token-free ServiceAccount for
  step and worker proxies)
- `src/fabriek/cluster/manifests/16-sandbox-egress-deny.yaml` (static default
  deny for every sandbox pod)
- `fabriek/egress-profiles.yaml` (tracked dogfood operator profile; the
  `package-registries` entry lists all 15 hosts with `:443`)
- `tests/test_cluster_egress.py` (profile parser, generated resources, apply
  order, API policy ownership)

**Modify:**
- `src/fabriek/cluster/retention.py` (direct-store retention refuses current
  version 2 rows and leaves them for the API path)
- `src/fabriek/core/config.py` (`EgressSpec.profile`, syntax validation,
  mutual exclusion with class/presets/targets; do not resolve operator custom
  names at load)
- `src/fabriek/engine/egress_policy.py` (resolve a local `profile` from
  built-in presets; reject unknown local profiles at local execution)
- `src/fabriek/engine/egress_proxy.py` (`--policy-file`, `--allow-public`,
  `--events -`, cluster-only public-address filtering and checked-address
  connect, bounded in-memory event list, no reason claim)
- `src/fabriek/engine/isolation.py` (`SandboxExecutionRequest.egress_profile`;
  `Sandbox.provision(..., egress_profile=None)`; Docker accepts and ignores the
  profile; preserve local proxy behavior)
- `src/fabriek/engine/stages.py` (`Runtime.egress_profile`; `_step_sandbox`
  cluster bypass when set; `_run_command` and `_provision_step` propagate;
  command/agent/brief/action paths)
- `src/fabriek/engine/agents.py` (`SandboxTerminalExecutor` forwards the
  profile)
- `src/fabriek/cluster/submit.py` (version 2, profile-only step serialization,
  one distinct profile per run, reject class/presets/targets)
- `src/fabriek/cluster/run_store.py` (`CURRENT_SUBMISSION_VERSION = 2`, exact
  current predicate, claim filter, legacy marker only for absent/version 1,
  existing-id check)
- `src/fabriek/cluster/step_runner.py` (version 2; `EngineStepRunner` accepts
  `egress_profile`; custom profile skips local `assemble_egress_policy`)
- `src/fabriek/cluster/api.py` (version 2; caller run-id rejection; profile
  allowlist; injectable `RunEgress`; policy create before row; delete before
  row; 503 when no egress backend; claim route excludes non-current rows; no
  409 path for caller ids)
- `src/fabriek/cluster/workers.py` (version 2; `StepSpec.egress_profile`;
  reject old class/targets; command/agent/provision profile propagation; no
  NetworkPolicy creation or cleanup; no egress CIDRs)
- `src/fabriek/cluster/k8s_backend.py` (profile label and proxy env; profile
  argument on provision; remove `egress_cidrs`, `internal_ports`,
  `egress_allowlist`, `build_network_policy`, `ensure_network_policy`,
  `_apply_step_egress`, CIDR helpers, NetworkingV1Api if unused; cleanup only
  pods and PVCs)
- `src/fabriek/cluster/deploy.py` (optional `--egress-profile-file`; generated
  per-profile ConfigMap/Deployment/headless Service/NetworkPolicy in
  `fabriek-egress`; generated `fabriek-worker-egress` proxy, worker egress
  NetworkPolicy, API/worker profile env and hashes; proxy hash and Recreate;
  staged apply order and rollout wait; explicit
  `--allow-unpinned-engine-image` for kind only)
- `src/fabriek/cluster/test_auth.py` (remove NetworkPolicy verbs)
- `src/fabriek/cluster/manifests/10-rbac.yaml` (remove worker/retention
  NetworkPolicy verbs; add namespaced API egress Role and RoleBinding with
  create/get/list/delete/deletecollection only)
- `src/fabriek/cluster/manifests/30-submission-api.yaml` (egress config env,
  namespace, pod-template hash, maintenance-mode env)
- `src/fabriek/cluster/manifests/40-workers.yaml` (egress config env,
  namespace, pod-template hash, worker proxy env and NO_PROXY)
- `fabriek/pipeline.yaml` (replace the two preset lines with
  `egress: {profile: package-registries}`)
- `tests/test_cluster_auth.py` (version 2 fixtures, read-only v1 claim test)
- `tests/test_cluster_step_runner.py` (version 2 fixtures, custom profile,
  missing-state path)
- `tests/test_cluster_retention.py` (version 2 fixtures, marker inversion,
  direct-store refusal)
- `tests/test_submission_api.py` (version 2, caller id, profile allowlist,
  policy ordering and rollback, no-profile/no-backend behavior)
- `tests/test_workers.py` (claim version filter, profile propagation,
  command/agent/provision, no NetworkPolicy calls)
- `tests/test_fanout_cluster.py` (fake `RunEgress` injection, version 2,
  profile serialization, custom profile end to end)
- `tests/test_k8s_backend.py` (remove `build_network_policy` import and calls,
  profile label/env, provision signature, cleanup only pods/PVCs)
- `tests/test_cli_cluster.py` (manifest order, API egress Role, no worker NP,
  profile env/hash, Recreate, version 2)
- `tests/test_unit5_config.py` and `tests/test_unit5_pure.py` (profile field,
  mutual exclusion, local built-in resolution, custom profile load)
- `tests/test_egress_proxy.py` (local mode unchanged; cluster mode rejects
  loopback/private/NAT64/6to4/Teredo; checked-address connect)
- `tests/test_isolation.py` (`Sandbox.provision` profile, Docker ignore,
  Docker does not apply cluster filter)
- `tests/test_isolation_integration.py` (local dial rewrite remains)
- `tests/test_agents.py` (terminal profile forwarding)
- `docs/pipeline.md` (profile syntax, local versus cluster)
- `docs/cli.md` (apply flag, operator profile lifecycle, cutover)
- `docs/authoring.md` (distinguish local preset guidance from cluster
  profile-only submissions; keep the local guidance)
- `aidlc-docs/construction/unit-6/code/deployment.md`,
  `aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md`,
  `aidlc-docs/construction/unit-6/infrastructure-design/deployment-architecture.md`,
  `aidlc-docs/construction/unit-6/infrastructure-design/infrastructure-design.md`,
  and the AIDLC business-logic/domain/frontend component docs (egress ownership,
  proxy namespace, apply order, cutover, audit dependency)
- `CHANGELOG.md` (Unreleased cluster egress profile change)

**Delete:** none.

**Read (context only):**
- `src/fabriek/engine/presets.py` (the 15 built-in hosts)
- `src/fabriek/cluster/manifests/00-namespace.yaml`, `10-rbac.yaml`,
  `15-control-plane-ingress.yaml`, `20-run-store-pvc.yaml`,
  `25-run-data-pvc.yaml`, `30-submission-api.yaml`, `40-workers.yaml`,
  `50-viz.yaml`, `60-retention-cronjob.yaml`
- `planning-docs/081-cluster-trust-boundary.md` (the prior shared-sandbox
  boundary and cutover style)

## Design

### 1. Replace egress authority, keep the mechanics

Cluster-submitted pipelines may select exactly one named operator profile per
run. A profile is a set of host-and-port targets. A submission cannot supply
CIDRs, IPs, wildcards, raw hostnames, ports, browser classes, presets, or target
lists. Local execution keeps its existing `EgressSpec` class, preset, target,
and built-in profile behavior.

The operator profile set is deployment-wide. A pipeline author who can edit a
cluster pipeline can select any profile in that set; the set is therefore the
deployment maximum, not a per-pipeline permission boundary. Operators must
publish only profiles appropriate to the workloads in that deployment. Binding
profiles to individual pipelines or tenants is out of scope for this single-team
deployment and is recorded as a residual risk, not hidden behind a claim that
the pipeline cannot widen egress.

The worker never creates, replaces, updates, or deletes a NetworkPolicy. The API
owns every per-run policy. The trusted proxy is a separate pod per profile, not
a sidecar and not a worker process. A separate trusted worker egress proxy
carries the worker's own git, LLM, and notification traffic, so submitted
`repo_url` and `base_url` values cannot reach cluster-internal or metadata
addresses even though the worker is a trusted process.

Rejected: keeping the worker as policy owner (the submitted pipeline is then
the policy author), a sidecar proxy (one profile per run still requires a
separate trusted process and does not remove the worker's identity), and a
cluster rewrite (the existing engine, proxy, store, lease, workspace, and
retention code is sound).

### 2. Operator profile file, generated stack, and dogfood artifact

`fabriek cluster apply` gains an optional `--egress-profile-file`. Omitted means
a no-egress deployment for steps: the generated `fabriek-egress-config` has an
empty profile set, no step proxy stack is generated, and any submitted profile
is rejected with 400. A supplied file must contain at least one profile. The
worker egress proxy is always generated because cloning a submitted repository
and calling an LLM are required worker functions.

The file format is a list, so duplicate names can be detected rather than
silently collapsed by a YAML mapping:

```yaml
profiles:
  - name: package-registries
    targets:
      - pypi.org:443
      # ... all 15 hosts with explicit :443
```

The parser rejects unknown keys, duplicate names, empty target lists, invalid
DNS-label names, schemes, paths, userinfo, wildcards, CIDRs, IP literals, and
bare hosts. It accepts only lowercase host labels and an explicit decimal port.
The tracked `fabriek/egress-profiles.yaml` is the dogfood operator file and
contains all 15 package-registry hosts from `presets.py` with `:443`.

A static `05-egress-namespace.yaml` creates the PSA restricted
`fabriek-egress` namespace and its token-free ServiceAccount. Apply renders,
in that namespace:
- one `fabriek-egress-policy-<profile>` ConfigMap containing a single-profile
  target document, not the multi-profile operator file;
- one `fabriek-egress-<profile>` Deployment using the engine image,
  `python -m fabriek.engine.egress_proxy --policy-file ... --events - --host
  0.0.0.0 --port 3128`;
- one headless `fabriek-egress-<profile>` Service on port 3128;
- one proxy NetworkPolicy whose pod selector requires
  `app.kubernetes.io/name=fabriek-egress-proxy` and the matching
  `fabriek.io/egress-profile` label, so it never selects step pods.

Apply also renders `fabriek-worker-egress` in the same namespace. It uses the
same image and hardening with `--allow-public --events -`, a distinct
`app.kubernetes.io/name=fabriek-worker-egress-proxy` label, a headless Service,
and a NetworkPolicy allowing ingress only from worker pods in `fabriek-system`.
The worker proxy is not a step proxy and no step policy may select it.

`fabriek-egress-config` lives in `fabriek-system` and carries only the profile
names, the `fabriek-egress` namespace, and the canonical profile-set hash. The
API and worker receive those values from that ConfigMap. The API/worker pod
annotations include the canonical profile-set JSON. Each proxy pod-template
annotation includes the full ordered target set for its profile, so changing a
port or host changes the hash; a names-only hash is not sufficient.

Apply order is explicit and staged:
1. Create or replace the `fabriek-egress` namespace, `fabriek-egress-config`,
   profile ConfigMaps, proxy Deployments, Services, and proxy NetworkPolicies.
2. Wait for every proxy Deployment to become Ready and verify pod UID or age
   changed after a template change.
3. Create or replace the static `16-sandbox-egress-deny.yaml`, then the
   generated worker egress NetworkPolicy.
4. Roll the API and worker Deployments only after their config and proxy
   dependencies are Ready, and wait for those rollouts too.

The static default-deny manifest is `16-sandbox-egress-deny.yaml`. It sorts
after `15-control-plane-ingress.yaml` and before `20-run-store-pvc.yaml`, so a
normal `cluster apply` creates the deny before any sandbox workload. If the
profile file is omitted, apply still creates the deny and an empty config. The
operator never relies on a generated default-deny appearing after a workload
has already started.

Profile removal is explicit, because `apply` is create-or-replace and does not
prune:

1. Freeze new submissions through API maintenance mode.
2. Let active runs that use the profile finish or cancel them through the API.
3. Verify no active run or pod uses the profile.
4. Remove the profile from the operator file and apply the new config.
5. Delete the old proxy Deployment, Service, ConfigMap, and proxy NetworkPolicy.
6. Verify the old stack is absent, and branch the runbook for rollback.

Rejected: a mapping-format file (duplicate names collapse), treating presets as
the cluster input (bare hosts and local semantics differ), and automatic
pruning (the apply path has no ownership inventory).

### 3. The trusted proxies and worker egress

Each profile gets a separate proxy pod with the static, token-free
`fabriek-egress` service account. The worker proxy uses the same static
identity. Both run non-root uid 1000, drop all capabilities, disallow privilege
escalation, use a read-only root filesystem, and run with
`seccompProfile: RuntimeDefault`. The policy ConfigMap is mounted read-only.
Neither proxy has a Kubernetes API token or a tenant Secret.

Proxy pods carry `app.kubernetes.io/name` values `fabriek-egress-proxy` or
`fabriek-worker-egress-proxy` plus their profile label where one exists. Step
pods carry only `fabriek.io/egress-profile`; they never carry either proxy name
label. The proxy NetworkPolicy and the per-run policy use the name and profile
labels together, and a generated-resource test asserts no step pod is selected
by a proxy policy.

The proxies are `Recreate`, not RollingUpdate, so a profile change never leaves
two policy versions serving the same Service. Readiness uses an exec loopback
connection inside the container, not a `tcpSocket` probe: a static
default-deny on a CNI that evaluates node-originated probe traffic could
otherwise mark a healthy proxy unready. Apply waits for the rollout and verifies
the pod UID or age changed, rather than treating a pod-template hash change as a
restart.

The worker Deployment receives `HTTP_PROXY`, `HTTPS_PROXY`, `http_proxy`, and
`https_proxy` pointing at `http://fabriek-worker-egress:3128`. Its `NO_PROXY`
and `no_proxy` include `127.0.0.1,localhost`, `fabriek-submission-api`,
`fabriek-submission-api.fabriek-system.svc`, `kubernetes.default.svc`, the
submission API Service IP, and the Kubernetes API Service IP. Apply discovers
those two Service ClusterIPs and generates a worker egress NetworkPolicy that
allows only DNS, the submission API Service IP and port, the Kubernetes API
Service IP and port, and the worker proxy Service. Every other worker egress is
denied, including RFC1918, cluster Service, link-local, and metadata paths. A
client that ignores the proxy variables fails closed instead of bypassing the
proxy. The worker has no RBAC in `fabriek-egress`, so it cannot exec into or
create a proxy pod to use the proxy's identity.

The worker proxy has no hostname allowlist because repository hosts and provider
endpoints vary, but it applies the same public-address filtering and
checked-address connect as the step proxy. A submitted internal `repo_url` or
`base_url` is rejected by the proxy's address filter. Cluster mode passes
`--policy-file` for step profiles and `--allow-public` for the worker proxy.
`--events -` writes JSONL to stdout and keeps only a bounded in-memory list
(1024 events) for local inspection; it never grows with request count. Durable
proxy-log retention is a deployment logging concern, not a run audit stream.
The earlier claim that Kubernetes log collection supplies a complete run audit
is removed; that dependency is recorded as unverified and explicitly out of
scope.

The proxy image follows the existing engine-image policy: a real apply requires
a digest reference and rejects an unpinned reference unless the operator passes
the explicit `--allow-unpinned-engine-image` kind-only flag. The proxy inherits
that one image field, and there is no separate proxy image publication path.

Rejected: a sidecar (per-run lifecycle is not per-profile), a proxy in
`fabriek-system` (it must be isolated from worker exec rights), a proxy in
`fabriek-sandbox` (the worker Role would allow exec into it), and a second image
pipeline.

### 4. API-owned per-run policy

`src/fabriek/cluster/egress.py` adds `RunEgress`, a small application object
that owns policy creation and deletion through the Kubernetes API. `serve_api`
and `SubmissionApi.__init__` accept an optional `RunEgress` or factory.
Loopback tests inject a fake; when a submission has no profile, the fake is
still needed for the per-run isolation policy unless the test explicitly
disables egress ownership. A profile submission with no egress backend returns
503 and creates no row.

`validate_submission` treats the profile as a run-wide property. Every step
that declares `egress` must declare the same single `profile` key; multiple
distinct profiles are rejected. A step with no `egress` inherits the run
profile. The run profile is validated against the operator allowlist. Version
must be exactly `CURRENT_SUBMISSION_VERSION` (2).

The API generates the run id with `uuid4().hex`; a caller-supplied `run_id` is
rejected before any policy is created. This removes the duplicate-id path and
the previous 409 branch. The API calls `RunEgress.ensure_run(run_id, profile)`
before `store.submit_run`, including when `profile` is None. `ensure_run`
creates exactly one policy named `fabriek-run-<hash(run_id)>` in
`fabriek-sandbox`, labeled `fabriek.io/run-id` and
`app.kubernetes.io/managed-by=fabriek-api`. The policy selects that run's step
pods. When a profile is present, egress allows DNS to `kube-system`
`k8s-app=kube-dns` and TCP 3128 to pods in `fabriek-egress` with
`app.kubernetes.io/name=fabriek-egress-proxy` and the matching profile label.
When no profile is present, the policy has empty ingress and egress, so the run
is isolated even without a step proxy. No static per-profile-only rule is
created.

The API tracks the single policy name. Policy creation failure leaves no row; a
store failure deletes that name. API startup reconciles
`app.kubernetes.io/managed-by=fabriek-api` policies against store rows and
deletes an orphan left by a crash between create and submit. If a delete
returns no object, that is success; only 403, 5xx, timeout, or an unexpected
client error keeps the row so retention can retry.

The API delete route deletes the policy before the store row. Retention uses the
API delete path and never deletes a NetworkPolicy directly. The worker,
retention, test-auth identity, and the pre-existing generic control-plane
identities have no NetworkPolicy verbs. `fabriek-control-plane` gets a
namespaced Role/RoleBinding in `fabriek-sandbox` with create, get, list, delete,
and deletecollection only; no update or patch.

The API has a maintenance mode used only for cutover. While enabled it rejects
new `POST /runs` submissions with 503 but continues to serve reads, queue claims,
step/state updates, heartbeats, cancels, and transitions so workers can drain
in-flight runs. It does not stop the API process or hide the run store.

Rejected: the worker as policy owner, lazy policy creation on first step (the
row would exist without an enforceable policy), a union policy of all profiles
(it would widen every run), a static per-profile policy with no run scope (any
pod with the profile label could use it), and scaling the API to zero during
cutover (workers need it to drain).

### 5. Version predicate, v1 read-only, and cutover

`cluster/run_store.py` defines `CURRENT_SUBMISSION_VERSION = 2`. The exact
predicate is `submission_version == 2`; a missing value, 1, or any future value
is not current. `is_legacy_run` returns true for every non-current value, but
the operator retirement marker only accepts absent/version 1 and rejects
version 2 or higher. This makes v1 and unknown/absent rows read-only history.
There are no numeric "below 2" shortcuts.

`RunStore.claim_run` filters to current version before selecting a claimable
row. The API claim route returns HTTP 200 with `{"run": null}` when no current
run is claimable; it never returns a 409 for non-current rows, because a legacy
backlog must not block a worker from claiming current work. The worker checks
the shared version predicate before executing or handling a failure; after the
cutover a v1 row is never claimed, mutated, marked FAILED, or notified by the
v2 worker. During the pre-cutover drain, the still-running v1 worker finishes
its already-leased rows.

The API v1 mutation rules are explicit:
- reads and event/log reads are allowed;
- cancel is allowed only while maintenance mode is active, for the drain;
- `DELETE /runs/<id>` requires `legacy_resources_retired=true`; an unmarked v1
  row cannot be deleted through the public route;
- step, state, heartbeat, and transition mutations reject non-current rows.

`api.validate_submission`, `step_runner.for_run`,
`workers.require_submission_version`, and `submit.py` import the shared
constant. Fanout entries write version 2 with the same constant. Version-1
fixtures are updated to version 2 where they test the current path; legacy tests
keep absent/version 1.

The cutover is ordered so v1 execution is not orphaned:

1. Put the API into maintenance mode. It rejects new submissions but keeps
   serving claims, state, heartbeats, cancels, and reads.
2. Let the old v1 workers finish or cancel every in-flight v1 run; wait for
   every v1 lease to end.
3. Stop the API, workers, and retention CronJob.
4. Inventory every v1 run, pod, PVC, NetworkPolicy, workspace, audit file, log,
   and external state path. Check archive free space first. Archive each run's
   PVC/workspace and remaining pod logs into
   `FABRIEK_CLUSTER_WORKSPACES/legacy-archive/<run_id>/` with a per-run
   manifest and checksums. An unreachable external state path blocks cutover.
5. Delete v1 pods, PVCs, and worker-created NetworkPolicies by run label;
   verify every listed resource is absent. Do not delete the run-data archive.
6. Run the operator-only retirement Job once. It mounts the run-store volume,
   records `legacy_resources_retired=true` for each archived run after archive
   checks and Kubernetes absence, and exits non-zero on any unproved run. The
   API has no route that can set this marker.
7. Apply the v2 manifests, proxy stack, and static default-deny, then start the
   API and v2 worker and verify health.

A v1 row whose archive or resource absence cannot be proved is left unmarked and
blocks cutover. The archive is never removed by retention. v2 rows use the
normal API cleanup path. The old worker-created policies are deleted during
step 5; the verification explicitly lists NetworkPolicies in `fabriek-sandbox`
and `fabriek-egress` and expects only the static deny, proxy policies, per-run
v2 policies, and the worker egress policy.

Rejected: scaling the API to zero before the drain (workers need it), stopping
workers before allowing v1 cancellation (it strands active runs), deleting v1
rows and recreating an empty store (the user requires preservation), and
accepting a v3 row as current (unknown future versions must fail closed).

### 6. Run-scoped profile propagation

The profile is a property of the run, not an independently varying per-step
setting. `validate_submission` requires every step that declares `egress` to
name the same profile; a step with no `egress` inherits that run profile. A run
with no declared profile has no step egress. `StepSpec.egress_profile` is set
from the run profile, and `Runtime.egress_profile` carries the same value for
engine-driven steps.

`Runtime` gains `egress_profile: str | None`. `EngineStepRunner` accepts the run
profile and sets it on the runtime. `_step_sandbox` checks it first: when set,
it does not call `assemble_egress_policy`; it returns no local policy and the
cluster profile is carried separately. This is the cluster bypass that lets a
custom operator profile name such as `llm-gateway` load without being mistaken
for a built-in local preset. Local mode leaves `egress_profile` None and keeps
its existing policy semantics.

`SandboxExecutionRequest` gains `egress_profile`. `_run_command`, `run_agent`,
`_provision_step`, and `SandboxTerminalExecutor` pass it through. The command
worker path uses `StepSpec.egress_profile`; agent, brief, and action paths use
the runtime field. `Sandbox.provision` and `DockerBackend.provision` accept
`egress_profile=None`; Docker ignores it, K8s uses it for the provision pod
label and proxy environment. No local Docker code applies the cluster address
filter.

All step pods in a run receive the run profile label and the standard proxy
environment: `HTTP_PROXY`, `HTTPS_PROXY`, `http_proxy`, `https_proxy` set to
`http://fabriek-egress-<profile>:3128`, and `NO_PROXY` plus lowercase
`no_proxy` set to `127.0.0.1,localhost`. Cluster proxy variables are written
after any submitted step env, so a submitted `HTTP_PROXY` or `NO_PROXY` cannot
override them. A no-profile run has no egress policy allowance and no proxy
environment.

Rejected: applying the local profile resolver to custom cluster names (it
rejects them before execution), passing the profile only to command steps
(agent and action paths would bypass it), per-step profiles that differ within
one run (the API policy cannot enforce two profiles safely), and letting Docker
accept a cluster profile (it has no proxy deployment).

### 7. Cluster-only proxy address filtering and checked connect

`--policy-file` selects per-profile cluster mode and expects one single-profile
target document. `--allow-public` selects the trusted worker-proxy mode and
permits any hostname after the same address checks. In both cluster modes, the
proxy resolves each request hostname at request time, validates every resolved
address as public global unicast, rejects loopback, private, link-local,
multicast, unspecified, metadata, carrier-grade NAT, and documentation ranges,
and rejects transition forms including IPv4-mapped, NAT64, 6to4, and Teredo
addresses. It then connects to the checked address rather than resolving again,
preventing a DNS-rebinding second answer. The allowed hostname and decision are
logged; the existing `EnforcementEvent` has no reason field, so no reason
assertion is made. Tests prove profile A's proxy denies a host that only profile
B allows.

Local `--policy` mode and local `dial_rewrites` are unchanged; loopback and
`host.docker.internal` continue to work exactly as existing tests require. The
step proxy NetworkPolicy allows DNS and dual-stack public egress (`0.0.0.0/0`
and `::/0`) with private, loopback, link-local, cluster Service, and metadata
ranges excluded where the CNI supports ipBlock `except`; the proxy's own
address filter is the authoritative hostname check. The worker proxy has the
same egress shape, and the worker NetworkPolicy allows it only through the
worker proxy Service.

Rejected: applying the filter in both modes (breaks local tests and Docker
integration), trusting the first DNS answer (rebinding), using only an L4 CIDR
policy (cannot express hostname allowlists), and leaving the worker with direct
internet egress (a submitted endpoint could reach cluster or metadata
addresses).

### 8. Test and rollout strategy

All behavior is developed red-green-refactor. Tests cover parser and profile
artifacts, distinct proxy and step selectors, API ownership and orphan
reconciliation, one policy per run including no-profile isolation,
command/agent/brief/action/provision propagation, custom cluster profile end to
end, worker proxy routing and direct-egress denial, v1 non-claim and read-only
behavior, v1 archive/cutover ordering, direct-store retention refusal, local
proxy compatibility, cluster private/NAT64 filtering, and static default-deny
apply order.

The cluster deployment is one atomic rollout after all slices pass. The code
can be reviewed in four slices, but slices 2-4 must not be deployed alone: a v2
API with a v1 worker, or a default-deny without profile proxies, would create a
broken or unsafe window. Apply stages config and proxies first, waits for
readiness, then rolls API and worker, and the cutover uses API maintenance mode
so workers can drain before the processes stop.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify these entries: for every
removed symbol, grep for call sites, tests, docs, manifests, and fixtures
referencing it. This list is a floor, not the set.

- `src/fabriek/cluster/k8s_backend.py`: remove `K8sBackendConfig.egress_cidrs`,
  `internal_ports`, and `egress_allowlist`; `build_network_policy`,
  `ensure_network_policy`, `_apply_step_egress`, `dns_egress_rule`,
  `pod_selector_rule`, CIDR/port helper functions, the NetworkingV1Api client if
  no other user remains, and NetworkPolicy cleanup. Remove
  `build_network_policy` and helper imports/calls across
  `tests/test_k8s_backend.py`, including the known sites at
  `:15,81,97,201,456,464,765`, the CIDR cases at `:251-269`, and the
  NetworkPolicy cleanup assertions at `:639-758`.
- `src/fabriek/cluster/workers.py`: remove raw `StepSpec.egress` class/targets,
  `_egress_policy_from_spec`, worker NetworkPolicy create/update/delete, and
  egress CIDR wiring. Keep the run-scoped profile field and the version gate.
- `src/fabriek/cluster/submit.py`: remove class/targets serialization and the
  old version literals; keep profile-only v2 serialization. Serialize
  `step.egress.profile` directly rather than calling `assemble_egress_policy`.
- `src/fabriek/cluster/run_store.py`, `api.py`, `step_runner.py`, `workers.py`:
  remove version-1 literals, the duplicate caller-id branch, and the 409
  legacy-claim branch.
- `src/fabriek/cluster/test_auth.py`: remove NetworkPolicy verbs; update
  `tests/test_cli_cluster.py` assertions. This is the test-only identity, not a
  deployed control-plane identity.
- `src/fabriek/cluster/manifests/10-rbac.yaml`: remove worker and retention
  NetworkPolicy rules; add the API egress Role/Binding.
- `fabriek/pipeline.yaml`: remove the two preset egress lines.
- `tests/test_k8s_backend.py`: remove NetworkPolicy constructor tests and
  imports; keep pod/PVC/cleanup tests. The mandatory sweep covers further
  symbols the explicit floor misses.
- `tests/test_cluster_retention.py`: retarget the direct-retention deletion
  expectation at `:45-53` to a marked legacy row or assert no deletion; update
  version-1 current fixtures and the old marker expectation; add v2 current and
  v1 read-only cases.
- `src/fabriek/cluster/deploy.py`: remove any generated default-deny claim;
  the static manifest owns it.
- `docs/authoring.md:90-111`: rewrite the cluster paragraph to say cluster
  submissions use operator profiles only; do not remove the local preset
  guidance.
- `src/fabriek/cluster/retention.py`: remove the direct-delete path for current
  version 2 rows; add the refusal from Design 5.
- `tests/test_cluster_egress.py`: the old single-policy/profile-only test
  assumptions are replaced by one policy per run, distinct proxy selectors,
  and worker egress coverage.

## Assumptions

- Verified at `04aaf3e`: `EgressSpec` is at `core/config.py:349-386`; the
  built-in `package-registries` set is 15 bare hosts at
  `engine/presets.py:17-35`.
- Verified at `04aaf3e`: `_step_sandbox` calls `assemble_egress_policy` at
  `engine/stages.py:359-368`; `_provision_step` calls provision without a
  profile at `:371-383`; `_run_command` omits the profile at `:407-445`.
- Verified at `04aaf3e`: `SandboxExecutionRequest` lacks the field at
  `engine/isolation.py:117-138`; `Sandbox.provision` and
  `DockerBackend.provision` accept only env at `:796-800` and `:1051-1053`.
- Verified at `04aaf3e`: local loopback and dial-rewrite tests constrain proxy
  filtering (`tests/test_egress_proxy.py:40,65-66,73,113,237,263,305,399`;
  `tests/test_isolation_integration.py:322-358`).
- Verified at `04aaf3e`: `RunStore.claim_run` has no version filter at
  `cluster/run_store.py:515-543`; `api.py:402-409` returns any non-terminal
  row; the current version checks are at `api.py:133-136`,
  `step_runner.py:110-145`, and `workers.py:119-132`.
- Verified at `04aaf3e`: `run_store.is_legacy_run` uses `!= 1` at `:152-158`;
  `submit.py:203,290` writes version 1; `deploy.py:32-67` sorts manifest files
  and `16-` sorts before `20-`.
- Verified at `04aaf3e`: the worker has no NetworkPolicy-backed egress guard,
  and the worker Role is namespaced only to `fabriek-sandbox`; proxy pods in a
  separate egress namespace therefore cannot be reached by worker exec.
- Verified at `04aaf3e`: current retention fixtures use version 1 at
  `tests/test_cluster_retention.py:26-31,97`; the marker test at `:244-250`
  must invert, and the direct-deletion expectation at `:45-53` must be
  retargeted.
- Verified at `04aaf3e`: the dogfood preset has 15 hosts; the cluster file must
  add `:443` to every host. `docs/authoring.md:90-111` is local authoring
  guidance, not a cluster recommendation.
- Unverified: NetworkPolicy namespaceSelector/podSelector semantics for a
  cross-namespace proxy Service and same-namespace step pods on the target CNI.
  Verification 4 runs the real proxy and a step pod; CoreDNS resolves the
  headless Service, and the kubelet runs the exec readiness probe. If the CNI
  does not resolve the headless Service to a pod IP, the fallback is a pod-IP
  selector or a documented CNI requirement.
- Unverified: every worker HTTP client honors `HTTP_PROXY`/`HTTPS_PROXY`. The
  generated worker NetworkPolicy is the fail-closed backstop: direct egress is
  denied, so a client that ignores the proxy variables fails rather than
  bypasses the filter. Verification 5 tests git clone, LLM base URL, and a
  notification through the worker proxy.
- Unverified: Kubernetes NetworkPolicy ipBlock `except` support for private,
  loopback, link-local, cluster Service, and metadata ranges varies by CNI.
  Verification 5 proves metadata and RFC1918 denial on the pinned kind CNI;
  a CNI without the needed support must supply an equivalent policy mechanism
  or fail verification.
- Unverified: the worker proxy remains usable during API/worker rolling
  updates. Apply recreates it before worker rollout and waits for readiness;
  Verification 3 checks.
- Unverified: the one-off retirement Job can mount the run-store volume with
  the API deployment's fsGroup and SQLite file ownership. Verification 9
  proves the mount and marker update on kind.
- Unverified: the deployment's log collector retains proxy stdout for the
  operator's audit window. The plan does not claim per-run audit provenance
  from the proxy; it records this as a deployment dependency.
- Accepted: the profile set is deployment-wide, so a pipeline author can choose
  any profile the operator publishes. This is the deliberate single-team
  residual risk; per-pipeline/profile binding is out of scope.
- Accepted: the worker proxy permits any public destination after address
  filtering, so a submitted public repo or LLM endpoint can receive the run's
  own credentials. Cluster-internal and metadata destinations are blocked;
  per-host worker allowlisting is out of scope.
- Accepted: DNS tunneling remains possible through the allowed cluster DNS
  rule. The plan narrows it to kube-dns and records it as residual.

## Tests

`tests/test_cluster_egress.py`:
- parses the list-format file, rejects duplicate names, unknown keys, bare
  hosts, IPs/CIDRs, schemes, paths, wildcards, and ports outside 1-65535;
- the tracked `fabriek/egress-profiles.yaml` parses and contains all 15
  `package-registries` hosts with `:443`;
- generates one ConfigMap, Deployment, headless Service, and proxy policy per
  profile in `fabriek-egress`; the ConfigMap contains only that profile's
  single-profile target document; profile target changes change the proxy
  annotation; removed profiles are not silently retained by an apply helper;
- proxy pods carry `app.kubernetes.io/name=fabriek-egress-proxy` plus their
  profile label; step pods do not match the proxy policy selector; profile A's
  proxy denies a host that only profile B allows;
- the worker proxy and its NetworkPolicy are generated; worker policy allows
  only DNS, submission API Service IP/port, Kubernetes API Service IP/port, and
  the worker proxy Service; no direct public, private, metadata, or cluster
  Service egress is allowed;
- staged apply creates `fabriek-egress` and the config before API/worker
  rollout, waits for proxy readiness, and rolls API/worker after dependencies;
- static default-deny sorts before workload manifests and selects sandbox pods;
- API policy names and labels are deterministic; exactly one policy is created
  per run, including a no-profile run with empty ingress and egress; profile
  policy egress targets pods in `fabriek-egress` by name and profile label;
  create/get/list/delete/deletecollection are the only API Role verbs, and no
  worker/retention/test-auth NetworkPolicy verbs remain;
- `RunEgress` creates before the row, rolls back its one created name, treats a
  missing delete object as success, reconciles orphan managed policies at
  start, and keeps the row on 403/5xx/timeout;
- a profile submission without an egress backend returns 503 and creates no row;
- two same-profile runs intentionally share that profile proxy, and two
  different-profile runs cannot use each other's proxy.

`tests/test_submission_api.py`:
- version 2 is required; absent, 1, 3, and unknown versions are rejected;
- a caller-supplied run id is rejected before policy creation; the API supplies
  the run id otherwise;
- a run-level profile is required to be identical across every step that
  declares `egress`; a step with no `egress` inherits it; multiple profiles,
  class, presets, or targets are rejected;
- a profile not in `FABRIEK_EGRESS_PROFILES` is rejected;
- a no-profile submission still creates the per-run isolation policy;
- policy create before row, single-policy creation failure, store failure
  rollback, orphan reconciliation, and delete-before-row order;
- maintenance mode rejects new `POST /runs` with 503 while claim, cancel,
  step/state, heartbeat, and read routes still work;
- an unmarked v1 row cannot be deleted through the public route; cancel is
  allowed only in maintenance mode; step/state/transition reject non-current
  rows; the queue claim returns `{"run": null}`, never 409;
- local loopback fixtures start, with the fake egress owner injected.

`tests/test_workers.py`:
- `claim_run` and the API claim route exclude v1/absent/unknown versions and
  return no run, not 409; a v1 row is not claimed, mutated, failed, or
  notified;
- the worker version check runs before failure handling;
- `StepSpec.egress_profile` is run-scoped and carried to command steps; agent,
  brief, and action steps receive the same runtime profile; provision receives
  it; a no-profile run has none;
- worker env uses the worker proxy with uppercase/lowercase variables and the
  documented NO_PROXY entries; submitted values cannot override them;
- worker paths never call NetworkPolicy create/update/delete;
- cleanup handles only pods, PVCs, and workspace data; no NetworkPolicy calls;
- version 2 fixtures for current paths.

`tests/test_cluster_step_runner.py`:
- `EngineStepRunner` accepts a custom run profile and `_step_sandbox` skips
  `assemble_egress_policy`;
- a custom operator profile name survives submission serialization and the
  worker's committed-pipeline verification without a local unknown-preset
  error;
- a step with no `egress` inherits the run profile; a no-profile run remains
  no-egress;
- version 2 fixtures; missing-state and resumed behavior remain from plan 081.

`tests/test_unit5_config.py`, `tests/test_unit5_pure.py`:
- `EgressSpec.profile` parses; class/presets/targets and profile are mutually
  exclusive; a custom name loads syntactically;
- local built-in profile resolution matches the preset; local unknown profile
  fails at assembly, not at config load.

`tests/test_egress_proxy.py`:
- existing local loopback and dial-rewrite tests stay green;
- `--policy-file` reads a single-profile document and rejects loopback,
  RFC1918, link-local, metadata, NAT64, 6to4, and Teredo addresses, even when
  the hostname is allowlisted;
- profile A's proxy denies a profile-B-only host;
- `--allow-public` allows an approved public host but applies the same address
  filter and checked connect;
- allowed cluster host connects to the checked IP once, not a second DNS
  answer;
- local `--policy` mode still accepts loopback and dial rewrites.

`tests/test_k8s_backend.py`:
- pod metadata includes the profile label and proxy env; submitted
  `HTTP_PROXY`/`NO_PROXY` variants cannot override them;
- `provision` accepts the profile and builds the provision pod label/env;
- `build_network_policy`, `ensure_network_policy`, `_apply_step_egress`,
  `dns_egress_rule`, `pod_selector_rule`, CIDR helpers, and NetworkPolicy
  cleanup are gone; the import and call sites across `:15,81,97,201,456,464,765`,
  the CIDR cases at `:251-269`, and cleanup assertions at `:639-758` are
  removed;
- cleanup only deletes pods and PVCs.

`tests/test_agents.py`:
- `SandboxTerminalExecutor` forwards the run profile to its request.

`tests/test_isolation.py`, `tests/test_isolation_integration.py`:
- `Sandbox.provision` and `DockerBackend.provision` accept the new keyword;
  Docker ignores the profile and never applies cluster filtering;
- the Docker integration still writes an event through the local proxy and
  preserves loopback/dial-rewrite behavior.

`tests/test_cluster_retention.py`:
- current fixtures use version 2; v1/absent rows are read-only and cannot be
  claimed;
- `mark_legacy_resources_retired` accepts absent/version 1, rejects version 2,
  and preserves existing overrides;
- direct-store `apply_retention` refuses current version 2 and leaves the row;
  retarget the old direct-deletion expectation at `:45-53` to a marked legacy
  row or assert no deletion;
- API retention deletes only after cleanup;
- a marked legacy row expires normally; an unmarked legacy row is blocked.

`tests/test_cluster_auth.py`:
- version 2 fixtures; v1 queue claim returns no run, not 409;
- v1 delete requires the retirement marker; v1 cancel is maintenance-only;
  step/state/transition reject non-current rows.

`tests/test_fanout_cluster.py`:
- fake `RunEgress` injection; version 2 payload; profile-only serialization;
  custom non-built-in profile survives submit and committed-pipeline
  verification; missing profile/no backend behavior.

`tests/test_cli_cluster.py`:
- API egress Role and binding; no worker/retention/test-auth NetworkPolicy
  verbs; API/worker profile env and hashes; worker proxy env and generated
  worker egress policy; proxy Recreate and restart verification; staged apply
  order; version 2; explicit `--allow-unpinned-engine-image` kind exception and
  digest rejection on a real apply; maintenance-mode wiring.

## Verification plan

1. Run the focused suites red before implementation and green after:
   `tests/test_cluster_egress.py`, `tests/test_submission_api.py`,
   `tests/test_workers.py`, `tests/test_cluster_step_runner.py`,
   `tests/test_unit5_config.py`, `tests/test_unit5_pure.py`,
   `tests/test_egress_proxy.py`, `tests/test_k8s_backend.py`,
   `tests/test_cluster_retention.py`, `tests/test_cluster_auth.py`,
   `tests/test_fanout_cluster.py`, `tests/test_cli_cluster.py`,
   `tests/test_isolation.py`, `tests/test_isolation_integration.py`, and
   `tests/test_agents.py`.
2. Run the full non-docker suite with the main checkout Python and
   `PYTHONPATH=src`; run the docker-marked suite where Docker is available.
3. Apply a clean kind cluster with
   `cluster apply --allow-unpinned-engine-image --engine-image
   fabriek-engine:test --run-data-storage-class local-path
   --run-data-access-mode ReadWriteOnce --tenant-secret <tenant>=<secret>
   --egress-profile-file fabriek/egress-profiles.yaml`. Verify the stages in
   order: `fabriek-egress` namespace and config, proxy Deployments Ready,
   static default-deny, generated worker egress policy, then API/worker
   rollout. Verify the static deny exists before any workload starts, all
   generated proxy resources and distinct proxy labels exist, no step pod
   matches a proxy policy selector, API/worker/proxy annotations hash the full
   target set, and a target change rolls the API, workers, and affected proxy
   with a new pod UID or age. Run `kubectl rollout status` for each workload.
4. From a step pod using `package-registries`, prove an approved host is
   reachable through `HTTP_PROXY` and a non-approved host is denied with HTTP
   403; direct unapproved egress fails; a private, link-local, metadata, NAT64,
   6to4, or Teredo address is denied even when its hostname is allowlisted; a
   no-profile pod has no external connectivity and no ingress; the headless
   Service resolves to the proxy pod IP (CoreDNS, not the CNI, resolves it) and
   the per-run policy selects it. Prove profile A cannot reach a host allowed
   only by profile B.
5. From the worker, prove a real git clone, LLM request, and notification use
   `fabriek-worker-egress`; prove direct metadata, RFC1918, and cluster Service
   requests fail even when a submitted `repo_url` or `base_url` names them.
   With real ServiceAccount tokens, prove worker, retention, and test-auth
   cannot create/get/list/update/delete/deletecollection NetworkPolicies in
   `fabriek-sandbox` or `fabriek-egress`; prove the worker cannot create or exec
   pods in `fabriek-egress`; prove `fabriek-control-plane` can create and delete
   only through the API role. Verify no old worker-created policies remain.
6. Create two concurrent runs with different profiles and two runs sharing one
   profile. Prove each different-profile run reaches only its own profile proxy,
   that same-profile runs intentionally share one proxy, and that command,
   agent, brief, action, and provision paths all carry the run profile. Prove a
   run with no profile has no egress and another run's pod is unreachable.
7. Submit version 1, version 3, absent version, an old class/targets step, a
   run with two different profiles, an unknown profile, and a caller-supplied
   run id. Prove each is rejected before a row or policy exists. Prove a
   policy-creation failure leaves no run and rolls back its one name, a store
   failure leaves no run, and an orphan managed policy is removed at startup.
   Prove a v1 queue claim returns `{"run": null}`, not 409.
8. In maintenance mode, prove `POST /runs` returns 503 while claim, cancel,
   step/state, heartbeat, and read routes still work. Prove an unmarked v1 row
   cannot be deleted, v1 cancel is maintenance-only, and step/state/transition
   reject non-current rows. After the drain and retirement Job, prove the
   marker is set and the legacy row is retained.
9. Run the one-off retirement Job after stopping the API and verify it mounts
   the run-store volume with the expected ownership/fsGroup, updates only the
   named legacy rows, and exits non-zero on an archived or unproved row. Verify
   the v1 archive manifest/checksums and free-space preflight.
10. Delete a run through the API. Prove the policy is deleted before the row, a
    missing object succeeds, a 403/5xx/timeout keeps the row, retention's next
    pass retries, and retention itself never deletes a NetworkPolicy directly.
    Prove direct-store retention refuses a version 2 row and leaves it.
11. Exercise a real allowed and denied proxy request in both step and worker
    modes, read stdout JSONL, prove hostname/decision only and no token or
    environment values, and prove the retained event list stays at or below
    1024.
12. Run the local dogfood pipeline with `fabriek/pipeline.yaml` and the local
    Docker proxy using the built-in `package-registries` profile; prove local
    behavior matches the prior preset and all existing local egress tests pass.
13. Run `python tools/check_no_em_dash.py`, `git diff --check`, and
    `tests/test_repo_ascii.py`; confirm the profile file, generated manifests,
    and docs are ASCII.
14. Do not commit, push, deploy, reply to review threads, or merge as part of
    this plan. The user decides the next step.

## Out of scope

- Multi-tenant egress cells, per-tenant proxies, tenant/profile binding, and
  cross-tenant admission policy. Single-tenancy is the current deployment
  model; the profile set is deployment-wide by design.
- A per-pipeline profile permission system. The operator profile set is the
  deployment maximum; this residual is documented in Design 1.
- Per-host allowlisting for the worker egress proxy. It permits any public
  destination after address filtering; cluster-internal and metadata
  destinations remain blocked.
- A full multi-tenant control plane, billing, SSO, Entra, or per-tenant network
  policy administration.
- A new proxy implementation. The existing `EgressProxy` is reused with
  `--policy-file`, `--events -`, address filtering, and bounded retention.
- DNS-tunnel prevention. Step pods need DNS to resolve the proxy. The plan
  allows DNS only to kube-dns and records the residual.
- Durable per-run proxy audit. The proxy stdout depends on the deployment log
  collector; this plan does not claim run-audit provenance.
- Per-step same-run pod-to-pod services. The per-run policy has empty ingress.
- Automatic profile pruning. The runbook gives explicit deletion.
- Replacing the local Docker proxy, its event-file startup probe, or its
  supported-host matrix.
- Changing storage, tenant Secret mapping, run-store schema, viz, or the
  `cluster apply` storage inputs.
- Any implementation, commit, push, deployment, or PR review action.

## Sequencing

Four code-reviewable slices. Slices 2-4 must not be deployed independently:
version 2, default-deny, proxy stack, worker egress, API ownership, and
execution propagation land in one cluster rollout after all slices are green.

1. **Contract and proxy entrypoint:** add `EgressSpec.profile`, local built-in
   resolution, the list-format operator parser, single-profile `--policy-file`,
   `--allow-public`, `--events -`, bounded events, cluster-only address
   filtering, and their unit tests. Create `fabriek/egress-profiles.yaml`. Do
   not flip the version.
2. **Version 2 contract:** add `CURRENT_SUBMISSION_VERSION = 2`, update
   `run_store`, API validation, step runner, worker version gate, claim filter,
   submit serialization, retirement markers, direct-store retention guard,
   v1 mutation gates, and all version fixtures. Do not deploy alone.
3. **Control-plane egress ownership:** add the `fabriek-egress` namespace, the
   static default-deny manifest, profile parser/apply renderer, generated
   ConfigMap/Deployment/headless Service/NetworkPolicy sets, the worker egress
   proxy and generated worker egress policy, API `RunEgress` with one policy per
   run, policy create/delete ordering, orphan reconciliation, API egress Role,
   maintenance mode, profile env/hashes, profile file handling, and operator
   docs. Do not deploy alone.
4. **Execution propagation and cutover:** add `Runtime.egress_profile`,
   `SandboxExecutionRequest.egress_profile`, `Sandbox.provision` profile,
   `_step_sandbox` cluster bypass, `_run_command`, `_provision_step`,
   `SandboxTerminalExecutor`, and command/agent/brief/action propagation;
   remove worker NetworkPolicy code; add worker proxy env and NO_PROXY, the v1
   drain/archive/maintenance/retirement-Job procedure, dogfood pipeline edit,
   docs, and full kind verification.

Each slice is TDD. The plan file lives in
`/Users/luke/dev/work/dev-tooling/fanout-unit-6/planning-docs/084-cluster-egress-trust-boundary.md`.
Do not implement from the main checkout. Implementation requires explicit user
approval after this plan.

## Decisions (recorded ready)

1. Single-tenancy remains the deployment model. One tenant per team/deployment
   and one `fabriek-sandbox` namespace are acceptable for this release; tenant,
   owner, and run identifiers remain.
2. A cluster submission has one run-scoped operator profile. Every step that
   declares `egress` must name the same profile; a step with no `egress`
   inherits it. Pipelines cannot supply CIDRs, IPs, wildcards, raw hostnames,
   ports, browser classes, presets, or target lists. Local execution keeps
   class, preset, target, and built-in profile behavior.
3. The operator profile set is deployment-wide and is the deliberate maximum
   any pipeline author can select. Per-pipeline/profile binding is out of scope
   and recorded as residual risk.
4. The existing local `EgressPolicy` and `EgressProxy` are reused. A new
   control-plane parser and proxy manifest renderer wrap them; there is no
   cluster rewrite.
5. Step proxies and the worker proxy live in the static PSA-restricted
   `fabriek-egress` namespace. Proxy pod selectors require their distinct name
   label plus the profile label; step pods never match. The worker has no RBAC
   in `fabriek-egress` and cannot exec into or create a proxy pod.
6. One profile file entry generates one proxy Deployment, headless Service,
   ConfigMap, and proxy NetworkPolicy. The worker proxy and generated worker
   egress policy are always generated. The proxy is separate, token-free,
   non-root, read-only, uses an exec readiness probe, and is `Recreate`.
7. The static default-deny is `16-sandbox-egress-deny.yaml`, sorted before the
   workload manifests. Omitted profile file means empty config, no step proxy
   stack, and every profile submission is rejected. A supplied file requires at
   least one profile and rejects duplicates and malformed targets.
8. The API generates the run id, rejects caller ids, validates one run profile,
   creates exactly one per-run policy before storing the row, including a
   no-profile run with empty ingress and egress, and reconciles orphans at
   startup. It rolls back only the policy it created, deletes before the row,
   and treats a missing object as success; only 403/5xx/timeout keeps the row.
9. The worker, retention, and test-auth have no NetworkPolicy verbs. The API
   control-plane identity gets create/get/list/delete/deletecollection only in
   `fabriek-sandbox`. The worker egress NetworkPolicy allows only DNS, the
   submission API Service, the Kubernetes API Service, and the worker proxy.
10. Version 2 is current. Version 1 and absent/unknown versions are read-only;
   the queue claim excludes them and returns no run, not 409. The retirement
    marker accepts absent/version 1 only. V1 delete requires the marker; v1
    cancel is maintenance-only; step/state/transition reject non-current rows.
11. The cutover enters maintenance mode with the API still serving workers,
    drains v1, stops API/workers/retention, archives every v1 resource and
    external state with capacity and checksum proof, deletes v1 pods/PVCs/
    NetworkPolicies by label, runs the one-off retirement Job, then applies v2.
    No v1 row is deleted or recreated.
12. Profile changes hash the full target set and roll the API, workers, and
    affected proxy; apply stages dependencies first and verifies pod UID/age and
    `rollout status`, not just annotation text.
13. The proxy filters private, loopback, link-local, metadata, CGNAT, NAT64,
    6to4, Teredo, and other non-global addresses only in `--policy-file` and
    `--allow-public` cluster modes, and connects to the checked address. Local
    mode and dial rewrites are unchanged. The worker proxy permits public
    destinations after filtering; per-host worker allowlisting is out of scope.
14. Proxy stdout is the event stream; the in-memory list is bounded at 1024.
    Durable log collection is a deployment dependency, not a claimed per-run
    audit. A real apply rejects an unpinned engine image unless the operator
    passes the explicit kind-only `--allow-unpinned-engine-image` flag.
15. The plan has no implementation, commit, push, deployment, or PR action. No
    finding is closed by a scanner waiver or by claiming the worker is trusted.

## Review findings (recorded ready)

### Round 1

Structure and coverage reviewer `ses_dbe7eb862ffevr8raqOoSd4EA5` found the following. All are applied above.

- Critical - version 2 was not wired through `step_runner`, `run_store`, `api.validate_submission`, `workers.require_submission_version`, and `submit.py`; v2 would be classified legacy. Fixed: a single `CURRENT_SUBMISSION_VERSION = 2` predicate, explicit v1 legacy behavior, Files entries for every version owner, and a v1 drain cutover.
- Critical - the API egress Role omitted `deletecollection`; label-scoped cleanup would 403 and retention would retry forever. Fixed: the Role includes `deletecollection`, and missing-policy deletion is explicitly idempotent.
- Critical - store-failure rollback could delete an existing run's policies when a caller reused a run id. Fixed: the API generates the run id, rejects caller-supplied ids, and tracks only policy names created by that request.
- Important - `SandboxExecutionRequest` lives in `isolation.py`, which was marked read-only. Fixed: `isolation.py`, `stages.py`, and `agents.py` are Modify entries with the full profile propagation path.
- Important - version fixtures in `test_cluster_auth.py` and `test_unit5_config.py` were missing. Fixed: both files and the unit5 pure tests are in Files and Tests.
- Important - proxy egress scope and Service-IP matching were unresolved. Fixed: headless proxy Service, podSelector policy matching, private-address filtering, and checked-address connection.
- Important - proxy rollout was not verified. Fixed: proxy pod-template hash, Recreate strategy, readiness probe, and a real restart check.
- Important - missing-policy delete semantics contradicted each other. Fixed: a missing set is success; only 403/5xx/timeout keeps the row.
- Important - profile-file requiredness and generated namespaces were unspecified. Fixed: the file is optional with explicit empty semantics; the Round 1 location was superseded in Round 3, which moves proxy resources to `fabriek-egress` and keeps profile config in `fabriek-system`.
- Important - digest-pinned proxy validation conflicted with the kind test image. Fixed: the proxy follows the existing engine-image `allowed_unpinned` kind exception and requires a digest in real applies.
- Important - the test-auth Role still had NetworkPolicy verbs. Fixed: test-auth verbs are removed and its tests are updated.
- Important - the Goal and Decision 2 were overbroad against local compatibility. Fixed: all statements are scoped to cluster submissions and local behavior is explicitly preserved.
- Important - the profile-removal order was wrong. Fixed: drain, remove from allowlist, apply, verify no active run, delete the old stack, verify absence.
- Minor - references corrected: browser mapping at `k8s_backend.py:269-270`; deploy substitution at 62-66; manifest set `00,10,15,20,25,30,40,50,60`; cluster production/test line counts; worker has ingress protection; `apply_manifests` is a function; `EgressProxyDeployment` avoids the engine class name; the example profile is illustrative and the dogfood profile copies the full preset; list-format profiles detect duplicates; store tests live in `test_submission_api`; slices have one owner each; worker namespace assertion removed; proxy hash is a pod-template annotation.

Assumptions and blind-spots reviewer `ses_dbe7eb871ffeDhnt3E4dnufDP0` found the following. All are applied above.

- Critical - the profile never reached engine-driven steps. Fixed: `egress_profile` flows through `SandboxExecutionRequest`, `Runtime`, `_step_sandbox`, `_run_command`, `_provision_step`, and `SandboxTerminalExecutor`, with tests for command, agent, brief, and action paths.
- Critical - v2 was classified legacy by `run_store.is_legacy_run`, breaking cleanup and retention. Fixed by the shared version predicate and v1/v2 cleanup tests.
- Critical - `step_runner` was unlisted and required version 1. Fixed: it is a Modify entry and uses the shared current version.
- Critical - duplicate caller run ids could replace or delete another run's policies. Fixed by server-generated ids, caller-id rejection, and request-scoped policy rollback.
- Important - the API Role lacked `deletecollection`. Fixed.
- Important - old worker-created policies and in-flight v1 runs were not drained. Fixed in the version cutover: stop workloads, finish or cancel v1, archive, delete v1 pods/PVCs/policies by label, then mark retirement.
- Important - profile proxy rolling updates could mix policies. Fixed: Recreate, readiness probe, and hash rollout.
- Important - proxy internet egress lacked private/cluster/metadata exclusion. Fixed with DNS resolution, non-global address rejection, and checked-address connection.
- Important - the per-run versus per-profile proxy isolation claim was false. Fixed: tests prove a run can use only its own profile proxy, while runs that share a profile intentionally share that profile proxy.
- Important - the cluster proxy event list was unbounded. Fixed: bounded retained events; stdout still receives every event.
- Important - the example profile was shorter than the built-in package-registries set. Fixed: the example is illustrative and the dogfood profile copies the full preset.
- Important - partial policy creation could leak earlier policies. Fixed: rollback deletes only the names created by that request.
- Important - profile-file requiredness and namespaces were unspecified. Fixed: optional empty semantics and explicit namespaces.
- Important - v2 sequencing was not deployable slice by slice. Fixed: slices 2-4 are code-reviewable but deploy in one atomic cutover after all are green.
- Important - direct-store retention bypassed API/policy cleanup. Fixed: direct mode refuses v2 cluster rows and leaves them.
- Important - local `EgressSpec.profile` resolution had no tests. Fixed: `test_unit5_config.py` and `test_unit5_pure.py` are in Files and Tests.
- Minor - corrected citations, explicit ports only, docs/authoring update, static not generated default-deny wording, DNS rule relocation into `cluster/egress.py`, and the worker namespace assertion.

No reviewer found a route by which a cluster submission can still supply raw egress authority after these changes. A fresh round 2 review pair is required because round 1 had Critical and Important findings.

### Round 2

Structure and coverage reviewer `ses_dbe719cd4ffe1OoksVzThdwWd5` found no
route by which a submitted pipeline can supply raw egress authority, but found
these issues. All are applied above.

- Critical - a custom cluster profile was rejected by
  `assemble_egress_policy` before a pod was created. Fixed: `Runtime.egress_profile`
  makes `_step_sandbox` skip local preset resolution in cluster mode, and the
  custom profile path is tested end to end.
- Important - unconditional private-address filtering broke local loopback and
  dial rewrites. Fixed: filtering is selected only by `--policy-file`; local
  `--policy` and `dial_rewrites` remain unchanged and tested.
- Important - direct-store retention was marked read-only but the v2 refusal
  needs a code change. Fixed: `retention.py` is a Modify entry and
  `apply_retention` refuses current version 2 rows; v1 fixtures and the marker
  test are updated.
- Important - `Sandbox.provision` and `DockerBackend.provision` did not accept a
  profile. Fixed: both signatures gain optional `egress_profile`; Docker ignores
  it, K8s threads it to the provision pod.
- Important - the dogfood profile could not copy a preset because the preset
  has bare hosts. Fixed: tracked `fabriek/egress-profiles.yaml` contains all 15
  hosts with `:443`, and it is parsed by a test.
- Important - rollout verification checked hashes, not restarts. Fixed:
  Verification 3 uses `rollout status` and pod UID/age, and the proxy is
  `Recreate`.
- Minor - line counts, manifest set, citations, static-versus-generated
  default-deny wording, targets/profile wording, test-auth ownership, event
  reason, 409 duplicate-id, and namespace config were corrected or removed as
  listed above.

Assumptions and blind-spots reviewer `ses_dbe719cd1ffe2lOVhJ3kZuWJDK` found
these issues. All are applied above.

- Critical - cluster-only address filtering was described globally and would
  break local loopback and dial rewrites. Fixed by mode-specific filtering and
  local tests.
- Critical - v1 rows could still be claimed and marked FAILED by the worker.
  Fixed: `claim_run` and the API claim route filter to version 2; v1 is
  read-only and never claimed.
- Critical - cutover stopped workers before v1 runs could finish or cancel.
  Fixed: freeze API, drain v1, then stop workers and retention.
- Important - `is_legacy_run` treated future versions as current. Fixed: exact
  `submission_version == 2` predicate; every other version is non-current.
- Important - static default-deny could be applied after workloads. Fixed: the
  manifest is `16-...`, sorted before workloads; the apply-order test and
  cutover order pin it.
- Important - the profile set is deployment-wide, so a pipeline can choose any
  published profile. Fixed: recorded as the accepted deployment maximum.
- Important - the dogfood preset has bare hosts. Fixed: concrete
  `fabriek/egress-profiles.yaml` with explicit `:443`.
- Important - `RunEgress` injection and no-profile behavior were unspecified.
  Fixed: injectable factory, no client for no-profile, 503 for profile without
  backend, fake in loopback tests.
- Important - provision profile propagation crossed an unchanged `Sandbox`
  contract. Fixed: optional profile on the ABC, Docker, K8s, and provision
  tests.
- Important - `ipaddress.is_global` does not reject NAT64/transition addresses.
  Fixed: public-unicast allowlist and transition-address rejection, with tests.
- Important - a tcpSocket readiness probe may be blocked by default-deny. Fixed:
  exec loopback readiness probe.
- Important - stopping new submissions had no mechanism. Fixed: scale API to
  zero or explicit maintenance mode during drain.
- Important - the profile hash was names-only. Fixed: hash the full ordered
  target set and test a target change.
- Important - the v1 archive destination was undefined. Fixed:
  `FABRIEK_CLUSTER_WORKSPACES/legacy-archive/<run_id>/` with manifest and
  checksums, and marker only after Kubernetes absence.
- Important - no assertion removed old v1 NetworkPolicies. Fixed: Verification 5
  inventories `fabriek-sandbox` and expects only static deny, proxy, and v2
  per-run policies.
- Minor - proxy env precedence, IPv6 egress, API Role update/patch, proxy audit
  claim, and citation/fixture drift were corrected or explicitly recorded.

### Round 3

Final round, run against the rebased tree. Structure reviewer
`ses_dbe60c37bffej6rRT5GcG0QIDl` found 1 Critical, 5 Important, and 13 Minor.
Assumptions/blind-spots reviewer `ses_dbe60c379ffeZwPHl67OsYRu7H` found 6
Critical, 7 Important, and 9 Minor. All findings are applied; no fourth round
is allowed by the plan workflow.

Structure findings and dispositions:

- Critical - no proxy pod selector was defined, so the proxy NetworkPolicy
  could select step pods and grant them public egress. Fixed: proxies move to
  `fabriek-egress`, carry distinct `app.kubernetes.io/name` labels plus the
  profile label, and a generated-resource test proves no step pod matches.
- Important - `retention.py` was Read-only while direct-store refusal needed a
  code change. Fixed: it is a Modify entry; `apply_retention` refuses version 2,
  and the old direct-deletion test is retargeted.
- Important - the claim route could not both filter v1 and return 409. Fixed:
  the queue claim excludes non-current rows and returns `{"run": null}`; no
  409 path remains.
- Important - per-step and run-wide profile semantics contradicted each other.
  Fixed: the profile is run-scoped; every declaring step must use the same
  profile, and a step with no `egress` inherits it.
- Important - profile removal deleted the old stack before verifying no run
  used it. Fixed: verify no active run before removal and deletion, then verify
  absence.
- Important - v1 was called read-only while cancel/delete still mutated it.
  Fixed: cancel is maintenance-only; DELETE requires the retirement marker;
  step/state/transition reject non-current rows.
- Minor - obsolete `templates/per-run-namespace.yaml` Read entry removed.
- Minor - line references are now stated as checked at `04aaf3e`; stale
  navigation references were replaced with symbol names where the range moved.
- Minor - `docs/authoring.md` local guidance is kept; only the cluster paragraph
  is rewritten.
- Minor - `dns_egress_rule` and `pod_selector_rule` are in the move/removal
  sweep with their test imports.
- Minor - one-policy wording replaced all partial-policy-set language; the API
  creates exactly one policy per run.
- Minor - control-plane identity wording distinguishes pre-existing Roles from
  the new API egress Role.
- Minor - retention never deletes a NetworkPolicy directly; it still cleans
  pods/PVCs through the API path.
- Minor - duplicate Files entries removed (`test_cluster_egress.py` stays under
  Create; `test_repo_ascii.py` is not a Modify target).
- Minor - Verification numbering and CNI wording corrected: CoreDNS resolves
  the headless Service and the kubelet runs the exec probe; the CNI does not.
- Minor - local `assemble_egress_policy` wording changed to local policy
  semantics unchanged.
- Minor - `tests/test_k8s_backend.py` removal sites now include
  `:15,81,97,201,456,464,765`, `:251-269`, and `:639-758` as a floor for the
  mandatory sweep.
- Minor - the direct-retention test is explicitly retargeted.
- Minor - same-profile and different-profile proxy sharing tests are added.

Assumptions findings and dispositions:

- Critical - the worker still had unrestricted egress and could be pointed at
  internal or metadata endpoints by submitted `repo_url` or `base_url`. Fixed:
  `fabriek-worker-egress` in `fabriek-egress`, worker proxy env/NO_PROXY, and a
  generated worker NetworkPolicy allowing only DNS, the submission API Service,
  the Kubernetes API Service, and the worker proxy. Direct private, cluster, and
  metadata egress is denied; the worker has no RBAC in the proxy namespace.
- Critical - cutover scaled the API to zero before the v1 drain, but workers
  need it. Fixed: API maintenance mode rejects new submissions while serving
  claims, state, heartbeats, cancels, and reads; the API is stopped only after
  the drain.
- Critical - direct-store retention could delete v2 rows without deleting
  policies. Fixed: `retention.py` is Modify, version 2 is refused, and the row is
  left for the API path.
- Critical - a custom operator profile was rejected by step serialization and
  committed-override verification. Fixed: serialize and verify
  `step.egress.profile` directly, with a custom non-built-in profile test
  through submission and worker verification.
- Critical - a real apply did not enforce a digest-pinned engine image. Fixed:
  unpinned images require the explicit kind-only
  `--allow-unpinned-engine-image` flag; a real apply rejects them.
- Critical - v1 read-only was not enforced on delete/cancel/step/state routes
  or the worker failure handler. Fixed: the API mutation gates above, and the
  worker version check runs before execution and failure handling.
- Important - run-level and per-step profile semantics contradicted each other.
  Fixed: run-scoped profile with inherited omissions and no-profile runs.
- Important - the claim queue could not filter and return 409. Fixed: queue
  exclusion with `{"run": null}`.
- Important - a no-profile run had no per-run isolation policy. Fixed: one
  policy per run, with empty ingress and egress when no profile exists.
- Important - the proxy `--policy-file` shape and profile selector were
  undefined. Fixed: one single-profile target document per ConfigMap and an A/B
  proxy test.
- Important - worker pods/exec could enter proxy pods and bypass filtering.
  Fixed: proxies move to `fabriek-egress`; the worker Role exists only in
  `fabriek-sandbox`, and the proxy selector is distinct from step pods.
- Important - generated config ordering and rollout waits had no owner. Fixed:
  staged apply creates config/proxies, waits for readiness, then rolls API and
  worker; `kubectl rollout status` and UID/age checks are required.
- Important - the retirement marker could not run with the API stopped. Fixed:
  a one-off retirement Job mounts the run-store volume; the API is stopped
  after the drain and before the Job.
- Minor - v1 archive capacity is checked before deletion; dual-stack public
  egress is stated; the config hash is canonical profile JSON; duplicate caller
  ids are removed; orphan API policies are reconciled at startup; direct
  retention tests are rewritten; the v1 archive and CNI assumptions are
  recorded as Unverified with verification items.

The final review found no remaining route for a submitted pipeline to supply
raw egress authority. The plan is handed over without a fourth review round.
