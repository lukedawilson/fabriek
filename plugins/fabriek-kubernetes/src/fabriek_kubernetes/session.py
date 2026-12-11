"""The run-scoped Kubernetes backend session.

One session per run or fanout entry. It returns execution facts only: the
plugin never owns traversal, retries, verdicts, attempt accounting, or the run
store. ``prepare`` and ``close`` are idempotent; ``logs`` is mandatory.
Lifecycle operations are serialized through one command queue, while
``cancel`` sets a sticky flag and deletes the active Job once.

The run Lease is the cross-machine authority. A live ``Fence`` checks it
immediately before every destructive call; the fence is a best-effort guard,
not a distributed transaction.
"""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import AsyncIterator, Mapping

from fabriek.plugin import (
    BackendConfigurationError,
    BackendError,
    BackendExecutionError,
    BackendOpenRequest,
    BackendResult,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    LogEvent,
    PrepareRequest,
    PreparedWorkspace,
)

from .cleanup import CleanupCoordinator
from .cluster.gateway import ClusterGateway
from .concurrency.keys import ProfileKey, RunKey
from .concurrency.lease import LeaseGuard, new_holder
from .concurrency.local_guard import LocalWorkspaceGuard
from .concurrency.maintenance import (
    Fence,
    LeaseHeartbeat,
    ReferenceHeartbeat,
)
from .concurrency.references import RunReferenceStore
from .concurrency.supervisor import (
    CommandQueue,
    ProfileSupervisor,
    RunSupervisor,
)
from .egress.network_policy import NetworkPolicyFactory
from .egress.profiles import EgressProfileCatalog
from .egress.proxy import EgressProxyInstaller
from .errors import LeaseLostError, WorkspaceQuarantineError
from .execution.jobs import JobHandle, JobSpec, StepJobRunner
from .execution.logs import LogStreamer
from .identity import ResourceIdentity, normalize
from .recovery import LedgerEntry, OrphanReaper, RecoveryLedger
from .settings import KubernetesSettings
from .workspace.archive import WorkspaceArchive
from .workspace.baseline import (Baseline, BaselineClaim, BaselineStatus,
                                 SeedBaselineStore)
from .workspace.export import ExportMirror
from .workspace.policy import MountDeclaration, WorkspacePolicy
from .workspace.transfer import WorkspaceTransfer
from .workspace.volume import RunVolume


class _SameGatewayFactory:
    """Fallback factory used when a caller supplies a single gateway."""

    def __init__(self, gateway: ClusterGateway) -> None:
        self._gateway = gateway

    def create(self) -> ClusterGateway:
        return self._gateway


def _quarantine_message(run: str) -> str:
    return (
        f"the workspace PVC for run {run!r} is quarantined after a failed "
        f"seed; run 'reset --run {run}' to delete it")


class KubernetesBackendSession:
    backend_name = "kubernetes"

    def __init__(self, open_request: BackendOpenRequest,
                 settings: KubernetesSettings,
                 gateway: ClusterGateway,
                 identity: ResourceIdentity,
                 policy: WorkspacePolicy,
                 logs: LogStreamer,
                 gateway_factory=None) -> None:
        self._open_request = open_request
        self._settings = settings
        self._gateway = gateway
        self._gateway_factory = gateway_factory or _SameGatewayFactory(gateway)
        self._identity = identity
        self._resource_identity = identity
        self._policy = policy
        self._logs = logs
        self._workspace = open_request.workspace
        self._status = "opened"
        self._prepared = False
        self._closed = False
        self._cancelled = False
        self._executing = False
        self._prepare_inflight = False
        self._execute_inflight = False
        self._prepared_workspace: PreparedWorkspace | None = None
        self._prepared_generation = 0
        self._prepared_epoch: int | None = None
        self._adopted = False
        self._reference_published = False
        self._quarantined = False
        self._active_job_entry: dict = {}
        self._renderer = _renderer()
        self._archive = WorkspaceArchive()
        self._seed = None
        self._mirror = ExportMirror()
        self._catalog = EgressProfileCatalog.from_settings(settings)
        self._ledger = RecoveryLedger(open_request.state_dir)
        self._baselines = SeedBaselineStore(open_request.state_dir)
        self._cluster_id = gateway.cluster_identity()
        self._settings_hash = settings.settings_hash()
        self._run_key = RunKey(cluster_id=self._cluster_id,
                               namespace=settings.namespace,
                               run_id=identity.run)
        self._holder = new_holder("run")
        self._lease_lost = threading.Event()
        self._reference_lost = threading.Event()
        self._lease = LeaseGuard(
            gateway, settings.namespace, self._run_key.lease_name(),
            self._holder, settings.leases, labels=self._lease_labels(identity))
        self._fence = Fence(self._lease_lost, self._lease.check)
        self._log_gateway = self._build_log_gateway()
        self._profile_key = ProfileKey(
            cluster_id=self._cluster_id, namespace=settings.namespace,
            profile_label=settings.egress_profile)
        self._profile = None
        self._cancel_lock = threading.Lock()
        self._ledger_prepared: bool | None = None
        self._ledger_generation = 0
        self._ledger_quarantine = False
        self._bind_claim(identity)
        self._queue = CommandQueue()
        self._bind_supervisor(self._queue)
        self._guard = LocalWorkspaceGuard(open_request.state_dir,
                                          self._workspace)

    def _lease_labels(self, identity: ResourceIdentity) -> dict:
        return {
            "fabriek.io/run": normalize(identity.run),
            "fabriek.io/profile": self._settings.egress_profile,
        }

    def _build_log_gateway(self) -> ClusterGateway:
        try:
            return self._gateway_factory.create()
        except Exception:
            return self._gateway

    def _bind_claim(self, identity: ResourceIdentity) -> None:
        """(Re)build every claim-scoped collaborator for one identity."""
        self._resource_identity = identity
        run_key = RunKey(cluster_id=self._cluster_id,
                         namespace=identity.namespace, run_id=identity.run)
        self._volume = RunVolume(
            self._gateway, self._settings, identity, self._renderer)
        self._transfer = WorkspaceTransfer(
            self._gateway, self._settings, identity, self._renderer)
        self._jobs = StepJobRunner(
            self._gateway, self._settings, identity, self._volume, self._logs,
            self._renderer, on_started=self._record_active_job,
            on_finished=self._clear_active_job, fence=self._fence,
            log_gateway=self._log_gateway)
        self._proxy = EgressProxyInstaller(
            self._gateway, self._settings, identity, self._renderer)
        self._netpol = NetworkPolicyFactory(
            self._gateway, self._settings, identity, self._renderer)
        self._cleanup = CleanupCoordinator(
            self._gateway, identity, self._volume, self._settings, self._logs,
            fence=self._fence)
        self._reference = RunReferenceStore(
            self._gateway, run_key, identity.session, self._holder,
            self._settings.leases,
            profile_label=self._settings.egress_profile)
        self._reaper = OrphanReaper(
            self._gateway, identity, self._ledger, self._settings,
            self._baselines, fence=self._fence)
        self._profile_supervisor = ProfileSupervisor(
            self._proxy, self._settings, self._gateway_factory,
            run_fence=self._fence)

    def _bind_supervisor(self, queue: CommandQueue) -> None:
        old = getattr(self, "_supervisor", None)
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
        lease_gateway = self._gateway_factory.create()
        run_key = RunKey(cluster_id=self._cluster_id,
                         namespace=self._settings.namespace,
                         run_id=self._resource_identity.run)
        heartbeat_guard = LeaseGuard(
            lease_gateway, self._settings.namespace, run_key.lease_name(),
            self._holder, self._settings.leases,
            labels=self._lease_labels(self._resource_identity))
        reference_gateway = self._gateway_factory.create()
        heartbeat_reference = RunReferenceStore(
            reference_gateway, run_key, self._resource_identity.session,
            self._holder, self._settings.leases,
            profile_label=self._settings.egress_profile)
        self._supervisor = RunSupervisor(
            queue,
            LeaseHeartbeat(heartbeat_guard,
                           self._settings.leases.renew_seconds,
                           self._lease_lost),
            ReferenceHeartbeat(heartbeat_reference,
                               self._settings.leases.reference_renew_seconds,
                               self._reference_lost),
            self._lease_lost, self._reference_lost)

    def _adopt_prior(self, prior: LedgerEntry) -> None:
        """Attach to a prior attempt's recorded identity and claim."""
        adopted = ResourceIdentity(
            run=prior.run or self._identity.run,
            session=prior.session or self._identity.session,
            entry=prior.entry or self._identity.entry,
            namespace=prior.namespace or self._identity.namespace)
        self._bind_claim(adopted)
        self._bind_supervisor(self._queue)
        self._adopted = True
        self._ledger_prepared = prior.prepared
        self._ledger_generation = prior.prepared_generation
        self._ledger_quarantine = prior.quarantine
        self._volume.pvc_name = prior.pvc_name or self._volume.pvc_name
        existing = self._gateway.get_pvc(
            self._volume.pvc_name, self._volume.identity.namespace)
        if existing is None:
            raise BackendExecutionError(
                "the recovery ledger records an active Job for run "
                f"{prior.run!r} but its claim {self._volume.pvc_name!r} is "
                "missing; refusing to guess")
        self._volume.state = existing
        self._volume.pvc_uid = existing.uid
        self._volume.phase = "active"
        self._volume.export_completed = bool(prior.export_completed)
        self._volume.abandoned = bool(prior.abandoned)
        self._volume.job_started = True
        self._volume.workspace_may_be_unique = True
        self._active_job_entry = dict(prior.active_job or {})
        self._persist_ledger()

    @property
    def status(self) -> str:
        return self._status

    def logs(self) -> AsyncIterator[LogEvent]:
        return self._logs.stream()

    def _require_prepared(self, operation: str) -> None:
        if not self._prepared:
            raise BackendExecutionError(
                f"{operation} requires a successful prepare")

    def _check_lease(self) -> None:
        self._fence()

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        if self._prepare_inflight:
            raise BackendExecutionError(
                "a concurrent prepare is already in progress for this "
                "session")
        self._prepare_inflight = True
        try:
            return await self._queue.submit(lambda: self._do_prepare(request))
        finally:
            self._prepare_inflight = False

    def _do_prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        self._logs.emit("prepare_started")
        self._guard.acquire()
        if self._lease_lost.is_set() or self._lease.lost:
            self._reacquire()
        result = self._lease.acquire()
        self._supervisor.start_lease_heartbeat()
        self._fence()
        try:
            return self._prepare_locked(request, result)
        except BaseException:
            self._abort_prepare()
            raise

    def _reacquire(self) -> None:
        """Take a fresh holder after a lost Lease and rebuild the guard chain.

        The old heartbeats are stopped and joined, a new holder token and
        ``LeaseGuard`` replace the stale ones, and every object that captured
        the fence or the holder is rebuilt. Only in-memory prepare state is
        cleared; the PVC and ledger are left for the normal reconciliation.
        """
        try:
            self._supervisor.stop()
        except Exception:
            pass
        try:
            self._lease.release()
        except LeaseLostError:
            pass
        except Exception:
            pass
        identity = self._resource_identity
        preserved = (
            self._volume.job_started,
            self._volume.workspace_may_be_unique,
            self._volume.export_completed,
            self._volume.abandoned,
        )
        self._holder = new_holder("run")
        self._lease_lost = threading.Event()
        self._reference_lost = threading.Event()
        run_key = RunKey(cluster_id=self._cluster_id,
                         namespace=identity.namespace, run_id=identity.run)
        self._lease = LeaseGuard(
            self._gateway, identity.namespace, run_key.lease_name(),
            self._holder, self._settings.leases,
            labels=self._lease_labels(identity))
        self._fence = Fence(self._lease_lost, self._lease.check)
        self._prepared = False
        self._prepared_workspace = None
        self._prepared_generation = 0
        self._prepared_epoch = None
        self._adopted = False
        self._reference_published = False
        self._bind_claim(identity)
        # The claim identity did not change, so _prepare_locked will not call
        # _adopt_prior. Carry the in-memory preservation state across the
        # rebuilt RunVolume or close would treat the unexported claim as safe
        # to delete.
        (self._volume.job_started, self._volume.workspace_may_be_unique,
         self._volume.export_completed, self._volume.abandoned) = preserved
        self._bind_supervisor(self._queue)

    def _prepare_locked(self, request: PrepareRequest,
                        acquired) -> PreparedWorkspace:
        if (self._prepared and self._prepared_workspace is not None
                and self._prepared_epoch == acquired.epoch):
            # A repeated prepare under the same Lease epoch must not recover
            # or reap this live session's own claim, even after its export.
            self._ensure_reference_live()
            return self._prepared_workspace
        identity = self._identity
        prior = self._ledger.load_verified(
            identity.run, self._cluster_id, self._settings_hash)
        if prior is not None and prior.run and prior.run != identity.run:
            raise BackendConfigurationError(
                f"the recovery ledger records run {prior.run!r}, not "
                f"{identity.run!r}; refusing to adopt a different claim")
        own_claim = prior is not None and prior.run == identity.run
        report = self._reaper.recover(entry=prior, own_claim=own_claim)
        self._fence()
        for warning in report.warnings:
            self._logs.emit(
                "baseline_clear_failed",
                payload={"error": warning}, level="warning")
        if report.failed:
            raise BackendExecutionError(
                "orphan recovery failed; preserving resources: "
                + ", ".join(report.failed))
        if prior is None:
            prior = self._ledger.load(identity.run)
            own_claim = prior is not None and prior.run == identity.run
        if prior is not None:
            self._ledger_prepared = prior.prepared
            self._ledger_generation = prior.prepared_generation
            self._ledger_quarantine = prior.quarantine
            if prior.pvc_name:
                self._volume.pvc_name = prior.pvc_name
        if prior is not None and prior.quarantine:
            self._quarantined = True
            raise WorkspaceQuarantineError(_quarantine_message(identity.run))
        job_adopt = bool(report.adopted)
        claim_adopt = own_claim and self._existing_claim(prior)
        if report.preserved and not job_adopt and not own_claim:
            raise BackendExecutionError(
                "a preserved workspace exists for this run; run "
                "'workspace export' or 'workspace abandon' first")
        if (job_adopt or claim_adopt) and prior is not None and \
                self._different_claim(prior):
            self._adopt_prior(prior)
        if job_adopt or claim_adopt:
            self._supervisor.start_lease_heartbeat()
            self._fence()
        workspace = request.workspace or self._workspace
        if job_adopt and prior is not None:
            self._ensure_profile_and_policy()
            self._jobs.adopt(prior.active_job)
            self._logs.emit("seed_complete",
                            payload={"entries": 0, "adopted": True})
            self._prepared = True
            self._prepared_epoch = acquired.epoch
            self._status = "prepared"
            self._prepared_workspace = PreparedWorkspace(root=workspace)
            self._persist_ledger()
            self._fence()
            return self._prepared_workspace
        return self._seed_workspace(request, workspace, prior,
                                    acquired.epoch)

    def _different_claim(self, prior: LedgerEntry) -> bool:
        current = self._resource_identity
        return (
            (prior.run or "") != current.run
            or (prior.session or "") != current.session
            or (prior.entry or "") != current.entry
            or (prior.namespace or self._settings.namespace)
            != current.namespace)

    def _ensure_profile_and_policy(self) -> bool:
        """Ensure the profile proxy and reference, then apply the policy."""
        self._profile = self._catalog.get(self._settings.egress_profile)
        self._fence()
        published = self._profile_supervisor.ensure(self._profile,
                                                    self._reference)
        self._fence()
        self._netpol.apply(self._profile)
        self._logs.emit("network_policy_applied")
        if self._profile.requires_proxy:
            self._logs.emit("proxy_ready",
                            payload={"profile": self._profile.name})
        else:
            self._logs.emit("proxy_skipped",
                            payload={"profile": self._profile.name})
        self._logs.emit("workspace_policy_decoded",
                        payload={"write_paths": list(self._policy.write_paths)})
        if published:
            self._reference_published = True
            self._supervisor.start_reference_heartbeat()
        return bool(published)

    def _ensure_reference_live(self) -> None:
        """Republish a missing or expired reference under the profile Lease.

        The reference heartbeat never recreates its ConfigMap; it marks the
        reference lost and exits. A repeated prepare must repair that state,
        or the run stays invisible to profile-generation checks while it
        still owns the run Lease. The cached claim is not reseeded.
        """
        if not self._reference_published:
            return
        if not self._reference_lost.is_set() and self._reference.is_live():
            return
        self._supervisor.stop_reference_heartbeat()
        self._reference_lost.clear()
        self._ensure_profile_and_policy()
        self._fence()

    def _existing_claim(self, prior: LedgerEntry | None) -> bool:
        if prior is None or not prior.pvc_name:
            return False
        namespace = prior.namespace or self._settings.namespace
        return self._gateway.get_pvc(prior.pvc_name, namespace) is not None

    def _seed_workspace(self, request: PrepareRequest, workspace: str,
                        prior: LedgerEntry | None,
                        epoch: int) -> PreparedWorkspace:
        plan = None
        source = "local"
        if self._settings.commit_archive:
            plan = self._archive.plan_commit(workspace, self._policy)
            source = "commit" if plan is not None else "local"
        if plan is None:
            plan = self._archive.plan_local(workspace, self._policy)
        self._logs.emit("seed_source_selected",
                        payload={"source": source,
                                 "commit_archive": self._settings.commit_archive})
        estimate = self._archive.estimate_bytes(plan)
        preexisting = self._gateway.get_pvc(
            self._volume.pvc_name, self._volume.identity.namespace) is not None
        self._fence()
        state = self._volume.ensure(estimate)
        self._logs.emit("pvc_ready", payload={"pvc": self._volume.pvc_name})
        self._fence()
        decision = self._prepared_decision(prior, state, preexisting)
        if decision == "prepared":
            self._ensure_profile_and_policy()
            self._prepared = True
            self._prepared_epoch = epoch
            self._status = "prepared"
            self._prepared_workspace = PreparedWorkspace(root=workspace)
            return self._prepared_workspace
        self._ledger_prepared = False
        self._ledger_generation = 0
        self._ledger_quarantine = False
        self._persist_ledger()
        self._ensure_profile_and_policy()
        claim = self._claim(state.uid)
        seed = None
        try:
            self._fence()
            seed = self._archive.build_seed(plan)
            self._seed = seed
            self._baselines.begin(seed, claim)
            self._transfer.seed(plan, seed)
            self._baselines.complete(seed, claim)
        except LeaseLostError:
            raise
        except Exception as exc:
            if seed is not None:
                try:
                    self._baselines.fail(seed, claim, str(exc))
                except BackendConfigurationError:
                    pass
            self._enter_quarantine()
            raise
        try:
            self._volume.mark_prepared(1)
        except LeaseLostError:
            raise
        except Exception:
            self._persist_ledger()
            raise
        self._ledger_prepared = True
        self._ledger_generation = 1
        self._ledger_quarantine = False
        self._prepared_generation = 1
        self._logs.emit("seed_complete",
                        payload={"entries": len(self._seed.entries)})
        self._prepared = True
        self._prepared_epoch = epoch
        self._status = "prepared"
        self._prepared_workspace = PreparedWorkspace(root=workspace)
        self._persist_ledger()
        self._fence()
        return self._prepared_workspace

    def _enter_quarantine(self) -> None:
        self._fence()
        self._volume.mark_quarantine(self._resource_identity.run)
        self._ledger_prepared = False
        self._ledger_generation = 0
        self._ledger_quarantine = True
        self._quarantined = True
        self._persist_ledger()

    def _prepared_decision(self, prior: LedgerEntry | None, state,
                           preexisting: bool) -> str:
        labels = self._volume.state.labels if self._volume.state else {}
        run_ok = labels.get("fabriek.io/run") == normalize(
            self._resource_identity.run)
        session_ok = labels.get("fabriek.io/session") == normalize(
            self._resource_identity.session)
        matches = run_ok and session_ok
        if state.quarantine:
            self._quarantined = True
            raise WorkspaceQuarantineError(
                _quarantine_message(self._resource_identity.run))
        if prior is None:
            if preexisting and not matches:
                self._enter_quarantine()
                raise WorkspaceQuarantineError(
                    _quarantine_message(self._resource_identity.run))
            if preexisting:
                return "seed"
            return "seed"
        if prior.prepared is True:
            if not preexisting:
                raise BackendConfigurationError(
                    f"the ledger records a prepared PVC for run "
                    f"{prior.run!r} that is missing; refusing to create a "
                    "fresh claim over it")
            if state.prepared and state.generation == prior.prepared_generation:
                self._ledger_prepared = True
                self._ledger_generation = state.generation
                self._prepared_generation = state.generation
                return "prepared"
            self._enter_quarantine()
            raise WorkspaceQuarantineError(
                _quarantine_message(self._resource_identity.run))
        if prior.prepared is False:
            if state.prepared:
                self._ledger_prepared = True
                self._ledger_generation = state.generation
                self._prepared_generation = state.generation
                self._persist_ledger()
                return "prepared"
            if preexisting:
                if matches and self._baseline_complete():
                    self._volume.mark_prepared(1)
                    self._ledger_prepared = True
                    self._ledger_generation = 1
                    self._prepared_generation = 1
                    self._persist_ledger()
                    return "prepared"
                self._enter_quarantine()
                raise WorkspaceQuarantineError(
                    _quarantine_message(self._resource_identity.run))
            return "seed"
        # prior.prepared is None: a schema-v1 entry.
        if preexisting:
            if not matches:
                self._enter_quarantine()
                raise WorkspaceQuarantineError(
                    _quarantine_message(self._resource_identity.run))
            if not state.prepared:
                self._volume.mark_prepared(0)
            self._ledger_prepared = True
            self._ledger_generation = state.generation
            self._prepared_generation = state.generation
            self._persist_ledger()
            return "prepared"
        return "seed"

    def _baseline_complete(self) -> bool:
        state = self._volume.state
        if state is None or not state.uid:
            return False
        claim = self._claim(state.uid)
        try:
            loaded = self._baselines.load(
                self._resource_identity.run,
                self._resource_identity.session, claim)
        except BackendConfigurationError:
            return False
        return (isinstance(loaded, Baseline)
                and loaded.header.status == BaselineStatus.COMPLETE.value)

    def _claim(self, pvc_uid: str) -> BaselineClaim:
        identity = self._resource_identity
        return BaselineClaim(
            run=identity.run, session=identity.session, entry=identity.entry,
            namespace=identity.namespace, cluster_id=self._cluster_id,
            settings_hash=self._settings_hash,
            workspace=os.path.realpath(self._workspace),
            pvc_name=self._volume.pvc_name, pvc_uid=pvc_uid)

    def _abort_prepare(self) -> None:
        try:
            self._supervisor.stop()
        except Exception:
            pass
        if self._reference_published:
            self._reference_published = False
            try:
                self._reference.drain()
                self._reference.delete()
            except Exception:
                pass
        try:
            self._lease.release()
        except Exception:
            pass
        try:
            self._guard.release()
        except Exception:
            pass

    def _record_active_job(self, handle: JobHandle) -> None:
        self._active_job_entry = {
            "name": handle.name, "step": handle.step, "role": handle.role,
            "execution": handle.execution, "pod": handle.pod_name}
        if self._prepared:
            self._persist_ledger()

    def _clear_active_job(self) -> None:
        self._active_job_entry = {}
        if self._prepared:
            self._persist_ledger()

    def _persist_ledger(self) -> None:
        entry = self._ledger.load(self._resource_identity.run) or LedgerEntry()
        entry.cluster_id = self._cluster_id
        entry.settings_hash = self._settings_hash
        entry.run = self._resource_identity.run
        entry.session = self._resource_identity.session
        entry.entry = self._resource_identity.entry
        entry.namespace = self._resource_identity.namespace
        entry.pvc_name = self._volume.pvc_name
        entry.pvc_uid = entry.pvc_uid or self._volume.pvc_uid
        entry.workspace = self._workspace
        entry.export_completed = self._volume.export_completed
        entry.abandoned = self._volume.abandoned
        entry.adopted = entry.adopted or self._adopted
        entry.active_job = dict(self._active_job_entry)
        entry.prepared = self._ledger_prepared
        entry.prepared_generation = self._ledger_generation
        entry.quarantine = self._ledger_quarantine
        entry.policy = {
            "format": self._policy.format,
            "state_dir": self._policy.state_dir,
            "exclude_paths": list(self._policy.exclude_paths),
            "cache_paths": list(self._policy.cache_paths),
            "write_paths": list(self._policy.write_paths),
            "steps": {
                name: {"mounts": [
                    {"path": mount.path, "mode": mount.mode}
                    for mount in entry_steps.mounts]}
                for name, entry_steps in self._policy.steps.items()},
        }
        entry.resources = {"all": [self._volume.pvc_name]}
        entry.updated_at = f"{_now():.6f}"
        if not entry.created_at:
            entry.created_at = entry.updated_at
        self._ledger.save(entry)

    async def provision(self, command: str,
                        env: Mapping[str, str]) -> None:
        self._require_prepared("provision")
        if not command.strip():
            return
        await self._queue.submit(lambda: self._do_provision(command, env))

    async def _do_provision(self, command: str,
                            env: Mapping[str, str]) -> None:
        self._require_prepared("provision")
        self._fence()
        self._logs.emit("provision_started")
        egress = self._catalog.run_egress(self._settings.egress_profile)
        spec = JobSpec(
            role="provision", command=command, env=dict(env),
            cwd=self._settings.workspace_mount_path,
            mounts=(MountDeclaration(path=".", mode="rw"),),
            timeout_seconds=self._settings.timeouts.provision_seconds,
            egress_profile=egress.profile,
            inject_proxy=egress.inject_proxy,
            labels={"fabriek.io/profile": self._settings.egress_profile})
        outcome = await self._jobs.run(spec)
        if outcome.timed_out or outcome.exit_code != 0:
            raise BackendExecutionError(
                f"provision Job {outcome.job_name!r} did not succeed "
                f"(exit={outcome.exit_code!r})")
        self._status = "provisioned"

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        if self._execute_inflight:
            raise BackendExecutionError(
                "an overlapping execute was refused; execute calls are "
                "serialized")
        self._execute_inflight = True
        try:
            return await self._queue.submit(
                lambda: self._do_execute(request))
        finally:
            self._execute_inflight = False

    async def _do_execute(self, request: ExecutionRequest) -> BackendResult:
        self._require_prepared("execute")
        if self._cancelled:
            from fabriek.plugin import BackendCancelledError
            raise BackendCancelledError("the session was cancelled")
        self._fence()
        self._status = "executing"
        self._executing = True
        egress = self._catalog.resolve_for_request(
            request, self._settings.egress_profile)
        mounts = self._mounts_for(request)
        spec = JobSpec(
            role="step", command=request.command, step=request.step,
            cwd=self._map_cwd(request.cwd), env=dict(request.env),
            mounts=mounts, timeout_seconds=request.timeout,
            egress_profile=egress.profile,
            inject_proxy=egress.inject_proxy,
            labels={"fabriek.io/profile": self._settings.egress_profile})
        try:
            outcome = await self._jobs.run(spec)
            if self._cancelled:
                from fabriek.plugin import BackendCancelledError
                raise BackendCancelledError("the session was cancelled")
        finally:
            self._executing = False
            self._status = "cancelled" if self._cancelled else "prepared"
        self._fence()
        return BackendResult(
            exit_code=outcome.exit_code,
            stdout=outcome.stdout,
            stderr=outcome.stderr,
            duration_seconds=outcome.duration_seconds,
            timed_out=outcome.timed_out,
            wrote_workspace=outcome.wrote_workspace,
            backend_name=self.backend_name)

    def _map_cwd(self, cwd: str | None) -> str:
        if not cwd:
            return ""
        local = os.path.abspath(cwd)
        root = os.path.abspath(self._workspace)
        if local != root and not local.startswith(root + os.sep):
            raise BackendExecutionError(
                f"execution cwd {cwd!r} is outside the prepared workspace")
        relative = os.path.relpath(local, root)
        mount = self._settings.workspace_mount_path.rstrip("/")
        if relative == ".":
            return mount
        return f"{mount}/{relative.replace(os.sep, '/')}"

    def _mounts_for(self, request: ExecutionRequest) -> tuple[MountDeclaration, ...]:
        declared = self._policy.mounts_for_step(request.step)
        if declared:
            return declared
        return tuple(MountDeclaration(path=path, mode="rw")
                     for path in request.mounts)

    def _workspace_writers(self) -> tuple[str, ...]:
        """Name every Job or pod that may still be writing the claim.

        ``_executing`` only covers this process's in-flight execute. An
        adopted Job, or a cancelled Job whose pod has not terminated yet, can
        still hold a writer while export would otherwise archive a moving
        workspace and record completion.
        """
        identity = self._resource_identity
        selector = identity.selector()
        writers: list[str] = []
        for job in self._gateway.list_jobs(identity.namespace, selector):
            if job.active or (not job.succeeded and not job.failed):
                writers.append(f"Job {job.name}")
        for pod in self._gateway.list_pods(identity.namespace, selector):
            running = any(status.running
                          for status in pod.container_statuses)
            if running or pod.phase not in ("Succeeded", "Failed"):
                writers.append(f"Pod {pod.name}")
        return tuple(writers)

    async def export(self, request: ExportRequest) -> ExportReport:
        if not self._prepared:
            return ExportReport(exported=False,
                                detail="no prepared remote workspace")
        if self._executing:
            raise BackendExecutionError(
                "export ran while a Job was active; refusing to read a "
                "moving workspace")
        return await self._queue.submit(lambda: self._do_export(request))

    async def _do_export(self, request: ExportRequest) -> ExportReport:
        if not self._prepared:
            return ExportReport(exported=False,
                                detail="no prepared remote workspace")
        self._fence()
        writers = self._workspace_writers()
        if writers:
            raise BackendExecutionError(
                "export ran while the workspace still had an active writer; "
                "refusing to read a moving workspace: " + ", ".join(writers))
        self._logs.emit("export_started")
        identity = self._resource_identity
        entry = self._ledger.load(identity.run)
        if entry is None:
            raise BackendConfigurationError(
                f"no recovery ledger for run {identity.run!r}; refusing to "
                "export")
        live = self._gateway.get_pvc(self._volume.pvc_name,
                                     identity.namespace)
        if live is None or not live.uid:
            raise BackendConfigurationError(
                f"the claim {self._volume.pvc_name!r} has no UID; refusing to "
                "export")
        if entry.pvc_uid and entry.pvc_uid != live.uid:
            raise BackendConfigurationError(
                f"the PVC {self._volume.pvc_name!r} was recreated with UID "
                f"{live.uid}; refusing to export run {identity.run!r}")
        claim = BaselineClaim(
            run=entry.run, session=entry.session, entry=entry.entry,
            namespace=entry.namespace, cluster_id=self._cluster_id,
            settings_hash=self._settings_hash,
            workspace=os.path.realpath(self._workspace),
            pvc_name=self._volume.pvc_name, pvc_uid=live.uid)
        loaded = self._baselines.load(identity.run, entry.session, claim)
        if isinstance(loaded, BaselineStatus):
            if loaded is BaselineStatus.MISSING:
                if not entry.adopted:
                    raise BackendConfigurationError(
                        _pre100_message(identity.run,
                                        self._open_request.state_dir))
                self._baselines.adopt_empty(claim)
                loaded = self._baselines.load(
                    identity.run, entry.session, claim)
            else:
                raise BackendConfigurationError(
                    f"seed baseline for run {identity.run!r} is "
                    f"{loaded.value}; refusing to export")
        baseline = loaded
        report = None
        try:
            archive = self._transfer.export(self._workspace, self._policy)
            if archive.valid is not True:
                raise BackendExecutionError(
                    "remote export archive is invalid; refusing to apply or "
                    "delete")
            plan = self._mirror.plan(
                self._workspace, self._policy,
                state_dir=self._open_request.state_dir)
            report = self._mirror.apply(
                archive, plan, self._policy, baseline, self._fence)
        except LeaseLostError as exc:
            if exc.partial is None and report is not None:
                exc.partial = report
            self._logs.emit("export_partial",
                            payload=_report_counts(exc.partial))
            raise
        try:
            self._fence()
        except LeaseLostError:
            self._logs.emit("export_partial",
                            payload=_report_counts(report))
            raise
        self._volume.pvc_uid = live.uid
        self._volume.record_export_completed()
        self._persist_ledger()
        self._logs.emit("export_complete", payload=_report_counts(report))
        for note in report.preserved:
            self._logs.emit("export_note", payload={
                "path": note.path, "reason": note.reason,
                "action": "preserved"})
        for note in report.skipped:
            self._logs.emit("export_note", payload={
                "path": note.path, "reason": note.reason,
                "action": "skipped"})
        return ExportReport(exported=report.exported,
                            detail=report.detail)

    async def cancel(self, reason: str) -> None:
        with self._cancel_lock:
            self._cancelled = True
            if self._prepared:
                try:
                    self._reference.drain()
                except LeaseLostError:
                    raise
                except BackendError:
                    pass
                await self._jobs.cancel_active(reason)
            self._status = "cancelled"

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._queue.submit(self._do_close)
        finally:
            await self._queue.stop()

    async def _do_close(self) -> None:
        self._logs.emit("cleanup_started")
        primary: BaseException | None = None
        try:
            if self._prepared:
                self._fence()
                plan = self._cleanup.plan(
                    export_completed=self._volume.export_completed,
                    abandoned=self._volume.abandoned,
                    workspace_unique=self._volume.workspace_may_be_unique,
                    retain=self._settings.workspace_retention == "keep")
                try:
                    report = self._cleanup.execute(plan)
                except LeaseLostError:
                    self._persist_ledger()
                    raise
                except BackendError:
                    self._persist_ledger()
                    raise
                if report.preserved:
                    self._persist_ledger()
                    self._logs.emit(
                        "cleanup_complete",
                        payload={"preserved": list(report.preserved)})
                else:
                    self._ledger.clear(self._resource_identity.run)
                    try:
                        self._baselines.clear(self._resource_identity.run)
                    except Exception as exc:  # pragma: no cover - best effort
                        self._logs.emit(
                            "baseline_clear_failed",
                            payload={"error": str(exc)}, level="warning")
                    self._logs.emit(
                        "cleanup_complete",
                        payload={"deleted": list(report.deleted)})
            self._status = "closed"
        except BaseException as exc:
            primary = exc
            raise
        finally:
            self._teardown(primary)

    def _teardown(self, primary: BaseException | None) -> None:
        try:
            self._supervisor.stop_reference_heartbeat()
        except Exception:
            pass
        lost: LeaseLostError | None = None
        if self._prepared and self._reference_published:
            self._reference_published = False
            try:
                self._reference.drain()
                self._reference.delete()
            except LeaseLostError as exc:
                lost = lost or exc
            except Exception:
                pass
        try:
            self._supervisor.stop_lease_heartbeat()
        except Exception:
            pass
        try:
            self._lease.release()
        except LeaseLostError as exc:
            lost = lost or exc
        except Exception:
            pass
        try:
            self._guard.release()
        except Exception:
            pass
        self._logs.finish()
        if primary is None and lost is not None:
            raise lost


def _pre100_message(run: str, state_dir: str) -> str:
    return (
        f"no seed baseline for run {run!r}; this preserved run predates "
        "baseline capture. Export or abandon it with the plugin version that "
        "created it, or abandon it now with 'fabriek-kubernetes --state-dir "
        f"{state_dir} workspace abandon --run {run}'. Abandon discards "
        "remote-only changes. Reset is refused until the run is exported or "
        "abandoned.")


def _report_counts(report) -> dict:
    if report is None:
        return {"wrote": 0, "deleted": 0, "preserved": 0, "skipped": 0,
                "complete": False}
    return {
        "wrote": report.wrote, "deleted": report.deleted,
        "preserved": len(report.preserved),
        "skipped": len(report.skipped), "complete": report.complete}


def _renderer():
    from .manifests import ManifestRenderer
    return ManifestRenderer()


def _now() -> float:
    import time
    return time.time()
