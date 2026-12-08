"""Local high-volume runner for the unit-15 adversarial validation suite.

The default CI run uses the suite's own environment defaults. This runner sets
higher example and lock-round counts before launching pytest; it registers no
global Hypothesis profile.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

_TARGETS = (
    "tests/test_unit15_adversarial_teardown.py",
    "tests/test_unit15_adversarial_lock.py",
    "tests/test_unit15_adversarial_export_graphs.py",
    "tests/test_unit15_adversarial_cancellation.py",
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--examples", type=int, default=500)
    parser.add_argument("--stateful-steps", type=int, default=50)
    parser.add_argument("--lock-rounds", type=int, default=50)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument(
        "--ceiling", type=float, default=0.0,
        help="wall-clock ceiling in seconds; 0 (default) disables it")
    args = parser.parse_args(argv)
    env = dict(os.environ)
    env["FABRIEK_ADVERSARIAL_EXAMPLES"] = str(args.examples)
    env["FABRIEK_ADVERSARIAL_STATEFUL_STEPS"] = str(args.stateful_steps)
    env["FABRIEK_ADVERSARIAL_LOCK_ROUNDS"] = str(args.lock_rounds)
    command = [sys.executable, "-m", "pytest", *_TARGETS, "-q"]
    if args.seed is not None:
        command.extend(["--hypothesis-seed", str(args.seed)])
    started = time.monotonic()
    timeout = args.ceiling if args.ceiling > 0 else None
    try:
        completed = subprocess.run(
            command, env=env, cwd=str(Path(__file__).resolve().parents[1]),
            timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        print(f"adversarial run exceeded {args.ceiling:.0f}s",
              file=sys.stderr)
        return 1
    elapsed = time.monotonic() - started
    print(f"adversarial examples={args.examples} "
          f"stateful_steps={args.stateful_steps} "
          f"lock_rounds={args.lock_rounds} wall={elapsed:.1f}s")
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
