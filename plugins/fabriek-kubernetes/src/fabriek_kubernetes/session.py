"""One run-scoped Kubernetes execution session.

The session owns the client boundary, one claim, the active Job, the ordered
log stream, export state, and the cleanup scope. It returns execution facts
only: it never decides a verdict, retry, route, or run state.
"""

from __future__ import annotations

import asyncio
import posixpath
import sys
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import asdict, replace

from fabriek.plugin import (
    BackendCancelledError,
    BackendCleanupError,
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

from .cleanup import CleanupCoordinator, CleanupPlan
from .cluster.gateway import ClusterGateway
from .credentials import ClusterCredentials
from .egress.network_policy import NetworkPolicyFactory
from .egress.profiles import EgressProfile, EgressProfileCatalog
from .egress.proxy import EgressProxyInstaller
from .execution.jobs import JobOutcome, JobSpec, StepJobRunner
from .execution.logs import LogStreamer
from .identity import ResourceIdentity
from .manifests import ManifestRenderer
from .recovery import (
    LedgerEntry,
    OrphanReaper,
    RecoveryLedger,
    validate_recorded_settings,
)
from .security import permission_matrix
from .settings import KubernetesSettings
from .workspace.archive import ArchivePlan, BaselineEntry, WorkspaceArchive
from .workspace.export import ExportMirror
from .workspace.policy import MountDeclaration, WorkspacePolicy, workspace_has_files
from .workspace.transfer import WorkspaceTransfer
from .workspace.volume import RunVolume


def _mirror(message: str) -> None:
    sys.stdout.write(message + "\n")
    sys.stdout.flush()


class KubernetesBackendSession:
    backend_name = "kubernetes"

    def __init__(self, open_request: BackendOpenRequest,
                 settings: KubernetesSettings, gateway: ClusterGateway,
                 identity: ResourceIdentity, policy: WorkspacePolicy, *,
                 credentials: ClusterCredentials | None = None) -> None:
        self._open_request = open_request
        self._settings = settings
        self._gateway = gateway
        self._identity = identity
        self._policy = policy
        self._credentials = credentials
        self._renderer = ManifestRenderer()
        self._archive = WorkspaceArchive()
        self._catalog = EgressProfileCatalog.from_settings(settings)
        self._logs = LogStreamer(console=_mirror)
        self._ledger = RecoveryLedger(open_request.state_dir)
        self._adopt_entry: LedgerEntry | None = None
        self._wire(identity)
        self._prepared: PreparedWorkspace | None = None
        self._execution = 0
        self._executing = False
        self._cancelled = False
        self._closed = False
        self._status = ""
        self._baseline: tuple[BaselineEntry, ...] = ()
        self._execution_secret: str | None = None
        self._provision_execution = 0
        self._profile: EgressProfile | None = None
        self._bare = policy.empty and not workspace_has_files(open_request.workspace)

    def _wire(self, identity: ResourceIdentity) -> None:
        self._volume = RunVolume(self._gateway, self._settings, identity)
        self._transfer = WorkspaceTransfer(
            self._gateway, self._settings, identity, self._renderer)
        self._mirror = ExportMirror()
        self._jobs = StepJobRunner(
            self._gateway, self._settings, identity, self._volume, self._logs,
            self._renderer, on_job_started=self._record_ledger)
        self._cleanup = CleanupCoordinator(
            self._gateway, identity, self._volume, self._settings)
        self._reaper = OrphanReaper(
            self._gateway, identity, self._ledger, self._settings)
        self._netpol = NetworkPolicyFactory(
            self._gateway, self._settings, identity, self._renderer)
        self._proxy = EgressProxyInstaller(
            self._gateway, self._settings, self._renderer)

    @property
    def status(self) -> str:
        return self._status

    @property
    def identity(self) -> ResourceIdentity:
        return self._identity

    @property
    def volume(self) -> RunVolume:
        return self._volume

    def logs(self) -> AsyncIterator[LogEvent]:
        return self._logs.stream()

    def _ensure_prepared(self) -> None:
        if self._prepared is None:
            raise BackendExecutionError(
                "kubernetes session is not prepared; call prepare() first")

    def _record_ledger(self, secret_name: str | None = None) -> None:
        if secret_name is not None:
            self._execution_secret = secret_name
        if self._bare:
            return
        entry = LedgerEntry(
            scope=self._identity.scope,
            run=self._identity.run,
            session=self._identity.session,
            entry=self._identity.entry,
            namespace=self._settings.namespace,
            pvc_name=self._volume.pvc_name,
            workspace=self._open_request.workspace,
            policy=self._policy_snapshot(),
            resources={"jobs": [], "transfer": [self._identity.name("transfer")],
                       "network_policy": self._identity.name("netpol")},
            export_completed=self._volume.export_completed,
            abandoned=self._volume.abandoned,
            execution_secret=self._execution_secret,
            workspace_mount_path=self._settings.workspace_mount_path,
            transfer_image=self._settings.transfer_image,
            egress_profile=self._settings.egress_profile,
            baseline=[asdict(item) for item in self._baseline],
            settings={
                "namespace": self._settings.namespace,
                "workspace_mount_path": self._settings.workspace_mount_path,
                "transfer_image": self._settings.transfer_image,
                "egress_profile": self._settings.egress_profile,
            },
        )
        self._ledger.save(entry)

    def _policy_snapshot(self) -> dict:
        return {
            "format": self._policy.format,
            "state_dir": self._policy.state_dir,
            "exclude_paths": list(self._policy.exclude_paths),
            "cache_paths": list(self._policy.cache_paths),
            "write_paths": list(self._policy.write_paths),
            "steps": {name: {"mounts": [asdict(mount) for mount in step.mounts]}
                      for name, step in self._policy.steps.items()},
        }

    def _preflight(self) -> None:
        facts = self._gateway.namespace_facts(self._settings.namespace)
        if facts.psa_enforced != "restricted":
            raise BackendConfigurationError(
                f"namespace {self._settings.namespace!r} must be labelled "
                "pod-security.kubernetes.io/enforce=restricted")
        results = self._gateway.check_permissions(permission_matrix())
        for result in results:
            if not result.allowed:
                check = result.check
                raise BackendConfigurationError(
                    f"the kubeconfig identity lacks {check.verb} permission "
                    f"on {check.group}/{check.resource}")

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        if self._prepared is not None:
            return self._prepared
        workspace = request.workspace or self._open_request.workspace
        self._logs.emit(f"prepare started: {workspace}",
                        payload={"workspace": workspace})
        try:
            adopted = False
            if not self._bare:
                self._ledger.acquire_scope(self._identity.scope)
                adopted = self._recover_scope()
            self._preflight()
            profile = self._catalog.default()
            self._profile = profile if profile.targets else None
            if not adopted:
                plan = self._plan_archive(workspace)
                self._baseline = self._local_baseline(workspace)
                self._volume.ensure(self._archive.estimate_bytes(plan))
            if profile.targets:
                self._proxy.ensure(profile)
                self._logs.emit(
                    f"proxy ready: {profile.name}",
                    payload={"profile": profile.name})
            self._netpol.apply(self._profile)
            self._logs.emit("network policy applied")
            if not adopted:
                if plan.entries:
                    stream = self._archive.open_seed_stream(plan)
                    try:
                        self._transfer.seed(plan, stream)
                    finally:
                        stream.close()
                    self._logs.emit(
                        f"seed complete: {len(plan.entries)} entries",
                        payload={"entries": len(plan.entries)})
            self._record_ledger()
        except BackendError:
            await self._prepare_failed()
            raise
        except Exception as exc:
            await self._prepare_failed()
            raise BackendExecutionError(
                f"kubernetes prepare failed: {type(exc).__name__}") from exc
        self._prepared = PreparedWorkspace(root=workspace)
        self._status = "prepared"
        self._logs.emit("prepare complete")
        return self._prepared

    def _local_baseline(self, workspace: str) -> tuple[BaselineEntry, ...]:
        return self._archive.plan_local(workspace, self._policy).baseline

    def _recover_scope(self) -> bool:
        """Adopt an active prior Job or reap/preserve a recorded scope.

        Returns ``True`` when the session adopted a recorded identity and an
        active Job for the same scope, so the caller skips seeding.
        """
        entry = self._ledger.load(self._identity.scope)
        if entry is None or entry.session == self._identity.session:
            return False
        validate_recorded_settings(
            entry, self._settings, self._open_request.workspace)
        adopted_identity = ResourceIdentity.from_ledger(
            entry, entry.namespace)
        active = next(
            (state for state in self._gateway.list_jobs(
                entry.namespace, adopted_identity.selector(role="step"))
             if not state.terminal), None)
        if active is not None:
            if entry.export_completed or entry.abandoned:
                raise BackendExecutionError(
                    f"scope {self._identity.scope!r} records both an active "
                    f"Job {active.name!r} and a completed export or "
                    "abandonment; refusing to guess")
            self._adopt(entry, adopted_identity)
            self._logs.emit(
                f"adopted active job: {active.name}",
                payload={"job": active.name})
            return True
        if not (entry.export_completed or entry.abandoned):
            raise BackendExecutionError(
                f"scope {self._identity.scope!r} records a preserved "
                f"workspace (PVC {entry.pvc_name!r}) with no active Job and no "
                "successful export; export or abandon it before starting new "
                "work on this scope")
        report = self._reaper.reap()
        if report.preserved:
            preserved = ", ".join(report.preserved)
            raise BackendExecutionError(
                f"scope {self._identity.scope!r} still preserves workspace "
                f"resources ({preserved}); finish the export or abandon them "
                "before starting new work on this scope")
        return False

    def _adopt(self, entry: LedgerEntry, identity: ResourceIdentity) -> None:
        self._adopt_entry = entry
        self._identity = identity
        if self._settings.namespace != entry.namespace:
            self._settings = replace(self._settings,
                                     namespace=entry.namespace)
        self._baseline = tuple(
            BaselineEntry(**item) for item in entry.baseline or ())
        self._execution_secret = entry.execution_secret
        self._wire(identity)
        self._volume.pvc_name = entry.pvc_name
        self._volume.job_started = True
        self._volume.export_completed = entry.export_completed
        self._volume.abandoned = entry.abandoned

    async def _prepare_failed(self) -> None:
        # A failed prepare preserves the PVC: the workspace contract owns it.
        if not self._bare:
            self._ledger.release_scope(self._identity.scope)

    def _plan_archive(self, workspace: str) -> ArchivePlan:
        if self._settings.commit_archive:
            commit = self._archive.plan_commit(workspace, self._policy)
            if commit is not None:
                self._logs.emit("seed source selected: commit",
                                payload={"source": "commit"})
                return commit
        self._logs.emit("seed source selected: local",
                        payload={"source": "local"})
        return self._archive.plan_local(workspace, self._policy)

    async def provision(self, command: str, env: Mapping[str, str]) -> None:
        self._ensure_prepared()
        if not command:
            return
        self._logs.emit("provision started")
        self._provision_execution += 1
        spec = JobSpec(
            command=command, step=None, execution=self._provision_execution,
            role="provision",
            mounts=(MountDeclaration(path=".", mode="rw"),),
            env=dict(env),
            timeout_seconds=self._settings.timeouts.provision_seconds,
            egress_profile=self._profile)
        outcome = await self._jobs.run(spec)
        if outcome.cancelled:
            raise BackendCancelledError("provision was cancelled")
        if outcome.timed_out or outcome.exit_code != 0:
            raise BackendExecutionError(
                f"provision Job {outcome.job_name!r} failed "
                f"(exit {outcome.exit_code!r})")
        self._status = "provisioned"
        self._logs.emit("provision finished")

    def _container_cwd(self, request: ExecutionRequest,
                       mounts: tuple[MountDeclaration, ...]) -> str | None:
        if not request.cwd:
            return None
        workspace = self._open_request.workspace
        candidate = request.cwd
        if not candidate.startswith("/"):
            candidate = posixpath.join(workspace, candidate)
        try:
            relative = posixpath.relpath(candidate, workspace)
        except ValueError:
            raise BackendExecutionError(
                f"execution cwd {request.cwd!r} is outside the workspace")
        if any(part == ".." for part in relative.split("/")):
            raise BackendExecutionError(
                f"execution cwd {request.cwd!r} is outside the workspace")
        for mount in mounts:
            if mount.path in ("", "."):
                covers = True
            else:
                covers = (relative == mount.path
                          or relative.startswith(mount.path + "/"))
            if not covers:
                continue
            if relative == ".":
                return self._settings.workspace_mount_path
            return posixpath.join(
                self._settings.workspace_mount_path, relative)
        return None

    def _active_adopted_job(self, step: str | None):
        if self._adopt_entry is None:
            return None
        adopted_identity = ResourceIdentity.from_ledger(
            self._adopt_entry, self._adopt_entry.namespace)
        selector = adopted_identity.selector(role="step", step=step or "")
        return next(
            (state for state in self._gateway.list_jobs(
                self._settings.namespace, selector) if not state.terminal),
            None)

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        self._ensure_prepared()
        if self._closed:
            raise BackendCancelledError("session is closed")
        if self._cancelled:
            raise BackendCancelledError("execution cancelled before it started")
        profile = self._catalog.resolve_for_request(
            request, self._settings.egress_profile)
        self._profile = profile if profile.targets else None
        mounts = self._policy.mounts_for_step(request.step)
        cwd = self._container_cwd(request, mounts)
        self._execution += 1
        self._executing = True
        self._status = "executing"
        spec = JobSpec(
            command=request.command, step=request.step,
            execution=self._execution, role="step", mounts=mounts,
            env=dict(request.env), cwd=cwd, timeout_seconds=request.timeout,
            step_label=request.step or "", egress_profile=self._profile)
        try:
            if self._adopt_entry is not None:
                adopted = self._active_adopted_job(request.step)
                if adopted is None:
                    raise BackendExecutionError(
                        "the adopted scope has no active Job for the requested "
                        f"step {request.step!r}; refusing to start new work on "
                        "a preserved workspace")
                outcome = await self._jobs.attach(
                    adopted, spec, self._adopt_entry.execution_secret)
            else:
                outcome = await self._jobs.run(spec)
        finally:
            self._executing = False
        if self._cancelled:
            raise BackendCancelledError(
                f"execution for step {request.step!r} was cancelled while the "
                "Job was in flight")
        if outcome.cancelled:
            raise BackendCancelledError(
                f"execution for step {request.step!r} was cancelled")
        self._status = "prepared"
        self._logs.emit(
            f"execute finished: exit={outcome.exit_code!r} "
            f"timed_out={outcome.timed_out}", step=request.step,
            level="info" if outcome.exit_code == 0 else "error")
        return self._result(outcome)

    def _result(self, outcome: JobOutcome) -> BackendResult:
        return BackendResult(
            exit_code=outcome.exit_code, stdout=outcome.stdout,
            stderr=outcome.stderr,
            duration_seconds=outcome.duration_seconds,
            timed_out=outcome.timed_out,
            wrote_workspace=outcome.wrote_workspace,
            backend_name=self.backend_name)

    async def export(self, request: ExportRequest) -> ExportReport:
        if self._prepared is None:
            return ExportReport(
                exported=False,
                detail="no prepared remote workspace to export")
        if self._executing:
            raise BackendExecutionError(
                "export cannot run while an execution is in flight")
        self._logs.emit("export started")
        archive = self._transfer.export(self._policy)
        if not archive.complete:
            archive.close()
            raise BackendExecutionError(
                "the exported archive is incomplete; the workspace is "
                "preserved and export is not marked complete")
        plan = self._mirror.plan(
            self._open_request.workspace, self._policy,
            baseline=self._baseline)
        report = self._mirror.apply(archive, plan)
        self._volume.record_export_completed()
        self._record_ledger()
        self._status = "exported"
        self._logs.emit(
            f"export complete: exported={report.exported}",
            payload={"exported": report.exported})
        return report

    async def cancel(self, reason: str) -> None:
        self._cancelled = True
        self._logs.emit(f"cancel requested: {reason}", level="warning")
        try:
            await self._jobs.cancel_active(reason)
        except Exception as exc:
            self._logs.emit(f"cancel delete failed: {type(exc).__name__}",
                            level="error")
            if self._prepared is not None:
                self._status = "prepared"
            raise BackendCleanupError(
                "cancel could not delete the active Job; the workspace is "
                f"preserved: {type(exc).__name__}: {exc}") from exc
        if self._prepared is not None:
            self._status = "prepared"

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._logs.emit("cleanup started")
        try:
            if self._executing:
                try:
                    await self._jobs.cancel_active("close")
                except Exception as exc:
                    self._logs.emit(
                        f"close cancel failed: {type(exc).__name__}",
                        level="error")
                deadline = time.monotonic() + \
                    self._settings.timeouts.cleanup_seconds
                while self._executing and time.monotonic() < deadline:
                    await asyncio.sleep(0.05)
            if self._prepared is None:
                self._logs.emit("cleanup complete")
                return
            plan = self._cleanup.plan(
                job_started=self._volume.job_started,
                export_completed=self._volume.export_completed,
                abandoned=self._volume.abandoned)
            if (self._settings.workspace_retention == "preserve"
                    and self._volume.job_started and not plan.preserve):
                plan = CleanupPlan(preserve=plan.delete,
                                   reasons=plan.reasons)
            if plan.preserve:
                self._logs.emit(
                    "preserved: " + ", ".join(plan.preserve),
                    level="warning",
                    payload={"preserved": list(plan.preserve)})
                self._record_ledger()
            else:
                self._cleanup.execute(plan)
                if not self._bare:
                    self._ledger.clear(self._identity.scope)
                self._logs.emit("cleanup complete")
        finally:
            if not self._bare:
                self._ledger.release_scope(self._identity.scope)
            self._status = "closed"
            self._logs.finish()
