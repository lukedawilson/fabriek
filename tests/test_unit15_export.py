"""Unit-15: the export mirror's declared-path and .git rules."""

from __future__ import annotations

import io
import tarfile

from fabriek_kubernetes.workspace.export import ExportMirror
from fabriek_kubernetes.workspace.policy import WorkspacePolicy
from fabriek_kubernetes.workspace.transfer import ExportArchive


def _archive(entries: dict[str, str]) -> ExportArchive:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in entries.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    raw = buffer.getvalue()
    return ExportArchive(stream=io.BytesIO(raw), entries=tuple(entries),
                         size_bytes=len(raw))


def _policy(tmp_path, *, write_paths=(".",), excludes=(".git",)):
    return WorkspacePolicy(format=1, state_dir=str(tmp_path / "state"),
                           exclude_paths=excludes, write_paths=write_paths)


def test_only_declared_write_paths_are_applied(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "outside.txt").write_text("keep")
    policy = _policy(tmp_path, write_paths=("src",))
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy)
    report = mirror.apply(_archive({"src/app.py": "new",
                                    "outside.txt": "changed"}), plan)
    assert (workspace / "src" / "app.py").read_text() == "new"
    assert (workspace / "outside.txt").read_text() == "keep"
    assert report.exported is True


def test_git_is_never_written(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    report = mirror.apply(_archive({".git/config": "evil"}), mirror.plan(str(workspace), policy))
    assert not (workspace / ".git" / "config").exists()
    assert report.exported is False


def test_unchanged_content_reports_not_exported(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "a.txt").write_text("same")
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    report = mirror.apply(_archive({"a.txt": "same"}),
                          mirror.plan(str(workspace), policy))
    assert report.exported is False


def test_traversal_member_is_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_archive({"../escape.txt": "x"}),
                     mirror.plan(str(workspace), policy))
