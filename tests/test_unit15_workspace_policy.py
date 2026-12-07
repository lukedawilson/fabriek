"""Unit-15: core-supplied workspace policy decoding."""

from __future__ import annotations

import json

import pytest

from fabriek.plugin import BackendConfigurationError

from fabriek_kubernetes.workspace.policy import WorkspacePolicyDecoder


def _metadata(policy):
    return {"workspace_policy": json.dumps(policy)}


def test_decodes_excludes_caches_write_paths_and_mounts(tmp_path):
    policy = {
        "format": 1,
        "state_dir": str(tmp_path / "state"),
        "exclude_paths": [".git", "dist"],
        "cache_paths": ["node_modules"],
        "write_paths": ["."],
        "steps": {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}},
    }
    decoded = WorkspacePolicyDecoder().decode(_metadata(policy), str(tmp_path))
    assert decoded.exclude_paths == (".git", "dist")
    assert decoded.cache_paths == ("node_modules",)
    mounts = decoded.mounts_for_step("dev")
    assert mounts[0].path == "." and mounts[0].mode == "rw"


def test_git_and_declared_caches_are_always_excluded(tmp_path):
    policy = {"format": 1, "state_dir": str(tmp_path), "exclude_paths": [],
              "cache_paths": ["node_modules"], "write_paths": ["."], "steps": {}}
    decoded = WorkspacePolicyDecoder().decode(_metadata(policy), str(tmp_path))
    assert decoded.is_excluded(".git")
    assert decoded.is_excluded(".git/config")
    assert decoded.is_excluded("node_modules/pkg/index.js")
    assert not decoded.is_excluded("src/app.py")


def test_empty_workspace_without_policy_resolves_to_empty(tmp_path):
    decoded = WorkspacePolicyDecoder().decode({}, str(tmp_path))
    assert decoded.empty


def test_non_empty_workspace_without_policy_fails(tmp_path):
    (tmp_path / "file.txt").write_text("x")
    with pytest.raises(BackendConfigurationError):
        WorkspacePolicyDecoder().decode({}, str(tmp_path))


def test_unsupported_format_fails(tmp_path):
    with pytest.raises(BackendConfigurationError):
        WorkspacePolicyDecoder().decode(
            _metadata({"format": 99, "state_dir": str(tmp_path)}), str(tmp_path))


def test_unknown_mount_mode_fails(tmp_path):
    policy = {"format": 1, "state_dir": str(tmp_path), "exclude_paths": [],
              "cache_paths": [], "write_paths": [],
              "steps": {"dev": {"mounts": [{"path": ".", "mode": "rwx"}]}}}
    with pytest.raises(BackendConfigurationError):
        WorkspacePolicyDecoder().decode(_metadata(policy), str(tmp_path))


def test_sync_exclude_glob_matches_at_depth(tmp_path):
    policy = {"format": 1, "state_dir": str(tmp_path),
              "exclude_paths": ["**/bin/**"], "cache_paths": [],
              "write_paths": ["."], "steps": {}}
    decoded = WorkspacePolicyDecoder().decode(_metadata(policy), str(tmp_path))
    assert decoded.is_excluded("src/bin/tool")
