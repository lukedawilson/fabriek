"""Engine composition root: build the backend registry and select a backend.

This is the only engine module that names a concrete adapter. Unit 7 selects
code-only (no CLI flag, no environment selector); tests and prototypes pass
explicit extra providers through the same real factory path.

The composition root also supplies the adapter's sandbox factory, so
``fabriek.backends.docker`` itself imports only ``fabriek.core`` (adapter ->
core dependency direction).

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
from collections.abc import Iterable, Mapping

from fabriek.backends.docker import DockerBackendProvider
from fabriek.core.backend import (
    BackendOpenRequest,
    BackendProvider,
    BackendRegistry,
    BackendResult,
    ExecutionRequest,
    ExportRequest,
)
from fabriek.core.orchestration import StepExecutor


def _engine_sandbox_factory(open_request: BackendOpenRequest) -> object:
    """Build the real run-scoped sandbox for a fresh container session."""
    from fabriek.core.config import load_config
    from fabriek.engine.isolation import startup_sandbox

    cfg_path = open_request.metadata.get("pipeline_path")
    if cfg_path is None:
        raise ValueError(
            "container provider requires metadata['pipeline_path'] to start")
    cfg = load_config(cfg_path)
    return startup_sandbox(
        cfg, workspace=open_request.workspace,
        state_dir=open_request.state_dir)


def _payload_request_adapter(request: ExecutionRequest) -> object:
    """Unwrap the engine-prepared request carried on the core payload.

    The container sandbox needs its richer engine request (mounts, egress,
    companions); the core ``ExecutionRequest`` carries it opaquely.
    """
    payload = getattr(request, "payload", None)
    if payload is None:
        raise ValueError("container session requires a prepared payload request")
    return payload


def container_provider(sandbox_factory=None) -> BackendProvider:
    """Build the production container provider with an injectable factory.

    The run entry point passes a factory that starts the engine sandbox, so the
    adapter package still imports only ``fabriek.core``.
    """
    return DockerBackendProvider(
        sandbox_factory=sandbox_factory or _engine_sandbox_factory,
        request_adapter=_payload_request_adapter)


def build_backend_registry(
        extra_providers: Iterable[BackendProvider] | None = None, *,
        container: BackendProvider | None = None) -> BackendRegistry:
    """Build the production registry with the container backend registered.

    ``extra_providers`` is the code-only test/prototype seam; it is not exposed
    on the CLI and is not a public plugin API.
    """
    registry = BackendRegistry()
    registry.register(container if container is not None
                      else DockerBackendProvider(
                          sandbox_factory=_engine_sandbox_factory,
                          request_adapter=_payload_request_adapter))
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

    Backends that understand the engine payload (the container adapter) read
    ``payload``; a plain backend (the host seam) uses ``command``/``cwd``/``env``.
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
    ``run``, ``provision``, ``close``) while delegating every operation to the
    single underlying core session through the shared ``StepExecutor``.
    """

    _fabriek_live_session = True

    def __init__(self, session, *, executor: StepExecutor | None = None) -> None:
        self._session = session
        self._executor = executor or StepExecutor()
        self._prepared = None
        self._sandbox = getattr(session, "sandbox", None)
        self._closed = False

    @property
    def export_root(self) -> str | None:
        return None if self._prepared is None else self._prepared.root

    @property
    def infra_error(self):
        sandbox = self._sandbox
        return getattr(sandbox, "infra_error", None) if sandbox is not None else None

    def prepare(self, request):
        self._prepared = asyncio.run(self._session.prepare(request))
        self._sandbox = getattr(self._session, "sandbox", self._sandbox)
        return self._prepared

    def execute_prepared(self, prepared: object) -> BackendResult:
        request = _prepared_to_core_request(prepared)
        return asyncio.run(self._executor.execute(self._session, request))

    def run(self, prepared: object) -> BackendResult:
        return self.execute_prepared(prepared)

    def provision(self, command: str, env: Mapping[str, str] | None = None) -> None:
        asyncio.run(self._executor.provision(self._session, command, env or {}))

    def export(self):
        capabilities = getattr(self._session, "backend_capabilities", None)
        if capabilities is not None and not capabilities.export:
            return None
        return asyncio.run(self._session.export(ExportRequest()))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        asyncio.run(self._session.close())


def open_live_session(sandbox: object) -> object:
    """Wrap an already-started sandbox in the shared async session contract.

    Kept for callers that still hand in a bare sandbox (tests, legacy paths).
    The container backend owns the wrapping; the engine composition root is
    the allowed place to build it.
    """
    from fabriek.backends.docker import DockerBackendSession

    return DockerBackendSession(
        BackendOpenRequest(run_id="live", workspace=".", state_dir="."),
        sandbox_factory=lambda _request: sandbox,
        request_adapter=_payload_request_adapter)


def execute_sandbox_request(sandbox: object,
                            prepared: object) -> BackendResult:
    """Execute one already-prepared engine request through StepExecutor.

    A live run-scoped session executes through its single underlying session;
    a bare sandbox keeps the legacy transient-session behavior.
    """
    if getattr(sandbox, "_fabriek_live_session", False):
        return sandbox.execute_prepared(prepared)
    session = open_live_session(sandbox)
    core = ExecutionRequest(command="", payload=prepared)
    return asyncio.run(StepExecutor().execute(session, core))


def provision_sandbox(sandbox: object, command: str,
                      env: Mapping[str, str]) -> None:
    """Run one step setup hook through the shared StepExecutor."""
    if getattr(sandbox, "_fabriek_live_session", False):
        sandbox.provision(command, env)
        return
    session = open_live_session(sandbox)
    asyncio.run(StepExecutor().provision(session, command, env))
