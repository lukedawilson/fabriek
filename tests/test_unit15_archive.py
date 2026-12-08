"""Unit-15: filtered seed archive and member validation."""

from __future__ import annotations

import tarfile

import pytest

from fabriek.plugin import BackendConfigurationError

from fabriek_kubernetes.workspace.archive import WorkspaceArchive
from fabriek_kubernetes.workspace.policy import WorkspacePolicy


def _policy(tmp_path, *, excludes=(".git",), caches=()):
    return WorkspacePolicy(
        format=1, state_dir=str(tmp_path / "state"),
        exclude_paths=excludes, cache_paths=caches, write_paths=(".",))


def test_plan_excludes_git_gitignored_and_caches(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("x")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print(1)\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "pkg.js").write_text("x")
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "bundle.js").write_text("x")
    plan = WorkspaceArchive().plan_local(
        str(tmp_path), _policy(tmp_path, excludes=(".git", "dist"),
                               caches=("node_modules",)))
    assert plan.entries == ("src/app.py",)
    assert plan.total_bytes == len("print(1)\n")


def test_seed_stream_is_a_valid_tar_with_the_entries(tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    archive = WorkspaceArchive()
    plan = archive.plan_local(str(tmp_path), _policy(tmp_path))
    stream = archive.open_seed_stream(plan)
    with tarfile.open(fileobj=stream.stream, mode="r") as tar:
        names = tar.getnames()
        assert names == ["a.txt"]
        assert tar.extractfile("a.txt").read() == b"hello"


def test_validate_member_rejects_absolute_and_traversal(tmp_path):
    archive = WorkspaceArchive()
    for name in ("/etc/passwd", "../escape", "a/../../b"):
        with pytest.raises(BackendConfigurationError):
            archive.validate_member(name, str(tmp_path))


def test_validate_member_accepts_relative_file(tmp_path):
    assert WorkspaceArchive().validate_member("src/app.py", str(tmp_path)) == "src/app.py"


def test_no_git_repository_uses_local_plan(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert WorkspaceArchive().plan_commit(str(tmp_path), _policy(tmp_path)) is None


def test_commit_archive_filter_drops_excluded_members(tmp_path):
    import io
    import os

    policy = _policy(tmp_path, excludes=(".git",))
    raw_path = tmp_path / "raw.tar"
    with tarfile.open(raw_path, mode="w") as tar:
        for name, data in {".git/config": b"x", "src/app.py": b"print(1)\n"}.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    out_path, entries, total = WorkspaceArchive()._filter_tar(
        str(raw_path), policy)
    try:
        assert entries == ("src/app.py",)
        assert total == len(b"print(1)\n")
        with tarfile.open(out_path, mode="r") as tar:
            assert tar.getnames() == ["src/app.py"]
    finally:
        os.unlink(out_path)


def _git_repo(tmp_path):
    import subprocess

    def run(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True,
                       capture_output=True, text=True)

    run("init", "-q")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print(1)\n")
    run("add", "-A")
    run("commit", "-q", "-m", "seed")
    run("remote", "add", "origin", "https://github.com/example/repo.git")


def test_commit_plan_is_disk_backed_and_the_stream_owns_the_file(tmp_path):
    import os

    _git_repo(tmp_path)
    archive = WorkspaceArchive()
    plan = archive.plan_commit(str(tmp_path), _policy(tmp_path))
    assert plan is not None
    assert plan.content_path is not None
    assert os.path.isfile(plan.content_path)
    stream = archive.open_seed_stream(plan)
    try:
        assert not os.path.exists(plan.content_path)
        with tarfile.open(fileobj=stream.stream, mode="r") as tar:
            assert "src/app.py" in tar.getnames()
    finally:
        stream.close()


def test_plan_local_rejects_a_symlink_that_escapes(tmp_path):
    outside = tmp_path.parent / "outside-secret.txt"
    outside.write_text("secret")
    (tmp_path / "link.txt").symlink_to(outside)
    with pytest.raises(BackendConfigurationError):
        WorkspaceArchive().plan_local(str(tmp_path), _policy(tmp_path))


def test_archive_stream_owns_and_unlinks_its_temp_file(tmp_path):
    import os

    (tmp_path / "a.txt").write_text("hello")
    archive = WorkspaceArchive()
    plan = archive.plan_local(str(tmp_path), _policy(tmp_path))
    stream = archive.open_seed_stream(plan)
    assert os.path.exists(stream.path)
    stream.close()
    assert not os.path.exists(stream.path)


def test_archive_stream_unlinks_after_a_failure(tmp_path):
    import os

    (tmp_path / "a.txt").write_text("hello")
    archive = WorkspaceArchive()
    plan = archive.plan_local(str(tmp_path), _policy(tmp_path))
    stream = archive.open_seed_stream(plan)
    path = stream.path
    try:
        raise RuntimeError("exec failed")
    except RuntimeError:
        stream.close()
    assert not os.path.exists(path)


def test_symlink_entry_is_preserved_not_followed(tmp_path):
    (tmp_path / "target.txt").write_text("hello")
    (tmp_path / "link.txt").symlink_to("target.txt")
    archive = WorkspaceArchive()
    plan = archive.plan_local(str(tmp_path), _policy(tmp_path))
    assert "link.txt" in plan.entries
    stream = archive.open_seed_stream(plan)
    try:
        with tarfile.open(fileobj=stream.stream, mode="r") as tar:
            member = tar.getmember("link.txt")
            assert member.issym()
            assert member.linkname == "target.txt"
    finally:
        stream.close()


def test_modes_are_mapped_and_special_bits_stripped(tmp_path):
    import os

    from fabriek_kubernetes.workspace.archive import normalise_mode

    assert normalise_mode(0o664) == 0o644
    assert normalise_mode(0o4755) == 0o755
    (tmp_path / "regular.txt").write_text("x")
    archive = WorkspaceArchive()
    plan = archive.plan_local(str(tmp_path), _policy(tmp_path))
    stream = archive.open_seed_stream(plan)
    try:
        with tarfile.open(fileobj=stream.stream, mode="r") as tar:
            assert tar.getmember("regular.txt").mode == 0o644
    finally:
        stream.close()


def test_baseline_inventory_carries_mode_and_digest(tmp_path):
    import os

    (tmp_path / "a.txt").write_text("hello")
    os.chmod(tmp_path / "a.txt", 0o600)
    plan = WorkspaceArchive().plan_local(str(tmp_path), _policy(tmp_path))
    assert plan.baseline
    entry = plan.baseline[0]
    assert entry.path == "a.txt"
    assert entry.mode == 0o600
    assert len(entry.digest) == 64


def test_plan_local_rejects_absolute_symlinks_even_inside_the_workspace(tmp_path):
    (tmp_path / "target.txt").write_text("inside")
    (tmp_path / "link.txt").symlink_to(tmp_path / "target.txt")
    with pytest.raises(BackendConfigurationError, match="absolute target"):
        WorkspaceArchive().plan_local(str(tmp_path), _policy(tmp_path))


def test_commit_plan_falls_back_when_git_archive_omits_a_tracked_file(tmp_path):
    import subprocess

    _git_repo(tmp_path)
    (tmp_path / ".gitattributes").write_text("src/app.py export-ignore\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", ".gitattributes"],
                   check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "-m",
                    "export-ignore"], check=True, capture_output=True,
                   text=True)
    plan = WorkspaceArchive().plan_commit(str(tmp_path), _policy(tmp_path))
    assert plan is None


def test_plan_local_rejects_a_fifo_before_hashing(tmp_path, monkeypatch):
    import os
    import fabriek_kubernetes.workspace.archive as archive_module

    os.mkfifo(tmp_path / "pipe")

    def refuse_digest(path):
        raise AssertionError("hashed a non-regular workspace entry")

    monkeypatch.setattr(archive_module, "_digest", refuse_digest)
    with pytest.raises(BackendConfigurationError, match="regular"):
        WorkspaceArchive().plan_local(str(tmp_path), _policy(tmp_path))
