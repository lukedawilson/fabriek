"""Command line entry point for the Strix attack tool."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import runner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.strix_attack",
        description=(
            "Run the pinned Strix assessment against the current fabriek "
            "checkout in an isolated local sandbox."
        ),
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
        "--strix-python",
        default=sys.executable,
        help="Python interpreter with strix-agent installed (default: current).",
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=runner.DEFAULT_MAX_TURNS,
        help="Maximum turns per Strix agent.",
    )
    parser.add_argument(
        "--max-budget",
        type=float,
        default=runner.DEFAULT_MAX_BUDGET,
        help="Strix-estimated spend cap in USD.",
    )
    parser.add_argument(
        "--uv",
        default="uv",
        help="uv executable used to export runtime requirements and build the "
        "derived sandbox image.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=runner.DEFAULT_TIMEOUT_SECONDS,
        help="Outer Strix run timeout in seconds.",
    )
    parser.add_argument(
        "--per-call-timeout",
        type=float,
        default=runner.DEFAULT_PER_CALL_TIMEOUT_SECONDS,
        help="Per-LLM-call timeout in seconds.",
    )
    parser.add_argument(
        "--build-timeout",
        type=float,
        default=runner.DEFAULT_BUILD_TIMEOUT_SECONDS,
        help="Image build/preflight timeout in seconds.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        run = runner.run_strix_assessment(
            output_dir=Path(args.output_dir) if args.output_dir else None,
            strix_python=args.strix_python,
            uv_bin=args.uv,
            max_turns=args.max_turns,
            max_budget=args.max_budget,
            timeout=args.timeout,
            per_call_timeout=args.per_call_timeout,
            build_timeout=args.build_timeout,
        )
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(run.document.get("findings", {}), sort_keys=True))
    print(f"output_dir: {run.output_dir}")
    print(f"results_json: {run.results_json}")
    print(f"results_md: {run.results_md}")
    print(f"exit_code: {run.exit_code}")
    return run.exit_code
