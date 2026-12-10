"""Export mirror applies only declared writable paths atomically."""

from __future__ import annotations

import io
import tarfile

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.workspace.export import ExportMirror
from fabriek_kubernetes.workspace.policy import (WorkspacePolicy,
                                                 WorkspacePolicyDecoder)
from fabriek_kubernetes.workspace.transfer import ExportArchive


def _tar(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _policy(write_paths=(".",), exclude=(".git",)):
    import json
    return WorkspacePolicyDecoder().decode({"workspace_policy": json.dumps({
        "format": 1, "state_dir": "/state",
        "exclude_paths": list(exclude), "cache_paths": [],
        "write_paths": list(write_paths), "steps": {},
    })}, "/workspace")


def test_apply_writes_declared_paths(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(tmp_path / "staging"))
    archive = ExportArchive(stream=io.BytesIO(_tar({
        "src/app.py": "print('hi')\n", ".git/config": "evil"})),
        entries=(), size_bytes=0)
    report = mirror.apply(archive, plan, policy)
    assert report.exported is True
    assert (workspace / "src" / "app.py").read_text() == "print('hi')\n"
    assert not (workspace / ".git" / "config").exists()


def test_repeated_export_with_no_change_is_not_an_error(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("same\n")
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(tmp_path / "staging"))
    archive = ExportArchive(stream=io.BytesIO(_tar({"src/app.py": "same\n"})),
                            entries=(), size_bytes=0)
    report = mirror.apply(archive, plan, policy)
    assert report.exported is False


def test_write_paths_narrow_the_apply(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy(write_paths=("src",))
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(tmp_path / "staging"))
    archive = ExportArchive(stream=io.BytesIO(_tar({
        "src/app.py": "x", "other.txt": "y"})), entries=(), size_bytes=0)
    mirror.apply(archive, plan, policy)
    assert (workspace / "src" / "app.py").is_file()
    assert not (workspace / "other.txt").exists()


def test_absolute_member_is_rejected(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(tmp_path / "staging"))
    archive = ExportArchive(stream=io.BytesIO(_tar({"/etc/passwd": "x"})),
                            entries=(), size_bytes=0)
    with pytest.raises(BackendExecutionError):
        mirror.apply(archive, plan, policy)
