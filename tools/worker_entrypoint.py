#!/usr/bin/env python3
"""Entry point for the Fabriek Kata worker image.

The worker runs the stock Fabriek engine beside a private Docker daemon inside
one Kata pod. This script starts dockerd on a loop-mounted ext4 data disk,
optionally clones the run repository at a pinned commit, runs the requested
command, and optionally pushes the result branch.
"""

from __future__ import annotations

import grp
import ipaddress
import os
import pwd
import re
import shlex
import signal
import socket
import stat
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

RUNNER_USER = "fabriek"
RUNNER_HOME = "/home/fabriek"
DOCKER_GROUP = "docker"
CGROUP_ROOT = Path("/sys/fs/cgroup")
PROC_ROOT = Path("/proc")
LOOP_DEVICE_COUNT = 8
METADATA_DESTINATION = "169.254.169.254/32"

DOCKER_DATA_ROOT = Path("/var/lib/docker")
DOCKER_SOCKET_HOST = "unix:///var/run/docker.sock"
DOCKER_HOST_ENV = "DOCKER_HOST"
DOCKER_CONTEXT_ENV = "DOCKER_CONTEXT"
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
BLOCKED_CIDRS_ENV = "FABRIEK_WORKER_BLOCKED_CIDRS"
KUBERNETES_SERVICE_HOST_ENV = "KUBERNETES_SERVICE_HOST"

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


def _pin_docker_environment(env: Mapping[str, str]) -> dict[str, str]:
    """Force Docker clients to use the local daemon socket and reject
    conflicting daemon selection inherited by the pod."""
    child = dict(env)
    context = child.pop(DOCKER_CONTEXT_ENV, "")
    if context:
        raise WorkerError(
            f"{DOCKER_CONTEXT_ENV} is not supported in the worker; "
            "docker must use the local daemon")
    host = child.get(DOCKER_HOST_ENV, "")
    if host and host != DOCKER_SOCKET_HOST:
        raise WorkerError(
            f"{DOCKER_HOST_ENV}={host!r} conflicts with the worker's local "
            f"daemon at {DOCKER_SOCKET_HOST}")
    child[DOCKER_HOST_ENV] = DOCKER_SOCKET_HOST
    return child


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


def loop_device_specs() -> list[tuple[Path, int, int, int]]:
    """The loop-control and loop block device nodes the Kata guest may lack."""
    specs = [(Path("/dev/loop-control"), stat.S_IFCHR | 0o600, 10, 237)]
    specs.extend(
        (Path(f"/dev/loop{index}"), stat.S_IFBLK | 0o600, 7, index)
        for index in range(LOOP_DEVICE_COUNT))
    return specs


def _ensure_loop_devices() -> None:
    Path("/dev").mkdir(parents=True, exist_ok=True)
    for path, mode, major, minor in loop_device_specs():
        if path.exists():
            continue
        try:
            os.mknod(path, mode, os.makedev(major, minor))
        except FileExistsError:
            continue
        except OSError as exc:
            raise WorkerError(f"cannot create loop device {path}: {exc}") from exc


def _init_cgroups(cgroup_root: Path = CGROUP_ROOT) -> None:
    """Move processes into an init cgroup before enabling controllers, so
    runc can create child cgroups under the root without the no-internal-
    process error."""
    controllers_file = cgroup_root / "cgroup.controllers"
    if not controllers_file.is_file():
        raise WorkerError(f"cgroup v2 controllers are missing at {controllers_file}")
    controllers = controllers_file.read_text(encoding="utf-8").split()
    if not controllers:
        raise WorkerError(f"no cgroup v2 controllers are available at {controllers_file}")
    init_cgroup = cgroup_root / "init"
    init_cgroup.mkdir(parents=True, exist_ok=True)
    procs_file = cgroup_root / "cgroup.procs"
    try:
        pids = procs_file.read_text(encoding="utf-8").split()
    except OSError as exc:
        raise WorkerError(f"cannot read {procs_file}: {exc}") from exc
    target = init_cgroup / "cgroup.procs"
    for pid in pids:
        try:
            target.write_text(f"{pid}\n", encoding="utf-8")
        except ProcessLookupError:
            continue
        except OSError as exc:
            raise WorkerError(
                f"cannot move process {pid} into {init_cgroup}: {exc}") from exc
    subtree = cgroup_root / "cgroup.subtree_control"
    try:
        subtree.write_text(
            " ".join(f"+{name}" for name in controllers) + "\n",
            encoding="utf-8")
    except OSError as exc:
        raise WorkerError(
            f"cannot enable cgroup controllers at {subtree}: {exc}") from exc


def _run(argv: Sequence[str], *, cwd: Path | None = None,
         env: Mapping[str, str] | None = None,
         check: bool = True, identity=None,
         router: "_SignalRouter | None" = None
         ) -> subprocess.CompletedProcess[str]:
    process = subprocess.Popen(
        list(argv),
        cwd=str(cwd) if cwd is not None else None,
        env=dict(env) if env is not None else None,
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True, **_identity_kwargs(identity))
    if router is not None:
        router.setup = process
    try:
        stdout, stderr = process.communicate()
    except BaseException:
        _stop_process_group(process)
        raise
    finally:
        if router is not None and router.setup is process:
            router.setup = None
    result = subprocess.CompletedProcess(
        list(argv), process.returncode, stdout, stderr)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        command = shlex.join(list(argv))
        raise WorkerError(
            f"command failed (exit {result.returncode}): {command}"
            + (f"\n{detail[-4000:]}" if detail else ""))
    return result


def _mount_docker_disk(env: Mapping[str, str], *, router=None) -> None:
    if os.path.ismount(DOCKER_DATA_ROOT):
        _log(f"{DOCKER_DATA_ROOT} is already mounted")
        return
    _ensure_loop_devices()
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
        _run(argv, router=router)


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


def _probe_docker(deadline: float, *, env: Mapping[str, str] | None = None,
                  router=None) -> subprocess.CompletedProcess[str] | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    argv = ["docker", "info", "--format", "{{.ServerVersion}}"]
    process = subprocess.Popen(
        argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
        env=dict(env) if env is not None else None)
    if router is not None:
        router.setup = process
    try:
        stdout, stderr = process.communicate(timeout=remaining)
    except subprocess.TimeoutExpired:
        _signal_process_group(process.pid, signal.SIGKILL)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        return None
    except BaseException:
        _stop_process_group(process)
        raise
    finally:
        if router is not None and router.setup is process:
            router.setup = None
    return subprocess.CompletedProcess(
        argv, process.returncode, stdout, stderr)


def _start_dockerd(env: Mapping[str, str], *, router=None):
    timeout = _positive_timeout(env)
    DOCKER_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log = open(DOCKER_LOG_PATH, "wb")
    process = subprocess.Popen(
        dockerd_command(), stdout=log, stderr=subprocess.STDOUT,
        env=dict(env))
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise WorkerError(
                    f"dockerd exited before becoming ready "
                    f"(exit {process.returncode})\n{_log_tail(log)}")
            probe = _probe_docker(deadline, env=env, router=router)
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


def _identity_kwargs(identity) -> dict[str, object]:
    """Translate the runner identity into subprocess user/group arguments."""
    if identity is None:
        return {}
    uid, gid, extra_groups = identity
    return {
        "user": uid,
        "group": gid,
        "extra_groups": list(extra_groups),
    }


def _runner_identity() -> tuple[int, int, tuple[int, ...]]:
    try:
        user = pwd.getpwnam(RUNNER_USER)
    except KeyError as exc:
        raise WorkerError(
            f"runner user {RUNNER_USER!r} is missing from the image") from exc
    try:
        docker_group = grp.getgrnam(DOCKER_GROUP)
    except KeyError as exc:
        raise WorkerError(
            f"group {DOCKER_GROUP!r} is missing; the runner cannot reach "
            "the docker socket") from exc
    return user.pw_uid, user.pw_gid, (docker_group.gr_gid,)


def _chown_path(path: Path, identity) -> None:
    if identity is None:
        return
    uid, gid, _ = identity
    try:
        os.chown(path, uid, gid)
    except OSError as exc:
        raise WorkerError(f"cannot chown {path} to {uid}:{gid}: {exc}") from exc


def _spawn_command(argv: Sequence[str], workspace: Path,
                   env: Mapping[str, str], *, identity=None) -> subprocess.Popen:
    """Run the command in its own process group so signals and shutdown can
    reach shell descendants, not only the immediate wrapper."""
    return subprocess.Popen(
        list(argv), cwd=str(workspace), env=dict(env), start_new_session=True,
        **_identity_kwargs(identity))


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
    return _group_has_live_member(pgid)


def _proc_stat_state_and_pgrp(stat: str) -> tuple[str, int] | None:
    close = stat.rfind(")")
    if close == -1:
        return None
    fields = stat[close + 2:].split()
    if len(fields) < 3:
        return None
    try:
        pgrp = int(fields[2])
    except ValueError:
        return None
    return fields[0], pgrp


def _thread_group_alive(task_dir: Path) -> bool:
    try:
        tasks = list(task_dir.iterdir())
    except FileNotFoundError:
        return False
    except OSError:
        return True
    for task in tasks:
        if not task.name.isdigit():
            continue
        try:
            stat = (task / "stat").read_text(
                encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        except OSError:
            return True
        parsed = _proc_stat_state_and_pgrp(stat)
        if parsed is None:
            return True
        state, _ = parsed
        if state != "Z":
            return True
    return False


def _group_has_live_member(
        pgid: int, proc_root: Path = PROC_ROOT) -> bool:
    """Return whether a non-zombie process or thread is left in the group.

    Ignore zombies: a dead process waiting on a non-reaping init still
    answers killpg(0) forever but can no longer run or be signalled. A zombie
    thread-group leader can still have live threads under /proc/<pid>/task,
    and unreadable task state is treated as live so shutdown still sends
    SIGKILL.
    """
    proc = proc_root
    if not proc.is_dir():
        return True
    try:
        entries = list(proc.iterdir())
    except OSError:
        return True
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            continue
        parsed = _proc_stat_state_and_pgrp(stat)
        if parsed is None:
            continue
        state, member_pgrp = parsed
        if member_pgrp != pgid:
            continue
        if state != "Z":
            return True
        if _thread_group_alive(entry / "task"):
            return True
    return False


def _forward_signal(process: subprocess.Popen | None, signum: int) -> None:
    """Forward to the running command group; once the command is gone, leave
    through main's finally block instead of swallowing the signal."""
    if process is not None and process.poll() is None:
        _signal_process_group(process.pid, signum)
        return
    raise SystemExit(128 + signum)


class _SignalRouter:
    """Route shutdown signals to the active command or setup subprocess."""

    def __init__(self) -> None:
        self.command: subprocess.Popen | None = None
        self.setup: subprocess.Popen | None = None

    def forward(self, signum: int, _frame=None) -> None:
        if self.command is not None and self.command.poll() is None:
            _forward_signal(self.command, signum)
            return
        if self.setup is not None and self.setup.poll() is None:
            _signal_process_group(self.setup.pid, signum)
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


def safe_directory_command(workspace: Path) -> list[str]:
    return ["git", "config", "--system", "--add", "safe.directory",
            str(workspace)]


def _configure_git_safe_directory(workspace: Path, *, router=None) -> None:
    _run(safe_directory_command(workspace), router=router)


def _resolve_host_ips(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(
            host, None, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    except OSError:
        return []
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for family, _type, _proto, _canonname, sockaddr in infos:
        if family not in (socket.AF_INET, socket.AF_INET6):
            continue
        try:
            address = ipaddress.ip_address(sockaddr[0])
        except ValueError:
            continue
        if address not in addresses:
            addresses.append(address)
    return addresses


def blocked_destinations(env: Mapping[str, str], *,
                         resolve_hosts=_resolve_host_ips) -> list[str]:
    destinations = [METADATA_DESTINATION]
    raw = env.get(BLOCKED_CIDRS_ENV, "")
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            network = ipaddress.ip_network(token, strict=False)
        except ValueError as exc:
            raise WorkerError(
                f"{BLOCKED_CIDRS_ENV} contains invalid CIDR {token!r}") from exc
        destinations.append(str(network))
    host = env.get(KUBERNETES_SERVICE_HOST_ENV, "").strip()
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    if host:
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            addresses = resolve_hosts(host)
            if not addresses:
                raise WorkerError(
                    f"{KUBERNETES_SERVICE_HOST_ENV}={host!r} could not be "
                    "resolved for the cluster API firewall rule")
    else:
        addresses = resolve_hosts("kubernetes.default.svc")
        if not addresses:
            _log("cluster API address is unavailable; blocking metadata and "
                 f"{BLOCKED_CIDRS_ENV} destinations only")
    for address in addresses:
        prefix = 128 if address.version == 6 else 32
        destinations.append(f"{address}/{prefix}")
    unique: list[str] = []
    for destination in destinations:
        if destination not in unique:
            unique.append(destination)
    return unique


def firewall_commands(destinations: Sequence[str]) -> list[list[str]]:
    commands: list[list[str]] = []
    for destination in destinations:
        try:
            network = ipaddress.ip_network(destination, strict=False)
        except ValueError as exc:
            raise WorkerError(
                f"invalid firewall destination {destination!r}") from exc
        binary = "ip6tables" if network.version == 6 else "iptables"
        for chain in ("OUTPUT", "FORWARD", "DOCKER-USER"):
            commands.append([
                binary, "-w", "-I", chain, "1",
                "-d", str(network), "-j", "REJECT",
            ])
    return commands


def _apply_firewall(env: Mapping[str, str], *, router=None) -> None:
    destinations = blocked_destinations(env)
    for argv in firewall_commands(destinations):
        _run(argv, env=env, router=router)
    _log("blocked egress destinations: " + ", ".join(destinations))


def prepare_git_env(
        env: Mapping[str, str],
        *,
        askpass_dir: Path | None = None,
        identity=None) -> tuple[dict[str, str], Path | None]:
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
    _chown_path(askpass, identity)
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
        askpass_dir: Path | None = None,
        identity=None,
        router=None) -> None:
    """Create an empty workspace or clone and check out the run branch."""
    workspace = Path(workspace)
    repo_url = env.get(REPO_URL_ENV, "").strip()
    if not repo_url:
        workspace.mkdir(parents=True, exist_ok=True)
        _chown_path(workspace, identity)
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
    workspace.mkdir(exist_ok=True)
    _chown_path(workspace, identity)
    child_env, _ = prepare_git_env(
        env, askpass_dir=askpass_dir, identity=identity)
    _run(["git", "clone", "--no-checkout", repo_url, str(workspace)],
         env=child_env, identity=identity, router=router)
    _run(["git", "-C", str(workspace), "check-ref-format", "--branch", branch],
         env=child_env, identity=identity, router=router)
    present = _run(
        ["git", "-C", str(workspace), "cat-file", "-e", f"{base_sha}^{{commit}}"],
        env=child_env, check=False, identity=identity, router=router)
    if present.returncode == 0:
        checkout_ref = base_sha
    else:
        _run(["git", "-C", str(workspace), "fetch", "origin", base_sha],
             env=child_env, identity=identity, router=router)
        checkout_ref = "FETCH_HEAD"
    _run(["git", "-C", str(workspace), "checkout", "--force", "-B", branch,
          checkout_ref], env=child_env, identity=identity, router=router)
    _run(["git", "-C", str(workspace), "config", "user.name",
          env.get(GIT_NAME_ENV, DEFAULT_GIT_NAME)], env=child_env,
         identity=identity, router=router)
    _run(["git", "-C", str(workspace), "config", "user.email",
          env.get(GIT_EMAIL_ENV, DEFAULT_GIT_EMAIL)], env=child_env,
         identity=identity, router=router)
    _log(f"checked out {branch} at {base_sha}")


def push_branch(
        workspace: Path,
        branch: str,
        env: Mapping[str, str],
        *,
        askpass_dir: Path | None = None,
        identity=None,
        router=None) -> None:
    """Push the workspace HEAD to origin/<branch>."""
    if not branch:
        raise WorkerError(f"{BRANCH_ENV} is required to push the result branch")
    _require_loop_branch(branch)
    child_env, _ = prepare_git_env(
        env, askpass_dir=askpass_dir, identity=identity)
    _run(["git", "-C", str(workspace), "check-ref-format", "--branch", branch],
         env=child_env, identity=identity, router=router)
    _run(["git", "-C", str(workspace), "push", "--porcelain", "origin",
          f"HEAD:refs/heads/{branch}"], env=child_env, identity=identity,
         router=router)
    _log(f"pushed branch {branch}")


def main(argv: Sequence[str] | None = None,
         env: Mapping[str, str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    child_env = dict(os.environ if env is None else env)
    child_env.setdefault("HOME", RUNNER_HOME)
    workspace = Path(child_env.get(WORKSPACE_ENV) or DEFAULT_WORKSPACE)
    dockerd = None
    log = None
    child = None
    identity = None
    router = _SignalRouter()
    previous_handlers = {}
    try:
        previous_handlers = {
            signal.SIGTERM: signal.signal(signal.SIGTERM, router.forward),
            signal.SIGINT: signal.signal(signal.SIGINT, router.forward),
        }
        child_env = _pin_docker_environment(child_env)
        _init_cgroups()
        _mount_docker_disk(child_env, router=router)
        dockerd, log = _start_dockerd(child_env, router=router)
        _apply_firewall(child_env, router=router)
        identity = _runner_identity()
        _configure_git_safe_directory(workspace, router=router)
        prepare_repository(
            workspace, child_env, identity=identity, router=router)
        argv_final = command_argv(args)
        _log(f"running: {shlex.join(argv_final)}")
        child = _spawn_command(
            argv_final, workspace, child_env, identity=identity)
        router.command = child
        status = child.wait()
        if status < 0:
            status = 128 - status
        _log(f"command exited with status {status}")
        if status == 0 and child_env.get(PUSH_ENV) == "1":
            push_branch(workspace, child_env.get(BRANCH_ENV, "").strip(),
                        child_env, identity=identity, router=router)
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
