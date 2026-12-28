"""Static shape of the live fanout landing page.

The page reuses the existing Carbon shell and status classes; these checks
pin the required structure so a page rebuild cannot silently drop a column,
the ctrl+c hint, or the history and stats navigation.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "fabriek" / "viz" / "assets"


def _source() -> str:
    return (ASSETS / "fanout.html").read_text(encoding="utf-8")


def _page() -> str:
    from fabriek.viz.page import FANOUT_PAGE
    return FANOUT_PAGE


def test_header_nav_and_root():
    page = _page()
    assert "<title>fabriek</title>" in page
    assert '<cds-header-name href="/"><svg class="logo"' in page
    assert 'id="fanout-root"' in page
    assert 'id="fanout-link"' not in page
    assert ">Fanout</a>" not in page
    assert ">Analytics<" in page
    assert ">History<" not in page
    assert ">Stats<" not in page
    assert 'id="theme-toggle"' in page


def test_summary_metrics():
    page = _page()
    for label in ("Repos", "Runs", "Passed", "Failed"):
        assert f">{label}<" in page
    assert "metric-grid" in page
    assert "metric-card" in page
    assert "metric-value" in page


def test_table_columns_and_footer():
    page = _page()
    for column in ("Repo", "Source", "Branch", "Step", "Age", "Live",
                   "Analytics"):
        assert f">{column}</cds-table-header-cell>" in page
    assert 'class="runs-table"' in page
    assert "Press ctrl+c in the terminal to stop the run" in page
    assert 'id="fanout-body"' in page


def test_only_shell_and_data_table_scripts():
    page = _page()
    assert "/vendor/ui-shell.min.js" in page
    assert "/vendor/data-table.min.js" in page
    assert "/vendor/checkbox.min.js" not in page
    assert "/vendor/tile.min.js" not in page
    assert "echarts" not in page.lower()


def test_no_inline_style_attributes_and_ascii():
    page = _page()
    assert 'style="' not in page
    assert page.isascii()


def test_source_assets_inlined_once():
    source = _source()
    assert source.count("vendor/themes.css") == 1
    assert source.count("styles.css") == 1
    assert source.count('<script src="fanout.js"></script>') == 1
