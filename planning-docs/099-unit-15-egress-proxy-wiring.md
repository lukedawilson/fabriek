# Unit 15 egress and proxy wiring - Plan

> **Status: APPROVED (Round 3 structure fixes applied)**

**Goal:** Make the Kubernetes egress path enforce the selected profile through the existing Fabriek egress proxy contract, skip proxy resources for a profile with no targets, wait for readiness under the profile Lease, give step and provision Jobs the proxy environment, apply image pull secrets, add the missing RBAC verbs, validate requested egress against the run profile, and prune only when no live reference, run Lease, or unfinished Job remains.

**Size:** Medium. Proxy contract, manifest wiring, readiness, profile validation, prune authority, RBAC, compatibility note, and tests. Lease acquisition, heartbeats, and fencing are plan 097.

**Tech stack:** Python 3.12, `kubernetes` 36.0.3, `apps/v1` Deployment, `networking.k8s.io/v1` NetworkPolicy, the core `fabriek.core.execution.egress_proxy` entrypoint, pytest.

## Evidence

PR #60 review `6280989752` findings 11, 20, 25, 26, and 28, plus the two 099 reviews:

- `manifests.py:312-345` builds the proxy Deployment with no volume mount, env, args, or readiness probe.
- `manifests.py:366-380` creates `fk-proxy-<digest>` with `data.allowlist`, but the Deployment never consumes it.
- `proxy.py:78-79` `health()` returns `True`.
- `profiles.py:134` falls back to `settings.image` when `proxy_image` is unset; a step image may not contain the proxy package.
- `profiles.py:145` reads a per-profile `proxy_image` without calling the digest-pin validator.
- `manifests.job` sets no `HTTP_PROXY`/`HTTPS_PROXY`, while the run NetworkPolicy blocks direct internet.
- `manifests.transfer_pod` and `manifests.proxy_deployment` omit `image_pull_secrets`.
- `security.py:31-40` omits NetworkPolicy `update` and Deployment `delete`.
- `cli.py:141-153` doctor checks neither Deployments nor Services and only `create` for ConfigMaps.
- `profiles.py:167-175` compares engine policy text such as `example.com:443` to a profile name.
- `proxy.py:91-113` lists Deployments and live references, not active Jobs or labelled run Leases.
- `session.py:100` labels the run Lease only `fabriek.io/run`; provision Jobs at `:321-330` have no profile label.
- `session.py:222-226` calls `ensure` for every profile, including the default `deny`.
- `manifests.py:272` special-cases the literal name `deny`.
- `src/fabriek/core/execution/egress_proxy.py:336-353` is the real proxy entrypoint: `--policy`, `--events`, `--host`, `--port`, `--bind-timeout`.
- `src/fabriek/backends/docker/backend.py:497-508` invokes that entrypoint with `--host` and a writable events file.

## Files

**Modify:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/manifests.py` (proxy Deployment command and ConfigMap mount, proxy ingress NetworkPolicy, Job env, provision labels, pull secrets, run NetworkPolicy rule).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/jobs.py` (`JobSpec.inject_proxy`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/proxy.py` (readiness wait, `check_generation`, prune authority, remove `health` and the any-Lease guard).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/profiles.py` (canonical names, required image, policy JSON, target-set validation).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/security.py` (NetworkPolicy `update`, Deployment `delete`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cli.py` (doctor checks, remove unused catalog from prune).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/session.py` (skip proxy path for no-target profiles, readiness logging, provision label).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/settings.py` (`proxy_ready_timeout_seconds`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py` (`get_deployment_status`, `list_services`, `delete_config_map` 404-as-success).
- `src/fabriek/core/execution/egress_proxy.py` (`--policy-file` alternative to `--policy`).
- `plugins/fabriek-kubernetes/README.md` (proxy image requirement, contract, pull secrets).
- `plugins/fabriek-kubernetes/CONCURRENCY.md` (prune authority, no profile NetworkPolicy deletion).
- `tests/support/unit15_fake_gateway.py` (deployment readiness, bare-key selectors, Service listing, permission recording).
- `tests/test_unit15_egress.py`.
- `tests/test_unit15_manifests.py`.
- `tests/test_unit15_cli.py`.
- `tests/test_unit15_settings.py`.
- `tests/test_unit15_session.py`.
- `tests/test_unit15_docs.py`.
- `tests/test_unit15_adoption.py` (target-profile fixture needs a proxy image or `deny`).
- `tests/test_unit15_concurrency_references.py` (target-profile fixture and readiness).
- `tests/test_egress_proxy.py` (policy-file argument).

**Create:**
- `tests/test_unit15_egress_proxy_config.py`.
- `tests/test_unit15_security.py`.
- `tests/test_unit15_proxy_contract.py`.
- `tests/test_unit15_gateway_readiness.py`.

**Read:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/identity.py`.
- `aidlc-docs/construction/unit-15/functional-design/business-rules.md`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/lease.py`.

## Design

1. **Use the existing proxy entrypoint, not a new contract.** Add `--policy-file` to `fabriek.core.execution.egress_proxy` as an alternative to `--policy`. The proxy Deployment sets `command: ["python3", "-m", "fabriek.core.execution.egress_proxy"]` and runs:

   ```text
   python3 -m fabriek.core.execution.egress_proxy
     --policy-file /etc/fabriek-proxy/policy.json
     --events /var/run/fabriek-proxy/events.jsonl
     --host 0.0.0.0
     --port <proxy_port>
   ```

   The image must contain the Fabriek package and its Python runtime. `proxy_image` is required for a profile with targets, must be digest-pinned, and is validated at the top level and on any per-profile override. There is no fallback to `settings.image`. A profile with no targets needs no proxy image.

2. **A profile with no targets has no proxy.** `EgressProfile.requires_proxy` is `bool(targets)`. The synthetic `deny` profile has no targets, `proxy_image` is `None`, and it has no stack digest. `_do_prepare` always calls `ProfileSupervisor.ensure`; when `requires_proxy` is false, `ensure` returns a no-proxy result without acquiring the profile Lease, publishing a reference, activating it, or calling `proxy.ensure`. The session never acquires the profile Lease itself. A no-target prepare emits `proxy_skipped` instead of `proxy_ready`. `RunSupervisor` starts the reference heartbeat only after a reference is activated, so the `deny` path starts no reference heartbeat and cannot mark `reference_lost`. `manifests.network_policy` adds the proxy egress rule only when targets exist. This keeps the default `deny` configuration working without a Deployment or proxy image.

3. **Canonical profile names.** `EgressProfileCatalog.from_settings` requires every profile name to be a valid DNS-1123 label of at most 63 characters and lowercase. Names are unique after settings resolution; duplicate YAML keys are a loader concern and cannot be distinguished after `_as_mapping` has collapsed them, so the plan records last-wins as the loader behavior rather than claiming rejection. It rejects `browser` as a reserved name with a `BackendConfigurationError` that names the unsupported policy, and rejects a user-defined `deny` with targets. A step-level `browser` request fails with the same clear message instead of being parsed as a host. The canonical name is used unchanged in `fabriek.io/profile` on run references, step Jobs, provision Jobs, the run Lease, and prune checks. The run Lease carries `fabriek.io/run` plus `fabriek.io/profile=<run profile>`; the profile Lease carries `fabriek.io/profile` and `fabriek.io/role=profile-lease` but no `fabriek.io/run`, so it cannot self-match. Prune selects run Leases by both keys. Proxy stack resources keep `fabriek.io/profile=<digest>` for the selector and add `fabriek.io/profile-name=<canonical name>` for discovery. No profile-name normalization is performed.

4. **Proxy configuration delivery.** `proxy_config_map` stores `policy.json` with exactly `{"class": "allowlist", "targets": [{"host": <host>, "port": <port>}, ...]}` from `EgressProfile.render_policy()`, using the same `policy_to_json` shape the core parser at `egress_proxy.py:325-333` consumes. `proxy_deployment` mounts the ConfigMap at `/etc/fabriek-proxy` read-only and an `emptyDir` at `/var/run/fabriek-proxy` for the events file. The Deployment carries the profile digest and canonical name; the digest already includes the target set, so no separate target-hash label is added. The read-only root filesystem remains; the emptyDir is the writable path. A proxy ingress NetworkPolicy selects `fabriek.io/role=egress-proxy` and allows ingress from namespace pods on `proxy_port`; it does not restrict proxy egress, so the proxy can still reach allowed targets when the namespace has default-deny ingress. Event files are ephemeral and are not harvested in this plan.

5. **Readiness under the profile Lease.** Add `ClusterGateway.get_deployment_status(namespace, name) -> DeploymentStatus | None` with `generation`, `observed_generation`, `ready_replicas`, `available_replicas`, and `updated_replicas`. A 404 returns `None`, and readiness treats `None` as not ready yet rather than raising. `EgressProxyInstaller.check_generation(profile, reference)` is defined here: it lists live references for `profile.name`, reads each `profileGeneration`, and raises `BackendConfigurationError` if any live reference's generation differs from `profile.digest`; a matching generation returns None. `ProfileSupervisor.ensure` calls `reference.set_generation(profile.digest)` after `proxy.ensure` and before `check_generation`, then calls `check_generation` before `reference.activate`; a 409 from `set_generation` is retried as `ReferenceConflictError`. It waits until `observed_generation >= generation`, `updated_replicas >= 1`, and `available_replicas >= 1`, under the profile Lease from plan 097. Requiring `updated_replicas` prevents an old ready ReplicaSet from satisfying readiness after a template-only change. The wait uses `settings.proxy_ready_timeout_seconds` (default 120) and raises `BackendTimeoutError` on expiry. `_do_prepare` logs `proxy_ready` only after the wait and only for a profile with targets. `health()` is removed.

6. **Proxy environment on step and provision Jobs.** When `StepEgress.inject_proxy` is true, `manifests.job` sets `HTTP_PROXY`, `HTTPS_PROXY`, `http_proxy`, and `https_proxy` to `http://fk-proxy-<digest>.<namespace>.svc:<proxy_port>` and `NO_PROXY`/`no_proxy` to `localhost,127.0.0.1,::1,.svc,.cluster.local`. `JobSpec` gains `inject_proxy: bool = False`; `session._do_execute` and `_do_provision` set it from `StepEgress.inject_proxy`. Provision Jobs use the same result and receive the same environment only when `inject_proxy` is true; they always carry the canonical run profile label. The env is keyed off `StepEgress.inject_proxy`, not the step's profile name. A step that declares `deny` receives no proxy env but still carries the canonical run profile label on its Job, so prune sees it; it remains in the run pod set and can reach the run proxy if it sets the env itself. The run profile is the only enforced egress boundary; step-level egress is declaration validation, not per-step enforcement. No direct egress is enabled.

7. **Image pull secrets.** `job`, `transfer_pod`, and `proxy_deployment` apply `settings.image_pull_secrets`. README states that one list must cover the step, transfer, and proxy images.

8. **RBAC and doctor.** `security.py` adds `update` for NetworkPolicies and `delete` for Deployments. `doctor` checks NetworkPolicy `create` and `update`, Deployment `create`, `update`, and `delete`, Service `create` and `update`, and ConfigMap `create` and `update`, prints the resource and verb for each check, and fails when a target profile has no digest-pinned proxy image. The fake gateway records permission checks so the test can assert the exact verbs.

9. **Request validation against the run profile.** `resolve_for_request` returns `StepEgress(profile, inject_proxy)`. It parses `request.egress` as comma-separated `host[:port]`, lowercases hosts, and checks each requested target against the run profile: an exact `host:port` match, or `host` with any port when the profile target has no port, is a valid narrower request; a profile target with a port does not subsume a different port. `deny`, empty, and None return the run profile with `inject_proxy=False`; a valid subset returns the run profile with `inject_proxy=True`. Any target outside the run profile, any other profile name, and `browser` raise `BackendConfigurationError`. The step Job always carries the canonical run profile label, so prune's unfinished-Job check sees it; `inject_proxy=False` only suppresses the proxy env. Step-level validation is a declaration check; the run profile remains the enforced boundary. `browser` remains unsupported on this backend until the engine-side preflight and plugin profile model support it; the core proxy already supports the browser class, but this plugin does not expose it. The plan records that limitation in Out of scope.

10. **Prune authority.** `prune` lists ConfigMaps selected by `fabriek.io/role=egress-proxy`, Services selected by `fabriek.io/role=egress-proxy`, and Deployments selected by `fabriek.io/role=egress-proxy`, groups all three by `fabriek.io/profile-name`, and treats each digest-specific stack name `fk-proxy-<digest>` as a separate candidate. It never merges two digests for one profile name; a profile target or image change creates a new digest and the old digest is a separate candidate until its own resources are gone. `prune_egress` constructs `ProfileSupervisor` with the `EgressProxyInstaller`, settings, the gateway factory, and `run_fence=None`; it no longer needs a catalog. For each candidate it opens plan 097's `ProfileSupervisor.hold(profile_label)` context, which acquires the profile Lease with a fresh holder and starts a `LeaseHeartbeat`. The handle exposes `assert_live()`, which checks the profile Lease holder and expiry; prune calls it before each delete. Inside the Lease it rechecks three conditions: no live run reference for the profile, no run Lease that `lease_live` reports unexpired selected by `fabriek.io/run` and `fabriek.io/profile=<canonical name>` (the profile Lease has no `fabriek.io/run`, so it cannot self-match), and no unfinished Job. A Job counts only when it carries the candidate's `fabriek.io/profile` label. If any unfinished Job in the namespace carries `fabriek.io/run` but no `fabriek.io/profile` label, prune preserves all stacks and logs a warning, because an older provision Job cannot be attributed safely. It deletes the actual discovered resource names for that candidate, not names recomputed from the digest; a resource whose `fabriek.io/profile` digest differs from its `fabriek.io/profile-name` stack is skipped with a warning rather than deleted. It deletes only when all three are absent, in the order ConfigMap, Service, Deployment; every delete, including `delete_config_map` and `delete_service`, treats 404 as success so a partial stack can finish. A profile with no targets has no stack and is not a candidate. A stack resource without `fabriek.io/profile-name` is skipped with a warning rather than deleted. `cli.prune_egress` takes only the profile Lease, never a run Lease, does not call `load_verified`, and no longer constructs the unused catalog. A prune acquire timeout while a profile ensure is holding the Lease is a retryable `BackendTimeoutError`; it deletes nothing.

11. **Compatibility.** `settings_hash` already includes the top-level `proxy_image` unconditionally, and now includes a per-profile override after digest validation. Adding a top-level image therefore changes the hash for every preserved run in that config, including `deny` runs that need no proxy; adding or changing a per-profile override also changes it. This plugin is pre-release. The README upgrade note tells operators to export or abandon every preserved run with the old config before the change; reset is not a recovery path for an unexported run because it requires a recorded export or abandonment and otherwise loses the workspace. If the config has already changed, the operator must restore the old config or delete the ledger and preserved PVCs with data loss. The plugin does not silently accept a mismatched ledger.

12. **Rejected alternatives.**
    - A new `--config`/`FABRIEK_PROXY_*` contract was rejected because no proxy in the repo implements it.
    - Falling back to `settings.image` was rejected because a step image is not required to contain the proxy package.
    - Requiring a proxy Deployment for `deny` was rejected because the default configuration must prepare with no proxy.
    - Normalizing profile names was rejected because it conflates two distinct profiles; canonical validation rejects the ambiguity instead.
    - Using the profile Lease as the run-Lease selector was rejected because the profile Lease would match itself and make prune a no-op.

## Concurrency model

Prune adds one synchronization step: it acquires the candidate profile Lease through plan 097's `ProfileSupervisor.hold` and keeps a `LeaseHeartbeat` alive while it rechecks references, run Leases, and Jobs. This adds a prune holder but no new lock type; the profile Lease is the same one used by ensure. Plan 097's `LeaseContention` model proves profile ensure serialization; it does not model the prune recheck of references, run Leases, and Jobs. That recheck is unit-tested, including a Lease expiry during prune. `TLA+: PASS via plan 097 LeaseContention (4,677,367 generated, 597,100 distinct, depth 27).`

## Dead code to remove

- `profiles.py` `proxy_image = settings.proxy_image or settings.image` fallback.
- `manifests.py` literal `deny` special case, the `allowlist` ConfigMap key, and any unpinned proxy `command`.
- `proxy.py` `health() -> True`.
- `proxy.py` any-Lease guard.
- `proxy.py` prune authority that ignores active Jobs and run-Lease labels.
- `manifests.py` proxy Deployment without volume, env, args, or pull secrets.
- `security.py` RBAC missing `update` and `delete`.
- `cli.py` doctor create-only checks and the unused catalog in `prune_egress`.
- The `profile NetworkPolicy` deletion wording in `CONCURRENCY.md`; there is no per-profile NetworkPolicy.

Mandatory sweep: scan `egress/`, `manifests.py`, `security.py`, `cli.py`, `session.py`, `cluster/gateway.py`, and tests for `proxy_image`, `health`, `list_leases`, `allowlist`, `NetworkPolicy`, `Deployment`, `image_pull_secrets`, and `prune_egress`.

## Assumptions

- Verified: the only in-repo proxy entrypoint takes `--policy`, `--events`, `--host`, `--port`, `--bind-timeout`, and `--dial-rewrites` (default `{}`); it binds loopback by default and requires a writable events path.
- Verified: the proxy Deployment has no volume, env, args, or readiness probe; `health()` returns `True`; `proxy_image` falls back to the step image; step and provision Jobs have no proxy env; transfer and proxy pods omit pull secrets; RBAC omits the two verbs.
- Verified: `settings_hash` includes the top-level `proxy_image`, but not `egress_profiles`; a per-profile override must be added to the hash only when set. `load_verified` refuses a differing hash.
- Verified: `proxy.py:91-113` lists only Deployments and all Leases; `delete_config_map` does not treat 404 as success; `cli.py:304-317` constructs the catalog in `prune_egress`.
- Verified: `LeaseGuard` has no internal renewal and the default duration is 30s; prune must hold a `LeaseHeartbeat` from plan 097.
- Verified: `manifests.job` receives the resolved step profile from `session.py:355-362`; the run NetworkPolicy allows every run pod to reach the proxy, so step egress is not an enforcement boundary.
- Unverified: the operator's `proxy_image` contains the Fabriek package and can run the entrypoint. The local contract test runs the entrypoint from the checkout; the kind probe is conditional. If the image is unavailable, the plan records the risk explicitly.
- Unverified: the Deployment readiness fields are populated as expected by the Kubernetes API. A real gateway test with a stubbed client and the kind probe cover the shape.
- Accepted: `browser` fails at the first execute on this backend; engine-side preflight is out of scope.

## Tests

- `tests/test_egress_proxy.py`: `--policy-file` and `--policy` are mutually exclusive; the file path loads the same policy; the `--events` path is written.
- `tests/test_unit15_proxy_contract.py`: `check_generation` accepts a matching generation and raises on a live reference with a different generation; reserve a free port, run the core entrypoint in a subprocess with `--policy-file`, `--host 0.0.0.0`, `--port <free>`, and a temp events file; assert an allowed host connects and a denied host is rejected. No container image is required.
- `tests/test_unit15_egress_proxy_config.py`: ConfigMap has `policy.json` with the exact `policy_to_json` shape; the rendered bytes round-trip through the core `policy_from_json`; Deployment `command` is the pinned `python3 -m fabriek.core.execution.egress_proxy`, mounts the ConfigMap and events emptyDir; args and `tcpSocket.port=proxy_port` are present; the proxy ingress NetworkPolicy selects the proxy pods and allows the proxy port; a target profile without a proxy image is rejected with a message naming the profile and `proxy_image`; a mutable per-profile image is rejected; a proxy image different from the step image is used; a no-target profile renders no Deployment, no proxy env, and no proxy egress rule.
- `tests/test_unit15_manifests.py`: step Job proxy env and `NO_PROXY`; provision Job proxy env and canonical profile label; a `deny` Job has no proxy env but keeps the run profile label; a no-target profile adds no proxy egress rule; transfer and proxy pods have pull secrets; the manifests fixtures split into a target profile and an image-less `deny` profile, and the `deny` fixture is never passed to `proxy_deployment`.
- `tests/test_unit15_docs.py`: README documents the required proxy image, pull-secret list, upgrade note, and `proxy_ready_timeout_seconds`; CONCURRENCY documents the prune authority and no profile NetworkPolicy deletion.
- `tests/test_unit15_security.py`: NetworkPolicy `update`; Deployment `delete`.
- `tests/test_unit15_cli.py`: doctor prints and checks NetworkPolicy create/update, Deployment create/update/delete, Service create/update, and ConfigMap create/update; a target profile without a proxy image fails doctor; prune does not construct the catalog and takes only the profile Lease.
- `tests/test_unit15_session.py`: ensure waits for readiness; `proxy_ready` only after readiness; a readiness timeout fails prepare; a `deny` profile prepares without a proxy Lease, reference, or Deployment and emits `proxy_skipped`; a target profile with no proxy image fails at `provider.open` with zero Leases, ConfigMaps, and Deployments; fixtures in session, adoption, CLI, egress, and concurrency references configure a digest-pinned proxy image. The session gateway factory returns one shared fake gateway or shared fake state, so the profile heartbeat and the session see the same Lease and resources.
- `tests/test_unit15_egress.py`: request matrix `example.com:443`, `deny`, empty, None, an exact subset, a port-subsumed host, a comma-joined multi-target request `a:443,b:443`, a bare host under a port-constrained profile, and an outside target; a no-egress step under a target profile is accepted, gets no proxy env, and still carries the run profile label; canonical and invalid profile names, user `deny` with targets, and `browser` fail with clear messages.
- `tests/test_unit15_settings.py`: `settings_hash` includes a per-profile `proxy_image` only when set; an unchanged config keeps its hash; changing the override changes the hash; adding a top-level image changes a `deny` run's hash; an existing override now changes the hash.
- `tests/test_unit15_gateway_readiness.py`: `get_deployment_status` maps generation, observed generation, ready, available, and updated replicas; a 404 returns None and is not ready; a stale generation is not ready; a stale ReplicaSet with `updated_replicas = 0` and `ready_replicas = 1` is not ready; a real-gateway test with a stubbed client covers the status shape.
- `tests/test_unit15_concurrency_references.py`: target-profile fixture updated; prune preserves a live reference, an unexpired run Lease, and an unfinished Job; the held profile Lease does not self-match; a run Lease labelled with `fabriek.io/run` but no profile label is still protected by the bare key; an expired run Lease does not block prune; a concurrent publisher cannot be deleted; a partial stack with only ConfigMap or Service is discovered through the three listers and deleted; `delete_config_map` and `delete_service` treat 404 as success; a two-digest stack for one profile name is handled as two candidates and deletes the discovered names; a stack with `profile-name` but no digest is skipped with a warning; a stack without `profile-name` is skipped with a warning; a Lease expiry during prune makes `handle.assert_live()` raise before the next delete; an unfinished Job with no profile label preserves all stacks.
- Kind probe when available: proxy starts, becomes ready, an allowed target connects, a denied target fails, an event file is written, and prune preserves a live Job.

## Verification plan

1. Focused pytest on egress, manifests, security, CLI, session, gateway readiness, settings, `tests/test_unit15_concurrency_references.py`, `tests/test_egress_proxy.py`, and the proxy contract.
2. Full non-Docker suite.
3. ASCII, no em dash, and `git diff --check`.
4. Source scan for the removed fallbacks and guards.
5. Run the core proxy entrypoint locally with the rendered policy and assert allow and deny.
6. TLC on plan 097's `LeaseContention` model after the 097 revision; record the result in 097.
7. Kind probe for readiness, allow, deny, and prune when a cluster is available.

## Out of scope

- Lease acquisition, heartbeats, and fencing (plan 097).
- Export and transfer safety (plan 098).
- Building or publishing a proxy image.
- Engine-side preflight for `browser` and plugin profile-model support. The core proxy supports the browser class, but this backend does not expose it.
- Harvesting proxy event files.
- Per-step egress enforcement and per-step NetworkPolicies; the run profile is the only enforced boundary.
- Changing the public `fabriek.plugin` contract.

## Sequencing

1. Implement plan 097 first for the profile Lease, heartbeats, gateway factory, fence, and prune-holder helper.
2. Implement plan 098 on top of 097 for export/transfer safety and the session export fence.
3. Implement plan 099 on top of 097 and 098: core proxy `--policy-file`, profile validation, no-target path, manifests, readiness, env, pull secrets, RBAC, doctor, validation, prune. Rebase its `session.py` and `test_unit15_session.py` changes on the 098 export path.
4. Run the focused and full tests, the local proxy contract test, the kind probe, and TLC on plan 097's model; record the TLC result in 097.
5. Hand over.
6. Do not merge without explicit instruction.

## Decisions (recorded ready)

1. The proxy uses the existing core entrypoint with a new `--policy-file` alternative.
2. A target-bearing profile requires an explicit digest-pinned proxy image; per-profile overrides are validated.
3. A no-target profile has no proxy Deployment, no profile Lease, no reference, and no proxy env. `_do_prepare` always calls `ProfileSupervisor.ensure`; the session never owns the profile Lease.
4. Profile names are canonical DNS-1123 labels and are used unchanged in labels.
5. The proxy Deployment mounts `policy.json` in the core `policy_to_json` shape and a writable events emptyDir, and has a TCP readiness probe.
6. Readiness requires the current Deployment generation, at least one updated replica, and at least one available replica, under the profile Lease.
7. Step and provision Jobs receive the proxy env; provision Jobs receive the profile label.
8. Step, transfer, and proxy pods receive `image_pull_secrets`.
9. RBAC includes NetworkPolicy `update` and Deployment `delete`; doctor checks and reports every required verb.
10. Requested egress is validated as a subset of the run profile; `deny`, empty, and None are always accepted and inject no proxy env; `browser` is rejected with a clear reserved-policy message.
11. Prune acquires the profile Lease through `ProfileSupervisor.hold(profile_label)`, uses `ProfileLeaseHandle.assert_live()` before each delete, discovers ConfigMaps, Services, and Deployments, and checks live references, unexpired run Leases selected by `fabriek.io/run` plus `fabriek.io/profile`, and unfinished Jobs by canonical profile label. It never takes a run Lease. The run Lease carries the run profile label; the profile Lease does not carry `fabriek.io/run`.
12. Existing target-profile ledgers require an explicit export or abandonment with the old config before `proxy_image` changes `settings_hash`; reset is not a recovery path for an unexported run.
13. The run profile is the only enforced egress boundary; step-level egress is declaration validation and is not enforced per step.
14. Prune's reference/Lease/Job recheck is unit-tested, not modeled by 097's `LeaseContention`; the model covers ensure serialization only.
15. `EgressProxyInstaller.check_generation` rejects a generation change under a live reference and is called by 097's `ProfileSupervisor.ensure` before activation.
15. `settings_hash` includes the top-level `proxy_image` unconditionally and a per-profile override after validation; adding either changes the hash for affected runs, including `deny` runs for the top-level image. The upgrade note covers export or abandonment with the old config.

## Review findings (recorded ready)

### Round 1 assumptions review

4 Critical, 11 Important, 8 Minor. Resolutions:

- C1 default `deny` cannot prepare: resolved by Design 2; `deny` has no proxy and skips the proxy path. Test `deny` prepare added.
- C2 proxy contract has no artifact and contradicts the in-repo proxy: resolved by Design 1 and the core `--policy-file` change; the contract test runs the real entrypoint. The image remains operator-supplied and is documented.
- C3 no canonical profile label and prune misses live Jobs: resolved by Design 3 and Design 10; canonical validation, one label value, bare `fabriek.io/run` selector, unfinished-Job definition.
- C4 mandatory `proxy_image` breaks stored recovery state: resolved by Design 11 and the README upgrade note; this is pre-release and the old ledger must be exported or abandoned with the old config before the change; reset is not a recovery path for an unexported run.
- I1 readiness signal absent from gateway and fake: resolved by Design 5 and Files; `get_deployment_status`, fake readiness, and `test_unit15_gateway_readiness.py` added.
- I2 099 depends on 097 and the readiness wait exceeds the profile Lease: resolved by Sequencing; 097's profile heartbeat and profile Lease cover the wait, and the wait is under that Lease.
- I3 doctor misses deployment/service/configmap verbs and proxy image: resolved by Design 8.
- I4 existing target-profile fixtures break: resolved by Files adding adoption and concurrency-reference tests.
- I5 no deterministic prune test: resolved by Tests; fake-driven prune matrix added.
- I6 string equality and no-egress steps: resolved by Design 9; subset comparison and `deny` acceptance.
- I7 `browser` remains engine-sent: resolved by Out of scope; the failure point is documented and the engine-side preflight is explicitly excluded.
- I8 per-profile image bypasses digest validation: resolved by Design 1 and Design 3.
- I9 provision Job proxy env and label not wired: resolved by Design 6 and Files.
- I10 `prune_egress` validates an unused catalog: resolved by Design 10; the call is removed.
- I11 prune selector self-matches the profile Lease: resolved by Design 10; the bare `fabriek.io/run` key excludes the profile Lease.
- Minor: evidence line for the ConfigMap corrected to `:366-380`; `health` removed; DRAFT markers removed at handover; README and CONCURRENCY updated; `image_pull_secrets` covers all three images; no-target `network_policy.py` decision added; reserved names validated; browser rationale corrected to a product limitation; event-path security context documented.

### Round 1 structure review

3 Critical, 15 Important, 10 Minor. Resolutions:

- C1 proxy contract matches no repo proxy: resolved by Design 1 and the core `--policy-file` change.
- C2 removing the fallback breaks default `deny`: resolved by Design 2.
- C3 prune selector matches the profile Lease: resolved by Design 10.
- I1 readiness not in gateway and gateway missing from Files: resolved by Design 5 and Files.
- I2 fake gateway lacks selectors and readiness: resolved by Files and Design 10.
- I3 no deterministic prune test and existing prune tests not listed: resolved by Tests and Files.
- I4 existing target-profile tests not listed: resolved by Files.
- I5 per-profile image bypasses digest pin: resolved by Design 1.
- I6 prune profile Lease interface underspecified: resolved by Design 10 and plan 097's `LeaseGuard`/`new_holder` interface.
- I7 readiness deadline has no setting: resolved by Design 5 and `settings.proxy_ready_timeout_seconds`.
- I8 `prune_egress` unused catalog: resolved by Design 10.
- I9 two test files listed Modify but absent: resolved by Files; both are Create.
- I10 positive branches untested: resolved by Tests; proxy image differs from step image, no-target no Deployment, deny no env.
- I11 active Job uses `status.active`: resolved by Design 10; unfinished means neither succeeded nor failed.
- I12 label spaces inconsistent: resolved by Design 3 and Design 10; canonical names only.
- I13 doctor test cannot prove verbs: resolved by Design 8; fake records checks and doctor prints verbs.
- I14 request wire format not pinned: resolved by Design 9; comma split, lowercase, set comparison.
- I15 kind probe lacks deny and enforcement: resolved by Tests and Verification; allowed and denied targets.
- Minor: citations corrected; `health` removed; CONCURRENCY prune wording updated; README proxy-image prerequisite added; `network_policy.py` decision added; browser rationale corrected; reserved names enforced; security context and writable events path documented; 097 TLA gate added to Sequencing and Verification; prune candidate discovery now covers ConfigMaps, Services, and Deployments, and every delete treats 404 as success.

### Round 2 assumptions review

3 Critical, 11 Important, 11 Minor. Resolutions:

- C1 per-step `deny`/subset is not enforceable with one per-run proxy: resolved by Design 6 and Design 9; the run profile is the only enforced boundary, a deny step gets no proxy env but is not isolated, and the Tests add a no-egress-step case. Per-step proxy policy or NetworkPolicy is explicitly out of scope.
- C2 prune holds the profile Lease without a heartbeat: resolved by Design 10; prune uses plan 097's `ProfileSupervisor.hold` and keeps a `LeaseHeartbeat` for the whole candidate operation. A Lease-expiry-during-prune test is added.
- C3 `prune_egress` run-Lease acquisition conflicts with the bare run-key check: resolved by Design 10 and plan 097 Design 10; prune takes only the profile Lease and never a run Lease. A self-match test is added.
- I1 per-profile `proxy_image` is not in `settings_hash`: resolved by Design 11; the hash includes a per-profile image only when set, and the upgrade order is export/abandon with the old config. Reset is not a recovery path for an unexported run.
- I2 missing-proxy-image failure point is not pinned: resolved by Design 1 and Design 2; validation is in `EgressProfileCatalog.from_settings` during session construction, and a test asserts `provider.open` fails with zero resources.
- I3 prune misses partial stacks and a missing ConfigMap aborts it: resolved by Design 10; prune discovers all three resource kinds and every delete treats 404 as success.
- I4 run-Lease expiry filter is unspecified: resolved by Design 10 and plan 097's public `lease_live`; expired Leases do not block prune, and the wording is corrected to a run Lease with `fabriek.io/run` but no profile label.
- I5 doctor misses the two new verbs: resolved by Design 8; doctor checks NetworkPolicy `update` and Deployment `delete` explicitly.
- I6 TLA claim overstates prune coverage: resolved by the Concurrency model; 097 proves ensure serialization, prune's recheck is unit-tested, and prune adds a holder but no new lock type.
- I7 policy JSON shape is not pinned: resolved by Design 4; `render_policy` uses `policy_to_json` and the config test round-trips through `policy_from_json`.
- I8 readiness can pass on an old ready ReplicaSet: resolved by Design 5; readiness requires `updated_replicas >= 1` and `available_replicas >= 1`, with a stale-ReplicaSet test.
- I9 tests miss validation, failure-before-resource, prune concurrency, config round-trip, and real gateway status: resolved by the Tests additions.
- I10 existing target-profile fixtures are not all updated: resolved by Files and Tests; `test_unit15_session.py`, `test_unit15_adoption.py`, `test_unit15_cli.py`, `test_unit15_egress.py`, and `test_unit15_concurrency_references.py` are listed, and the manifests deny helper is updated.
- I11 `browser` rejection message is unclear: resolved by Design 3; the catalog and step parser raise a reserved-policy message, with a test.
- Minor: `proxy_image` is `str | None` and deny has no digest; deny emits `proxy_skipped`; the unneeded target-hash label is removed; the proxy container has no env assertion; the `health` citation is `proxy.py:77-78`; a prune acquire timeout while ensure holds the Lease is a retryable `BackendTimeoutError`; docs tests cover the proxy image, pull secrets, and upgrade note; the run Lease carries only `fabriek.io/run`; a stack without `fabriek.io/profile-name` is skipped with a warning; the kind probe writes and checks an event file.

### Round 2 structure review

3 Critical, 15 Important, 10 Minor. Resolutions:

- C1 TLA evidence does not cover prune: resolved by the Concurrency model and Design 10. Prune uses the existing profile Lease, whose mutual exclusion is modeled by 097's `LeaseContention`; 099 adds a prune holder, not a new lock type. The reference/run-Lease/Job recheck is not modeled and is unit-tested. No new TLA model is claimed for the recheck.
- I1 `render_policy()` shape is not pinned: resolved by Design 4; the ConfigMap carries the exact `policy_to_json` object shape and a config test round-trips it through `policy_from_json`.
- I2 request validation is set equality rather than subset, and no-egress semantics are undefined: resolved by Design 6 and Design 9; `StepEgress(profile, inject_proxy)` returns the run profile with a bool, port subsumption is explicit, the Job keeps the run profile label, and a deny step only suppresses env.
- I3 doctor misses the two new verbs: resolved by Design 8; NetworkPolicy `update` and Deployment `delete` are checked and printed.
- I4 prune helper/heartbeat/fence unspecified: resolved by Design 10 and plan 097 Design 7; `ProfileSupervisor.hold(profile, fence)` owns the profile Lease, starts a heartbeat, fences, yields, stops, and releases.
- I5 sequencing contradicts 097/098: resolved by Sequencing; the order is 097, then 098, then 099, and 099 rebases its session changes on 098.
- I6 prune partial stacks and missing ConfigMap abort: resolved by Design 10; prune discovers ConfigMaps, Services, and Deployments, dedupes by profile, and every delete treats 404 as success.
- I7 validation and canonical-name tests missing: resolved by the Tests additions for canonical/invalid names, user `deny` with targets, `browser`, subset/port-subsumed targets, no-egress step, and the no-target NetworkPolicy rule.
- Minor: the `egress/network_policy.py` file entry was removed because the rule is rendered by `manifests.network_policy`; `proxy_image` is `str | None`; the undefined target-hash label was removed; the contract test reserves a free port and asserts `tcpSocket.port=proxy_port`; `--dial-rewrites` is documented at its default; the browser rationale now says the core proxy supports the class and the plugin does not expose it; all five target-profile fixture files and the manifests deny helper are named; the no-target NetworkPolicy test is added; `proxy_ready_timeout_seconds` is in the README/docs test; the compatibility note says export or abandon with the old config, not reset after the hash change.

### Round 3 structure review

4 Critical, 7 Important, 12 Minor. Resolutions:

- C1 Service-only stack not discoverable: `ClusterGateway.list_services` and the fake Service lister are in Files; Design 10 selects all three resource kinds with `fabriek.io/role=egress-proxy`; the partial-stack test covers a Service-only stack.
- C2 `delete_config_map` 404 aborts prune: Design 10 and the gateway Files entry make `delete_config_map` and `delete_service` treat 404 as success; the partial-stack tests cover both.
- C3 `ProfileSupervisor.hold` was not constructible: 097 now defines `hold(profile_label)` returning a `ProfileLeaseHandle` with `assert_live()`; prune passes no run fence and no `EgressProfile`; `assert_live()` is called before each delete and is covered by the expiry test.
- C4 session/profile ownership conflict: Design 2 now says `_do_prepare` always calls `ProfileSupervisor.ensure`; a no-target profile returns without the profile Lease, reference, or `proxy.ensure`. The session never acquires the profile Lease. 097's single-owner test remains valid.
- I1 two digests under one profile name: Design 10 treats each `fk-proxy-<digest>` as a separate candidate and never merges digests; the two-digest test is added.
- I2 provision Job proxy env unconditional: Design 6 keys the env off `StepEgress.inject_proxy`; a `deny` provision Job has no proxy env and keeps the run profile label.
- I3 `deny` starts a reference heartbeat: Design 2 and 097 start the reference heartbeat only after activation; the `deny` path starts none.
- I4 `check_generation` unowned: Design 5 assigns `EgressProxyInstaller.check_generation(profile, reference)` to 099; 097 calls it before activation; the profile-Lease test asserts the order.
- I5 `settings_hash` compatibility untested: `tests/test_unit15_settings.py` is in Files and Tests; it covers unchanged, added, and changed per-profile images.
- I6 stale Round 3 placeholder: status and this section are updated; Sequencing says hand over, not re-review.
- I7 `tests/test_unit15_gateway.py` was unowned: 097 creates it; 099 consumes it.
- Minor: docs tests added to Tests; per-step enforcement added to Out of scope; `proxy.py` and `policy_from_json` citations corrected; duplicate `tests/test_unit15_egress.py` entry removed; Round 1 C4 no longer says reset; focused verification includes `test_unit15_concurrency_references.py` and `test_egress_proxy.py`; Sequencing includes TLC; duplicate profile-key limitation recorded; ConfigMap listing uses the role selector; unfinished unlabeled Jobs preserve all stacks; manifests deny fixture split; `deny` literal and `allowlist` key added to Dead code.
