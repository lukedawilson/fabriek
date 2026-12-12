"""Workspace policy, filtered archive, and volume preservation."""

from __future__ import annotations

import json

import pytest

from fabriek.plugin import BackendConfigurationError, PluginConfig
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.settings import SettingsResolver
from fabriek_kubernetes.workspace.archive import WorkspaceArchive, validate_member
from fabriek_kubernetes.workspace.policy import WorkspacePolicyDecoder
from fabriek_kubernetes.workspace.volume import RunVolume
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _policy_doc(state_dir="/state"):
    return json.dumps({
        "format": 1,
        "state_dir": state_dir,
        "exclude_paths": [".git", "dist"],
        "cache_paths": ["node_modules"],
        "write_paths": ["."],
        "steps": {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}},
    })


def test_decode_valid_policy():
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy_doc()}, "/workspace")
    assert policy.format == 1
    assert policy.is_excluded(".git/config")
    assert policy.is_excluded("node_modules/x")
    assert policy.is_excluded("dist/out.js")
    assert not policy.is_excluded("src/app.py")
    assert policy.mounts_for_step("dev")[0].mode == "rw"
    assert policy.is_export_path("src/app.py")


def test_decode_unknown_key_rejected():
    doc = json.loads(_policy_doc())
    doc["scope"] = "x"
    with pytest.raises(BackendConfigurationError):
        WorkspacePolicyDecoder().decode(
            {"workspace_policy": json.dumps(doc)}, "/workspace")


def test_decode_bad_format_rejected():
    doc = json.loads(_policy_doc())
    doc["format"] = 2
    with pytest.raises(BackendConfigurationError):
        WorkspacePolicyDecoder().decode(
            {"workspace_policy": json.dumps(doc)}, "/workspace")


def test_decode_bad_mount_mode_rejected():
    doc = json.loads(_policy_doc())
    doc["steps"]["dev"]["mounts"][0]["mode"] = "rx"
    with pytest.raises(BackendConfigurationError):
        WorkspacePolicyDecoder().decode(
            {"workspace_policy": json.dumps(doc)}, "/workspace")


def test_empty_workspace_resolves_empty_policy(tmp_path):
    policy = WorkspacePolicyDecoder().decode({}, str(tmp_path))
    assert policy.exclude_paths == ()


def test_non_empty_workspace_without_policy_rejected(tmp_path):
    (tmp_path / "file.txt").write_text("x")
    with pytest.raises(BackendConfigurationError):
        WorkspacePolicyDecoder().decode({}, str(tmp_path))


def test_archive_excludes_git_caches_and_state(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("git")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("x")
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "out.js").write_text("x")
    state = tmp_path / "state"
    state.mkdir()
    (state / "checkpoint").write_text("x")
    (tmp_path / "keep.txt").write_text("keep")
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy_doc(state_dir=str(state))},
        str(tmp_path))
    plan = WorkspaceArchive().plan_local(str(tmp_path), policy)
    assert "keep.txt" in plan.entries
    assert not any(entry.startswith(".git") for entry in plan.entries)
    assert not any(entry.startswith("node_modules") for entry in plan.entries)
    assert not any(entry.startswith("dist") for entry in plan.entries)
    assert not any(entry.startswith("state") for entry in plan.entries)


def test_archive_member_validation():
    with pytest.raises(BackendConfigurationError):
        validate_member("/etc/passwd", "/workspace")
    with pytest.raises(BackendConfigurationError):
        validate_member("../escape", "/workspace")
    assert validate_member("src/app.py", "/workspace") == "src/app.py"


def _volume(tmp_path):
    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="run", session="sess", entry="run",
                                namespace="fabriek")
    return RunVolume(FakeClusterGateway(), settings, identity,
                     ManifestRenderer())


def test_explicit_size_smaller_than_estimate_fails(tmp_path):
    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE, "workspace_size": "1Mi"}))
    identity = ResourceIdentity(run="run", session="sess", entry="run",
                                namespace="fabriek")
    volume = RunVolume(FakeClusterGateway(), settings, identity,
                       ManifestRenderer())
    with pytest.raises(BackendConfigurationError):
        volume.plan_size(10 * 1024 * 1024)


def test_preservation_matrix():
    volume = _volume(None)
    assert volume.can_delete() is True  # no job started
    volume.mark_workspace_changed()
    assert volume.can_delete() is False
    volume.record_export_completed()
    assert volume.can_delete() is True
    volume.mark_workspace_changed()  # later job resets export
    assert volume.can_delete() is False
    volume.record_abandoned()
    assert volume.can_delete() is True


def test_non_expandable_storage_class_fails_loudly():
    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="run", session="sess", entry="run",
                                namespace="fabriek")
    gateway = FakeClusterGateway()
    gateway.storage_class_expandable = False
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    volume.ensure(0)
    with pytest.raises(BackendConfigurationError):
        volume.ensure(10 * 1024 * 1024)


def test_plan_commit_requires_a_clean_public_repo(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x\n")
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy_doc()}, str(tmp_path))
    assert WorkspaceArchive().plan_commit(str(tmp_path), policy) is None


def test_volume_state_carries_uid_and_prepared_marker(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.workspace.volume import RunVolume

    pvc = PvcState(name="pvc", namespace="fabriek", requested_size="1Gi",
                   uid="uid-123", labels={"fabriek.io/run": "run"},
                   annotations={"fabriek.io/prepared": "0"})
    state = RunVolume.volume_state(pvc)
    assert state.uid == "uid-123"
    assert state.prepared is True, "the annotation presence marks prepared"
    assert state.generation == 0, "generation 0 is the legacy marker"
    assert state.quarantine is False


def test_quarantine_wins_over_prepared_in_the_volume_state():
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.workspace.volume import RunVolume

    pvc = PvcState(name="pvc", namespace="fabriek", requested_size="1Gi",
                   uid="uid-1",
                   annotations={"fabriek.io/prepared": "1",
                                "fabriek.io/quarantine": "run"})
    state = RunVolume.volume_state(pvc)
    assert state.prepared is True
    assert state.quarantine is True


def test_mark_prepared_writes_the_generation_annotation(tmp_path):
    volume = _volume(tmp_path)
    volume.ensure(0)
    pvc = volume.mark_prepared(3)
    assert pvc.annotations["fabriek.io/prepared"] == "3"
    assert volume.state is pvc


def test_plan_local_uses_lstat_for_symlinks(tmp_path):
    import os
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("data")
    os.symlink("src/app.py", tmp_path / "file-link")
    os.symlink("missing", tmp_path / "broken-link")
    os.symlink("src", tmp_path / "dir-link")
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy_doc()}, str(tmp_path))
    archive = WorkspaceArchive()
    plan = archive.plan_local(str(tmp_path), policy)
    paths = set(plan.entries)
    assert {"file-link", "broken-link", "dir-link"} <= paths
    assert not any(path.startswith("dir-link/") for path in paths)
    assert archive.estimate_bytes(plan) == len(b"data")


def test_plan_local_excludes_a_nested_git_file(tmp_path):
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / ".git").write_text("gitlink")
    (tmp_path / "nested" / ".gitignore").write_text("x")
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy_doc()}, str(tmp_path))
    plan = WorkspaceArchive().plan_local(str(tmp_path), policy)
    assert "nested/.git" not in plan.entries
    assert "nested/.gitignore" in plan.entries
