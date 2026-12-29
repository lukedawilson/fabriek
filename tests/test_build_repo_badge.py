"""Contracts for the repository badge published with the docs site."""

from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "tools" / "build_repo_badge.py"
WORKFLOWS = REPO / ".github" / "workflows"
SVG = "{http://www.w3.org/2000/svg}"

# Fields the badge reads, as returned by the GitHub REST API for this repo.
REPOSITORY = {
    "full_name": "lukedawilson/fabriek",
    "stargazers_count": 0,
    "forks_count": 0,
}
RELEASE = {"tag_name": "v2.1.2", "draft": False, "prerelease": False}


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_repo_badge", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workflow(name: str) -> dict:
    loaded = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    if True in loaded:  # YAML 1.1 reads a bare `on` key as a boolean
        loaded["on"] = loaded.pop(True)
    return loaded


def test_facts_come_from_the_latest_release_and_repository(tool):
    assert tool.facts(REPOSITORY, RELEASE) == ["v2.1.2", "0", "0"]


@pytest.mark.parametrize(
    ("count", "label"),
    [(0, "0"), (999, "999"), (1000, "1k"), (1234, "1.2k"), (15960, "16k")],
)
def test_large_counts_are_shortened(tool, count, label):
    assert tool.short_count(count) == label


def test_badge_is_standalone_svg_with_an_accessible_name(tool):
    root = ET.fromstring(tool.render(["v2.1.2", "3", "1"], "#EEF1F3"))

    assert root.tag == f"{SVG}svg"
    assert root.get("role") == "img"
    assert root.get("aria-label") == "Latest release v2.1.2, 3 stars, 1 fork"
    assert root.get("fill") == "#EEF1F3"
    # An SVG shown as an image cannot load fonts, so text must be outlines.
    assert root.find(f".//{SVG}text") is None
    # Three icons, plus one outline per character.
    assert len(root.findall(f".//{SVG}path")) == 3 + len("v2.1.2") + 2


def test_badge_widens_with_its_content(tool):
    def width(facts):
        return float(ET.fromstring(tool.render(facts, "#000")).get("width"))

    assert width(["v10.12.13", "1.2k", "345"]) > width(["v2.1.2", "0", "0"])


@pytest.mark.parametrize(
    "tag",
    [
        "v2.1.2.post1",
        "v1!2.0",
        "v2.0a1.post1",
        "v2.0b2.post1",
        "v2.0rc1.post2.dev3",
    ],
)
def test_every_version_the_release_guard_accepts_can_be_drawn(tool, tag):
    root = ET.fromstring(tool.render([tag, "0", "0"], "#000"))

    assert len(root.findall(f".//{SVG}path")) == 3 + len(tag) + 2


def test_published_badge_carries_the_upstream_notices(tool):
    svg = tool.render(["v2.1.2", "0", "0"], "#000")

    assert "Copyright (c) 2025 GitHub Inc." in svg
    assert "Permission is hereby granted, free of charge" in svg
    assert 'THE SOFTWARE IS PROVIDED "AS IS"' in svg
    assert "Copyright (c) 2017 IBM Corp." in svg


def test_unsupported_characters_fail_loudly(tool):
    with pytest.raises(ValueError, match="'x'"):
        tool.render(["vx", "0", "0"], "#000")


def test_build_writes_one_badge_per_colour_scheme(tool, tmp_path):
    tool.write_badges(["v2.1.2", "0", "0"], tmp_path / "assets")

    written = sorted(path.name for path in (tmp_path / "assets").iterdir())
    assert written == ["repo-badge-on-dark.svg", "repo-badge-on-light.svg"]


def test_missing_token_fails_loudly(tool, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "lukedawilson/fabriek")
    with pytest.raises(SystemExit, match="GITHUB_TOKEN"):
        tool.main(["--out", "unused"])


def test_docs_workflow_builds_the_badge_and_refreshes_it_daily():
    workflow = _workflow("docs.yml")
    steps = workflow["jobs"]["build"]["steps"]
    runs = [step.get("run", "") for step in steps]
    build = runs.index("mkdocs build --strict")
    badge = runs.index("python tools/build_repo_badge.py --out site/assets")

    # mkdocs clears site/, so the badge has to be written after the build.
    assert badge > build
    assert steps[badge]["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    assert workflow["on"]["schedule"]
    assert "tools/build_repo_badge.py" in workflow["on"]["push"]["paths"]


def test_release_workflow_rebuilds_the_docs_after_a_release():
    job = _workflow("release.yml")["jobs"]["docs"]

    assert job["needs"] == ["resolve", "release"]
    assert job["if"] == "needs.resolve.outputs.should_release == 'true'"
    assert job["permissions"] == {"actions": "write"}
    assert "gh workflow run docs.yml --ref main" in job["steps"][0]["run"]
