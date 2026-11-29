"""``fabriek upgrade``: install the latest engine and sync the pin.

Installs the latest release with pipx and rewrites
``fabriek/.engine-version`` to the installed version, so the host
install and the committed pin converge in one action.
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
        description="Install the latest engine release and rewrite the "
                    "project pin.")
    return parser


def run_upgrade(argv: list[str], *, workspace: Path | None = None,
                env: dict | None = None) -> int:
    _upgrade_parser().parse_args(argv)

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
    result = subprocess.run(
        [pipx, "install", "--force", "--pip-args=--pre", "fabriek"],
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
    version = tokens[-1] if tokens else ""
    try:
        parse_version(version)
    except ProfileError:
        print("error: unreadable version from --version output: "
              f"{version_result.stdout.strip()!r}", file=sys.stderr)
        return 1

    out = root / "fabriek"
    out.mkdir(parents=True, exist_ok=True)
    (out / ".engine-version").write_text(version + "\n", encoding="utf-8")
    print(f"upgraded fabriek to {version}; .engine-version updated")
    return 0
