#!/usr/bin/env python3
"""Entry point for the Fabriek Kata worker image.

The worker runs the stock Fabriek engine beside a private Docker daemon inside
one Kata pod. This script starts dockerd on a loop-mounted ext4 data disk,
optionally clones the run repository at a pinned commit, runs the requested
command, and optionally pushes the result branch.
"""

from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

DEFAULT_WORKSPACE = "/workspace"
DEFAULT_DOCKER_DISK_IMAGE = Path("/var/lib/docker.ext4")
DEFAULT_DOCKER_DISK_SIZE = "30G"
DEFAULT_DOCKER_READY_TIMEOUT = 120
DEFAULT_GIT_NAME = "fabriek-worker"
DEFAULT_GIT_EMAIL = "fabriek-worker@localhost"
TERMINATE_GRACE_SECONDS = 10.0
KILL_WAIT_SECONDS = 5.0

DOCKER_DATA_ROOT = Path("/var/lib/docker")
DOCKER_SOCKET_HOST = "unix:///var/run/docker.sock"
DOCKER_LOG_PATH = Path("/var/log/dockerd.log")

DOCKER_DISK_SIZE_ENV = "FABRIEK_WORKER_DOCKER_DISK_SIZE"
DOCKER_DISK_IMAGE_ENV = "FABRIEK_WORKER_DOCKER_DISK_IMAGE"
DOCKER_READY_TIMEOUT_ENV = "FABRIEK_WORKER_DOCKER_READY_TIMEOUT"
WORKSPACE_ENV = "FABRIEK_WORKER_WORKSPACE"
REPO_URL_ENV = "FABRIEK_WORKER_REPO_URL"
BASE_SHA_ENV = "FABRIEK_WORKER_BASE_SHA"
BRANCH_ENV = "FABRIEK_WORKER_BRANCH"
PUSH_ENV = "FABRIEK_WORKER_PUSH"
GIT_TOKEN_ENV = "FABRIEK_WORKER_GIT_TOKEN"
GIT_USERNAME_ENV = "FABRIEK_WORKER_GIT_USERNAME"
GIT_NAME_ENV = "FABRIEK_WORKER_GIT_NAME"
GIT_EMAIL_ENV = "FABRIEK_WORKER_GIT_EMAIL"

_DISK_SIZE_RE = re.compile(r"^[1-9][0-9]*[KMGTP]?$")
_ASKPASS_SCRIPT = """#!/bin/sh
case "$1" in
  *Username*) printf '%s\\n' "${FABRIEK_WORKER_GIT_USERNAME:-x-access-token}" ;;
  *Password*) printf '%s\\n' "$FABRIEK_WORKER_GIT_TOKEN" ;;
  *) printf '\\n' ;;
esac
"""


class WorkerError(RuntimeError):
    """A loud worker setup failure."""


def _log(message: str) -> None:
    print(f"[worker] {message}", file=sys.stderr, flush=True)


def command_argv(argv: Sequence[str]) -> list[str]:
    """Return the command to run. With no arguments, run a standalone fabriek
    pipeline without the live-view keepalive. An argument list starting with a
    flag is forwarded to fabriek; anything else is treated as a full command.
    """
    args = list(argv)
    if not args:
        return ["fabriek", "--no-viz"]
    if args[0].startswith("-"):
        return ["fabriek", *args]
    return args


def dockerd_command() -> list[str]:
    """The private daemon argv: unix socket only, overlay2 explicitly."""
    return [
        "dockerd",
        "--host", DOCKER_SOCKET_HOST,
        "--storage-driver", "overlay2",
    ]


def docker_disk_commands(disk_image: Path, size: str) -> list[list[str]]:
    """Commands that create and loop-mount the ext4 Docker data disk."""
    if not _DISK_SIZE_RE.fullmatch(size):
        raise WorkerError(
            f"invalid Docker disk size {size!r}; use an integer with an "
            "optional K, M, G, T or P suffix (for example 30G)")
    return [
        ["truncate", "-s", size, str(disk_image)],
        ["mkfs.ext4", "-q", "-F", str(disk_image)],
        ["mount", "-o", "loop", str(disk_image), str(DOCKER_DATA_ROOT)],
    ]


def _run(argv: Sequence[str], *, cwd: Path | None = None,
         env: Mapping[str, str] | None = None,
         check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        list(argv), cwd=str(cwd) if cwd is not None else None,
        env=dict(env) if env is not None else None,
        text=True, capture_output=True)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        command = shlex.join(list(argv))
        raise WorkerError(
            f"command failed (exit {result.returncode}): {command}"
            + (f"\n{detail[-4000:]}" if detail else ""))
    return result


def _mount_docker_disk(env: Mapping[str, str]) -> None:
    if os.path.ismount(DOCKER_DATA_ROOT):
        _log(f"{DOCKER_DATA_ROOT} is already mounted")
        return
    disk_image = Path(env.get(DOCKER_DISK_IMAGE_ENV)
                      or DEFAULT_DOCKER_DISK_IMAGE)
    size = env.get(DOCKER_DISK_SIZE_ENV) or DEFAULT_DOCKER_DISK_SIZE
    commands = docker_disk_commands(disk_image, size)
    DOCKER_DATA_ROOT.mkdir(parents=True, exist_ok=True)
    # A restarted container may find the filesystem already created.
    if disk_image.exists():
        commands = commands[2:]
    else:
        disk_image.parent.mkdir(parents=True, exist_ok=True)
    for argv in commands:
        _run(argv)


def _positive_timeout(env: Mapping[str, str]) -> int:
    raw = env.get(DOCKER_READY_TIMEOUT_ENV)
    if raw is None or raw == "":
        return DEFAULT_DOCKER_READY_TIMEOUT
    try:
        value = int(raw)
    except ValueError as exc:
        raise WorkerError(
            f"{DOCKER_READY_TIMEOUT_ENV} must be a positive integer, "
            f"got {raw!r}") from exc
    if value <= 0:
        raise WorkerError(
            f"{DOCKER_READY_TIMEOUT_ENV} must be a positive integer, "
            f"got {raw!r}")
    return value


def _log_tail(handle) -> str:
    try:
        handle.flush()
        data = DOCKER_LOG_PATH.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return data[-4000:].strip()


def _probe_docker(deadline: float) -> subprocess.CompletedProcess[str] | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    try:
        return subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            text=True, capture_output=True, timeout=remaining)
    except subprocess.TimeoutExpired:
        return None


def _start_dockerd(env: Mapping[str, str]):
    timeout = _positive_timeout(env)
    DOCKER_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log = open(DOCKER_LOG_PATH, "wb")
    process = subprocess.Popen(
        dockerd_command(), stdout=log, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise WorkerError(
                    f"dockerd exited before becoming ready "
                    f"(exit {process.returncode})\n{_log_tail(log)}")
            probe = _probe_docker(deadline)
            if probe is not None and probe.returncode == 0:
                version = probe.stdout.strip()
                _log(f"dockerd ready ({version})")
                return process, log
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
    except BaseException:
        _stop_dockerd(process, log)
        raise
    detail = _log_tail(log)
    _stop_dockerd(process, log)
    raise WorkerError(
        f"dockerd did not become ready within {timeout}s"
        + (f"\n{detail}" if detail else ""))


def _stop_dockerd(process: subprocess.Popen | None, log) -> None:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    if log is not None:
        log.close()


def _spawn_command(argv: Sequence[str], workspace: Path,
                   env: Mapping[str, str]) -> subprocess.Popen:
    """Run the command in its own process group so signals and shutdown can
    reach shell descendants, not only the immediate wrapper."""
    return subprocess.Popen(
        list(argv), cwd=str(workspace), env=dict(env), start_new_session=True)


def _signal_process_group(pgid: int, signum: int) -> bool:
    try:
        os.killpg(pgid, signum)
        return True
    except ProcessLookupError:
        return False
    except PermissionError as exc:
        _log(f"cannot signal process group {pgid}: {exc}")
        return False


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _forward_signal(process: subprocess.Popen | None, signum: int) -> None:
    """Forward to the running command group; once the command is gone, leave
    through main's finally block instead of swallowing the signal."""
    if process is not None and process.poll() is None:
        _signal_process_group(process.pid, signum)
        return
    raise SystemExit(128 + signum)


def _stop_process_group(
        process: subprocess.Popen, *,
        grace: float = TERMINATE_GRACE_SECONDS,
        kill_wait: float = KILL_WAIT_SECONDS) -> None:
    """Stop every process in the command's process group, even when the
    immediate child has already exited and left descendants behind."""
    pgid = process.pid
    if process.poll() is not None and not _group_alive(pgid):
        return
    _signal_process_group(pgid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if process.poll() is not None and not _group_alive(pgid):
            return
        time.sleep(0.05)
    if _group_alive(pgid):
        _signal_process_group(pgid, signal.SIGKILL)
    deadline = time.monotonic() + kill_wait
    while time.monotonic() < deadline:
        if process.poll() is not None and not _group_alive(pgid):
            return
        time.sleep(0.05)


def prepare_git_env(
        env: Mapping[str, str],
        *,
        askpass_dir: Path | None = None) -> tuple[dict[str, str], Path | None]:
    """Return a child environment that authenticates git over HTTPS without
    putting the token in an argument or on disk."""
    child = dict(env)
    child["GIT_TERMINAL_PROMPT"] = "0"
    token = child.get(GIT_TOKEN_ENV, "")
    if not token:
        return child, None
    directory = askpass_dir if askpass_dir is not None else Path(
        tempfile.gettempdir())
    directory.mkdir(parents=True, exist_ok=True)
    askpass = directory / f"fabriek-worker-askpass-{os.getpid()}.sh"
    askpass.write_text(_ASKPASS_SCRIPT, encoding="utf-8")
    askpass.chmod(0o700)
    child["GIT_ASKPASS"] = str(askpass)
    return child, askpass


def _require_loop_branch(branch: str) -> None:
    """The stock CLI runs in place only on a loop/ branch; other branches
    would fan out into another worktree and leave this checkout untouched."""
    if not branch.startswith("loop/"):
        raise WorkerError(
            f"{BRANCH_ENV} must start with 'loop/' so fabriek runs in place "
            f"in this checkout; got {branch!r}")


def prepare_repository(
        workspace: Path,
        env: Mapping[str, str],
        *,
        askpass_dir: Path | None = None) -> None:
    """Create an empty workspace or clone and check out the run branch."""
    workspace = Path(workspace)
    repo_url = env.get(REPO_URL_ENV, "").strip()
    if not repo_url:
        workspace.mkdir(parents=True, exist_ok=True)
        return
    base_sha = env.get(BASE_SHA_ENV, "").strip()
    branch = env.get(BRANCH_ENV, "").strip()
    if not base_sha:
        raise WorkerError(
            f"{BASE_SHA_ENV} is required when {REPO_URL_ENV} is set")
    if not branch:
        raise WorkerError(
            f"{BRANCH_ENV} is required when {REPO_URL_ENV} is set")
    _require_loop_branch(branch)
    if workspace.exists() and any(workspace.iterdir()):
        raise WorkerError(
            f"workspace {workspace} must be empty before cloning")
    workspace.parent.mkdir(parents=True, exist_ok=True)
    child_env, _ = prepare_git_env(env, askpass_dir=askpass_dir)
    _run(["git", "clone", "--no-checkout", repo_url, str(workspace)],
         env=child_env)
    _run(["git", "-C", str(workspace), "check-ref-format", "--branch", branch],
         env=child_env)
    present = _run(
        ["git", "-C", str(workspace), "cat-file", "-e", f"{base_sha}^{{commit}}"],
        env=child_env, check=False)
    if present.returncode == 0:
        checkout_ref = base_sha
    else:
        _run(["git", "-C", str(workspace), "fetch", "origin", base_sha],
             env=child_env)
        checkout_ref = "FETCH_HEAD"
    _run(["git", "-C", str(workspace), "checkout", "--force", "-B", branch,
          checkout_ref], env=child_env)
    _run(["git", "-C", str(workspace), "config", "user.name",
          env.get(GIT_NAME_ENV, DEFAULT_GIT_NAME)], env=child_env)
    _run(["git", "-C", str(workspace), "config", "user.email",
          env.get(GIT_EMAIL_ENV, DEFAULT_GIT_EMAIL)], env=child_env)
    _log(f"checked out {branch} at {base_sha}")


def push_branch(
        workspace: Path,
        branch: str,
        env: Mapping[str, str],
        *,
        askpass_dir: Path | None = None) -> None:
    """Push the workspace HEAD to origin/<branch>."""
    if not branch:
        raise WorkerError(f"{BRANCH_ENV} is required to push the result branch")
    _require_loop_branch(branch)
    child_env, _ = prepare_git_env(env, askpass_dir=askpass_dir)
    _run(["git", "-C", str(workspace), "check-ref-format", "--branch", branch],
         env=child_env)
    _run(["git", "-C", str(workspace), "push", "--porcelain", "origin",
          f"HEAD:refs/heads/{branch}"], env=child_env)
    _log(f"pushed branch {branch}")


def main(argv: Sequence[str] | None = None,
         env: Mapping[str, str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    child_env = dict(os.environ if env is None else env)
    workspace = Path(child_env.get(WORKSPACE_ENV) or DEFAULT_WORKSPACE)
    dockerd = None
    log = None
    child = None
    previous_handlers = {}
    try:
        _mount_docker_disk(child_env)
        dockerd, log = _start_dockerd(child_env)
        prepare_repository(workspace, child_env)
        argv_final = command_argv(args)
        _log(f"running: {shlex.join(argv_final)}")
        child = _spawn_command(argv_final, workspace, child_env)

        def forward(signum, _frame) -> None:
            _forward_signal(child, signum)

        previous_handlers = {
            signal.SIGTERM: signal.signal(signal.SIGTERM, forward),
            signal.SIGINT: signal.signal(signal.SIGINT, forward),
        }
        status = child.wait()
        if status < 0:
            status = 128 - status
        _log(f"command exited with status {status}")
        if status == 0 and child_env.get(PUSH_ENV) == "1":
            push_branch(workspace, child_env.get(BRANCH_ENV, "").strip(),
                        child_env)
        return status
    except WorkerError as exc:
        _log(str(exc))
        return 1
    finally:
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
        if child is not None:
            _stop_process_group(child)
        _stop_dockerd(dockerd, log)


if __name__ == "__main__":
    raise SystemExit(main())
