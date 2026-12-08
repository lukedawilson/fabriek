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


def _raw_archive(members, complete=True):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for member in members:
            if isinstance(member, tuple):
                name, content = member
                data = content.encode() if isinstance(content, str) else content
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            else:
                tar.addfile(member)
    raw = buffer.getvalue()
    return ExportArchive(stream=io.BytesIO(raw), entries=(), size_bytes=len(raw),
                         complete=complete)


def test_safe_symlink_and_hard_link_are_recreated(tmp_path):
    import os

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "target.txt").write_text("old")
    symlink = tarfile.TarInfo("link.txt")
    symlink.type = tarfile.SYMTYPE
    symlink.linkname = "target.txt"
    hardlink = tarfile.TarInfo("hard.txt")
    hardlink.type = tarfile.LNKTYPE
    hardlink.linkname = "target.txt"
    archive = _raw_archive([("target.txt", "new"), symlink, hardlink])
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    mirror.apply(archive, mirror.plan(str(workspace), policy))
    assert (workspace / "link.txt").is_symlink()
    assert os.readlink(workspace / "link.txt") == "target.txt"
    assert (workspace / "hard.txt").read_text() == "new"
    assert os.stat(workspace / "hard.txt").st_ino == os.stat(
        workspace / "target.txt").st_ino


def test_a_symlink_ancestor_outside_the_workspace_is_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    outside = tmp_path / "outside"
    outside.mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "sub").symlink_to(outside)
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([("sub/evil.txt", "x")]),
                     mirror.plan(str(workspace), policy))
    assert not (outside / "evil.txt").exists()


def test_a_hard_link_without_its_target_fails_explicitly(tmp_path):
    import pytest
    from fabriek.plugin import BackendExecutionError

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    hardlink = tarfile.TarInfo("hard.txt")
    hardlink.type = tarfile.LNKTYPE
    hardlink.linkname = "missing.txt"
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendExecutionError):
        mirror.apply(_raw_archive([hardlink]),
                     mirror.plan(str(workspace), policy))


def test_a_truncated_archive_leaves_the_mirror_untouched(tmp_path):
    import pytest
    from fabriek.plugin import BackendExecutionError

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "a.txt").write_text("old")
    policy = _policy(tmp_path)
    archive = _raw_archive([("a.txt", "new")], complete=False)
    with pytest.raises(BackendExecutionError):
        ExportMirror().apply(archive, ExportMirror().plan(str(workspace), policy))
    assert (workspace / "a.txt").read_text() == "old"


def test_a_local_extra_file_survives(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "extra.txt").write_text("keep")
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    mirror.apply(_raw_archive([("a.txt", "new")]),
                 mirror.plan(str(workspace), policy))
    assert (workspace / "extra.txt").read_text() == "keep"


def test_a_seeded_file_absent_remotely_is_deleted_using_the_baseline(tmp_path):
    from fabriek_kubernetes.workspace.archive import BaselineEntry

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "gone.txt").write_text("old")
    import hashlib
    digest = hashlib.sha256(b"old").hexdigest()
    baseline = (BaselineEntry(path="gone.txt", mode=0o644, digest=digest),)
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    mirror.apply(_raw_archive([]),
                 mirror.plan(str(workspace), policy, baseline=baseline))
    assert not (workspace / "gone.txt").exists()


def test_a_locally_modified_seeded_file_survives_and_is_reported(tmp_path):
    from fabriek_kubernetes.workspace.archive import BaselineEntry

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "modified.txt").write_text("changed")
    baseline = (BaselineEntry(
        path="modified.txt", mode=0o644,
        digest="0" * 64),)
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    report = mirror.apply(_raw_archive([]),
                          mirror.plan(str(workspace), policy, baseline=baseline))
    assert (workspace / "modified.txt").read_text() == "changed"
    assert "skipped locally modified" in report.detail


def test_exported_modes_are_allowlisted(tmp_path):
    import os

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("run.sh")
        data = b"#!/bin/sh\n"
        info.size = len(data)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(data))
    raw = buffer.getvalue()
    archive = ExportArchive(stream=io.BytesIO(raw), entries=("run.sh",),
                            size_bytes=len(raw))
    policy = _policy(tmp_path)
    ExportMirror().apply(archive, ExportMirror().plan(str(workspace), policy))
    assert os.stat(workspace / "run.sh").st_mode & 0o777 == 0o755


def test_dot_git_is_never_written_through_a_baseline_delete(tmp_path):
    from fabriek_kubernetes.workspace.archive import BaselineEntry

    workspace = tmp_path / "workspace"
    (workspace / ".git").mkdir(parents=True)
    (workspace / ".git" / "config").write_text("keep")
    baseline = (BaselineEntry(path=".git/config", mode=0o644, digest="0" * 64),)
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    mirror.apply(_raw_archive([]),
                 mirror.plan(str(workspace), policy, baseline=baseline))
    assert (workspace / ".git" / "config").read_text() == "keep"


def test_a_large_archive_is_staged_on_disk(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    payload = b"x" * (3 * 1024 * 1024)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("big.bin")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    raw = buffer.getvalue()
    archive = ExportArchive(stream=io.BytesIO(raw), entries=("big.bin",),
                            size_bytes=len(raw))
    policy = _policy(tmp_path)
    ExportMirror().apply(archive, ExportMirror().plan(str(workspace), policy))
    assert (workspace / "big.bin").stat().st_size == len(payload)


def test_a_write_failure_leaves_the_preexisting_mirror_unchanged(tmp_path, monkeypatch):
    import pytest
    from fabriek.plugin import BackendExecutionError
    from fabriek_kubernetes.workspace import export as export_module

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "a.txt").write_text("old")
    policy = _policy(tmp_path)
    mirror = ExportMirror()

    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(export_module.tempfile, "mkstemp", fail)
    with pytest.raises(BackendExecutionError):
        mirror.apply(_raw_archive([("a.txt", "new")]),
                     mirror.plan(str(workspace), policy))
    assert (workspace / "a.txt").read_text() == "old"


def test_a_seeded_symlink_absent_remotely_is_deleted_using_the_baseline(tmp_path):
    import os

    from fabriek_kubernetes.workspace.archive import BaselineEntry

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "target.txt").write_text("x")
    os.symlink("target.txt", workspace / "link.txt")
    baseline = (BaselineEntry(
        path="link.txt", mode=0o777, digest="symlink:target.txt"),)
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    mirror.apply(_raw_archive([]),
                 mirror.plan(str(workspace), policy, baseline=baseline))
    assert not (workspace / "link.txt").is_symlink()
    assert not (workspace / "link.txt").exists()
    assert (workspace / "target.txt").read_text() == "x"


def test_an_escaping_hard_link_is_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP-SECRET")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    hardlink = tarfile.TarInfo("leak.txt")
    hardlink.type = tarfile.LNKTYPE
    hardlink.linkname = "../outside/secret.txt"
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([hardlink]),
                     mirror.plan(str(workspace), policy))
    assert not (workspace / "leak.txt").exists()


def test_an_absolute_hard_link_is_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    hardlink = tarfile.TarInfo("leak.txt")
    hardlink.type = tarfile.LNKTYPE
    hardlink.linkname = "/etc/passwd"
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([hardlink]),
                     mirror.plan(str(workspace), policy))
    assert not (workspace / "leak.txt").exists()


def test_a_hard_link_into_an_excluded_path_is_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".git").mkdir()
    (workspace / ".git" / "config").write_text("[core]")
    hardlink = tarfile.TarInfo("leak.txt")
    hardlink.type = tarfile.LNKTYPE
    hardlink.linkname = ".git/config"
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([hardlink]),
                     mirror.plan(str(workspace), policy))
    assert not (workspace / "leak.txt").exists()


def test_symlink_ancestors_created_during_export_cannot_escape_hard_links(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.txt").write_text("outside")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    a = tarfile.TarInfo("a")
    a.type = tarfile.SYMTYPE
    a.linkname = "."
    escape = tarfile.TarInfo("escape")
    escape.type = tarfile.SYMTYPE
    escape.linkname = "a/dir/../../outside"
    link = tarfile.TarInfo("escape/evil2.txt")
    link.type = tarfile.LNKTYPE
    link.linkname = "escape/evil.txt"
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([a, escape, link]),
                     mirror.plan(str(workspace), policy))
    assert not (outside / "evil2.txt").exists()
