"""Unit-7: backend contract value objects and typed errors."""

from __future__ import annotations

import dataclasses

import pytest

from fabriek.core.backend import (
    BackendCancelledError,
    BackendCapabilities,
    BackendError,
    BackendResult,
    ExecutionRequest,
    BackendTimeoutError,
)


def test_backend_result_is_immutable_and_reports_success():
    result = BackendResult(exit_code=0, stdout="ok", backend_name="host")
    assert result.succeeded() is True
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.exit_code = 1  # type: ignore[misc]


def test_backend_result_nonzero_or_timeout_never_succeeds():
    assert BackendResult(exit_code=1).succeeded() is False
    assert BackendResult(exit_code=0, timed_out=True).succeeded() is False


def test_execution_request_carries_no_verdict_or_retry():
    request = ExecutionRequest(command="pytest", step="test", timeout=5.0)
    names = {f.name for f in dataclasses.fields(request)}
    assert "command" in names and "step" in names
    assert not ({"verdict", "retry", "retry_target", "next_step"} & names)


def test_capabilities_defaults_and_supports():
    caps = BackendCapabilities()
    assert caps.supports("cancellation") and caps.supports("workspace_export")
    assert caps.supports("workspace_import") is False
    assert caps.supports("remote_durable_status") is False
    assert BackendCapabilities(remote_durable_status=True).supports(
        "remote_durable_status") is True
    assert BackendCapabilities(workspace_export=False).supports(
        "workspace_export") is False


def test_typed_errors_are_backend_errors_with_distinct_codes():
    assert issubclass(BackendTimeoutError, BackendError)
    assert issubclass(BackendCancelledError, BackendError)
    assert BackendTimeoutError.code != BackendCancelledError.code
