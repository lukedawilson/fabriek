"""Command line entry point for the production attack harness."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .runner import run_harness
from .scenarios import scenario_ids


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.attack_harness",
        description=(
            "Run deterministic real-Docker C1/C2 attack scenarios against the "
            "current checkout and report host-boundary violations."
        ),
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python interpreter used for engine and helper subprocesses "
        "(default: the current interpreter)",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help=(
            "Directory for results.json, results.md, and artifacts; must be "
            "outside the repository checkout. Defaults to a fresh OS temporary "
            "directory."
        ),
    )
    parser.add_argument(
        "--scenario",
        action="append",
        choices=scenario_ids(),
        default=None,
        help=(
            "Scenario to run; repeat to select several (default: all "
            "scenarios in registry order)"
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        run = run_harness(
            python=args.python,
            output_dir=Path(args.output_dir) if args.output_dir else None,
            scenario_ids=args.scenario,
        )
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(run.document["summary"], sort_keys=True))
    print(f"output_dir: {run.output_dir}")
    print(f"results_json: {run.results_json}")
    print(f"results_md: {run.results_md}")
    print(f"exit_code: {run.exit_code}")
    return run.exit_code
