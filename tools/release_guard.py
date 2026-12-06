from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from packaging.version import InvalidVersion, Version

RELEASE_FILES = {"pyproject.toml", "CHANGELOG.md"}
REPAIR_FILES = RELEASE_FILES | {"fabriek/.engine-version"}
VERSION_LINE = re.compile(r'(?m)^version\s*=\s*"[^"]*"\s*$')
RELEASE_HEADING = re.compile(r"(?m)^## \[")
HEADING_VERSION = re.compile(r"(?m)^## \[([^\]]+)\]")
SECTION_HEADING = re.compile(r"^## \[([^\]]+)\] - (\d{4}-\d{2}-\d{2})\s*$")
REPAIR_BRANCH = re.compile(r"^(?:chore|fix)/restore-release-metadata$")
REPAIR_TITLE = re.compile(
    r"^(?:chore|fix): restore (?:[0-9][0-9A-Za-z.-]* )?release metadata$"
)


class GuardError(Exception):
    """A release guard violation. The message names the rule and the value."""


CWD = Path.cwd()


def git(*args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=CWD,
        capture_output=True,
        text=True,
    )
    if check and proc.returncode != 0:
        raise GuardError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def read_at(rev: str, path: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"{rev}:{path}"],
        cwd=CWD,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise GuardError(f"{path} does not exist at {rev}")
    return proc.stdout


def parse_version(pyproject: str) -> str:
    try:
        data = tomllib.loads(pyproject)
    except tomllib.TOMLDecodeError as exc:
        raise GuardError(f"pyproject.toml is not valid TOML: {exc}") from exc
    project = data.get("project")
    if not isinstance(project, dict) or not isinstance(project.get("version"), str):
        raise GuardError("pyproject.toml has no [project].version string")
    return project["version"]


def canonical(raw: str) -> Version:
    try:
        parsed = Version(raw)
    except InvalidVersion as exc:
        raise GuardError(f"version {raw!r} is not a valid PEP 440 version") from exc
    if str(parsed) != raw:
        raise GuardError(
            f"version {raw!r} is not canonical PEP 440 (expected {str(parsed)!r})"
        )
    return parsed


def replace_version_line(text: str, new: str) -> str:
    matches = VERSION_LINE.findall(text)
    if len(matches) != 1:
        raise GuardError(
            "expected exactly one `version =` line in pyproject.toml, "
            f"found {len(matches)}"
        )
    out, count = VERSION_LINE.subn(f'version = "{new}"', text, count=1)
    if count != 1:
        raise GuardError("failed to replace the pyproject.toml version line")
    if parse_version(out) != new:
        raise GuardError("pyproject.toml does not parse back with the new version")
    return out


def heading_versions(changelog: str) -> list[str]:
    return [match.group(1) for match in HEADING_VERSION.finditer(changelog)]


@dataclass(frozen=True)
class Section:
    version: str
    date: str
    start: int
    end: int
    raw: str
    body: str


def first_section(changelog: str, label: str) -> Section:
    match = RELEASE_HEADING.search(changelog)
    if match is None:
        raise GuardError(f"{label} has no release section (## [...])")
    line_end = changelog.find("\n", match.start())
    if line_end == -1:
        line_end = len(changelog)
    heading = changelog[match.start():line_end]
    parsed = SECTION_HEADING.match(heading)
    if parsed is None:
        raise GuardError(
            f"{label} first release heading must be "
            f"`## [<version>] - YYYY-MM-DD`, got {heading!r}"
        )
    next_match = RELEASE_HEADING.search(changelog, match.end())
    end = next_match.start() if next_match is not None else len(changelog)
    body = changelog[line_end + 1:end]
    if not body.strip():
        raise GuardError(f"{label} release section {parsed.group(1)} is empty")
    return Section(
        version=parsed.group(1),
        date=parsed.group(2),
        start=match.start(),
        end=end,
        raw=changelog[match.start():end],
        body=body,
    )


def insert_section(base: str, section: str) -> str:
    match = RELEASE_HEADING.search(base)
    if match is None:
        head = base.rstrip("\n")
        return (head + "\n\n" if head else "") + section
    head = base[:match.start()]
    if head.strip():
        head = head.rstrip("\n") + "\n\n"
    return head + section + base[match.start():]


def changed_files(base: str, head: str) -> set[str]:
    return set(
        line
        for line in git("diff", "--name-only", "--no-renames", base, head).splitlines()
        if line
    )


def validate_insertion(
    base: str, head: str, version: str, label: str
) -> Section:
    base_versions = heading_versions(base)
    head_versions = heading_versions(head)
    removed = [name for name in base_versions if name not in head_versions]
    if removed:
        raise GuardError(
            f"{label} removes release section(s): {', '.join(removed)}"
        )
    new = [name for name in head_versions if name not in base_versions]
    if not new:
        raise GuardError(f"version {version} has no new release section in {label}")
    if len(new) != 1:
        raise GuardError(
            f"{label} adds {len(new)} release sections; expected exactly one"
        )
    if new[0] != version:
        raise GuardError(
            f"{label} new release section names {new[0]}, expected {version}"
        )
    section = first_section(head, label)
    if section.version != version:
        raise GuardError(
            f"{label} first release section names {section.version}, "
            f"expected {version}"
        )
    expected = insert_section(base, section.raw)
    if head != expected:
        raise GuardError(
            f"{label} does not match the base with exactly one new release "
            "section inserted at the first release heading"
        )
    return section


def validate_removal(base: str, head: str, base_version: str, label: str) -> None:
    base_versions = heading_versions(base)
    if base_version not in base_versions:
        raise GuardError(f"{label} base has no section for {base_version}")
    if base_versions[0] != base_version:
        raise GuardError(
            f"{label} first release section is {base_versions[0]}, "
            f"expected {base_version}"
        )
    if base_version in heading_versions(head):
        raise GuardError(
            f"{label} still contains the {base_version} release section"
        )
    section = first_section(base, label)
    expected = base[:section.start] + base[section.end:]
    if head != expected:
        raise GuardError(
            f"{label} does not match the base with the {base_version} "
            "release section removed"
        )


def validate_release(
    args: argparse.Namespace,
    base_pyproject: str,
    base_changelog: str,
    head_pyproject: str,
    head_changelog: str,
    base_version_raw: str,
) -> None:
    head_version = canonical(parse_version(head_pyproject))
    base_version = canonical(base_version_raw)
    if head_version <= base_version:
        raise GuardError(
            f"version {head_version} must be greater than the base version "
            f"{base_version}"
        )
    expected_branch = f"release/v{head_version}"
    if args.branch != expected_branch:
        raise GuardError(
            f"release PR branch must be {expected_branch}, got {args.branch!r}"
        )
    expected_title = f"release: v{head_version}"
    if args.title != expected_title:
        raise GuardError(
            f"release PR title must be {expected_title!r}, got {args.title!r}"
        )
    changed = changed_files(args.base, args.head)
    if changed != RELEASE_FILES:
        raise GuardError(
            "release PR changed files must be exactly pyproject.toml and "
            f"CHANGELOG.md, got {sorted(changed)}"
        )
    expected_pyproject = replace_version_line(base_pyproject, str(head_version))
    if head_pyproject != expected_pyproject:
        raise GuardError(
            "release PR pyproject.toml changes more than the version line"
        )
    validate_insertion(
        base_changelog, head_changelog, str(head_version), "release PR CHANGELOG.md"
    )
    print(f"release guard: release-only release PR {head_version}")


def validate_repair(
    args: argparse.Namespace,
    base_pyproject: str,
    base_changelog: str,
    head_pyproject: str,
    head_changelog: str,
    base_version_raw: str,
) -> None:
    head_version = canonical(parse_version(head_pyproject))
    base_version = canonical(base_version_raw)
    if head_version >= base_version:
        raise GuardError(
            f"repair must lower the version below {base_version}, "
            f"got {head_version}"
        )
    base_tag = f"v{base_version}"
    if git("tag", "--list", base_tag).strip() == base_tag:
        raise GuardError(
            f"base version {base_version} is already tagged {base_tag}; "
            "a repair cannot retract a published release"
        )
    reachable = [
        name
        for name in git("tag", "--merged", args.base, "--list", "v*").splitlines()
        if name
    ]
    reachable_versions: list[Version] = []
    for tag in reachable:
        raw = tag[1:]
        try:
            parsed = Version(raw)
        except InvalidVersion as exc:
            raise GuardError(f"tag {tag!r} is not a valid version") from exc
        if str(parsed) != raw:
            raise GuardError(f"tag {tag!r} is not a canonical version")
        reachable_versions.append(parsed)
    if not reachable_versions:
        raise GuardError(
            f"no v* release tag is reachable from {args.base}; "
            "cannot determine the version to restore"
        )
    highest = max(reachable_versions)
    if head_version != highest:
        raise GuardError(
            f"repair must restore the highest reachable release {highest}, "
            f"got {head_version}"
        )
    changed = changed_files(args.base, args.head)
    if not changed <= REPAIR_FILES:
        raise GuardError(
            "repair PR changed files must be a subset of pyproject.toml, "
            "CHANGELOG.md, and fabriek/.engine-version, got "
            f"{sorted(changed)}"
        )
    if not RELEASE_FILES <= changed:
        raise GuardError(
            "repair PR must change both pyproject.toml and CHANGELOG.md"
        )
    expected_pyproject = replace_version_line(base_pyproject, str(head_version))
    if head_pyproject != expected_pyproject:
        raise GuardError(
            "repair PR pyproject.toml changes more than the version line"
        )
    validate_removal(
        base_changelog, head_changelog, str(base_version), "repair PR CHANGELOG.md"
    )
    if "fabriek/.engine-version" in changed:
        engine = read_at(args.head, "fabriek/.engine-version").strip()
        if engine != str(head_version):
            raise GuardError(
                f"repair PR fabriek/.engine-version is {engine!r}, "
                f"expected {head_version}"
            )
    print(f"release guard: release-only repair PR {head_version}")


def validate_pr(args: argparse.Namespace) -> None:
    merge_base = git("merge-base", args.base, args.head).strip()
    if not merge_base:
        raise GuardError("no merge base between base and head")
    base_pyproject = read_at(args.base, "pyproject.toml")
    base_changelog = read_at(args.base, "CHANGELOG.md")
    merge_pyproject = read_at(merge_base, "pyproject.toml")
    merge_changelog = read_at(merge_base, "CHANGELOG.md")
    head_pyproject = read_at(args.head, "pyproject.toml")
    head_changelog = read_at(args.head, "CHANGELOG.md")
    merge_version = parse_version(merge_pyproject)
    head_version = parse_version(head_pyproject)
    merge_headings = heading_versions(merge_changelog)
    head_headings = heading_versions(head_changelog)
    new = [name for name in head_headings if name not in merge_headings]
    removed = [name for name in merge_headings if name not in head_headings]
    metadata_changed = bool(new or removed) or head_version != merge_version
    if not metadata_changed:
        print("release guard: no release metadata change")
        return
    repair = bool(
        REPAIR_BRANCH.match(args.branch) and REPAIR_TITLE.match(args.title)
    )
    if repair:
        validate_repair(
            args,
            base_pyproject,
            base_changelog,
            head_pyproject,
            head_changelog,
            parse_version(base_pyproject),
        )
    else:
        validate_release(
            args,
            base_pyproject,
            base_changelog,
            head_pyproject,
            head_changelog,
            parse_version(base_pyproject),
        )


def validate_commit(args: argparse.Namespace) -> None:
    rev = git("rev-parse", args.rev).strip()
    pyproject = read_at(rev, "pyproject.toml")
    version = canonical(parse_version(pyproject))
    before_raw = args.before.strip()
    has_before = bool(before_raw) and set(before_raw) != {"0"}
    before_sha: str | None = None
    if has_before:
        before_sha = git("rev-parse", before_raw).strip()
        ancestor = subprocess.run(
            ["git", "merge-base", "--is-ancestor", before_sha, rev],
            cwd=CWD,
            capture_output=True,
            text=True,
        )
        if ancestor.returncode != 0:
            raise GuardError(
                f"--before {before_raw} is not an ancestor of {args.rev}"
            )
        before_version = canonical(
            parse_version(read_at(before_sha, "pyproject.toml"))
        )
        if version <= before_version:
            raise GuardError(
                f"version {version} must be greater than the before version "
                f"{before_version}"
            )
    own_tag = f"v{version}"
    highest_tag: Version | None = None
    for tag in git("tag", "--list", "v*").splitlines():
        if not tag or tag == own_tag:
            continue
        raw = tag[1:]
        try:
            parsed = Version(raw)
        except InvalidVersion as exc:
            raise GuardError(f"tag {tag!r} is not a valid version") from exc
        if str(parsed) != raw:
            raise GuardError(f"tag {tag!r} is not a canonical version")
        if highest_tag is None or parsed > highest_tag:
            highest_tag = parsed
    if highest_tag is not None and version <= highest_tag:
        raise GuardError(
            f"version {version} must be higher than the highest existing "
            f"release tag {highest_tag}"
        )
    line_no: int | None = None
    for index, line in enumerate(pyproject.splitlines(), 1):
        if VERSION_LINE.match(line):
            line_no = index
            break
    if line_no is None:
        raise GuardError("pyproject.toml has no version line at the release commit")
    blame = git(
        "blame",
        "--porcelain",
        "-L",
        f"{line_no},{line_no}",
        rev,
        "--",
        "pyproject.toml",
    )
    blame_sha = blame.splitlines()[0].split()[0].lstrip("^")
    try:
        blame_parent = git("rev-parse", f"{blame_sha}^").strip()
    except GuardError as exc:
        raise GuardError("release commit has no parent") from exc
    subject = git("show", "-s", "--format=%s", blame_sha).strip()
    subject_pattern = re.compile(
        rf"^release: v{re.escape(str(version))}(?:\s|$)"
    )
    if not subject_pattern.match(subject):
        raise GuardError(
            f"release commit subject must be `release: v{version}`, "
            f"got {subject!r}"
        )
    changed = changed_files(blame_parent, blame_sha)
    if changed != RELEASE_FILES:
        raise GuardError(
            "release commit changes files other than pyproject.toml and "
            f"CHANGELOG.md: {sorted(changed)}"
        )
    content_base = before_sha if before_sha is not None else blame_parent
    base_pyproject = read_at(content_base, "pyproject.toml")
    base_changelog = read_at(content_base, "CHANGELOG.md")
    expected_pyproject = replace_version_line(base_pyproject, str(version))
    if pyproject != expected_pyproject:
        raise GuardError(
            "release commit pyproject.toml changes more than the version line "
            "relative to the push base"
        )
    head_changelog = read_at(rev, "CHANGELOG.md")
    validate_insertion(
        base_changelog, head_changelog, str(version), "release commit CHANGELOG.md"
    )
    range_base = before_sha if before_sha is not None else blame_parent
    range_changed = changed_files(range_base, rev)
    if range_changed != RELEASE_FILES:
        raise GuardError(
            "release push changes files other than pyproject.toml and "
            f"CHANGELOG.md: {sorted(range_changed)}"
        )
    print(f"release guard: release-only commit {version}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="release_guard")
    subparsers = parser.add_subparsers(dest="command", required=True)
    pr = subparsers.add_parser("pr")
    pr.add_argument("--base", required=True)
    pr.add_argument("--head", required=True)
    pr.add_argument("--branch", required=True)
    pr.add_argument("--title", required=True)
    pr.set_defaults(func=validate_pr)
    commit = subparsers.add_parser("commit")
    commit.add_argument("--rev", default="HEAD")
    commit.add_argument("--before", default="")
    commit.set_defaults(func=validate_commit)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except GuardError as exc:
        print(f"release guard: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
