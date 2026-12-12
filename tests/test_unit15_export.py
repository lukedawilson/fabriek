"""Export mirror applies only declared writable paths atomically."""

from __future__ import annotations

import io
import tarfile

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.workspace.archive import canonical_member
from fabriek_kubernetes.workspace.baseline import (
    Baseline,
    BaselineClaim,
    BaselineHeader,
)
from fabriek_kubernetes.workspace.export import ExportMirror
from fabriek_kubernetes.workspace.policy import (WorkspacePolicy,
                                                 WorkspacePolicyDecoder)
from fabriek_kubernetes.workspace.transfer import (ArchiveMember,
                                                  ExportArchive)


def _tar(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _archive(files: dict[str, str], *, valid: bool = True) -> ExportArchive:
    data = _tar(files)
    members = tuple(
        ArchiveMember(path=canonical_member(name), kind="file", mode=0o644,
                      size=len(content.encode()), link_target="")
        for name, content in files.items())
    return ExportArchive(stream=io.BytesIO(data), members=members,
                         valid=valid, size_bytes=len(data))


def _baseline(workspace):
    import os
    claim = BaselineClaim(
        run="run", session="s", entry="run", namespace="n", cluster_id="c",
        settings_hash="h", workspace=os.path.realpath(str(workspace)),
        pvc_name="pvc", pvc_uid="uid-1")
    return Baseline(
        header=BaselineHeader(1, "complete", "adopted", "", 0, "0", "0", "",
                              claim),
        entries=())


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
                       staging_dir=str(workspace / "staging"))
    archive = _archive({"src/app.py": "print('hi')\n", ".git/config": "evil"})
    report = mirror.apply(archive, plan, policy, _baseline(workspace), lambda: None)
    assert report.exported is True
    assert report.wrote == 1
    assert (workspace / "src" / "app.py").read_text() == "print('hi')\n"
    assert not (workspace / ".git" / "config").exists()


def test_repeated_export_with_no_change_is_not_an_error(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("same\n")
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(workspace / "staging"))
    archive = _archive({"src/app.py": "same\n"})
    report = mirror.apply(archive, plan, policy, _baseline(workspace), lambda: None)
    assert report.exported is False
    assert report.wrote == 0


def test_write_paths_narrow_the_apply(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy(write_paths=("src",))
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(workspace / "staging"))
    archive = _archive({"src/app.py": "x", "other.txt": "y"})
    mirror.apply(archive, plan, policy, _baseline(workspace), lambda: None)
    assert (workspace / "src" / "app.py").is_file()
    assert not (workspace / "other.txt").exists()


def test_absolute_member_is_rejected(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(workspace / "staging"))
    data = _tar({"/etc/passwd": "x"})
    archive = ExportArchive(
        stream=io.BytesIO(data),
        members=(ArchiveMember(path="/etc/passwd", kind="file", mode=0o644,
                               size=1, link_target=""),),
        valid=True, size_bytes=len(data))
    with pytest.raises(BackendExecutionError):
        mirror.apply(archive, plan, policy, _baseline(workspace), lambda: None)


def test_invalid_archive_is_refused(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy,
                       staging_dir=str(workspace / "staging"))
    archive = _archive({"app.py": "x"}, valid=False)
    with pytest.raises(BackendExecutionError):
        mirror.apply(archive, plan, policy, _baseline(workspace), lambda: None)
