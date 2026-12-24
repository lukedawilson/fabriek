"""Contract tests for the Kata worker image and its entrypoint."""

from __future__ import annotations

import importlib.util
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "worker_entrypoint.py"


@pytest.fixture
def worker():
    spec = importlib.util.spec_from_file_location("worker_entrypoint", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def exec_bin(tmp_path: Path):
    """Return a directory that can execute fake binaries.

    /tmp is noexec in the sandbox, so fall back to a temp directory under
    the repo root when the pytest tmp path cannot run scripts.
    """
    probe = tmp_path / ".exec-probe"
    probe.write_text("#!/bin/sh\n", encoding="utf-8")
    probe.chmod(0o755)
    if os.access(probe, os.X_OK):
        yield tmp_path
        return
    bin_dir = ROOT / (".tmp-execbin-" + uuid.uuid4().hex)
    bin_dir.mkdir()
    try:
        yield bin_dir
    finally:
        shutil.rmtree(bin_dir, ignore_errors=True)


def _git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(cwd) if cwd is not None else None,
        check=True, text=True, capture_output=True)
    return result.stdout.strip()


def _init_repo(path: Path) -> str:
    path.mkdir()
    _git("init", "-q", "-b", "main", cwd=path)
    _git("config", "user.name", "test", cwd=path)
    _git("config", "user.email", "test@example.com", cwd=path)
    (path / "file.txt").write_text("one\n", encoding="utf-8")
    _git("add", "file.txt", cwd=path)
    _git("commit", "-q", "-m", "one", cwd=path)
    return _git("rev-parse", "HEAD", cwd=path)


def _git_env(extra: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    })
    env.update(extra)
    return env


def test_command_argv_defaults_to_fabriek_without_viz(worker) -> None:
    assert worker.command_argv([]) == ["fabriek", "--no-viz"]
    assert worker.command_argv(["--no-viz", "fabriek/pipeline.yaml"]) == [
        "fabriek", "--no-viz", "fabriek/pipeline.yaml"]
    assert worker.command_argv(
        ["fabriek", "fabriek/pipeline.yaml", "--no-viz"]) == [
            "fabriek", "fabriek/pipeline.yaml", "--no-viz"]
    assert worker.command_argv(["sh", "-c", "true"]) == ["sh", "-c", "true"]


def test_dockerd_command_uses_unix_socket_and_overlay2(worker) -> None:
    argv = worker.dockerd_command()
    assert "--host" in argv
    assert "unix:///var/run/docker.sock" in argv
    assert "--storage-driver" in argv
    assert argv[argv.index("--storage-driver") + 1] == "overlay2"
    assert not any("tcp://" in part for part in argv)


def test_docker_disk_commands_use_a_loop_mounted_ext4(worker) -> None:
    commands = worker.docker_disk_commands(
        Path("/var/lib/docker.ext4"), "30G")
    assert commands == [
        ["truncate", "-s", "30G", "/var/lib/docker.ext4"],
        ["mkfs.ext4", "-q", "-F", "/var/lib/docker.ext4"],
        ["mount", "-o", "loop", "/var/lib/docker.ext4", "/var/lib/docker"],
    ]


def test_loop_device_specs_include_control_and_loop_nodes(worker) -> None:
    specs = worker.loop_device_specs()
    control = specs[0]
    assert control == (Path("/dev/loop-control"),
                       stat.S_IFCHR | 0o600, 10, 237)
    loops = specs[1:]
    assert [spec[0] for spec in loops[:2]] == [
        Path("/dev/loop0"), Path("/dev/loop1")]
    assert all(stat.S_ISBLK(spec[1]) for spec in loops)
    assert (loops[0][2], loops[0][3]) == (7, 0)
    assert (loops[1][2], loops[1][3]) == (7, 1)


def test_init_cgroups_moves_processes_and_enables_controllers(
        worker, tmp_path: Path) -> None:
    root = tmp_path / "cgroup"
    root.mkdir()
    (root / "cgroup.controllers").write_text(
        "cpuset cpu io memory pids\n", encoding="utf-8")
    (root / "cgroup.procs").write_text("123\n", encoding="utf-8")
    (root / "cgroup.subtree_control").write_text("", encoding="utf-8")
    worker._init_cgroups(root)
    assert (root / "init").is_dir()
    assert (root / "init" / "cgroup.procs").read_text(
        encoding="utf-8").strip() == "123"
    assert (root / "cgroup.subtree_control").read_text(
        encoding="utf-8").strip() == "+cpuset +cpu +io +memory +pids"


def test_init_cgroups_requires_cgroup_v2(worker, tmp_path: Path) -> None:
    with pytest.raises(worker.WorkerError):
        worker._init_cgroups(tmp_path)


def test_identity_kwargs_drops_to_the_runner_user(worker) -> None:
    assert worker._identity_kwargs((1000, 1000, (999,))) == {
        "user": 1000, "group": 1000, "extra_groups": [999]}
    assert worker._identity_kwargs(None) == {}


def test_safe_directory_command_targets_the_workspace(worker) -> None:
    assert worker.safe_directory_command(Path("/workspace")) == [
        "git", "config", "--system", "--add", "safe.directory", "/workspace"]


def test_blocked_destinations_include_metadata_and_cluster_api(worker) -> None:
    destinations = worker.blocked_destinations({
        "KUBERNETES_SERVICE_HOST": "10.0.0.1",
        "FABRIEK_WORKER_BLOCKED_CIDRS": "10.0.0.0/16, 192.168.10.0/24",
    })
    assert "169.254.169.254/32" in destinations
    assert "10.0.0.1/32" in destinations
    assert "10.0.0.0/16" in destinations
    assert "192.168.10.0/24" in destinations
    with pytest.raises(worker.WorkerError):
        worker.blocked_destinations({
            "KUBERNETES_SERVICE_HOST": "10.0.0.1",
            "FABRIEK_WORKER_BLOCKED_CIDRS": "not-a-cidr",
        })


def test_blocked_destinations_fail_when_configured_host_does_not_resolve(
        worker) -> None:
    with pytest.raises(worker.WorkerError):
        worker.blocked_destinations(
            {"KUBERNETES_SERVICE_HOST": "api.internal"},
            resolve_hosts=lambda _host: [])


def test_firewall_commands_block_output_forward_and_docker_user(worker) -> None:
    commands = worker.firewall_commands(["169.254.169.254/32", "10.0.0.1/32"])
    expected_for = [
        "OUTPUT", "FORWARD", "DOCKER-USER"]
    for chain in expected_for:
        assert [
            "iptables", "-w", "-I", chain, "1",
            "-d", "169.254.169.254/32", "-j", "REJECT",
        ] in commands
        assert [
            "iptables", "-w", "-I", chain, "1",
            "-d", "10.0.0.1/32", "-j", "REJECT",
        ] in commands


@pytest.mark.parametrize("size", ["", "0G", "30GB", "30G;true", "-1G", "30g"])
def test_invalid_disk_size_is_rejected(worker, size: str) -> None:
    with pytest.raises(worker.WorkerError):
        worker.docker_disk_commands(Path("/var/lib/docker.ext4"), size)


def test_docker_info_probe_is_bounded_by_deadline(
        worker, exec_bin: Path, monkeypatch) -> None:
    fake = exec_bin / "docker"
    fake.write_text("#!/bin/sh\nexec sleep 3\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{exec_bin}:{os.environ.get('PATH', '')}")
    start = time.monotonic()
    assert worker._probe_docker(start + 0.2) is None
    assert time.monotonic() - start < 1.5
    assert worker._probe_docker(time.monotonic() - 1) is None


def test_pin_docker_environment_forces_the_local_socket(worker) -> None:
    env = worker._pin_docker_environment({
        "PATH": "/bin", "DOCKER_HOST": "", "DOCKER_CONTEXT": ""})
    assert env["DOCKER_HOST"] == "unix:///var/run/docker.sock"
    assert "DOCKER_CONTEXT" not in env
    with pytest.raises(worker.WorkerError):
        worker._pin_docker_environment({"DOCKER_HOST": "tcp://1.2.3.4:2375"})
    with pytest.raises(worker.WorkerError):
        worker._pin_docker_environment({"DOCKER_CONTEXT": "remote"})


def test_docker_probe_uses_the_pinned_socket(worker, exec_bin: Path) -> None:
    fake = exec_bin / "docker"
    fake.write_text("#!/bin/sh\nprintf '%s' \"$DOCKER_HOST\"\n",
                    encoding="utf-8")
    fake.chmod(0o755)
    env = {
        "PATH": f"{exec_bin}:{os.environ.get('PATH', '')}",
        "DOCKER_HOST": "unix:///var/run/docker.sock",
    }
    result = worker._probe_docker(time.monotonic() + 5, env=env)
    assert result is not None
    assert result.returncode == 0
    assert result.stdout == "unix:///var/run/docker.sock"


def test_spawn_command_uses_a_dedicated_process_group(
        worker, tmp_path: Path) -> None:
    child = worker._spawn_command(
        ["sh", "-c", "sleep 0.1"], tmp_path, dict(os.environ))
    try:
        assert os.getpgid(child.pid) == child.pid
        assert child.wait(timeout=5) == 0
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)


def test_signal_router_forwards_to_active_setup_and_exits(
        worker, tmp_path: Path) -> None:
    router = worker._SignalRouter()
    child = worker._spawn_command(
        ["sh", "-c", "sleep 30"], tmp_path, dict(os.environ))
    router.setup = child
    try:
        with pytest.raises(SystemExit) as exc:
            router.forward(signal.SIGTERM)
        assert exc.value.code == 128 + signal.SIGTERM
        assert child.wait(timeout=5) == -signal.SIGTERM
    finally:
        worker._stop_process_group(child, grace=1.0, kill_wait=1.0)


def test_run_cancels_the_active_setup_process_on_signal(
        worker, tmp_path: Path) -> None:
    router = worker._SignalRouter()
    previous = signal.signal(signal.SIGTERM, router.forward)
    observed: list[bool] = []

    def fire() -> None:
        observed.append(router.setup is not None)
        os.kill(os.getpid(), signal.SIGTERM)

    timer = threading.Timer(0.2, fire)
    timer.start()
    try:
        with pytest.raises(SystemExit) as exc:
            worker._run(["sh", "-c", "sleep 30"], router=router)
        assert exc.value.code == 128 + signal.SIGTERM
        assert observed == [True]
        assert router.setup is None
    finally:
        timer.cancel()
        signal.signal(signal.SIGTERM, previous)
        if router.setup is not None:
            worker._stop_process_group(router.setup, grace=1.0, kill_wait=1.0)


def test_forward_signal_exits_when_the_command_child_has_finished(
        worker, tmp_path: Path) -> None:
    child = worker._spawn_command(
        ["sh", "-c", "true"], tmp_path, dict(os.environ))
    assert child.wait(timeout=5) == 0
    with pytest.raises(SystemExit) as exc:
        worker._forward_signal(child, signal.SIGTERM)
    assert exc.value.code == 128 + signal.SIGTERM


def test_forward_signal_reaches_a_running_command_group(
        worker, tmp_path: Path) -> None:
    child = worker._spawn_command(
        ["sh", "-c", "sleep 30"], tmp_path, dict(os.environ))
    try:
        worker._forward_signal(child, signal.SIGTERM)
        assert child.wait(timeout=5) == -signal.SIGTERM
    finally:
        worker._stop_process_group(child, grace=2.0, kill_wait=2.0)


def test_stop_process_group_kills_descendants_after_wrapper_exits(
        worker, tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    script = f"sleep 30 & echo $! > {shlex.quote(str(pidfile))}"
    child = worker._spawn_command(
        ["sh", "-c", script], tmp_path, dict(os.environ))
    descendant_pid = None
    try:
        assert child.wait(timeout=5) == 0
        deadline = time.monotonic() + 2
        while not pidfile.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        descendant_pid = int(pidfile.read_text(encoding="utf-8").strip())
        assert worker._group_alive(child.pid)
        worker._stop_process_group(child, grace=2.0, kill_wait=2.0)
        deadline = time.monotonic() + 2
        while worker._group_alive(child.pid) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not worker._group_alive(child.pid)
    finally:
        if descendant_pid is not None:
            try:
                os.kill(descendant_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def _write_proc_stat(
        directory: Path, *, pid: int, comm: str, state: str,
        pgrp: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "stat").write_text(
        f"{pid} ({comm}) {state} 1 {pgrp} 1 0 0 0\n", encoding="utf-8")


def _zombie_leader_proc_tree(tmp_path: Path, pgid: int) -> tuple[Path, Path]:
    proc = tmp_path / "proc"
    proc.mkdir()
    leader = proc / str(pgid)
    _write_proc_stat(leader, pid=pgid, comm="leader", state="Z", pgrp=pgid)
    (leader / "task").mkdir()
    _write_proc_stat(
        leader / "task" / str(pgid), pid=pgid, comm="leader", state="Z",
        pgrp=pgid)
    return proc, leader


def test_group_has_live_member_checks_threads_under_zombie_leader(
        worker, tmp_path: Path) -> None:
    proc, leader = _zombie_leader_proc_tree(tmp_path, 4321)
    _write_proc_stat(
        leader / "task" / "4322", pid=4322, comm="worker", state="S",
        pgrp=4321)
    assert worker._group_has_live_member(4321, proc_root=proc)


def test_group_has_live_member_treats_all_zombie_tasks_as_dead(
        worker, tmp_path: Path) -> None:
    proc, leader = _zombie_leader_proc_tree(tmp_path, 4321)
    _write_proc_stat(
        leader / "task" / "4322", pid=4322, comm="worker", state="Z",
        pgrp=4321)
    _write_proc_stat(
        proc / "6000", pid=6000, comm="other", state="S", pgrp=6000)
    assert not worker._group_has_live_member(4321, proc_root=proc)


def test_group_has_live_member_ignores_disappearing_entries(
        worker, tmp_path: Path) -> None:
    proc, leader = _zombie_leader_proc_tree(tmp_path, 4321)
    (leader / "task" / "4322").mkdir()
    (proc / "5000").mkdir()
    assert not worker._group_has_live_member(4321, proc_root=proc)


def test_group_has_live_member_treats_unreadable_task_state_as_live(
        worker, tmp_path: Path) -> None:
    proc, leader = _zombie_leader_proc_tree(tmp_path, 4321)
    (leader / "task" / "4322" / "stat").mkdir(parents=True)
    assert worker._group_has_live_member(4321, proc_root=proc)


def test_prepare_git_env_does_not_write_the_token_to_disk(
        worker, tmp_path: Path) -> None:
    child, askpass = worker.prepare_git_env(
        {"FABRIEK_WORKER_GIT_TOKEN": "supersecret",
         "FABRIEK_WORKER_GIT_USERNAME": "bot"},
        askpass_dir=tmp_path)
    assert askpass is not None
    assert askpass.stat().st_mode & 0o777 == 0o700
    text = askpass.read_text(encoding="utf-8")
    assert "supersecret" not in text
    assert "FABRIEK_WORKER_GIT_TOKEN" in text
    assert child["GIT_ASKPASS"] == str(askpass)
    assert child["GIT_TERMINAL_PROMPT"] == "0"


def test_prepare_git_env_without_token_disables_prompting(
        worker, tmp_path: Path) -> None:
    child, askpass = worker.prepare_git_env({}, askpass_dir=tmp_path)
    assert askpass is None
    assert child["GIT_TERMINAL_PROMPT"] == "0"


def test_prepare_repository_clones_and_checks_out_branch(
        worker, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    sha = _init_repo(repo)
    workspace = tmp_path / "workspace"
    env = _git_env({
        "FABRIEK_WORKER_REPO_URL": str(repo),
        "FABRIEK_WORKER_BASE_SHA": sha,
        "FABRIEK_WORKER_BRANCH": "loop/test-entry",
        "FABRIEK_WORKER_GIT_NAME": "worker name",
        "FABRIEK_WORKER_GIT_EMAIL": "worker@example.com",
    })
    worker.prepare_repository(workspace, env, askpass_dir=tmp_path)
    assert _git("rev-parse", "--abbrev-ref", "HEAD", cwd=workspace) == (
        "loop/test-entry")
    assert _git("rev-parse", "HEAD", cwd=workspace) == sha
    assert _git("config", "user.name", cwd=workspace) == "worker name"
    assert _git("config", "user.email", cwd=workspace) == (
        "worker@example.com")


def test_prepare_repository_requires_base_and_branch(
        worker, tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    with pytest.raises(worker.WorkerError):
        worker.prepare_repository(workspace, {
            "FABRIEK_WORKER_REPO_URL": "https://example.invalid/repo.git",
        }, askpass_dir=tmp_path)
    with pytest.raises(worker.WorkerError):
        worker.prepare_repository(workspace, {
            "FABRIEK_WORKER_REPO_URL": "https://example.invalid/repo.git",
            "FABRIEK_WORKER_BASE_SHA": "abc123",
        }, askpass_dir=tmp_path)


def test_prepare_repository_rejects_branches_outside_loop(
        worker, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    sha = _init_repo(repo)
    workspace = tmp_path / "workspace"
    env = _git_env({
        "FABRIEK_WORKER_REPO_URL": str(repo),
        "FABRIEK_WORKER_BASE_SHA": sha,
        "FABRIEK_WORKER_BRANCH": "worker/result",
    })
    with pytest.raises(worker.WorkerError, match="loop/"):
        worker.prepare_repository(workspace, env, askpass_dir=tmp_path)
    assert not workspace.exists()
    with pytest.raises(worker.WorkerError, match="loop/"):
        worker.push_branch(workspace, "worker/result", env,
                           askpass_dir=tmp_path)


def test_push_branch_pushes_committed_head(worker, tmp_path: Path) -> None:
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git("init", "--bare", "-q", cwd=origin)
    seed = tmp_path / "seed"
    sha = _init_repo(seed)
    _git("remote", "add", "origin", str(origin), cwd=seed)
    _git("push", "-q", "origin", "main", cwd=seed)

    workspace = tmp_path / "workspace"
    env = _git_env({
        "FABRIEK_WORKER_REPO_URL": str(origin),
        "FABRIEK_WORKER_BASE_SHA": sha,
        "FABRIEK_WORKER_BRANCH": "loop/result",
    })
    worker.prepare_repository(workspace, env, askpass_dir=tmp_path)
    (workspace / "file.txt").write_text("two\n", encoding="utf-8")
    _git("commit", "-q", "-am", "two", cwd=workspace)
    new_sha = _git("rev-parse", "HEAD", cwd=workspace)
    worker.push_branch(workspace, "loop/result", env, askpass_dir=tmp_path)
    assert _git("rev-parse", "refs/heads/loop/result", cwd=origin) == new_sha


def _workflow(name: str) -> dict:
    path = ROOT / ".github" / "workflows" / name
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_publish_image_workflow_does_not_build_worker_image() -> None:
    workflow = _workflow("publish-image.yml")
    triggers = workflow.get("on", workflow.get(True))
    push_paths = triggers["push"]["paths"]
    assert "Dockerfile.worker" not in push_paths
    assert "tools/worker_entrypoint.py" not in push_paths
    steps = workflow["jobs"]["build-and-push"]["steps"]
    assert not any(step.get("with", {}).get("file") == "Dockerfile.worker"
                   for step in steps)
    report = next(step for step in steps
                  if step.get("name") == "Report digests for pinning")
    assert "worker" not in report["run"]


def test_release_workflow_builds_and_pushes_worker_image() -> None:
    workflow = _workflow("release.yml")
    job = workflow["jobs"]["worker-image"]
    assert job["needs"] == ["resolve", "test", "release"]
    assert job["if"] == "needs.resolve.outputs.should_release == 'true'"
    assert job["permissions"]["packages"] == "write"
    build = next(step for step in job["steps"]
                 if step.get("name") == "Build and push worker image")
    inputs = build["with"]
    assert inputs["file"] == "Dockerfile.worker"
    assert inputs["push"] is True
    assert inputs["platforms"] == "linux/amd64"
    assert "FABRIEK_VERSION=${{ needs.resolve.outputs.version }}" in \
        inputs["build-args"]
    tags = inputs["tags"].splitlines()
    assert "ghcr.io/lukedawilson/fabriek/worker:latest" in tags
    assert "ghcr.io/lukedawilson/fabriek/worker:${{ needs.resolve.outputs.version }}" in tags


def test_worker_dockerfile_installs_the_worker_runtime() -> None:
    text = (ROOT / "Dockerfile.worker").read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in text
    assert "apt-get upgrade -y" in text
    for package in ("docker-ce", "docker-ce-cli", "containerd.io",
                    "procps", "git", "e2fsprogs", "util-linux"):
        assert package in text, package
    assert "ARG FABRIEK_VERSION\n" in text
    assert "ARG FABRIEK_VERSION=" not in text
    assert "FABRIEK_VERSION build arg is required" in text
    assert 'fabriek==${FABRIEK_VERSION}' in text
    assert "ARG DOCKER_CE_VERSION=5:29.10.2-1~debian.13~trixie" in text
    assert "ARG CONTAINERD_IO_VERSION=2.4.3-1~debian.13~trixie" in text
    assert "docker-ce=${DOCKER_CE_VERSION}" in text
    assert "docker-ce-cli=${DOCKER_CE_VERSION}" in text
    assert "containerd.io=${CONTAINERD_IO_VERSION}" in text
    assert "groupadd --gid ${FABRIEK_GID} fabriek" in text
    assert "useradd --uid ${FABRIEK_UID}" in text
    assert "--home-dir /home/fabriek" in text
    assert "usermod --append --groups docker fabriek" in text
    assert "git config --system --add safe.directory /workspace" in text
    assert "chown fabriek:fabriek /workspace" in text
    assert "ENV HOME=/home/fabriek" in text
    assert "COPY tools/worker_entrypoint.py" in text
    assert "ENTRYPOINT" in text
