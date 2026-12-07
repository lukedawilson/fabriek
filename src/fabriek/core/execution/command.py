"""Shared command-runner seam (H12).

One implementation of the host-side subprocess runner, used by the container
backend and by the workspace-policy builder. Tests inject ``CommandRunner``
implementations; production uses ``_default_runner``.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class CmdResult:
    exit_code: int | None
    stdout: str
    stderr: str


class CommandRunner(Protocol):
    def run(self, argv: list[str], *, timeout: float | None,
            check: bool = False, input: str | None = None) -> CmdResult: ...


def _run_subprocess(argv: list[str], *, timeout: float | None = None,
                    check: bool = False, input: str | None = None) -> CmdResult:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, check=check, input=input)
        return CmdResult(exit_code=proc.returncode, stdout=proc.stdout,
                         stderr=proc.stderr)
    except subprocess.TimeoutExpired as e:
        return CmdResult(exit_code=None, stdout=e.stdout or "", stderr=e.stderr or "")
    except FileNotFoundError as e:
        return CmdResult(exit_code=127, stdout="", stderr=str(e))


class SubprocessRunner:
    """The real subprocess-based runner (the default)."""

    def run(self, argv: list[str], *, timeout: float | None = None,
            check: bool = False, input: str | None = None) -> CmdResult:
        return _run_subprocess(argv, timeout=timeout, check=check, input=input)


_default_runner = SubprocessRunner()
