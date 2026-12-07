"""One Kubernetes Job per prepared execution.

The runner never retries. A nonzero exit, a pod failure, or a deadline becomes
an explicit fact; only the shared engine decides attempts, verdicts, and
routing. Cancellation deletes the active Job and raises ``BackendCancelledError``.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from fabriek.plugin import BackendExecutionError

from ..cluster.gateway import ClusterGateway, JobState
from ..identity import ResourceIdentity
from ..manifests import JobSpec, ManifestRenderer
from ..settings import KubernetesSettings
from ..workspace.volume import RunVolume
from .logs import LogStreamer

#: How often the bounded wait polls the Job state.
_POLL_SECONDS = 0.05
#: Upper bound on waiting for a freshly created Job pod to appear.
_POD_READY_SECONDS = 30.0


@dataclass(frozen=True)
class JobHandle:
    name: str
    namespace: str
    pod_name: str | None
    step: str | None


@dataclass(frozen=True)
class JobOutcome:
    exit_code: int | None
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool
    wrote_workspace: bool
    job_name: str
    pod_name: str | None
    cancelled: bool = False


class StepJobRunner:
    def __init__(self, gateway: ClusterGateway, settings: KubernetesSettings,
                 identity: ResourceIdentity, volume: RunVolume,
                 logs: LogStreamer,
                 renderer: ManifestRenderer | None = None,
                 on_job_started: Callable[[], None] | None = None) -> None:
        self._gateway = gateway
        self._settings = settings
        self._identity = identity
        self._volume = volume
        self._logs = logs
        self._renderer = renderer or ManifestRenderer()
        self.on_job_started = on_job_started
        self._active: JobHandle | None = None
        self._cancelled = False
        self._execution = 0

    def active_job(self) -> JobHandle | None:
        return self._active

    def find_active(self, step: str | None) -> JobState | None:
        """Return a non-terminal adopted Job for ``step``, if any."""
        selector = self._identity.selector(role="step", step=step or "")
        for state in self._gateway.list_jobs(self._settings.namespace, selector):
            if not state.terminal:
                return state
        return None

    def any_active_step(self) -> JobState | None:
        for state in self._gateway.list_jobs(
                self._settings.namespace,
                self._identity.selector(role="step")):
            if not state.terminal:
                return state
        return None

    def _job_name(self, spec: JobSpec) -> str:
        return self._identity.name(spec.role, step=spec.step_label,
                                   execution=spec.execution)

    async def _resolve_pod(self, name: str, spec: JobSpec,
                           deadline: float) -> str | None:
        start = time.monotonic()
        bound = min(_POD_READY_SECONDS, deadline)
        while True:
            state = self._gateway.get_job(name, self._settings.namespace)
            if state is not None and state.pod_name:
                return state.pod_name
            pods = self._gateway.list_pods(
                self._settings.namespace,
                self._identity.selector(role=spec.role))
            if pods:
                return pods[0].name
            if state is not None and state.terminal:
                return None
            if time.monotonic() - start >= bound:
                return None
            await asyncio.sleep(_POLL_SECONDS)

    async def _pump(self, pod_name: str, spec: JobSpec,
                    timeout: float) -> str:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        collected: list[str] = []

        def worker() -> None:
            try:
                for line in self._gateway.read_pod_log(
                        pod_name, self._settings.namespace,
                        container=spec.role, follow=True):
                    loop.call_soon_threadsafe(queue.put_nowait, ("line", line))
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
            else:
                loop.call_soon_threadsafe(queue.put_nowait, ("eof", None))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        while True:
            try:
                kind, value = await asyncio.wait_for(queue.get(), timeout=timeout)
            except asyncio.TimeoutError as exc:
                error = BackendExecutionError(
                    f"log stream for pod {pod_name!r} was idle beyond "
                    f"{timeout:.0f}s")
                self._logs.fail(error)
                raise error from exc
            if kind == "eof":
                break
            if kind == "error":
                error = BackendExecutionError(
                    f"log stream for pod {pod_name!r} failed: "
                    f"{type(value).__name__}")
                self._logs.fail(error)
                raise error from value
            collected.append(value)
            self._logs.emit(value, step=spec.step, level="info")
        return "\n".join(collected)

    def _deadline(self, spec: JobSpec) -> float:
        if spec.timeout_seconds is not None:
            return float(max(1, int(spec.timeout_seconds)))
        return float(self._settings.timeouts.job_seconds)

    async def _wait(self, name: str, spec: JobSpec) -> JobState | None:
        deadline = self._deadline(spec)
        start = time.monotonic()
        while True:
            if self._cancelled:
                return None
            state = self._gateway.get_job(name, self._settings.namespace)
            if state is not None and state.terminal:
                return state
            if time.monotonic() - start >= deadline:
                return None
            await asyncio.sleep(_POLL_SECONDS)

    async def _collect(self, pump_task, spec: JobSpec) -> str:
        if pump_task is None:
            return ""
        try:
            return await asyncio.wait_for(
                pump_task, timeout=self._settings.timeouts.log_idle_seconds)
        except asyncio.TimeoutError:
            pump_task.cancel()
            return ""

    def _finish(self, name: str, spec: JobSpec, pod_name: str | None,
                state: JobState | None, output: str,
                duration: float) -> JobOutcome:
        wrote = any(mount.mode == "rw" for mount in spec.mounts)
        if self._cancelled:
            self._logs.emit(f"job cancelled: {name}", level="warning",
                            step=spec.step)
            return JobOutcome(exit_code=None, stdout=output, stderr="",
                              duration_seconds=duration, timed_out=False,
                              wrote_workspace=wrote, job_name=name,
                              pod_name=pod_name, cancelled=True)
        if state is None:
            self._logs.emit(f"job timed out: {name}", level="error",
                            step=spec.step)
            return JobOutcome(exit_code=None, stdout=output, stderr="",
                              duration_seconds=duration, timed_out=True,
                              wrote_workspace=wrote, job_name=name,
                              pod_name=pod_name)
        exit_code = self._exit_code(state, pod_name)
        timed_out = any(reason == "DeadlineExceeded"
                        for _kind, reason in state.conditions)
        self._logs.emit(
            f"job terminal: {name} exit={exit_code!r}", step=spec.step,
            level="info" if exit_code == 0 else "error")
        return JobOutcome(exit_code=exit_code, stdout=output, stderr="",
                          duration_seconds=duration, timed_out=timed_out,
                          wrote_workspace=wrote, job_name=name,
                          pod_name=pod_name)

    async def run(self, spec: JobSpec) -> JobOutcome:
        self._cancelled = False
        name = self._job_name(spec)
        env_secret = None
        if spec.env:
            env_secret = self._identity.name("secret", execution=spec.execution)
            self._gateway.create_secret(self._renderer.step_secret(
                self._identity, self._settings, spec.execution, spec.env))
            self._logs.redact(spec.env.values())
        job_spec = JobSpec(
            command=spec.command, step=spec.step, execution=spec.execution,
            role=spec.role, mounts=spec.mounts, env=spec.env, cwd=spec.cwd,
            timeout_seconds=spec.timeout_seconds, env_secret=env_secret,
            step_label=spec.step_label)
        manifest = self._renderer.job(
            self._identity, self._settings, job_spec, self._identity.name("pvc"))
        self._gateway.create_job(manifest)
        self._volume.mark_workspace_changed()
        if self.on_job_started is not None:
            self.on_job_started()
        deadline = self._deadline(spec)
        pod_name = await self._resolve_pod(name, spec, deadline)
        self._active = JobHandle(name=name, namespace=self._settings.namespace,
                                 pod_name=pod_name, step=spec.step)
        self._logs.emit(f"job created: {name}", step=spec.step,
                        payload={"job": name, "role": spec.role})
        start = time.monotonic()
        pump_task = None
        if pod_name is not None:
            pump_task = asyncio.create_task(
                self._pump(pod_name, spec,
                           self._settings.timeouts.log_idle_seconds))
        state = await self._wait(name, spec)
        output = await self._collect(pump_task, spec)
        return self._finish(name, spec, pod_name, state, output,
                            time.monotonic() - start)

    async def attach(self, state: JobState, spec: JobSpec) -> JobOutcome:
        """Attach to an adopted active Job instead of creating a second one."""
        self._cancelled = False
        start = time.monotonic()
        deadline = self._deadline(spec)
        pod_name = state.pod_name or await self._resolve_pod(
            state.name, spec, deadline)
        self._active = JobHandle(name=state.name,
                                 namespace=self._settings.namespace,
                                 pod_name=pod_name, step=spec.step)
        self._volume.mark_workspace_changed()
        if self.on_job_started is not None:
            self.on_job_started()
        self._logs.emit(f"job adopted: {state.name}", step=spec.step,
                        payload={"job": state.name, "role": spec.role})
        pump_task = None
        if pod_name is not None:
            pump_task = asyncio.create_task(
                self._pump(pod_name, spec,
                           self._settings.timeouts.log_idle_seconds))
        terminal = await self._wait(state.name, spec)
        output = await self._collect(pump_task, spec)
        return self._finish(state.name, spec, pod_name, terminal, output,
                            time.monotonic() - start)

    def _exit_code(self, state: JobState, pod_name: str | None) -> int | None:
        if pod_name is not None:
            pod = self._gateway.get_pod(pod_name, self._settings.namespace)
            if pod is not None:
                for status in pod.container_statuses:
                    if status.exit_code is not None:
                        return status.exit_code
        if state.succeeded:
            return 0
        if state.failed:
            return 1
        return None

    async def cancel_active(self, reason: str) -> None:
        self._cancelled = True
        handle = self._active
        if handle is None:
            return
        await asyncio.to_thread(
            self._gateway.delete_job, handle.name, handle.namespace,
            propagation="Foreground")

    def cleanup(self) -> None:
        self._active = None
