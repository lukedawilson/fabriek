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


def _sym(name, target):
    info = tarfile.TarInfo(name)
    info.type = tarfile.SYMTYPE
    info.linkname = target
    return info


def _hard(name, target):
    info = tarfile.TarInfo(name)
    info.type = tarfile.LNKTYPE
    info.linkname = target
    return info


def _workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    return workspace


def test_a_missing_hard_link_source_does_not_replace_other_files(tmp_path):
    import pytest
    from fabriek.plugin import BackendExecutionError

    workspace = _workspace(tmp_path)
    (workspace / "a.txt").write_text("old")
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendExecutionError):
        mirror.apply(_raw_archive([("a.txt", "new"), _hard("hard.txt",
                                                           "missing.txt")]),
                     mirror.plan(str(workspace), policy))
    assert (workspace / "a.txt").read_text() == "old"
    assert not (workspace / "hard.txt").exists()


def test_a_source_outside_the_write_policy_does_not_replace_files(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    workspace = _workspace(tmp_path)
    (workspace / "src").mkdir()
    (workspace / "src" / "a.txt").write_text("old")
    (workspace / "outside.txt").write_text("outside")
    policy = _policy(tmp_path, write_paths=("src",))
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([
            ("src/a.txt", "new"),
            _hard("src/hard.txt", "outside.txt")]),
            mirror.plan(str(workspace), policy))
    assert (workspace / "src" / "a.txt").read_text() == "old"
    assert not (workspace / "src" / "hard.txt").exists()


def test_a_hard_link_whose_source_symlink_resolves_outside_the_write_policy_is_rejected(
        tmp_path):
    import os
    import pytest
    from fabriek.plugin import BackendConfigurationError

    workspace = _workspace(tmp_path)
    (workspace / "src").mkdir()
    (workspace / "outside.txt").write_text("outside")
    (workspace / "src" / "a.txt").write_text("old")
    os.symlink("../outside.txt", workspace / "src" / "link.txt")
    policy = _policy(tmp_path, write_paths=("src",))
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([
            ("src/a.txt", "new"),
            _hard("src/hard.txt", "src/link.txt")]),
            mirror.plan(str(workspace), policy))
    assert (workspace / "src" / "a.txt").read_text() == "old"
    assert not (workspace / "src" / "hard.txt").exists()


def test_a_hard_link_chain_to_a_staged_file_is_allowed_in_both_orders(tmp_path):
    import os

    for order in (0, 1):
        workspace = _workspace(tmp_path / str(order))
        policy = _policy(tmp_path / str(order))
        members = [("file.txt", "chain"),
                   _hard("hard2.txt", "file.txt"),
                   _hard("hard1.txt", "hard2.txt")]
        if order:
            members = list(reversed(members))
        ExportMirror().apply(_raw_archive(members),
                             ExportMirror().plan(str(workspace), policy))
        assert (workspace / "hard1.txt").read_text() == "chain"
        assert os.stat(workspace / "hard1.txt").st_ino == os.stat(
            workspace / "file.txt").st_ino


def test_a_hard_link_cycle_is_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    workspace = _workspace(tmp_path)
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([
            _hard("hard1.txt", "hard2.txt"),
            _hard("hard2.txt", "hard1.txt")]),
            mirror.plan(str(workspace), policy))
    assert not (workspace / "hard1.txt").exists()


def test_a_symlink_to_a_regular_file_is_still_a_valid_hard_link_source(tmp_path):
    import os

    workspace = _workspace(tmp_path)
    (workspace / "target.txt").write_text("old")
    policy = _policy(tmp_path)
    ExportMirror().apply(_raw_archive([
        _sym("link.txt", "target.txt"),
        _hard("hard.txt", "link.txt")]),
        ExportMirror().plan(str(workspace), policy))
    assert (workspace / "link.txt").is_symlink()
    assert not (workspace / "hard.txt").is_symlink()
    assert (workspace / "hard.txt").read_text() == "old"
    assert os.stat(workspace / "hard.txt").st_ino == os.stat(
        workspace / "target.txt").st_ino


def test_a_symlink_created_in_the_same_operation_set_cannot_be_an_escape_ancestor(
        tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.txt").write_text("outside")
    workspace = _workspace(tmp_path)
    (workspace / "keep.txt").write_text("keep")
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([
            _sym("a", "."),
            _sym("escape", "a/dir/../../outside"),
            _hard("escape/evil2.txt", "escape/evil.txt")]),
            mirror.plan(str(workspace), policy))
    assert not (workspace / "a").exists()
    assert not (workspace / "escape").exists()
    assert not (outside / "evil2.txt").exists()
    assert (outside / "evil.txt").read_text() == "outside"
    assert (workspace / "keep.txt").read_text() == "keep"


def test_a_same_set_symlink_source_is_accepted_in_either_archive_order(tmp_path):
    import os

    for order in (0, 1):
        workspace = _workspace(tmp_path / str(order))
        policy = _policy(tmp_path / str(order))
        members = [("target.txt", "new"),
                   _sym("link.txt", "target.txt"),
                   _hard("hard.txt", "link.txt")]
        if order:
            members = list(reversed(members))
        ExportMirror().apply(_raw_archive(members),
                             ExportMirror().plan(str(workspace), policy))
        assert not (workspace / "hard.txt").is_symlink()
        assert (workspace / "hard.txt").read_text() == "new"
        assert os.stat(workspace / "hard.txt").st_ino == os.stat(
            workspace / "target.txt").st_ino


def test_a_hard_link_to_a_same_set_symlink_succeeds_in_both_archive_orders(
        tmp_path):
    import os

    for order in (0, 1):
        workspace = _workspace(tmp_path / str(order))
        (workspace / "realdir").mkdir()
        (workspace / "realdir" / "file.txt").write_text("real")
        policy = _policy(tmp_path / str(order))
        members = [_sym("d", "realdir"), _hard("h", "d/file.txt")]
        if order:
            members = list(reversed(members))
        ExportMirror().apply(_raw_archive(members),
                             ExportMirror().plan(str(workspace), policy))
        assert (workspace / "h").read_text() == "real"
        assert os.stat(workspace / "h").st_ino == os.stat(
            workspace / "realdir" / "file.txt").st_ino


def test_a_same_set_path_shape_conflict_does_not_replace_files(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    workspace = _workspace(tmp_path)
    (workspace / "keep.txt").write_text("keep")
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([
            ("a/b.txt", "new"),
            _sym("a", "."),
            ("keep.txt", "changed")]),
            mirror.plan(str(workspace), policy))
    assert (workspace / "keep.txt").read_text() == "keep"
    assert not (workspace / "a").exists()


def test_duplicate_rels_and_symlink_cycles_are_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    workspace = _workspace(tmp_path)
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([("dup.txt", "one"), ("dup.txt", "two")]),
                     mirror.plan(str(workspace), policy))
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([
            _sym("s1", "s2"), _sym("s2", "s1")]),
            mirror.plan(str(workspace), policy))
    assert not (workspace / "dup.txt").exists()


def test_a_hard_link_first_archive_has_the_same_error_class(tmp_path):
    import pytest
    from fabriek.plugin import BackendConfigurationError

    outside = tmp_path / "outside"
    outside.mkdir()
    workspace = _workspace(tmp_path)
    (workspace / "keep.txt").write_text("keep")
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendConfigurationError):
        mirror.apply(_raw_archive([
            _hard("escape/evil.txt", "escape/evil.txt"),
            _sym("a", "."),
            _sym("escape", "a/dir/../../outside")]),
            mirror.plan(str(workspace), policy))
    assert (workspace / "keep.txt").read_text() == "keep"


def test_a_directory_hard_link_source_is_rejected(tmp_path):
    import pytest
    from fabriek.plugin import BackendExecutionError

    workspace = _workspace(tmp_path)
    (workspace / "dir").mkdir()
    (workspace / "keep.txt").write_text("keep")
    policy = _policy(tmp_path)
    mirror = ExportMirror()
    with pytest.raises(BackendExecutionError):
        mirror.apply(_raw_archive([
            ("keep.txt", "changed"),
            _hard("hard.txt", "dir")]),
            mirror.plan(str(workspace), policy))
    assert (workspace / "keep.txt").read_text() == "keep"
