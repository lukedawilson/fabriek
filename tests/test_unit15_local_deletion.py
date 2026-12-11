"""Local deletion reconciliation through the production export entry point."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.errors import LeaseLostError
from fabriek_kubernetes.workspace import safefs
from fabriek_kubernetes.workspace.archive import WorkspaceArchive
from fabriek_kubernetes.workspace.baseline import (
    Baseline,
    BaselineClaim,
    BaselineEntry,
    BaselineHeader,
)
from fabriek_kubernetes.workspace.deletion import (
    PathNote,
    delete_absent,
)
from fabriek_kubernetes.workspace.export import ExportMirror
from fabriek_kubernetes.workspace.policy import WorkspacePolicyDecoder
from fabriek_kubernetes.workspace.transfer import (
    ExportArchive,
    parse_export_archive,
)
from tests.support.unit15_fake_gateway import gnu_export_tar

IMAGE = "registry.example/step@sha256:" + "a" * 64


def _policy(tmp_path, write_paths=(".",), state_dir=".state"):
    return WorkspacePolicyDecoder().from_document({
        "format": 1, "state_dir": state_dir, "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": list(write_paths), "steps": {}},
        str(tmp_path))


def _claim(workspace):
    return BaselineClaim(
        run="run", session="sess", entry="run", namespace="fabriek",
        cluster_id="cluster", settings_hash="hash",
        workspace=os.path.realpath(str(workspace)), pvc_name="pvc",
        pvc_uid="uid-1")


def _baseline(workspace, paths, kinds=None):
    kinds = kinds or {}
    entries = []
    for path in paths:
        full = os.path.join(str(workspace), *path.split("/"))
        kind = kinds.get(path, "file")
        info = os.lstat(full)
        if kind == "symlink":
            entries.append(BaselineEntry(
                path, "symlink", stat.S_IMODE(info.st_mode), 0, "",
                os.readlink(full)))
        else:
            data = open(full, "rb").read()
            entries.append(BaselineEntry(
                path, "file", stat.S_IMODE(info.st_mode), len(data),
                hashlib.sha256(data).hexdigest(), ""))
    return Baseline(
        BaselineHeader(1, "complete", "seed", "a" * 64, 32, "0", "0", "",
                       _claim(workspace)),
        tuple(entries))


def _remote(workspace, policy, **kwargs):
    data = gnu_export_tar(**kwargs)
    members = parse_export_archive(data, policy=policy,
                                   workspace=str(workspace))
    return ExportArchive(stream=io.BytesIO(data), members=members,
                         valid=True, size_bytes=len(data))


def _apply(workspace, policy, remote, baseline, fence=None):
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy)
    return mirror.apply(remote, plan, policy, baseline,
                        fence if fence is not None
                        else (lambda: None))


def _seed_and_baseline(workspace, policy):
    plan = WorkspaceArchive().plan_local(str(workspace), policy)
    seed = WorkspaceArchive().build_seed(plan)
    return Baseline(
        BaselineHeader(1, "complete", "seed", seed.sha256, seed.size_bytes,
                       "0", "0", "", _claim(workspace)),
        tuple(BaselineEntry(e.path, e.kind, e.mode, e.size, e.sha256,
                            e.link_target) for e in seed.entries))


def test_absent_remote_and_unchanged_file_deletes(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "gone.txt").write_text("seed\n")
    (workspace / "keep.txt").write_text("keep\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    report = _apply(workspace, policy,
                    _remote(workspace, policy, files={"keep.txt": "keep\n"}),
                    baseline)
    assert report.deleted == 1
    assert not (workspace / "gone.txt").exists()
    assert (workspace / "keep.txt").read_text() == "keep\n"


def test_remote_file_in_new_directory_writes_after_mkdir_at(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    report = _apply(workspace, policy,
                    _remote(workspace, policy, files={"src/app.py": "hi\n"}),
                    baseline)
    assert report.wrote == 1
    assert (workspace / "src" / "app.py").read_text() == "hi\n"


def test_present_remote_preserves_and_src_dot_normalizes(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    report = _apply(workspace, policy,
                    _remote(workspace, policy, files={"src/./app.py": "x"}),
                    baseline)
    assert report.deleted == 0
    assert (workspace / "src" / "app.py").exists()


def test_local_edit_is_preserved_as_modified(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    (workspace / "app.py").write_text("edited\n")
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert (workspace / "app.py").read_text() == "edited\n"
    assert any(note.path == "app.py" and note.reason == "modified"
               for note in report.preserved)


def test_mode_only_change_is_preserved(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    os.chmod(workspace / "app.py", 0o600)
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert any(note.path == "app.py" and note.reason == "mode"
               for note in report.preserved)


def test_special_mode_bit_change_is_preserved(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    os.chmod(workspace / "app.py", 0o4600)
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert any(note.path == "app.py" and note.reason == "mode"
               for note in report.preserved)


def test_new_local_file_is_untouched(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "seeded.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    (workspace / "new.py").write_text("new\n")
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert (workspace / "new.py").read_text() == "new\n"
    assert report.deleted == 1


def test_directory_fifo_socket_and_device_are_preserved(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    for name in ("dir", "pipe", "sock", "dev"):
        (workspace / name).write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    (workspace / "dir").unlink()
    (workspace / "dir").mkdir()
    (workspace / "dir" / "child.txt").write_text("keep\n")
    (workspace / "pipe").unlink()
    os.mkfifo(workspace / "pipe")
    (workspace / "sock").unlink()
    server = None
    try:
        import socket
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(workspace / "sock"))
    except (AttributeError, OSError):
        os.symlink("sock-target", workspace / "sock")
    (workspace / "dev").unlink()
    os.symlink("dev-target", workspace / "dev")
    try:
        report = _apply(workspace, policy, _remote(workspace, policy),
                        baseline)
    finally:
        if server is not None:
            server.close()
    assert report.deleted == 0
    assert (workspace / "dir" / "child.txt").read_text() == "keep\n"
    assert (workspace / "pipe").exists()
    assert any(note.reason == "not a regular file"
               for note in report.preserved)


def test_unchanged_symlink_deletes_and_outside_target_survives(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret\n")
    os.symlink(str(outside), workspace / "link")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 1
    assert not os.path.lexists(workspace / "link")
    assert outside.read_text() == "secret\n"


def test_retargeted_symlink_is_preserved(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    os.symlink("a", workspace / "link")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    (workspace / "link").unlink()
    os.symlink("b", workspace / "link")
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert os.readlink(workspace / "link") == "b"
    assert any(note.reason == "retargeted" for note in report.preserved)


def test_kind_change_is_preserved(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "item").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    (workspace / "item").unlink()
    os.symlink("target", workspace / "item")
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert os.path.islink(workspace / "item")
    assert any(note.reason == "kind changed" for note in report.preserved)


def test_nested_git_component_is_never_deleted(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / ".git").mkdir(parents=True)
    (workspace / ".git" / "HEAD").write_text("ref\n")
    (workspace / "src" / ".git").mkdir(parents=True)
    (workspace / "src" / ".git" / "config").write_text("cfg\n")
    policy = _policy(tmp_path)
    baseline = _baseline(workspace, [".git/HEAD", "src/.git/config"])
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert (workspace / ".git" / "HEAD").exists()
    assert (workspace / "src" / ".git" / "config").exists()


def test_state_directory_path_is_preserved(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / ".state").mkdir(parents=True)
    (workspace / ".state" / "record").write_text("state\n")
    policy = _policy(tmp_path, state_dir=str(workspace / ".state"))
    baseline = _baseline(workspace, [".state/record"])
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert (workspace / ".state" / "record").exists()


def test_outside_write_paths_is_preserved(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "other.txt").write_text("x\n")
    policy = _policy(tmp_path, write_paths=("src",))
    baseline = _baseline(workspace, ["other.txt"])
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert (workspace / "other.txt").exists()
    assert any(note.reason == "not deletable" for note in report.skipped)


@pytest.mark.parametrize("mode", [0o000, 0o111])
def test_unreadable_file_is_preserved_without_raising(tmp_path, mode):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    os.chmod(workspace / "app.py", mode)
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert (workspace / "app.py").exists()


def test_valid_empty_inventory_deletes_all_unchanged_files(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "a.py").write_text("a\n")
    (workspace / "src" / "b.py").write_text("b\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 2
    assert not (workspace / "src" / "a.py").exists()
    assert not (workspace / "src" / "b.py").exists()


def test_invalid_archive_refuses_before_any_change(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    archive = ExportArchive(stream=io.BytesIO(b""), members=(), valid=False,
                            size_bytes=0)
    with pytest.raises(BackendExecutionError):
        _apply(workspace, policy, archive, baseline)
    assert (workspace / "app.py").read_text() == "seed\n"


def test_typed_remote_member_counts_as_present(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    report = _apply(workspace, policy,
                    _remote(workspace, policy, dirs=("app.py",),), baseline)
    assert report.deleted == 0
    assert (workspace / "app.py").read_text() == "seed\n"


def test_symlinked_ancestor_preserves_and_outside_target_is_untouched(
        tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "d").mkdir(parents=True)
    (workspace / "d" / "file.txt").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file.txt").write_text("seed\n")
    shutil.rmtree(workspace / "d")
    os.symlink(outside, workspace / "d")
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert (outside / "file.txt").read_text() == "seed\n"
    assert os.path.islink(workspace / "d")


def test_file_edited_after_the_digest_is_preserved(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    real_stat = safefs.stat_at
    calls = {"n": 0}

    def stat_at(dir_fd, name):
        if name == "app.py":
            calls["n"] += 1
            if calls["n"] == 2:
                (workspace / "app.py").write_text("edited after digest\n")
        return real_stat(dir_fd, name)

    monkeypatch.setattr(safefs, "stat_at", stat_at)
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert (workspace / "app.py").read_text() == "edited after digest\n"


def test_symlink_retargeted_after_the_readlink_is_preserved(tmp_path,
                                                            monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    os.symlink("a", workspace / "link")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    real_stat = safefs.stat_at
    calls = {"n": 0}

    def stat_at(dir_fd, name):
        if name == "link":
            calls["n"] += 1
            if calls["n"] == 2:
                (workspace / "link").unlink()
                os.symlink("b", workspace / "link")
        return real_stat(dir_fd, name)

    monkeypatch.setattr(safefs, "stat_at", stat_at)
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert os.readlink(workspace / "link") == "b"


def test_final_stat_immediately_precedes_unlink(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    calls: list[str] = []
    real_stat = safefs.stat_at
    real_unlink = safefs.unlink_at

    def stat_at(dir_fd, name):
        calls.append("stat")
        return real_stat(dir_fd, name)

    def unlink_at(dir_fd, name):
        calls.append("unlink")
        return real_unlink(dir_fd, name)

    monkeypatch.setattr(safefs, "stat_at", stat_at)
    monkeypatch.setattr(safefs, "unlink_at", unlink_at)
    _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert not (workspace / "app.py").exists()
    index = calls.index("unlink")
    assert calls[index - 1] == "stat"


def _many_files(workspace, count):
    for index in range(count):
        (workspace / f"f{index:03d}.txt").write_text(f"{index}\n")


def test_fence_before_each_chunk_and_once_after(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _many_files(workspace, 10)
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    calls = {"n": 0}

    def fence():
        calls["n"] += 1

    deleted = delete_absent(
        workspace_real=os.path.realpath(str(workspace)),
        state_dir=str(workspace / ".state"), policy=policy,
        baseline=baseline, present=frozenset(), fence=fence, notes=[])
    assert deleted == 10
    assert calls["n"] == 2

    workspace2 = tmp_path / "ws2"
    workspace2.mkdir()
    _many_files(workspace2, 130)
    baseline2 = _seed_and_baseline(workspace2, policy)
    calls2 = {"n": 0}

    def fence2():
        calls2["n"] += 1

    deleted2 = delete_absent(
        workspace_real=os.path.realpath(str(workspace2)),
        state_dir=str(workspace2 / ".state"), policy=policy,
        baseline=baseline2, present=frozenset(), fence=fence2, notes=[])
    assert deleted2 == 130
    assert calls2["n"] == 4


def test_fence_loss_mid_chunk_reports_the_prefix(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _many_files(workspace, 130)
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    calls = {"n": 0}

    def fence():
        calls["n"] += 1
        if calls["n"] >= 2:
            raise LeaseLostError("lost")

    notes: list[PathNote] = []
    with pytest.raises(LeaseLostError):
        delete_absent(
            workspace_real=os.path.realpath(str(workspace)),
            state_dir=str(workspace / ".state"), policy=policy,
            baseline=baseline, present=frozenset(), fence=fence,
            notes=notes)
    remaining = [p for p in workspace.iterdir() if p.is_file()]
    assert len(remaining) == 66, "the first 64-path chunk completed"


def test_fence_loss_during_apply_attaches_a_partial_report(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _many_files(workspace, 130)
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    calls = {"n": 0}

    def fence():
        calls["n"] += 1
        if calls["n"] >= 3:
            raise LeaseLostError("lost")

    with pytest.raises(LeaseLostError) as caught:
        _apply(workspace, policy, _remote(workspace, policy), baseline,
               fence=fence)
    report = caught.value.partial
    assert report is not None
    assert report.complete is False
    assert report.deleted == 64
    remaining = [p for p in workspace.iterdir() if p.is_file()]
    assert len(remaining) == 66
    assert not any(p.name.startswith(".fabriek-staging-")
                   for p in workspace.iterdir())


def test_second_export_of_an_unchanged_workspace_is_a_noop(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("remote\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    remote = _remote(workspace, policy, files={"app.py": "remote\n"})
    first = _apply(workspace, policy, remote, baseline)
    second = _apply(workspace, policy,
                    _remote(workspace, policy, files={"app.py": "remote\n"}),
                    baseline)
    assert first.exported is False
    assert second.exported is False
    assert (workspace / "app.py").read_text() == "remote\n"


def test_missing_ancestor_is_a_noop_not_a_skip(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "subdir").mkdir(parents=True)
    (workspace / "subdir" / "gone.txt").write_text("seed\n")
    policy = _policy(tmp_path)
    baseline = _seed_and_baseline(workspace, policy)
    shutil.rmtree(workspace / "subdir")
    report = _apply(workspace, policy, _remote(workspace, policy), baseline)
    assert report.deleted == 0
    assert report.preserved == ()
    assert report.skipped == ()
    assert report.exported is False
