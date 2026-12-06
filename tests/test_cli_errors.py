"""Unit tests for the CLI startup-error renderer."""

from __future__ import annotations

import io

import pytest
import yaml

from fabriek.core.config import PipelineConfig
from fabriek.core.backend import BackendError
from fabriek.engine.cli_errors import (
    TRACEBACK_ENV,
    TRACEBACK_HINT,
    RenderedError,
    render_error,
    render_known_error,
    report_error,
    traceback_requested,
)
from fabriek.core.execution.companions import CompanionError
from fabriek.engine.hostboundary import HostBoundaryError
from fabriek.backends.docker.backend import SandboxError
from fabriek.engine.secrets import SecretResolutionError


def _render(exc, environ=None):
    out = io.StringIO()
    code = report_error(exc, environ=environ or {}, stream=out)
    return code, out.getvalue()


def test_validation_error_is_condensed():
    with pytest.raises(Exception) as excinfo:
        PipelineConfig.model_validate({})
    code, out = _render(excinfo.value)
    assert code == 1
    assert "invalid pipeline config:" in out
    assert "input_value" not in out
    assert "For further information" not in out
    assert "errors.pydantic.dev" not in out


def test_validation_error_lists_every_error():
    with pytest.raises(Exception) as excinfo:
        PipelineConfig.model_validate({})
    exc = excinfo.value
    rendered = render_known_error(exc)
    assert rendered is not None
    lines = rendered.message.splitlines()
    assert lines[0] == "invalid pipeline config:"
    assert len(lines) - 1 == len(exc.errors())
    assert len(lines) - 1 >= 2
    for line in lines[1:]:
        assert line.startswith("  ")


def test_validation_error_uses_config_for_model_level():
    with pytest.raises(Exception) as excinfo:
        PipelineConfig.model_validate({"steps": "not-a-list"})
    rendered = render_known_error(excinfo.value)
    assert rendered is not None
    assert "invalid pipeline config:" in rendered.message


def test_yaml_error_reports_line_and_column():
    with pytest.raises(yaml.YAMLError) as excinfo:
        yaml.safe_load("steps: [unclosed\n")
    code, out = _render(excinfo.value)
    assert code == 1
    assert "invalid YAML at line" in out
    assert "column" in out


def test_file_not_found_uses_filename():
    exc = FileNotFoundError(2, "No such file or directory", "pipeline.yaml")
    rendered = render_known_error(exc)
    assert rendered == RenderedError("file not found: pipeline.yaml")


def test_file_not_found_without_filename_uses_message():
    exc = FileNotFoundError("Agent file not found: x")
    rendered = render_known_error(exc)
    assert rendered == RenderedError("Agent file not found: x")


def test_permission_error_uses_filename():
    exc = PermissionError(13, "Permission denied", "p.yaml")
    rendered = render_known_error(exc)
    assert rendered == RenderedError("permission denied: p.yaml")


def test_directory_error_says_not_a_file():
    exc = IsADirectoryError(21, "Is a directory", "p.yaml")
    rendered = render_known_error(exc)
    assert rendered == RenderedError("not a file: p.yaml")


@pytest.mark.parametrize("exc", [
    HostBoundaryError("engine installed in workspace"),
    SecretResolutionError("TEST_KEY environment variable is required"),
    SandboxError("sandbox could not start"),
    CompanionError("companion path is not a directory"),
    BackendError("container runtime unavailable"),
])
def test_known_typed_errors_keep_their_message(exc):
    rendered = render_known_error(exc)
    assert rendered is not None
    assert str(exc) in rendered.message
    assert rendered.hint is False


def test_backend_error_is_not_reported_as_an_internal_error():
    exc = BackendError("prepare failed: export was not materialised")
    assert render_known_error(exc) == RenderedError(
        "prepare failed: export was not materialised", hint=False)
    assert render_error(exc) == RenderedError(
        "prepare failed: export was not materialised", hint=False)


def test_plain_value_error_has_no_hint():
    rendered = render_known_error(ValueError("unknown route target 'nope'"))
    assert rendered == RenderedError("unknown route target 'nope'", hint=False)


def test_plain_runtime_error_has_hint():
    rendered = render_known_error(RuntimeError("loader returned no docs"))
    assert rendered is not None
    assert rendered.message == "loader returned no docs"
    assert rendered.hint is True


def test_unexpected_error_is_internal_error_with_hint():
    rendered = render_error(AttributeError("boom"))
    assert rendered.message == "internal error: AttributeError: boom"
    assert rendered.hint is True


def _raised():
    try:
        raise AttributeError("boom")
    except AttributeError as exc:
        return exc


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_traceback_opt_in(value):
    out = io.StringIO()
    report_error(_raised(), environ={TRACEBACK_ENV: value}, stream=out)
    assert "Traceback (most recent call last)" in out.getvalue()


@pytest.mark.parametrize("value", ["0", "false", "no", "off", ""])
def test_traceback_off_values(value):
    out = io.StringIO()
    report_error(_raised(), environ={TRACEBACK_ENV: value}, stream=out)
    assert "Traceback (most recent call last)" not in out.getvalue()


def test_traceback_unset_is_off():
    out = io.StringIO()
    report_error(_raised(), environ={}, stream=out)
    assert "Traceback (most recent call last)" not in out.getvalue()


def test_traceback_env_is_case_insensitive():
    assert traceback_requested({TRACEBACK_ENV: "TRUE"}) is True


def test_report_error_returns_one():
    code, _ = _render(ValueError("x"))
    assert code == 1


def test_hint_line_is_printed_for_unexpected_error():
    code, out = _render(AttributeError("boom"))
    assert code == 1
    assert TRACEBACK_HINT in out


def test_message_is_prefixed_once():
    code, out = _render(ValueError("bad config"))
    assert code == 1
    assert out.splitlines()[0] == "fabriek: bad config"
