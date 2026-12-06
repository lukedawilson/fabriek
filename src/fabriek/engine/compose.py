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
    BackendOpenRequest,
    BackendProvider,
    BackendRegistry,
    BackendResult,
    ExecutionRequest,
    ExportRequest,
)
from fabriek.core.orchestration import StepExecutor


def build_backend_registry(
        extra_providers: Iterable[BackendProvider] | None = None, *,
        container: BackendProvider | None = None) -> BackendRegistry:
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
    for provider in extra_providers or ():
        registry.register(provider)
    return registry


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
    """

    def __init__(self, session, *, executor: StepExecutor | None = None) -> None:
        self._session = session
        self._executor = executor or StepExecutor()
        self._prepared = None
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

    def _run_async(self, operation):
        """Run one async operation on a daemon worker.

        ``asyncio.run`` in this thread would wait for a blocked
        ``asyncio.to_thread`` command when SIGTERM raises ``SystemExit``.
        A daemon worker lets the signal handler unwind the run, after which
        ``cancel``/``close`` can stop the peer command. The worker is never
        joined again, so a cancelled command cannot hold the process open.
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
            raise error
        return outcome.get("value")

    def prepare(self, request):
        self._prepared = self._run_async(
            lambda: self._session.prepare(request))
        self._sandbox = getattr(self._session, "sandbox", self._sandbox)
        return self._prepared

    def execute_prepared(self, prepared: object) -> BackendResult:
        request = _prepared_to_core_request(prepared)
        return self._run_async(
            lambda: self._executor.execute(self._session, request))

    def run(self, prepared: object) -> BackendResult:
        return self.execute_prepared(prepared)

    def provision(self, command: str, env: Mapping[str, str] | None = None) -> None:
        self._run_async(
            lambda: self._executor.provision(self._session, command,
                                             env or {}))

    def export(self):
        return self._run_async(lambda: self._session.export(ExportRequest()))

    def cancel(self, reason: str = "interrupted") -> None:
        self._run_async(lambda: self._session.cancel(reason))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._run_async(lambda: self._session.close())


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
