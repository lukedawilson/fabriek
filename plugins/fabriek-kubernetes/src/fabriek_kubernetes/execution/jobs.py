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

from fabriek.plugin import BackendCleanupError, BackendExecutionError

from ..cluster.gateway import ClusterGateway, JobState
from ..errors import BackendStreamError
from ..identity import ResourceIdentity
from ..manifests import JobSpec, ManifestRenderer
from ..settings import KubernetesSettings
from ..workspace.volume import RunVolume
from .logs import LogStreamer

#: How often the bounded wait polls the Job state.
_POLL_SECONDS = 0.05

JobStartedCallback = Callable[[str | None], None]


@dataclass(frozen=True)
class JobHandle:
    name: str
    namespace: str
    pod_name: str | None
    step: str | None
    secret_name: str | None = None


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
                 on_job_started: JobStartedCallback | None = None) -> None:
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

    def _job_name(self, spec: JobSpec) -> str:
        return self._identity.name(spec.role, step=spec.step_label,
                                   execution=spec.execution)

    def _select_pod(self, name: str) -> str | None:
        selector = f"job-name={name}"
        for pod in self._gateway.list_pods(self._settings.namespace, selector):
            if pod.phase == "Running" and pod.ready:
                return pod.name
        return None

    def _terminal_pod(self, name: str) -> str | None:
        selector = f"job-name={name}"
        for pod in self._gateway.list_pods(self._settings.namespace, selector):
            if pod.phase in ("Succeeded", "Failed"):
                return pod.name
        return None

    async def _resolve_pod(self, name: str, deadline: float) -> str | None:
        """Select only a pod owned by the created Job; never by role."""
        start = time.monotonic()
        bound = min(self._settings.timeouts.pod_start_seconds, deadline)
        while True:
            if self._cancelled:
                return None
            pod_name = self._select_pod(name)
            if pod_name is not None:
                return pod_name
            state = self._gateway.get_job(name, self._settings.namespace)
            if state is not None and state.terminal:
                finished = self._terminal_pod(name)
                if finished is not None:
                    return finished
                raise BackendExecutionError(
                    f"Job {name!r} is terminal but produced no pod; "
                    "logs are unavailable")
            if time.monotonic() - start >= bound:
                raise BackendExecutionError(
                    f"Job {name!r} produced no ready pod within "
                    f"{bound:.0f}s")
            await asyncio.sleep(_POLL_SECONDS)

    async def _pump(self, pod_name: str, name: str, spec: JobSpec,
                    timeout: float, collected: list[str]) -> str:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def post(item) -> None:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, item)
            except RuntimeError:
                pass

        def worker() -> None:
            try:
                for line in self._gateway.read_pod_log(
                        pod_name, self._settings.namespace,
                        container=spec.role, follow=True):
                    post(("line", line))
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                post(("error", exc))
            else:
                post(("eof", None))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        buffer = ""
        while True:
            try:
                kind, value = await asyncio.wait_for(queue.get(), timeout=timeout)
            except asyncio.TimeoutError as exc:
                error = BackendStreamError(
                    f"log stream for pod {pod_name!r} was idle beyond "
                    f"{timeout:.0f}s")
                self._logs.fail(error)
                raise error from exc
            if kind == "eof":
                if buffer:
                    self._emit_log_line(buffer, spec, collected)
                break
            if kind == "error":
                error = BackendStreamError(
                    f"log stream for pod {pod_name!r} failed: "
                    f"{type(value).__name__}: {value}")
                self._logs.fail(error)
                raise error from value
            buffer += value
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                self._emit_log_line(line.rstrip("\r"), spec, collected)
        await self._await_terminal_after_eof(name)
        return "\n".join(collected)

    def _emit_log_line(self, line: str, spec: JobSpec,
                       collected: list[str]) -> None:
        scrubbed = self._logs.scrub(line)
        collected.append(scrubbed)
        self._logs.emit(scrubbed, step=spec.step, level="info")

    async def _await_terminal_after_eof(self, name: str) -> None:
        grace = self._settings.timeouts.log_eof_grace_seconds
        start = time.monotonic()
        while True:
            state = self._gateway.get_job(name, self._settings.namespace)
            if state is not None and state.terminal:
                return
            if time.monotonic() - start >= grace:
                error = BackendStreamError(
                    f"log stream for Job {name!r} ended before the Job "
                    f"reached a terminal state within {grace:.0f}s")
                self._logs.fail(error)
                raise error
            await asyncio.sleep(_POLL_SECONDS)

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

    async def _stop_job(self, name: str) -> None:
        try:
            await asyncio.to_thread(
                self._gateway.delete_job, name, self._settings.namespace,
                timeout=self._settings.timeouts.api_seconds)
        except Exception as exc:  # noqa: BLE001 - cleanup failure is fatal
            raise BackendCleanupError(
                f"could not stop Job {name!r} after a timeout or stream "
                f"failure: {type(exc).__name__}: {exc}") from exc

    async def _wait_with_pump(self, name: str, pump_task, spec: JobSpec
                              ) -> JobState | None:
        wait_task = asyncio.create_task(self._wait(name, spec))
        if pump_task is None:
            return await wait_task
        done, _pending = await asyncio.wait(
            {pump_task, wait_task}, return_when=asyncio.FIRST_COMPLETED)
        if pump_task in done:
            error = pump_task.exception()
            if error is not None:
                wait_task.cancel()
                try:
                    await wait_task
                except (asyncio.CancelledError, Exception):
                    pass
                await self._stop_job(name)
                raise error
        return await wait_task

    async def _collect_or_cancel(self, name: str, pump_task, spec: JobSpec,
                                 state: JobState | None,
                                 collected: list[str]) -> str:
        if pump_task is None:
            return ""
        if state is None:
            if pump_task.done():
                error = pump_task.exception()
                if error is not None:
                    raise error
            else:
                pump_task.cancel()
                try:
                    await pump_task
                except (asyncio.CancelledError, Exception):
                    pass
            return "\n".join(collected)
        return await pump_task

    def _finish(self, name: str, spec: JobSpec, pod_name: str | None,
                state: JobState | None, output: str,
                duration: float) -> JobOutcome:
        output = self._logs.scrub(output)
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

    def _record_started(self, secret_name: str | None) -> None:
        self._volume.mark_workspace_changed()
        if self.on_job_started is not None:
            self.on_job_started(secret_name)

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
            step_label=spec.step_label, egress_profile=spec.egress_profile)
        manifest = self._renderer.job(
            self._identity, self._settings, job_spec, self._identity.name("pvc"))
        self._active = JobHandle(
            name=name, namespace=self._settings.namespace, pod_name=None,
            step=spec.step, secret_name=env_secret)
        try:
            self._record_started(env_secret)
        except Exception:
            self._active = None
            raise
        try:
            self._gateway.create_job(manifest)
        except Exception:
            self._active = None
            raise
        deadline = self._deadline(spec)
        self._logs.emit(f"job created: {name}", step=spec.step,
                        payload={"job": name, "role": spec.role})
        pod_name = await self._resolve_pod(name, deadline)
        self._active = JobHandle(
            name=name, namespace=self._settings.namespace, pod_name=pod_name,
            step=spec.step, secret_name=env_secret)
        start = time.monotonic()
        collected: list[str] = []
        pump_task = None
        if pod_name is not None:
            pump_task = asyncio.create_task(
                self._pump(pod_name, name, spec,
                           self._settings.timeouts.log_idle_seconds, collected))
        state = await self._wait_with_pump(name, pump_task, spec)
        if state is None and not self._cancelled:
            await self._stop_job(name)
        output = await self._collect_or_cancel(
            name, pump_task, spec, state, collected)
        return self._finish(name, spec, pod_name, state, output,
                            time.monotonic() - start)

    async def attach(self, state: JobState, spec: JobSpec,
                     secret_name: str | None = None) -> JobOutcome:
        """Attach to an adopted active Job instead of creating a second one."""
        self._cancelled = False
        start = time.monotonic()
        deadline = self._deadline(spec)
        self._active = JobHandle(
            name=state.name, namespace=self._settings.namespace,
            pod_name=None, step=spec.step, secret_name=secret_name)
        if secret_name is not None:
            env = self._gateway.get_secret(
                secret_name, self._settings.namespace)
            if env is None:
                raise BackendExecutionError(
                    f"recorded execution Secret {secret_name!r} is missing; "
                    "refusing to adopt a running Job without redactions")
            self._logs.redact(env.values())
        self._record_started(secret_name)
        pod_name = state.pod_name or await self._resolve_pod(state.name, deadline)
        self._active = JobHandle(
            name=state.name, namespace=self._settings.namespace,
            pod_name=pod_name, step=spec.step, secret_name=secret_name)
        self._logs.emit(f"job adopted: {state.name}", step=spec.step,
                        payload={"job": state.name, "role": spec.role})
        collected: list[str] = []
        pump_task = None
        if pod_name is not None:
            pump_task = asyncio.create_task(
                self._pump(pod_name, state.name, spec,
                           self._settings.timeouts.log_idle_seconds, collected))
        terminal = await self._wait_with_pump(state.name, pump_task, spec)
        if terminal is None and not self._cancelled:
            await self._stop_job(state.name)
        output = await self._collect_or_cancel(
            state.name, pump_task, spec, terminal, collected)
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
