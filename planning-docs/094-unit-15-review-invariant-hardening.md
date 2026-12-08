# Unit 15 review invariant hardening and validation - Plan

> **Status: COMPLETED**

> This plan merges the former fix plan and validation suite into one deliverable. The validation suite is part of the fix verification, not a separate plan.

**Goal:** Close the four high findings in PR #47 review 6242861892 and the failure boundaries they expose, and prove the fixes with deterministic regressions plus generated adversarial and property-based validation: wait for workload pods before removing isolation or storage, stop at the first isolation/storage deletion failure, use an OS-held interprocess lock, preflight the complete export link graph, redact the longest secret first, and gate the execute return on cancellation.

**Size:** Large. Seven existing modules plus one shared helper, and a validation suite with generated models, test-support controls, and a local high-volume runner. No new service, credential, probe, migration, or public contract.

**Tech stack:** Python 3.12, the private `fabriek-kubernetes` plugin package, pytest, Hypothesis (`RuleBasedStateMachine` and `@given`), stdlib subprocess and multiprocessing, the in-memory `FakeClusterGateway`, POSIX `fcntl` advisory locks.

## Evidence

PR #47 review 6242861892 on commit `292bc7b` has four open high findings, all verified against the tree:

- Proxy prune deletes the NetworkPolicy while proxy pods can still run. `EgressProxyInstaller._delete_stack` at `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/proxy.py:98` deletes Deployment, Service, ConfigMap, and NetworkPolicy back to back. `_confirmed_absent` at `:105` runs only after deletion and checks resource absence, not pod termination. The proxy NetworkPolicy is what blocks internal ranges for the proxy.
- Overlapping secrets are redacted in registration order. `LogStreamer.redact` at `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/logs.py:22` appends values and `scrub` at `:27` replaces in that order. Registering `abc` then `abcdef-secret` yields `<redacted>def-secret`.
- Stale-lock reclamation is racy. `RecoveryLedger.acquire_scope` at `plugins/fabriek-kubernetes/src/fabriek_kubernetes/recovery.py:146` publishes with `os.link`, but on a dead owner it calls `lock.unlink()` unconditionally. Two processes can read the same dead PID, A unlinks and creates a new lock, B then unlinks A's new lock and creates its own.
- Export replaces files before validating hard-link sources. `ExportMirror._apply_operations` at `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/export.py:302` stages and replaces all regular files first, then applies hard links. `_operations` at `:260` validates target containment, not source availability for the complete graph. A later hard link to `missing.txt` raises only after other files are replaced.

Existing tests cover the individual paths but not these invariants:

- Cleanup and reaping already wait for pods before NetworkPolicy and PVC deletion (`tests/test_unit15_recovery_cleanup.py:417,451`), but the logic is duplicated and proxy prune does not use it.
- Lock tests at `tests/test_unit15_recovery_cleanup.py:51,60,198,208,406` exercise one process or a lock file with a PID; none contends across processes.
- Export tests at `tests/test_unit15_export.py:95,135,301,321,338,357` cover safe and escaping links but not a missing source after another file is replaced.
- Log tests at `tests/test_unit15_logs.py:47` cover one secret, not overlapping secrets.
- Proxy prune tests at `tests/test_unit15_egress_resources.py:148,161,178,211` confirm resource absence but never a live proxy pod.

The current suite has targeted deterministic regressions but no property-based or stateful coverage for these four areas. `tests/test_unit15_pbt.py` is the only unit-15 Hypothesis file and covers unrelated pure mappings. The repository also has Hypothesis tests in `tests/test_proc.py`, `tests/test_plugin_api_contract_pbt.py`, `tests/test_unit11_pbt.py`, `tests/test_unit5_pbt.py`, `tests/test_unit7_pbt.py`, `tests/test_outputs_pbt.py`, `tests/test_viz_layout.py`, and `tests/test_isolation_pbt.py`. This plan adds generated models for teardown, lock, export, and cancellation as validation of the fixes, not as a separate deliverable.

## Files

**Create:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/teardown.py` (bounded pod-absence wait shared by cleanup, reaping, and proxy prune).
- `tests/test_unit15_teardown.py` (direct tests for the shared wait).
- `tests/support/unit15_adversarial.py` (shared Hypothesis settings read from environment, strategies, teardown cases, link-graph model, subprocess lock helper, `LateReady` and `NoPod` job controls).
- `tests/test_unit15_adversarial_teardown.py` (generated cleanup, reaper, and proxy-prune ordering with explicit boundary examples).
- `tests/test_unit15_adversarial_lock.py` (stale-lock barrier, killed-holder release, and lock-file-content properties).
- `tests/test_unit15_adversarial_export_graphs.py` (generated symlink and hard-link graphs with a two-sided policy oracle).
- `tests/test_unit15_adversarial_cancellation.py` (`RuleBasedStateMachine` for the wait phase plus a harness self-check).
- `tools/run_kubernetes_adversarial.py` (local high-volume validation runner; not part of the default CI command).

**Modify:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cleanup.py` (use the shared wait; remove the local loop; stop before PVC when NetworkPolicy deletion fails; remove the no-op `if _step(...): pass`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/recovery.py` (use the shared wait; skip secrets after a failed pod wait; stop before PVC when NetworkPolicy deletion fails; replace the PID lock with `fcntl.flock`; remove `_read_pid`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/proxy.py` (delete Deployment, wait for profile proxy pods, then delete Service, ConfigMap, and NetworkPolicy last; fail closed per resource on a missing profile label; stop before NetworkPolicy on a Service or ConfigMap failure; pass one remaining budget to every delete).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py` (accept optional timeouts on the proxy Deployment, Service, ConfigMap, and NetworkPolicy delete calls, on `list_pods` for the pod wait, and on the getters used by `wait_for_absent`; thread the per-call value through `_bound`/`_delete`).
- `tests/support/unit15_fake_gateway.py` (extend the existing ordered `deleted` log; accept optional proxy delete timeouts for ConfigMap, Service, and Deployment; add a Deployment-to-proxy-pod drop control; add opt-in deletion failure, delayed pod removal, terminal transitions, and a `delete_job` wait that honours the supplied timeout with `timeout=None` preserving the existing bounded wait).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/export.py` (preflight the complete operation graph before any file replacement).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/logs.py` (maintain redactions sorted by descending length; no unredacted retained event copies).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/session.py` (gate the execute return on `_cancelled`).
- `plugins/fabriek-kubernetes/README.md` (document POSIX advisory locks and persistent lock files).
- `tests/test_unit15_recovery_cleanup.py` (multi-process lock test, lock-file persistence, pod-wait preservation, NetworkPolicy-to-PVC failure boundary, and live-holder error type).
- `tests/test_unit15_cli.py` (maintenance lock tests: persistent file, live child holder, reacquisition after the child exits, and a leftover PID file that does not block).
- `tests/test_unit15_egress_resources.py` (proxy prune with a live proxy pod, a short cleanup budget, a successful pod disappearance, Service failure, and a mixed-label stack).
- `tests/test_unit15_export.py` (missing source leaves other files untouched; write-policy-ineligible source; symlink source outside write policy; hard-link chains in both orders; hard-link-first error class; directory source; cycles; symlink source preserved).
- `tests/test_unit15_logs.py` (overlapping secrets in both registration orders; no retained-event rewrite).
- `tests/test_unit15_session.py` (post-execute cancellation return gate).
- `aidlc-docs/construction/unit-15/functional-design/domain-entities.md` (replace stale-lock PID text with `fcntl.flock` semantics; keep `owner_pid` described as orphan-age input, not lock ownership).
- `aidlc-docs/construction/unit-15/functional-design/business-logic-model.md` (same stale-lock correction).
- `aidlc-docs/inception/application-design/components.md` (correct the stale-lock text at lines 371-376).
- `aidlc-docs/construction/unit-15/reuse-analysis.md` (correct the stale-lock text at line 93).
- `planning-docs/093-unit-15-plugin-hardening.md` (mark Design 11's PID/temp-link lock at 093:87 as superseded; correct the stale-lock test-list text at 093:128; do not edit the 093:48 file-list line).

**Delete:** none.

**Read (context only):**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/identity.py` (role selectors and labels).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/manifests.py` (proxy pod role and profile labels).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/settings.py` (`cleanup_seconds`, `api_seconds`).

## Design

1. **One pod-absence wait for teardown.** Add `teardown.wait_for_pods_absent(gateway, namespace, selectors, deadline) -> tuple[str, ...]`. It polls every selector, de-duplicates pod names, returns the names still present at the deadline, and returns an empty tuple as soon as none remain. It uses `time.monotonic()` and sleeps at most 0.2 seconds per pass. Callers raise their existing typed errors: `BackendCleanupError` in cleanup and proxy prune, `BackendExecutionError` in orphan reaping. Cleanup and reaping replace their duplicate loops with this helper. Rejected: leaving duplicate loops; using `wait_for_absent`, which does not support Pod.
2. **Proxy prune waits before removing isolation.** `prune` groups every egress-proxy resource by name before filtering active profiles. A name is skipped if any resource in that name has a label matching an active profile, even when other resources carry a different label. Otherwise every resource for that name must carry the same non-empty `fabriek.io/profile` label; if any lacks it or the values differ, `prune` fails closed with `BackendCleanupError` before any deletion. The stale map retains all resources for a name, not only the last kind. `prune` creates one cleanup deadline for the whole prune call, shared by every stale stack; it is not a fresh budget per stack. `_delete_stack` passes `min(remaining, api_seconds)` to the Deployment, Service, ConfigMap, NetworkPolicy, pod-list, and absence checks; `gateway.py` gains optional timeouts for those calls. It deletes the Deployment, then waits through `teardown.wait_for_pods_absent` for pods matching `fabriek.io/role=egress-proxy,fabriek.io/profile=<label>` to be absent. Only then does it delete Service, ConfigMap, and NetworkPolicy, in that order, with the NetworkPolicy last. If pods remain at the deadline, it raises `BackendCleanupError` before the NetworkPolicy is deleted. Rejected: treating Deployment deletion as pod termination; deleting all four resources first and confirming afterwards; filtering active profiles per resource or per name subset; a fresh budget per stack; a budget per delete; claiming a hard bound for Kubernetes client calls that do not accept a per-call timeout.
3. **OS-held recovery scope lock.** `RecoveryLedger` opens the scope lock file with `os.open(..., O_CREAT | O_RDWR, 0o600)` and takes `fcntl.flock(fd, LOCK_EX | LOCK_NB)`. It keeps the descriptor open for the scope lifetime, writes the PID for diagnostics, and releases by closing the descriptor. It never unlinks the lock file, so there is no stale inode or reclamation race. Before opening or locking, it checks `_PROCESS_LOCKS`; an in-process holder raises `BackendExecutionError` immediately. `release_scope` is a no-op when the scope is not held, so `prepare` can call it after a failed acquire without masking the error with `KeyError`. Each `RecoveryLedger` instance owns only the descriptors it opened; release closes its own descriptor and never clears another ledger's in-process guard. A session that never acquired calls release as a no-op. The OS releases the lock when the process exits, so no stale-PID logic is needed. A `BlockingIOError` or `EWOULDBLOCK` from `flock` means another process holds the scope and raises `BackendExecutionError`, matching the existing live-holder contract. `EINTR` is retried. `EMFILE`, `ENFILE`, and `ENOMEM` are transient resource failures and raise `BackendExecutionError` with a retry message. `EACCES`, `ENOLCK`, and `ENOTSUP` are configuration errors and raise `BackendConfigurationError` naming the path and cause. Directory creation is wrapped by the same classification: a permissions failure is a configuration error, resource exhaustion is an execution error. The same-process guard raises `BackendExecutionError`. It never falls back to PID ownership or an unlocked scope. The plugin README states that the state directory must be on a local POSIX filesystem with working advisory locks; network filesystems are not claimed. Silent no-op flock on a network filesystem is a recorded residual, not a detected failure. Rejected: temp file plus `os.link` with stale unlink; PID-file ownership without an OS lock; unlinking on release; silent fallback to an unlocked scope.
4. **Complete export preflight.** After `_stage` builds staged entries, and before `_apply_operations` replaces any workspace file, `_preflight_operations` validates the complete operation graph over the complete set. It builds a virtual post-operation namespace from all file, symlink, and hardlink operations regardless of archive position, and the virtual model tracks directories as well as entries. It rejects duplicate `rel` entries; a file whose ancestor is a symlink or hardlink created by the same set; a symlink or hardlink whose path lies under a directory created by a same-set file entry; a same-set file that creates a directory where a later symlink must go; symlink cycles; and hardlink cycles. A path-shape conflict raises `BackendConfigurationError` before any mutation. The virtual model mirrors the real apply order: regular files first, then symlinks, then hardlinks in dependency order. A pure virtual path resolver implements normalisation, `..`, symlink-chain following, cycle detection, and policy checks; paths not affected by any operation in the set delegate to the real `_resolve_target`, `_safe_link`, and `_safe_hardlink`. Pass 1 validates every `rel`, every symlink, and directory shape. Pass 2 validates every hard-link source against the virtual namespace. A hard-link source must be an existing regular file, a symlink that resolves to a regular file inside the write policy, or a `file` or `hardlink` entry in the same operation set. A symlink source is resolved to its target before the write-policy check, so a symlink whose own path is inside `write_paths` but whose target is outside is rejected. A valid same-set symlink source that resolves to a regular file inside the write policy is accepted in either archive order. Hard-link chains are followed and cycles are rejected. Because the virtual namespace is complete before pass 2, the error class is archive-order independent: a hard link whose source path is affected by an escaping or policy-violating symlink operation raises `BackendConfigurationError`; a source missing for reasons unrelated to the operation set raises `BackendExecutionError`; a directory source raises `BackendExecutionError`; a cycle or path-shape conflict raises `BackendConfigurationError`. `_apply_operations` applies in three phases, never in archive order: all regular files, then all symlinks, then all hard links in dependency order. A valid hard link to a same-set symlink succeeds in either archive order because the symlink phase runs first. The existing per-operation revalidation stays as a second check. Rejected: an in-order simulation that makes the error class depend on archive order; validating only against the pre-apply filesystem; relying on `_apply_hardlink` or `os.symlink` to fail after files have been replaced; interleaving symlinks and hardlinks in archive order.
5. **Longest-first redaction.** `LogStreamer.redact` keeps unique values sorted by descending length; `scrub` uses that order. A longer secret is removed before a shorter substring can turn it into `<redacted>suffix`. Retained events are scrubbed when emitted; a later registration does not rewrite them, and the streamer keeps no separate unredacted event copy for rewriting. `_redactions` necessarily retains the registered values for future scrubbing; it is not a retained event copy. Console output already written cannot be retracted; each job registers its secrets before emitting its own log lines. No public type changes. Rejected: sorting only at call sites; relying on registration order; retaining raw secret copies to rewrite history.
6. **Isolation and storage stop at the first failure.** Cleanup deletes the NetworkPolicy with `_step`; if that deletion fails, it does not attempt PVC deletion and raises `BackendCleanupError`. Orphan reaping skips secrets, NetworkPolicy, and PVC after a failed pod wait, and stops before PVC after a NetworkPolicy failure; it keeps the ledger entry. A Job, pod, or Secret delete failure with the pod gone skips NetworkPolicy and PVC; the deterministic test creates a Secret and asserts that it is deleted, while the NetworkPolicy and PVC remain. Proxy prune deletes Deployment, waits for proxy pods, then deletes Service, ConfigMap, and NetworkPolicy in order; if Service deletion fails, it does not delete the ConfigMap or NetworkPolicy and raises `BackendCleanupError`; if ConfigMap deletion fails, it does not delete the NetworkPolicy. A pod-wait failure already skips all three. Rejected: deleting the PVC after a NetworkPolicy failure; deleting the NetworkPolicy after a Service or ConfigMap failure.
7. **Cancellation linearization.** `KubernetesBackendSession.execute` clears `_executing` in `finally`, then checks `self._cancelled` before returning a result. If cancel was requested while the execute call was in flight, the call raises `BackendCancelledError` even when the Job outcome was successful. A cancel that returns after execute already returned does not retroactively change that result. The deterministic test uses a `StepJobRunner` test double whose `run` sets `session._cancelled=True` and returns a successful, non-cancelled `JobOutcome` (exit code 0), so the return gate is exercised without claiming a same-loop interleaving; the old code returns that success, the new code raises. The validation suite draft covers the wait phase. Rejected: relying only on `outcome.cancelled`, which allows a successful result to escape when cancel races terminal completion; a same-loop test that cannot interleave after `run` returns.

8. **Validation models are part of the fix.** The fixes are validated by deterministic regressions plus generated models. The generated suite is not a separate deliverable.
   - Teardown: a `TeardownCase` strategy generates resource presence, failure point, pod termination, ledger session, `export_completed`, and `abandoned`. Invariants are split by phase: pod-wait failure preserves Secret, NetworkPolicy, and PVC; Job/pod/Secret failure with the pod gone preserves NetworkPolicy and PVC but may delete secrets; NetworkPolicy failure preserves PVC; success deletes only identity-matched resources. Decoys differ per selector dimension, and snapshots are global so a dropped selector fails. Cleanup deadlines are 0.5 or 1.0 seconds, `api_seconds` is 0.05, and a success case drops the pod during the first poll. Never-terminating pods are step/provision/transfer only.
   - Proxy: separate profile-label model. Deployment first; matching proxy pod absent; Service, ConfigMap, NetworkPolicy last. A Service or ConfigMap failure leaves NetworkPolicy. Proxy uses `cleanup_seconds=0.05` and no run-identity invariant.
   - Lock: a stale-lock barrier starts two children against leftover contents whose values are irrelevant; the winner holds until the loser attempts once and raises `BackendExecutionError`. A killed holder prints an acquired marker before `SIGKILL`; the parent waits, kills, waits for exit, and polls a bounded acquisition. Fresh contenders use the same rendezvous. A single-process property proves content-independence; the barrier is the ownership proof.
   - Export: a two-sided oracle independently computes the expected result and mirror from the generated workspace, operation set, and policy. It models files, symlinks, hardlinks, duplicates, path-shape conflicts, cycles, escaping paths, absolute paths, `.git`, cache paths, and write-policy rules. The virtual resolver models files, then symlinks, then hardlinks regardless of archive order, so result and error class are archive-order invariant. A rejected graph leaves the mirror unchanged by file set, bytes, modes, symlink text, and inode identity.
   - Cancellation: a wait-phase state machine over prepared, job-created, pod-pending, executing, cancel-requested, delete-failed, terminal, and closed. `LateReady` and `NoPod` controls make cancel-during-pod-resolution reachable. The terminal-versus-result window stays in the deterministic session test above. A cancellation delete failure does not delete the PVC when a Job started, export has not succeeded, and the workspace was not abandoned; if no Job started, PVC deletion is allowed. A cleanup NetworkPolicy failure preserves the PVC regardless of that gate.
   - Runner: `tools/run_kubernetes_adversarial.py` sets `FABRIEK_ADVERSARIAL_EXAMPLES`, `FABRIEK_ADVERSARIAL_STATEFUL_STEPS`, and `FABRIEK_ADVERSARIAL_LOCK_ROUNDS` before launching pytest. Defaults are 25 examples, 15 stateful steps, and 10 lock rounds; the local stress run uses 500 examples and 50 lock rounds. The focused target is 60 seconds with a 90-second hard ceiling. No global Hypothesis profile is registered or loaded.
   Rejected: a separate test-plan deliverable; a global Hypothesis profile that narrows the other nine Hypothesis files; probabilistic-only coverage of the failure boundaries.

## Dead code to remove

The dev agent must run its own sweep for siblings, not only the entries below.

- `CleanupCoordinator._wait_pods_absent` at `cleanup.py:59` is replaced by `teardown.wait_for_pods_absent`.
- `OrphanReaper._wait_pods_absent` at `recovery.py:227` is replaced by the same helper.
- `RecoveryLedger._read_pid` at `recovery.py:202` and the `tempfile` import used only by the old lock are deleted.
- The PID-file branch in `acquire_scope`, the `lock.unlink()` stale branch, and the `release_scope` unlink are deleted.
- The no-op `if _step(...): pass` in cleanup is deleted.

Keep `_pid_alive` and `_age_seconds`: they are still used by orphan-age decisions. Keep `_PROCESS_LOCKS` and `_LOCK_GUARD`: they are the in-process guard.

## Assumptions

- Verified: review 6242861892 is on `292bc7b` and has four open high findings, all reproduced against the code at `proxy.py:98`, `logs.py:22-29`, `recovery.py:146-188`, and `export.py:260-379`.
- Verified: proxy pods carry `fabriek.io/role=egress-proxy` and `fabriek.io/profile=<label_value>` in the Deployment and NetworkPolicy templates at `manifests.py:377-378,442-443`.
- Verified: `FakeClusterGateway.list_pods` matches comma-separated selectors, and `create_pod` stores pod labels, so a proxy-pod wait is testable without a cluster.
- Verified: `CleanupCoordinator` and `OrphanReaper` already use a shared deadline and `api_seconds` for deletions; only the pod wait is duplicated.
- Verified: `_safe_hardlink` normalizes and checks containment and exclusions, but does not require the source to exist; that is why the missing-source failure currently happens during apply.
- Accepted operator-visible change: a hard link whose source is a regular file outside `write_paths` now rejects the whole export with `BackendConfigurationError`, where the previous path could succeed. This is the deliberate write-policy tightening in Decision 7 and must be called out in the plugin README.
- Unverified: `fcntl.flock` is expected to work on local POSIX filesystems; the multi-process tests in Verification 5 establish it on macOS and Ubuntu local filesystems. Network filesystems that silently no-op advisory locks are not claimed and are recorded as residual risk. Native Windows is unsupported; WSL2 is Linux and works.
- Unverified: proxy pods always disappear promptly after Deployment deletion on AKS. Resolved by the bounded wait and a failure that preserves the NetworkPolicy.
- No new subsystem is introduced: these are the four review fixes plus the failure boundaries and cancellation gate, in existing modules plus one small shared helper. The plan is large because it includes the validation suite and the review record; the production work itself has no new service, controller, credential, proxy branch, migration, probe harness, or public API.
- Verified: Hypothesis is a dev dependency and the repository has nine Hypothesis test files. The validation suite reads its example and stateful-step counts from environment variables at import, so the runner must set them before launching pytest.
- Verified: `FakeClusterGateway` already supports pod creation, label matching, job and pod deletion, logs, an ordered `deleted` log, and timeout recording; the new controls are additive and opt-in.
- Unverified: the 25-example, 15-stateful-step focused run finishes within the 60-second target and 90-second ceiling. Verification 11 records the wall clock and example count; lower the defaults if it exceeds the ceiling rather than adding a global profile.
- Accepted: multi-process lock tests use the local OS process model. macOS and Linux are supported; native Windows is out of scope and WSL2 uses Linux.
- Accepted: the export graph model covers policy and containment, not tar parser fuzzing; malformed tar cases remain in the existing deterministic archive tests.
- The validation suite is part of this plan. It adds no production subsystem beyond the fixes above.

## Tests

### Deterministic regressions

- `tests/test_unit15_teardown.py`: no matching pods returns empty; one pod is reported at the deadline; every selector is checked and duplicate names are de-duplicated.
- `tests/test_unit15_recovery_cleanup.py`:
  - Replace `test_scope_lock_refuses_a_live_owner` with a child-process test that holds the flock and makes the parent refuse with `BackendExecutionError`.
  - Replace the stale and empty-lock tests with `test_a_leftover_lock_file_does_not_grant_ownership`: a leftover file with any contents is acquireable because the OS lock, not the PID file, decides.
  - Add `test_release_keeps_the_lock_file`: after release the file still exists and can be reacquired.
  - Add `test_a_flock_failure_is_a_typed_configuration_error`: monkeypatch `fcntl.flock` to raise `OSError(EACCES)` and assert `BackendConfigurationError`, not an unlocked fallback.
  - Add `test_release_after_failed_acquire_is_a_no_op`: call `release_scope` after the simulated `EACCES` acquire and assert no exception and no file ownership change.
  - Add `test_two_ledgers_release_only_their_own_scope`: two ledger instances acquire different scopes; closing one leaves the other held and does not clear its in-process guard.
  - Add `test_in_process_holder_refuses_before_open`: monkeypatch `os.open` to fail if reached, then acquire the same scope twice and assert the second raises `BackendExecutionError` before `os.open`.
  - Keep the in-process double-acquire test.
  - Keep the cleanup and reaper pod-wait tests; assert the NetworkPolicy, PVC, and secrets remain when a pod does not terminate. Cleanup already preserves secrets at HEAD; the reaper case is the new regression.
  - Add `test_a_network_policy_delete_failure_preserves_the_pvc` for both cleanup and reaping: NetworkPolicy deletion fails and the PVC remains.
  - Add `test_a_job_delete_failure_still_deletes_secrets_but_preserves_isolation_and_storage_in_cleanup_and_reaping`: the test creates a Secret; the Job deletion fails after the pod is gone; assert the Secret is deleted while the NetworkPolicy and PVC remain, in both cleanup and reaping.
- `tests/test_unit15_cli.py`: update `test_maintenance_acquires_and_releases_the_scope` to assert the lock file persists; replace the PID-file holder test with a live child process; add reacquisition after the child exits; add a leftover PID file that does not block.
- `tests/test_unit15_egress_resources.py`: `test_prune_keeps_the_network_policy_while_proxy_pods_remain` creates a proxy pod with the profile labels, uses `Timeouts(cleanup_seconds=0.05)`, prunes, expects `BackendCleanupError`, and asserts the Service, ConfigMap, and NetworkPolicy all remain. `test_prune_deletes_the_network_policy_after_proxy_pods_are_gone` creates a proxy pod and a fake `delete_deployment` that drops it, then proves the NetworkPolicy is deleted. `test_prune_rejects_a_stack_without_a_profile_label` proves fail-closed behavior. `test_prune_rejects_a_mixed_label_stack` gives the Deployment no profile label and the NetworkPolicy a label, and asserts no resource, especially the NetworkPolicy, is deleted. `test_prune_rejects_a_stack_with_different_profile_labels` gives the Deployment and NetworkPolicy different non-empty labels and asserts no deletion. `test_prune_skips_a_stack_with_an_active_sibling` gives the ConfigMap a stale label and the Deployment, Service, and NetworkPolicy an active label, and asserts the whole name is skipped. `test_two_stale_stacks_share_one_prune_budget` prunes two stale stacks under one cleanup deadline and asserts both stacks' deletes and waits use the shared remaining budget. Update the local `def deny(name, namespace)` overrides at `tests/test_unit15_egress_resources.py:170-173` and `tests/test_unit15_cli.py:221-224` to accept the optional `timeout` keyword. `test_proxy_delete_timeouts_share_the_remaining_budget` asserts `delete_timeouts` is recorded for the Deployment, Service, and ConfigMap deletes and never exceeds the remaining budget. `test_a_configmap_delete_failure_preserves_the_proxy_network_policy` covers the ConfigMap boundary. `test_a_deployment_delete_failure_preserves_the_proxy_stack` asserts the Service, ConfigMap, and NetworkPolicy survive. `test_a_service_delete_failure_preserves_the_proxy_network_policy` fails Service deletion and asserts ConfigMap and NetworkPolicy remain. Update the fake-clock test to patch `teardown.time`, not only `proxy_module.time`.
- `tests/test_unit15_export.py`:
  - `test_a_missing_hard_link_source_does_not_replace_other_files`: pre-existing `a.txt` keeps its old bytes when the archive also contains `hard.txt` pointing at `missing.txt`; expect `BackendExecutionError`.
  - `test_a_source_outside_the_write_policy_does_not_replace_files`: a regular source outside `write_paths` fails with `BackendConfigurationError` before mutation.
  - `test_a_hard_link_whose_source_symlink_resolves_outside_the_write_policy_is_rejected`: a symlink whose own path is inside `write_paths` but whose target is outside fails with `BackendConfigurationError` before mutation.
  - `test_a_hard_link_chain_to_a_staged_file_is_allowed`: `hard1 -> hard2`, `hard2 -> file.txt` succeeds in both archive orders.
  - `test_a_hard_link_cycle_is_rejected`: `hard1 -> hard2`, `hard2 -> hard1` fails with `BackendConfigurationError` before mutation.
  - `test_a_symlink_to_a_regular_file_is_still_a_valid_hard_link_source`: preserves current behavior.
  - `test_a_symlink_created_in_the_same_operation_set_cannot_be_an_escape_ancestor`: `a -> .`, `escape -> a/dir/../../outside`, hardlink `escape/evil.txt` is rejected before `a` is created; assert `a`, `escape`, and the outside file are absent and pre-existing files are unchanged.
  - `test_a_same_set_symlink_source_is_accepted_in_either_archive_order`: `link.txt -> target.txt`, `hard.txt -> link.txt`, with the hardlink before the symlink in one archive and after it in the other; both succeed.
  - `test_a_hard_link_to_a_same_set_symlink_succeeds_in_both_archive_orders`: `d -> realdir`, `h -> d/file.txt`, with `realdir/file.txt` on disk; both archive orders succeed because the three-phase apply creates `d` before `h`.
  - `test_a_same_set_path_shape_conflict_does_not_replace_files`: `a/b.txt` regular plus `a -> .` symlink plus `keep.txt`; expect `BackendConfigurationError` before mutation, and `keep.txt` unchanged.
  - `test_duplicate_rels_and_symlink_cycles_are_rejected`: duplicate `rel` and a symlink cycle each raise `BackendConfigurationError` before mutation.
  - `test_a_hard_link_first_archive_has_the_same_error_class`: the same operation set with the hardlink first still raises `BackendConfigurationError` before mutation.
  - `test_a_directory_hard_link_source_is_rejected`: a directory source raises `BackendExecutionError` before mutation.
  - Existing symlink, absolute-link, excluded-link, and safe-link tests remain green; the symlink-ancestor escape test still expects `BackendConfigurationError`.
- `tests/test_unit15_logs.py`: `test_overlapping_secrets_are_redacted_longest_first` registers short then long and long then short; neither exposes a suffix. A retained event emitted before a later registration remains as emitted; the test pins that the retained event is unchanged and no unredacted event copy is kept.
- `tests/test_unit15_session.py`: `test_cancel_returning_while_execute_is_in_flight_cannot_succeed` uses a `StepJobRunner` double that sets `_cancelled` and returns a successful exit-0, non-cancelled outcome, then asserts `BackendCancelledError`, not a successful `BackendResult`.

### Adversarial and property-based validation

- `tests/test_unit15_adversarial_teardown.py`:
  - `test_cleanup_and_reaping_split_teardown_failure_boundaries` with explicit `@example` cases for pod-wait failure with a Secret present, Job delete failure, and NetworkPolicy delete failure.
  - `test_proxy_prune_deletes_network_policy_last` with explicit `@example` cases for Service failure and ConfigMap failure.
  - `test_successful_teardown_removes_only_identity_resources`.
  - `test_fake_gateway_default_removal_is_immediate` pins the default immediate-removal behavior.
  - Generated cases over resource presence, failure point, pod termination, deadline, ledger session, `export_completed`, and `abandoned`.
- `tests/test_unit15_adversarial_lock.py`:
  - `test_stale_lock_barrier_has_exactly_one_winner`.
  - `test_killed_holder_is_reacquired_after_exit`.
  - `test_fresh_contenders_have_exactly_one_winner`.
  - `test_lock_file_contents_never_grant_ownership` (generated content-independence generalization of the deterministic leftover-file test above; it is not the cross-process ownership proof).
- `tests/test_unit15_adversarial_export_graphs.py`:
  - `test_generated_link_graphs_match_the_two_sided_oracle`.
  - `test_rejected_graph_leaves_the_mirror_unchanged` (file set, bytes, modes, symlink text, and inode identity).
  - Explicit `@example` cases for a cycle, a symlink ancestor, a policy rejection, a missing source, and a path-shape conflict.
- `tests/test_unit15_adversarial_cancellation.py`:
  - `test_state_machine_covers_wait_phase_cancellation`.
  - `test_harness_reaches_the_in_flight_window`.
  - Adoption reachability is covered by the harness self-check or the existing adoption setup at `tests/test_unit15_jobs.py:299`; it is not claimed as generated coverage.
- `tools/run_kubernetes_adversarial.py`:
  - `test_`-free runner; verifies each file with the environment-selected examples and lock rounds.

## Verification plan

1. Focused tests: `tests/test_unit15_teardown.py`, `tests/test_unit15_recovery_cleanup.py`, `tests/test_unit15_cli.py`, `tests/test_unit15_egress_resources.py`, `tests/test_unit15_export.py`, `tests/test_unit15_logs.py`, `tests/test_unit15_session.py`.
2. Full plugin suite: `tests/test_unit15_*.py`.
3. Full non-Docker suite: `pytest tests/ -m "not docker" -q`.
4. `python3 tools/check_no_em_dash.py` with the changed files passed explicitly, `pytest tests/test_repo_ascii.py -q`, `git add -N` on new files followed by `git diff --check`, and `python3 -m compileall` on the changed plugin and test files. Run a grep over the README and the AIDLC/093 files listed in Files for the old PID/temp-link wording; only `owner_pid` orphan-age mentions may remain.
5. Multi-process lock proof: the recovery and CLI child-process tests must show one process holds the scope while the other refuses with `BackendExecutionError`, and the second acquires only after the first exits. A leftover PID file alone must not block. An in-process holder refuses before opening the file. A simulated `EACCES` from `flock` raises `BackendConfigurationError`. `release_scope` after a failed acquire is a no-op, and an in-process holder refuses before `os.open`.
6. Proxy prune proof: a live proxy pod blocks Service, ConfigMap, and NetworkPolicy deletion under a short shared budget; after the pod is gone, the NetworkPolicy is deleted. A stack without a profile label, a mixed-label stack, and a stack with differing non-empty labels all fail closed. A Service failure leaves the ConfigMap and NetworkPolicy; a ConfigMap failure leaves the NetworkPolicy; a Deployment failure leaves the Service, ConfigMap, and NetworkPolicy. The three proxy delete calls record the shared remaining budget.
7. Export proof: a missing hard-link source, a directory source, and a source outside the write policy all leave every pre-existing file unchanged; chain order does not matter; the hardlink-first archive has the same `BackendConfigurationError` as the symlink-first archive; the symlink-ancestor escape still raises `BackendConfigurationError`.
8. Redaction proof: `abcdef-secret` is fully replaced by `<redacted>` in both registration orders; a later registration does not rewrite a retained event and no unredacted event copy is kept.
9. No public `fabriek.plugin` import, type, or signature change.
10. No new runtime dependency; `fcntl` is stdlib and POSIX.
11. Focused adversarial run: `pytest tests/test_unit15_adversarial_*.py -q` with the default 25 examples and 15 stateful steps. The target is 60 seconds and the hard ceiling is 90 seconds; record the wall clock and example count.
12. Local stress run: `python3 tools/run_kubernetes_adversarial.py --examples 500 --lock-rounds 50 --seed 0`.
13. Generated failures print the Hypothesis seed and example; rerunning with `--hypothesis-seed` reproduces them. Lock-race failures print the round index and are barrier-reproducible, not seed-replayable.
14. The four validation files use no Docker, kind, AKS, network, or credentials.
15. The fake gateway's default immediate removal remains unchanged and is pinned by `test_fake_gateway_default_removal_is_immediate`.
16. The validation suite adds no public `fabriek.plugin` change and no new runtime dependency.

## Out of scope

- Export performance, archive format changes, or policy format changes.
- Public plugin API changes or a new lock abstraction.
- Real kind or AKS execution or validation. The existing kind and AKS tests remain the cluster proof; these fixes do not change successful cluster execution.
- A load or performance benchmark.
- Tar parser byte-level fuzzing; existing malformed archive tests remain.
- Rewriting the existing deterministic tests; they remain the first-line regressions.
- Native Windows lock support; supported Windows is WSL2.

## Sequencing

This is a prerequisite hardening pass before unit 15 can leave PR #47. It lands on the existing `loop/fanout/unit-15` branch, after `292bc7b`.

Order:
1. Shared `teardown.wait_for_pods_absent`, then cleanup and reaping use it.
2. Proxy prune waits for proxy pods and deletes the NetworkPolicy last.
3. Recovery scope lock moves to `fcntl.flock`.
4. Export preflight validates the complete operation graph.
5. Redaction sorts values longest first.
6. Session cancellation return gate and its deterministic test.
7. Shared validation settings, strategies, fake-gateway controls, and lock helper.
8. Generated teardown and proxy validation.
9. Lock barrier and content-independence validation.
10. Export graph oracle and path-shape validation.
11. Cancellation state machine and harness self-check.
12. Local runner and CI default tuning.
13. Focused tests, focused adversarial run, local stress run, full plugin suite, full non-Docker suite, and mechanical checks.

The tests are validation for these fixes, not a separate deliverable. Commit one finding per commit where practical. Do not merge PR #47.

## Decisions (recorded ready)

1. One shared pod-absence function returns remaining names; callers own the error type.
2. Proxy prune deletes Deployment first, waits for profile pod absence, then Service and ConfigMap, with NetworkPolicy last. Every delete uses the remaining cleanup budget. Every stale resource must carry the profile label, and a mixed-label stack fails closed.
3. Recovery scope locking uses a persistent `fcntl.flock` file descriptor, not PID ownership or stale unlink.
4. The lock file is never unlinked by the plugin; the OS releases the lock on process exit.
5. Export preflight validates the complete operation graph before any file replacement.
6. Hard-link sources must be existing regular files or file or hardlink entries in the same operation set; chains are followed and cycles rejected.
7. Missing or unavailable hard-link sources raise `BackendExecutionError`; policy or cycle violations raise `BackendConfigurationError`.
8. Redactions are stored sorted by descending length.
9. No public `fabriek.plugin` change and no new runtime dependency.
10. No kind or AKS evidence is required for this hardening pass; the existing unit-level fakes cover the invariants.
11. `fcntl` is acceptable because Fabriek supports macOS, Linux, and WSL2; native Windows is unsupported.
12. The 091/092 core behavior and the unit-15 requirements are unchanged.
13. Plan 093 Design 11 at 093:87 is superseded by this plan's `fcntl.flock` design; the old PID/temp-link lock must not survive in code or design notes, including 093:87, 093:128, and the AIDLC docs listed in Files. The 093:48 file-list line is not edited. `owner_pid` remains documented as orphan-age input.
14. A proxy name is skipped if any resource's profile label is active; otherwise the name is pruned only when every resource carries the same non-empty `fabriek.io/profile` label. Missing or differing labels fail closed.
15. A symlink source that resolves to a regular file inside the write policy remains a valid hard-link source.
16. Retained events are scrubbed at emit time; a later registration does not rewrite them, and no separate unredacted event copy is kept for rewriting. `_redactions` keeps registered values for future scrubbing. Console output already written is not retractable.
17. A busy scope (`BlockingIOError`/`EWOULDBLOCK`) and same-process contention raise `BackendExecutionError`; `EINTR` is retried; `EMFILE`, `ENFILE`, and `ENOMEM` are execution errors; `EACCES`, `ENOLCK`, and `ENOTSUP` are configuration errors; no unlocked fallback. `release_scope` is a no-op when unheld and closes only the caller's own descriptor. Local POSIX filesystems are supported; network filesystems are a recorded residual.
18. Cleanup and reaping skip PVC deletion after a NetworkPolicy deletion failure.
19. Proxy prune skips ConfigMap and NetworkPolicy after a Service deletion failure, and skips NetworkPolicy after a ConfigMap deletion failure.
20. A pod-wait failure preserves secrets, NetworkPolicy, and PVC in both cleanup and reaping. A Job, pod, or Secret delete failure with the pod gone preserves NetworkPolicy and PVC but may have deleted secrets. A NetworkPolicy failure preserves PVC.
21. The cleanup and reaper tests pin the NetworkPolicy-to-PVC failure boundary; the proxy test pins the Service-to-NetworkPolicy boundary.
22. `KubernetesBackendSession.execute` checks `_cancelled` after clearing `_executing` and before returning, so a cancel that returned while execute was in flight cannot be followed by success.
23. Cancellation linearization is proved in `tests/test_unit15_session.py` by a test double that sets `_cancelled` and returns a successful non-cancelled outcome after `run`; the validation suite draft covers the wait phase, not this terminal window.
24. Export preflight rejects duplicate rels, file-under-link-ancestor conflicts, link-over-directory-created-by-the-set conflicts, symlink cycles, and hardlink cycles before mutation. It builds the complete post-operation namespace, using a pure virtual resolver that mirrors files, then symlinks, then hardlinks. It resolves symlink sources before the write-policy check. Error classes and containment are archive-order independent; a rejection leaves the workspace unchanged.
25. Tests are validation for the fixes in this plan, not a separate deliverable.
26. Teardown validation splits invariants by failure phase; a Job or pod delete failure does not claim to preserve Secrets.
27. Proxy prune validation is a separate model with profile labels, not a run-identity variant.
28. Lock ownership is proved by a stale-lock barrier and a killed-holder acquisition signal; a single-process content property proves only content-independence.
29. Export validation uses a two-sided oracle that encodes production asymmetries, path-shape conflicts, and archive-order invariance; a rejected graph leaves the mirror unchanged by file set, bytes, modes, symlink text, and inode identity.
30. Cancellation validation covers the wait phase; the terminal-versus-result window is pinned by the deterministic session test above.
31. Normal CI uses 25 examples and 15 stateful steps by default; the local runner selects 500 examples and configurable lock rounds through environment variables. No global Hypothesis profile is registered or loaded.
32. The fake gateway's new controls are additive and opt-in; default immediate removal is pinned.
33. The focused validation target is 60 seconds with a 90-second hard ceiling; lower defaults rather than adding a global profile.
34. Decoys differ per selector dimension and snapshots are global, so a dropped selector fails.
35. Validation adds no public `fabriek.plugin` change and no new runtime dependency.

## Review findings (recorded ready)

The fix design and the validation suite were reviewed as two separate drafts before this merge. The review records below retain the draft labels 094 and 095 for traceability; both sets of findings are applied to this single plan.

### Round 1 - structure and coverage

Reviewer session `ses_da9dc44ccffeHkP4rNDU9yt1gU`.

- Critical: the CLI lock tests at `tests/test_unit15_cli.py:129-146` become false under a persistent flock file, and the plan did not list the file. Applied: `tests/test_unit15_cli.py` is now in Files and Tests; the release test asserts the file persists, and the holder test uses a live child process.
- Critical: the export preflight could raise `BackendExecutionError` for a symlink-ancestor escape, breaking the existing `BackendConfigurationError` expectation. Applied: preflight uses two passes, validating all rels and symlinks before hard-link sources; the escape test remains `BackendConfigurationError`.
- Important: preflight omitted `_resolve_target` on hard-link sources, so a source outside the write policy could fail after replacement. Applied: preflight validates every source through `_resolve_target` and `_safe_hardlink`; a new test covers a source outside `write_paths`.
- Important: hard-link chains were validated but not applied in dependency order, so reverse archive order could fail after replacement. Applied: `_apply_operations` applies hard links in dependency order; tests cover both archive orders.
- Important: proxy prune had no shared deadline and the live-pod test would hit the 120-second pytest timeout. Applied: `prune` creates one deadline for the whole prune call; tests use `Timeouts(cleanup_seconds=0.05)` and patch `teardown.time`; the success test drops the pod during Deployment deletion.
- Important: a stale proxy stack without a profile label would wait on a selector that matches nothing. Applied: fail closed before deletion; new test.
- Important: the reaper deletes secrets after a failed pod wait. Applied: reaper skips secrets, NetworkPolicy, and PVC and raises; tests assert secrets remain.
- Minor: no test pinned that release keeps the lock file. Applied: recovery and CLI tests.
- Minor: "before staging" was ambiguous because preflight needs staged entries. Applied: after `_stage`, before any workspace replacement.
- Minor: plan 093 still described the old PID/temp-link lock. Applied: 093 added to Files to mark Design 11 superseded; Decision 13.
- Minor: new export tests did not pin error classes. Applied: tests now name `BackendExecutionError` for missing sources and `BackendConfigurationError` for policy, escape, and cycle.

### Round 1 - assumptions and blind spots

Reviewer session `ses_da9dc44cbffeloa8REBjaDL8rf`.

- Critical: preflight omitted write-policy eligibility for hard-link sources. Applied: `_resolve_target` on every source, plus a source-outside-write-policy test.
- Critical: hard-link chains could not be applied in archive order. Applied: dependency-ordered hard-link application and both-order tests.
- Important: CLI lock tests become false and were not in Files. Applied: CLI file added and tests updated.
- Important: proxy prune budget was per stack and the live-pod test could run 120 seconds. Applied: one shared deadline; short-timeout tests.
- Important: `fcntl.flock` failure and unsupported-filesystem semantics were unspecified. Round 1 applied `BackendConfigurationError` to every failure; round 2 split ordinary contention to `BackendExecutionError`, other failures to `BackendConfigurationError`, and recorded the network-filesystem residual.
- Minor: AIDLC design docs still described stale-PID breaking. Applied: unit-15 domain-entities, business-logic-model, and components are in Files.
- Minor: rejecting symlink sources was an unintended behavior change. Applied: a symlink resolving to a regular in-policy file is allowed; test preserves it.
- Minor: proxy prune had no fail-closed behavior for a missing profile label. Applied: fail closed before deletion; test.
- Minor: longest-first redaction did not cover retained events after a later registration. Round 1 applied a retained-event rewrite, then round 2 withdrew it because it required raw secrets. Final design scrubs at emit time and does not rewrite history.
- Important (from the the validation suite draft structure review, session `ses_da9d8774fffeXTdkmyUjaaMyad`): a cancel that races terminal completion could still return a successful result because `session.py:408-417` checks only `outcome.cancelled`. Applied: Design 7 adds the post-execute `_cancelled` check; `tests/test_unit15_session.py` adds the race regression; Decision 22.
- Critical (from the the validation suite draft assumptions review, session `ses_da9d8774effeBdJWhlcNu9dBsv`): export preflight validated against the pre-apply filesystem, so a symlink created earlier in the same operation set could change a later hard-link ancestor graph and leave a partial mirror. Applied: Design 4 now validates against a virtual post-operation namespace; new same-set symlink test; Decision 24.
- Critical (from the same review): hard-link chains were still applied in archive order. Applied: Design 4 and the existing chain test require dependency order; the validation suite draft generates archive-order permutations.

### Cross-plan - validation suite structure review

Reviewer session `ses_da9d8774fffeXTdkmyUjaaMyad` found that the 095 teardown invariant "deletion failure preserves NetworkPolicy and PVC" was broader than 094: `cleanup.py:143-147` and `recovery.py:298-302` delete NetworkPolicy and then PVC even when NetworkPolicy deletion fails. Applied to 094: Design 6 adds the NetworkPolicy-to-PVC failure boundary and the Service/ConfigMap-to-NetworkPolicy boundary; Tests add the cleanup, reaper, and proxy failure cases; Decisions 18-21. The validation suite draft now scopes the invariant to these exact failures.


### Round 2 - structure and coverage

Reviewer session `ses_da9cfa940ffeN2WMtc82daxk7X`.

- Critical: Design 7 had no `session.py` or `tests/test_unit15_session.py` in Files, Verification, or the focused command. Applied: both files are listed; the focused command includes the session test.
- Critical: the AIDLC `construction/unit-15/functional-design/components.md` path does not exist. Applied: the stale-lock edits now target `aidlc-docs/inception/application-design/components.md:375-377` and `aidlc-docs/construction/unit-15/reuse-analysis.md:93`.
- Critical: retained-event redaction cannot be corrected without keeping raw secrets. Applied: Design 5, Decision 16, and the log test now state that retained events are scrubbed at emit time and are not rewritten; no unredacted event copy is kept.
- Important: the same-loop cancel cannot interleave after `run` returns. Applied: the session test uses a `StepJobRunner` double that sets `_cancelled` after `run` returns; Design 7 and Decision 23 say this proves the return gate, not a scheduler interleaving.
- Important: the reaper secret ordering was missing from Design 6. Applied: Design 6, Files, and Decision 20 now say a pod-wait failure skips secrets, NetworkPolicy, and PVC; the tests assert it.
- Important: the in-order virtual pass made error classes archive-order dependent. Applied: Design 4 now uses two passes over the complete set and a virtual namespace built from all link operations; a hardlink-first test pins the same `BackendConfigurationError`.
- Important: flock contention type changed. Applied: busy and same-process contention are `BackendExecutionError`; other open/lock `OSError` is `BackendConfigurationError`; tests pin both.
- Important: proxy fail-closed was per name, not per resource. Applied: every stale resource must carry the profile label; a mixed-label stack test pins it.
- Minor: Files and focused verification lagged. Applied: Files, focused tests, and the lock proof now include the session test and reacquisition.
- Minor: plan 093 stale-lock text at lines 48 and 128. Applied: Files and Decision 13 include those lines.
- Minor: directory hardlink source was untested. Applied: a directory-source test is added.
- Minor: Goal/Size still said four modules. Applied: Goal and Size now include the isolation/storage boundary and the session return gate.

### Round 2 - assumptions and blind spots

Reviewer session `ses_da9cfa954ffeN6oxyD7lDJFl3c`.

- Critical: the AIDLC components path did not exist. Applied: the stale-lock edits target `aidlc-docs/inception/application-design/components.md:375-377` and `aidlc-docs/construction/unit-15/reuse-analysis.md:93`.
- Critical: retained-event re-scrub was impossible without raw secrets. Applied: Design 5, Decision 16, and the log test now state retained events are scrubbed at emit time and are not rewritten; no unredacted event copy is kept.
- Critical: flock contention was classified as configuration error. Applied: busy and same-process contention are `BackendExecutionError`; other open/lock `OSError` is `BackendConfigurationError`; `release_scope` is a no-op when unheld; `_PROCESS_LOCKS` is checked before flock.
- Critical: the virtual preflight used real-filesystem helpers. Applied: Design 4 specifies a pure virtual resolver that mirrors normalisation, `..`, symlink chains, cycles, and policy, and follows files, then symlinks, then hardlinks.
- Important: symlink hard-link sources did not check the resolved target against write policy. Applied: the source is resolved before the write-policy check; a new test covers a symlink inside `write_paths` pointing outside.
- Important: same-set symlink sources had no application order. Applied: the virtual model and apply order are files, then symlinks, then hardlinks; hardlinks use dependency order.
- Important: two-pass versus one-pass was contradictory. Applied: Design 4 is explicitly two passes over the complete set; the hardlink-first archive test pins the same `BackendConfigurationError`.
- Important: proxy labels were keyed by name and mixed stacks could delete active resources. Applied: names are grouped before active filtering; any active sibling skips the whole name; otherwise every resource must carry the same non-empty label; missing or differing labels fail closed; tests cover the active-sibling and differing-label cases.
- Important: the live-pod test only pinned the NetworkPolicy. Applied: it now asserts Service, ConfigMap, and NetworkPolicy all remain; Deployment, Service, and ConfigMap failure tests pin the boundaries.
- Important: proxy deletes were not bounded by the shared deadline. Applied: `gateway.py` is in Files and the proxy delete calls accept the remaining budget.
- Important: the cancellation test could pass at HEAD. Applied: the test double returns a successful non-cancelled outcome after setting `_cancelled`; the old code would return success.
- Important: flock on network filesystems can silently no-op. Applied: the plan claims local POSIX filesystems only and records the network-filesystem residual.
- Important: the same-set symlink test duplicated existing coverage. Applied: it asserts `a`, `escape`, and the outside file are absent and pre-existing files are unchanged.
- Minor: Verification 4 did not run `test_repo_ascii.py` as pytest. Applied.
- Minor: cleanup secret preservation already passed at HEAD. Applied: the test notes the reaper case is the new regression.
- Minor: `owner_pid` remains used for orphan age. Applied: the domain-entities edit keeps that description; Decision 13 records it.
- Minor: proxy ConfigMap failure had no deterministic 094 test. Applied: a ConfigMap failure test is added.
### Round 3 - structure and coverage

Reviewer session `ses_da9bd9d59ffeJabhCBkahuUp4L`.

- Critical: `tests/test_unit15_session.py` was still absent from Files. Applied: added to Files; the focused command already names it.
- Critical: `tests/support/unit15_fake_gateway.py` was only read-only context although the proxy timeout calls require it. Applied: moved to Modify with optional proxy delete timeouts, a Deployment-to-pod drop control, and controlled removal; the local `deny` overrides are updated to accept the timeout keyword.
- Important: the export virtual model's symlink-then-hardlink apply order was asserted but not proven for a valid same-set symlink source. Applied: Design 4 now requires files, then symlinks, then hardlinks in dependency order; a same-set symlink source test covers both archive orders.
- Important: the phrase "affected by any symlink operation" was overbroad. Applied: only escaping or policy-violating symlink operations trigger `BackendConfigurationError`; a valid in-policy same-set symlink source is accepted.
- Minor: the AIDLC components lines are 375-377, not 371-376. Applied.
- Minor: the proxy deadline was described as per stack and whole call. Round 3 structure applied one budget per stale stack; round 3 assumptions corrected this to one budget for the whole prune call, shared by every stale stack, with every delete and wait using the remaining budget.
- Minor: a Service failure was not stated to skip the ConfigMap. Applied: Service failure skips ConfigMap and NetworkPolicy; ConfigMap failure skips NetworkPolicy.
- Minor: the Job-delete test did not name cleanup versus reaping. Applied: the test now covers both.
- Minor: Verification 5 claimed `release_scope` after a failed acquire and an `os.open` guard without tests. Applied: both tests added.
- Minor: "no raw secret copies" was inaccurate because `_redactions` retains raw values for future scrub. Applied: wording changed to no unredacted event copy; the retained event is unchanged.
- Minor: Verification 4 had no grep for the README/AIDLC/093 stale-lock edits. Applied: added.
- Minor: no test asserted the remaining budget reaches the three proxy deletes. Applied: `test_proxy_delete_timeouts_share_the_remaining_budget` and gateway `_delete` threading.
- Minor: sequencing had no session gate step. Applied: step 6 added.
- Minor: mixed-label coverage did not reject differing non-empty labels. Applied: uniform-label rule and test.
- Minor: Decision 13 said "two AIDLC design documents" while Files lists four. Applied: "the AIDLC docs listed in Files".



### Round 3 - assumptions and blind spots

Reviewer session `ses_da9bd9d59ffdtEl5rOxO5nRfm9`.

- Critical: a mixed-label stack with an active sibling could still delete the active stack. Applied: group by name before active filtering; skip the whole name if any resource is active; otherwise require one consistent non-empty label; add `test_prune_skips_a_stack_with_an_active_sibling`.
- Critical: export preflight did not model path-shape conflicts, so a conflicting archive could partially mutate the mirror. Applied: reject duplicate rels, file-under-link-ancestor, link-over-directory-created-by-the-set, symlink cycles, and hardlink cycles before mutation; add `test_a_same_set_path_shape_conflict_does_not_replace_files`.
- Critical: the fake gateway was listed read-only but must accept the proxy timeout keywords. Applied: fake gateway is Modify, accepts timeouts on ConfigMap/Service/Deployment deletes, adds a Deployment-to-pod drop control, and the local `deny` overrides accept the timeout keyword.
- Important: the proxy cleanup deadline was contradictory and did not cover the NetworkPolicy delete or the list/get calls. Applied: one deadline for the whole prune call; pass the remaining budget to NetworkPolicy delete and to the pod-list/absence getters; add `test_two_stale_stacks_share_one_prune_budget`.
- Important: a valid hard link whose source is a same-set symlink was not pinned in both archive orders. Applied: three-phase apply and `test_a_hard_link_to_a_same_set_symlink_succeeds_in_both_archive_orders`.
- Important: flock error classification and release ownership were underspecified. Applied: `EINTR` retried; `EMFILE`/`ENFILE`/`ENOMEM` execution errors; `EACCES`/`ENOLCK`/`ENOTSUP` configuration errors; each ledger releases only its own descriptor; add `test_two_ledgers_release_only_their_own_scope`.
- Important: plan 093's superseded Design 11 target was wrong. Applied: 093:87 is the Design 11 edit; 093:128 is the test-list correction; 093:48 is not edited.
- Minor: `fcntl.flock` was marked Verified without tests. Applied: marked Unverified, resolved by Verification 5 on macOS and Ubuntu.
- Minor: the Job-delete Secret state was vague. Applied: the deterministic test creates a Secret and asserts exact deletion/preservation in cleanup and reaping.
- Minor: the symlink source test name was ambiguous. Applied: renamed to a hard link whose source symlink resolves outside the write policy.
- Minor: "no raw secret" was inaccurate because `_redactions` keeps values. Applied: wording changed to no separate unredacted event copy; `_redactions` is stated explicitly.
- Minor: the write-policy tightening for a hard link to a regular source outside `write_paths` was unrecorded. Applied: recorded as an accepted operator-visible change in Assumptions and Decision 7.
- Minor: `git diff --check` skipped untracked files. Applied: `git add -N` before the check.
- Minor: the out-of-scope sentence said cluster behavior only changed for proxy teardown. Applied: cleanup/reaping failure behavior is named too.

### Validation suite - Round 1 - structure and coverage

Reviewer `ses_da9d8774fffeXTdkmyUjaaMyad`.

- Critical: pyproject cannot define a Hypothesis profile. Applied: profiles were initially moved to `tests/conftest.py`; round 2 replaced that with per-test environment settings so CI actually applies 25 examples.
- Critical: the blanket teardown invariant contradicted cleanup/reaper. Applied: round 2 split the invariants by failure phase.
- Important: proxy prune invariants were overgeneralized. Applied: proxy is a separate model with profile labels and no run-identity or `api_seconds` assertions.
- Important: lock tests did not reproduce the stale race. Applied: stale-lock barrier plus loser marker and `BackendExecutionError`; removed the claim that every lock test fails on the old PID lock.
- Important: tests duplicated 094. Applied: existing deterministic cases remain first-line; 095 keeps generated properties and one harness self-check.
- Important: CI example count was unresolved. Applied: default 25 examples, 15 stateful steps, 60-second budget, recorded wall clock.
- Important: cancellation linearization was missing. Applied: plan 094 gets the post-execute `_cancelled` check; 095 states the state machine covers the wait phase only.
- Minor: wrong session path, `test_repo_ascii.py` invocation, runner seed, redaction test, export write/cache paths, rejected alternatives, fake-gateway ownership. Applied where applicable.

### Validation suite - Round 1 - assumptions and blind spots

Reviewer `ses_da9cfa93fffeqds2ZLbUrf6tM6`.

- Critical: CI never applies the profile. Applied: removed the global profile design and moved the example count to environment-selected per-test settings.
- Critical: teardown secrets invariant was too broad. Applied: split by failure phase; Secret preservation is only asserted for pod-wait failure.
- Critical: cancellation terminal-versus-result window was unreachable. Applied: 095 covers the wait phase; 094 owns the deterministic post-execute test.
- Important: 0.2-second deadline left one pod-wait pass. Applied: 0.5 seconds and a success case that drops the pod during the first pass.
- Important: proxy success needed a Deployment-to-pod-drop primitive. Applied: listed in fake-gateway controls.
- Important: `delete_job` could block five seconds. Applied: fake `delete_job` honours the supplied timeout; never-terminating job pods are excluded.
- Important: failure boundaries were probabilistic at 25 examples. Applied: explicit `@example` cases for each boundary.
- Important: export oracle was not independent. Applied: two-sided oracle with policy asymmetries and file-set/bytes/modes/symlink/inode comparison; round 3 replaced order sensitivity with archive-order invariance.
- Important: stale-lock barrier lacked rendezvous and pinned exception. Applied: loser marker and `BackendExecutionError`.
- Important: killed-holder test could pass without acquisition. Applied: acquired marker before SIGKILL and bounded poll after wait.
- Important: cancellation PVC invariant omitted the job-started gate and abandonment. Applied: gate and direct harness abandonment; ledger persistence explicitly out of scope.
- Important: five named cancellation tests duplicated existing coverage. Applied: removed them; state machine plus harness self-check only.
- Important: runner flags could not be honoured. Applied: environment-selected settings; flags set the environment before pytest.
- Important: decoys and snapshots were under-specified. Round 1 added session-only decoys; round 3 corrected them to per-selector dimensions and global snapshots because session-only decoys could not catch dropped scope, run, or managed-by labels.
- Important: 094 was marked verified although unimplemented at HEAD. Applied: marked as prerequisite, with the old behavior named.
- Minor: ordered log, timeout observation, lock-content generalization, untracked em-dash paths, state-machine preconditions and cleanup. Applied.

### Validation suite - Round 2 - structure and coverage

Reviewer `ses_da9cfa940ffdeIAuklgmWKnS1K`.

- Critical: teardown invariant still claimed Secret preservation for Job/pod failures. Applied: split invariants.
- Critical: CI profile was not applied. Applied: environment settings with default 25 examples; no profile.
- Critical: default 200 ms deadline collided with 0.2-second sleeps. Applied: `deadline=None`, 0.5-second cleanup, `delete_job` timeout control.
- Important: cancel-during-pod-resolution was vacuous with a synchronously ready pod. Applied: `LateReady` and `NoPod` controls in support.
- Important: cancellation tests duplicated existing coverage. Applied: removed duplicates.
- Important: runner `--examples` and `--lock-rounds` were no-ops. Applied: environment transport.
- Important: 094 was described as verified. Applied: prerequisite status.
- Important: five-second job wait could blow the budget. Applied: timeout-honouring fake `delete_job`.
- Important: close bound did not include `delete_job` latency. Applied: invariant narrowed to bounded delete latency; the test uses a bounded fake delete.
- Minor: Decision 11 ownership, missing `test_isolation_pbt.py`, decoys, old-lock claim, default immediate removal, lock-content overlap. Applied.

### Validation suite - Round 2 - assumptions and blind spots

Reviewer `ses_da9cfa93fffeqds2ZLbUrf6tM6`.

- Critical 1: CI never applies the profile. Applied: per-test environment settings; no global profile.
- Critical 2: teardown invariant too broad. Applied: split by phase.
- Critical 3: cancellation terminal-versus-result window unreachable. Applied: wait-phase state machine; 094 owns the deterministic post-execute test.
- Important 4: 0.2-second deadline left one pass. Applied: 0.5 seconds and first-pass pod drop.
- Important 5: proxy success needed Deployment-to-pod drop. Applied: fake control listed.
- Important 6: five-second job wait. Applied: timeout-honouring fake delete; no never-terminating job pods.
- Important 7: probabilistic boundaries. Applied: explicit `@example` cases.
- Important 8: export oracle asymmetries. Applied: policy and order encoding; full mirror comparison.
- Important 9: stale-lock barrier rendezvous and loser exception. Applied.
- Important 10: killed-holder acquisition signal. Applied.
- Important 11: PVC job-started gate and abandonment. Applied.
- Important 12: five duplicate cancellation tests. Applied: removed.
- Important 13: runner flag transport. Applied: environment variables.
- Important 14: decoy and snapshot scoping. Applied.
- Important 15: 094 marked verified. Applied: prerequisite status.
- Minor: ordered log, timeout timestamps, lock-content generalization, untracked em-dash paths, state-machine preconditions and cleanup. Applied.

### Validation suite - Round 3 - structure and coverage

Reviewer `ses_da9c6fc61ffeGyypZUNDLZpaVC`.

- Critical: the decoy model could not catch dropping `managed-by`, `scope`, or `run`, and `entry` is not a selector label. Applied: per-dimension decoys and a global snapshot.
- Critical: export order sensitivity contradicted plan 094's archive-order independence. Applied: archive-order invariance of the result and error class.
- Important: Decision 12's "only" conflicted with the cleanup NetworkPolicy-to-PVC boundary. Applied: scoped to the cancellation path.
- Important: the reaper gate and ledger identity dimensions were absent. Applied: `TeardownCase` includes ledger session, `export_completed`, and `abandoned`.
- Important: the fake proxy delete methods lacked timeout parameters. Applied: optional `timeout` on config map, service, and deployment deletes.
- Important: the fresh-contender lock race had no named test. Applied: `test_fresh_contenders_have_exactly_one_winner`.
- Important: the default-immediate-removal claim had no test. Applied: `test_fake_gateway_default_removal_is_immediate`.
- Important: the two-sided oracle was undefined and omitted `cache_paths` and the symlink-entry skip. Applied: explicit oracle definition and those rules.
- Important: deadline and never-terminating combinations could blow the budget. Applied: 0.5/1.0-second deadlines, never-terminating step/provision/transfer pods only, no job pods.
- Minor: verification traceability, lock-content overclaim, and `delete_job` `timeout=None` default. Applied.

### Validation suite - Round 3 - assumptions and blind spots

Reviewer `ses_da9c6fc75ffe8Uvcoukyp3XFjL`.

- Critical C1: fake gateway lacked optional `timeout` on proxy ConfigMap, Service, and Deployment deletes. Applied: Files now names those signatures and the timeout is accepted/recorded.
- Critical C2: export oracle asserted archive-order sensitivity. Applied: archive-order invariance of result and error class; symlink entry skip versus target rejection is explicit.
- Important I3: short/normal deadline dimension contradicted fixed 0.5 seconds. Applied: fixed 0.5/1.0-second deadlines; expiry forced by a never-terminating step/provision/transfer pod; no job-owned pod.
- Important I4: fresh-contender race had no hold barrier. Applied: same hold-until-loser-attempts rendezvous for every round; bounded child joins.
- Important I5: stale-lock barrier was described in pre-094 PID-owner terms. Applied: leftover file contents are irrelevant; winner holds flock; loser gets `BackendExecutionError`; dead-PID only legacy diagnostics.
- Important I6: symlink asymmetry was at the wrong level. Applied: entry rel outside `write_paths` is skipped; target checks containment/exclusions but not `write_paths`; hard-link source checks write policy.
- Important I7: cancellation lacked a job-existence precondition. Applied: delete invariant gated on a Job existing; pre-start cancel yields `BackendCancelledError` without a delete.
- Important I8: default immediate-removal pin was claimed but absent from Tests. Applied: `test_fake_gateway_default_removal_is_immediate` is in the teardown test list.
- Minor: lock content property is single-process. Applied: renamed to content-independence; barrier is the ownership proof.
- Minor: adoption reachability. Applied: explicit harness self-check or existing `tests/test_unit15_jobs.py:299` setup.
- Minor: 60-second budget too tight. Applied: 60-second target, 90-second hard ceiling.
- Minor: plan 094 marked verified. Applied: prerequisite/specification wording.
- Minor: untracked `git diff --check`. Applied: `git add -N` before the check.
- Minor: support sys.path. Applied: Read section names `tests/test_unit15_jobs.py:11`; new modules use the same pattern.
- Minor: `_NoPod` range. Applied: `143-179`.
