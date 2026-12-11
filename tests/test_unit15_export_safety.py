"""Export and transfer safety: exact seeds, validated inventory, no-follow apply."""

from __future__ import annotations

import io
import json
import os
import stat
import tarfile

import pytest
from hypothesis import given, strategies as st

from fabriek.plugin import (BackendConfigurationError, BackendExecutionError,
                            PluginConfig)
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.settings import SettingsResolver
from fabriek_kubernetes.workspace.archive import (
    STAGING_PREFIX,
    SeedArchive,
    SeedEntry,
    WorkspaceArchive,
    canonical_member,
)
from fabriek_kubernetes.workspace.baseline import (
    Baseline,
    BaselineClaim,
    BaselineEntry,
    BaselineHeader,
)
from fabriek_kubernetes.workspace.export import ExportMirror
from fabriek_kubernetes.workspace.policy import WorkspacePolicyDecoder
from fabriek_kubernetes.workspace.transfer import (
    ArchiveMember,
    ExportArchive,
    WorkspaceTransfer,
    parse_export_archive,
)
from tests.support.unit15_fake_gateway import (
    FakeClusterGateway,
    gnu_export_tar,
)

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _policy(write_paths=(".",), exclude=(".git",), state_dir="/state"):
    return WorkspacePolicyDecoder().decode({"workspace_policy": json.dumps({
        "format": 1, "state_dir": state_dir,
        "exclude_paths": list(exclude), "cache_paths": [],
        "write_paths": list(write_paths), "steps": {},
    })}, "/workspace")


def _tar(entries):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w",
                      format=tarfile.GNU_FORMAT) as tar:
        for entry in entries:
            info = tarfile.TarInfo(entry["name"])
            info.mode = entry.get("mode", 0o644)
            kind = entry.get("type", "file")
            if kind == "file":
                data = entry.get("data", b"")
                if isinstance(data, str):
                    data = data.encode()
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            elif kind == "dir":
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            elif kind == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = entry["target"]
                tar.addfile(info)
            elif kind == "fifo":
                info.type = tarfile.FIFOTYPE
                tar.addfile(info)
            elif kind == "device":
                info.type = tarfile.CHRTYPE
                info.devmajor = 1
                info.devminor = 3
                tar.addfile(info)
    return buffer.getvalue()


def _archive(data: bytes, workspace: str, policy) -> ExportArchive:
    members = parse_export_archive(data, policy=policy, workspace=workspace)
    return ExportArchive(stream=io.BytesIO(data), members=members,
                         valid=True, size_bytes=len(data))


def _empty_baseline(workspace):
    claim = BaselineClaim(
        run="run", session="s", entry="run", namespace="n", cluster_id="c",
        settings_hash="h", workspace=os.path.realpath(str(workspace)),
        pvc_name="pvc", pvc_uid="uid-1")
    return Baseline(
        header=BaselineHeader(1, "complete", "adopted", "", 0, "0", "0", "",
                              claim),
        entries=())


def _baseline_from_seed(seed, workspace):
    claim = BaselineClaim(
        run="run", session="s", entry="run", namespace="n", cluster_id="c",
        settings_hash="h", workspace=os.path.realpath(str(workspace)),
        pvc_name="pvc", pvc_uid="uid-1")
    header = BaselineHeader(1, "complete", "seed", seed.sha256,
                            seed.size_bytes, "0", "0", "", claim)
    entries = tuple(
        BaselineEntry(path=entry.path, kind=entry.kind, mode=entry.mode,
                      size=entry.size, sha256=entry.sha256,
                      link_target=entry.link_target)
        for entry in seed.entries)
    return Baseline(header=header, entries=entries)


def _apply(workspace, policy, data, *, baseline=None, fence=None):
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy)
    archive = _archive(data, str(workspace), policy)
    return mirror.apply(archive, plan, policy,
                        baseline if baseline is not None
                        else _empty_baseline(workspace),
                        fence if fence is not None else (lambda: None))


# --- canonicalizer -------------------------------------------------------

def test_canonical_member_strips_gnu_shape():
    assert canonical_member("././") == ""
    assert canonical_member(".") == ""
    assert canonical_member("./src/") == "src"
    assert canonical_member("./src/app.py") == "src/app.py"
    assert canonical_member("a//b") == "a/b"
    assert canonical_member("a/./b") == "a/b"


def test_canonical_member_rejects_unsafe_names():
    for name in ("/etc/passwd", "../x", "C:/x", "a\x00b"):
        with pytest.raises(BackendConfigurationError):
            canonical_member(name)


@given(st.lists(
    st.text(alphabet="abcXYZ019_-", min_size=1, max_size=6),
    min_size=1, max_size=4))
def test_canonical_member_is_idempotent_and_relative(segments):
    name = "/".join(segments) + "/"
    once = canonical_member(name)
    assert canonical_member(once) == once
    assert not once.startswith("/")
    assert ".." not in once.split("/")
    assert not once.endswith("/")


# --- seed snapshot -------------------------------------------------------

def test_build_seed_carries_typed_entries_and_exact_digests(tmp_path):
    (tmp_path / "file.txt").write_text("payload\n")
    os.chmod(tmp_path / "file.txt", 0o640)
    os.symlink("file.txt", tmp_path / "link")
    policy = _policy()
    plan = WorkspaceArchive().plan_local(str(tmp_path), policy)
    seed = WorkspaceArchive().build_seed(plan)
    by_path = {entry.path: entry for entry in seed.entries}
    regular = by_path["file.txt"]
    assert regular.kind == "file"
    assert regular.mode == 0o640
    assert regular.size == len(b"payload\n")
    assert regular.sha256
    assert regular.link_target == ""
    link = by_path["link"]
    assert link.kind == "symlink"
    assert link.size == 0
    assert link.sha256 == ""
    assert link.link_target == "file.txt"
    assert seed.size_bytes == len(seed.stream.getvalue())


def test_build_seed_streams_pre_edit_bytes(tmp_path):
    (tmp_path / "app.py").write_text("before\n")
    policy = _policy()
    plan = WorkspaceArchive().plan_local(str(tmp_path), policy)
    seed = WorkspaceArchive().build_seed(plan)
    expected = seed.stream.getvalue()
    expected_digest = seed.sha256
    (tmp_path / "app.py").write_text("after\n")
    gateway = FakeClusterGateway()
    transfer = WorkspaceTransfer(
        gateway, _settings(), _identity(), ManifestRenderer())
    transfer.seed(plan, seed)
    assert gateway.seeded == expected
    assert seed.sha256 == expected_digest
    assert b"after" not in gateway.seeded


def test_plan_local_includes_symlinks_without_following(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x")
    os.symlink("src/app.py", tmp_path / "file-link")
    os.symlink("missing.txt", tmp_path / "broken-link")
    os.symlink("src", tmp_path / "dir-link")
    policy = _policy()
    plan = WorkspaceArchive().plan_local(str(tmp_path), policy)
    paths = set(plan.entries)
    assert "file-link" in paths
    assert "broken-link" in paths
    assert "dir-link" in paths
    assert "src/app.py" in paths
    assert not any(path.startswith("dir-link/") for path in paths)
    assert WorkspaceArchive().estimate_bytes(plan) == len(b"x")


def test_plan_local_excludes_nested_git_and_staging_and_state(tmp_path):
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / ".git").write_text("gitlink")
    staging = tmp_path / f"{STAGING_PREFIX}abc"
    staging.mkdir()
    (staging / "junk").write_text("x")
    state = tmp_path / "state"
    state.mkdir()
    (state / "checkpoint").write_text("x")
    (tmp_path / "keep.txt").write_text("keep")
    policy = _policy(state_dir=str(state))
    plan = WorkspaceArchive().plan_local(str(tmp_path), policy)
    paths = set(plan.entries)
    assert "keep.txt" in paths
    assert "nested/.git" not in paths
    assert not any(path.startswith(STAGING_PREFIX) for path in paths)
    assert not any(path.startswith("state/") for path in paths)


# --- inventory validation ------------------------------------------------

def test_root_only_tar_is_a_valid_empty_inventory(tmp_path):
    data = gnu_export_tar({})
    members = parse_export_archive(data, policy=_policy(),
                                   workspace=str(tmp_path))
    assert members == ()


def test_valid_empty_tar_is_allowed_and_zero_bytes_raise(tmp_path):
    assert parse_export_archive(b"\x00" * 1024, policy=_policy(),
                                workspace=str(tmp_path)) == ()
    with pytest.raises(BackendExecutionError):
        parse_export_archive(b"", policy=_policy(), workspace=str(tmp_path))


def test_mid_member_truncation_raises(tmp_path):
    data = gnu_export_tar({"a.bin": b"x" * 4096})
    with pytest.raises(BackendExecutionError):
        parse_export_archive(data[:2048], policy=_policy(),
                             workspace=str(tmp_path))


def test_data_after_the_end_marker_raises(tmp_path):
    data = bytearray(gnu_export_tar({"a.txt": "x"}))
    data[-1] = 0x01
    with pytest.raises(BackendExecutionError):
        parse_export_archive(bytes(data), policy=_policy(),
                             workspace=str(tmp_path))


def _inflate_member_size(data: bytes, new_size: int) -> bytes:
    """Rewrite the last member's size field, fixing the header checksum."""
    buffer = bytearray(data)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        header = tar.getmembers()[-1].offset
    buffer[header + 124:header + 136] = (b"%011o" % new_size) + b"\x00"
    buffer[header + 148:header + 156] = b" " * 8
    checksum = sum(buffer[header:header + 512])
    buffer[header + 148:header + 156] = ("%06o\x00 " % checksum).encode()
    return bytes(buffer)


def test_member_data_overlapping_the_end_blocks_raises(tmp_path):
    data = _inflate_member_size(gnu_export_tar({"a.txt": "x"}), 2048)
    with pytest.raises(BackendExecutionError):
        parse_export_archive(data, policy=_policy(), workspace=str(tmp_path))


def test_git_and_staging_and_state_members_are_skipped(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    policy = _policy(state_dir=str(state))
    data = gnu_export_tar({
        "src/app.py": "x",
        ".git/config": "evil",
        "nested/.git": "evil",
        f"{STAGING_PREFIX}x/junk": "junk",
        "state/checkpoint": "cp",
    })
    paths = {member.path for member in parse_export_archive(
        data, policy=policy, workspace=str(tmp_path))}
    assert paths == {"src/app.py"}
    assert "nested/.git" not in paths


# --- apply semantics -----------------------------------------------------

def test_only_regular_files_are_written(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("secret")
    os.symlink(str(outside / "secret"), workspace / "link")
    policy = _policy()
    data = _tar([
        {"name": "file.txt", "data": "ok"},
        {"name": "dir", "type": "dir"},
        {"name": "link", "type": "symlink", "target": str(outside / "secret")},
        {"name": "pipe", "type": "fifo"},
        {"name": "dev", "type": "device"},
    ])
    report = _apply(workspace, policy, data)
    assert report.wrote == 1
    assert (workspace / "file.txt").read_text() == "ok"
    assert not (workspace / "dir").exists()
    assert (outside / "secret").read_text() == "secret"
    assert (workspace / "pipe").exists() is False
    assert not (workspace / "dev").exists()


def test_absent_seeded_path_is_deleted(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "keep.txt").write_text("seed-keep")
    (workspace / "gone.txt").write_text("seed-gone")
    policy = _policy()
    plan = WorkspaceArchive().plan_local(str(workspace), policy)
    seed = WorkspaceArchive().build_seed(plan)
    baseline = _baseline_from_seed(seed, workspace)
    data = gnu_export_tar({"keep.txt": "remote-keep"})
    report = _apply(workspace, policy, data, baseline=baseline)
    assert report.deleted == 1
    assert not (workspace / "gone.txt").exists()
    assert (workspace / "keep.txt").read_text() == "remote-keep"


def test_remote_write_overwrites_local_edit_and_keeps_local_only(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seed")
    (workspace / "local.txt").write_text("seed-local")
    policy = _policy()
    plan = WorkspaceArchive().plan_local(str(workspace), policy)
    seed = WorkspaceArchive().build_seed(plan)
    (workspace / "app.py").write_text("local-edit")
    (workspace / "local.txt").write_text("local-edit")
    baseline = _baseline_from_seed(seed, workspace)
    data = gnu_export_tar({"app.py": "remote"})
    report = _apply(workspace, policy, data, baseline=baseline)
    assert (workspace / "app.py").read_text() == "remote"
    assert (workspace / "local.txt").read_text() == "local-edit"
    assert report.deleted == 0
    assert any(note.path == "local.txt" for note in report.preserved)


def test_adopted_baseline_deletes_nothing(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    report = _apply(workspace, policy, gnu_export_tar({"a.txt": "x"}))
    assert report.deleted == 0
    assert "deleted=0" in report.detail


def test_nested_git_and_state_members_are_not_written(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    state = workspace / "state"
    state.mkdir()
    policy = _policy(state_dir=str(state))
    data = gnu_export_tar({
        "nested/.git": "evil", ".git/config": "evil",
        "state/checkpoint": "cp", "ok.txt": "ok"})
    _apply(workspace, policy, data)
    assert not (workspace / "nested" / ".git").exists()
    assert not (workspace / ".git").exists()
    assert not (workspace / "state" / "checkpoint").exists()
    assert (workspace / "ok.txt").read_text() == "ok"


def test_symlinked_ancestor_fails_and_leaves_outside_untouched(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(str(outside), workspace / "link")
    policy = _policy()
    data = gnu_export_tar({"link/evil.txt": "evil", "ok.txt": "ok"})
    with pytest.raises(BackendExecutionError):
        _apply(workspace, policy, data)
    assert not (outside / "evil.txt").exists()
    assert not (workspace / "ok.txt").exists()


def test_leaf_symlink_is_replaced_without_touching_target(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret").write_text("secret")
    os.symlink(str(outside / "secret"), workspace / "leaf")
    policy = _policy()
    _apply(workspace, policy, gnu_export_tar({"leaf": "replaced"}))
    assert not os.path.islink(workspace / "leaf")
    assert (workspace / "leaf").read_text() == "replaced"
    assert (outside / "secret").read_text() == "secret"


def test_directory_target_fails_before_any_write(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "blocked").mkdir()
    policy = _policy()
    data = gnu_export_tar({"blocked": "x", "ok.txt": "ok"})
    with pytest.raises(BackendExecutionError):
        _apply(workspace, policy, data)
    assert not (workspace / "ok.txt").exists()


def test_fifo_target_fails_before_any_write(tmp_path):
    if not hasattr(os, "mkfifo"):
        pytest.skip("POSIX FIFOs are unavailable")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    os.mkfifo(workspace / "blocked")
    policy = _policy()
    data = gnu_export_tar({"blocked": "x", "ok.txt": "ok"})
    with pytest.raises(BackendExecutionError):
        _apply(workspace, policy, data)
    assert not (workspace / "ok.txt").exists()


@pytest.mark.parametrize("mode", [0o444, 0o755, 0o000, 0o111])
def test_modes_round_trip(tmp_path, mode):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    data = _tar([{"name": "f", "data": "data", "mode": mode}])
    _apply(workspace, policy, data)
    assert stat.S_IMODE((workspace / "f").stat().st_mode) == mode


def test_special_bits_are_stripped(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    data = _tar([{"name": "f", "data": "x", "mode": 0o7755}])
    _apply(workspace, policy, data)
    assert stat.S_IMODE((workspace / "f").stat().st_mode) == 0o755


def test_mode_only_change_is_a_write(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "f").write_text("same")
    os.chmod(workspace / "f", 0o644)
    policy = _policy()
    data = _tar([{"name": "f", "data": "same", "mode": 0o600}])
    report = _apply(workspace, policy, data)
    assert report.wrote == 1
    assert stat.S_IMODE((workspace / "f").stat().st_mode) == 0o600


def test_unreadable_target_is_rewritten_every_export(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    data = _tar([{"name": "f", "data": "same", "mode": 0o000}])
    first = _apply(workspace, policy, data)
    assert first.wrote == 1
    second = _apply(workspace, policy, data)
    assert second.wrote == 1


def test_unchanged_readable_workspace_is_not_rewritten(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    data = _tar([{"name": "f", "data": "same", "mode": 0o444}])
    assert _apply(workspace, policy, data).wrote == 1
    second = _apply(workspace, policy, data)
    assert second.wrote == 0
    assert second.exported is False


# --- staging -------------------------------------------------------------

def test_default_staging_is_under_workspace_and_cleaned(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy)
    assert os.path.dirname(plan.staging_dir) == os.path.realpath(workspace)
    assert stat.S_IMODE(os.stat(plan.staging_dir).st_mode) == 0o700
    archive = _archive(gnu_export_tar({"a.txt": "x"}), str(workspace), policy)
    mirror.apply(archive, plan, policy, _empty_baseline(workspace),
                 lambda: None)
    assert not os.path.exists(plan.staging_dir)


def test_failure_cleans_staging(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "blocked").mkdir()
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy)
    archive = _archive(gnu_export_tar({"blocked": "x"}), str(workspace),
                       policy)
    with pytest.raises(BackendExecutionError):
        mirror.apply(archive, plan, policy, _empty_baseline(workspace),
                 lambda: None)
    assert not os.path.exists(plan.staging_dir)


def test_non_empty_supplied_staging_is_rejected(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    staging = workspace / "staging"
    staging.mkdir()
    (staging / "junk").write_text("x")
    with pytest.raises(BackendConfigurationError):
        ExportMirror().plan(str(workspace), _policy(),
                            staging_dir=str(staging))


def test_out_of_workspace_staging_is_rejected(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(BackendConfigurationError):
        ExportMirror().plan(str(workspace), _policy(),
                            staging_dir=str(outside / "staging"))


def test_symlink_staging_is_rejected(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = workspace / "real"
    target.mkdir()
    os.symlink(str(target), workspace / "staging")
    with pytest.raises(BackendConfigurationError):
        ExportMirror().plan(str(workspace), _policy(),
                            staging_dir=str(workspace / "staging"))


def test_fence_failure_after_preflight_writes_nothing(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = _policy()
    mirror = ExportMirror()
    plan = mirror.plan(str(workspace), policy)
    archive = _archive(gnu_export_tar({"a.txt": "x"}), str(workspace), policy)

    def _lost():
        raise RuntimeError("lease lost")

    with pytest.raises(RuntimeError):
        mirror.apply(archive, plan, policy, _empty_baseline(workspace),
                 _lost)
    assert not (workspace / "a.txt").exists()
    assert not os.path.exists(plan.staging_dir)


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def test_missing_end_blocks_raise(tmp_path):
    data = gnu_export_tar({"a.txt": "x"})
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        end = max(member.offset_data + member.size
                  for member in tar.getmembers())
    with pytest.raises(BackendExecutionError):
        parse_export_archive(data[:end], policy=_policy(),
                             workspace=str(tmp_path))


def test_gnu_shaped_names_normalize(tmp_path):
    data = gnu_export_tar({"src/app.py": "x"}, dirs=("src/",))
    paths = {member.path for member in parse_export_archive(
        data, policy=_policy(), workspace=str(tmp_path))}
    assert paths == {"src", "src/app.py"}
