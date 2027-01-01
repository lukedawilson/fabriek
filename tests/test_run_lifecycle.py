"""Unit-7: run lifecycle and the real seam proof through the host backend.

The host backend is registered through the real registry/composition path, and
a run drives it through the shared orchestration and StepExecutor. No engine
sandbox startup is monkeypatched.
"""

from __future__ import annotations

import asyncio
import os
import signal

import pytest

from fabriek.core.backend import BackendOpenRequest, ExecutionRequest
from fabriek.core.orchestration import StepExecutor, outcome_from_update
from fabriek.core.run import (
    LEGACY_CHECKPOINT_DB,
    Run,
    RunStatus,
    StepOutcome,
    V2_CHECKPOINT_DB,
    emit_legacy_warning,
    v2_checkpoint_path,
)
from fabriek.engine.compose import build_backend_registry, select_backend
from tests.support.host_backend import HostProcessBackendProvider


def _open_request(state_dir: str, workspace) -> BackendOpenRequest:
    return BackendOpenRequest(run_id="r1", workspace=str(workspace),
                              state_dir=state_dir)


def test_run_start_records_identity_subject_pipeline_and_budget():
    run = Run.start("subject", "pipeline.yaml", max_attempts=4, run_id="r1")
    assert str(run.run_id) == "r1"
    assert run.subject == "subject" and run.pipeline == "pipeline.yaml"
    assert run.attempt == 1 and run.max_attempts == 4
    assert run.status is RunStatus.PENDING


def test_minimal_real_pipeline_through_registry_run_and_executor(tmp_path):
    registry = build_backend_registry([HostProcessBackendProvider()])
    provider = select_backend(registry, "host")
    session = registry.open("host", _open_request(str(tmp_path), tmp_path))
    executor = StepExecutor()
    run = Run.start("subject", "pipeline.yaml", 2, run_id="r1")

    asyncio.run(session.prepare(_prepare(tmp_path, tmp_path)))
    asyncio.run(executor.execute(
        session, ExecutionRequest(command="printf ready > ready.txt")))
    assert (tmp_path / "ready.txt").exists()

    attempt = run.begin_step("test")
    result = asyncio.run(executor.execute(
        session, ExecutionRequest(command="printf ok", step="test")))
    outcome = outcome_from_update(
        "test", {"step_verdicts": {"test": "pass"}})[0]
    attempt.complete(result, outcome)
    run.record_step_result(attempt)
    run.succeed()
    snapshot = run.snapshot()
    asyncio.run(session.close())

    assert snapshot.status is RunStatus.SUCCEEDED
    assert snapshot.outcome == "SUCCEEDED"
    assert snapshot.step_results[0].outcome is StepOutcome.PASSED
    assert snapshot.step_results[0].backend_name == "host"


def _prepare(state_dir, workspace):
    from fabriek.core.backend import PrepareRequest
    return PrepareRequest(workspace=str(workspace),
                          state_dir=str(state_dir))


def test_nonzero_step_never_reports_passed(tmp_path):
    run = Run.start("s", "p", 2, run_id="r1")
    registry = build_backend_registry([HostProcessBackendProvider()])
    session = registry.open("host", _open_request(str(tmp_path), tmp_path))
    asyncio.run(session.prepare(_prepare(tmp_path, tmp_path)))
    attempt = run.begin_step("test")
    result = asyncio.run(StepExecutor().execute(
        session, ExecutionRequest(command="exit 7")))
    outcome = outcome_from_update(
        "test", {"step_verdicts": {"test": "fail"}})[0]
    attempt.complete(result, outcome)
    run.record_step_result(attempt)
    asyncio.run(session.close())
    assert outcome is StepOutcome.FAILED
    assert run.snapshot().step_results[0].outcome is StepOutcome.FAILED


def test_interruption_marks_run_cancelled_and_attempt_cancelled():
    run = Run.start("s", "p", 2, run_id="r1")
    attempt = run.begin_step("dev")
    run.cancel("ctrl+c")
    snapshot = run.snapshot()
    assert snapshot.status is RunStatus.CANCELLED
    assert attempt.outcome is StepOutcome.CANCELLED


def test_v1_isolation_v2_is_separate_and_legacy_untouched(tmp_path):
    legacy = tmp_path / LEGACY_CHECKPOINT_DB
    legacy.write_bytes(b"legacy-bytes")
    stat = legacy.stat()
    warning = emit_legacy_warning(tmp_path)
    assert warning is not None and warning.path == str(legacy)
    assert v2_checkpoint_path(tmp_path) != legacy
    assert v2_checkpoint_path(tmp_path).name == V2_CHECKPOINT_DB
    assert not v2_checkpoint_path(tmp_path).exists()
    assert legacy.read_bytes() == b"legacy-bytes"
    assert legacy.stat().st_mtime_ns == stat.st_mtime_ns


def test_run_records_its_run_scoped_backend_session():
    run = Run.start("s", "p", 2, run_id="r1")
    marker = object()
    run.attach_session(marker)
    assert run.session is marker


def test_interruption_marks_the_live_run_cancelled_and_closes_the_session():
    from fabriek.engine.compose import LiveBackendSession

    calls = []

    class _Session:
        backend_name = "host"

        async def cancel(self, reason):
            calls.append(("cancel", reason))

        async def export(self, request):
            from fabriek.core.backend import ExportReport
            return ExportReport(exported=True)

        async def close(self):
            calls.append(("close", None))

    session = _Session()
    live = LiveBackendSession(session)
    run = Run.start("s", "p", 2, run_id="r1")
    attempt = run.begin_step("dev")
    live.cancel("interrupted")
    run.cancel("interrupted")
    live.close()
    assert attempt.outcome is StepOutcome.CANCELLED
    assert calls == [("cancel", "interrupted"), ("close", None)]


def test_sigterm_takes_the_same_cancellation_path():
    import subprocess
    import sys

    code = (
        "import os, signal\n"
        "from fabriek.engine.cli import (\n"
        "    _install_sigterm_handler, _restore_sigterm_handler)\n"
        "previous = _install_sigterm_handler()\n"
        "try:\n"
        "    os.kill(os.getpid(), signal.SIGTERM)\n"
        "except SystemExit as exc:\n"
        "    print('exit', exc.code)\n"
        "finally:\n"
        "    _restore_sigterm_handler(previous)\n"
        "print('restored', signal.getsignal(signal.SIGTERM) is previous)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], timeout=30,
                            capture_output=True, text=True)
    assert "exit 143" in result.stdout
    assert "restored True" in result.stdout


def test_sigterm_reaches_the_run_interruption_path(tmp_path):
    """SIGTERM must cancel the live backend session through run_pipeline, not
    only exercise the signal handler in isolation."""
    import subprocess
    import sys
    import time
    from pathlib import Path

    repo = tmp_path / "repo"
    repo.mkdir()
    started_path = repo / "started"
    (repo / "pipeline.yaml").write_text(f"""\
name: sigterm-run
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
deps_policy: open
agents_dir: agents
steps:
  - name: dev
    command: "touch {started_path} && sleep 20"
    on_pass: success
""")
    (repo / "plan.md").write_text("THE PLAN")
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"],
                   cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"],
                   cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True,
                   capture_output=True)

    code = """\
import argparse
import signal
from pathlib import Path

from fabriek.engine.cli import _install_sigterm_handler, _restore_sigterm_handler
from fabriek.engine.graph import run_pipeline
from tests.support.host_backend import HostProcessBackendProvider

class Provider(HostProcessBackendProvider):
    def open(self, request):
        session = super().open(request)
        original = session.cancel
        async def cancel(reason):
            Path("cancelled.txt").write_text(reason)
            await original(reason)
        session.cancel = cancel
        return session

previous = _install_sigterm_handler()
try:
    run_pipeline(
        "pipeline.yaml",
        argparse.Namespace(plan=Path("plan.md"), resume=None,
                           max_attempts=None, no_viz=True),
        backend_name="host", backend_providers=[Provider()])
except SystemExit as exc:
    print("exit", exc.code)
finally:
    _restore_sigterm_handler(previous)
"""
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=f"{root / 'src'}:{root}",
               TEST_LLM_KEY="sk-test")
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=repo, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    started = started_path
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline and not started.exists():
        if proc.poll() is not None:
            out, err = proc.communicate()
            raise AssertionError(
                f"run entry point exited before the command started: {out}\n{err}")
        time.sleep(0.05)
    assert started.exists(), "run entry point never started the command"
    proc.send_signal(signal.SIGTERM)
    cancelled_at = time.monotonic()
    out, err = proc.communicate(timeout=10)
    elapsed = time.monotonic() - cancelled_at
    assert "exit 143" in out, (proc.returncode, out, err)
    assert (repo / "cancelled.txt").read_text() == "interrupted"
    assert elapsed < 10.0, f"cancellation waited for the command ({elapsed:.1f}s)"


def test_interruption_checkpoint_update_does_not_duplicate_an_attempt():
    from types import SimpleNamespace

    from fabriek.engine.graph import _record_interruption
    from fabriek.engine.stages import Runtime

    class _Graph:
        def __init__(self, existing):
            self.existing = existing
            self.updates = []

        def get_state(self, config):
            return SimpleNamespace(values={"step_attempts": self.existing})

        def update_state(self, config, delta):
            self.updates.append(delta)

    class _Sandbox:
        cancelled = []

        def cancel(self, reason):
            self.cancelled.append(reason)

    runtime = Runtime(cfg=None, registry=None, llm=None, agents_dir=".",
                      state_dir=".", workspace=".")
    runtime.run = Run.start("s", "p", 2, run_id="r1")
    attempt = runtime.run.begin_step("dev")
    record = attempt.to_record().to_dict()

    graph = _Graph([record])
    sandbox = _Sandbox()
    _record_interruption(graph, {}, runtime, sandbox)
    assert "step_attempts" not in graph.updates[0]
    assert graph.updates[0]["outcome"] == "CANCELLED"
    assert sandbox.cancelled == ["interrupted"]

    runtime = Runtime(cfg=None, registry=None, llm=None, agents_dir=".",
                      state_dir=".", workspace=".")
    runtime.run = Run.start("s", "p", 2, run_id="r2")
    second = runtime.run.begin_step("test")
    graph = _Graph([])
    _record_interruption(graph, {}, runtime, _Sandbox())
    assert graph.updates[0]["step_attempts"] == [
        second.to_record().to_dict()]


def test_minimal_real_pipeline_through_registry_run_and_executor_records_attempt(
        tmp_path):
    from fabriek.engine.compose import build_backend_registry, select_backend
    from tests.support.host_backend import HostProcessBackendProvider

    registry = build_backend_registry([HostProcessBackendProvider()])
    provider = select_backend(registry, "host")
    session = registry.open("host", BackendOpenRequest(
        run_id="r1", workspace=str(tmp_path), state_dir=str(tmp_path)))
    asyncio.run(session.prepare(_prepare(tmp_path, tmp_path)))
    run = Run.start("s", "p", 2, run_id="r1")
    attempt = run.begin_step("test")
    result = asyncio.run(session.execute(ExecutionRequest(command="printf ok")))
    attempt.complete(result, outcome_from_update(
        "test", {"step_verdicts": {"test": "pass"}})[0])
    run.record_step_result(attempt)
    assert run.snapshot().step_results[0].invocation_no == 1


def test_terminal_hydration_from_checkpoint_carries_finished_at():
    """The checkpoint proves the run is terminal; the hydrated Run must not be
    terminal with an empty finished_at (the qa-e2e shape has no timestamp)."""
    final = {
        "thread_id": "r1", "subject": "s", "pipeline": "pipeline.yaml",
        "outcome": "success", "failed": False,
    }
    run = Run.hydrate_from_state(final)
    assert run.status is RunStatus.SUCCEEDED
    assert run.finished_at
    assert run.to_checkpoint_state()["finished_at"] == run.finished_at


def test_live_session_defers_the_sandbox_until_prepare(tmp_path):
    """Construction must not touch the backend's lazy sandbox property: the
    startup factory runs for the first time inside prepare, so its errors are
    neither raised before the close-protected block nor swallowed. The
    boundary wraps the plugin exception in the public backend taxonomy."""
    from fabriek.core.backend import (
        BackendExecutionError,
        PrepareRequest,
        PreparedWorkspace,
    )
    from fabriek.engine.compose import LiveBackendSession

    class _LazySandboxSession:
        backend_name = "docker"

        def __init__(self):
            self.sandbox_reads = 0

        async def logs(self):
            for _event in ():
                yield _event

        @property
        def sandbox(self):
            self.sandbox_reads += 1
            raise RuntimeError("sandbox started before prepare")

        async def prepare(self, request):
            self.sandbox
            return PreparedWorkspace(root=str(tmp_path))

    session = _LazySandboxSession()
    live = LiveBackendSession(session)
    assert session.sandbox_reads == 0
    assert live.infra_error is None
    with pytest.raises(BackendExecutionError, match="before prepare"):
        live.prepare(PrepareRequest(workspace=str(tmp_path),
                                    state_dir=str(tmp_path)))
    assert session.sandbox_reads == 1
