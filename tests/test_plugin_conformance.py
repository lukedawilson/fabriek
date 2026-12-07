"""Unit-14: the public conformance seam."""

from __future__ import annotations

import asyncio
import subprocess
from collections.abc import Mapping

import pytest

from fabriek.plugin import (
    API_VERSION,
    BackendAuthenticationError,
    BackendCapabilities,
    BackendOpenRequest,
    BackendResult,
    ConformanceResult,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    LogEvent,
    PrepareRequest,
    PreparedWorkspace,
    run_conformance,
)


class _Session:
    backend_name = "fake"

    def __init__(self) -> None:
        self._events: list[LogEvent] = []
        self._sequence = 0

    def _emit(self, message: str) -> None:
        self._sequence += 1
        self._events.append(LogEvent(sequence=self._sequence, message=message))

    async def logs(self):
        for event in list(self._events):
            yield event

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        assert isinstance(request, PrepareRequest)
        self._emit("prepared")
        return PreparedWorkspace(root=request.workspace)

    async def provision(self, command: str, env: Mapping[str, str]) -> None:
        assert isinstance(command, str)
        assert isinstance(env, Mapping)

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        assert isinstance(request, ExecutionRequest)
        proc = await asyncio.to_thread(
            subprocess.run, request.command, shell=True,
            cwd=request.cwd, capture_output=True, text=True, timeout=10)
        self._emit(f"exit {proc.returncode}")
        return BackendResult(
            exit_code=proc.returncode, stdout=proc.stdout,
            stderr=proc.stderr, backend_name=self.backend_name)

    async def export(self, request: ExportRequest) -> ExportReport:
        assert isinstance(request, ExportRequest)
        return ExportReport(exported=True)

    async def cancel(self, reason: str) -> None:
        self._emit(f"cancel {reason}")

    async def close(self) -> None:
        self._emit("closed")


class _Provider:
    name = "fake"
    api_version = API_VERSION
    capabilities = BackendCapabilities(cancellation=False)

    def open(self, request: BackendOpenRequest) -> _Session:
        assert isinstance(request, BackendOpenRequest)
        return _Session()


def test_a_well_behaved_provider_passes():
    result = run_conformance(_Provider)
    assert isinstance(result, ConformanceResult)
    assert result.passed, result.failures
    assert result.plugin == "fake"
    assert result.api_version == API_VERSION


def test_missing_log_stream_fails_loudly():
    class _NoLogsSession(_Session):
        logs = None

    class _ProviderNoLogs(_Provider):
        def open(self, request):
            return _NoLogsSession()

    result = run_conformance(_ProviderNoLogs())
    assert not result.passed
    assert any("log" in failure for failure in result.failures)


def test_a_provider_that_reports_success_for_a_failing_command_fails():
    class _AlwaysOk(_Session):
        async def execute(self, request):
            return BackendResult(exit_code=0, stdout="conformance-ok",
                                 backend_name="fake")

    class _ProviderAlwaysOk(_Provider):
        def open(self, request):
            return _AlwaysOk()

    result = run_conformance(_ProviderAlwaysOk())
    assert not result.passed
    assert any("success" in failure for failure in result.failures)


def test_failed_cleanup_is_reported():
    class _BadClose(_Session):
        async def close(self):
            raise RuntimeError("cleanup exploded")

    class _ProviderBadClose(_Provider):
        def open(self, request):
            return _BadClose()

    result = run_conformance(_ProviderBadClose())
    assert not result.passed
    assert any(failure.startswith("close:") for failure in result.failures)


def test_a_live_log_stream_may_wait_for_close():
    class _CloseWaitedLogs(_Session):
        def __init__(self):
            super().__init__()
            self._closed = asyncio.Event()

        async def logs(self):
            for event in list(self._events):
                yield event
            await self._closed.wait()
            self._emit("closed log")

        async def close(self):
            self._closed.set()
            await super().close()

    class _ProviderCloseWaited(_Provider):
        def open(self, request):
            return _CloseWaitedLogs()

    result = run_conformance(_ProviderCloseWaited(), op_timeout=2.0)
    assert result.passed, result.failures


def test_stalled_close_is_bounded():
    class _StalledClose(_Session):
        async def close(self):
            await asyncio.sleep(10)

    class _ProviderStalledClose(_Provider):
        def open(self, request):
            return _StalledClose()

    result = run_conformance(_ProviderStalledClose(), op_timeout=0.2)
    assert not result.passed
    assert any(failure.startswith("close:") for failure in result.failures)


def test_a_nonnumeric_api_version_returns_a_failed_result():
    class _BadVersion(_Provider):
        api_version = "one"

    result = run_conformance(_BadVersion())
    assert not result.passed
    assert result.api_version == 0
    assert any(failure.startswith("version:") for failure in result.failures)


def test_missing_credential_hook_is_honoured():
    class _ProviderCreds(_Provider):
        def conformance_missing_credential(self):
            raise BackendAuthenticationError("no credentials")

    assert run_conformance(_ProviderCreds()).passed


def test_credential_hook_that_does_not_fail_is_reported():
    class _ProviderCreds(_Provider):
        def conformance_missing_credential(self):
            return None

    result = run_conformance(_ProviderCreds())
    assert not result.passed
    assert any("missing_credential" in failure for failure in result.failures)


def test_operations_are_bounded():
    class _SlowSession(_Session):
        async def execute(self, request):
            await asyncio.sleep(10)
            return BackendResult(exit_code=0, stdout="conformance-ok")

    class _ProviderSlow(_Provider):
        def open(self, request):
            return _SlowSession()

    result = run_conformance(_ProviderSlow(), op_timeout=0.5)
    assert not result.passed
    assert any("timeout" in failure for failure in result.failures)

def test_provider_without_optional_capabilities_passes():
    """A provider that advertises neither workspace_export nor cancellation is
    valid: the seam must not call the unsupported optional operations."""
    calls = {"export": 0, "cancel": 0}

    class _NoCapsSession(_Session):
        async def export(self, request):
            calls["export"] += 1
            return ExportReport(exported=True)

        async def cancel(self, reason):
            calls["cancel"] += 1

    class _NoCapsProvider(_Provider):
        capabilities = BackendCapabilities(cancellation=False,
                                           workspace_export=False)

        def open(self, request):
            return _NoCapsSession()

    result = run_conformance(_NoCapsProvider())
    assert result.passed, result.failures
    checks = {check.name: check for check in result.checks}
    assert checks["export"].passed and checks["cancel"].passed
    assert calls == {"export": 0, "cancel": 0}


def test_missing_credential_check_is_always_recorded():
    result = run_conformance(_Provider())
    checks = {check.name: check for check in result.checks}
    assert "missing_credential" in checks
    assert checks["missing_credential"].passed


def test_credentialed_provider_without_a_probe_fails():
    class _NeedsCredentials(_Provider):
        requires_credentials = True

    result = run_conformance(_NeedsCredentials())
    assert not result.passed
    assert any("missing_credential" in failure for failure in result.failures)

CONTAINER_PIPELINE = """\
name: conformance-container
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: CONFORMANCE_LLM_KEY
max_attempts: 1
deps_policy: open
agents_dir: sdk_agents
isolation:
  image: python:3.12
steps:
  - name: noop
    command: "true"
    on_pass: success
"""


def _container_daemon_reason():
    import shutil

    if shutil.which("docker") is None:
        return "docker CLI not on PATH"
    try:
        from fabriek.backends.docker import probe_docker

        probe_docker()
    except Exception as exc:
        return f"docker daemon unavailable: {exc}"
    return None


@pytest.mark.docker
def test_real_container_provider_passes_conformance(tmp_path):
    import subprocess

    import pytest

    from fabriek.backends.docker import DockerBackendProvider
    from fabriek.plugin import PluginConfig

    reason = _container_daemon_reason()
    if reason is not None:
        pytest.skip(reason)

    repo = tmp_path
    (repo / "README.md").write_text("conformance workspace\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.email=a@b.c", "-c", "user.name=t",
         "commit", "-qm", "init"], cwd=repo, check=True)
    pipeline = repo / "pipeline.yaml"
    pipeline.write_text(CONTAINER_PIPELINE)

    result = run_conformance(
        DockerBackendProvider(),
        config=PluginConfig({"pipeline_path": str(pipeline)}),
        workspace=str(repo))

    assert result.passed, result.failures


def test_conformance_sends_no_workspace_policy():
    seen = {}

    class _CaptureProvider(_Provider):
        def open(self, request):
            seen["metadata"] = dict(request.metadata)
            return _Session()

    result = run_conformance(_CaptureProvider)
    assert result.passed, result.failures
    assert "workspace_policy" not in seen["metadata"]
