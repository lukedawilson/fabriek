"""``fabriek upgrade``: install an engine release and sync the pin.

Installs the latest release with pipx, or an exact version when one is
named, then rewrites ``fabriek/.engine-version`` to the installed version,
so the host install and the committed pin converge in one action.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from fabriek.core.profiles import ProfileError, parse_version

__all__ = ["run_upgrade"]


def _resolve(name: str, env: dict | None) -> str | None:
    if env is not None:
        return shutil.which(name, path=env.get("PATH", ""))
    return shutil.which(name)


def _upgrade_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek upgrade",
        description="Install the latest release or a named version; "
                    "rewrite the pin.")
    parser.add_argument(
        "version", nargs="?", metavar="VERSION",
        help="engine version to install (default: latest release)")
    return parser


def run_upgrade(argv: list[str], *, workspace: Path | None = None,
                env: dict | None = None) -> int:
    args = _upgrade_parser().parse_args(argv)

    requested = None
    if args.version is not None:
        try:
            requested = parse_version(args.version)
        except ProfileError:
            print(f'error: unparseable version "{args.version}"; expected '
                  "X.Y.Z or X.Y.Z[a|b|rcN]", file=sys.stderr)
            return 1

    root = Path(workspace or Path.cwd()).resolve()
    pipx = _resolve("pipx", env)
    if pipx is None:
        print("error: pipx is not on PATH; the engine install must be "
              "pipx-managed", file=sys.stderr)
        return 1

    # --pre is required: the release process yanks superseded releases, and
    # the current latest (1.0.0b1) is a pre-release, so a plain install has
    # no satisfiable version. pipx translates --pre on both backends (pip and
    # uv); dropping it here breaks upgrade until a stable release ships.
    requirement = "fabriek" if args.version is None else (
        f"fabriek=={args.version}")
    result = subprocess.run(
        [pipx, "install", "--force", "--pip-args=--pre", requirement],
        capture_output=True, text=True, check=False, env=env)
    if result.returncode != 0:
        detail = (result.stderr or "unknown error").strip()
        print(f"error: pipx install failed: {detail}", file=sys.stderr)
        return 1

    cli = _resolve("fabriek", env)
    if cli is None:
        print("error: fabriek is not on PATH", file=sys.stderr)
        return 1
    version_result = subprocess.run(
        [cli, "--version"], capture_output=True, text=True,
        check=False, env=env)
    if version_result.returncode != 0:
        detail = (version_result.stderr or "unknown error").strip()
        print(f"error: could not read the installed version: {detail}",
              file=sys.stderr)
        return 1

    tokens = version_result.stdout.split()
    installed_version = tokens[-1] if tokens else ""
    try:
        installed = parse_version(installed_version)
    except ProfileError:
        print("error: unreadable version from --version output: "
              f"{version_result.stdout.strip()!r}", file=sys.stderr)
        return 1

    if requested is not None and installed != requested:
        print(f"error: requested fabriek {args.version} but pipx installed "
              f"{installed_version}; .engine-version not written",
              file=sys.stderr)
        return 1

    out = root / "fabriek"
    out.mkdir(parents=True, exist_ok=True)
    (out / ".engine-version").write_text(installed_version + "\n",
                                        encoding="utf-8")
    print(f"upgraded fabriek to {installed_version}; .engine-version updated")
    return 0
