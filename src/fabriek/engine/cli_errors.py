"""Render startup and configuration exceptions as one actionable CLI line.

The `cli.main` boundary calls `report_error` exactly once for anything that
escapes dispatch, so every CLI path shares this output contract. The full
Python traceback stays available behind `FABRIEK_TRACEBACK=1` for bug reports.
"""

from __future__ import annotations

import os
import sys
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TextIO

import yaml
from pydantic import ValidationError

from fabriek.core.backend import BackendError
from fabriek.core.execution.companions import CompanionError
from fabriek.engine.hostboundary import HostBoundaryError
from fabriek.core.execution.boundary import SandboxError
from fabriek.engine.secrets import SecretResolutionError

TRACEBACK_ENV = "FABRIEK_TRACEBACK"
TRACEBACK_HINT = f"set {TRACEBACK_ENV}=1 for the full traceback"

_OFF_VALUES = {"", "0", "false", "no", "off"}


@dataclass(frozen=True)
class RenderedError:
    message: str
    hint: bool = False


def traceback_requested(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return env.get(TRACEBACK_ENV, "").strip().lower() not in _OFF_VALUES


def _filename(exc: BaseException) -> str | None:
    filename = getattr(exc, "filename", None)
    return str(filename) if filename else None


def _render_validation_error(exc: ValidationError) -> RenderedError:
    lines = ["invalid pipeline config:"]
    for error in exc.errors():
        loc = ".".join(str(part) for part in error["loc"]) or "<config>"
        msg_lines = str(error["msg"]).splitlines() or [""]
        lines.append(f"  {loc}: {msg_lines[0]}")
        lines.extend(f"    {extra}" for extra in msg_lines[1:])
    return RenderedError("\n".join(lines))


def _render_yaml_error(exc: yaml.YAMLError) -> RenderedError:
    problem = getattr(exc, "problem", None) or str(exc).strip()
    mark = getattr(exc, "problem_mark", None)
    if mark is not None:
        return RenderedError(
            f"invalid YAML at line {mark.line + 1}, "
            f"column {mark.column + 1}: {problem}")
    return RenderedError(f"invalid YAML: {problem}")


def _render_path_error(exc: BaseException, prefix: str) -> RenderedError:
    filename = _filename(exc)
    if filename is not None:
        return RenderedError(f"{prefix}: {filename}")
    return RenderedError(str(exc))


def render_known_error(exc: BaseException) -> RenderedError | None:
    if isinstance(exc, ValidationError):
        return _render_validation_error(exc)
    if isinstance(exc, yaml.YAMLError):
        return _render_yaml_error(exc)
    if isinstance(exc, FileNotFoundError):
        return _render_path_error(exc, "file not found")
    if isinstance(exc, IsADirectoryError):
        return _render_path_error(exc, "not a file")
    if isinstance(exc, PermissionError):
        return _render_path_error(exc, "permission denied")
    if isinstance(exc, (HostBoundaryError, SecretResolutionError,
                        SandboxError, BackendError, CompanionError)):
        return RenderedError(str(exc))
    if isinstance(exc, ValueError):
        return RenderedError(str(exc))
    if type(exc) is RuntimeError:
        return RenderedError(str(exc), hint=True)
    if isinstance(exc, ImportError):
        return RenderedError(str(exc), hint=True)
    if isinstance(exc, OSError):
        return RenderedError(str(exc), hint=True)
    return None


def render_error(exc: BaseException) -> RenderedError:
    known = render_known_error(exc)
    if known is not None:
        return known
    return RenderedError(
        f"internal error: {type(exc).__name__}: {exc}", hint=True)


def report_error(exc: BaseException, *, environ=None, stream=None) -> int:
    rendered = render_error(exc)
    out: TextIO = sys.stderr if stream is None else stream
    first, *rest = rendered.message.split("\n")
    print(f"fabriek: {first}", file=out)
    for line in rest:
        print(line, file=out)
    if rendered.hint:
        print(TRACEBACK_HINT, file=out)
    if traceback_requested(environ):
        out.writelines(traceback.format_exception(
            type(exc), exc, exc.__traceback__))
    return 1
