"""Shared gitignore resolver: real git repositories plus injected runners."""

from __future__ import annotations

import subprocess

import pytest

from fabriek.core.execution.boundary import SandboxError
from fabriek.core.execution.command import CmdResult
from fabriek.core.execution.gitignore import resolve_ignored_paths


class FakeRunner:
    """Scripted CommandRunner - the unit-test seam for git calls."""

    def __init__(self, *script):
        self.calls: list[list[str]] = []
        self.script = list(script)

    def run(self, argv: list[str], *, timeout: float | None,
            check: bool = False, input: str | None = None) -> CmdResult:
        self.calls.append(argv)
        if not self.script:
            return ok("")
        item = self.script[0]
        if len(self.script) > 1:
            self.script.pop(0)
        return item(argv) if callable(item) else item


class ExplodingRunner:
    """A runner that proves git was never invoked."""

    def __init__(self):
        self.calls: list[list[str]] = []

    def run(self, argv: list[str], *, timeout: float | None,
            check: bool = False, input: str | None = None) -> CmdResult:
        self.calls.append(argv)
        raise AssertionError("git must not run for a non-repository workspace")


def ok(stdout: str = "") -> CmdResult:
    return CmdResult(exit_code=0, stdout=stdout, stderr="")


def fail(code: int, stderr: str = "") -> CmdResult:
    return CmdResult(exit_code=code, stdout="", stderr=stderr)


def _git(cwd, *argv):
    return subprocess.run(["git", *argv], cwd=str(cwd), check=True,
                          capture_output=True, text=True)


def _init_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    return repo


class TestRealRepositories:
    def test_reports_gitignored_paths(self, tmp_path):
        repo = _init_repo(tmp_path)
        (repo / ".gitignore").write_text("__pycache__/\n.hypothesis/\n")
        (repo / "src" / "__pycache__").mkdir(parents=True)
        (repo / "src" / "__pycache__" / "mod.cpython-312.pyc").write_text("x")
        (repo / "src" / "mod.py").write_text("x")
        (repo / ".hypothesis").mkdir()
        (repo / ".hypothesis" / "x.json").write_text("x")
        ignored = resolve_ignored_paths(repo)
        assert "src/__pycache__/mod.cpython-312.pyc" in ignored
        assert ".hypothesis/x.json" in ignored
        assert "src/mod.py" not in ignored
        assert ".git" not in ignored

    def test_walk_root_checks_export_not_repo(self, tmp_path):
        repo = _init_repo(tmp_path)
        (repo / ".gitignore").write_text("__pycache__/\n")
        (repo / "tracked.py").write_text("x")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "init")
        walk = tmp_path / "export"
        (walk / "src" / "__pycache__").mkdir(parents=True)
        (walk / "src" / "__pycache__" / "mod.cpython-312.pyc").write_text("x")
        (walk / "src" / "mod.py").write_text("x")
        ignored = resolve_ignored_paths(repo, walk_root=walk)
        assert "src/__pycache__/mod.cpython-312.pyc" in ignored
        assert "src/mod.py" not in ignored

    def test_tracked_file_matching_pattern_not_ignored(self, tmp_path):
        repo = _init_repo(tmp_path)
        (repo / ".gitignore").write_text("*.pyc\n")
        (repo / "mod.pyc").write_text("x")
        _git(repo, "add", "-f", "mod.pyc")
        _git(repo, "commit", "-qm", "init")
        ignored = resolve_ignored_paths(repo)
        assert "mod.pyc" not in ignored

    def test_single_batched_git_subprocess(self, tmp_path):
        repo = _init_repo(tmp_path)
        (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n")
        (repo / "a.pyc").write_text("x")
        (repo / "b").mkdir()
        (repo / "b" / "c.pyc").write_text("x")
        (repo / "mod.py").write_text("x")

        class RecordingRunner:
            def __init__(self):
                self.calls = []

            def run(self, argv, *, timeout=None, check=False, input=None):
                self.calls.append((argv, input))
                return ok("a.pyc\0b/c.pyc\0")

        runner = RecordingRunner()
        resolve_ignored_paths(repo, runner=runner)
        assert len(runner.calls) == 1
        argv, payload = runner.calls[0]
        assert argv == ["git", "-C", str(repo), "check-ignore", "--stdin", "-z"]
        assert "a.pyc" in payload and "mod.py" in payload


class TestRepositoryDetection:
    def test_non_repository_strict_raises_for_a_non_empty_workspace(
            self, tmp_path):
        ws = tmp_path / "plain"
        ws.mkdir()
        (ws / "f.py").write_text("x")
        with pytest.raises(SandboxError, match="git check-ignore failed"):
            resolve_ignored_paths(ws)

    def test_non_repository_strict_false_is_empty_without_git(self, tmp_path):
        ws = tmp_path / "plain"
        ws.mkdir()
        (ws / "f.py").write_text("x")
        runner = ExplodingRunner()
        assert resolve_ignored_paths(ws, runner=runner,
                                     strict=False) == frozenset()
        assert runner.calls == []

    def test_empty_workspace_is_empty_in_both_modes(self, tmp_path):
        ws = tmp_path / "empty"
        ws.mkdir()
        runner = ExplodingRunner()
        assert resolve_ignored_paths(ws, runner=runner) == frozenset()
        assert resolve_ignored_paths(
            ws, runner=runner, strict=False) == frozenset()
        assert runner.calls == []

    @pytest.mark.parametrize("strict", [True, False])
    def test_gitfile_present_and_git_missing_raises_in_both_modes(
            self, tmp_path, strict):
        ws = tmp_path / "worktree"
        ws.mkdir()
        (ws / ".git").write_text("gitdir: /elsewhere\n")
        (ws / "f.py").write_text("x")
        with pytest.raises(SandboxError, match="git check-ignore failed"):
            resolve_ignored_paths(ws, runner=FakeRunner(fail(127, "no git")),
                                  strict=strict)

    @pytest.mark.parametrize("strict", [True, False])
    def test_git_dir_present_and_scan_failing_raises_in_both_modes(
            self, tmp_path, strict):
        ws = tmp_path / "worktree"
        (ws / ".git").mkdir(parents=True)
        (ws / "f.py").write_text("x")
        with pytest.raises(SandboxError, match="git check-ignore failed"):
            resolve_ignored_paths(
                ws, runner=FakeRunner(fail(128, "fatal: not a repository")),
                strict=strict)


def test_nested_workspace_inside_a_repository_uses_its_gitignore(tmp_path):
    repo = _init_repo(tmp_path)
    (repo / ".gitignore").write_text("*.log\n")
    nested = repo / "pkg"
    nested.mkdir()
    (nested / "a.log").write_text("x")

    assert resolve_ignored_paths(nested) == frozenset({"a.log"})
    assert resolve_ignored_paths(nested, strict=False) == frozenset({"a.log"})
