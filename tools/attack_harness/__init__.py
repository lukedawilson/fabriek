"""Production attack harness for real-Docker C1/C2 boundary scenarios."""

from .cli import main
from .runner import HarnessRun, run_harness

__all__ = ["HarnessRun", "main", "run_harness"]
