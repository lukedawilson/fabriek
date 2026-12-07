"""Workspace-policy builder: shape, determinism, exclusions, and handoff JSON."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from fabriek.core.config import PipelineConfig
from fabriek.core.execution.boundary import SandboxError
from fabriek.core.execution.command import CmdResult
from fabriek.core.paths import path_excluded
from fabriek.core.workspace_policy import (
    _collapse_ignored,
    build_workspace_policy,
    workspace_policy_json,
)


class FailingRunner:
    def __init__(self, code: int = 128, stderr: str = "fatal: not a repository"):
        self.code = code
        self.stderr = stderr

    def run(self, argv: list[str], *, timeout: float | None,
            check: bool = False, input: str | None = None) -> CmdResult:
        return CmdResult(exit_code=self.code, stdout="", stderr=self.stderr)


def _cfg(*, caches=None, sync_excludes=None, steps=None) -> PipelineConfig:
    return PipelineConfig.model_validate({
        "name": "policy",
        "llm": {
            "model": "openai/deepseek-flash",
            "base_url": "https://api.deepseek.com",
            "api_key_env": "TEST_LLM_KEY",
        },
        "agents_dir": "sdk_agents",
        "deps_policy": "open",
        "caches": caches or [],
        "sync_excludes": sync_excludes or [],
        "steps": steps or [
            {"name": "dev", "agent": "dev",
             "mounts": [{"path": ".", "mode": "rw"},
                        {"path": "docs", "mode": "ro"}]},
            {"name": "review", "agent": "review",
             "mounts": [{"path": "docs", "mode": "ro"}]},
        ],
    })


def _init_repo(path: Path) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=str(path), check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=str(path),
                   check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=str(path),
                   check=True)
    return path


def test_policy_shape_and_non_git_workspace(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "notes.txt").write_text("not a repository\n")
    state_dir = tmp_path / "state"
    cfg = _cfg(caches=["node_modules"],
               sync_excludes=["**/bin/**", "qa/.artifacts"])

    policy = build_workspace_policy(cfg, workspace=workspace,
                                    state_dir=state_dir)

    assert policy["format"] == 1
    assert policy["state_dir"] == str(state_dir)
    assert policy["exclude_paths"][0] == ".git"
    assert "**/bin/**" in policy["exclude_paths"]
    assert "qa/.artifacts" in policy["exclude_paths"]
    assert policy["cache_paths"] == ["node_modules"]
    assert policy["write_paths"] == ["."]
    assert policy["steps"]["dev"]["mounts"] == [
        {"path": ".", "mode": "rw"},
        {"path": "docs", "mode": "ro"},
    ]
    assert policy["steps"]["review"]["mounts"] == [
        {"path": "docs", "mode": "ro"},
    ]


def test_state_dir_is_converted_to_str_and_not_resolved(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = build_workspace_policy(_cfg(), workspace=workspace,
                                    state_dir=Path("relative-state"))
    assert policy["state_dir"] == "relative-state"

    default = Path.home() / ".fabriek" / "runs" / "abc123"
    policy = build_workspace_policy(_cfg(), workspace=workspace,
                                    state_dir=default)
    assert policy["state_dir"] == str(default)
    assert Path(policy["state_dir"]).is_absolute()


def test_real_git_workspace_collapses_ignored_tree(tmp_path):
    workspace = _init_repo(tmp_path / "ws")
    (workspace / ".gitignore").write_text("node_modules/\n")
    (workspace / "README.md").write_text("tracked\n")
    (workspace / "node_modules" / "pkg").mkdir(parents=True)
    for index in range(20):
        (workspace / "node_modules" / "pkg" / f"file{index}.js").write_text("x")

    encoded = workspace_policy_json(_cfg(), workspace=workspace,
                                    state_dir=tmp_path / "state")
    policy = json.loads(encoded)

    assert "node_modules" in policy["exclude_paths"]
    assert not any(path.startswith("node_modules/")
                   for path in policy["exclude_paths"])
    print(f"workspace_policy bytes={len(encoded.encode('ascii'))} "
          f"paths={len(policy['exclude_paths'])}")
    assert len(encoded.encode("ascii")) < 4000


def test_json_is_deterministic_ascii_and_round_trips(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "caf\u00e9.txt").write_text("x")
    cfg = _cfg(sync_excludes=["qa/.artifacts"])
    first = workspace_policy_json(cfg, workspace=workspace,
                                  state_dir=tmp_path / "state")
    second = workspace_policy_json(cfg, workspace=workspace,
                                   state_dir=tmp_path / "state")
    assert first == second
    assert first.isascii()
    assert "\\u" not in first
    assert json.loads(first) == build_workspace_policy(
        cfg, workspace=workspace, state_dir=tmp_path / "state")


def test_no_read_write_mounts_yields_empty_write_paths(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    cfg = _cfg(steps=[{"name": "review", "agent": "review",
                       "mounts": [{"path": "docs", "mode": "ro"}]}])
    policy = build_workspace_policy(cfg, workspace=workspace,
                                    state_dir=tmp_path / "state")
    assert policy["write_paths"] == []


def test_no_mount_step_contributes_nothing(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    cfg = _cfg(steps=[{"name": "brief", "agent": "brief"},
                      {"name": "dev", "agent": "dev",
                       "mounts": [{"path": "src", "mode": "rw"}]}])
    policy = build_workspace_policy(cfg, workspace=workspace,
                                    state_dir=tmp_path / "state")
    assert policy["steps"]["brief"] == {"mounts": []}
    assert policy["write_paths"] == ["src"]


def test_write_paths_are_a_first_declaration_order_union(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    cfg = _cfg(steps=[
        {"name": "dev", "agent": "dev",
         "mounts": [{"path": "src", "mode": "rw"},
                    {"path": "docs", "mode": "ro"}]},
        {"name": "review", "agent": "review",
         "mounts": [{"path": "docs", "mode": "rw"},
                    {"path": "src", "mode": "rw"}]},
    ])
    policy = build_workspace_policy(cfg, workspace=workspace,
                                    state_dir=tmp_path / "state")
    assert policy["write_paths"] == ["src", "docs"]
    assert policy["steps"]["dev"]["mounts"][1] == {
        "path": "docs", "mode": "ro"}
    assert policy["steps"]["review"]["mounts"][0] == {
        "path": "docs", "mode": "rw"}


def test_wildcard_sync_excludes_survive_and_match(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = build_workspace_policy(
        _cfg(sync_excludes=["**/bin/**"]), workspace=workspace,
        state_dir=tmp_path / "state")
    excludes = policy["exclude_paths"]
    assert "**/bin/**" in excludes
    assert path_excluded("src/proj/bin/output.dll", excludes) is True
    assert path_excluded("src/proj/lib/output.dll", excludes) is False


def test_failing_git_scan_raises_sandbox_error(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / ".git").mkdir(parents=True)
    (workspace / "f.py").write_text("x")
    with pytest.raises(SandboxError, match="git check-ignore failed"):
        build_workspace_policy(_cfg(), workspace=workspace,
                               state_dir=tmp_path / "state",
                               runner=FailingRunner())


def test_gitignored_glob_metacharacters_keep_literal_and_subtree_semantics(tmp_path):
    workspace = _init_repo(tmp_path / "ws")
    (workspace / ".gitignore").write_text("report\\[1\\].txt\ncache\\[1\\]/\n")
    (workspace / "report[1].txt").write_text("x")
    (workspace / "report1.txt").write_text("x")
    (workspace / "cache[1]").mkdir()
    (workspace / "cache[1]" / "x.txt").write_text("x")
    (workspace / "cache1").mkdir()
    (workspace / "cache1" / "x.txt").write_text("x")

    policy = build_workspace_policy(_cfg(), workspace=workspace,
                                    state_dir=tmp_path / "state")
    excludes = policy["exclude_paths"]

    assert path_excluded("report[1].txt", excludes) is True
    assert path_excluded("report1.txt", excludes) is False
    assert path_excluded("cache[1]/x.txt", excludes) is True
    assert path_excluded("cache1/x.txt", excludes) is False


def test_inside_state_dir_is_excluded_before_sync_excludes_and_equality_fails(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    state = workspace / "state"
    state.mkdir()
    cfg = _cfg(sync_excludes=["qa/.artifacts"])

    policy = build_workspace_policy(cfg, workspace=workspace, state_dir=state)
    assert policy["state_dir"] == str(state)
    assert policy["exclude_paths"] == [".git", "state", "qa/.artifacts"]

    outside = tmp_path / "outside-state"
    policy = build_workspace_policy(cfg, workspace=workspace,
                                    state_dir=outside)
    assert policy["exclude_paths"] == [".git", "qa/.artifacts"]

    with pytest.raises(SandboxError, match="state"):
        build_workspace_policy(cfg, workspace=workspace, state_dir=workspace)


def test_collapse_ignored_scales_to_independent_paths():
    paths = frozenset(f"logs/file-{index}.log" for index in range(5000))
    assert _collapse_ignored(paths) == sorted(paths)
