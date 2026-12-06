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
from fabriek.core.orchestration import StepExecutor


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


def _prepared_to_core_request(prepared: object) -> ExecutionRequest:
    """Translate an engine-prepared request into core execution facts.

    The peer adapter accepts the core request directly; the richer engine
    preparation rides along as an opaque payload.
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
    return ExecutionRequest(
        command=command,
        cwd=str(getattr(prepared, "cwd", "")) or None,
        env=dict(getattr(prepared, "env", {}) or {}),
        timeout=getattr(prepared, "timeout", None),
        pipeline=getattr(prepared, "pipeline", None),
        step=getattr(prepared, "step", None),
        network=bool(getattr(prepared, "network", False)),
        payload=prepared,
    )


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

    def _run_async(self, operation, *, action: str,
                   wrap: type[BackendError]) -> object:
        """Run one async operation on a daemon worker and wrap failures.

        ``asyncio.run`` in this thread would wait for a blocked
        ``asyncio.to_thread`` command when SIGTERM raises ``SystemExit``.
        A daemon worker lets the signal handler unwind the run, after which
        ``cancel``/``close`` can stop the peer command. The worker is never
        joined again, so a cancelled command cannot hold the process open.

        A ``BackendError`` from the plugin is re-raised unchanged; any other
        ``Exception`` is wrapped in the ``wrap`` taxonomy member naming the
        backend and the failed action. ``BaseException`` members (signal
        unwinds) propagate unchanged so cleanup can still run.
        """
        outcome: dict[str, object] = {}

        def worker() -> None:
            try:
                outcome["value"] = asyncio.run(operation())
            except BaseException as exc:  # propagated on the caller thread
                outcome["error"] = exc

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join()
        error = outcome.get("error")
        if error is not None:
            if isinstance(error, BackendError):
                raise error
            if isinstance(error, Exception):
                raise wrap(
                    f"{self._backend_name()} {action} failed: {error}"
                ) from error
            raise error
        return outcome.get("value")

    def prepare(self, request):
        if not callable(getattr(self._session, "logs", None)):
            raise BackendError(
                "backend session does not expose the mandatory ordered log "
                "stream; refusing to run")
        self._prepared = self._run_async(
            lambda: self._session.prepare(request),
            action="prepare", wrap=BackendExecutionError)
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
