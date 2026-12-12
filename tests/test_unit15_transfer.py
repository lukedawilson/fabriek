"""Workspace transfer waits for readiness and validates one remote inventory."""

from __future__ import annotations

import io
import json
import tarfile

import pytest

from fabriek.plugin import (BackendExecutionError, BackendTimeoutError,
                            PluginConfig)
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.settings import SettingsResolver
from fabriek_kubernetes.workspace.archive import WorkspaceArchive
from fabriek_kubernetes.workspace.policy import WorkspacePolicyDecoder
from fabriek_kubernetes.workspace.transfer import WorkspaceTransfer
from tests.support.unit15_fake_gateway import FakeClusterGateway, gnu_export_tar

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _settings(ready_timeout: float = 2.0):
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE,
        "transfer_ready_timeout_seconds": ready_timeout}))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def _policy():
    return json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."], "steps": {}})


def _transfer(gateway, ready_timeout: float = 2.0):
    return WorkspaceTransfer(gateway, _settings(ready_timeout), _identity(),
                             ManifestRenderer())


def _plan(workspace):
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy()}, str(workspace))
    return WorkspaceArchive().plan_local(str(workspace), policy), policy


def test_seed_waits_for_running_then_streams_exact_bytes(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("hello\n")
    plan, _policy_obj = _plan(workspace)
    seed = WorkspaceArchive().build_seed(plan)
    expected = seed.stream.getvalue()
    gateway = FakeClusterGateway()
    report = _transfer(gateway).seed(plan, seed)
    assert gateway.seeded == expected
    assert gateway.exec_binary is True
    assert gateway.stdin_closed is True
    assert report.entries == len(seed.entries)
    assert report.bytes == seed.size_bytes
    names = [call[0] for call in gateway.calls]
    assert names.index("create_pod") < names.index(
        "wait_for_container_started") < names.index("exec_stream")
    assert gateway.list_pods("fabriek", "") == ()


def test_seed_readiness_timeout_raises(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    plan, _policy_obj = _plan(workspace)
    seed = WorkspaceArchive().build_seed(plan)
    gateway = FakeClusterGateway()
    gateway.pod_pending_polls = 10 ** 9
    with pytest.raises(BackendTimeoutError):
        _transfer(gateway, ready_timeout=0.02).seed(plan, seed)
    assert gateway.seeded == b""


def test_seed_non_zero_exit_raises_with_stderr(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    plan, _policy_obj = _plan(workspace)
    seed = WorkspaceArchive().build_seed(plan)
    gateway = FakeClusterGateway()
    gateway.exec_returncode = 2
    gateway.exec_stderr = "tar: cannot write"
    with pytest.raises(BackendExecutionError) as exc:
        _transfer(gateway).seed(plan, seed)
    assert "cannot write" in str(exc.value)


def test_export_binary_bytes_are_exact(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    payload = b"\xff\x00\x01binary\xfe"
    archive_bytes = gnu_export_tar({"src/app.bin": payload})
    gateway = FakeClusterGateway(export_archive=archive_bytes)
    archive = _transfer(gateway).export(str(workspace), policy)
    assert archive.stream.getvalue() == archive_bytes
    assert archive.size_bytes == len(archive_bytes)
    assert archive.valid is True
    assert not hasattr(archive, "entries")
    member = next(item for item in archive.members
                  if item.path == "src/app.bin")
    assert member.kind == "file"
    assert member.size == len(payload)


def test_export_zero_byte_stream_raises(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    gateway = FakeClusterGateway(export_archive=b"")
    with pytest.raises(BackendExecutionError):
        _transfer(gateway).export(str(workspace), policy)


def test_export_valid_empty_tar_is_an_empty_inventory(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    gateway = FakeClusterGateway(export_archive=b"\x00" * 1024)
    archive = _transfer(gateway).export(str(workspace), policy)
    assert archive.members == ()
    assert archive.valid is True


def test_export_git_root_and_trailing_slash_normalize(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    archive_bytes = gnu_export_tar(
        {"src/app.py": "x", ".git/config": "evil"},
        dirs=("src/",),
        symlinks={"link": "src/app.py"},
        fifos=("pipe",),
        devices=("dev",))
    gateway = FakeClusterGateway(export_archive=archive_bytes)
    archive = _transfer(gateway).export(str(workspace), policy)
    paths = {member.path for member in archive.members}
    assert "src/app.py" in paths
    assert "src" in paths
    assert "link" in paths
    assert "pipe" in paths
    assert "dev" in paths
    assert not any(path.startswith(".git") for path in paths)
    kinds = {member.path: member.kind for member in archive.members}
    assert kinds["src"] == "dir"
    assert kinds["link"] == "symlink"
    assert kinds["pipe"] == "fifo"
    assert kinds["dev"] == "device"


def test_export_truncated_tar_raises(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    archive_bytes = gnu_export_tar({"src/app.py": "x" * 4096})
    gateway = FakeClusterGateway(export_archive=archive_bytes[:2048])
    with pytest.raises(BackendExecutionError):
        _transfer(gateway).export(str(workspace), policy)


def test_export_non_zero_exit_raises(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    gateway = FakeClusterGateway()
    gateway.exec_returncode = 1
    gateway.exec_stderr = "tar: file changed"
    with pytest.raises(BackendExecutionError) as exc:
        _transfer(gateway).export(str(workspace), policy)
    assert "file changed" in str(exc.value)


def test_export_accepts_a_file_ending_in_zero_blocks(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    payload = b"data" + b"\x00" * 1024
    gateway = FakeClusterGateway(
        export_archive=gnu_export_tar({"src/zeros.bin": payload}))
    archive = _transfer(gateway).export(str(workspace), policy)
    member = next(item for item in archive.members
                  if item.path == "src/zeros.bin")
    assert member.kind == "file"
    assert member.size == len(payload)
    assert archive.stream.getvalue() == gateway.export_archive


def test_export_accepts_a_zero_filled_file(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    payload = b"\x00" * 2048
    gateway = FakeClusterGateway(
        export_archive=gnu_export_tar({"src/zero.bin": payload}))
    archive = _transfer(gateway).export(str(workspace), policy)
    member = next(item for item in archive.members
                  if item.path == "src/zero.bin")
    assert member.kind == "file"
    assert member.size == len(payload)


def test_export_tar_dereferences_hard_links(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _plan_obj, policy = _plan(workspace)
    gateway = FakeClusterGateway()
    _transfer(gateway).export(str(workspace), policy)
    commands = [args[1] for name, args in gateway.calls
                if name == "exec_stream"]
    assert commands, "the export stream was never opened"
    assert "--hard-dereference" in commands[-1], (
        "a hard-linked path must carry its own file data, not a link entry")
