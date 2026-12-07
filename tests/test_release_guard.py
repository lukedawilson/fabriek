from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "release_guard.py"
PUBLISH = ROOT / "tools" / "publish.py"

GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "Release Guard Test",
    "GIT_AUTHOR_EMAIL": "release-guard@example.com",
    "GIT_COMMITTER_NAME": "Release Guard Test",
    "GIT_COMMITTER_EMAIL": "release-guard@example.com",
}


def load_publish():
    spec = importlib.util.spec_from_file_location("publish_tool", PUBLISH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


publish = load_publish()


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=GIT_ENV,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return result


def guard(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        cwd=cwd,
        env=GIT_ENV,
        capture_output=True,
        text=True,
    )


def guard_ok(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    result = guard(cwd, *args)
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    return result


def guard_fail(
    cwd: Path, *args: str, match: str | None = None
) -> subprocess.CompletedProcess[str]:
    result = guard(cwd, *args)
    assert result.returncode == 1, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert result.stderr.startswith("release guard: "), result.stderr
    if match is not None:
        assert match in result.stderr, result.stderr
    return result


def read(repo: Path, path: str) -> str:
    return (repo / path).read_text()


def write(repo: Path, path: str, text: str) -> None:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def head(repo: Path, ref: str = "HEAD") -> str:
    return git(repo, "rev-parse", ref).stdout.strip()


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-m", message)
    return head(repo)


def make_repo(tmp_path: Path, version: str = "1.0.0") -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    write(repo, "pyproject.toml", f'[project]\nname = "demo"\nversion = "{version}"\n')
    write(
        repo,
        "CHANGELOG.md",
        f"# Changelog\n\n## [{version}] - 2026-01-01\n\n- Initial release.\n",
    )
    write(repo, "README.md", "# Demo\n")
    commit_all(repo, "initial")
    origin = tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", str(origin))
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-u", "origin", "main")
    return repo


def make_release_commit(
    repo: Path,
    version: str,
    *,
    date: str = "2026-02-02",
    description: str = "### Changed\n\n- Test release.",
    message: str | None = None,
    extra: dict[str, str] | None = None,
) -> str:
    base_pyproject = read(repo, "pyproject.toml")
    base_changelog = read(repo, "CHANGELOG.md")
    write(repo, "pyproject.toml", publish.bump_pyproject_text(base_pyproject, version))
    write(
        repo,
        "CHANGELOG.md",
        publish.render_changelog(base_changelog, version, date, description, []),
    )
    if extra:
        for path, text in extra.items():
            write(repo, path, text)
    return commit_all(repo, message or f"release: v{version}")


def make_branch(repo: Path, branch: str, base: str = "main") -> None:
    git(repo, "switch", "-c", branch, base)


def switch(repo: Path, branch: str) -> None:
    git(repo, "switch", branch)


def insert_raw_section(text: str, section: str) -> str:
    match = publish.RELEASE_HEADING.search(text)
    if match is None:
        head_text = text.rstrip("\n")
        return (head_text + "\n\n" if head_text else "") + section
    head_text = text[: match.start()]
    if head_text.strip():
        head_text = head_text.rstrip("\n") + "\n\n"
    return head_text + section + text[match.start():]


def remove_first_section(text: str) -> str:
    first = publish.RELEASE_HEADING.search(text)
    assert first is not None
    second = publish.RELEASE_HEADING.search(text, first.end())
    return text[: first.start()] + (text[second.start():] if second else "")


def make_repair_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = make_repo(tmp_path, version="1.2.1")
    initial = head(repo)
    git(repo, "tag", "v1.2.1", initial)
    base = make_release_commit(repo, "2.0.0")
    make_branch(repo, "chore/restore-release-metadata", base)
    write(
        repo,
        "pyproject.toml",
        publish.bump_pyproject_text(read(repo, "pyproject.toml"), "1.2.1"),
    )
    write(repo, "CHANGELOG.md", remove_first_section(read(repo, "CHANGELOG.md")))
    write(repo, "fabriek/.engine-version", "1.2.1\n")
    repair = commit_all(repo, "chore: restore 1.2.1 release metadata")
    switch(repo, "main")
    return repo, base, repair


class TestPrMode:
    def test_code_only_pr_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "feature")
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        result = guard_ok(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "feature",
            "--branch",
            "feature",
            "--title",
            "Add code",
        )
        assert "no release metadata change" in result.stdout

    def test_changelog_body_fix_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "feature")
        write(repo, "CHANGELOG.md", read(repo, "CHANGELOG.md").replace("Initial release.", "Initial release, clarified."))
        commit_all(repo, "docs: clarify")
        guard_ok(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "feature",
            "--branch",
            "feature",
            "--title",
            "Clarify changelog",
        )

    def test_date_only_edit_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "feature")
        write(repo, "CHANGELOG.md", read(repo, "CHANGELOG.md").replace("2026-01-01", "2026-01-02"))
        commit_all(repo, "docs: fix date")
        guard_ok(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "feature",
            "--branch",
            "feature",
            "--title",
            "Fix date",
        )

    def test_pyproject_dependency_change_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "feature")
        write(
            repo,
            "pyproject.toml",
            read(repo, "pyproject.toml").replace(
                'name = "demo"\n', 'name = "demo"\ndependencies = []\n'
            ),
        )
        commit_all(repo, "deps: add none")
        guard_ok(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "feature",
            "--branch",
            "feature",
            "--title",
            "Dependency change",
        )

    def test_stale_non_release_pr_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "feature")
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        feature = head(repo)
        switch(repo, "main")
        make_release_commit(repo, "1.1.0")
        guard_ok(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            feature,
            "--branch",
            "feature",
            "--title",
            "Stale code",
        )

    def test_stale_release_pr_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        release = make_release_commit(repo, "1.1.0")
        switch(repo, "main")
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code after release branch")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            release,
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="changed files",
        )

    def test_preamble_edit_on_release_pr_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        make_release_commit(repo, "1.1.0")
        write(
            repo,
            "CHANGELOG.md",
            read(repo, "CHANGELOG.md").replace("# Changelog\n\n", "# Changelog\n\nEdited preamble.\n\n", 1),
        )
        commit_all(repo, "docs: edit preamble")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
        )

    def test_version_bump_plus_code_file_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        make_release_commit(repo, "1.1.0")
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="changed files",
        )

    def test_changelog_heading_without_version_bump_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "feature")
        section = "## [1.1.0] - 2026-02-02\n\n- Note.\n\n"
        write(repo, "CHANGELOG.md", insert_raw_section(read(repo, "CHANGELOG.md"), section))
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "note without version bump")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "feature",
            "--branch",
            "feature",
            "--title",
            "Add note",
            match="greater",
        )

    def test_real_publish_prepare_branch_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        result = subprocess.run(
            [
                sys.executable,
                str(PUBLISH),
                "1.1.0",
                "--prepare",
                "--yes",
                "--no-pr",
                "--description",
                "### Changed\n\n- Test release.",
            ],
            cwd=repo,
            env=GIT_ENV,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        release = head(repo, "release/v1.1.0")
        guard_ok(
            repo,
            "pr",
            "--base",
            "origin/main",
            "--head",
            release,
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
        )

    def test_wrong_branch_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        make_release_commit(repo, "1.1.0")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "feature/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="branch",
        )

    def test_wrong_title_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        make_release_commit(repo, "1.1.0")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release v1.1.0",
            match="title",
        )

    def test_extra_file_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        make_release_commit(repo, "1.1.0")
        write(repo, "README.md", "# Demo changed\n")
        commit_all(repo, "docs: change readme")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="changed files",
        )

    def test_pyproject_dependency_edit_in_release_pr_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        base_pyproject = read(repo, "pyproject.toml")
        bumped = publish.bump_pyproject_text(base_pyproject, "1.1.0")
        write(
            repo,
            "pyproject.toml",
            bumped.replace('name = "demo"\n', 'name = "demo"\ndependencies = []\n'),
        )
        write(
            repo,
            "CHANGELOG.md",
            publish.render_changelog(
                read(repo, "CHANGELOG.md"),
                "1.1.0",
                "2026-02-02",
                "### Changed\n\n- Test release.",
                [],
            ),
        )
        commit_all(repo, "release: v1.1.0")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="pyproject",
        )

    def test_old_changelog_section_edit_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        make_release_commit(repo, "1.1.0")
        write(
            repo,
            "CHANGELOG.md",
            read(repo, "CHANGELOG.md").replace("Initial release.", "Initial release, rewritten."),
        )
        commit_all(repo, "docs: rewrite old section")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
        )

    def test_empty_new_section_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        write(repo, "pyproject.toml", publish.bump_pyproject_text(read(repo, "pyproject.toml"), "1.1.0"))
        section = "## [1.1.0] - 2026-02-02\n\n"
        write(repo, "CHANGELOG.md", insert_raw_section(read(repo, "CHANGELOG.md"), section))
        commit_all(repo, "release: v1.1.0")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="empty",
        )

    def test_lower_version_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path, version="2.0.0")
        make_branch(repo, "release/v1.1.0")
        make_release_commit(repo, "1.1.0")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="greater",
        )

    def test_non_canonical_version_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0-alpha1")
        write(
            repo,
            "pyproject.toml",
            read(repo, "pyproject.toml").replace('version = "1.0.0"', 'version = "1.1.0-alpha1"'),
        )
        commit_all(repo, "release: v1.1.0-alpha1")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0-alpha1",
            "--branch",
            "release/v1.1.0-alpha1",
            "--title",
            "release: v1.1.0-alpha1",
            match="canonical",
        )

    def test_heading_version_mismatch_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "release/v1.1.0")
        write(repo, "pyproject.toml", publish.bump_pyproject_text(read(repo, "pyproject.toml"), "1.1.0"))
        section = "## [1.2.0] - 2026-02-02\n\n- Wrong version.\n\n"
        write(repo, "CHANGELOG.md", insert_raw_section(read(repo, "CHANGELOG.md"), section))
        commit_all(repo, "release: v1.1.0")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "release/v1.1.0",
            "--branch",
            "release/v1.1.0",
            "--title",
            "release: v1.1.0",
            match="1.1.0",
        )

    def test_repair_shape_passes(self, tmp_path: Path) -> None:
        repo, base, repair = make_repair_repo(tmp_path)
        guard_ok(
            repo,
            "pr",
            "--base",
            base,
            "--head",
            repair,
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 1.2.1 release metadata",
        )

    def test_repair_extra_code_file_fails(self, tmp_path: Path) -> None:
        repo, base, repair = make_repair_repo(tmp_path)
        git(repo, "switch", "chore/restore-release-metadata")
        write(repo, "src.py", "print('hi')\n")
        repair = commit_all(repo, "code")
        guard_fail(
            repo,
            "pr",
            "--base",
            base,
            "--head",
            repair,
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 1.2.1 release metadata",
            match="changed files",
        )

    def test_repair_wrong_version_fails(self, tmp_path: Path) -> None:
        repo, base, repair = make_repair_repo(tmp_path)
        git(repo, "switch", "chore/restore-release-metadata")
        write(repo, "pyproject.toml", publish.bump_pyproject_text(read(repo, "pyproject.toml"), "1.1.0"))
        write(repo, "fabriek/.engine-version", "1.1.0\n")
        repair = commit_all(repo, "chore: restore 1.1.0 release metadata")
        guard_fail(
            repo,
            "pr",
            "--base",
            base,
            "--head",
            repair,
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 1.1.0 release metadata",
            match="highest",
        )

    def test_repair_changelog_keeps_base_section_fails(self, tmp_path: Path) -> None:
        repo, base, repair = make_repair_repo(tmp_path)
        git(repo, "switch", "chore/restore-release-metadata")
        write(repo, "CHANGELOG.md", git(repo, "show", f"{base}:CHANGELOG.md").stdout)
        repair = commit_all(repo, "chore: restore release metadata")
        guard_fail(
            repo,
            "pr",
            "--base",
            base,
            "--head",
            repair,
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 1.2.1 release metadata",
        )

    def test_repair_engine_version_mismatch_fails(self, tmp_path: Path) -> None:
        repo, base, repair = make_repair_repo(tmp_path)
        git(repo, "switch", "chore/restore-release-metadata")
        write(repo, "fabriek/.engine-version", "9.9.9\n")
        repair = commit_all(repo, "chore: restore release metadata")
        guard_fail(
            repo,
            "pr",
            "--base",
            base,
            "--head",
            repair,
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 1.2.1 release metadata",
            match="engine",
        )

    def test_repair_base_version_tagged_fails(self, tmp_path: Path) -> None:
        repo, base, repair = make_repair_repo(tmp_path)
        git(repo, "tag", "v2.0.0", base)
        guard_fail(
            repo,
            "pr",
            "--base",
            base,
            "--head",
            repair,
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 1.2.1 release metadata",
            match="tag",
        )

    def test_repair_section_removed_without_version_change_fails(self, tmp_path: Path) -> None:
        repo, base, repair = make_repair_repo(tmp_path)
        git(repo, "switch", "chore/restore-release-metadata")
        write(repo, "pyproject.toml", publish.bump_pyproject_text(read(repo, "pyproject.toml"), "2.0.0"))
        write(repo, "fabriek/.engine-version", "2.0.0\n")
        repair = commit_all(repo, "chore: restore release metadata")
        guard_fail(
            repo,
            "pr",
            "--base",
            base,
            "--head",
            repair,
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 2.0.0 release metadata",
            match="lower",
        )

    def test_repair_shaped_version_increase_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_branch(repo, "chore/restore-release-metadata")
        make_release_commit(repo, "1.1.0")
        guard_fail(
            repo,
            "pr",
            "--base",
            "main",
            "--head",
            "chore/restore-release-metadata",
            "--branch",
            "chore/restore-release-metadata",
            "--title",
            "chore: restore 1.1.0 release metadata",
            match="lower",
        )


def make_release_commit_with_pyproject_line(
    repo: Path, version: str, line: str
) -> str:
    base_pyproject = read(repo, "pyproject.toml")
    bumped = publish.bump_pyproject_text(base_pyproject, version)
    write(repo, "pyproject.toml", bumped.replace('name = "demo"\n', f'name = "demo"\n{line}'))
    write(
        repo,
        "CHANGELOG.md",
        publish.render_changelog(
            read(repo, "CHANGELOG.md"),
            version,
            "2026-02-02",
            "### Changed\n\n- Test release.",
            [],
        ),
    )
    return commit_all(repo, f"release: v{version}")


def run_publish_direct(repo: Path, version: str = "1.1.0", *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(PUBLISH),
            version,
            "--yes",
            "--description",
            "### Changed\n\n- Test release.",
            *extra,
        ],
        cwd=repo,
        env=GIT_ENV,
        capture_output=True,
        text=True,
    )


class TestCommitMode:
    def test_clean_release_commit_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit(repo, "1.1.0")
        guard_ok(repo, "commit", "--rev", "HEAD")

    def test_release_commit_with_dependency_edit_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit_with_pyproject_line(repo, "1.1.0", "dependencies = []\n")
        guard_fail(repo, "commit", "--rev", "HEAD", match="pyproject")

    def test_release_commit_with_code_file_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit(repo, "1.1.0", extra={"src.py": "print('hi')\n"})
        guard_fail(repo, "commit", "--rev", "HEAD", match="release commit")

    def test_dependency_commit_before_release_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        before = head(repo)
        write(
            repo,
            "pyproject.toml",
            read(repo, "pyproject.toml").replace(
                'name = "demo"\n', 'name = "demo"\ndependencies = []\n'
            ),
        )
        commit_all(repo, "deps: add none")
        make_release_commit(repo, "1.1.0")
        guard_fail(repo, "commit", "--rev", "HEAD", "--before", before, match="pyproject")

    def test_changelog_typo_commit_before_release_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        before = head(repo)
        write(repo, "CHANGELOG.md", read(repo, "CHANGELOG.md").replace("Initial release.", "Intial release."))
        commit_all(repo, "docs: typo")
        make_release_commit(repo, "1.1.0")
        guard_fail(repo, "commit", "--rev", "HEAD", "--before", before)

    def test_later_code_commit_without_before_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit(repo, "1.1.0")
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        guard_fail(repo, "commit", "--rev", "HEAD", match="release push changes files")

    def test_tag_push_release_plus_changelog_only_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit(repo, "1.1.0")
        write(
            repo,
            "CHANGELOG.md",
            read(repo, "CHANGELOG.md").replace(
                "- Test release.", "- Test release.\n- Follow-up note."
            ),
        )
        commit_all(repo, "docs: follow up")
        guard_ok(repo, "commit", "--rev", "HEAD")

    def test_tag_push_release_plus_code_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit(repo, "1.1.0")
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        guard_fail(repo, "commit", "--rev", "HEAD", match="release push changes files")

    def test_push_code_then_release_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        before = head(repo)
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        make_release_commit(repo, "1.1.0")
        guard_fail(repo, "commit", "--rev", "HEAD", "--before", before, match="release push changes files")

    def test_push_release_then_changelog_only_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        before = head(repo)
        make_release_commit(repo, "1.1.0")
        write(
            repo,
            "CHANGELOG.md",
            read(repo, "CHANGELOG.md").replace(
                "- Test release.", "- Test release.\n- Follow-up note."
            ),
        )
        commit_all(repo, "docs: follow up")
        guard_ok(repo, "commit", "--rev", "HEAD", "--before", before)

    def test_release_commit_without_changelog_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        write(repo, "pyproject.toml", publish.bump_pyproject_text(read(repo, "pyproject.toml"), "1.1.0"))
        commit_all(repo, "release: v1.1.0")
        guard_fail(repo, "commit", "--rev", "HEAD", match="release commit")

    def test_non_release_subject_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit(repo, "1.1.0", message="chore: release")
        guard_fail(repo, "commit", "--rev", "HEAD", match="subject")

    def test_non_canonical_version_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        write(
            repo,
            "pyproject.toml",
            read(repo, "pyproject.toml").replace('version = "1.0.0"', 'version = "1.1.0-alpha1"'),
        )
        commit_all(repo, "release: v1.1.0-alpha1")
        guard_fail(repo, "commit", "--rev", "HEAD", match="canonical")

    def test_subject_suffix_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        make_release_commit(repo, "1.1.0", message="release: v1.1.0-extra")
        guard_fail(repo, "commit", "--rev", "HEAD", match="subject")

    def test_lower_than_highest_tag_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        git(repo, "tag", "v2.0.0", "HEAD")
        make_release_commit(repo, "1.1.0")
        guard_fail(repo, "commit", "--rev", "HEAD", match="higher")

    def test_older_version_with_newer_descendant_tag_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        release = make_release_commit(repo, "1.1.0")
        git(repo, "tag", "v1.1.0", release)
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        git(repo, "tag", "v1.2.0", "HEAD")
        guard_fail(repo, "commit", "--rev", release, match="higher")

    def test_own_tag_excluded_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        release = make_release_commit(repo, "1.1.0")
        git(repo, "tag", "v1.1.0", release)
        guard_ok(repo, "commit", "--rev", release)

    def test_lower_than_before_version_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path, version="2.0.0")
        before = head(repo)
        make_release_commit(repo, "1.1.0")
        guard_fail(repo, "commit", "--rev", "HEAD", "--before", before, match="greater")


class TestDirectFlow:
    def test_clean_direct_flow_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        result = run_publish_direct(repo)
        assert result.returncode == 0, result.stderr
        assert git(repo, "tag", "--list", "v1.1.0").stdout.strip() == "v1.1.0"
        assert head(repo) == head(repo, "v1.1.0^{commit}")

    def test_dirty_code_file_fails_before_tag(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        write(repo, "src.py", "print('hi')\n")
        result = run_publish_direct(repo)
        assert result.returncode != 0
        assert git(repo, "tag", "--list", "v1.1.0").stdout.strip() == ""
        assert head(repo) != head(repo, "origin/main")

    def test_no_add_dirty_code_passes(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        write(repo, "src.py", "print('hi')\n")
        result = run_publish_direct(repo, "1.1.0", "--no-add")
        assert result.returncode == 0, result.stderr
        assert git(repo, "tag", "--list", "v1.1.0").stdout.strip() == "v1.1.0"
        assert head(repo) == head(repo, "v1.1.0^{commit}")
        assert "src.py" in git(repo, "status", "--porcelain").stdout

    def test_local_code_commit_before_release_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        write(repo, "src.py", "print('hi')\n")
        commit_all(repo, "code")
        result = run_publish_direct(repo)
        assert result.returncode != 0
        assert git(repo, "tag", "--list", "v1.1.0").stdout.strip() == ""

    def test_local_dependency_commit_before_release_fails(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path)
        write(
            repo,
            "pyproject.toml",
            read(repo, "pyproject.toml").replace(
                'name = "demo"\n', 'name = "demo"\ndependencies = []\n'
            ),
        )
        commit_all(repo, "deps: add none")
        result = run_publish_direct(repo)
        assert result.returncode != 0
        assert git(repo, "tag", "--list", "v1.1.0").stdout.strip() == ""


class TestWorkflowWiring:
    def test_ci_has_release_guard_job(self) -> None:
        data = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
        triggers = data["on"] if "on" in data else data[True]
        assert triggers["pull_request"]["types"] == [
            "opened", "synchronize", "reopened", "edited"
        ]
        assert data["permissions"] == {"contents": "read"}
        job = data["jobs"]["release-guard"]
        assert "pull_request" in job["if"]
        steps = job["steps"]
        checkout = next(step for step in steps if str(step.get("uses", "")).startswith("actions/checkout"))
        assert checkout["with"]["fetch-depth"] == 0
        install = next(step for step in steps if step.get("name") == "Install guard dependency")
        assert "pip install packaging" in install["run"]
        verify = next(step for step in steps if step.get("name") == "Verify release PRs are release-only")
        assert "release_guard.py pr" in verify["run"]
        assert verify["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
        assert verify["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"
        assert verify["env"]["HEAD_REF"] == "${{ github.head_ref }}"
        assert verify["env"]["PR_TITLE"] == "${{ github.event.pull_request.title }}"

    def test_release_workflow_guard_before_tag(self) -> None:
        data = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
        steps = data["jobs"]["release"]["steps"]
        checkout = next(step for step in steps if str(step.get("uses", "")).startswith("actions/checkout"))
        assert checkout["with"]["fetch-depth"] == 0
        assert checkout["with"]["fetch-tags"] is True
        names = [step.get("name") for step in steps]
        guard_index = names.index("Verify the release commit is release-only")
        tag_index = names.index("Create and push the release tag")
        install_index = names.index("Install guard dependency")
        assert install_index < guard_index < tag_index
        guard_step = steps[guard_index]
        assert "release_guard.py commit --rev HEAD --before" in guard_step["run"]
        assert guard_step["env"]["BEFORE"] == "${{ github.ref_type == 'branch' && github.event.before || '' }}"
        assert "pip install packaging" in steps[install_index]["run"]

