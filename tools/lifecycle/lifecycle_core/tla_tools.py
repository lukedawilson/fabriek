"""Real adapters for TLA+ parsing, TLC, Apalache, and crosshair.

A missing external tool raises :class:`MissingToolError`. A model checker that
ran and found an error raises :class:`ModelCheckError`. No adapter reports a
pass that did not happen.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


TLC_DOWNLOAD_URL = "https://github.com/tlaplus/tlaplus/releases"
APALACHE_DOWNLOAD_URL = "https://github.com/apalache-mc/apalache/releases"


class MissingToolError(RuntimeError):
    """A required external tool is not installed."""


class ModelCheckError(RuntimeError):
    """The model checker ran and reported a violation or failure."""


@dataclass(frozen=True)
class ModelCheckResult:
    passed: bool
    states_generated: int
    distinct_states: int
    output: str


@dataclass(frozen=True)
class CrosshairResult:
    passed: bool
    output: str


def find_tlc_jar(root: Path | None = None) -> Path | None:
    candidates: list[Path] = []
    from_env = os.environ.get("TLA2TOOLS_JAR")
    if from_env:
        candidates.append(Path(from_env))
    if root is not None:
        candidates.extend(
            [
                root / ".tools" / "tla2tools.jar",
                root / "spec" / "tla2tools.jar",
            ]
        )
    candidates.append(Path.cwd() / ".tools" / "tla2tools.jar")
    candidates.append(Path.home() / ".cache" / "fabriek-lifecycle" / "tla2tools.jar")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def find_apalache(root: Path | None = None) -> Path | None:
    candidates: list[Path] = []
    from_env = os.environ.get("APALACHE_MC")
    if from_env:
        candidates.append(Path(from_env))
    if root is not None:
        candidates.extend(
            [
                root / ".tools" / "apalache" / "bin" / "apalache-mc",
                root / ".tools" / "apalache-mc",
            ]
        )
        candidates.extend(
            sorted(
                (root / ".tools").glob("apalache-*/bin/apalache-mc")
            )
        )
    which = shutil.which("apalache-mc")
    if which:
        candidates.append(Path(which))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def find_crosshair() -> Path | None:
    from_env = os.environ.get("CROSSHAIR_BIN")
    if from_env:
        candidate = Path(from_env)
        if candidate.is_file():
            return candidate
    beside_python = Path(sys.executable).with_name("crosshair")
    if beside_python.is_file():
        return beside_python
    which = shutil.which("crosshair")
    return Path(which) if which else None


class TlcAdapter:
    def __init__(
        self,
        jar_path: Path | None,
        *,
        java: str = "java",
        timeout: int = 180,
    ) -> None:
        self.jar_path = jar_path
        self.java = java
        self.timeout = timeout

    def check(
        self, tla_path: Path, config_path: Path
    ) -> ModelCheckResult:
        if self.jar_path is None or not Path(self.jar_path).is_file():
            raise MissingToolError(
                "TLC is not installed: tla2tools.jar was not found. "
                f"Download it from {TLC_DOWNLOAD_URL} and pass its path, "
                "or run tools/lifecycle/install_model_checkers.sh. "
                "The adapter will not fake a model-check pass."
            )
        command = [
            self.java,
            "-jar",
            str(Path(self.jar_path)),
            "-config",
            str(config_path),
            "-workers",
            "1",
            str(tla_path),
        ]
        try:
            completed = subprocess.run(
                command,
                cwd=Path(tla_path).parent,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as error:
            raise MissingToolError(
                f"TLC needs a Java runtime; {self.java!r} was not found: {error}"
            ) from error
        output = (completed.stdout or "") + (completed.stderr or "")
        states = _extract_int(r"(\d+) states generated", output)
        distinct = _extract_int(r"(\d+) distinct states found", output)
        passed = (
            completed.returncode == 0
            and "Model checking completed. No error has been found." in output
        )
        if not passed:
            raise ModelCheckError(
                "TLC reported a model-check failure for "
                f"{tla_path}:\n{output}"
            )
        return ModelCheckResult(
            passed=True,
            states_generated=states,
            distinct_states=distinct,
            output=output,
        )


class ApalacheAdapter:
    def __init__(
        self,
        binary_path: Path | None,
        *,
        timeout: int = 300,
        length: int = 20,
    ) -> None:
        self.binary_path = binary_path
        self.timeout = timeout
        self.length = length

    def check(
        self, tla_path: Path, config_path: Path
    ) -> ModelCheckResult:
        if self.binary_path is None or not Path(self.binary_path).is_file():
            raise MissingToolError(
                "Apalache is not installed: apalache-mc was not found. "
                f"Download it from {APALACHE_DOWNLOAD_URL} and pass its path, "
                "or run tools/lifecycle/install_model_checkers.sh. "
                "The adapter will not fake a model-check pass."
            )
        command = [
            str(self.binary_path),
            "check",
            f"--config={config_path}",
            f"--length={self.length}",
            str(tla_path),
        ]
        try:
            completed = subprocess.run(
                command,
                cwd=Path(tla_path).parent,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as error:
            raise MissingToolError(
                "Apalache needs a Java runtime on PATH: "
                f"{error}"
            ) from error
        output = (completed.stdout or "") + (completed.stderr or "")
        passed = (
            completed.returncode == 0
            and (
                "Checker reports no error" in output
                or "No error" in output
            )
        )
        if not passed:
            raise ModelCheckError(
                "Apalache reported a model-check failure for "
                f"{tla_path}:\n{output}"
            )
        return ModelCheckResult(
            passed=True,
            states_generated=_max_int(r"State (\d+):", output),
            distinct_states=0,
            output=output,
        )


class TlapyAdapter:
    """The tlapy adapter is deliberately strict about a real parser."""

    def parse(self, tla_path: Path) -> object:
        try:
            import tlapy  # type: ignore[import-not-found]
        except ImportError as error:
            raise MissingToolError(
                "tlapy is not installed. The PyPI release 0.0.0 is an empty "
                "placeholder package with no parser; install a real tlapy "
                "parser before using this adapter. The lifecycle tooling will "
                "not fake TLA+ parsing."
            ) from error
        parser = getattr(tlapy, "parse", None)
        if parser is None:
            raise MissingToolError(
                "the installed tlapy package is the PyPI 0.0.0 placeholder "
                "and exposes no parse() API; a real tlapy parser is required. "
                "The lifecycle tooling will not fake TLA+ parsing."
            )
        return parser(Path(tla_path).read_text(encoding="utf-8"))


class CrosshairAdapter:
    def __init__(self, binary_path: Path | None, *, timeout: int = 120) -> None:
        self.binary_path = binary_path
        self.timeout = timeout

    def check(self, module_function: str) -> CrosshairResult:
        if self.binary_path is None or not Path(self.binary_path).is_file():
            raise MissingToolError(
                "crosshair is not installed: the crosshair executable was not "
                "found. Install the crosshair-tool dependency in "
                "tools/lifecycle/pyproject.toml."
            )
        command = [str(self.binary_path), "check", module_function]
        completed = subprocess.run(
            command,
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=self.timeout,
            check=False,
        )
        output = (completed.stdout or "") + (completed.stderr or "")
        passed = completed.returncode == 0
        return CrosshairResult(passed=passed, output=output)


def _extract_int(pattern: str, output: str) -> int:
    match = re.search(pattern, output)
    return int(match.group(1)) if match else 0


def _max_int(pattern: str, output: str) -> int:
    values = [int(match) for match in re.findall(pattern, output)]
    return max(values) if values else 0
