"""The build tool must leave page.py and the emitted layout asset consistent
after a SINGLE run.

Regression: main() wrote page.py (embedding the stale emitted copy of
pipeline-layout.js) before overwriting that copy with the updated reference.
One build run therefore left page.py stale whenever the reference had
changed, and the drift check failed until a second run healed it.
"""

import importlib.util
import re
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "build_viz_page.py"


@pytest.fixture
def build_tool(tmp_path):
    spec = importlib.util.spec_from_file_location("build_viz_page", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _scaffold(build_tool, tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "page.html").write_text(
        '<link rel="stylesheet" href="vendor/themes.css">'
        '<link rel="stylesheet" href="styles.css">'
        '<script src="pipeline-layout.js"></script>'
        '<script src="page.js"></script>')
    (assets / "styles.css").write_text("body { color: red; }")
    (assets / "page.js").write_text("// page")
    themes = tmp_path / "vendor"
    themes.mkdir()
    (themes / "themes.css").write_text(".cds-theme-zone-g100 { --cds-x: 1; }")
    # Stale emitted copy: the reference has moved on.
    (assets / "pipeline-layout.js").write_text("var OLD = 1;\n")
    reference = tmp_path / "reference-layout.js"
    reference.write_text("var NEW = 2;\n")
    build_tool.ROOT = tmp_path  # main() prints paths relative to ROOT
    build_tool.ASSETS = assets
    build_tool.PAGE_HTML = assets / "page.html"
    build_tool.STYLES_CSS = assets / "styles.css"
    build_tool.PAGE_JS = assets / "page.js"
    build_tool.LAYOUT_JS = assets / "pipeline-layout.js"
    build_tool.RUNS_HTML = assets / "runs.html"
    build_tool.RUNS_JS = assets / "runs.js"
    build_tool.ECHARTS_JS = assets / "echarts.min.js"
    build_tool.THEMES_CSS = themes / "themes.css"
    build_tool.PAGE_PY = tmp_path / "page.py"
    build_tool.REFERENCE_LAYOUT = reference


def test_single_write_run_leaves_page_consistent(build_tool, tmp_path,
                                                 capsys):
    _scaffold(build_tool, tmp_path)
    # One write-mode run must both emit the updated layout asset and embed
    # the SAME content in page.py.
    assert build_tool.main([]) == 0
    # The drift check must then pass without a second build run.
    assert build_tool.main(["--check"]) == 0


def test_reference_is_what_gets_embedded(build_tool, tmp_path):
    _scaffold(build_tool, tmp_path)
    assert build_tool.main([]) == 0
    page = (tmp_path / "page.py").read_text()
    assert "var NEW = 2;" in page, "page.py embedded the stale layout copy"
    assert (tmp_path / "assets" / "pipeline-layout.js").read_text() == (
        "var NEW = 2;\n")


def test_theme_sheet_inlines_before_skin(build_tool, tmp_path):
    # Cascade order is the theme contract (plan 064, finding F10): the Carbon
    # theme sheet fills the 250-token fallback gap, and the skin's overrides
    # must come after it to win the cascade.
    _scaffold(build_tool, tmp_path)
    assert build_tool.main([]) == 0
    page = (tmp_path / "page.py").read_text()
    theme_at = page.index("cds-theme-zone-g100")
    skin_at = page.index("body { color: red; }")
    assert theme_at < skin_at, "theme sheet must inline before the skin"


def test_missing_pages_emit_none_literal(build_tool):
    module = build_tool.render_page_module("page", None, None)
    assert "RUNS_PAGE = None" in module
    assert "FANOUT_PAGE = None" in module
    assert "STATS_PAGE" not in module
    assert "null" not in module
    compile(module, "<page.py>", "exec")


def test_generated_module_has_no_standalone_stats_page(build_tool, tmp_path):
    _scaffold(build_tool, tmp_path)
    assert build_tool.main([]) == 0
    page = (tmp_path / "page.py").read_text()
    assert "STATS_PAGE" not in page


def _scaffold_fanout(build_tool, tmp_path):
    _scaffold(build_tool, tmp_path)
    assets = tmp_path / "assets"
    (assets / "fanout.html").write_text(
        '<link rel="stylesheet" href="vendor/themes.css">'
        '<link rel="stylesheet" href="styles.css">'
        '<script src="fanout.js"></script>'
        '<main id="fanout-root">fabriek fanout</main>')
    (assets / "fanout.js").write_text("// fanout body\n")
    build_tool.FANOUT_HTML = assets / "fanout.html"
    build_tool.FANOUT_JS = assets / "fanout.js"


def test_fanout_assets_are_inlined(build_tool, tmp_path):
    _scaffold_fanout(build_tool, tmp_path)
    page = build_tool.render_fanout_page()
    assert page is not None
    assert 'id="fanout-root"' in page
    assert "// fanout body" in page
    assert "echarts" not in page.lower()
    assert page.isascii()


def test_real_fanout_page_is_generated_and_ascii():
    from fabriek.viz.page import FANOUT_PAGE
    assert FANOUT_PAGE
    assert 'id="fanout-root"' in FANOUT_PAGE
    assert FANOUT_PAGE.isascii()


def test_render_page_module_emits_fanout_page(build_tool):
    module = build_tool.render_page_module("page", None, "fanout-page")
    assert 'FANOUT_PAGE = "fanout-page"' in module
    compile(module, "<page.py>", "exec")


def test_hand_edit_to_generated_fanout_output_fails_check(build_tool,
                                                          tmp_path):
    _scaffold_fanout(build_tool, tmp_path)
    assert build_tool.main([]) == 0
    assert build_tool.main(["--check"]) == 0
    page_path = tmp_path / "page.py"
    page_path.write_text(page_path.read_text() + "\n# hand edit\n")
    assert build_tool.main(["--check"]) == 1


def test_generated_page_contains_every_new_html_id():
    from fabriek.viz.page import FANOUT_PAGE
    for element_id in ("metric-repos", "metric-runs", "metric-passed",
                       "metric-failed", "fanout-hint", "analytics-header"):
        assert f'id="{element_id}"' in FANOUT_PAGE


def test_generated_page_keeps_the_default_seven_cell_table():
    from fabriek.viz.page import FANOUT_PAGE
    assert FANOUT_PAGE.count("<cds-table-header-cell") == 7
    for name in ("Repos", "Runs", "Passed", "Failed"):
        assert f">{name}<" in FANOUT_PAGE
    assert "Press ctrl+c in the terminal" in FANOUT_PAGE


def test_viz_pages_carry_the_docs_favicon():
    from fabriek.viz import page

    docs_icon = (ROOT / "docs" / "assets" / "fabriek-favicon.svg").read_text(
        encoding="utf-8")
    shapes = re.findall(r'd="([^"]+)"', docs_icon)
    assert shapes
    for html in (page.PAGE, page.RUNS_PAGE, page.FANOUT_PAGE):
        icons = re.findall(
            r'<link rel="icon" type="image/svg\+xml" '
            r'href="data:image/svg\+xml,([^"]+)">', html)
        assert len(icons) == 1
        icon = unquote(icons[0])
        assert re.findall(r" d='([^']+)'", icon) == shapes


def test_viz_headers_use_the_docs_logo():
    from fabriek.viz import page

    docs_logo = (
        ROOT / "docs" / "assets" / "fabriek-logo-on-dark.svg"
    ).read_text(encoding="utf-8")
    shapes = re.findall(r' d="([^"]+)"', docs_logo)
    assert shapes
    for html in (page.PAGE, page.RUNS_PAGE, page.FANOUT_PAGE):
        logo = re.search(
            r'<cds-header-name href="/"><svg class="logo"[^>]*'
            r'aria-label="fabriek">(.*?)</svg></cds-header-name>', html)
        assert logo
        assert re.findall(r' d="([^"]+)"', logo.group(1)) == shapes
