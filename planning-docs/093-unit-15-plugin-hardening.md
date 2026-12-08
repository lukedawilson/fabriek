# Unit 15 Kubernetes plugin hardening - Plan

> **Status: COMPLETED**

**Goal:** Make the staging Kubernetes/AKS backend plugin complete a real AKS prepare, execute, and export safely, and close every distinct defect in PR #47 review 6236853925 without changing the public `fabriek.plugin` contract.

**Size:** Large. Five coupled subsystems and a real cluster proof, but the provider/session architecture and public plugin boundary stay.

**Tech stack:** Python 3.12, `fabriek.plugin` only, `kubernetes==36.0.3`, AKS 1.36 with Azure Network Policy Manager, kind with Calico, pytest and Hypothesis.

## Evidence

PR #47 review 6236853925 has 44 comments and about 30 distinct findings. Unit tests are green, but no real AKS prepare has completed.

- E2E failure: `WorkspaceTransfer.seed` calls `gateway.exec_stream`; the transfer pod exec WebSocket closes, Kubernetes raises `ApiException(status=0, reason="Connection to remote host was lost")`, and the client masks it with `AttributeError: 'NoneType' object has no attribute 'decode'`.
- Gateway: `cluster/gateway.py:367-387` reads all stdin, decodes tar bytes as UTF-8, sends one text frame, ignores the timeout, and returns `client.returncode or 0`. `PodState` at `:71-80` has no readiness flag and treats Succeeded/Failed as running. `ClusterGateway` at `:105` has no secret read, NetworkPolicy list, Deployment readiness, or request timeout.
- Egress: `profile_digest` at `egress/profiles.py:98` returns 64 characters. `manifests.py:213`, `:257`, and `:295` use it as a Kubernetes label and selector, exceeding 63 characters.
- Egress: `proxy_config_map` writes a newline target list; `proxy_deployment` has no command, args, env, volume mount, pull secret, or readiness wait. The proxy never receives its policy. Core `src/fabriek/core/execution/egress_proxy.py` accepts `--policy` JSON, not `--policy-file`; `--events` is a writable path, not stdout.
- Egress: `_parse_target` at `egress/profiles.py:54` rejects loopback, link-local, metadata, cluster suffixes, NAT64, 6to4, and Teredo, but accepts private, multicast, unspecified, and other non-global literals. DNS names can still resolve to internal addresses.
- Egress: `EgressProxyInstaller.prune` at `egress/proxy.py:42` catches every deletion error and still reports the resource removed. `OperatorCli.prune_egress` at `cli.py:201` protects only the current catalog, not profiles referenced by live runs. `_apply` treats 409 as success and never updates an existing proxy.
- Jobs: `_resolve_pod` at `execution/jobs.py:92` falls back to the first pod matching a role selector, so a later execution can read an earlier Job's pod or a Pending pod. `_collect` at `:169` swallows the whole-pump log timeout and returns empty output. `_finish` at `:179` returns unredacted collected lines as `BackendResult.stdout`.
- Jobs: `run` at `execution/jobs.py:208` creates the Job before `mark_workspace_changed` and `on_job_started`. `cancel_active` at `:283` does nothing if cancellation arrives before `_active` is set. `attach` at `:245` resolves a pod before it is cancellable and cannot restore redactions because the execution Secret is not recorded. `ClusterGateway.delete_job` at `gateway.py:119` does not wait for pods.
- Workspace: `open_seed_stream` at `workspace/archive.py:152` builds a complete uncompressed tar in `io.BytesIO`. `_filter_tar` at `:113` loses `member.mode`. `open_seed_stream` resolves symlink paths at `:163` instead of handling the link.
- Workspace: `ExportMirror._stage` at `workspace/export.py:87` drops symlinks and hard links, `_write_atomic` at `:116` creates 0600 files and never restores modes, and `apply` at `:60` never deletes files absent from the export archive. `_validate` at `:33-47` does not reject symlink ancestors. `WorkspaceTransfer.export` at `transfer.py:94-118` buffers the full tar and copies it again.
- Workspace: `WorkspaceTransfer._create_pod` leaks the transfer pod when `_await_pod` fails, and `_delete_pod` at `:69-73` swallows deletion failure without waiting. Consecutive exports can collide on the fixed transfer pod name.
- Recovery and cleanup: `RecoveryLedger.acquire_scope` at `recovery.py:104` is a non-atomic check-then-write and has no in-process guard. `OrphanReaper.reap` at `:150` ignores `orphan_seconds`, has no API timeout, and can delete the NetworkPolicy and PVC after Job or pod deletion failed. `CleanupCoordinator.execute` at `cleanup.py:81` has the same ordering risk and ignores `cleanup_seconds`.
- CLI: `cli.py:227` constructs `OperatorCli` without a client factory, so a real `--config` invocation fails with `no Kubernetes client factory is configured`. `export_workspace` at `:145` and `abandon_workspace` at `:166` do not hold the recovery scope. Preserved-run settings are not recorded in the ledger, so a different `--config` can export the wrong path.
- README: the example at `plugins/fabriek-kubernetes/README.md:60-61` selects `egress_profile` but does not declare `proxy_image`.
- Kind spike: `aidlc-docs/construction/unit-15/infrastructure-design/infrastructure-design.md:72,74` records that the spike did not test transfer or proxy application behavior and used hand-built policies, not the plugin manifests.

## Files

**Create:**
- `tests/test_unit15_kind_e2e.py` (opt-in kind test that applies generated manifests and a proxy, skipped unless `FABRIEK_UNIT15_KIND=1`).
- `tests/test_unit15_aks_e2e.py` (opt-in real AKS test with a temporary repo and a profile-with-targets run, skipped unless `FABRIEK_UNIT15_AKS=1`).

**Modify:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py` (pod readiness, job-name data, secret reads, NetworkPolicy list, Deployment readiness, request timeout, binary chunked exec, definite exit code).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/errors.py` (private `BackendStreamError(BackendExecutionError)`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/profiles.py` (label-sized digest, private/non-global validation, DNS safety).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/proxy.py` (readiness wait, desired-state update, live-reference prune, deletion truth).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/manifests.py` (profile label, proxy ConfigMap JSON, proxy command/env/emptyDir/pull secrets/readiness, proxy egress except CIDRs, Job proxy env, network policy labels).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/jobs.py` (pod resolution, log timing, redaction, ledger-before-create, reservation and adopted cancellation, pod wait, proxy env, close race).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/logs.py` (redacted collected lines, per-line idle, stream failure propagation).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/archive.py` (streaming temp file, symlink entries, mode mask, baseline inventory).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/export.py` (symlink ancestors, hard links, baseline deletion, mode allowlist, disk-backed staging, truncated archive rejection).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/transfer.py` (pod cleanup on readiness failure, typed stream error, readiness wait, bounded binary streaming, unique pod name, deletion wait).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/recovery.py` (atomic scope lock, in-process guard, orphan deadline, API timeout, settings in ledger).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cleanup.py` (ordered teardown, stop before isolation/storage on workload failure, cleanup deadline).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cli.py` (real client factory, maintenance scope lock, recorded settings, live-reference prune, bounded maintenance commands).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/session.py` (preflight permissions, export completion, close serialization, adopted secret).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/settings.py` (pod start timeout, log EOF grace, proxy readiness timeout, cleanup and API timeouts).
- `plugins/fabriek-kubernetes/README.md` (operator-safe e2e, `proxy_image`, maintenance behavior, proxy image contract).
- `tests/support/unit15_fake_gateway.py` (job-name labels, Pending/NotReady pods, binary exec and failures, secret reads, NetworkPolicy listing, Deployment readiness, async deletion).
- `tests/support/unit15_helpers.py` (new settings and ledger fixtures).
- `tests/support/unit15_kind_harness.py` (kind cluster and Calico lifecycle, image loading, restricted namespace, kubeconfig).
- `tests/test_unit15_egress_profiles.py`, `tests/test_unit15_egress_resources.py`, `tests/test_unit15_jobs.py`, `tests/test_unit15_logs.py`, `tests/test_unit15_archive.py`, `tests/test_unit15_export.py`, `tests/test_unit15_transfer.py`, `tests/test_unit15_recovery_cleanup.py`, `tests/test_unit15_cli.py`, `tests/test_unit15_session.py`, `tests/test_unit15_manifests.py`, `tests/test_unit15_docs.py`, `tests/test_unit15_settings.py`, `tests/test_unit15_gateway.py`.

**Delete:** none.

**Read (context only):** `src/fabriek/core/execution/egress_proxy.py`, `docs/plugin-api.md`, `aidlc-docs/construction/unit-15/infrastructure-design/infrastructure-design.md`.

## Design

1. **One profile label value.** Add `EgressProfile.label_value`, returning `digest[:32]`. Use it in every `fabriek.io/profile` label and selector, and in prune. Keep names at `digest[:12]`. Never put the 64-character digest in a Kubernetes label.

2. **Proxy configuration is real, replaceable, and ready.** Render canonical JSON in the ConfigMap: `{"class": "allowlist", "targets": [{"host": "host", "port": 443}]}`. Mount it read-only at `/etc/fabriek-egress/policy.json`. Add an emptyDir at `/var/run/fabriek` and run `/bin/sh -c 'exec python3 -m fabriek.core.execution.egress_proxy --policy "$FABRIEK_EGRESS_POLICY" --events /var/run/fabriek/events.jsonl --host 0.0.0.0 --port "$PROXY_PORT"'`. `FABRIEK_EGRESS_POLICY` is the ConfigMap JSON through `valueFrom.configMapKeyRef`; `PROXY_PORT` is the profile port. Add `ManifestRenderer.proxy_network_policy` selecting `fabriek.io/role=egress-proxy` and `fabriek.io/profile=<label_value>`, with DNS plus the internal-range egress below. Add the rendered policy to `EgressProxyHandle`, apply it in `ensure` before the Deployment, delete it in `prune`, and fake it. Add `imagePullSecrets`, a readiness probe, and a Deployment availability wait before `ensure` returns. The proxy image contract is pinned in README and tested: it contains `/bin/sh`, python3, and the `fabriek.core.execution.egress_proxy` entrypoint; a `python3 -m ... --help` probe runs in kind. Add `replace_config_map`, `replace_service`, and `replace_deployment` to `ClusterGateway`; `ensure` uses replace-or-create and never treats a 409 as success. `apply_network_policy` updates an existing per-run policy when the profile changes, and the kind test asserts a removed target is denied after the profile is narrowed.

2a. **Proxy environment contract.** `session.execute` passes the selected `EgressProfile` into `StepJobRunner` and `JobSpec`. `ManifestRenderer.job` adds explicit container env after `envFrom`: `HTTP_PROXY`, `HTTPS_PROXY`, `http_proxy`, and `https_proxy` set to `http://fk-proxy-<label[:12]>:<proxy_port>`, plus `NO_PROXY` and `no_proxy` set to `127.0.0.1,localhost,.svc,.cluster.local`. Step and provision Jobs use the same renderer. A caller-supplied proxy key is overridden by the explicit plugin value. A run with no profile gets none of these keys.

3. **Proxy egress excludes internal and transition ranges.** The proxy NetworkPolicy egress allows DNS to kube-dns, then `0.0.0.0/0` with `except` for 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.88.99.0/24, 192.168.0.0/16, 224.0.0.0/4, and 240.0.0.0/4, plus IPv6 `::/0` with except `::/128`, `::1/128`, `::ffff:0:0/96`, `64:ff9b::/96`, `100::/64`, `2001::/32`, `2002::/16`, `fc00::/7`, `fe80::/10`, and `ff00::/8`. This blocks IPv4, NAT64, 6to4, Teredo, IPv4-mapped, multicast, and IPv6 internal addresses even when the proxy resolves a public name. DNS exfiltration through kube-dns remains an accepted residual risk documented in README.

4. **Private literals are rejected.** In `_parse_target`, after parsing an IP literal, reject `is_private`, `is_multicast`, `is_unspecified`, and `not is_global`. DNS names remain allowed but cannot end in `.local`, `.internal`, `.svc`, or `.cluster.local`; the proxy NetworkPolicy enforces the address boundary. Tests cover private IPv4, IPv6, multicast, unspecified, public acceptance, and a DNS name resolving to loopback in the kind test.

5. **Exact pod selection for execution.** Never select an execution or log pod by role. The Job manifest carries the Job name; `_resolve_pod` selects only a pod whose `job-name` label equals the created Job, waits for Running and Ready, and continues until the Job deadline or a configured `pod_start_timeout`. If the Job is terminal and no pod exists, return an explicit log-unavailable failure. Role selectors remain valid for cleanup listing.

6. **Logs are truthful and bounded per line.** Remove the whole-pump `wait_for`; enforce `log_idle_seconds` per line. On EOF, poll the Job for terminal within `log_eof_grace_seconds` before failing. A pump that fails or ends before terminal state raises `BackendStreamError`. `collected` keeps only redacted lines; `_finish` returns redacted stdout. A terminal Job with zero log lines returns empty stdout. Redaction values are restored on `attach`.

7. **Ledger is dirty, settings-bound, and secret-aware.** In `run`, call `mark_workspace_changed()` then `on_job_started()` then create the Job. If either ledger write fails, abort before create. Before adopt or reap, `_validate_recorded_settings(entry, settings)` must compare namespace, workspace path, mount path, transfer image, and egress profile; any mismatch is refused, and adopt uses `entry.namespace`. `LedgerEntry` gains `execution_secret`; write it before create, load it in `_adopt`, and pass it to `attach`, `get_secret`, and log redaction before the pump starts. In `attach`, register the adopted Job name, Secret, and pod placeholder in `_active` before awaiting pod resolution. A failed create clears the reservation. `ClusterGateway.delete_job` waits for pods with the Job owner label to disappear, bounded by cleanup settings, and surfaces failure. `ClusterGateway.delete_pod` treats 404 as already deleted; `CleanupCoordinator` deletes Jobs first, then re-lists pods for the remaining roles.

8. **Workspace archive is streamed, owned, link-safe, and mode-safe.** `open_seed_stream` returns an `ArchiveStream` that owns a temporary file and unlinks it in `close()`; `WorkspaceTransfer.seed` and `session.prepare` call `close()` in `finally` after success or failure. Commit archives use the same `ArchiveStream`, not `bytes`. Use `lstat`; store symlinks as symlink entries after reading the target, rejecting targets outside the workspace or inside excluded paths. Map common 0664/0775 modes to 0644/0755, preserve a mode allowlist (0600, 0644, 0700, 0755), strip setuid/setgid/sticky, and reject other modes loudly. The transfer writes the stream in bounded binary chunks; no `data.decode`.

9. **Export is a complete, baseline-aware, atomic mirror.** `ExportArchive.stream` is spooled to a temp file. `_stage` records paths, modes, and content digests, not file bytes; `apply` copies from disk with bounded buffers. `ExportArchive.complete` is true only with a definite exit code and a valid tar end-of-archive. Persist a seed/first-export baseline inventory with path, mode, and content digest in the ledger. After a complete successful transfer, delete only baseline-known paths absent remotely under declared write paths, and skip and report a path whose local digest or mode changed; leave unknown local files alone. Recreate safe symlinks and hard links; fail explicitly if a hard-link target is unavailable. Resolve every write target and existing ancestor; reject a symlink ancestor outside the workspace or into an excluded path, and apply write/exclusion checks to the resolved destination. Restore only allowlisted modes. Validate and stage the complete new mirror before any replaced file is touched, then swap declared write paths or fail before writing; a failed or truncated export leaves no partial mirror and does not mark completion.

10. **Transfer pod lifetime and exec are exact.** `_create_pod` uses `try/finally` to delete the pod when readiness or exec fails. `_await_pod` waits for Running and Ready. `_delete_pod` waits for disappearance within `cleanup_seconds`, surfaces failure, and preserves the original exec error with deletion context. Use a unique transfer pod name per operation or wait before recreate. `gateway.exec_stream(binary=True)` writes stdin in 32 KiB chunks, enforces one monotonic total deadline from `transfer_seconds`, interleaves stdin writes with stdout/stderr reads, and never appends `\x04` to binary data. It catches `ApiException(status=0)`, `WebSocketConnectionClosedException`, `TypeError`, `KeyError`, `IndexError`, and `AttributeError` from the pinned client as one private `BackendStreamError` naming the pod, the first command token or a redacted command, and the cause. It requires a definite return code; `None` is a failure. `tests/test_unit15_gateway.py` monkeypatches `kubernetes.stream.stream` for binary read/write, chunk size, deadline, None return code, and no decode.

11. **Recovery and cleanup are ordered and bounded.** `acquire_scope` uses a persistent POSIX advisory lock (`fcntl.flock`) on a lock file plus a process-local set; the OS releases the lock on process exit and the file is never unlinked (superseded by the unit-15 review hardening plan). The ledger records namespace, workspace mount path, transfer image, execution Secret, and settings needed to export a preserved run. `OrphanReaper` honors `orphan_seconds`, passes a request timeout to every gateway call, and stops before NetworkPolicy and PVC deletion if Job or pod deletion failed. `CleanupCoordinator` does the same and enforces one overall `cleanup_seconds` deadline across deletes and passes `min(remaining, per_call_cap)` to each call. The PVC is preserved after a failed prepare, a failed workload teardown, or a failed export. Explicit abandonment authorizes deletion only after the ordered teardown succeeds; a failed teardown preserves the PVC and keeps the ledger, and the command must not report success.

12. **CLI is usable, permissioned, and holds the scope.** `cli.main` constructs `KubernetesClientFactory` and passes `client_factory=KubernetesClientFactory()` into `OperatorCli`; `_resolve` keeps constructing `CredentialResolver`. `export_workspace` and `abandon_workspace` acquire the recovery scope before loading the ledger and hold it through cleanup, refuse if a live process or active Job owns the scope, and release in `finally`. Use the ledger's recorded namespace, mount path, transfer image, and Secret; refuse on mismatch. `prune_egress` builds the active set from `NetworkPolicyState` profile values in `spec.egress[].to[].podSelector.matchLabels` plus the catalog, replaces stale proxy resources, and reports a resource removed only after get/list confirms the Deployment, Service, and ConfigMap are absent. Add get/list by role for Service and ConfigMap; poll to 404 within `cleanup_seconds`. Preflight permissions are one shared list covering: get secrets; list NetworkPolicies; get/list Jobs and pods; create pods/exec; get pods/log; patch PVCs; get/list Deployments, Services, and ConfigMaps; and the required delete verbs. `doctor` uses the same list.

13. **Bounded, honest completion.** Keep the staging package and public plugin contract. Do not add a new abstraction layer, public API version, entry-point discovery, or Kubernetes code in core. The plan is COMPLETED when all five slices land, the PR #47 review is closed, the kind manifest/proxy test passes, and the real AKS e2e passes with seed, execute, logs, export, a binary file, a profile-with-targets run, and run-resource cleanup. Moving the staging package to the private repository is a post-loop handoff, not a completion condition.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify these entries.

- The role-only execution pod fallback in `execution/jobs.py` `_resolve_pod`.
- The newline target list in `manifests.py` `proxy_config_map`.
- The catalog-only active set in `cli.py` `prune_egress`.
- The non-atomic lock check in `recovery.py` `acquire_scope`.
- The swallow-and-continue paths in `EgressProxyInstaller.prune`, `WorkspaceTransfer._delete_pod`, and `CleanupCoordinator.execute`.
- The whole-pump `wait_for` in `execution/jobs.py` `_collect`.
- The `_prepare_failed` PVC delete in `session.py`.
- Symlink-following archive and export helpers that resolve link targets instead of handling links.
- Any test that asserts an empty successful result after a log timeout, a role-selected pod, or a truncated export.

## Assumptions

- Verified: the staging package is not in the Fabriek wheel; root package discovery is `where = ["src"]`. Checked against `pyproject.toml`.
- Verified: `ClusterGateway` is the boundary at `cluster/gateway.py:105`; `KubernetesClusterGateway` at `:188`; `KubernetesClientFactory` at `:151`; fakes live in `tests/support/unit15_fake_gateway.py`.
- Verified: the plugin imports only `fabriek.plugin`, stdlib, its own package, and `kubernetes`.
- Verified: `profile_digest` is 64 characters and Kubernetes labels cap at 63. Checked against `egress/profiles.py:98` and `manifests.py`.
- Verified: `--events` in core `egress_proxy.py` is a filesystem path, not stdout. Checked at `src/fabriek/core/execution/egress_proxy.py:341-351`.
- Unverified: the operator proxy image provides `/bin/sh`, python3, and the `fabriek.core.execution.egress_proxy` entrypoint. README pins the image contract and `doctor` validates the digest pin; a failing image is a configuration error.
- Unverified: Azure Network Policy Manager and Calico enforce the exact per-run and proxy policies. The kind test and real AKS e2e resolve this.
- Unverified: the transfer pod exec failure is fixed by binary chunking and readiness alone. The real AKS e2e must complete a multi-MiB binary seed before the plan is done.

## Tests

- `test_unit15_egress_profiles.py`: 32-character label values; private, multicast, unspecified, non-global literals rejected; public literal accepted; DNS suffix rejection.
- `test_unit15_egress_resources.py`: NetworkPolicy, proxy NetworkPolicy, ConfigMap, Service, and Deployment share a valid label; ConfigMap JSON is canonical; proxy Deployment mounts the ConfigMap and emptyDir, passes policy and event path through `/bin/sh`, has pull secrets and readiness; proxy egress except all IPv4/IPv6 internal and transition ranges; `ensure` replaces an existing stack, waits for available, and does not emit ready on failure; a stale proxy is updated; a narrowed profile removes a target.
- `test_unit15_manifests.py`: step and provision Jobs get explicit proxy env after `envFrom`; caller proxy keys are rejected or overridden; no profile means no proxy env; proxy egress CIDRs.
- `test_unit15_jobs.py`: pod selection by Job name only with two same-role Jobs; Pending pod waits; terminal Job without a pod fails; log idle and EOF race; redacted stdout; ledger dirty before create from a prior exported state; cancel before pod resolution deletes the reserved Job; adopted Job cancels while pod unresolved; adopted Job restores redactions from the recorded Secret; `delete_job` waits; close during execute cancels, waits, and preserves; resumed session with mismatched namespace, mount path, transfer image, or profile is refused.
- `test_unit15_logs.py`: redaction applies to events and collected output; pump error and idle timeout surface; healthy long stream succeeds; terminal Job zero lines returns empty stdout.
- `test_unit15_archive.py`: streamed temp file is owned and unlinked by `ArchiveStream.close()` after success and after exec failure; symlink entry preserved; escaping symlink rejected; modes allowlisted; special bits stripped; baseline inventory carries digest and mode.
- `test_unit15_export.py`: safe symlink and hard link recreated; symlink ancestor and escape rejected; truncated tar and None exit code preserve PVC and ledger; local extra under a write path survives; seeded deleted file removed; locally modified seeded file survives and is reported; modes allowlisted; excluded path and `.git` unchanged; large archive disk-backed; injected write failure leaves the pre-existing mirror unchanged; no partial mirror on failure.
- `test_unit15_transfer.py`: transfer pod deleted on readiness and exec failure; deletion waits and surfaces failure without masking the exec error; unique names for consecutive exports; typed `BackendStreamError`; multi-MiB binary round trip; binary stdin not decoded; 32 KiB chunks; total deadline.
- `test_unit15_recovery_cleanup.py`: flock barrier with two contenders; killed-holder reacquisition; a leftover lock file grants nothing; `orphan_seconds`; API timeout; workload failure stops before NetworkPolicy and PVC; cleanup deadline; prune protects live profile; recorded settings.
- `test_unit15_cli.py`: real client factory; documented `--config` path reaches Kubernetes; maintenance acquires and releases the scope; refuses held scope or active Job; recorded settings mismatch refused; abandon deletes after successful teardown and preserves PVC/ledger after failed Job deletion; prune uses live NetworkPolicy spec profiles; Service/ConfigMap deletion truth; deletion failure not reported removed; exact preflight verb set.
- `test_unit15_session.py`: preflight derives all required verbs; export completion requires a complete archive; close cancels and waits; prepare failure preserves the PVC; typed stream error survives; resumed session refuses recorded-settings mismatch; adopted Secret redactions are applied.
- `test_unit15_docs.py`: README declares `proxy_image` and the proxy image contract; README documents abandonment semantics and the DNS residual.
- `test_unit15_settings.py`: `pod_start_timeout`, `log_eof_grace_seconds`, proxy readiness, cleanup, and API timeout defaults parse, reject non-positive values, and are overridable.
- `test_unit15_gateway.py`: binary chunked exec, total deadline, interleaved stdin/stdout, None return code, WebSocket exception class, no decode, and 404 delete semantics.
- `test_unit15_kind_e2e.py`: use `tests/support/unit15_kind_harness.py` to create kind with Calico, install a restricted namespace, load step/transfer/proxy images, and apply generated NetworkPolicy, proxy ConfigMap, Service, Deployment, and proxy NetworkPolicy plus a client pod; DNS works, proxy Service allow works, direct off-profile egress denied; DNS-rebinding name to loopback and NAT64/6to4/IPv4-mapped metadata denied; binary seed round trip; profile narrowing removes a target.
- `test_unit15_aks_e2e.py`: opt-in with `FABRIEK_UNIT15_AKS_KUBECONFIG`, namespace, storage class, step/transfer/proxy images; 8 MiB incompressible binary with SHA-256 inside the Job and after export; two LogEvents with increasing sequence and command order; a seeded file Job deletes and local export removes; a local extra under a write path survives; `egress prune` removes Deployment/Service/ConfigMap/NetworkPolicy; off-profile public IP and metadata egress fail; cleanup of run resources.

## Verification plan

1. Focused unit-15 suite green with an installed `fabriek` 2.0.0rc3 distribution.
2. Full non-Docker suite green; wheel contract run separately without a local version override.
3. `tools/check_no_em_dash.py`, repo ASCII test, `git diff --check`, and compileall pass.
4. With `FABRIEK_UNIT15_KIND=1`: generated NetworkPolicy and proxy stack enforce DNS, proxy allow, off-profile deny, and DNS-rebinding protection. A skipped test is a gate failure.
5. With `FABRIEK_UNIT15_AKS=1`: real AKS prepare, command execute, live logs, binary seed, export, and `result.txt` land in the local workspace. A skipped test is a gate failure.
6. Transfer exec either succeeds or raises a typed `BackendStreamError` naming pod and command; no `AttributeError`. A typed error is not a pass.
7. Cleanup removes run-scoped resources; profile-scoped proxy resources are pruned or deleted separately; PVC is preserved after a failed prepare, failed export, or failed workload teardown, while explicit abandonment deletes only after successful ordered teardown.
8. PR #47 review comments are rechecked; duplicates are recorded.
9. No commit, push, or merge without explicit instruction.

## Out of scope

- Extracting the staging package to the private client repository; that is the post-loop handoff.
- Changing the public `fabriek.plugin` contract or adding entry-point discovery.
- Kubernetes code in Fabriek core.
- A long-lived cluster control plane, cloud fanout, or cloud viz.
- Multi-tenancy, billing, or hosted service work.
- New runtime dependencies or image mirroring.
- A full DNS exfiltration solution; the residual is documented and the proxy network boundary blocks internal targets.

## Sequencing

Land five slices on `loop/fanout/unit-15`:

1. Egress labels, config, proxy env, readiness, private and DNS-boundary proof.
2. Job lifecycle, logs, cancellation, ledger.
3. Workspace archive, export, transfer.
4. Recovery, cleanup, CLI.
5. kind and real AKS e2e, documentation.

Each slice gets red tests first, then production code, then focused tests. The full gate runs after slice 4. The plan is COMPLETED only after the PR review is closed and both kind and real AKS e2e pass. Extraction follows separately.

## Decisions (recorded ready)

1. Keep the existing provider/session architecture and staging package.
2. Use one 32-character profile label value for every Kubernetes label and selector.
3. Make the proxy consume canonical JSON, write events to a writable emptyDir, wait for readiness, and exclude internal CIDRs at the network layer.
4. Add proxy env to step and provision Jobs, with explicit plugin env winning.
5. Select execution pods by Job name; role selectors remain for cleanup.
6. Per-line log idle timeout, EOF grace, typed stream failure, no empty success.
7. Mark ledger dirty and reserve Job and Secret identity before creating or adopting work.
8. Stream seed and commit archives through temp files, preserve allowlisted modes and safe links, and clean up in `finally`.
9. Export is baseline-aware and complete-only; delete only baseline-known paths, preserve local extras, and leave no partial mirror.
10. Delete workload resources before NetworkPolicy and PVC, stop on failure, and preserve the PVC after failed cleanup.
11. Use an atomic scope lock, in-process guard, recorded run settings, and bounded API and cleanup calls.
12. Give the operator CLI a real `KubernetesClientFactory`; maintenance holds the recovery scope.
13. Do not change the public plugin contract; extraction follows the loop.

## Review findings (recorded ready)

### Round 1 - structure and coverage

Reviewer session `ses_dab19d2c5ffeh6EOIrurd36OWA`. Status: applied.

- Critical C1: gateway.py, errors.py, and fake gateway missing. Applied: file list, binary chunked exec, readiness, secret and NetworkPolicy reads, fake fidelity.
- Important I1: maintenance scope lock missing. Applied: Design 12 and CLI tests.
- Important I2: export memory. Applied: disk-backed streams and metadata-only staging.
- Important I3: transfer pod deletion unconfirmed. Applied: wait, surface, unique names.
- Important I4: hard links. Applied: recreate or explicit failure.
- Important I5: symlink ancestor to `.git`. Applied: resolved ancestor and destination checks.
- Important I6: adopted Job cancellation. Applied: register before resolution.
- Important I7: provision proxy env and caller override. Applied: every Job role, explicit env wins.
- Important I8: proxy readiness. Applied: deployment_ready and wait.
- Important I9: ledger mechanism. Applied: mark dirty, persist, create.
- Important I10: BackendStreamError home. Applied: errors.py private subclass.
- Important I11: `--events -` and proxy image. Applied: writable path, shell command, image contract.
- Important I12: wrong gateway class names. Applied.
- Important I13: completion contradiction. Applied.
- Minor M1-M11: citations, 44 comments, version setup, symlink attribution, test bullets, stream scope, README proxy_image, empty output, delete_job ownership, PVC wording, role scope. Applied.

### Round 2 - assumptions and blind spots

Reviewer session `ses_dab19d2c3ffeJJTCnxphrxOFh0`. Status: applied.

- Critical C1: transfer fix was not a fix and gateway.py missing. Applied: binary chunked exec, timeout, definite return code, private typed error, kind binary seed proof.
- Critical C2: export could report success and delete the only PVC after truncation. Applied: complete archive, definite exit, no completion on truncation.
- Critical C3: deletion reconciliation had no baseline. Applied: persisted seed inventory, baseline-only deletion, local extras survive.
- Critical C4: symlink ancestor could overwrite `.git`. Applied: resolved ancestor and destination checks.
- Critical C5: CLI maintenance did not take the scope lock. Applied: acquire, hold, refuse, release.
- Critical C6: restoring archive modes was less safe. Applied: mode allowlist, strip special bits.
- Critical C7: dirty-before-workload incomplete. Applied: mark dirty, persist, create.
- Important I1: fake gateway fidelity. Applied: fake gateway and helpers in Files.
- Important I2: proxy command and image contract. Applied: shell command, env, emptyDir, pull secrets, readiness, README.
- Important I3: adopted redactions need Secret identity. Applied: ledger secret, get_secret, preflight, tests.
- Important I4: proxy env override and provision Jobs. Applied.
- Important I5: existing proxies not updated and label mismatch. Applied: desired-state update and label_value.
- Important I6: DNS names to internal addresses. Applied: proxy egress except internal CIDRs and kind test; residual DNS exfiltration documented.
- Important I7: no kind manifest/proxy harness. Applied: test_unit15_kind_e2e.py.
- Important I8: AKS e2e not a completion gate. Applied: required gate, profile, binary, cleanup.
- Important I9: log timing and EOF race. Applied: per-line idle, EOF grace, pod start timeout.
- Important I10: close races execute and blocking calls. Applied: close cancels and waits, blocking calls in worker threads.
- Important I11: CLI uses current config for preserved run. Applied: recorded settings and mismatch refusal.
- Important I12: transfer deletion and consecutive exports. Applied: wait, unique names.
- Important I13: export still O(workspace) memory. Applied: disk-backed export and commit archives.
- Important I14: preflight permissions and error taxonomy. Applied: derived verbs, get secrets/list NetworkPolicies, private subclass.
- Important I15: hard links still skipped. Applied.
- Important I16: cleanup and completion contradiction. Applied.
- Minor findings: 44 comments, real class names, docs test, README proxy_image, prepare-failure PVC wording. Applied.

Round 2 has Critical and Important findings, so a fresh round 3 review is required before handover.

### Round 3 - assumptions and safety

Reviewer session `ses_dab10eacdffeMa11JIkIF2YDmG`. Status: applied.

- Critical C1: IPv6 transition ranges bypassed proxy egress. Applied: NAT64, 6to4, Teredo, IPv4-mapped, multicast, unspecified, and IPv4 reserved ranges are excluded; kind has negative rebinding cases.
- Critical C2: proxy desired-state update ignored 409. Applied: replace methods; fake returns 409 on create; kind narrows a profile and proves the removed target is denied.
- Critical C3: abandonment semantics contradicted the CLI. Applied: abandonment deletes only after successful ordered teardown; failed teardown preserves PVC and ledger.
- Important I1: proxy module path was wrong. Applied: `fabriek.core.execution.egress_proxy` and an image `--help` probe.
- Important I2: settings were missing. Applied: `settings.py`, `pod_start_timeout_seconds`, `log_eof_grace_seconds`, tests.
- Important I3: exec_stream was unbounded and buffer-decoded. Applied: 32 KiB chunks, monotonic deadline, interleaved streams, no `\x04`, pinned-client exception set, gateway tests.
- Important I4: session resume did not validate recorded settings or record the Secret. Applied: `_validate_recorded_settings`, `execution_secret` ledger field, adopt/reap checks, tests.
- Important I5: close raced execute. Applied: closed flag, cancel, await in-flight execute, then cleanup; tests.
- Important I6: AKS e2e was too weak. Applied: binary digest, log sequence, deletion, local extra, prune, negative egress, explicit env inputs.
- Important I7: kind harness was missing. Applied: `unit15_kind_harness.py` and file entry.
- Important I8: proxy NetworkPolicy lifecycle was missing. Applied: render, apply, prune, fake, kind test.
- Important I9: prune active set cannot use NetworkPolicy metadata. Applied: `NetworkPolicyState` reads profile from podSelector.
- Important I10: Service/ConfigMap deletion truth was unsupported. Applied: get/list by role, poll to 404, fake states, tests.
- Important I11: no-partial-mirror claim was not designed. Applied: stage complete mirror, swap or fail before write; injected failure test.
- Important I12: preflight verbs were unspecified. Applied: shared exact list including secrets, NetworkPolicies, Jobs, pods, pods/exec, pods/log, PVC patch, Deployments, Services, ConfigMaps, deletes; doctor uses it.
- Important I13: archive temp ownership was impossible. Applied: `ArchiveStream.close()` and `finally` in seed/prepare.
- Important I14: baseline paths only could delete locally modified files. Applied: digest and mode baseline, skip/report changed files, tests.
- Minor M1-M10: evidence symlink wording, fake/helper existence, doctor proxy check, citations, mode mapping, kind DNS fixture, binary seed, redacted error command, delete error masking, fake get_job, and stale status. Applied.

The plan is ready for the final round-3 structure result and handover.

### Round 3 - structure and coverage

Reviewer session `ses_dab10eaccffe1e2OTao9M6f891`. Status: applied.

- Critical C1: proxy command named a nonexistent module and used `python`. Applied: `python3 -m fabriek.core.execution.egress_proxy` and README contract.
- Critical C2: PVC lifecycle contradicted prepare failure and abandonment. Applied: prepare failure preserves; abandonment deletes after successful teardown; `_prepare_failed` delete added to the removal sweep.
- Important I1: settings files missing. Applied: `settings.py`, `test_unit15_settings.py`, timeout parsing tests.
- Important I2: proxy NetworkPolicy lifecycle and IPv6 residual. Applied: `proxy_network_policy` renderer, handle field, ensure/prune, fake, README DNS residual, tests.
- Important I3: proxy env keys and plumbing. Applied: new Design 2a with exact keys, service URL, session/profile plumbing, step and provision tests.
- Important I4: ledger Secret and baseline. Applied: `execution_secret` and baseline fields in the ledger, `JobHandle` secret, fresh-process adoption test.
- Important I5: cleanup bounds. Applied: one overall deadline per cleanup/orphan, `min(remaining, cap)`, `to_thread` for blocking close/cleanup, slow-call test.
- Important I6: doctor create-only list. Applied: shared full permission matrix and tests for missing get/list/patch/delete.
- Important I7: no partial mirror mechanism. Applied: validate/stage complete mirror, swap or fail before write, injected failure test.
- Important I8: pod 404 after delete_job treated as failure. Applied: delete Jobs, re-list pods, delete_pod 404 is already deleted, test.
- Minor M1-M8: spike citation, cancellation wording, ledger write wording, package/PBT file removals, doctor/README wording, ConfigMap key/mount, mode mapping, opt-in gate wording. Applied.

