"""One Kubernetes Job per prepared execute call.

The runner returns execution facts only. It never retries, never decides a
verdict, and never owns traversal. A nonzero exit or a Job deadline is a
result, not an exception; cancellation raises ``BackendCancelledError`` and
API or log failures raise ``BackendExecutionError``.

The pod log pump starts before the terminal wait, so startup output is not
lost, and it drains before the result is returned.
"""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Mapping

from fabriek.plugin import (
    BackendCancelledError,
    BackendExecutionError,
    BackendTimeoutError,
)

from ..cluster.gateway import ClusterGateway
from ..concurrency.maintenance import Fence
from ..errors import LeaseLostError
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from ..workspace.policy import MountDeclaration
from ..workspace.volume import RunVolume
from .logs import LogStreamer


@dataclass(frozen=True)
class JobSpec:
    role: str
    command: str
    step: str | None = None
    execution: int = 0
    cwd: str = ""
    env: Mapping[str, str] = field(default_factory=dict)
    mounts: tuple[MountDeclaration, ...] = ()
    timeout_seconds: float | None = None
    egress_profile: object | None = None
    inject_proxy: bool = False
    labels: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class JobHandle:
    name: str
    namespace: str
    pod_name: str | None
    step: str | None
    execution: int = 0
    role: str = "step"


def _pod_started(state) -> bool:
    """A pod whose log stream is safe to open: Running or already terminal."""
    if any(status.running for status in state.container_statuses):
        return True
    return state.phase in ("Running", "Succeeded", "Failed")


@dataclass(frozen=True)
class JobOutcome:
    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    timed_out: bool = False
    wrote_workspace: bool = False
    job_name: str = ""
    pod_name: str | None = None


class StepJobRunner:
    def __init__(self, gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity,
                 volume: RunVolume,
                 logs: LogStreamer,
                 renderer: ManifestRenderer | None = None,
                 on_started: Callable[[JobHandle], None] | None = None,
                 on_finished: Callable[[], None] | None = None,
                 fence: Fence | None = None,
                 log_gateway: ClusterGateway | None = None) -> None:
        self._gateway = gateway
        self._log_gateway = log_gateway or gateway
        self._settings = settings
        self._identity = identity
        self._volume = volume
        self._logs = logs
        self._renderer = renderer or ManifestRenderer()
        self._on_started = on_started
        self._on_finished = on_finished
        self._fence = fence
        self._execution = 0
        self._active: JobHandle | None = None
        self._active_secret: str | None = None
        self._cancel = asyncio.Event()
        self._cancelled = False
        self._adopted: dict | None = None

    @property
    def active_job(self) -> JobHandle | None:
        return self._active

    def next_execution(self) -> int:
        if self._execution == 0:
            self._execution = self._execution_high_water()
        self._execution += 1
        return self._execution

    def _execution_high_water(self) -> int:
        """Continue past every execution already recorded for this claim."""
        high = 0
        namespace = self._identity.namespace
        selector = self._identity.selector()
        for state in (*self._gateway.list_jobs(namespace, selector),
                      *self._gateway.list_secrets(namespace, selector)):
            raw = (state.labels or {}).get("fabriek.io/execution")
            try:
                high = max(high, int(raw))
            except (TypeError, ValueError):
                continue
        return high

    def _check_fence(self) -> None:
        if self._fence is not None:
            self._fence()

    def adopt(self, active: Mapping[str, object] | None) -> None:
        """Attach to an active Job recorded in the recovery ledger."""
        self._adopted = dict(active) if active else None

    async def run(self, spec: JobSpec) -> JobOutcome:
        self._cancel = asyncio.Event()
        adopted = self._matching_adoption(spec)
        if adopted is not None:
            execution = int(adopted.get("execution") or 0)
            name = str(adopted["name"])
            step = adopted.get("step")
            handle = JobHandle(
                name=name, namespace=self._identity.namespace,
                pod_name=adopted.get("pod") or None, step=step,
                execution=execution,
                role=str(adopted.get("role") or spec.role))
            self._execution = max(self._execution, execution)
            self._adopted = None
        else:
            execution = spec.execution or self.next_execution()
            self._execution = max(self._execution, execution)
            name = self._identity.name(spec.role, step=spec.step or "",
                                       execution=execution)
            handle = JobHandle(name=name, namespace=self._identity.namespace,
                               pod_name=None, step=spec.step,
                               execution=execution, role=spec.role)
        spec = JobSpec(
            role=spec.role, command=spec.command, step=spec.step,
            execution=execution, cwd=spec.cwd, env=spec.env,
            mounts=spec.mounts, timeout_seconds=spec.timeout_seconds,
            egress_profile=spec.egress_profile,
            inject_proxy=spec.inject_proxy, labels=spec.labels)
        if spec.env:
            self._logs.redact(spec.env.values())
        started = time.monotonic()
        if adopted is None:
            self._check_fence()
        # Record the Job intent and invalidate any prior export completion
        # before the create is submitted. If the API accepts the create but
        # the response is lost, close/recovery must treat the workspace as
        # possibly changed instead of deleting the Job and PVC.
        self._volume.mark_workspace_changed()
        self._active = handle
        if self._on_started is not None:
            self._on_started(handle)
        if adopted is None:
            await self._create(spec, name, execution)
        self._logs.emit(f"job_created {name}", step=spec.step,
                        payload={"job": name, "role": spec.role})
        self._check_fence()
        bound = spec.timeout_seconds or self._settings.timeouts.job_seconds
        deadline = started + float(bound)
        pod = await self._wait_for_pod(spec, deadline)
        handle = JobHandle(name=name, namespace=self._identity.namespace,
                           pod_name=pod, step=spec.step,
                           execution=execution, role=spec.role)
        self._active = handle
        pump = self._start_pump(pod, spec.step)
        try:
            while True:
                if self._cancel.is_set():
                    self._delete_active()
                    self._emit_terminal(name, spec.step, "cancelled")
                    raise BackendCancelledError(
                        f"Job {name!r} was cancelled")
                job = self._gateway.get_job(name, self._identity.namespace)
                if job is not None and (job.succeeded or job.failed):
                    break
                if time.monotonic() >= deadline:
                    self._delete_active()
                    self._emit_terminal(name, spec.step, "timed_out")
                    output = await self._finish_pump(pump)
                    return JobOutcome(
                        exit_code=None, stdout=output, stderr="",
                        duration_seconds=time.monotonic() - started,
                        timed_out=True,
                        wrote_workspace=self._wrote_workspace(spec),
                        job_name=name, pod_name=pod)
                await asyncio.sleep(0.02)
            if self._cancel.is_set():
                self._delete_active()
                self._emit_terminal(name, spec.step, "cancelled")
                raise BackendCancelledError(
                    f"Job {name!r} was cancelled before its result was read")
        finally:
            pass
        output = await self._finish_pump(pump)
        exit_code = 0 if job is not None and job.succeeded else 1
        if exit_code != 0:
            exit_code = self._pod_exit_code(pod) or 1
        self._emit_terminal(name, spec.step,
                            "succeeded" if exit_code == 0 else "failed")
        outcome = JobOutcome(
            exit_code=exit_code, stdout=output, stderr="",
            duration_seconds=time.monotonic() - started, timed_out=False,
            wrote_workspace=self._wrote_workspace(spec), job_name=name,
            pod_name=pod)
        self._check_fence()
        if self._on_finished is not None:
            self._on_finished()
        return outcome

    def _matching_adoption(self, spec: JobSpec) -> dict | None:
        active = self._adopted
        if not active:
            return None
        if active.get("role") and active["role"] != spec.role:
            raise BackendExecutionError(
                f"the adopted active Job {active.get('name')!r} is for role "
                f"{active['role']!r}, not {spec.role!r}")
        if spec.step is not None and active.get("step") not in (
                None, spec.step):
            raise BackendExecutionError(
                f"the adopted active Job {active.get('name')!r} is for step "
                f"{active.get('step')!r}, not {spec.step!r}")
        return active

    async def _create(self, spec: JobSpec, name: str,
                      execution: int) -> None:
        if spec.env:
            secret_name = self._identity.name("secret", execution=execution)
            manifest = self._renderer.step_secret(
                self._identity, self._settings, execution, spec.env)
            try:
                self._gateway.create_secret(manifest)
            except Exception as exc:
                raise BackendExecutionError(
                    f"could not create the execution secret: {exc}") from exc
            self._active_secret = secret_name
        manifest = self._renderer.job(self._identity, self._settings, spec)
        try:
            self._gateway.create_job(manifest)
        except Exception as exc:
            raise BackendExecutionError(
                f"could not create Job {name!r}: {exc}") from exc

    async def _wait_for_pod(self, spec: JobSpec,
                            deadline: float) -> str | None:
        while True:
            if self._cancelled:
                raise BackendCancelledError(
                    "the execution was cancelled before its pod started")
            pod = self._find_pod(spec)
            if pod is not None:
                return pod
            if time.monotonic() >= deadline:
                return None
            job = self._gateway.get_job(self._active.name,
                                        self._identity.namespace) \
                if self._active else None
            if job is not None and (job.succeeded or job.failed):
                return pod
            await asyncio.sleep(0.02)

    def _start_pump(self, pod: str | None,
                    step: str | None) -> threading.Thread | None:
        if not pod:
            return None
        lines: list[str] = []
        error: list[BaseException] = []

        def pump() -> None:
            try:
                for line in self._log_gateway.read_pod_log(
                        pod, self._identity.namespace, follow=True):
                    lines.append(line)
                    self._logs.emit(line, step=step)
            except BaseException as exc:  # surfaced by the result path
                error.append(exc)

        thread = threading.Thread(target=pump, daemon=True)
        thread.lines = lines  # type: ignore[attr-defined]
        thread.error = error  # type: ignore[attr-defined]
        thread.start()
        return thread

    async def _finish_pump(self, pump: threading.Thread | None) -> str:
        if pump is None:
            return ""
        await asyncio.to_thread(
            pump.join,
            min(float(self._settings.timeouts.log_idle_seconds), 30.0))
        error = getattr(pump, "error", [])
        if error:
            raise BackendExecutionError(
                f"pod log stream failed: {error[0]}") from error[0]
        if pump.is_alive():
            raise BackendExecutionError(
                "pod log stream did not close before the result was read")
        return "\n".join(getattr(pump, "lines", []))

    def _find_pod(self, spec: JobSpec) -> str | None:
        selector = self._identity.selector(role=spec.role)
        if spec.execution:
            selector += f",fabriek.io/execution={spec.execution}"
        pods = self._gateway.list_pods(
            self._identity.namespace, selector)
        started = [pod for pod in pods if _pod_started(pod)]
        return started[-1].name if started else None

    def _pod_exit_code(self, pod: str | None) -> int | None:
        if not pod:
            return None
        try:
            state = self._gateway.get_pod(pod, self._identity.namespace)
        except Exception:
            return None
        if state is None:
            return None
        for status in state.container_statuses:
            if status.exit_code is not None:
                return status.exit_code
        return None

    def _emit_terminal(self, name: str, step: str | None, state: str) -> None:
        self._logs.emit(f"job_terminal {name} {state}", step=step,
                        payload={"job": name, "state": state})

    @staticmethod
    def _wrote_workspace(spec: JobSpec) -> bool:
        return any(mode.mode == "rw" for mode in spec.mounts)

    def _delete_active(self) -> None:
        if self._active is None:
            return
        self._check_fence()
        try:
            self._gateway.delete_job(self._active.name,
                                     self._identity.namespace)
        except Exception:
            # A failed delete preserves the handle so the reaper can still see
            # the Job; only a successful delete clears it and fires once.
            return
        self._active = None
        if self._on_finished is not None:
            self._on_finished()

    async def cancel_active(self, reason: str) -> None:
        self._cancelled = True
        self._cancel.set()
        self._delete_active()
        self._logs.emit(f"cancel_requested {reason}", level="warning")

    def cleanup(self) -> None:
        try:
            self._check_fence()
            selector = self._identity.selector()
            for job in self._gateway.list_jobs(self._identity.namespace,
                                               selector):
                self._check_fence()
                self._gateway.delete_job(job.name, self._identity.namespace)
            if self._active_secret:
                self._check_fence()
                self._gateway.delete_secret(self._active_secret,
                                            self._identity.namespace)
        except LeaseLostError:
            raise
        except Exception:
            pass
