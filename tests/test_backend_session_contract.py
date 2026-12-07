"""Unit-14: session lifecycle gating and the mandatory log stream."""

from __future__ import annotations

import asyncio

import pytest

from types import SimpleNamespace

from fabriek.core.backend import (
    BackendCancelledError,
    BackendCapabilities,
    BackendCapabilityError,
    BackendCleanupError,
    BackendError,
    BackendExecutionError,
    BackendResult,
    ExecutionRequest,
    ExportReport,
    LogEvent,
    PrepareRequest,
    PreparedWorkspace,
)
from fabriek.core.orchestration import StepExecutor
from fabriek.engine.compose import LiveBackendSession


class _Session:
    backend_name = "fake"

    def __init__(self, capabilities=None):
        self.backend_capabilities = capabilities or BackendCapabilities()
        self.exports = 0
        self.cancels = 0
        self.closed = 0
        self._events: list[LogEvent] = []

    async def logs(self):
        for event in list(self._events):
            yield event

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        self._events.append(LogEvent(sequence=1, message="prepared"))
        return PreparedWorkspace(root=request.workspace)

    async def provision(self, command, env):
        self._events.append(LogEvent(sequence=2, message="provisioned"))

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        return BackendResult(exit_code=0, backend_name=self.backend_name)

    async def export(self, request) -> ExportReport:
        self.exports += 1
        return ExportReport(exported=True)

    async def cancel(self, reason: str) -> None:
        self.cancels += 1

    async def close(self) -> None:
        self.closed += 1


class _NoLogsSession:
    backend_name = "silent"

    async def prepare(self, request):
        return PreparedWorkspace(root=request.workspace)


def test_missing_log_stream_fails_before_prepare(tmp_path):
    live = LiveBackendSession(_NoLogsSession())
    with pytest.raises(BackendError, match="log stream"):
        live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))


def test_export_is_skipped_when_the_capability_is_absent(tmp_path):
    session = _Session(BackendCapabilities(workspace_export=False))
    live = LiveBackendSession(session, capabilities=session.backend_capabilities)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    report = live.export()
    assert report.exported is False
    assert session.exports == 0


def test_cancel_is_skipped_when_the_capability_is_absent(tmp_path):
    session = _Session(BackendCapabilities(cancellation=False))
    live = LiveBackendSession(session, capabilities=session.backend_capabilities)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    live.cancel("test")
    assert session.cancels == 0


def test_export_and_cancel_run_when_supported(tmp_path):
    session = _Session()
    live = LiveBackendSession(session)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    assert live.export().exported is True
    live.cancel("test")
    assert (session.exports, session.cancels) == (1, 1)


def test_before_host_action_exports_on_every_call(tmp_path):
    session = _Session()
    live = LiveBackendSession(session, capabilities=session.backend_capabilities)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    live.before_host_action()
    live.before_host_action()
    assert session.exports == 2


def test_before_host_action_requires_the_export_capability(tmp_path):
    session = _Session(BackendCapabilities(workspace_export=False))
    live = LiveBackendSession(session, capabilities=session.backend_capabilities)
    with pytest.raises(BackendCapabilityError, match="workspace_export"):
        live.before_host_action()
    assert session.exports == 0


def test_before_host_action_surfaces_an_export_exception(tmp_path):
    class _ExplodingExport(_Session):
        async def export(self, request):
            raise RuntimeError("remote export failed")

    live = LiveBackendSession(_ExplodingExport())
    with pytest.raises(BackendExecutionError, match="remote export failed"):
        live.before_host_action()


def test_before_host_action_accepts_a_false_export_report(tmp_path):
    class _NoChanges(_Session):
        async def export(self, request):
            self.exports += 1
            return ExportReport(exported=False, detail="no workspace changes")

    session = _NoChanges()
    live = LiveBackendSession(session, capabilities=session.backend_capabilities)
    live.before_host_action()
    assert session.exports == 1


def test_provision_is_gated_only_on_setup_work():
    """The capability schema no longer has a ``provision`` flag; a present
    setup command must reach the session."""

    class _NoProvisionFlag(_Session):
        backend_capabilities = None

    session = _NoProvisionFlag()
    asyncio.run(StepExecutor().provision(session, "make setup", {"A": "1"}))
    assert any(event.message == "provisioned" for event in session._events)


def _prepared(tmp_path):
    return SimpleNamespace(command="true", cwd=str(tmp_path), env={},
                           timeout=None, pipeline=None, step="run",
                           network=False)


def test_provider_capabilities_gate_export_and_cancel(tmp_path):
    """The gate reads the provider's declared capabilities, not an
    undocumented attribute on the session."""
    session = _Session()
    capabilities = BackendCapabilities(workspace_export=False,
                                       cancellation=False)
    live = LiveBackendSession(session, capabilities=capabilities)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    assert live.export().exported is False
    live.cancel("interrupt")
    assert (session.exports, session.cancels) == (0, 0)


def test_plugin_exception_is_wrapped_in_the_public_taxonomy(tmp_path):
    class _Exploding(_Session):
        async def execute(self, request):
            raise RuntimeError("plugin blew up")

    live = LiveBackendSession(_Exploding())
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    with pytest.raises(BackendExecutionError, match="execute failed"):
        live.run(_prepared(tmp_path))


def test_plugin_cancel_exception_is_wrapped(tmp_path):
    class _BadCancel(_Session):
        async def cancel(self, reason):
            raise RuntimeError("cannot cancel")

    live = LiveBackendSession(_BadCancel())
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    with pytest.raises(BackendCancelledError):
        live.cancel("interrupt")


def test_cleanup_failure_is_recorded_and_does_not_raise(tmp_path, capsys):
    class _BadClose(_Session):
        async def close(self):
            raise RuntimeError("cleanup exploded")

    live = LiveBackendSession(_BadClose())
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    live.close()  # must not raise or mask an earlier failure
    assert "cleanup failed" in capsys.readouterr().out


def test_prepare_and_execute_share_one_event_loop(tmp_path):
    class _LoopBound(_Session):
        def __init__(self):
            super().__init__()
            self.prepare_loop = None
            self.execute_loop = None

        async def prepare(self, request):
            self.prepare_loop = asyncio.get_running_loop()
            return await super().prepare(request)

        async def execute(self, request):
            self.execute_loop = asyncio.get_running_loop()
            return await super().execute(request)

    session = _LoopBound()
    live = LiveBackendSession(session)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    live.run(_prepared(tmp_path))
    try:
        assert session.prepare_loop is session.execute_loop
    finally:
        live.close()


def test_exact_sandbox_error_identity_survives_the_live_session(tmp_path):
    from fabriek.core.execution import SandboxError

    error = SandboxError("sticky infrastructure failure")

    class _Sticky(_Session):
        async def execute(self, request):
            raise error

    live = LiveBackendSession(_Sticky())
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    try:
        with pytest.raises(SandboxError) as exc:
            live.run(_prepared(tmp_path))
        assert exc.value is error
    finally:
        live.close()


def test_keyboard_interrupt_from_a_backend_relays_without_hanging(tmp_path):
    """A signal-style BaseException from the session must reach the caller.

    Raising it inside the session loop thread would otherwise stop that loop
    before the concurrent future resolves, hanging every later lifecycle call.
    """

    class _Interrupting(_Session):
        async def execute(self, request):
            raise KeyboardInterrupt("interrupt")

    session = _Interrupting()
    live = LiveBackendSession(session)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    try:
        with pytest.raises(KeyboardInterrupt):
            live.run(_prepared(tmp_path))
    finally:
        live.close()
    assert session.closed == 1


def test_log_stream_is_consumed_and_validated(tmp_path):
    class _Eventful(_Session):
        async def logs(self):
            yield LogEvent(sequence=1, message="one")
            yield LogEvent(sequence=2, message="two")

    live = LiveBackendSession(_Eventful())
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    try:
        live._log_future.result(timeout=1)
        assert [event.message for event in live._log_events] == ["one", "two"]
    finally:
        live.close()


def test_broken_log_stream_fails_the_run(tmp_path):
    class _Broken(_Session):
        async def logs(self):
            yield object()

    live = LiveBackendSession(_Broken())
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    try:
        with pytest.raises(BackendExecutionError, match="log stream"):
            live.run(_prepared(tmp_path))
    finally:
        live.close()


def test_public_execution_request_carries_policy_fields(tmp_path):
    from fabriek.core.execution import (
        Companion,
        CompanionSet,
        EgressPolicy,
        Mount,
        MountSet,
        TargetEntry,
    )

    class _Recording(_Session):
        def __init__(self):
            super().__init__()
            self.request = None

        async def execute(self, request):
            self.request = request
            return await super().execute(request)

    session = _Recording()
    live = LiveBackendSession(session)
    live.prepare(PrepareRequest(str(tmp_path), str(tmp_path)))
    prepared = SimpleNamespace(
        command="true", cwd=str(tmp_path), env={}, timeout=None,
        pipeline=None, step="run", network=False,
        mount_set=MountSet((Mount("src", "ro"),)),
        egress_policy=EgressPolicy(
            targets=(TargetEntry("api.example.com", 443),)),
        companions=CompanionSet((
            Companion("sibling", tmp_path, "/companions/sibling"),)),
        allowlist=("printf", "true"),
    )
    try:
        live.run(prepared)
        request = session.request
        assert request.mounts == ("src",)
        assert request.egress == "api.example.com:443"
        assert request.companions == ("sibling",)
        assert request.allowlist == ("printf", "true")
    finally:
        live.close()
