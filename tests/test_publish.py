"""Tests for tools/publish.py - the release-cut script behind /publish.

All tests drive the real CLI via subprocess against temporary git repositories
with a local bare remote, so commit/tag/push run for real without network or
mocks. File edits are verified by reading the files back (tomllib for
pyproject), never by trusting stdout.
"""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
PUBLISH = REPO_ROOT / "tools" / "publish.py"

PYPROJECT_TMPL = """[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "fabriek"
version = "{version}"
description = "test"
requires-python = ">=3.12"
"""

CHANGELOG_TMPL = """# Changelog

## [0.2.0] - 2026-10-19

### Added

- test entry
"""


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=check,
        env={**os.environ,
             "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"},
    )


def make_repo(tmp_path: Path, version: str = "0.2.0",
              commits: tuple = ()) -> tuple[Path, Path]:
    """A git repo with pyproject+CHANGELOG committed, a local bare remote,
    and optional extra commits as (filename, content, message) tuples."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(PYPROJECT_TMPL.format(version=version))
    (repo / "CHANGELOG.md").write_text(CHANGELOG_TMPL)
    _git(repo, "init", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: initial")
    for filename, content, msg in commits:
        (repo / filename).write_text(content)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", msg)
    bare = tmp_path / "bare.git"
    _git(tmp_path, "init", "--bare", str(bare))
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-u", "origin", "main")
    return repo, bare


def run_publish(repo: Path, *args: str, yes: bool = True,
                stdin=None, input=None) -> subprocess.CompletedProcess:
    """Drive the CLI. Real cuts pass --yes by default so they skip the
    release-note confirmation prompt; pass yes=False with stdin=DEVNULL
    (closed) or input='y\\n' (typed answer) to test the prompt."""
    cmd = [sys.executable, str(PUBLISH), "--cwd", str(repo)]
    if yes:
        cmd.append("--yes")
    cmd.extend(args)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        stdin=stdin,
        input=input,
        env={**os.environ,
             "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"},
    )


def read_version(repo: Path) -> str:
    return tomllib.loads((repo / "pyproject.toml").read_text())["project"]["version"]


def read_changelog(repo: Path) -> str:
    return (repo / "CHANGELOG.md").read_text()


def tags(repo: Path) -> list[str]:
    return _git(repo, "tag", "--list").stdout.split()


def last_subject(repo: Path) -> str:
    return _git(repo, "log", "-1", "--pretty=format:%s").stdout


class TestVersionResolution:
    def test_major_bump(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--major")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "1.0.0"
        assert tags(repo) == ["v1.0.0"]

    def test_minor_bump(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--minor")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.3.0"
        assert tags(repo) == ["v0.3.0"]

    def test_patch_bump(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.1"
        assert tags(repo) == ["v0.2.1"]

    def test_major_finalises_rc_of_x_0_0(self, tmp_path):
        repo, _ = make_repo(tmp_path, version="1.0.0rc1")
        proc = run_publish(repo, "--major")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "1.0.0"
        assert tags(repo) == ["v1.0.0"]

    def test_patch_on_rc_bumps_patch(self, tmp_path):
        repo, _ = make_repo(tmp_path, version="1.0.0rc1")
        proc = run_publish(repo, "--patch")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "1.0.1"

    def test_explicit_rc_version(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "1.0.0rc1")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "1.0.0rc1"
        assert tags(repo) == ["v1.0.0rc1"]

    def test_non_canonical_version_rejected(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "1.0.0-rc.1")
        assert proc.returncode != 0
        assert "1.0.0rc1" in proc.stderr

    def test_lower_version_rejected(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "0.1.0")
        assert proc.returncode != 0
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []

    def test_same_version_refused_by_release_guard(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "0.2.0")
        assert proc.returncode != 0
        assert "greater" in proc.stderr
        assert tags(repo) == []

    def test_v_prefix_accepted(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "v0.3.0")
        assert proc.returncode == 0, proc.stderr
        assert tags(repo) == ["v0.3.0"]


class TestVersionClash:
    """A version can only be cut once. A target whose tag already exists is
    refused before anything is written: the late failure (git tag -a after
    the release commit) leaves a half-release in the tree and burns a full
    cut cycle."""

    def test_existing_tag_refused_for_explicit_version(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "v0.3.0")
        proc = run_publish(repo, "0.3.0")
        assert proc.returncode != 0
        assert "already tagged" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert last_subject(repo) == "chore: initial"
        assert "## [0.3.0]" not in read_changelog(repo)

    def test_existing_tag_refused_for_bump_selector(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "v0.3.0")
        proc = run_publish(repo, "--minor")
        assert proc.returncode != 0
        assert "already tagged" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert last_subject(repo) == "chore: initial"

    def test_remote_only_tag_refused(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "v0.3.0")
        _git(repo, "push", "origin", "v0.3.0")
        _git(repo, "tag", "-d", "v0.3.0")
        proc = run_publish(repo, "0.3.0")
        assert proc.returncode != 0
        assert "origin" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert last_subject(repo) == "chore: initial"

    def test_dry_run_refuses_tag_clash(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "v0.3.0")
        proc = run_publish(repo, "0.3.0", "--dry-run")
        assert proc.returncode != 0
        assert "already tagged" in proc.stderr
        assert read_version(repo) == "0.2.0"


class TestChangelog:
    def test_description_is_inserted_before_newest_release(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--minor", "-m", "Ship it")
        assert proc.returncode == 0, proc.stderr
        text = read_changelog(repo)
        section = text[text.index("## [0.3.0]"):text.index("## [0.2.0]")]
        assert text.index("## [0.3.0]") < text.index("## [0.2.0]")
        assert "- Ship it" in section
        assert "## [Unreleased]" not in text
        assert read_version(repo) == "0.3.0"

    def test_inferred_from_git_history(self, tmp_path):
        repo, _ = make_repo(
            tmp_path,
            commits=(("a.txt", "a", "feat: alpha"), ("b.txt", "b", "fix: beta")),
        )
        proc = run_publish(repo, "--minor")
        assert proc.returncode == 0, proc.stderr
        text = read_changelog(repo)
        section = text[text.index("## [0.3.0]"):text.index("## [0.2.0]")]
        assert "feat: alpha" in section
        assert "fix: beta" in section

    def test_dirty_tree_without_no_add_refused(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "extra.txt").write_text("uncommitted")
        proc = run_publish(repo, "--patch")
        assert proc.returncode != 0
        assert "release commit changes files other than" in proc.stderr
        assert tags(repo) == []
        assert "extra.txt" not in read_changelog(repo)
        assert "extra.txt" in _git(repo, "show", "--stat", "--oneline",
                                   "HEAD").stdout

    def test_changelog_without_release_heading_appends_after_intro(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "CHANGELOG.md").write_text("# Changelog\n\nIntro.\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "intro only")
        _git(repo, "push", "origin", "main")
        proc = run_publish(repo, "--patch", "-m", "First release")
        assert proc.returncode == 0, proc.stderr
        text = read_changelog(repo)
        assert text.startswith("# Changelog\n\nIntro.\n\n## [0.2.1]")
        assert "## [Unreleased]" not in text

    def test_multiline_description_is_used_as_body(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        body = (
            "### Changed\n\n"
            "- add the kernel sandbox\n\n"
            "### Consumer adoption\n\n"
            "- add `env: ENV` to every verdict\n"
        )
        proc = run_publish(repo, "--patch", "-m", body)
        assert proc.returncode == 0, proc.stderr
        text = read_changelog(repo)
        section = text[text.index("## [0.2.1]"):text.index("## [0.2.0]")]
        assert "### Changed\n\n- add the kernel sandbox" in section
        assert "### Consumer adoption\n\n- add `env: ENV` to every verdict" in section
        assert "- ### Changed" not in section
        assert section.count("### Changed") == 1

    def test_no_description_and_no_history_fails(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "v0.2.0")
        proc = run_publish(repo, "--patch")
        assert proc.returncode != 0
        assert "pass --description" in proc.stderr

    def test_existing_changelog_section_refused(self, tmp_path):
        """A stale section for the target version (an old era's heading)
        would be duplicated by the new release section; the release workflow
        extracts notes by heading, so the clash is refused up front."""
        repo, _ = make_repo(tmp_path)
        (repo / "CHANGELOG.md").write_text(
            read_changelog(repo) + "\n## [0.3.0] - 2026-01-01\n\n- old note\n"
        )
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "stale section")
        proc = run_publish(repo, "0.3.0")
        assert proc.returncode != 0
        assert "CHANGELOG.md" in proc.stderr
        assert "0.3.0" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert last_subject(repo) == "stale section"

    def test_dry_run_shows_rendered_section(self, tmp_path):
        """The dry run is the notes preview: it prints the rendered release
        section so the /publish flow can ask for approval before the cut."""
        repo, _ = make_repo(tmp_path, commits=(("a.txt", "a\n", "feat: alpha"),))
        proc = run_publish(repo, "--patch", "--dry-run", yes=False)
        assert proc.returncode == 0, proc.stderr
        assert "Release notes to be written:" in proc.stdout
        assert "## [0.2.1]" in proc.stdout
        assert "feat: alpha" in proc.stdout


class TestReleaseConfirmation:
    def test_closed_stdin_without_yes_fails(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", yes=False, stdin=subprocess.DEVNULL)
        assert proc.returncode != 0
        assert "--yes" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []
        assert last_subject(repo) == "chore: initial"

    def test_declined_confirmation_aborts(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", yes=False, input="n\n")
        assert proc.returncode != 0
        assert "aborted" in proc.stderr.lower()
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []
        assert last_subject(repo) == "chore: initial"

    def test_confirmed_cut_proceeds(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", yes=False, input="y\n")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.1"
        assert tags(repo) == ["v0.2.1"]

    def test_prompt_shows_rendered_entry(self, tmp_path):
        repo, _ = make_repo(tmp_path, commits=(("a.txt", "a", "feat: alpha"),))
        proc = run_publish(repo, "--patch", yes=False, input="y\n")
        assert proc.returncode == 0, proc.stderr
        assert "## [0.2.1]" in proc.stdout
        assert "feat: alpha" in proc.stdout

    def test_yes_flag_skips_prompt(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", yes=True, stdin=subprocess.DEVNULL)
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.1"

    def test_dry_run_needs_no_confirmation(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", "--dry-run", yes=False,
                           stdin=subprocess.DEVNULL)
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []


class TestConsumerAdoption:
    def test_marker_without_adoption_section_fails(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(
            repo, "--patch",
            "-m", "feat: construct plan 031-qa-environmental-verdict.md",
        )
        assert proc.returncode != 0
        assert "Consumer adoption" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []

    def test_marker_with_adoption_section_passes(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        body = (
            "### Changed\n\n"
            "- feat: construct plan 031-qa-environmental-verdict.md\n\n"
            "### Consumer adoption\n\n"
            "- qa verdict steps must add `env: ENV` to their verdicts map\n"
        )
        proc = run_publish(repo, "--patch", "-m", body)
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.1"

    def test_plan_number_reference_without_marker_passes(self, tmp_path):
        """Number-only plan mentions do not trigger the gate: consumers need
        the concrete list of changes in the subsection, not plan references."""
        repo, _ = make_repo(tmp_path)
        proc = run_publish(
            repo, "--patch", "--dry-run",
            "-m", "fix: 056 slug matching in the loader",
        )
        assert proc.returncode == 0, proc.stderr

    def test_no_marker_passes_without_section(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", "-m", "feat: add kernel sandbox")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.1"

    def test_dry_run_refuses_violating_entry(self, tmp_path):
        """The dry run is the pre-cut gate: it runs the same refusal checks
        as the real cut, so a violating entry is caught before anything is
        written, committed, or tagged."""
        repo, _ = make_repo(tmp_path)
        proc = run_publish(
            repo, "--patch", "--dry-run",
            "-m", "feat: construct plan 031-qa-environmental-verdict.md",
        )
        assert proc.returncode != 0
        assert "Consumer adoption" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []
        assert last_subject(repo) == "chore: initial"

    def test_dry_run_passes_violation_free_entry(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(
            repo, "--patch", "--dry-run", "-m", "feat: add kernel sandbox",
        )
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.0"

    def test_dry_run_refuses_same_version_cut(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "0.2.0", "--dry-run")
        assert proc.returncode != 0
        assert "version change" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []
        assert last_subject(repo) == "chore: initial"

    def test_dry_run_refuses_pending_non_release_file(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "pending.txt").write_text("work in flight")
        proc = run_publish(repo, "--patch", "--dry-run")
        assert proc.returncode != 0
        assert "release commit changes files other than" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []
        assert last_subject(repo) == "chore: initial"

    def test_dry_run_no_add_allows_pending_non_release_file(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "pending.txt").write_text("work in flight")
        proc = run_publish(repo, "--patch", "--dry-run", "--no-add")
        assert proc.returncode == 0, proc.stderr
        assert "pending.txt" in proc.stdout
        assert read_version(repo) == "0.2.0"

class TestGitOps:
    def test_commit_tag_and_push(self, tmp_path):
        repo, bare = make_repo(tmp_path)
        proc = run_publish(repo, "--minor")
        assert proc.returncode == 0, proc.stderr
        assert last_subject(repo) == "release: v0.3.0"
        assert tags(repo) == ["v0.3.0"]
        refs = _git(repo, "ls-remote", str(bare)).stdout
        assert "refs/tags/v0.3.0" in refs
        assert "refs/heads/main" in refs

    def test_commit_refuses_pending_changes(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "pending.txt").write_text("work in flight")
        proc = run_publish(repo, "--patch")
        assert proc.returncode != 0
        assert "release commit changes files other than" in proc.stderr
        assert tags(repo) == []
        assert "pending.txt" in _git(repo, "show", "--stat", "--oneline",
                                     "HEAD").stdout

    def test_detached_head_fails(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "checkout", "--detach")
        proc = run_publish(repo, "--patch")
        assert proc.returncode != 0
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []

    def test_not_a_git_repo_fails(self, tmp_path):
        repo = tmp_path / "plain"
        repo.mkdir()
        (repo / "pyproject.toml").write_text(PYPROJECT_TMPL.format(version="0.2.0"))
        (repo / "CHANGELOG.md").write_text(CHANGELOG_TMPL)
        proc = run_publish(repo, "--patch")
        assert proc.returncode != 0
        assert "git" in proc.stderr.lower()

    def test_dry_run_changes_nothing(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        before_pyproject = (repo / "pyproject.toml").read_text()
        before_changelog = (repo / "CHANGELOG.md").read_text()
        proc = run_publish(repo, "--minor", "--dry-run")
        assert proc.returncode == 0, proc.stderr
        assert "v0.3.0" in proc.stdout
        assert (repo / "pyproject.toml").read_text() == before_pyproject
        assert (repo / "CHANGELOG.md").read_text() == before_changelog
        assert tags(repo) == []
        assert last_subject(repo) == "chore: initial"


class TestNoAdd:
    def test_no_add_excludes_unstaged_files(self, tmp_path):
        """--no-add commits only the files publish.py writes; the WIP stays
        uncommitted in the tree instead of being swept into the release."""
        repo, _ = make_repo(tmp_path, commits=(("extra.txt", "old\n",
                                                "feat: alpha"),))
        (repo / "extra.txt").write_text("dirty\n")
        proc = run_publish(repo, "--patch", "--no-add")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.1"
        assert "v0.2.1" in tags(repo)
        assert last_subject(repo) == "release: v0.2.1"
        committed = _git(repo, "show", "--pretty=format:", "--name-only",
                         "HEAD").stdout.split()
        assert "pyproject.toml" in committed
        assert "CHANGELOG.md" in committed
        assert "extra.txt" not in committed
        assert (repo / "extra.txt").read_text() == "dirty\n"
        assert "extra.txt" in _git(repo, "status", "--porcelain").stdout

    def test_no_add_dry_run_reports_exclusion(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "extra.txt").write_text("dirty\n")
        proc = run_publish(repo, "--patch", "--dry-run", "--no-add",
                           yes=False)
        assert proc.returncode == 0, proc.stderr
        assert "excluded from the release commit" in proc.stdout


class TestPrepare:
    def test_prepare_creates_release_branch_without_tag(self, tmp_path):
        repo, bare = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "0.2.1"
        assert "## [0.2.1]" in read_changelog(repo)
        assert _git(repo, "rev-parse", "--abbrev-ref",
                    "HEAD").stdout.strip() == "release/v0.2.1"
        assert last_subject(repo) == "release: v0.2.1"
        assert tags(repo) == []
        refs = _git(repo, "ls-remote", str(bare)).stdout
        assert "refs/heads/release/v0.2.1" in refs
        assert "refs/tags/v0.2.1" not in refs
        assert "release/v0.2.1" in proc.stdout

    def test_prepare_never_sweeps_uncommitted_files(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "wip.txt").write_text("wip\n")
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode == 0, proc.stderr
        committed = set(_git(repo, "show", "--pretty=format:", "--name-only",
                             "HEAD").stdout.split())
        assert committed == {"CHANGELOG.md", "pyproject.toml"}
        assert "wip.txt" in _git(repo, "status", "--porcelain").stdout

    def test_prepare_does_not_commit_already_staged_files(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "staged.txt").write_text("staged\n")
        _git(repo, "add", "staged.txt")
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode == 0, proc.stderr
        committed = set(_git(repo, "show", "--pretty=format:", "--name-only",
                             "HEAD").stdout.split())
        assert committed == {"CHANGELOG.md", "pyproject.toml"}
        assert "staged.txt" in _git(repo, "status", "--porcelain").stdout

    def test_prepare_refuses_off_base_branch(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "switch", "-c", "feature")
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode != 0
        assert "main" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []

    def test_prepare_supports_prereleases(self, tmp_path):
        repo, bare = make_repo(tmp_path)
        proc = run_publish(repo, "1.0.0rc1", "--prepare", "--no-pr")
        assert proc.returncode == 0, proc.stderr
        assert read_version(repo) == "1.0.0rc1"
        assert _git(repo, "rev-parse", "--abbrev-ref",
                    "HEAD").stdout.strip() == "release/v1.0.0rc1"
        assert tags(repo) == []
        refs = _git(repo, "ls-remote", str(bare)).stdout
        assert "refs/heads/release/v1.0.0rc1" in refs
        assert "refs/tags/v1.0.0rc1" not in refs

    def test_prepare_refuses_stale_base(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        (repo / "later.txt").write_text("later\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "feat: later")
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode != 0
        assert "origin/main" in proc.stderr
        assert read_version(repo) == "0.2.0"

    def test_prepare_refuses_dirty_pyproject(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        pyproject = repo / "pyproject.toml"
        pyproject.write_text(
            pyproject.read_text().replace('description = "test"',
                                          'description = "edited"')
        )
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode != 0
        assert "pyproject.toml" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []
        assert _git(repo, "rev-parse", "--abbrev-ref",
                    "HEAD").stdout.strip() == "main"

    def test_prepare_refuses_dirty_changelog(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        changelog = repo / "CHANGELOG.md"
        changelog.write_text(changelog.read_text() + "\nlocal edit\n")
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode != 0
        assert "CHANGELOG.md" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []

    def test_prepare_refuses_staged_release_file(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        pyproject = repo / "pyproject.toml"
        pyproject.write_text(
            pyproject.read_text().replace('description = "test"',
                                          'description = "staged"')
        )
        _git(repo, "add", "pyproject.toml")
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode != 0
        assert "pyproject.toml" in proc.stderr
        assert read_version(repo) == "0.2.0"

    def test_prepare_refuses_existing_release_branch(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "branch", "release/v0.2.1")
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr")
        assert proc.returncode != 0
        assert "release/v0.2.1" in proc.stderr
        assert read_version(repo) == "0.2.0"
        assert tags(repo) == []

    def test_prepare_dry_run_changes_nothing(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        before_pyproject = (repo / "pyproject.toml").read_text()
        before_changelog = (repo / "CHANGELOG.md").read_text()
        proc = run_publish(repo, "--minor", "--prepare", "--dry-run")
        assert proc.returncode == 0, proc.stderr
        assert "release/v0.3.0" in proc.stdout
        assert (repo / "pyproject.toml").read_text() == before_pyproject
        assert (repo / "CHANGELOG.md").read_text() == before_changelog
        assert _git(repo, "rev-parse", "--abbrev-ref",
                    "HEAD").stdout.strip() == "main"
        assert tags(repo) == []

    def test_prepare_rejects_no_add(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--patch", "--prepare", "--no-pr", "--no-add")
        assert proc.returncode != 0
        assert "--no-add" in proc.stderr
        assert read_version(repo) == "0.2.0"


class TestArgs:
    def test_no_selector_fails(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo)
        assert proc.returncode != 0
        assert read_version(repo) == "0.2.0"

    def test_two_selectors_fail(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc = run_publish(repo, "--major", "--minor")
        assert proc.returncode != 0
        assert read_version(repo) == "0.2.0"


class TestPublishCommandFile:
    """The /publish command file is the source of truth for the release flow.

    Shell blocks in a command file run when OpenCode evaluates the command,
    before the agent sees the prompt, so a real (non-dry-run) publish must
    never live in a shell block. Confirmation must route through the
    `question` tool instead of publish.py's stdin prompt, which has no
    stdin to read when the command runs in a session.
    """

    COMMAND_FILE = REPO_ROOT / ".opencode" / "commands" / "publish.md"

    def test_real_publish_never_runs_in_shell_block(self):
        text = self.COMMAND_FILE.read_text()
        for line in text.splitlines():
            if line.strip().startswith("!") and "publish.py" in line:
                assert "--dry-run" in line, (
                    "a publish.py shell block without --dry-run would cut "
                    "a release before the user is asked: %r" % line
                )

    def test_real_publish_uses_prepare(self):
        text = self.COMMAND_FILE.read_text()
        assert "tools/publish.py $ARGUMENTS --prepare --yes" in text, (
            "the real publish must prepare a release PR; the tag and PyPI "
            "publish happen after the PR merges"
        )

    def test_mentions_worker_image_publication(self):
        text = self.COMMAND_FILE.read_text().lower()
        assert "worker image" in text, (
            "the release flow also publishes the worker image at the "
            "release version"
        )


class TestReleaseWorkflow:
    """release.yml is the post-merge publisher: it must tag the merged
    commit and publish that version, never publish a feature branch."""

    WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"

    def _triggers(self) -> dict:
        loaded = yaml.safe_load(self.WORKFLOW.read_text())
        return loaded["on"] if "on" in loaded else loaded[True]

    def _resolve_run(self) -> str:
        loaded = yaml.safe_load(self.WORKFLOW.read_text())
        for step in loaded["jobs"]["resolve"]["steps"]:
            if step.get("name") == "Resolve the version to release":
                return step["run"]
        raise AssertionError("resolve step not found")

    def _run_resolve(
        self, repo: Path, tmp_path: Path, *, event: str = "push",
        ref_type: str = "branch", ref: str = "refs/heads/main",
        force: str = "false",
    ) -> tuple[subprocess.CompletedProcess, dict[str, str]]:
        script = tmp_path / "resolve.sh"
        script.write_text(self._resolve_run())
        out = tmp_path / "resolve.out"
        env = {
            **os.environ,
            "GITHUB_OUTPUT": str(out),
            "GITHUB_EVENT_NAME": event,
            "GITHUB_REF_TYPE": ref_type,
            "GITHUB_REF": ref,
            "FORCE": force,
            "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
        }
        proc = subprocess.run(
            ["bash", str(script)], cwd=repo, capture_output=True,
            text=True, env=env,
        )
        outputs: dict[str, str] = {}
        if out.exists():
            for line in out.read_text().splitlines():
                key, _, value = line.partition("=")
                outputs[key] = value
        return proc, outputs

    def test_resolve_untagged_main_releases(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        proc, out = self._run_resolve(repo, tmp_path)
        assert proc.returncode == 0, proc.stderr
        assert out["version"] == "0.2.0"
        assert out["should_release"] == "true"

    def test_resolve_tagged_main_skips(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "-a", "v0.2.0", "-m", "release v0.2.0")
        _git(repo, "push", "origin", "v0.2.0")
        proc, out = self._run_resolve(repo, tmp_path)
        assert proc.returncode == 0, proc.stderr
        assert out["should_release"] == "false"

    def test_resolve_matching_tag_push_releases(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "-a", "v0.2.0", "-m", "release v0.2.0")
        _git(repo, "push", "origin", "v0.2.0")
        proc, out = self._run_resolve(
            repo, tmp_path, ref_type="tag", ref="refs/tags/v0.2.0")
        assert proc.returncode == 0, proc.stderr
        assert out["should_release"] == "true"

    def test_resolve_rejects_tag_push_with_mismatched_version(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "-a", "v9.9.9", "-m", "wrong tag")
        _git(repo, "push", "origin", "v9.9.9")
        proc, _ = self._run_resolve(
            repo, tmp_path, ref_type="tag", ref="refs/tags/v9.9.9")
        assert proc.returncode != 0
        assert "does not match" in proc.stderr

    def test_resolve_dispatch_from_feature_branch_skips_even_with_force(
        self, tmp_path
    ):
        repo, _ = make_repo(tmp_path)
        _git(repo, "switch", "-c", "feature")
        (repo / "feature.txt").write_text("feature\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "feat: feature")
        proc, out = self._run_resolve(
            repo, tmp_path, event="workflow_dispatch", ref_type="branch",
            ref="refs/heads/feature", force="true")
        assert proc.returncode == 0, proc.stderr
        assert out["should_release"] == "false"

    def test_resolve_force_refuses_existing_tag_on_older_commit(self, tmp_path):
        repo, _ = make_repo(tmp_path)
        _git(repo, "tag", "-a", "v0.2.0", "-m", "release v0.2.0")
        _git(repo, "push", "origin", "v0.2.0")
        (repo / "later.txt").write_text("later\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "feat: later")
        _git(repo, "push", "origin", "main")
        proc, _ = self._run_resolve(
            repo, tmp_path, event="workflow_dispatch", ref_type="branch",
            ref="refs/heads/main", force="true")
        assert proc.returncode != 0
        assert "different commit" in proc.stderr

    def test_triggers_on_main_and_tags(self):
        triggers = self._triggers()
        assert triggers["push"]["branches"] == ["main"]
        assert triggers["push"]["tags"] == ["v*"]
        assert "workflow_dispatch" in triggers

    def test_tags_the_resolved_version(self):
        text = self.WORKFLOW.read_text()
        assert "needs.resolve.outputs.tag" in text
        assert 'git tag -a "${TAG}"' in text
        assert "tag_name: ${{ needs.resolve.outputs.tag }}" in text
        assert "GITHUB_REF_NAME" not in text

    def test_marks_prereleases_as_prereleases(self):
        text = self.WORKFLOW.read_text()
        assert "prerelease: ${{ needs.resolve.outputs.prerelease == 'true' }}" in text
        assert "(a|b|rc|\\.dev)" in text

    def test_retry_creates_missing_release_without_republishing(self):
        loaded = yaml.safe_load(self.WORKFLOW.read_text())
        steps = loaded["jobs"]["release"]["steps"]
        by_name = {step.get("name"): step for step in steps}
        check = by_name["Check for an existing GitHub Release"]
        assert "gh release view" in check["run"]
        release = by_name["GitHub Release"]
        assert release["if"] == "steps.check-release.outputs.exists != 'true'"
        publish = by_name["Publish to PyPI"]
        assert "already_published" in publish["if"]

    def test_skips_versions_that_are_already_tagged(self):
        text = self.WORKFLOW.read_text()
        assert "should_release" in text
        assert "ls-remote --tags" in text
        assert '"merge-base"' in text
        assert '"--is-ancestor"' in text
        assert "already_published" in text

    def test_attack_harness_job_waits_for_release_resolution(self):
        loaded = yaml.safe_load(self.WORKFLOW.read_text())
        jobs = loaded["jobs"]
        assert "attack-harness" in jobs
        job = jobs["attack-harness"]
        assert job["needs"] == ["resolve", "test"]
        assert job["if"] == "needs.resolve.outputs.should_release == 'true'"
        assert job["uses"] == "./.github/workflows/attack-harness.yml"

    def test_release_waits_for_attack_harness_before_tagging(self):
        loaded = yaml.safe_load(self.WORKFLOW.read_text())
        jobs = loaded["jobs"]
        assert jobs["release"]["needs"] == ["resolve", "test", "attack-harness"]
        job_order = list(jobs)
        assert job_order.index("attack-harness") < job_order.index("release")
        release_steps = jobs["release"]["steps"]
        names = [step.get("name") for step in release_steps]
        assert "Create and push the release tag" in names
        assert names.index("Create and push the release tag") > 0
        assert set(jobs["docs"]["needs"]) == {"resolve", "release"}
        assert set(jobs["worker-image"]["needs"]) == {"resolve", "test", "release"}

    def test_publish_command_mentions_attack_harness(self):
        text = (
            REPO_ROOT / ".opencode" / "commands" / "publish.md"
        ).read_text()
        front_matter = text.split("---", 2)[1]
        description_line = next(
            line for line in front_matter.splitlines()
            if line.startswith("description:")
        )
        assert "attack harness" in description_line.lower()
        post_merge = text.split("The release happens after the PR merges.", 1)[1]
        post_merge_paragraph = post_merge.split("\n\n", 1)[0]
        assert "attack harness" in post_merge_paragraph.lower()
