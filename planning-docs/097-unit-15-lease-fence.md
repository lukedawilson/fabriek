# Unit 15 Lease protocol and live fence - Plan

> **Status: COMPLETED**

**Goal:** Replace the plugin's ad-hoc Lease acquisition, asyncio renewal, and lagging `lost` flag with a contested-holder Lease protocol, independent heartbeats, a live `get_lease` fence immediately before every destructive call, and a prepared-PVC marker. The run Lease is the cross-machine authority; the local guard is a same-machine guard; the profile Lease serialises proxy ensure and activation for one egress profile. The fence is a best-effort guard, not a distributed transaction. The plan accepts the residual window between the fence check and the API call and states its worst outcomes explicitly: a stale holder can delete an adopted active Job or, through `reset`, a PVC, and those losses are not repaired by the reaper.

**Size:** Large. One new concurrency maintenance module, Lease and heartbeat changes, prepare/reacquire lifecycle, seed quarantine, job/cleanup/reaper fencing, CLI maintenance ordering, gateway factory, committed TLA model, and tests.

**Tech stack:** Python 3.12, `kubernetes` 36.0.3, `coordination.k8s.io/v1` Lease, `threading`, `asyncio`, pytest, Hypothesis, TLA+/TLC.

## Evidence

- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/lease.py` acquires with a check-create-update loop and `time.sleep(0.5)`. A 409 from `create_lease` or `update_lease` escapes as `BackendExecutionError("Kubernetes resource conflict")` because `cluster/gateway.py:180-195` translates every 409 the same way. Renew and release have no conflict handling. `_parse` returns `0.0` for an empty or malformed `renewTime`, so a corrupt Lease is treated as expired and can be taken over.
- `session.py:201-203` returns `_prepared_workspace` before `_guard.acquire()` and `_lease.acquire()` at `:206`. A repeated prepare can report success after the run Lease is lost. `_prepared` is never cleared and `_prepared_epoch` does not exist.
- `RunSupervisor` renews with asyncio tasks in `concurrency/supervisor.py`. `_do_prepare` and `_do_export` run synchronous archive and transfer work on the same loop, so a long transfer can starve renewals and allow takeover.
- `session.py:209-246` performs recovery, profile acquire, reference publish, proxy ensure, activation, NetworkPolicy apply, and the adopted success return without a fence after each step. A 600s recovery can outlive the 30s run Lease. `ProfileSupervisor.ensure` also waits up to 120s for proxy readiness with only the run Lease fenced; the profile Lease can expire during that wait.
- `session.py:89-116` builds `_lease`, `_reference`, `_reaper`, and `_profile_supervisor` once, then `_adopt_prior` calls `_reconfigure` at `:155` and rebuilds only volume, transfer, jobs, proxy, NetworkPolicy, and cleanup. The reference and reaper keep the new session identity instead of the adopted claim, so an adopted run publishes and reaps under the wrong session labels.
- `jobs.py` deletes Jobs on timeout and cancel without a fence (`:146-170`, `_delete_active` at `:307-316`, `cancel_active` at `:318-327`). `_delete_active` swallows every delete failure and calls `_on_finished` even when the Job remains. `cancel_active` deletes directly from `session.cancel`, outside the command queue, and wraps a Lease failure in a plain `BackendExecutionError`.
- `StepJobRunner.adopt` can adopt an active Job recorded in the ledger. A stale holder that passed a fence before losing the Lease can then delete that Job through `_delete_active` or `cancel_active`. `OrphanReaper.recover` cannot adopt a deleted Job. A stale `reset` can likewise delete the PVC. Neither loss can be re-ensured, so the residual window is a real loss, not a repaired event.
- `session.py` persists the ledger only after a successful seed (`:262-271`). A seed failure leaves a PVC with no ledger entry. `recovery.py` has no `list_pvcs` gateway method, and `_recover_unledgered` uses `run_selector()`, which selects `fabriek.io/run` only and omits the session label. It cannot find an unledgered PVC, and it cannot record which session owned one.
- The profile Lease has no single owner. The session acquires it around ensure/publication/activation while `ProfileSupervisor` only wraps acquire/release. The reference heartbeat is a second writer to the reference and currently recreates a missing ConfigMap, which is forbidden by this plan.
- `KubernetesClientFactory.create` at `gateway.py:198-231` calls global `config.load_kube_config` and `Configuration.get_default_copy()`. `RealClusterGateway` constructs `CoreV1Api()` and the other API classes without an `ApiClient`, so they use the global default. A heartbeat thread cannot safely share the session gateway.
- `cleanup.py:69-95` and `recovery.py:187-230` delete several resources after one guard check. `CleanupCoordinator.execute` catches every exception and aggregates it into `BackendCleanupError`, so a `LeaseLostError` is swallowed. A fence before a batch does not cover each delete; a loss in the check-to-delete window is possible.
- `LedgerEntry.from_json` fills missing fields with dataclass defaults. A new `prepared` field must default to unknown, not `False`, or every old preserved entry becomes reset-eligible.
- `settings.py:104-120` hashes `egress_profile`, `proxy_image`, and `proxy_port` but not `egress_profiles`; changing a profile target set therefore leaves the settings hash unchanged and lets a preserved run reattach under a different egress policy.
- `cluster/gateway.py:87-93` `PvcState` has no `uid`; a recreated PVC with the same name is indistinguishable from the original claim. Plan 100 records `pvc_uid` in its seed baseline, so the gateway must supply it.
- `cli.py:199-216` loads the ledger and acquires the Lease with an operator PID holder. `:237-254` ignores `OrphanReport.failed` and prints success after a failed reap. `reset` has no local lock and releases the Lease without stopping a heartbeat.
- The TLA model at `.fsm/unit-15-lease-fence/fsm/LeaseContention.tla` models the real check-then-act fence and passes TLC. It is a single-run model; it does not model a second independent run contending for the profile Lease, profile Lease expiry, or the no-run prune holder.

## Files

**Create:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/maintenance.py` (`LeaseHeartbeat`, `ReferenceHeartbeat`, `new_holder`, `GatewayFactory`, `Fence`, `ProfileLeaseHandle`).
- `tests/test_unit15_concurrency_maintenance.py`.
- `tests/test_unit15_concurrency_contention.py`.
- `tests/test_unit15_concurrency_profile_lease.py`.
- `tests/test_unit15_gateway_factory.py`.
- `tests/test_unit15_gateway.py` (real gateway API-client, status, uid, annotation, and 409 tests; owned by this plan).
- `tests/test_unit15_gateway_delete.py`.
- `tests/test_unit15_gateway_conflict.py`.
- `tests/test_unit15_prepare_reacquire.py`.
- `tests/test_unit15_seed_quarantine.py`.
- `tests/tla/LeaseContention.tla`.
- `tests/tla/LeaseContention.cfg`.

**Modify:**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/lease.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/keys.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/supervisor.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/references.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/local_guard.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/session.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/execution/jobs.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cleanup.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/recovery.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cli.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/cluster/gateway.py` (`PvcState.uid`, `PvcState.labels`, `PvcState.annotations`, `LeaseState.annotations`, `list_pvcs`, `patch_pvc_metadata`, ConfigMap 409 mapping).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/volume.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/provider.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/credentials.py` (`gateway_factory`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/settings.py` (egress profile digest in `settings_hash`).
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/errors.py` (`LeaseLostError`, `LeaseConflictError`, `ReferenceConflictError`, `WorkspaceQuarantineError`).
- `tests/support/unit15_fake_gateway.py`.
- `tests/test_unit15_concurrency_lease.py`.
- `tests/test_unit15_concurrency_supervisor.py` (exists; update, do not create).
- `tests/test_unit15_concurrency_local_guard.py` (exists; update, do not create).
- `tests/test_unit15_concurrency_keys.py` (exists; update, do not create).
- `tests/test_unit15_concurrency.py` (exists; update lease-name expectations).
- `tests/test_unit15_settings.py` (exists; update settings hash tests).
- `tests/test_unit15_session.py`.
- `tests/test_unit15_session_wiring.py`.
- `tests/test_unit15_cli.py`.
- `tests/test_unit15_recovery_cleanup.py`.
- `tests/test_unit15_concurrency_faults.py`.
- `tests/test_unit15_concurrency_references.py`.
- `tests/test_unit15_adoption.py`.
- `tests/test_unit15_workspace.py`.
- `tests/test_unit15_conformance.py`.
- `tests/test_unit15_docs.py`.
- `plugins/fabriek-kubernetes/README.md`.
- `plugins/fabriek-kubernetes/CONCURRENCY.md`.
- `aidlc-docs/construction/unit-15/functional-design/business-rules.md` (BR-SESS-04, BR-CANCEL-12, BR-CANCEL-15, BR-WS-20).

**Delete:**
- The operator-PID holder string in `cli.py`.
- The `time.sleep(0.5)` polling loop and `_parse` returning `0.0` on invalid timestamps in `lease.py`.
- The asyncio `_renew_lease` and `_renew_reference` methods in `supervisor.py`; replace them with the maintenance heartbeats.
- `KubernetesClientFactory` and the global `config.load_kube_config` / `Configuration.get_default_copy()` path; the new `GatewayFactory` replaces them.
- Local-guard PID writes.
- `_check_lease` calls that only run at the start of a command and nowhere else; replace each with a fence at the mutation.
- `RunReferenceStore.recreate` if no caller remains; the reference heartbeat never recreates.
- `_delete_active`'s blanket `except Exception: pass`; a delete failure must preserve `_active`.
- `close`, cleanup, and Job-delete paths that are not fenced.

**Read (context only):**
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/identity.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/concurrency/state.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/egress/proxy.py`.
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/workspace/transfer.py` (098 owns its changes).
- `aidlc-docs/construction/unit-15/functional-design/business-rules.md`.

## Contracts

The following signatures are the minimum interface the implementation must expose. They are plugin-local; none is added to `fabriek.plugin`.

```text
new_holder(kind: str) -> str
    returns "{kind}:{uuid4().hex}", never a PID and never a run id alone

@dataclass(frozen=True)
class AcquireResult:
    holder: str
    reacquired: bool
    resource_version: str
    epoch: int

class LeaseGuard:
    def acquire(self) -> AcquireResult
    def renew(self) -> AcquireResult
    def release(self) -> None
    def check(self) -> None

def parse_renew_time(value: str) -> float | None
def lease_live(state: LeaseState, settings: LeaseSettings,
               now: float) -> bool

class LeaseHeartbeat:
    def __init__(self, guard: LeaseGuard, interval: float,
                 lost: threading.Event,
                 stop: threading.Event | None = None) -> None
    def start(self) -> None
    def stop(self, timeout: float | None = None) -> None

class ReferenceHeartbeat:
    def __init__(self, store: RunReferenceStore, interval: float,
                 lost: threading.Event,
                 stop: threading.Event | None = None) -> None
    def start(self) -> None
    def stop(self, timeout: float | None = None) -> None

class Fence:
    def __init__(self, lost: threading.Event,
                 check: Callable[[], None]) -> None
    def __call__(self) -> None

class GatewayFactory(Protocol):
    def create(self) -> ClusterGateway

class RunSupervisor:
    def __init__(self, queue: CommandQueue,
                 lease_heartbeat: LeaseHeartbeat,
                 reference_heartbeat: ReferenceHeartbeat | None,
                 lease_lost: threading.Event,
                 reference_lost: threading.Event) -> None
    def start_lease_heartbeat(self) -> None
    def start_reference_heartbeat(self) -> None
    def stop_reference_heartbeat(self) -> None
    def stop_lease_heartbeat(self) -> None
    def stop(self) -> None

class OrphanReaper:
    def __init__(self, gateway: ClusterGateway,
                 identity: ResourceIdentity,
                 ledger: RecoveryLedger,
                 settings: KubernetesSettings,
                 fence: Fence | None = None) -> None
    def recover(self, *, entry: LedgerEntry | None = None,
                own_claim: bool = False) -> OrphanReport
    def reap(self, *, abandon: bool,
             entry: LedgerEntry | None = None) -> OrphanReport

@dataclass
class ProfileLeaseHandle:
    lease: LeaseGuard
    heartbeat: LeaseHeartbeat
    lost: threading.Event
    def assert_live(self) -> None
    def __enter__(self) -> "ProfileLeaseHandle"
    def __exit__(self, exc_type, exc, tb) -> None

class ProfileSupervisor:
    def __init__(self, proxy, settings: KubernetesSettings,
                 factory: GatewayFactory,
                 run_fence: Fence | None = None) -> None
    def ensure(self, profile, reference: RunReferenceStore) -> None
    def hold(self, profile_label: str) -> ProfileLeaseHandle

@dataclass(frozen=True)
class VolumeState:
    created: bool
    prepared: bool
    quarantine: bool
    generation: int
    uid: str

@dataclass(frozen=True)
class PvcState:
    name: str
    namespace: str
    requested_size: str
    bound_size: str | None = None
    phase: str = "Pending"
    storage_class: str = ""
    uid: str = ""
    labels: Mapping[str, str] = field(default_factory=dict)
    annotations: Mapping[str, str] = field(default_factory=dict)

class LeaseLostError(BackendExecutionError):
    def __init__(self, message: str, *,
                 partial: object | None = None) -> None
```

`LeaseLostError.partial` is the plugin-local partial-deletion exception payload. Plan 100 defines the concrete `MirrorReport` type and assigns it; 097 keeps the attribute opaque and never imports the workspace package. No field is added to `ExportReport`.

`ClusterGateway` gains:

```text
list_pvcs(namespace: str, selector: str) -> tuple[PvcState, ...]
patch_pvc_metadata(name: str, namespace: str,
                   annotations: Mapping[str, str],
                   resource_version: str | None = None) -> PvcState
```

`LeaseState` gains `annotations: Mapping[str, str]`. `LedgerEntry` gains `prepared: bool | None = None`, `prepared_generation: int = 0`, and `quarantine: bool = False`. Plan 098 owns `adopted`; plan 100 owns `pvc_uid` and the durable seed baseline.

## Design

1. **Lease key, holder, epoch, and result.** The run Lease is `fk-lock-run-<run_id>` in the selected namespace. The profile Lease is `fk-lock-profile-<profile_label>`. Names come from `concurrency/keys.py`; run IDs are normalised or hashed to a DNS-1123 label. The run Lease carries `fabriek.io/run=<normalized run>` and `fabriek.io/profile=<run profile>`; the profile Lease carries `fabriek.io/profile=<profile label>` and `fabriek.io/role=profile-lease` and no `fabriek.io/run`, so prune cannot self-match. A holder is a fresh random token from `new_holder("run")`, `new_holder("profile")`, or `new_holder("operator")`, never a PID and never a run ID alone. The Lease carries `fabriek.io/epoch` in `metadata.annotations`. `AcquireResult(holder, reacquired, resource_version, epoch)` lives in `lease.py`. `_manifest(epoch)` writes the epoch annotation and `renew` preserves it.
   - A same-holder, unexpired no-op acquire returns the stored epoch unchanged and `reacquired=False`. It does not increment the epoch. This is what makes the repeated-prepare early return reachable.
   - A create starts at epoch 1 and returns `reacquired=False`.
   - A takeover of an expired Lease, whether same-holder or another holder, writes `stored epoch + 1` and returns `reacquired=True`.
   - A Lease with no epoch annotation is epoch 0 when read and becomes 1 on the next create or takeover.
   - `renew` keeps the epoch; it never increments. `check` compares the holder and expiry only.

2. **Contested acquire and conflict types.** `LeaseGuard.acquire()` reads the Lease; creates it when absent; accepts a same-holder Lease only when it is unexpired; updates an expired Lease with the observed `resourceVersion`; and retries on `LeaseConflictError` or a stale `resourceVersion` by re-reading. It retries only conflicts. The retry window is `acquire_timeout_seconds`, measured on a monotonic clock, with bounded exponential backoff and jitter capped at 1s; it never uses `time.sleep(0.5)` as the loop. A same-holder expired Lease is renewed or taken over with a new epoch, never accepted as still owned. `renew()` and `release()` retry a stale `resourceVersion` once, then fail with `LeaseLostError`; `release` treats an absent Lease as success. `check()` performs a live `get_lease`, verifies the holder and expiry, and raises `LeaseLostError` when ownership is gone. `LeaseConflictError` is the dedicated 409 type for Lease create, update, and delete only. `ReferenceConflictError` is the dedicated 409 type for ConfigMap patch and delete only. `ClusterGateway` maps 409 to those types at those methods; every other 409 remains a generic `BackendExecutionError`. `RunReferenceStore` retries `ReferenceConflictError` once by re-reading the ConfigMap and retrying with the fresh `resourceVersion`, then raises.

3. **Live expiry helper.** `lease_live(state, settings, now)` returns `False` only when it can prove the Lease is dead. `parse_renew_time` returns `None` for an empty, blank, or malformed timestamp; `lease_live` then returns `True` with a warning, never `0.0` and never expired. A missing or non-positive `leaseDurationSeconds` also returns `True`. `LeaseGuard._expired` is `not lease_live(...)`, so a corrupt Lease cannot be taken over. `check()` treats a malformed own `renewTime` as live, and `renew()` rewrites a valid timestamp. Prune treats a malformed run Lease as live and therefore preserves the stack.

4. **Gateway factory.** `CredentialResolver.gateway_factory(settings)` validates credentials once and returns a `GatewayFactory` that captures the kubeconfig path or content, context, and namespace. Each `create()` constructs a fresh `client.Configuration`, loads the kubeconfig with `config.load_kube_config(client_configuration=configuration, ...)` (never the global default), constructs `client.ApiClient(configuration=configuration)`, and passes that same `ApiClient` to every API class. `RealClusterGateway` accepts `api_client` and builds `CoreV1Api(api_client=...)`, `BatchV1Api(api_client=...)`, and every other API class from it. The factory never calls `Configuration.get_default_copy()` and never mutates the global configuration. `KubernetesClientFactory` is removed; the provider and CLI build gateways through `CredentialResolver.gateway_factory(settings)`. The session uses one gateway from the factory; `StepJobRunner` receives a separate `log_gateway` for the log pump; a test asserts the pump gateway is a distinct object.

5. **Heartbeats and their ownership.** `LeaseHeartbeat` and `ReferenceHeartbeat` are daemon threads. `LeaseHeartbeat` owns its own `LeaseGuard` built with the same holder token as the session guard, shares a `threading.Event` `lease_lost` with the session fence, renews every `lease_renew_seconds`, and waits with `stop_event.wait(interval)` or `Event.wait`, never `time.sleep`. On a renewal exception it calls `guard.check()` once. If `check()` succeeds, the renewal failure is transient and `lease_lost` is not set; the loop continues. If `check()` raises `LeaseLostError`, the heartbeat sets `lease_lost` and stops. Any other `check()` failure is treated as transient and retried at the next interval. `ReferenceHeartbeat` owns a separate `RunReferenceStore` built from the same run key, session id, owner token, and profile label, with its own gateway. It renews only the ConfigMap every `reference_renew_seconds` (30s), never recreates it, and sets `reference_lost` and stops only when `is_live()` confirms the reference is gone; a failing or exception-raising `is_live()` is retried, not treated as lost. A reference failure never raises `LeaseLostError`. Both heartbeats expose `start()` and `stop()`, and `stop()` joins before returning. `start()` is idempotent: a second call while the thread is alive returns without creating another thread, so a repeated prepare cannot duplicate a heartbeat.

6. **RunSupervisor role and construction order.** `RunSupervisor` remains as the owner of the command queue and of the two heartbeat lifetimes. It has `start_lease_heartbeat()`, `start_reference_heartbeat()`, `stop_reference_heartbeat()`, `stop_lease_heartbeat()`, `stop()`, and the shared `lease_lost` and `reference_lost` events; `stop()` stops the reference heartbeat first, then the lease heartbeat. It does not renew in asyncio and does not own a `LeaseGuard` of its own. The session builds state in this order: settings, gateway, log gateway, ledger, holder, `RunKey`, `LeaseGuard`, lost events, `Fence`, then `_bind_claim(identity)`, then `CommandQueue`, then `_bind_supervisor(queue)`, then `LocalWorkspaceGuard`. `_bind_claim(identity)` rebuilds every claim-bound object: `RunVolume`, `WorkspaceTransfer`, `StepJobRunner` (with `log_gateway`), `EgressProxyInstaller`, `NetworkPolicyFactory`, `CleanupCoordinator`, `RunReferenceStore`, `OrphanReaper`, and `ProfileSupervisor`. `_bind_supervisor(queue)` constructs a fresh `RunSupervisor` with a `LeaseHeartbeat` over a new `LeaseGuard` that uses the same holder token as `_lease` and its own factory gateway, and a `ReferenceHeartbeat` over a new `RunReferenceStore` that uses the same key, session, owner token, and profile label and its own factory gateway. The session `_lease` and `_reference` are not shared with the heartbeat threads. `_adopt_prior` calls `_bind_claim(adopted)` then `_bind_supervisor(queue)` before touching the volume, so the reference, reaper, and reference heartbeat use the adopted run and session; `_lease` is not rebuilt because adoption is refused unless `prior.run` equals the requested run. The fence is a lazy callable over `self._lease` and the lost events, so it can be constructed before the rest of the session.

7. **Live fence and residual window.** `Fence` is a callable that checks the shared lost event and calls `lease.check()`, raising `LeaseLostError`. The session passes the same fence to recovery, profile ensure, job execution, cleanup, reaper, and export. A fence failure is a distinct internal error, not a plain Kubernetes error, so callers preserve resources and report a lost-Lease outcome. The fence is checked:
   - after acquiring the run Lease, before `reaper.recover()`, and after `recover()`;
   - before `profile_supervisor.ensure()`, `network_policy.apply()`, and `volume.ensure()`;
   - inside `ensure`: before `proxy.ensure()`, after readiness, before `reference.publish()`, before `reference.set_generation()`, before `check_generation()`, and before `reference.activate()`;
   - before `transfer.seed()`, before the adopted-success return, and before each seed-failure cleanup;
   - at `provision` start, at `execute` start, before creating a Job, immediately after creating a Job and before any further await, after the Job finishes and before `_clear_active_job`, and before the session records success;
   - before each destructive call in `cleanup`, `recovery`, `cancel`, and the CLI, not only before a batch;
   - before the export transfer and before `record_export_completed`; local apply and deletion fences are owned by 098 and 100;
   - before each CLI mutation.

   **Accepted residual, including real loss:** the Lease is not a distributed transaction. A holder can pass the fence and then lose the Lease before the API call lands. The plan does not claim otherwise. The worst cases are stated, not repaired:
   - A stale holder can delete an active Job that the new holder has already adopted. `OrphanReaper.recover` cannot adopt a deleted Job, so the in-flight step result is lost. The step fails; the plan does not claim the reaper recovers it.
   - A stale `reset` can delete the PVC after the new holder acquired the run Lease. PVC data cannot be re-ensured. Reset is CLI-only and requires a successful export, recorded abandonment, or quarantine, so the window is narrow, but the loss is real.
   - Other deletes (pods, secrets, ConfigMaps, NetworkPolicy) are re-creatable; the next holder re-ensures them. Label-scoped deletes keep a stale holder from reaching resources outside the run/session.
   - The TLA model models this window and proves only that a delete is preceded by an observed fence by some actor, not that the deleting actor is current or that no delete can follow a loss.

8. **Prepare lifecycle and reacquire.** `_do_prepare` acquires the local guard and the run Lease before any early return. It starts the lease heartbeat immediately after acquisition and before `reaper.recover()`. It fences, loads and verifies the ledger, asserts `entry.run == self._identity.run`, and compares `_prepared_epoch` with `AcquireResult.epoch`. A normal repeated prepare with the same epoch, a prepared PVC, and `_prepared_workspace` returns the prepared workspace without seeding or starting a second heartbeat. On the normal path, after volume and prepared-state resolution, `_do_prepare` calls `ProfileSupervisor.ensure(self._profile, self._reference)`, applies the NetworkPolicy, and only then starts the reference heartbeat through `RunSupervisor` when a reference was published. An existing PVC with no prepared annotation is resolved by the ledger, the PVC annotations, and the 100 seed baseline. `_adopt_prior` sets `self._adopted = True`; `_persist_ledger` writes `entry.adopted` from it; plan 098 defines the `LedgerEntry.adopted` field. A lost-Lease reacquire stops and joins the old heartbeats, creates a new holder token and `LeaseGuard`, rebuilds the fence and `RunSupervisor`, and clears only in-memory state (`_prepared`, `_prepared_workspace`, `_prepared_generation`, `_prepared_epoch`, `_adopted`). It then re-runs `ProfileSupervisor.ensure(self._profile, self._reference)`, NetworkPolicy, and volume inspection; it never re-seeds an existing PVC and it starts exactly one new lease heartbeat, then one reference heartbeat after activation. `reaper.recover(entry=prior, own_claim=(prior is not None and prior.run == self._identity.run))` returns preserved resources without raising for the current claim; it raises for a different claim, an active Job it cannot adopt, or an exported/abandoned entry that is not reaped. For `own_claim=True`, a preserved report is informational: prepare proceeds to the prepared/quarantine reconciliation and does not use the old generic export/abandon refusal. If recovery writes a quarantined ledger for an unledgered PVC, prepare reloads it, sees `quarantine=True`, and raises `WorkspaceQuarantineError` naming `workspace reset --run` instead of the generic export/abandon message. `volume.ensure()` returns `VolumeState(created, prepared, quarantine, generation, uid)` from the `fabriek.io/prepared=<generation>` and `fabriek.io/quarantine=<run_id>` annotations, and `RunVolume.state` keeps the last `PvcState` including its labels and annotations for the claim check. Quarantine wins over prepared. A prepared PVC with no in-memory state is accepted only when its run/session labels match the current claim; otherwise it is quarantined.

9. **Prepared and quarantine reconciliation.** The ledger is the durable decision record and the PVC annotations are the durable marker; neither alone is trusted. The write order is:
   1. `volume.ensure()` returns the PVC state.
   2. Before seeding, the ledger is saved with `prepared=False`, `prepared_generation=0`, `quarantine=False`.
   3. Seeding runs.
   4. On success, `patch_pvc_metadata` writes `fabriek.io/prepared=1`; only then is the ledger saved with `prepared=True`, `prepared_generation=1`, `quarantine=False`.
   5. On a seed or annotation failure, `patch_pvc_metadata` writes `fabriek.io/quarantine=<run_id>` best effort; the ledger is saved with `prepared=False`, `prepared_generation=0`, `quarantine=True`; prepare raises and preserves the PVC.

   On the next load:
   - A `fabriek.io/quarantine` annotation wins over every prepared signal.
   - `ledger.quarantine=True` wins even if the annotation is absent.
   - `ledger.prepared=True` is accepted only when `VolumeState.prepared` is true and `VolumeState.generation == ledger.prepared_generation`; otherwise the PVC is quarantined and the ledger is updated.
   - `ledger.prepared=False` with a prepared annotation is the crash after the annotation write in step 4 and before the ledger write in the same step; the annotation generation is adopted and the ledger is promoted without re-seeding.
   - `ledger.prepared=False` with no prepared annotation and a 100 baseline `complete` for this run/session is the crash after baseline completion and before `prepared=True`; prepare promotes it by writing the annotation and then the ledger, without re-seeding. This state is not reset-eligible.
   - `ledger.prepared=False` with no prepared annotation and a `pending`, `failed`, missing, or foreign baseline is quarantined.
   - `ledger.prepared=None` is a schema-v1 entry. An existing PVC with matching run/session labels and no quarantine is accepted as prepared with generation 0, writes `fabriek.io/prepared=0`, and is promoted in the ledger without re-seeding; a new PVC is seeded normally. `prepared=None` is never reset-eligible on the strength of `False`. The presence of the prepared annotation, not its numeric value, is what makes `VolumeState.prepared` true; generation 0 is the legacy marker.
   - `ledger.prepared=True` with no PVC raises `BackendConfigurationError`; prepare does not create a fresh PVC over a missing prepared claim.

10. **Quarantine and unledgered PVCs.** `LedgerEntry.prepared` is `bool | None = None`, `prepared_generation` is `int = 0`, and `quarantine` is `bool = False`; schema-v1 entries with no `prepared` are treated as unknown, not reset-eligible. A quarantined PVC is preserved. Retrying prepare on a quarantined PVC raises `WorkspaceQuarantineError(BackendConfigurationError)` with the message `the workspace PVC for run {run!r} is quarantined after a failed seed; run 'workspace reset --run {run}' to delete it`. `export_workspace` and `abandon_workspace` refuse a quarantined ledger with the same reset instruction before calling reaper or deleting anything. `reset --run <run_id>` is the only path that deletes a quarantined PVC, requires the explicit `quarantine=True`, and does not require an export because `prepared=False`. A ledger with `prepared=False` and a complete baseline is not reset-eligible; prepare promotes it and reset refuses it. A legacy `prepared=None` entry is reset-eligible only when `export_completed=True` or `abandoned=True`; a quarantine-only reset requires `quarantine=True`; a `prepared=None` entry with no export, abandonment, or quarantine is refused.

11. **Unledgered recovery.** `_recover_unledgered` uses `ClusterGateway.list_pvcs` with `fabriek.io/run=<normalized run>`, then reads each PVC's own `fabriek.io/run`, `fabriek.io/session`, and `fabriek.io/entry` labels. It selects the PVC whose session label matches the requested session when one exists, otherwise the lexicographically first PVC for the run, and writes a ledger for that PVC with `run` from the label (falling back to the requested run), `session` from the label (falling back to empty), `entry` from the label, `pvc_name`, `namespace`, the current `cluster_id` and `settings_hash`, `prepared=False`, `prepared_generation=0`, and `quarantine=True`. A prior-session PVC is therefore recorded as a quarantined claim, not silently ignored, and a later `reset --run` can find it. Any other PVC for the same run is reported preserved, never deleted. `own_claim` is defined by the ledger entry: `own_claim=(entry is not None and entry.run == requested_run)`, so an adopted session can still own a prior session's entry without matching the new session string. A different `entry.run` raises `BackendConfigurationError`; it is never reaped by this path.

12. **Profile Lease ownership.** `ProfileSupervisor(proxy, settings, factory, run_fence: Fence | None = None)` is the only owner of the profile Lease. `ensure(profile, reference)` requires `run_fence` and is called by `_do_prepare`. `hold(profile_label)` takes no run fence and returns a `ProfileLeaseHandle`. `ensure` executes this pinned sequence:
   1. For a profile with no targets, return without acquiring the profile Lease, publishing a reference, or calling `proxy.ensure`; `RunSupervisor` starts no reference heartbeat.
   2. Acquire the profile Lease with a fresh `new_holder("profile")` and start a profile `LeaseHeartbeat`.
   3. `run_fence()`; `proxy.ensure(profile)`; wait for readiness under `proxy_ready_timeout_seconds` (099 owns the wait).
   4. `handle.assert_live()` after readiness. This is mandatory: the profile Lease can expire during the 120s wait even while the run Lease is fenced.
   5. `run_fence()`; `reference.publish()`.
   6. `run_fence()`; `reference.set_generation(profile.digest)`.
   7. `run_fence()`; `check_generation(profile, reference)` (099 hook, called after `set_generation`).
   8. `handle.assert_live()`; `run_fence()`; `reference.activate()`.
   9. Stop and join the profile heartbeat; release the profile Lease.

   On an exception or fence failure, `ensure` drains and deletes the reference only if it was published, stops the heartbeat, releases the Lease, and re-raises the original error. A profile Lease loss raises `LeaseLostError` from `assert_live()` before publish or activate. The session never acquires or releases the profile Lease itself. The reference heartbeat does not hold the profile Lease.

   `hold(profile_label)` acquires the profile Lease with a fresh holder, starts a `LeaseHeartbeat`, and returns a `ProfileLeaseHandle` whose `assert_live()` checks the profile lost event and calls `lease.check()`. Prune calls `assert_live()` before each delete. The handle's `__exit__` stops and joins the heartbeat before releasing the Lease. The TLA model does not include this no-run prune holder; its prune recheck is unit-tested.

13. **Reference heartbeat and teardown.** `ReferenceHeartbeat` starts after activation and renews only the ConfigMap `expiresAt`. A `ReferenceConflictError` is retried inside `RunReferenceStore._patch`, and `delete` re-reads and retries once with the fresh `resourceVersion`; `set_generation` updates the in-memory `profile_generation` only after the patch succeeds. a renewal failure marks `reference_lost` only after `is_live()` confirms the reference is gone; it does not recreate. A later prepare re-publishes under the profile Lease. If no reference was published, teardown skips drain and delete and starts no reference heartbeat. Teardown order is: stop and join the reference heartbeat, drain the reference, delete the reference, stop and join the run heartbeat, release the run Lease, release the local guard. A run-Lease loss sets `lease_lost` and stops the reference heartbeat immediately.

14. **Execute, provision, cancel, close.** `StepJobRunner` accepts `fence: Fence | None` and `log_gateway` for the pump. It fences before `_create`, creates the Job and Secret, sets `_active`, records the Secret, and calls `_on_started` before any further wait; if a later fence fails, the active Job and ledger are already recorded and the reaper can adopt it if it still exists. It fences before deleting a timed-out or cancelled Job, after the Job result before `_on_finished`, and before returning success. `cancel_active` is called by `session.cancel` under a lifecycle lock, sets a sticky `_cancelled`, and calls `_delete_active` once. `_delete_active` is the only delete owner: it fences, deletes the active Job, clears `_active`, and calls `_on_finished` once only after a successful delete. A fence loss or delete failure leaves `_active` set and does not call `_on_finished`, so the reaper can still see the Job. `_wait_for_pod` checks `_cancelled` on every poll and raises `BackendCancelledError`. `_do_execute` checks `_cancelled` before and after `_jobs.run` and never clears the active Job on a lost Lease. `close` fences before cleanup; a fence failure leaves the resource set for the reaper. `cleanup`, `recovery`, and `_abort_prepare` re-raise `LeaseLostError` before any broad handler. `_abort_prepare` stops heartbeats, drains/deletes only a published reference, releases the profile Lease, releases the run Lease and local guard, and preserves the PVC.

15. **Export.** `_do_export` fences before the transfer, catches `LeaseLostError` from the transfer or apply and re-raises it without recording `export_completed`, fences again after apply and immediately before `record_export_completed`, and only then persists the ledger and emits `export_complete`. A loss during a partial local pass therefore leaves the ledger without `export_completed`; a later export re-runs. Local deletion, its chunk fences, and the partial `MirrorReport` are owned by plan 100; 097 defines `LeaseLostError` with an opaque optional `partial: object | None = None` attribute so 100 can attach its report without changing the public `fabriek.plugin` contract. 100 owns the concrete `MirrorReport` type and may type-narrow `partial`; it does not add a second attribute of the same name. 097 does not add fields to `ExportReport` and does not claim a partial pass can be both reported and prevented from recording completion; 100 owns that exception handling.

16. **CLI maintenance.** `_lease(run_id)` builds a `LeaseGuard` with `new_holder("operator")`, labels `fabriek.io/run=<normalized run_id>` and `fabriek.io/profile=<settings.egress_profile>`, acquires the run Lease, starts a `LeaseHeartbeat`, and returns both. Every command uses a `_run_lease(run_id)` context manager that stops and joins the heartbeat before releasing the Lease. `export_workspace`, `abandon_workspace`, and `reset` acquire the run Lease before loading the ledger and call `load_verified()` after acquisition; each asserts `entry.run == args.run` before mutating. `prune_egress` takes only the profile Lease through `ProfileSupervisor.hold(profile_label)`, never a run Lease, and does not call `load_verified`. A cluster or settings mismatch is refused before any delete. `reset` without `--run` takes an exclusive `reset.lock` at `<state_dir>/fabriek-kubernetes/locks/reset.lock` (`os.open(..., O_CREAT | O_RDWR, 0o600)` plus `fcntl.flock(LOCK_EX)` with a bounded wait), lists the ledger directory, then processes one entry at a time with its own Lease and heartbeat; there is no persistent index to go stale. `OrphanReaper.reap` receives the fence and checks it before each delete; a `None` fence raises `BackendConfigurationError` before the first delete rather than deleting unfenced. Every maintenance path checks `OrphanReport.failed`, prints each failure as `FAIL:`, returns 1, and does not print a success line after a failure. A lost Lease aborts before the next delete and is printed as `FAIL:`, not a traceback.

17. **Error hierarchy and re-raise sites.** All four new types live in `errors.py` and are exported there; none is public `fabriek.plugin` API. `LeaseLostError(BackendExecutionError)` has `partial: object | None = None`. `LeaseConflictError(BackendExecutionError)` is Lease-only. `ReferenceConflictError(BackendExecutionError)` is ConfigMap-only. `WorkspaceQuarantineError(BackendConfigurationError)` names `workspace reset --run`. The following broad handlers must re-raise `LeaseLostError` before catching their normal error:
   - `session.cancel` around `reference.drain()`;
   - `session._do_close` around `_cleanup.execute()` and the reference teardown;
   - `jobs._delete_active`, `jobs.cancel_active`, and `jobs.cleanup`;
   - `CleanupCoordinator.execute` before aggregating a `BackendCleanupError`;
   - `OrphanReaper.reap` before returning `OrphanReport.failed`;
   - `_abort_prepare`, which preserves and re-raises the original error.
   Teardown releases use explicit best-effort helpers that log a `LeaseLostError` and continue only when a primary error is already propagating; they never convert it into success. If no primary error is propagating and reference teardown or a release raises `LeaseLostError`, the remaining release steps still run and the first `LeaseLostError` is re-raised after they finish.

18. **Local guard.** `LocalWorkspaceGuard` keys on `os.path.realpath(workspace)`, stores its lock in `FABRIEK_LOCK_DIR` when set, otherwise `~/.cache/fabriek/locks`, independent of the run state dir, and writes no PID. `FABRIEK_LOCK_DIR` is documented in the README and CONCURRENCY: absolute path, directory created mode 0700, lock files mode 0600, never removed automatically, and a stale file is harmless because the lock is `fcntl.flock` on the open descriptor. It remains a same-machine guard only.

19. **Rejected alternatives.** A single local lock was rejected because it cannot coordinate two machines. A PID holder was rejected because PIDs collide across machines and containers. Re-seeding an existing PVC was rejected because it can overwrite Job or export changes. A profile Lease held for the whole run was rejected because it starves prune. An asyncio heartbeat alone was rejected because synchronous archive and transfer work can starve it. A per-resource epoch precondition on every delete was rejected as too invasive; a resourceVersion precondition does not stop a stale holder from deleting an unchanged adopted Job or PVC, so the plan states the loss instead of implying atomicity. Local deletion was deferred to plan 100 because its partial-report type and per-chunk fence do not belong in the public export contract.

## Concurrency model

**Model:** `tests/tla/LeaseContention.tla` and `.cfg`, a committed copy of `.fsm/unit-15-lease-fence/fsm/LeaseContention.tla`. The cfg keeps `CHECK_DEADLOCK FALSE`. The verification jar is the TLA+ tools jar (`tla2tools.jar`); the `tlacli` TLC 2.15 jar rejects that keyword and is not the verification jar. The model is otherwise unchanged.

The model has one run Lease, two contenders, a conflict counter, expiry, a per-actor `fenced` set, prepare/execute/export/close success, a profile Lease, ensure, and destructive delete. `Fence(c)` records `c` in `fenced`. `ExpireRun` removes the holder but leaves `fenced` unchanged, so a stale holder can attempt a delete after a takeover. `DeleteResource(c)` requires only `c in fenced`, not a current holder or unexpired Lease; this is the modelled residual window. Success actions require a current holder, an unexpired Lease, and a matched fence epoch. `AcquireProfile`, `EnsureProfile`, `PublishRef`, `FinishPrepare`, and `StartExecute` require a current run holder and an unexpired run Lease; `FinishPrepare` also requires a matched fence.

**Invariants:** `TypeOK`; `AtMostOneRunHolder` (`Cardinality(runHolders) <= 1`); `NoSuccessAfterActualLeaseLoss` (`succeeded => successAt <= lossAt`); `NoDeleteWithoutObservedFence` (`deleted => \E c \in {A,B}: c \in fenced`); `ProfileSerialized` (`profileBusy => Cardinality(profileHolders) = 1`).

**TLC result:** PASS. `Model checking completed. No error has been found.` 4,677,367 states generated, 597,100 distinct states, depth 27, `CHECK_DEADLOCK FALSE`. Re-run on 2026-12-10 with `java -cp tla2tools.jar tlc2.TLC LeaseContention.tla -config LeaseContention.cfg -workers 14`.

**Scope limits:** the model has a single run Lease and a single profile Lease for that run. `AcquireProfile` requires the run holder, so the model exercises ensure serialization within one run, not two independent runs contending for one profile. It has no `ExpireProfile` action and no profile heartbeat; profile expiry during readiness is unit-tested by `test_unit15_concurrency_profile_lease.py`. It does not model the no-run prune holder from plan 099. It does not model reference TTL, prune, or the full create/update `resourceVersion` protocol; it uses a conflict counter. It proves mutual exclusion, success-after-loss, profile serialization within the modeled run, and that a delete is preceded by an observed fence by some actor. It does not prove that the deleting actor is the current holder, that no delete follows a loss, or that a stale delete is repaired. Those residuals are accepted and stated in Design 7.

## Dead code to remove

- Operator PID holder in `cli.py`.
- `time.sleep(0.5)` polling loop and `_parse` returning `0.0` on invalid timestamps in `lease.py`.
- `RunSupervisor._renew_lease` and `_renew_reference` asyncio methods.
- `RunReferenceStore.recreate` if no caller remains.
- `KubernetesClientFactory`, the global `config.load_kube_config` path, and `Configuration.get_default_copy()`.
- Local-guard PID writes.
- `_check_lease` calls that only run at command start and nowhere else; replace each with a fence at the mutation.
- `_delete_active`'s blanket exception handler and its unconditional `_on_finished`.
- `close`, cleanup, and Job-delete paths that are not fenced.

The dev agent must also sweep for `operator:`, `time.sleep(0.5)`, `_renew_lease`, `_renew_reference`, `RunReferenceStore.recreate`, `KubernetesClientFactory`, `get_default_copy`, `config.load_kube_config(` without `client_configuration`, `_parse` returning 0.0, and unfenced `delete_*` calls in the changed files.

## Assumptions

- Verified: `LeaseSettings` exposes `duration_seconds`, `renew_seconds`, `acquire_timeout_seconds`, `reference_ttl_seconds`, `reference_renew_seconds`, and `drain_timeout_seconds` (`settings.py:67-73`).
- Verified: `ClusterGateway` has `create_lease`, `get_lease`, `update_lease(resource_version)`, `delete_lease(resource_version)`, and `list_leases`.
- Verified: `ClusterGateway` does not have `list_pvcs`; `patch_pvc` does not exist as a metadata method. This plan adds `list_pvcs` and `patch_pvc_metadata`.
- Verified: `PvcState` has no `uid`, `labels`, or `annotations`; `_pvc_state` reads none of them.
- Verified: `LeaseState` has no annotations; the epoch annotation is new.
- Verified: `RecoveryLedger` has `load_verified`, `save`, `clear`, and `entries()`; the filename is a SHA-256 of the run ID.
- Verified: `LedgerEntry` has no `prepared`, `prepared_generation`, or `quarantine`; `from_json` fills missing fields with defaults.
- Verified: `settings_hash` excludes `egress_profiles` and therefore the profile target sets. This plan adds the mapping by recursively normalising `Mapping` values, then `json.dumps(..., sort_keys=True)`, so key order is irrelevant and a target change changes the hash.
- Verified: `KubernetesClientFactory.create` and `RealClusterGateway` currently use the global kubeconfig and default API client.
- Verified: `RunSupervisor` currently renews only with asyncio tasks and has no construction or heartbeat-lifecycle role beyond that.
- Unverified: that the Kubernetes API server returns 409 on a Lease create conflict in the exact form the client exposes. The fake gateway and the real gateway test must both cover it.
- Unverified: the exact `client.Configuration` loading helper for kubeconfig content. The gateway factory must be tested with a stubbed loader and a real kubeconfig file.
- Unverified: `patch_pvc_metadata` can set an annotation without a size change on the pinned client. The volume test must cover it.
- Unverified: a ConfigMap patch conflict is always exposed as 409 by the pinned client. The gateway conflict test stubs 409 and asserts `ReferenceConflictError` only from ConfigMap methods.
- Accepted: profile Lease is held through proxy readiness; plan 099 bounds readiness with `proxy_ready_timeout_seconds`. The profile heartbeat and `assert_live()` cover expiry during that wait.
- Accepted: the fence-to-delete window is real; a stale adopted Job delete and a stale PVC delete cause unrecoverable loss and are not repaired. The plan does not claim atomicity across the check and the API call.
- Accepted: settings hash now includes `egress_profiles`, so every preserved ledger written under the old hash is refused. Operators must export or abandon preserved runs with the old config before upgrading; reset is not a recovery path for an unexported run.

## Tests

- `tests/test_unit15_concurrency_contention.py`: two guards race for one missing Lease, exactly one acquires; the loser retries a 409 and then times out; a stale `resourceVersion` during takeover is retried; a create conflict does not escape; `AcquireResult.reacquired` is false on first acquire and true after takeover; a same-holder unexpired re-acquire keeps the stored epoch and a repeated prepare reaches the early return; a same-holder expired Lease gets a new epoch; a fake stale `resourceVersion` raises `LeaseConflictError`, not a generic `BackendExecutionError`.
- `tests/test_unit15_concurrency_maintenance.py`: `new_holder` returns a fresh non-PID token; a heartbeat renews at the configured interval and uses `Event.wait`, not `time.sleep`; a renewal failure followed by a successful `check()` does not set the lost event; a definitive loss sets the shared event and stops; a stop/join prevents further renewals; the reference heartbeat uses `reference_renew_seconds`, its own store, and its own gateway; a `ReferenceConflictError` is retried by the store; a reference renewal failure that `is_live()` confirms live does not set `reference_lost`; a heartbeat with its own guard does not race the session guard; a reacquire starts exactly one lease heartbeat and one reference heartbeat, not duplicates.
- `tests/test_unit15_concurrency_lease.py`: same-holder expired Lease is not accepted without a renewal; `check()` raises `LeaseLostError` after takeover; release by a non-holder does nothing; renew after expiry fails with `LeaseLostError`; empty, blank, and malformed `renewTime` are live and never expired; a malformed Lease is not taken over; prune treats a malformed run Lease as live.
- `tests/test_unit15_gateway_factory.py`: two factory calls create independent `client.Configuration` and `ApiClient` objects and do not touch the global default; the loader is called with `client_configuration`; `get_default_copy` is never called; every API class receives the injected `ApiClient`; a threaded heartbeat and the session use distinct gateways; the log pump uses a third distinct gateway.
- `tests/test_unit15_prepare_reacquire.py`: repeated prepare returns the prepared workspace without seeding and without starting a second heartbeat; a lost-Lease reacquire stops the old heartbeat, creates a new holder, clears in-memory state, does not re-seed, and re-ensures reference and NetworkPolicy; a prepare after loss does not return success from the early path; a prepared PVC with no in-memory state is accepted only when its run/session labels match; `_adopt_prior` rebuilds the reference, reaper, profile supervisor, and supervisor with the adopted session; a different ledger run is refused before adoption.
- `tests/test_unit15_seed_quarantine.py`: a seed failure marks the PVC quarantine, preserves it, and persists `prepared=False`; a crash after baseline complete but before `prepared=True` is promoted on the next prepare, not reset; a crash after the prepared annotation but before the ledger write is promoted from the annotation; a retry of a quarantined PVC raises `WorkspaceQuarantineError` naming `workspace reset --run`; `reset --run` deletes the quarantined PVC without an export; `export` and `abandon` refuse a quarantined ledger with the reset instruction; a legacy `prepared=None` entry is accepted and not reset-eligible without export, abandonment, or quarantine; `_recover_unledgered` finds a PVC by its run and session labels, writes a quarantined ledger with cluster/settings, records the PVC session, and does not delete it; an unledgered PVC with a foreign session is recorded as a quarantined prior claim and preserved, not ignored.
- `tests/test_unit15_concurrency_profile_lease.py`: the session does not acquire the profile Lease; `ProfileSupervisor.ensure` is the only holder; a fence failure during ensure deletes only a published reference and releases the profile Lease; a run Lease loss during ensure stops the reference heartbeat; `hold(profile_label)` returns a handle whose `assert_live()` raises after expiry or takeover; the handle is released without a run fence; the profile Lease expires during a simulated readiness wait and `assert_live()` raises before publish and before activate; `publish`, `set_generation`, `check_generation`, and `activate` run in that order; a profile Lease loss stops before `set_generation`.
- `tests/test_unit15_session.py`: construction builds the lease before `_bind_claim` and the log gateway is distinct; fence failure at provision, execute start, after execute, export transfer, and close preserves the active Job and ledger; cancel after create deletes once, clears once, and does not call `_on_finished` on a failed delete; cancel before create creates no Job; `_wait_for_pod` checks cancel; prepare failure aborts and releases heartbeats/profile Lease; a stale holder that deletes an adopted active Job leaves the new holder's reaper with no Job to adopt and the test asserts the loss outcome.
- `tests/test_unit15_cli.py`: each maintenance command acquires the Lease before loading the ledger; `load_verified` refuses a cluster/settings mismatch; every `--run` command asserts the entry run; the run Lease is labelled `fabriek.io/run` and `fabriek.io/profile`; the heartbeat is stopped and joined before `release`; reset all-runs scans the ledger directory under `reset.lock` and processes entries one at a time; reap failure prints `FAIL:` and returns 1; no success line after failure; a quarantined run prints the reset instruction and returns 1; a lost Lease prints `FAIL:` and returns 1; prune takes only the profile Lease.
- `tests/test_unit15_recovery_cleanup.py`: cleanup and reaper call the fence before every delete; a fence failure leaves the remaining resources; `LeaseLostError` is not swallowed by `CleanupCoordinator.execute` or `OrphanReaper.reap`; `OrphanReport.failed` is returned for non-Lease failures.
- `tests/test_unit15_concurrency_faults.py`: a lost Lease during a long transfer is detected at the next fence; a failed seed is quarantined, not re-seeded; a fence loss during export transfer leaves no `export_completed`; a stale `_delete_active` after takeover removes the adopted Job and the next reaper reports no adoption.
- `tests/test_unit15_concurrency_supervisor.py` and `test_unit15_concurrency_local_guard.py`: update existing tests for the heartbeat lifetime, `RunSupervisor` role, realpath lock, and `FABRIEK_LOCK_DIR`.
- `tests/test_unit15_concurrency_keys.py` and `test_unit15_concurrency.py`: update for `fk-lock-run-` and `fk-lock-profile-` names.
- `tests/test_unit15_settings.py`: `settings_hash` changes when a target is added to an `egress_profiles` entry; an unchanged config keeps its hash; `proxy_image` and `proxy_port` remain included; the canonical hash is stable across mapping order.
- `tests/test_unit15_session_wiring.py`, `test_unit15_conformance.py`, `test_unit15_docs.py`: update for the gateway factory, construction order, and the changed lifecycle wording; README documents `FABRIEK_LOCK_DIR`; the public `ExportReport` is unchanged.
- `tests/test_unit15_concurrency_references.py`: update for the reference heartbeat interval, the no-recreate rule, `ReferenceConflictError` retry, and `delete` retry.
- `tests/test_unit15_adoption.py` and `test_unit15_workspace.py`: update for the heartbeat lifetime, `VolumeState.uid`, `PvcState.uid`, the new volume `prepare` semantics, and the `_adopted` ledger flag.
- `tests/test_unit15_gateway.py` and `test_unit15_gateway_delete.py`: all delete methods treat absent resources as success; `list_pvcs`, `PvcState.uid`, `PvcState.labels`, `PvcState.annotations`, and `patch_pvc_metadata` are covered; a metadata patch without a size change is covered.
- `tests/test_unit15_gateway_conflict.py`: a stubbed real client raises 409 on Lease create and update and maps to `LeaseConflictError`; a 409 on `patch_config_map` and `delete_config_map` maps to `ReferenceConflictError`; a 409 on any other method stays a generic `BackendExecutionError`; `LeaseGuard` does not catch `ReferenceConflictError`.
- Cross-plan handoffs, not implemented by 097: 098's `test_unit15_export_safety.py` must cover a nested `.git` file in the apply/write filter; 100's crash-state test must assert the promote rule for `prepared=False` with a complete baseline; 099 must consume `hold(profile_label)` with no run fence; 100 must attach `MirrorReport` to `LeaseLostError.partial`.

## Verification plan

1. Focused: `pytest tests/test_unit15_concurrency_*.py tests/test_unit15_prepare_reacquire.py tests/test_unit15_seed_quarantine.py tests/test_unit15_session.py tests/test_unit15_cli.py tests/test_unit15_recovery_cleanup.py tests/test_unit15_gateway_factory.py tests/test_unit15_gateway.py tests/test_unit15_gateway_delete.py tests/test_unit15_gateway_conflict.py tests/test_unit15_settings.py -q`.
2. Full non-Docker: `pytest tests/ -m "not docker" -q`.
3. TLC: `java -cp tla2tools.jar tlc2.TLC tests/tla/LeaseContention.tla -config tests/tla/LeaseContention.cfg -workers 14`; expect PASS with 4,677,367 generated, 597,100 distinct, depth 27. Use the TLA+ tools jar, not the `tlacli` TLC 2.15 jar.
4. `python3 tools/check_no_em_dash.py`, `tests/test_repo_ascii.py`, `git diff --check`.
5. Source scan: no `operator:` holder, no `time.sleep(0.5)`, no `_renew_lease`/`_renew_reference`, no `RunReferenceStore.recreate`, no local-guard PID write, no `config.load_kube_config(` without `client_configuration`, no `Configuration.get_default_copy()`, no `_parse` returning 0.0, and every `delete_` call in the changed modules is preceded by a fence.
6. Kind probe when a cluster is available: two processes contend for one run Lease; a killed holder is taken over after expiry; a long execute keeps the Lease renewed; a seed failure is quarantined and reset deletes it; a stale holder deletes an adopted Job and the loss is observed without a repair claim; a stale reset deletes a PVC only through the documented reset path; a loss during a delete batch leaves the next holder able to re-ensure the re-creatable resources.

## Out of scope

- 098 export and transfer safety, including transfer readiness, exact seed capture, local apply, and the nested `.git` write filter; plan 100 owns the durable baseline and baseline content digests.
- 099 egress proxy wiring, proxy image validation, per-profile targets, and prune.
- 100 local deletion, `MirrorReport`, the partial-deletion exception payload, and the final fence after the local pass.
- A full CAS model of Kubernetes `resourceVersion`; the model uses a conflict counter.
- A per-resource epoch precondition on every delete; it does not close the stale adopted Job or PVC window, so the residual is stated instead.
- A persistent reset index; reset scans the ledger directory under `reset.lock`.
- Changing the public `fabriek.plugin` contract.
- A two-run TLA model and a profile `ExpireProfile` action; the single-run scope is stated in the Concurrency model.

## Sequencing

1. Sync the plugin branch with main so the checkpoint-thread-ID engine change is present.
2. Land 097 first: Lease protocol, gateway factory, heartbeats, fence, prepare/quarantine, CLI.
3. Land 098 next on top of 097's fence call sites; 098 owns transfer readiness, local apply, and its `test_unit15_gateway.py` additions. 098 must also wire the nested `.git` check into the apply/write filter and align its crash-state sentence with 097's promote rule; those items are recorded in the Round 3 review log and are not implemented by 097.
4. Land 099 on top of 097's profile Lease and 098's transfer readiness; 099 uses `ProfileSupervisor.hold(profile_label)` and `ensure` without a run fence in prune.
5. Land 100 last for local deletion and the partial `MirrorReport`; 100 adds the `partial` payload to 097's `LeaseLostError`.
6. Do not merge without explicit instruction.

## Decisions (recorded ready)

1. The run Lease is the cross-machine authority; the local guard is same-machine only.
2. A holder is a fresh random nonce, never a PID or a run ID.
3. Conflicts are retried only on 409 or stale `resourceVersion`, bounded by `acquire_timeout_seconds`.
4. A same-holder unexpired no-op acquire keeps the existing epoch; only create and takeover increment it.
5. Every destructive call calls the live fence immediately before the call, not only before a batch.
6. A lost Lease preserves resources except for the stale adopted Job or PVC delete stated in Decision 17; the plan no longer claims the reaper repairs those losses.
7. A repeated prepare returns the prepared workspace only after acquiring the Lease, fencing, matching `_prepared_epoch` to the current `epoch`, and matching the prepared PVC marker.
8. A lost-Lease reacquire does not re-seed an existing PVC and starts exactly one new heartbeat.
9. A seed failure quarantines the PVC and is reset-only; it is never silently deleted.
10. The ledger is saved before seeding with `prepared=False`; `prepared` defaults to unknown for old entries, and `prepared_generation` distinguishes the marker generation.
11. `ProfileSupervisor` is the only profile Lease owner; `ensure` requires a run fence, `hold(profile_label)` does not.
12. The reference heartbeat renews only the ConfigMap and never recreates it; `lease_lost` and `reference_lost` are separate.
13. Heartbeats are daemon threads with their own gateways and guards from the factory; the run heartbeat shares the session holder token.
14. CLI maintenance acquires the Lease before loading the ledger and stops and joins its heartbeat before release.
15. The local guard uses the canonical workspace path and `FABRIEK_LOCK_DIR`, else `~/.cache/fabriek/locks`; the README documents the environment variable.
16. The TLA model is committed under `tests/tla` and passes TLC at 4,677,367 generated; its cfg keeps `CHECK_DEADLOCK FALSE` and the verification uses the TLA+ tools jar.
17. The fence-to-delete residual is accepted; a stale adopted Job delete and a stale PVC delete are unrecoverable and are not claimed to be repaired.
18. A quarantined PVC is never reaped by export or abandon; only `reset` deletes it, and the error names `workspace reset --run`.
19. `LeaseConflictError` is Lease-only; `ReferenceConflictError` is ConfigMap-only; `LeaseLostError` is the only lost-Lease type and derives from `BackendExecutionError`.
20. `AcquireResult` lives in `lease.py`; `Fence`, heartbeats, `GatewayFactory`, and `ProfileLeaseHandle` live in `maintenance.py`.
21. `PvcState` carries `uid`; `patch_pvc_metadata` is the single metadata/annotation method.
22. `settings_hash` includes the canonical `egress_profiles` target set, so a changed egress profile refuses a preserved run.
23. Local deletion and its partial report are plan 100; 097 does not change `ExportReport` or record completion after a loss.
24. The TLA model is single-run and does not model cross-run profile contention, profile expiry, or the no-run prune holder.

## Review findings (recorded ready)

### Round 1 structure review

| Finding | Resolution |
| --- | --- |
| C1 TLA gate not run and model path missing | Model written, fixed, copied to `.fsm` and committed under `tests/tla`; TLC PASS 4,677,367/597,100/27. |
| C2 failed-seed cleanup contradicts loss-preserves-PVC | PVC is quarantined and preserved; reset is the only delete path. |
| C3 `_recover_unledgered` cannot list PVCs and quarantine has no representation | Added `list_pvcs` and PVC annotations; recovery writes a quarantined ledger. |
| C4 unledgered PVC blocks prepare and CLI needs a ledger | Ledger saved before seed with `prepared=False`; reset handles quarantined entries. |
| C5 timeout/cancel deletes are unfenced | `StepJobRunner` accepts the fence and checks before every delete; cancel uses the lifecycle lock. |
| C6 profile Lease has contradictory owners | `ProfileSupervisor` is the only owner; reference heartbeat does not hold the Lease. |
| C7 097 owns 098's `wait_for_container_started` | Removed from 097; transfer readiness is 098's. |
| I1 existing tests misclassified and per-thread gateways break fakes | Files now lists existing tests as Modify and includes session wiring/conformance/docs; gateway factory keeps one session gateway. |
| I2 six APIs are names only | Contracts added for `AcquireResult`, `LeaseHeartbeat`, `ReferenceHeartbeat`, `new_holder`, `Fence`, `GatewayFactory`, and `ProfileLeaseHandle`. |
| I3 no Lease conflict type | Added `LeaseConflictError` and `ReferenceConflictError`; 409 is discriminated at Lease and ConfigMap methods. |
| I4 gateway factory unsafe with global kubeconfig | Factory builds a fresh `Configuration` and `ApiClient` per call; no global default. |
| I5 reference heartbeat failure vs recreate | Heartbeat never recreates; prepare re-publishes. |
| I6 business rules not updated | BR-SESS-04, BR-CANCEL-12, BR-CANCEL-15, BR-WS-20 added to Files. |
| I7 TLA omits ensure and models prune | Model includes ensure, no prune; 099 owns prune. |
| I8 CLI has no heartbeat | `LeaseHeartbeat` wraps every maintenance operation and is stopped and joined before release. |
| I9 reset has no ledger index | Reset scans the ledger directory under `reset.lock`; no persistent index. |
| I10 tests miss seed/reacquire/log/ledger/real gateway | Added tests for seed quarantine, reacquire, gateway factory, ledger mismatch, and deletion. |
| I11 removal leaves RunSupervisor and swallowed deletes | `RunSupervisor` owns the queue and heartbeat lifetimes; only its renewal methods are removed; deletes are fenced. |
| I12 reacquire unreachable because of early return | Early return moved after acquire and fence; `_prepared_epoch` is cleared on reacquire. |
| Minors | Local guard uses realpath; recovery timeout is translated; fence sites named; model path corrected; DRAFT markers removed; `_parse` sweep narrowed; reference interval 30; `new_holder` caller named; cancel test assigned to session. |

### Round 1 assumptions review

| Finding | Resolution |
| --- | --- |
| C1 repeated prepare returns success after Lease loss | Acquire and fence happen before the prepared return; `_prepared_epoch` must match. |
| C2 reacquire re-seeds a PVC with unique changes | Reacquire never re-seeds; prepared PVC is accepted, unprepared existing PVC is quarantined. |
| C3 profile Lease has three owners | `ProfileSupervisor` is the only owner; reference heartbeat uses no profile Lease. |
| C4 fence list omits prepare mutation and adopted return | Every prepare mutation, each destructive call, and the adopted return call the fence. |
| C5 TLA model cannot prove loss invariants | Committed model with epoch, expiry, fenced set, and residual window; TLC PASS. |
| C6 failed seed contradicts loss-preserves-PVC | Quarantine plus reset; loss preserves. |
| I1 CLI reset drops `load_verified` | Reset loads and verifies under the Lease. |
| I2 all-runs reset index is stale | Directory scan under `reset.lock`, one entry at a time. |
| I3 per-thread gateway unsafe | Gateway factory builds a fresh configuration and `ApiClient` per thread. |
| I4 reference heartbeat uses the wrong interval | Uses `reference_renew_seconds` (30s). |
| I5 timeout/cancel/provision/transfer cleanup unfenced | All four call the fence; transfer pod cleanup leaves the pod on loss. |
| I6 fence failure is indistinguishable | `LeaseLostError` is a distinct internal type and is re-raised before broad handlers. |
| I7 quarantine clear is unfenced | Quarantine clear happens after reset deletes the PVC, under the fence. |
| I8 reference heartbeat lifetime/order undefined | Start after activation; stop/join before drain/delete; run loss stops it. |
| I9 cancel outside the queue | `cancel` uses the lifecycle lock and a sticky `_cancelled`; execute checks before and after. |
| I10 export fence cannot make export atomic | 097 fences before and after transfer; 098/100 own local apply and deletion. |
| I11 fake gateway not thread-safe | Fake gateway gains a lock and 409-on-create; gateway factory test covers real configuration. |
| I12 prepare failure before seed leaves a stuck PVC | Ledger saved with `prepared=False`; quarantine plus reset; `_abort_prepare` releases heartbeats. |
| I13 reacquire/recreate does not restore generation/active | Reacquire re-runs ensure, reference generation, and activation. |
| I14 cross-plan ownership circular | 097 owns run Lease, fence, prepare, profile ensure; 098 owns export/transfer and readiness; 099 owns prune; 100 owns local deletion. |
| Minors | Tests Create/Modify corrected; local guard realpath; close wording; adoption test added; kind probe conditional. |

### Round 2 structure review

| Finding | Resolution |
| --- | --- |
| C1 legacy ledger entries become reset-eligible | `prepared` defaults to `None`, not `False`; reset requires export, abandonment, or explicit quarantine. |
| C2 prepared PVC blocked by reaper | `recover(own_claim=True)` returns preserved resources for the current claim; prepared PVC accepted when labels match. |
| C3 gateway factory does not isolate API clients | Every API class receives the injected `ApiClient`; `KubernetesClientFactory` removed/isolated. |
| C4 TLA model does not model real takeover | `fenced` set and stale delete action model the takeover window; `NoDeleteAfterActualLeaseLoss` removed and the residual is documented. |
| I1 conflict type and `AcquireResult` contract undefined | `LeaseConflictError`, `ReferenceConflictError`, and `AcquireResult` defined; create/update conflicts tested. |
| I2 two daemon threads with one mutable guard | Each heartbeat has its own guard and gateway; a shared `threading.Event` carries lost state. |
| I3 `ProfileSupervisor.ensure` not implementable | Constructor takes proxy/settings/factory/run fence; drains only a published reference; `hold` is lease-only; heartbeat re-check after readiness. |
| I4 fence after Job creation leaves an unrecorded Job | Fence before create; Job and Secret are recorded immediately after creation and before any later fence. |
| I5 `LeaseLostError` swallowed | Re-raised before broad handlers in cleanup, recovery, and jobs. |
| I6 PVC/lease API contracts | Added `list_pvcs`, `patch_pvc_metadata`, `PvcState.labels`/annotations; names use `fk-lock-`; `keys.py` and tests listed. |
| I7 existing tests affected | Added adoption, workspace, concurrency, settings, and keys tests to Modify. |
| I8 098/097 ownership contradictions | 098 owns transfer readiness and its own `test_unit15_gateway.py` additions; 097 owns the base conflict/status tests; sequence 097->098->099->100. |
| I9 099/097 contradictions | No-target `deny` has no reference or profile Lease; prune uses only `ProfileSupervisor.hold(profile_label)`; 099 owns prune and its recheck. |
| I10 reset-only quarantine not enforced | Export and abandon refuse quarantine; reset requires the explicit flag. |
| Minors | Evidence path fixed; unledgered re-seed wording fixed; distinct reference holder removed; `patch_pvc_metadata` named; TLA guards and test gaps added; dead-code entries expanded; 404 delete design added; `LeaseLostError` placement defined. |

### Round 2 assumptions review

| Finding | Resolution |
| --- | --- |
| C1 TLA model did not prove the delete property | Model now includes a stale fenced actor after expiry; the no-delete-after-loss claim is removed and the residual is accepted. |
| C2 fence is check-then-act | Fence before each destructive call; residual window documented; label-scoped deletes mitigate but do not repair adopted Job or PVC loss. |
| C3 gateway factory does not isolate API clients | `ApiClient(configuration)` passed to every API class; global loader removed from the factory. |
| C4 fence after Job creation leaves an unrecorded Job | Fence before create; record `_active` and the Secret immediately after create. |
| C5 quarantine not the only delete path | Export and abandon refuse quarantine; reset is the only delete path and requires `quarantine=True` or a recorded export/abandonment. |
| C6 prepare/reacquire state machine contradictory | Early return after acquire/fence, `_prepared_epoch` match, own-claim recover, no re-seed. |
| I1 `LeaseLostError` swallowed | Re-raised before broad handlers. |
| I2 cancel double delete | `_delete_active` is the single owner; `cancel_active` sets the sticky flag and calls it once. |
| I3 CLI reaper fence and run assertion | Reap receives the fence; every `--run` command asserts the entry run. |
| I4 `prune_egress` grouped with run commands | It takes only the profile Lease and no ledger. |
| I5 profile Lease model/099 interface | Run-holder/expiry guards added; `ensure` dependencies defined; 409 retry defined; `check_generation` owned by 099. |
| I6 thread safety and log pump | Heartbeats own guards and gateways; shared lost event; log pump gets a factory gateway. |
| I7 unledgered quarantine stamp | `_recover_unledgered` writes current cluster and settings hash. |
| I8 unledgered/prepared marker contradiction | `fabriek.io/prepared=<generation>` and `fabriek.io/quarantine` annotations; quarantine wins; labels must match. |
| I9 lease names and keys files | `fk-lock-run-`/`fk-lock-profile-`; `keys.py` and tests added to Files. |
| I10 real gateway 409 test and conflict type | `LeaseConflictError` and `ReferenceConflictError`; `test_unit15_gateway_conflict.py` with a stubbed real client. |
| I11 sequencing and test ownership | 097 creates the base `test_unit15_gateway.py`; 098 adds transfer readiness tests; sequence 097->098->099->100. |
| I12 evidence says prepare refuses unledgered PVC | Corrected: `volume.ensure` accepts and prepare re-seeds a new PVC, never an existing prepared one. |
| Minors | Lease path fixed; distinct reference holder removed; `patch_pvc_metadata` added; labels vs annotations fixed; `_adopted` session field; canonical lock dir; reference heartbeat test clarified; `AcquireResult` in `lease.py`; mid-prepare `_check_lease` replaced with fences; reset order fixed; `_wait_for_pod` cancel check added; `_abort_prepare` added. |

### Round 3 assumptions review

| ID | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| C1 | Critical | The fence-to-delete window was understated for an adopted active Job and a PVC delete. `StepJobRunner.adopt` can adopt an active Job; a stale holder's `_delete_active` or `cancel_active` can delete it after a fence; `OrphanReaper.recover` cannot adopt a deleted Job; PVC data cannot be re-ensured. | Design 7 now states both losses explicitly and removes every claim that the reaper repairs them. Design 14 leaves `_active` set on a failed delete. A resourceVersion precondition was considered and rejected because it does not stop a stale delete of an unchanged adopted Job or PVC. Tests cover the adopted-Job loss. |
| C2 | Critical | `LeaseConflictError` was Lease-only, but `reference.set_generation` and `activate` patch a ConfigMap and the plan retried a 409 as `LeaseConflictError`. | Added `ReferenceConflictError` for ConfigMap patch and delete only; Lease methods use `LeaseConflictError`; every other 409 stays generic. `RunReferenceStore` retries `ReferenceConflictError` once by re-reading. `test_unit15_gateway_conflict.py` covers the split. |
| C3 | Critical | `ProfileSupervisor.ensure` fenced only the run Lease; the profile Lease could expire during the 120s readiness wait. | The profile heartbeat runs through the wait; `ProfileLeaseHandle.assert_live()` is called after readiness and before publish and activate. The lost-profile-Lease case is tested with a readiness wait that outlives the Lease. |
| C4 | Critical | A fence loss during export deletion could not both report a partial pass and prevent `export_completed`; the public `ExportReport` was the wrong type. | Local deletion is deferred to plan 100. 097 keeps `ExportReport` unchanged, defines `LeaseLostError.partial` as an opaque optional attribute for 100, and `_do_export` re-raises a loss without recording completion. 100 owns `MirrorReport` and the partial report. |
| C5 | Critical | The plan claimed the reaper repairs a stale delete, but it cannot repair an adopted Job or PVC. | The repair claim is removed from Design 7, Decisions 6 and 17, and the TLA scope. The plan now names the unrecoverable outcomes and the narrow reset-only PVC window. |
| C6 | Critical | The profile Lease could be lost without any observation point inside `ensure`, so activation could proceed under a dead profile Lease. | `handle.assert_live()` checks the profile lost event and `lease.check()` after readiness and again before activation; a loss raises `LeaseLostError` and stops before publish or activate. |
| I1 | Important | `AcquireResult.epoch` was undefined for a same-holder unexpired re-acquire, so the repeated-prepare early return was unreachable. | Design 1: same-holder unexpired returns the stored epoch and `reacquired=False`; only create and takeover increment. A contention test covers the early return. |
| I2 | Important | Heartbeats shared the wrong holder token, used the session gateway, did not re-check a failed renewal, used `time.sleep`, and could be duplicated. | Design 5: the run heartbeat shares the session holder, each heartbeat owns a gateway and a `RunReferenceStore`, a failed renewal that `check()` confirms live does not set lost, the loop uses `Event.wait`, and `RunSupervisor` starts exactly one heartbeat per acquisition. |
| I3 | Important | `_reconfigure` ran before `_lease`; adoption rebuilt volume/transfer/jobs/proxy/netpol/cleanup but not `_reference`, `_reaper`, or `_profile_supervisor`; the log gateway was undefined. | Design 6: lease first, then `_bind_claim`; adoption rebuilds every claim-bound object, including reference, reaper, and profile supervisor; the fence is lazy; `StepJobRunner` receives a distinct `log_gateway`. `test_unit15_session.py` and `test_unit15_adoption.py` cover the order. |
| I4 | Important | `_recover_unledgered` used a run-only selector, and `run_selector` omitted the session; `own_claim` had no definition. | Design 11 lists PVCs by run and reads each PVC's own run/session/entry labels, records the PVC session in the ledger, and defines `own_claim` by the ledger entry's run. A foreign-session PVC is preserved, not deleted. |
| I5 | Important | Prepared and quarantine had two sources with no write order or generations; the 098 crash state and quarantine-wins rule were undefined. | Design 9 pins the ledger-before-seed and annotation-before-ledger order, adds `prepared_generation`, reconciles the annotation and ledger crash states, and makes quarantine win. Tests cover each crash point. |
| I6 | Important | The quarantine retry error told the operator to export or abandon, which the same plan refuses. | Added `WorkspaceQuarantineError` naming `workspace reset --run`; prepare retry, export, and abandon all use it. The exact message is tested. |
| I7 | Important | `lease_live` treated a malformed or empty `renewTime` as `0.0` and therefore expired. | Design 3 makes a malformed timestamp live and never expired; `_parse` returns `None`; a malformed Lease cannot be taken over; prune preserves it. Tests cover the helper and prune. |
| I8 | Important | `LeaseLostError` and `LeaseConflictError` had no base-type or re-raise rules, and several broad handlers swallowed them. | Design 17 defines the hierarchy under `BackendExecutionError` and `BackendConfigurationError` and lists every re-raise site: session cancel/close, jobs, cleanup, recovery, and `_abort_prepare`. Tests assert `LeaseLostError` is not converted to a success or a plain cleanup failure. |
| I9 | Important | The CLI ignored `OrphanReport.failed` and printed success after `FAIL:`. | Design 16 checks the report on export, abandon, and reset, prints each failure as `FAIL:`, returns 1, and never prints a success line after a failure. `test_unit15_cli.py` covers all three commands. |
| I10 | Important | The 099 `ProfileSupervisor.hold` signature contradicted 097. | Design 12 pins `hold(profile_label) -> ProfileLeaseHandle` with `assert_live()` and no required run fence; `ensure` requires the run fence; the constructor takes `run_fence` of `Fence or None`. 099 passes `None` for prune. The TLA scope says the no-run prune holder is not modelled. |
| I11 | Important | The settings hash did not include egress profile targets. | Plan 097 adds the canonical `egress_profiles` mapping to `settings_hash`, covering target sets and per-profile image overrides. `test_unit15_settings.py` covers a target change. The README upgrade note requires export or abandonment with the old config. 099's statement that `egress_profiles` is absent is superseded; 099 consumes the new hash. |
| I12 | Important | Plan 100's `pvc_uid` had no `PvcState.uid`. | `PvcState.uid: str = ""` is added, `_pvc_state` reads `metadata.uid`, and the fake gateway and gateway tests set and assert it. Plan 100 can read it. |
| I13 | Important | 098's nested `.git` exclusion was not wired into the export apply/write filter. | This is 098's implementation item. It is recorded here as a cross-plan handoff: 098 must add the nested `.git` check to the apply/write filter, and `test_unit15_export_safety.py` must cover a nested `.git` file. 097 does not duplicate the filter. |
| I14 | Important | Plan 100's crash after a complete baseline with `prepared=False`, `quarantine=False` was not reset-able. | Design 9 defines it as a promote-on-next-prepare state, not reset-eligible. Design 10 and `test_unit15_seed_quarantine.py` enforce that reset refuses it. The superseded 098 wording that reset can delete this state is not carried forward. |
| I15 | Important | The TLA model did not exercise cross-run profile contention or profile expiry, yet the plan claimed cross-run profile serialization. | The cross-run claim is removed. The Concurrency model states the single-run scope, the absence of `ExpireProfile`, and the absence of the no-run prune holder; profile expiry is unit-tested. The model is unchanged and TLC re-run. |
| I16 | Important | `ProfileSupervisor.ensure` omitted `reference.set_generation(profile.digest)` before `check_generation`. | Design 12 pins `publish -> set_generation -> check_generation -> activate` and names `_do_prepare` as the caller. The profile test asserts the order. |
| M1 | Minor | Maintenance types were named without constructor or method signatures. | Added the `## Contracts` section with exact signatures for `AcquireResult`, `LeaseGuard`, `lease_live`, both heartbeats, `Fence`, `GatewayFactory`, `ProfileLeaseHandle`, `ProfileSupervisor`, `VolumeState`, and `PvcState`. |
| M2 | Minor | `RunSupervisor`'s remaining role was undefined after removing its renewals. | It owns the command queue and the two heartbeat lifetimes, with `start_lease_heartbeat`, `start_reference_heartbeat`, `stop`, and the shared lost events. Design 6 defines it. |
| M3 | Minor | The CLI run Lease had no `fabriek.io/run` label. | `_lease(run_id)` sets `fabriek.io/run=<normalized run_id>`; `test_unit15_cli.py` asserts it. |
| M4 | Minor | `_lease(run_id)` and `reset.lock` were undefined. | Design 16 defines both: `_run_lease(run_id)` context manager with stop/join before release, and `<state_dir>/fabriek-kubernetes/locks/reset.lock` with `fcntl.flock`. |
| M5 | Minor | The CLI heartbeat was not stopped and joined before release. | Design 16 and the CLI test require `stop()` then `release()`. |
| M6 | Minor | The fake gateway's stale `resourceVersion` raised a generic error, not `LeaseConflictError`. | `tests/support/unit15_fake_gateway.py` raises `LeaseConflictError` on a stale Lease update and `ReferenceConflictError` on a stale ConfigMap patch; the contention and reference tests assert the types. |
| M7 | Minor | `NoDeleteWithoutObservedFence` was stated too broadly. | The Concurrency model now says it proves a delete is preceded by an observed fence by some actor, not by the deleting actor or a current holder. |
| M8 | Minor | The evidence still claimed a distinct reference holder before recreate. | Removed; the reference heartbeat uses the same owner token and never recreates. |
| M9 | Minor | The `load_kube_config` scan was too broad and did not exclude `get_default_copy`. | Verification plan 5 now bans `config.load_kube_config(` without `client_configuration` and bans `Configuration.get_default_copy()`. |
| M10 | Minor | `FABRIEK_LOCK_DIR` was undocumented. | Design 18 and the README/CONCURRENCY documentation define the variable, default, permissions, and stale-file behavior. |
| M11 | Minor | The plan mixed `patch_pvc` and `patch_pvc_metadata`. | `patch_pvc_metadata` is the single name in Contracts, Design 9, Files, and the gateway tests. |
| M12 | Minor | 098's adopted flag setter was undefined. | Design 8 states `_adopt_prior` sets `self._adopted = True`, `_persist_ledger` writes `entry.adopted`, and 098 defines the field. `test_unit15_adoption.py` covers it. |
| T1 | Minor | A `tlacli` TLC 2.15 jar rejects `CHECK_DEADLOCK FALSE` at config line 1. | The cfg keeps the standard keyword; verification uses the TLA+ tools jar, which accepts it. Re-run 2026-12-10: PASS, 4,677,367 generated, 597,100 distinct, depth 27. |

Remaining risk after Round 3: the residual adopted-Job and PVC losses are accepted, not eliminated. Plan 098 must wire its nested `.git` write filter and align its crash-state sentence, plan 099 must consume `hold(profile_label)` with no run fence, and plan 100 must attach `MirrorReport` to `LeaseLostError.partial`. Those are cross-plan handoffs, not 097 implementation gaps.
