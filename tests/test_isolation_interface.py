"""Contract tests for the extended Sandbox interface (unit 6, FR-6.1).

The permitted double is the conftest ``FakeSandbox``; these tests pin the
interface defaults every backend inherits.
"""

from __future__ import annotations

from fabriek.engine.isolation import SandboxExecutionRequest


def _request() -> SandboxExecutionRequest:
    return SandboxExecutionRequest(argv=["true"], cwd="/workspace", env={})


def test_run_step_delegates_to_run_by_default(fake_sandbox):
    fake_sandbox.script(lambda _request: (0, "ok", False))
    assert fake_sandbox.run_step(_request()).succeeded
    assert len(fake_sandbox.requests) == 1


def test_stream_logs_default_is_empty(fake_sandbox):
    assert list(fake_sandbox.stream_logs("dev")) == []


def test_destroy_is_an_idempotent_alias_for_close(fake_sandbox):
    fake_sandbox.destroy()
    assert fake_sandbox.closed is True


def test_provision_default_is_a_noop(fake_sandbox):
    assert fake_sandbox.provision("echo hi") is None


def test_infra_error_default_is_none(fake_sandbox):
    assert fake_sandbox.infra_error is None
