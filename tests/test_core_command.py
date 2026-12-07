"""Shared command-runner seam: the real subprocess behavior."""

from __future__ import annotations

import subprocess
import sys

import pytest

from fabriek.core.execution.command import (
    CmdResult,
    SubprocessRunner,
    _default_runner,
)


def test_real_runner_returns_exit_code_and_streams():
    result = SubprocessRunner().run(
        [sys.executable, "-c", "print('ok')"], timeout=30)
    assert isinstance(result, CmdResult)
    assert result.exit_code == 0
    assert result.stdout == "ok\n"
    assert result.stderr == ""


def test_missing_executable_returns_127():
    result = SubprocessRunner().run(
        ["fabriek-no-such-executable-xyz"], timeout=30)
    assert result.exit_code == 127
    assert result.stdout == ""


def test_timeout_returns_none_and_does_not_raise():
    result = SubprocessRunner().run(
        [sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.05)
    assert result.exit_code is None


def test_check_true_propagates_a_nonzero_exit():
    with pytest.raises(subprocess.CalledProcessError):
        SubprocessRunner().run(
            [sys.executable, "-c", "import sys; sys.exit(3)"],
            timeout=30, check=True)


def test_default_runner_is_the_subprocess_runner():
    assert isinstance(_default_runner, SubprocessRunner)
