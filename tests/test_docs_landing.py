"""Contracts for the manual home page, documentation shell, and release workflow."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / "docs" / "index.md"
HOME_CSS = REPO / "docs" / "stylesheets" / "home.css"
HOME_JS = REPO / "docs" / "javascripts" / "home.js"
CI_WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
RELEASE_WORKFLOW = REPO / ".github" / "workflows" / "release.yml"
MANUAL_PAGES = (
    "setup.md",
    "first-run.md",
    "plans.md",
    "architecture.md",
    "authoring.md",
    "agent-prompts.md",
    "llm-providers.md",
    "toolchains.md",
    "browser-sandbox.md",
    "fanout.md",
    "security.md",
    "permissions.md",
    "secrets.md",
    "cli.md",
    "pipeline.md",
    "errors.md",
    "environment.md",
    "known-issues.md",
    "extensions.md",
    "plugin-api.md",
    "api.md",
    "development.md",
    "roadmap.md",
)


class _HeaderTitleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tag: str | None = None
        self.attributes: dict[str, str | None] = {}

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attributes = dict(attrs)
        if attributes.get("data-md-component") == "header-title":
            self.tag = tag
            self.attributes = attributes


class _MkDocsLoader(yaml.SafeLoader):
    """Load the config without importing its Python fence formatter."""


_MkDocsLoader.add_constructor(
    "tag:yaml.org,2002:python/name:pymdownx.superfences.fence_code_format",
    lambda loader, node: None,
)


def test_docs_home_restores_the_pre_landing_manual_index():
    text = INDEX.read_text(encoding="utf-8")

    assert text.startswith("# fabriek\n")
    assert "The code factory: gated, sandboxed, resumable agent loops" in text
    assert "{: .adl-subtitle }" in text
    assert "The pages below are the manual." not in text
    assert "README" not in text
    assert "pitch" not in text
    assert ".fabriek-home" not in text
    assert "javascripts/home.js" not in text
    for page in MANUAL_PAGES:
        assert f"]({page})" in text, page


def test_docs_build_configuration_excludes_landing_assets():
    config = yaml.load(
        (REPO / "mkdocs.yml").read_text(encoding="utf-8"),
        Loader=_MkDocsLoader,
    )

    assert "md_in_html" in config["markdown_extensions"]
    assert config["extra_css"] == ["stylesheets/carbon.css"]
    assert config["extra"]["homepage"] == "https://fabriek.io/"
    assert not HOME_JS.exists()
    assert not HOME_CSS.exists()


def test_brand_assets_are_wired_into_the_docs_and_readme():
    config = yaml.load(
        (REPO / "mkdocs.yml").read_text(encoding="utf-8"),
        Loader=_MkDocsLoader,
    )
    css = (REPO / "docs" / "stylesheets" / "carbon.css").read_text(encoding="utf-8")
    readme = (REPO / "README.md").read_text(encoding="utf-8")

    assert config["theme"]["logo"] == "assets/fabriek-mark.svg"
    assert config["theme"]["favicon"] == "assets/fabriek-favicon.svg"
    for name in ("mark", "favicon", "logo-on-dark", "logo-on-light"):
        assert (REPO / "docs" / "assets" / f"fabriek-{name}.svg").is_file()
    for name in ("logo-on-dark", "logo-on-light"):
        assert f"docs/assets/fabriek-{name}.svg" in readme
        assert f'url("../assets/fabriek-{name}.svg")' in css


def test_header_keeps_the_logo_when_the_page_scrolls():
    header = (
        REPO / "docs" / "overrides" / "partials" / "header.html"
    ).read_text(encoding="utf-8")
    css = (REPO / "docs" / "stylesheets" / "carbon.css").read_text(encoding="utf-8")

    assert "page.title" not in header
    assert """.md-header__title--active .md-header__topic {
  opacity: 1;
  transform: none;""" in css


def test_mobile_menu_header_text_stays_light_in_both_schemes():
    css = (REPO / "docs" / "stylesheets" / "carbon.css").read_text(encoding="utf-8")

    assert """  .md-nav--primary .md-nav__title[for="__drawer"],
  .md-nav__source {
    color: #EEF1F3;
  }""" in css


def test_mobile_menu_shows_sections_as_one_readable_list():
    css = (REPO / "docs" / "stylesheets" / "carbon.css").read_text(encoding="utf-8")

    assert """  .md-nav--primary .md-nav__title {
    background: #14151A;
    color: #EEF1F3;
  }""" in css
    assert """  .md-nav--primary .md-nav__item--section > .md-nav {
    position: static;
    display: block;""" in css


def test_ci_installs_docs_dependencies_for_rendering_tests():
    config = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    steps = config["jobs"]["test"]["steps"]
    install = next(step for step in steps if step.get("name") == "Install")

    assert '.[dev,docs]' in install["run"]


def test_release_installs_docs_dependencies_for_rendering_tests():
    config = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    steps = config["jobs"]["test"]["steps"]
    install = next(step for step in steps if "pip install -e" in step.get("run", ""))

    assert '.[dev,docs]' in install["run"]


def test_setup_venv_installs_docs_dependencies_for_rendering_tests():
    script = (REPO / "setup-venv.sh").read_text(encoding="utf-8")
    assert '.[dev,docs]' in script


def test_worker_image_waits_for_the_release_on_pypi():
    config = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    steps = config["jobs"]["worker-image"]["steps"]
    names = [step.get("name") for step in steps]
    wait = next(
        (
            step
            for step in steps
            if "pypi.org/simple/fabriek" in step.get("run", "")
        ),
        None,
    )

    assert wait is not None
    assert names.index(wait["name"]) < names.index("Build and push worker image")
    assert wait["env"]["VERSION"] == "${{ needs.resolve.outputs.version }}"
    assert "fabriek-${VERSION}-" in wait["run"]
    assert "sleep" in wait["run"]


def test_docs_build_links_manual_pages_and_homepage(tmp_path):
    from mkdocs.commands.build import build
    from mkdocs.config import load_config

    config = load_config(
        config_file=str(REPO / "mkdocs.yml"),
        site_dir=str(tmp_path / "site"),
        strict=True,
    )
    build(config)
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")

    assert '<h1 id="fabriek">fabriek</h1>' in html
    assert '<p class="adl-subtitle">' in html
    assert "fabriek-home" not in html
    assert "javascripts/home.js" not in html
    for page in MANUAL_PAGES:
        assert f'href="{page.removesuffix(".md")}/"' in html, page
        assert f"]({page})" not in html, page

    for page_path, homepage_href in (
        ("index.html", "https://fabriek.io/"),
        ("architecture/index.html", "https://fabriek.io/"),
    ):
        parser = _HeaderTitleParser()
        parser.feed((tmp_path / "site" / page_path).read_text(encoding="utf-8"))
        assert parser.tag == "a"
        assert parser.attributes.get("href") == homepage_href
        assert parser.attributes.get("aria-label") == "fabriek home"
