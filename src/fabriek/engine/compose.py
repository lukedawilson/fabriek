"""Engine composition root: build the backend registry and select a backend.

This is the only engine module that names a concrete adapter. Unit 7 selects
code-only (no CLI flag, no environment selector); tests and prototypes pass
explicit extra providers through the same real factory path.

``LiveBackendSession`` is the engine-facing synchronous facade over one
run-scoped async session. The run entry point opens the session once, drives
``prepare`` and ``export``/``close`` around the graph, and passes the facade to
the stage layer so every step shares the single session. The async bridge is
per call inside that one session (the LangGraph traversal is synchronous); this
is the practical boundary bridge for the current sync graph.
"""

from __future__ import annotations

import asyncio
import shlex
import threading
from collections.abc import Iterable, Mapping

from fabriek.core.backend import (
    BackendCancelledError,
    BackendCapabilityError,
    BackendCleanupError,
    BackendError,
    BackendExecutionError,
    BackendOpenRequest,
    BackendProvider,
    BackendRegistry,
    BackendResult,
    BackendSelection,
    ExecutionRequest,
    ExportRequest,
    ExportReport,
    PluginDescriptor,
)
from fabriek.core.execution import SandboxError
from fabriek.core.orchestration import StepExecutor
from fabriek.plugin import LogEvent


def build_backend_registry(
        extra_providers: Iterable[BackendProvider] | None = None, *,
        container: BackendProvider | None = None,
        descriptors: Iterable[PluginDescriptor] | None = None) -> BackendRegistry:
    """Build the production registry with the container backend registered.

    ``extra_providers`` is the code-only test/prototype seam; it is not exposed
    on the CLI and is not a public plugin API.

    The Docker adapter import is deliberately local: ``engine.agents`` and
    ``engine.stages`` import the neutral helpers below from this module, and a
    module-level adapter import would make either of them load
    ``fabriek.backends.docker`` (and the container dependency stack).
    """
    registry = BackendRegistry()
    if container is None:
        from fabriek.backends.docker import DockerBackendProvider

        container = DockerBackendProvider()
    registry.register(container)
    by_name = {descriptor.name: descriptor for descriptor in descriptors or ()}
    for provider in extra_providers or ():
        registry.register(provider,
                          descriptor=by_name.get(getattr(provider, "name", "")))
    return registry


def resolve_backend_selection(*, cli: str | None = None,
                              pipeline: str | None = None) -> BackendSelection:
    """Pick the one backend selection for a run or a fanout invocation.

    The CLI value wins, then the pipeline default, then the built-in default.
    The caller resolves the name through ``select_backend`` so an unknown name
    fails loudly before any run is created.
    """
    return BackendSelection.resolve(cli=cli, pipeline=pipeline)


def select_backend(registry: BackendRegistry, name: str) -> BackendProvider:
    """Resolve a named backend provider through the registry.

    Distinct from ``isolation.select_backend``, which picks the platform
    sandbox class; this one selects the registered backend adapter by name and
    fails loudly on an unknown name.
    """
    return registry.get(name)


def _egress_text(policy: object) -> str | None:
    """Render a prepared egress policy as public request text."""
    if policy is None:
        return None
    if getattr(policy, "policy_class", None) == "browser":
        return "browser"
    targets = tuple(getattr(policy, "targets", ()) or ())
    if not targets:
        return "deny"
    return ",".join(target.to_spec() for target in targets)


def _prepared_to_core_request(prepared: object) -> ExecutionRequest:
    """Translate an engine-prepared request into public execution facts.

    The peer adapter accepts the core request directly; the richer engine
    preparation rides along as an opaque payload. The public policy fields
    are populated from the prepared request so a plugin never sees an empty
    mount, egress, companion, or allowlist declaration.
    """
    command = getattr(prepared, "command", None)
    if not command:
        argv = list(getattr(prepared, "argv", ()) or ())
        if len(argv) >= 3 and str(argv[0]).endswith("sh") and argv[1] == "-c":
            command = str(argv[2])
        elif argv:
            command = shlex.join([str(part) for part in argv])
        else:
            command = ""
    mount_set = getattr(prepared, "mount_set", None)
    mounts = tuple(mount_set.paths()) if mount_set is not None else ()
    companions = getattr(prepared, "companions", None)
    companion_names = tuple(
        companion.name for companion in getattr(companions, "companions", ()))
    return ExecutionRequest(
        command=command,
        cwd=str(getattr(prepared, "cwd", "")) or None,
        env=dict(getattr(prepared, "env", {}) or {}),
        mounts=mounts,
        timeout=getattr(prepared, "timeout", None),
        egress=_egress_text(getattr(prepared, "egress_policy", None)),
        companions=companion_names,
        pipeline=getattr(prepared, "pipeline", None),
        step=getattr(prepared, "step", None),
        allowlist=tuple(getattr(prepared, "allowlist", ()) or ()),
        network=bool(getattr(prepared, "network", False)),
        payload=prepared,
    )


class _OperationFailure:
    """Carry a BaseException back from the session loop thread.

    ``KeyboardInterrupt`` and ``SystemExit`` raised inside a loop thread stop
    that loop before the concurrent future can resolve, which would hang the
    caller. The wrapper below captures them and relays the original object.
    """

    __slots__ = ("error",)

    def __init__(self, error: BaseException) -> None:
        self.error = error


async def _capture_operation(operation):
    try:
        return await operation
    except BaseException as error:  # noqa: BLE001 - relayed on the caller
        return _OperationFailure(error)


class LiveBackendSession:
    """Engine-facing synchronous facade over one run-scoped async session.

    Opened once per run by the composition root. It exposes the sandbox-shaped
    surface the stage layer already uses (``export_root``, ``infra_error``,
    ``run``, ``provision``, ``cancel``, ``close``) while delegating every
    operation to the single underlying core session through the shared
    ``StepExecutor``.

    ``capabilities`` is the selected provider's declared
    :class:`~fabriek.plugin.BackendCapabilities`; optional operations are
    gated on it. Plugin exceptions are wrapped in the public error taxonomy so
    the run fails with a typed backend failure, never a raw plugin exception.
    """

    def __init__(self, session, *, capabilities=None,
                 executor: StepExecutor | None = None) -> None:
        self._session = session
        self._executor = executor or StepExecutor()
        self._prepared = None
        # The production path passes the selected provider's capabilities
        # explicitly. A direct construction (tests, prototypes) may instead
        # carry them on the session; absent both, optional operations are
        # attempted (the pre-unit-14 behaviour).
        self._capabilities = (
            capabilities if capabilities is not None
            else getattr(session, "backend_capabilities", None))
        # The backend's sandbox is a lazy property (for the container backend
        # it starts the run's containers). Reading it here would run the
        # startup factory before prepare and outside the close-protected
        # block, so construction touches nothing and ``infra_error`` stays
        # None until prepare proves the exec path exists.
        self._sandbox = None
        self._closed = False
        self._loop = None
        self._loop_thread = None
        self._log_future = None
        self._log_events: list[LogEvent] = []
        self._log_error: BaseException | None = None

    @property
    def export_root(self) -> str | None:
        return None if self._prepared is None else self._prepared.root

    @property
    def infra_error(self):
        sandbox = self._sandbox
        return getattr(sandbox, "infra_error", None) if sandbox is not None else None

    def _backend_name(self) -> str:
        return (getattr(self._session, "backend_name", None)
                or getattr(self._capabilities, "name", None)
                or "backend")

    def _supports(self, operation: str) -> bool:
        capabilities = self._capabilities
        if capabilities is None:
            return True
        return bool(getattr(capabilities, operation, False))

    def _ensure_loop(self) -> None:
        """Start the one event loop this session's lifecycle uses."""
        if self._loop is not None:
            return
        loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run() -> None:
            asyncio.set_event_loop(loop)
            ready.set()
            loop.run_forever()

        thread = threading.Thread(target=run, daemon=True)
        self._loop = loop
        self._loop_thread = thread
        thread.start()
        ready.wait()

    async def _drain_logs(self) -> None:
        try:
            async for event in self._session.logs():
                if not isinstance(event, LogEvent):
                    raise BackendExecutionError(
                        "backend log stream yielded a non-LogEvent value: "
                        f"{type(event).__name__}")
                self._log_events.append(event)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:  # surfaced by the next operation
            self._log_error = exc

    def _start_logs(self) -> None:
        self._ensure_loop()
        if self._log_future is None:
            self._log_future = asyncio.run_coroutine_threadsafe(
                self._drain_logs(), self._loop)

    def _check_log_error(self) -> None:
        error = self._log_error
        if error is None:
            return
        raise BackendExecutionError(
            f"{self._backend_name()} log stream failed: {error}") from error

    def _run_async(self, operation, *, action: str,
                   wrap: type[BackendError]) -> object:
        """Run one async operation on the session's persistent event loop.

        The loop is created once per session and shared by prepare, execute,
        provision, export, cancel, and close. A fresh ``asyncio.run`` per
        operation would destroy loop-bound plugin clients and background
        tasks created during prepare.

        A ``BackendError`` or the engine's exact ``SandboxError`` from the
        plugin is re-raised unchanged. Any other ``Exception`` is wrapped in
        the ``wrap`` taxonomy member naming the backend and failed action.
        ``BaseException`` members (signal unwinds) propagate unchanged so
        cleanup can still run.
        """
        self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(
            _capture_operation(operation()), self._loop)
        try:
            value = future.result()
        except BaseException:
            raise
        if isinstance(value, _OperationFailure):
            error = value.error
            if isinstance(error, SandboxError):
                raise error
            if isinstance(error, BackendError):
                raise error
            if isinstance(error, Exception):
                raise wrap(
                    f"{self._backend_name()} {action} failed: {error}"
                ) from error
            raise error
        self._check_log_error()
        return value

    def prepare(self, request):
        if not callable(getattr(self._session, "logs", None)):
            raise BackendError(
                "backend session does not expose the mandatory ordered log "
                "stream; refusing to run")
        self._prepared = self._run_async(
            lambda: self._session.prepare(request),
            action="prepare", wrap=BackendExecutionError)
        self._start_logs()
        self._sandbox = getattr(self._session, "sandbox", self._sandbox)
        return self._prepared

    def execute_prepared(self, prepared: object) -> BackendResult:
        request = _prepared_to_core_request(prepared)
        return self._run_async(
            lambda: self._executor.execute(self._session, request),
            action="execute", wrap=BackendExecutionError)

    def run(self, prepared: object) -> BackendResult:
        return self.execute_prepared(prepared)

    def provision(self, command: str, env: Mapping[str, str] | None = None) -> None:
        self._run_async(
            lambda: self._executor.provision(self._session, command,
                                             env or {}),
            action="provision", wrap=BackendExecutionError)

    def export(self):
        if not self._supports("workspace_export"):
            return ExportReport(
                exported=False,
                detail="provider does not advertise workspace_export")
        return self._run_async(
            lambda: self._session.export(ExportRequest()),
            action="export", wrap=BackendExecutionError)

    def before_host_action(self) -> None:
        """Export the backend's workspace before a workspace-reading
        host-side built-in runs (plan 091).

        The capability is the hard gate: the backend must advertise
        ``workspace_export`` or the action boundary fails loudly. A truthful
        ``ExportReport(exported=False)`` is not an error - the action decides
        whether it has work to do.
        """
        if not self._supports("workspace_export"):
            raise BackendCapabilityError(
                f"backend {self._backend_name()!r} does not advertise "
                "workspace_export; a host-side action that reads the "
                "workspace cannot run because the backend's changes would "
                "not be visible")
        self.export()

    def cancel(self, reason: str = "interrupted") -> None:
        if not self._supports("cancellation"):
            return
        self._run_async(lambda: self._session.cancel(reason),
                        action="cancel", wrap=BackendCancelledError)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._run_async(lambda: self._session.close(),
                            action="close", wrap=BackendCleanupError)
        except BackendError as exc:
            # Cleanup never masks the original run outcome; record it loudly.
            print(f"[backend] cleanup failed: {exc}", flush=True)
        finally:
            self._finish_logs()
            self._stop_loop()

    def _finish_logs(self) -> None:
        future = self._log_future
        if future is None:
            return
        try:
            future.result(timeout=2.0)
        except Exception:
            future.cancel()
        self._log_future = None

    def _stop_loop(self) -> None:
        loop = self._loop
        thread = self._loop_thread
        self._loop = None
        self._loop_thread = None
        if loop is None:
            return
        loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)


def execute_sandbox_request(sandbox: object,
                            prepared: object) -> BackendResult:
    """Execute one already-prepared engine request through the live session."""
    execute = getattr(sandbox, "execute_prepared", None)
    if execute is None:
        raise TypeError(
            "execute_sandbox_request requires the run-scoped live session; "
            "a bare sandbox is a test construction detail")
    return execute(prepared)


def provision_sandbox(sandbox: object, command: str,
                      env: Mapping[str, str]) -> None:
    """Run one step setup hook through the run-scoped live session."""
    sandbox.provision(command, env)
