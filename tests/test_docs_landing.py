"""Contracts for the public documentation landing page."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

import yaml

from fabriek.core.config import PipelineConfig

REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / "docs" / "index.md"
HOME_CSS = REPO / "docs" / "stylesheets" / "home.css"
HOME_JS = REPO / "docs" / "javascripts" / "home.js"
CI_WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
RELEASE_WORKFLOW = REPO / ".github" / "workflows" / "release.yml"
GITHUB = "https://github.com/lukedawilson/fabriek"
PYPI = "https://pypi.org/project/fabriek/"
MANUAL_PAGES = (
    "architecture.md",
    "authoring.md",
    "cli.md",
    "pipeline.md",
    "llm-providers.md",
    "browser-sandbox.md",
    "setup.md",
    "install-for-agents.md",
    "known-issues.md",
    "plugin-api.md",
    "api.md",
    "development.md",
)


class _ImageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.images: list[dict[str, str | None]] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "img":
            self.images.append(dict(attrs))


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


def test_landing_front_matter_copy_and_project_links():
    text = INDEX.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    front_matter = yaml.safe_load(parts[1]) if text.startswith("---\n") else {}

    assert set(front_matter.get("hide", [])) == {"navigation", "toc"}
    assert "The code factory for agentic software development" in text
    assert "carries the pitch" not in text
    assert text.count(f"]({GITHUB})") == 1
    assert text.count(f"]({PYPI})") == 2


def test_landing_retains_the_complete_manual_directory():
    text = INDEX.read_text(encoding="utf-8")

    for page in MANUAL_PAGES:
        assert f"]({page})" in text, page


def test_landing_product_images_are_accessible_and_sized():
    parser = _ImageParser()
    parser.feed(INDEX.read_text(encoding="utf-8"))
    images = {image.get("src"): image for image in parser.images}

    assert "viz-pipeline.png" in images
    assert "viz-history.png" in images
    pipeline = images["viz-pipeline.png"]
    history = images["viz-history.png"]
    assert pipeline.get("alt")
    assert history.get("alt")
    assert (pipeline.get("width"), pipeline.get("height")) == ("1118", "917")
    assert (history.get("width"), history.get("height")) == ("1118", "919")
    assert pipeline.get("loading") == "eager"
    assert pipeline.get("fetchpriority") == "high"
    assert history.get("loading") == "lazy"


def test_landing_build_configuration_and_scoped_stylesheet_exist():
    config = yaml.load(
        (REPO / "mkdocs.yml").read_text(encoding="utf-8"),
        Loader=_MkDocsLoader,
    )

    assert "md_in_html" in config["markdown_extensions"]
    assert config["extra_css"] == [
        "stylesheets/carbon.css",
        "stylesheets/home.css",
    ]
    assert HOME_JS.is_file()
    assert '<script src="javascripts/home.js" defer></script>' in INDEX.read_text(
        encoding="utf-8"
    )
    assert HOME_CSS.is_file()
    assert ".fabriek-home" in HOME_CSS.read_text(encoding="utf-8")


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


def test_primary_button_focus_preserves_its_text_color():
    css = HOME_CSS.read_text(encoding="utf-8")

    assert """.md-typeset .home-button-primary:hover,
.md-typeset .home-button-primary:focus {
  background: var(--cds-interactive);
  color: var(--cds-layer-01);
}""" in css
    assert """.md-typeset .home-button-primary:focus-visible {
  outline-color: var(--cds-layer-01);
}""" in css


def test_landing_links_do_not_underline_on_hover():
    css = HOME_CSS.read_text(encoding="utf-8")
    button_hover = css.split(".md-typeset .home-button:hover {", 1)[1].split(
        "}", 1
    )[0]

    assert "text-decoration: underline" not in button_hover
    assert """.md-typeset .fabriek-home a:hover {
  text-decoration: none;
}""" in css


def test_mobile_spacing_uses_a_consistent_scale():
    css = HOME_CSS.read_text(encoding="utf-8")
    mobile = css.split("@media screen and (max-width: 38em) {", 1)[1]

    assert """.md-typeset .home-screenshot {
  width: 100%;
  min-width: 0;
  margin: 0;""" in css
    assert """  .home-section {
    padding: 2rem 0;
  }""" in mobile
    assert """  .home-split,
  .home-final {
    gap: 1.5rem;
  }""" in mobile
    assert """  .home-facts,
  .home-feature-grid,
  .home-manual-grid {
    margin-top: 1.5rem;
  }""" in mobile


def test_landing_visuals_sit_beside_their_copy_on_desktop_only():
    text = INDEX.read_text(encoding="utf-8")
    css = HOME_CSS.read_text(encoding="utf-8")
    stacked = css.split("@media screen and (max-width: 60em) {", 1)[1]

    for section in ("home-hero-split", "home-loop", "home-observability"):
        assert f"home-split {section}" in text, section
    assert """  .home-split {
    grid-template-columns: minmax(0, 1fr);
  }""" in stacked


def test_example_run_matches_the_yaml_steps():
    text = INDEX.read_text(encoding="utf-8")
    example = text.split("```yaml\n", 1)[1].split("```", 1)[0]

    for step in yaml.safe_load(example)["steps"]:
        name = step["name"]
        assert f'data-node="{name}"' in text, name
        assert f'data-step="{name}"' in text, name


def test_landing_motion_respects_reduced_motion():
    css = HOME_CSS.read_text(encoding="utf-8")
    script = HOME_JS.read_text(encoding="utf-8")
    before = css.split("@media (prefers-reduced-motion: no-preference) {", 1)[0]

    assert ".home-reveal {" not in before
    assert "@media (prefers-reduced-motion: reduce) {" in css
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in script


def test_ci_installs_docs_dependencies_for_rendering_tests():
    config = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    steps = config["jobs"]["test"]["steps"]
    install = next(step for step in steps if step.get("name") == "Install")

    assert '.[dev,docs]' in install["run"]


def test_loop_example_is_a_valid_pipeline():
    text = INDEX.read_text(encoding="utf-8")

    assert "```yaml\n" in text
    example = text.split("```yaml\n", 1)[1].split("```", 1)[0]
    config = PipelineConfig.model_validate(yaml.safe_load(example))

    assert [step.name for step in config.steps] == ["dev", "test", "commit"]
    assert config.steps[1].on_fail.goto == "dev"
    assert config.steps[1].on_fail.retry is True


def test_release_installs_docs_dependencies_for_rendering_tests():
    config = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    steps = config["jobs"]["test"]["steps"]
    install = next(step for step in steps if "pip install -e" in step.get("run", ""))

    assert '.[dev,docs]' in install["run"]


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


def test_nested_markdown_is_rendered_by_mkdocs(tmp_path):
    from mkdocs.commands.build import build
    from mkdocs.config import load_config

    config = load_config(
        config_file=str(REPO / "mkdocs.yml"),
        site_dir=str(tmp_path / "site"),
        strict=True,
    )
    build(config)
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")

    assert ">See the run, not just the final answer.</h2>" in html
    assert ">Your first loop.</h2>" in html
    assert ">Inspect the factory.</h2>" in html
    assert '<a href="setup/">Full setup guide</a>' in html
    assert '<a href="https://pypi.org/project/fabriek/">View on PyPI</a>' in html
    for page in MANUAL_PAGES:
        assert f'href="{page.removesuffix(".md")}/"' in html, page
        assert f"]({page})" not in html, page

    for page_path, homepage_href in (
        ("index.html", "."),
        ("architecture/index.html", ".."),
    ):
        parser = _HeaderTitleParser()
        parser.feed((tmp_path / "site" / page_path).read_text(encoding="utf-8"))
        assert parser.tag == "a"
        assert parser.attributes.get("href") == homepage_href
        assert parser.attributes.get("aria-label") == "fabriek home"
