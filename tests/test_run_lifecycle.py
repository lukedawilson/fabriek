"""Unit-7: run lifecycle and the real seam proof through the host backend.

The host backend is registered through the real registry/composition path, and
a run drives it through the shared orchestration and StepExecutor. No engine
sandbox startup is monkeypatched.
"""

from __future__ import annotations

import asyncio
import os

from fabriek.core.backend import BackendOpenRequest, ExecutionRequest
from fabriek.core.orchestration import StepExecutor, compute_outcome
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


def _open_request(state_dir: str) -> BackendOpenRequest:
    return BackendOpenRequest(run_id="r1", workspace=os.getcwd(),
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
    session = registry.open("host", _open_request(str(tmp_path)))
    executor = StepExecutor()
    run = Run.start("subject", "pipeline.yaml", 2, run_id="r1")

    asyncio.run(session.prepare(_prepare(tmp_path)))
    asyncio.run(executor.provision(session, "printf ready > ready.txt"))
    assert os.path.exists(os.path.join(session.root, "ready.txt"))

    attempt = run.begin_step("test")
    result = asyncio.run(executor.execute(
        session, ExecutionRequest(command="printf ok", step="test")))
    outcome = compute_outcome(result)
    attempt.complete(result, outcome)
    run.record_step_result(attempt)
    run.succeed()
    snapshot = run.snapshot()
    asyncio.run(session.close())

    assert snapshot.status is RunStatus.SUCCEEDED
    assert snapshot.outcome == "SUCCEEDED"
    assert snapshot.step_results[0].outcome is StepOutcome.PASSED
    assert snapshot.step_results[0].backend_name == "host"


def _prepare(state_dir):
    from fabriek.core.backend import PrepareRequest
    return PrepareRequest(workspace=os.getcwd(), state_dir=str(state_dir))


def test_nonzero_step_never_reports_passed():
    run = Run.start("s", "p", 2, run_id="r1")
    registry = build_backend_registry([HostProcessBackendProvider()])
    session = registry.open("host", _open_request("/tmp"))
    asyncio.run(session.prepare(_prepare("/tmp")))
    attempt = run.begin_step("test")
    result = asyncio.run(StepExecutor().execute(
        session, ExecutionRequest(command="exit 7")))
    outcome = compute_outcome(result)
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
