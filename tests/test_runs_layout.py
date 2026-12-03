"""Regression: the runs page sections must be spaced and paneled.

Siblings inside #list-view and #detail-view (filters, notices, panels)
were plain block-flow children with no margins, so every element on the
page touched the next one. The views must be flex columns with a gap like
the main page shell, and the filters form must sit in its own panel with a
header, matching the main dev loop page convention.

Also guards the hidden-attribute interaction: the views get author
display rules, which would override the UA [hidden] rule, so styles.css
must carry an explicit [hidden] guard or both views would render at once.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "fabriek" / "viz" / "assets"


def _read(name: str) -> str:
    return (ASSETS / name).read_text(encoding="utf-8")


def _collapse(css: str) -> str:
    return re.sub(r"\s+", " ", css)


def test_filters_form_is_a_panel_with_header():
    html = _read("runs.html")
    match = re.search(r'<form id="filters".*?</form>', html, re.S)
    assert match, "filters form missing from runs.html"
    form = match.group(0)
    assert '<div class="panel-h">' in form, (
        "filters form must carry a panel header like the main page panels")
    assert ">Filters<" in form, "filters panel header must be titled Filters"
    assert '<div class="filters-row">' in form, (
        "filters fields must sit in a padded row inside the panel")


def test_views_are_flex_columns_with_gap():
    css = _collapse(_read("styles.css"))
    assert "#list-view, #detail-view { display: flex;" in css, (
        "runs views must be flex columns so siblings get spaced")
    assert "gap: 12px;" in css


def test_hidden_guard_keeps_views_hideable():
    css = _collapse(_read("styles.css"))
    assert "[hidden] { display: none !important; }" in css, (
        "an explicit [hidden] guard must override author display rules, "
        "or list/detail views would both render at once")


def test_filters_panel_styles_exist():
    css = _collapse(_read("styles.css"))
    assert ".filters { display: flex; flex-direction: column;" in css, (
        "filters form must be panel-shaped (column, border, layer bg)")
    assert ".filters-row {" in css and "padding: 10px;" in css, (
        "filters row must be a padded wrap row")


def test_no_refresh_or_apply_buttons():
    html = _read("runs.html")
    assert 'id="refresh"' not in html, "Refresh button was dropped"
    assert 'id="apply"' not in html, "Apply button was dropped (filters auto-apply)"
    assert 'id="reset"' in html, "Reset button must remain"


def test_filters_row_stays_one_line_on_desktop():
    css = _collapse(_read("styles.css"))
    assert ".filters-row { display: flex; flex-wrap: nowrap;" in css, (
        "filters must not wrap onto stacked lines on desktop")
    assert (".runs-shell { padding: 12px; } "
            ".filters-row { flex-wrap: wrap; }") in css, (
        "filters may only wrap inside the 800px media query")


def test_status_checkboxes_in_a_row_on_desktop():
    css = _collapse(_read("styles.css"))
    assert ".status-field { border: 0; padding: 0; margin: 0; display: block;" in css, (
        "status fieldset inherits .field's flex column, stacking the four "
        "checkboxes vertically on desktop; it must return to block flow")
    assert ".status-field label { display: inline-flex;" in css, (
        "status labels must stay inline so they share one row on desktop")


def test_status_checkboxes_stack_on_mobile():
    css = _collapse(_read("styles.css"))
    assert (".filters-row { flex-wrap: wrap; } "
            ".status-field label { display: flex; }") in css, (
        "status labels may only stack vertically inside the 800px media query")


NEW_COLUMNS = ["Repo", "Source", "Branch", "Step", "Age"]
EXISTING_COLUMNS = ["Status", "Subject", "Thread", "Started", "Attempts",
                    "Verdicts", "Run dir"]


def test_new_columns_render_before_existing_columns():
    html = _read("runs.html")
    positions = [html.index(">" + name + "</cds-table-header-cell>")
                 for name in NEW_COLUMNS + EXISTING_COLUMNS]
    assert positions == sorted(positions), (
        "new metadata columns must sit left of the retained existing columns")
    for name in EXISTING_COLUMNS:
        assert ">" + name + "</cds-table-header-cell>" in html


def test_stats_link_and_repo_filter_and_search_render():
    html = _read("runs.html")
    assert '<a class="hdr-link" id="stats-link" href="/stats">Stats</a>' in html
    assert 'id="repo-options"' in html
    assert 'id="q"' in html and 'type="search"' in html
    assert 'id="fanout-chip"' in html and "Clear" in html


def test_all_five_status_filters_are_exposed():
    html = _read("runs.html")
    for status in ("success", "failed", "interrupted", "running",
                   "unreadable"):
        assert 'value="' + status + '"' in html


def test_rows_link_to_the_existing_detail_view():
    js = _read("runs.js")
    # The detail route resolves a run directory name, not a thread id.
    assert '"/history/" + encodeURIComponent(record.run_id)' in js
    assert 'encodeURIComponent(record.thread_id)' not in js


def test_new_columns_hide_when_empty():
    js = _read("runs.js")
    assert "setColumnVisibility" in js
    for name in ("repo", "source", "branch", "step", "age"):
        assert '"' + name + '"' in js


def test_stats_page_uses_existing_shell_and_chart_grid():
    html = _read("stats.html")
    assert 'class="runs-shell"' in html
    assert 'class="chart-grid"' in html
    assert 'id="stats-body"' in html
    assert "echarts.min.js" in html


def test_history_and_stats_have_no_fanout_back_marker():
    for name in ("runs.html", "stats.html"):
        assert _read(name).count("<!--fanout-back-->") == 0
    from fabriek.viz.page import RUNS_PAGE, STATS_PAGE
    assert RUNS_PAGE.count("<!--fanout-back-->") == 0
    assert STATS_PAGE.count("<!--fanout-back-->") == 0


def test_every_page_logo_links_home():
    for name in ("page.html", "runs.html", "stats.html", "fanout.html"):
        assert '<cds-header-name href="/">' in _read(name)
