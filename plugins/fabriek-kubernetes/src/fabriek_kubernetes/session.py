"""The run-scoped Kubernetes backend session.

One session per run or fanout entry. It returns execution facts only: the
plugin never owns traversal, retries, verdicts, attempt accounting, or the run
store. ``prepare`` and ``close`` are idempotent; ``logs`` is mandatory.
Lifecycle operations are serialized through one command queue, while
``cancel`` is a priority command that interrupts the in-flight execute.
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from collections.abc import AsyncIterator, Mapping

from fabriek.plugin import (
    BackendCancelledError,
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
from .concurrency.lease import LeaseGuard
from .concurrency.local_guard import LocalWorkspaceGuard
from .concurrency.references import RunReferenceStore
from .concurrency.supervisor import (
    CommandQueue,
    ProfileSupervisor,
    RunSupervisor,
)
from .egress.network_policy import NetworkPolicyFactory
from .egress.profiles import EgressProfileCatalog
from .egress.proxy import EgressProxyInstaller
from .execution.jobs import JobHandle, JobSpec, StepJobRunner
from .execution.logs import LogStreamer
from .identity import ResourceIdentity
from .recovery import LedgerEntry, OrphanReaper, RecoveryLedger
from .settings import KubernetesSettings
from .workspace.archive import WorkspaceArchive
from .workspace.export import ExportMirror
from .workspace.policy import MountDeclaration, WorkspacePolicy
from .workspace.transfer import WorkspaceTransfer
from .workspace.volume import RunVolume


class KubernetesBackendSession:
    backend_name = "kubernetes"

    def __init__(self, open_request: BackendOpenRequest,
                 settings: KubernetesSettings,
                 gateway: ClusterGateway,
                 identity: ResourceIdentity,
                 policy: WorkspacePolicy,
                 logs: LogStreamer) -> None:
        self._open_request = open_request
        self._settings = settings
        self._gateway = gateway
        self._identity = identity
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
        self._active_job_entry: dict = {}
        self._queue = CommandQueue()
        self._renderer = _renderer()
        self._archive = WorkspaceArchive()
        self._mirror = ExportMirror()
        self._catalog = EgressProfileCatalog.from_settings(settings)
        self._resource_identity = identity
        self._reconfigure(identity)
        self._ledger = RecoveryLedger(open_request.state_dir)
        self._reaper = OrphanReaper(gateway, identity, self._ledger, settings)
        self._guard = LocalWorkspaceGuard(open_request.state_dir,
                                          self._workspace)
        self._cluster_id = gateway.cluster_identity()
        self._settings_hash = settings.settings_hash()
        self._run_key = RunKey(cluster_id=self._cluster_id,
                               namespace=settings.namespace,
                               run_id=identity.run)
        holder = f"{identity.session}:{uuid.uuid4().hex[:8]}"
        labels = {"fabriek.io/run": identity.labels("x")["fabriek.io/run"]}
        self._lease = LeaseGuard(
            gateway, settings.namespace, self._run_key.lease_name(), holder,
            settings.leases, labels=labels)
        self._profile_key = ProfileKey(
            cluster_id=self._cluster_id, namespace=settings.namespace,
            profile_label=settings.egress_profile)
        self._profile_lease = LeaseGuard(
            gateway, settings.namespace, self._profile_key.lease_name(),
            holder, settings.leases,
            labels={"fabriek.io/profile": settings.egress_profile})
        self._profile_supervisor = ProfileSupervisor(self._profile_lease)
        self._reference = RunReferenceStore(
            gateway, self._run_key, identity.session, holder, settings.leases,
            profile_label=settings.egress_profile)
        self._supervisor = RunSupervisor(
            self._lease, self._reference, settings.leases.renew_seconds)
        self._profile = None

    def _reconfigure(self, identity: ResourceIdentity) -> None:
        """(Re)build the claim-scoped collaborators for one identity.

        On a fresh run this uses the session's own identity. On the adoption
        path it uses the ledger's recorded run and session identity, so the
        PVC, selectors, transfer, Jobs, export, and cleanup all address the
        adopted resource set and never a second claim.
        """
        self._volume = RunVolume(
            self._gateway, self._settings, identity, self._renderer)
        self._transfer = WorkspaceTransfer(
            self._gateway, self._settings, identity, self._renderer)
        self._jobs = StepJobRunner(
            self._gateway, self._settings, identity, self._volume, self._logs,
            self._renderer, on_started=self._record_active_job,
            on_finished=self._clear_active_job)
        self._proxy = EgressProxyInstaller(
            self._gateway, self._settings, identity, self._renderer)
        self._netpol = NetworkPolicyFactory(
            self._gateway, self._settings, identity, self._renderer)
        self._cleanup = CleanupCoordinator(
            self._gateway, identity, self._volume, self._settings, self._logs)

    def _adopt_prior(self, prior: LedgerEntry) -> None:
        """Attach to a prior attempt's recorded identity and claim.

        The new process never relabels the adopted resources: the claim name,
        the full identity selectors, the export transfer, and the cleanup set
        all come from the ledger's recorded run and session.
        """
        adopted = ResourceIdentity(
            run=prior.run or self._identity.run,
            session=prior.session or self._identity.session,
            entry=prior.entry or self._identity.entry,
            namespace=prior.namespace or self._identity.namespace)
        self._resource_identity = adopted
        self._reconfigure(adopted)
        self._volume.pvc_name = prior.pvc_name or self._volume.pvc_name
        existing = self._gateway.get_pvc(
            self._volume.pvc_name, self._volume.identity.namespace)
        if existing is None:
            raise BackendExecutionError(
                "the recovery ledger records an active Job for run "
                f"{prior.run!r} but its claim {self._volume.pvc_name!r} is "
                "missing; refusing to guess")
        self._volume.state = existing
        self._volume.phase = "active"
        self._volume.export_completed = bool(prior.export_completed)
        self._volume.abandoned = bool(prior.abandoned)
        self._volume.job_started = True
        self._volume.workspace_may_be_unique = True
        self._active_job_entry = dict(prior.active_job or {})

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
        if self._lease.lost or self._supervisor.lease_lost:
            raise BackendExecutionError(
                "the run Lease was lost; refusing further mutation "
                "(retryable)")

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

    async def _do_prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        if self._prepared and self._prepared_workspace is not None:
            return self._prepared_workspace
        self._logs.emit("prepare_started")
        self._guard.acquire()
        self._lease.acquire()
        prior = self._ledger.load_verified(
            self._identity.run, self._cluster_id, self._settings_hash)
        report = self._reaper.recover(entry=prior)
        if report.failed:
            raise BackendExecutionError(
                "orphan recovery failed; preserving resources: "
                + ", ".join(report.failed))
        if report.preserved and not report.adopted:
            raise BackendExecutionError(
                "a preserved workspace exists for this run; run "
                "'workspace export' or 'workspace abandon' first")
        adopt = bool(report.adopted) and prior is not None
        if adopt:
            self._adopt_prior(prior)
        workspace = request.workspace or self._workspace
        self._profile = self._catalog.get(self._settings.egress_profile)
        self._profile_supervisor.acquire()
        try:
            self._reference.publish()
            self._proxy.ensure(self._profile)
            self._reference.set_generation(self._profile.digest)
            self._reference.activate()
        finally:
            self._profile_supervisor.release()
        self._supervisor.start()
        self._netpol.apply(self._profile)
        self._logs.emit("network_policy_applied")
        self._logs.emit("proxy_ready",
                        payload={"profile": self._profile.name})
        self._logs.emit("workspace_policy_decoded",
                        payload={"write_paths": list(self._policy.write_paths)})
        if adopt:
            self._jobs.adopt(prior.active_job)
            self._logs.emit("seed_complete",
                            payload={"entries": 0, "adopted": True})
            self._prepared = True
            self._status = "prepared"
            self._prepared_workspace = PreparedWorkspace(root=workspace)
            self._persist_ledger()
            return self._prepared_workspace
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
        self._volume.ensure(estimate)
        self._logs.emit("pvc_ready", payload={"pvc": self._volume.pvc_name})
        self._check_lease()
        stream = self._archive.open_seed_stream(plan)
        self._transfer.seed(plan, stream)
        self._logs.emit("seed_complete",
                        payload={"entries": len(plan.entries)})
        self._prepared = True
        self._status = "prepared"
        self._prepared_workspace = PreparedWorkspace(root=workspace)
        self._persist_ledger()
        return self._prepared_workspace

    def _record_active_job(self, handle: JobHandle) -> None:
        self._active_job_entry = {
            "name": handle.name, "step": handle.step, "role": "step",
            "execution": handle.execution, "pod": handle.pod_name}
        if self._prepared:
            self._persist_ledger()

    def _clear_active_job(self) -> None:
        self._active_job_entry = {}
        if self._prepared:
            self._persist_ledger()

    def _persist_ledger(self) -> None:
        entry = self._ledger.load(self._identity.run) or LedgerEntry()
        entry.cluster_id = self._cluster_id
        entry.settings_hash = self._settings_hash
        entry.run = self._resource_identity.run
        entry.session = self._resource_identity.session
        entry.entry = self._resource_identity.entry
        entry.namespace = self._resource_identity.namespace
        entry.pvc_name = self._volume.pvc_name
        entry.workspace = self._workspace
        entry.export_completed = self._volume.export_completed
        entry.abandoned = self._volume.abandoned
        entry.active_job = dict(self._active_job_entry)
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
        entry.updated_at = f"{time.time():.6f}"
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
        self._check_lease()
        self._logs.emit("provision_started")
        spec = JobSpec(
            role="provision", command=command, env=dict(env),
            cwd=self._settings.workspace_mount_path,
            mounts=(MountDeclaration(path=".", mode="rw"),),
            timeout_seconds=self._settings.timeouts.provision_seconds)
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
        self._check_lease()
        self._status = "executing"
        self._executing = True
        profile = self._catalog.resolve_for_request(
            request, self._settings.egress_profile)
        mounts = self._mounts_for(request)
        spec = JobSpec(
            role="step", command=request.command, step=request.step,
            cwd=self._map_cwd(request.cwd), env=dict(request.env),
            mounts=mounts, timeout_seconds=request.timeout,
            egress_profile=profile,
            labels={"fabriek.io/profile": profile.name})
        try:
            outcome = await self._jobs.run(spec)
        finally:
            self._executing = False
            self._status = "cancelled" if self._cancelled else "prepared"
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
        self._check_lease()
        self._logs.emit("export_started")
        archive = self._transfer.export(self._policy)
        if archive.size_bytes == 0:
            self._volume.record_export_completed()
            self._persist_ledger()
            self._logs.emit("export_complete", payload={"exported": False})
            return ExportReport(exported=False, detail="no declared changes")
        plan = self._mirror.plan(self._workspace, self._policy)
        report = self._mirror.apply(archive, plan, self._policy)
        self._volume.record_export_completed()
        self._persist_ledger()
        self._logs.emit("export_complete",
                        payload={"exported": report.exported})
        return report

    async def cancel(self, reason: str) -> None:
        self._cancelled = True
        if self._prepared:
            try:
                self._reference.drain()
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
        try:
            if self._prepared:
                plan = self._cleanup.plan(
                    export_completed=self._volume.export_completed,
                    abandoned=self._volume.abandoned,
                    workspace_unique=self._volume.workspace_may_be_unique,
                    retain=self._settings.workspace_retention == "keep")
                try:
                    report = self._cleanup.execute(plan)
                except BackendError:
                    self._persist_ledger()
                    raise
                if report.preserved:
                    self._persist_ledger()
                    self._logs.emit(
                        "cleanup_complete",
                        payload={"preserved": list(report.preserved)})
                else:
                    self._ledger.clear(self._identity.run)
                    self._logs.emit(
                        "cleanup_complete",
                        payload={"deleted": list(report.deleted)})
            self._status = "closed"
        finally:
            try:
                await self._supervisor.stop()
            except Exception:
                pass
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
                self._profile_supervisor.release()
            except Exception:
                pass
            try:
                self._guard.release()
            except Exception:
                pass
            self._logs.finish()


def _renderer():
    from .manifests import ManifestRenderer
    return ManifestRenderer()
