"""``fabriek doctor``: host-side onboarding gate.

Prints one actionable line per non-pass check, hard failures first. Exit 1
iff at least one hard check fails; warnings never fail the run. When a newer
release exists, prints one informational line that never affects the exit
code.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
from dataclasses import asdict
from pathlib import Path

from fabriek.core.config import load_config
from fabriek.core.profiles import (
    ProfileError,
    load_profile,
    parse_version,
    resolve_profile_ref,
)

from .checks import Check, HostProbes, collect_checks

__all__ = ["run_doctor"]


def _installed_version() -> str | None:
    try:
        return importlib.metadata.version("fabriek")
    except importlib.metadata.PackageNotFoundError:
        return None


def _print_release_notice(installed: str | None,
                          probes: HostProbes) -> None:
    if not installed:
        return
    latest = probes.latest_release()
    if latest is None:
        return
    try:
        behind = parse_version(installed) < parse_version(latest)
    except ProfileError:
        return
    if behind:
        print(f"info: a newer fabriek release is available: {latest} "
              f"(installed {installed}); run fabriek upgrade")


def _print_failures(checks: list[Check]) -> None:
    failures = [check for check in checks if not check.ok]
    for severity in ("hard", "warn", "action"):
        for check in failures:
            if check.severity != severity:
                continue
            print(f"{severity.upper()}: {check.name}: {check.message}")
            if check.fix_text:
                print(f"  fix: {check.fix_text}")


def _run_fixes(checks: list[Check], probes: HostProbes) -> None:
    for check in checks:
        if check.ok or not check.fix_safe or not check.fix_cmd:
            continue
        print(f"fixing: {check.fix_cmd}")
        code = probes.run_fix(check.fix_cmd)
        print(f"  fix result: exit {code}")


def _doctor_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek doctor",
        description="Probe this host and repo for onboarding prerequisites.")
    parser.add_argument("--fast", action="store_true",
                        help="skip checks needing more than one quick network "
                             "round trip")
    parser.add_argument("--json", action="store_true",
                        help="emit machine-readable JSON results")
    parser.add_argument("--fix", action="store_true",
                        help="run the safe, reversible fixes after printing")
    return parser


def run_doctor(argv: list[str], *, workspace: Path | None = None,
               probes: HostProbes | None = None,
               installed: str | None = None) -> int:
    args = _doctor_parser().parse_args(argv)

    root = Path(workspace or Path.cwd()).resolve()
    probes = probes or HostProbes()
    if installed is None:
        installed = _installed_version()

    pipeline = None
    profile = None
    extra: list[Check] = []
    pipeline_path = root / "fabriek" / "pipeline.yaml"
    if pipeline_path.is_file():
        try:
            pipeline = load_config(pipeline_path)
        except Exception as exc:
            extra.append(Check("pipeline", "hard", False, str(exc),
                               "fix the pipeline config"))
        if pipeline is not None and pipeline.profile and installed:
            try:
                reference = resolve_profile_ref(
                    pipeline_path.parent, pipeline.profile)
                profile = load_profile(reference, installed)
            except ProfileError as exc:
                extra.append(Check("profile", "hard", False, str(exc),
                                   "upgrade the engine or fix the profile"))

    checks = collect_checks(profile, pipeline, installed or "", args.fast,
                            workspace=root, probes=probes) + extra

    if args.json:
        print(json.dumps([asdict(check) for check in checks]))
    else:
        _print_failures(checks)
        _print_release_notice(installed, probes)
        if args.fix:
            _run_fixes(checks, probes)
    return 1 if any(
        check.severity == "hard" and not check.ok for check in checks) else 0
