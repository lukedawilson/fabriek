"""Unit 13 - the read-only historical runs view.

Covers the view-model serialization, the /history HTTP routes, the history
launcher mode, and the generated-page drift guard. Data comes from the same
real unit-12 fixture databases the reporting suite uses; the server is
exercised over a real socket on port 0.
"""

from __future__ import annotations

import hashlib
import http.client
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fabriek.engine.fanout_progress import FanoutProgress, ProgressRepo
from fabriek.viz import VizBus, serve_history, serve_viz
from fabriek.viz import runs_view
from fabriek.viz.page import FANOUT_PAGE, PAGE, RUNS_PAGE
from fabriek.viz.server import _header_safe

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "unit12"


@pytest.fixture
def runs_env(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    state = tmp_path / "state"
    shutil.copytree(FIXTURES / "runs", runs)
    shutil.copytree(FIXTURES / "state", state)
    monkeypatch.setenv("FABRIEK_RUNS_ROOT", str(runs))
    monkeypatch.setenv("FABRIEK_STATE_DIR", str(state))
    return runs, state


def _request(port, path, method="GET"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path)
    response = conn.getresponse()
    body = response.read()
    headers = dict(response.getheaders())
    conn.close()
    return response.status, headers, body


def _json(port, path):
    status, _headers, body = _request(port, path)
    return status, json.loads(body.decode("utf-8"))


@pytest.fixture
def pipeline_server():
    httpd, thread = serve_viz(VizBus(), "graph TD;\n", "subject", 0)
    yield httpd.server_address[1]
    httpd.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def history_server():
    httpd, thread = serve_history(0)
    yield httpd.server_address[1]
    httpd.shutdown()
    thread.join(timeout=5)


class TestViewPayloads:
    def test_list_payload_has_records_and_serialized_metrics(self, runs_env):
        payload = runs_view.list_payload(None, None, [])
        assert set(payload) == {"filters", "records", "repo_options",
                                "metrics", "repo_stats", "notice"}
        assert payload["filters"] == {
            "since": None, "until": None, "statuses": [],
            "repos": [], "fanout": None, "q": None}
        assert len(payload["records"]) == 6
        record = next(r for r in payload["records"]
                      if r["thread_id"] == "abcdef123456" or
                      r["run_dir"].endswith("abcdef123456"))
        assert set(record) >= {
            "thread_id", "run_dir", "subject", "ts_start", "ts_end",
            "status", "attempt_count", "verdict_summary"}
        assert record["attempt_count"] == 2
        assert isinstance(record["verdict_summary"], dict)
        loop = payload["metrics"]["loop_health"]
        first = next(iter(loop.values()))
        assert set(first) == {
            "name", "value", "provenance", "basis", "availability",
            "numerator", "denominator", "detail"}
        assert "threads" in payload["metrics"]
        # The payload must be pure JSON (ASCII, no dataclasses).
        encoded = json.dumps(payload, ensure_ascii=True)
        assert encoded.isascii()

    def test_list_payload_status_filter(self, runs_env):
        payload = runs_view.list_payload(None, None, ["success"])
        assert payload["records"]
        assert {r["status"] for r in payload["records"]} == {"success"}
        failed = runs_view.list_payload(None, None, ["failed"])
        assert failed["records"]
        assert {r["status"] for r in failed["records"]} == {"failed"}
        empty = runs_view.list_payload("2099-01-01", None, [])
        assert empty["records"] == []

    def test_parse_filters_rejects_bad_values(self):
        assert runs_view.parse_filters("not-a-date", None, None)[0] is None
        assert runs_view.parse_filters(None, "also-bad", None)[0] is None
        assert runs_view.parse_filters(None, None, ["nope"])[0] is None
        filters, error = runs_view.parse_filters(
            "2026-01-01", "2026-02-01", ["success", "failed"])
        assert error is None
        assert filters["statuses"] == ["success", "failed"]

    def test_detail_payload_shape_and_degradation(self, runs_env):
        payload = runs_view.detail_payload("abcdef123456")
        assert payload["run_id"] == "abcdef123456"
        assert len(payload["threads"]) == 2
        readable = next(t for t in payload["threads"]
                        if t["status"] == "success")
        assert [a["number"] for a in readable["attempts"]] == [1, 2]
        assert readable["attempts"][0]["verdicts"][0]["step"] == "brief"
        assert set(readable["metrics"]) >= {"status", "attempt_count"}
        artifacts = payload["artifacts"]
        assert set(artifacts) >= {"brief", "summary", "findings", "qa"}
        assert artifacts["summary"]["present"] is True
        assert artifacts["brief"]["present"] is False
        assert "facts" in artifacts
        assert payload["notice"] is None
        json.dumps(payload, ensure_ascii=True)

    def test_detail_payload_unknown_run_is_none(self, runs_env):
        assert runs_view.detail_payload("does-not-exist") is None

    def test_detail_payload_carries_unreadable_thread(self, runs_env):
        payload = runs_view.detail_payload("222222222222")
        unreadable = [t for t in payload["threads"]
                      if t["status"] == "unreadable"]
        assert unreadable and unreadable[0]["thread_id"] == "bad"
        assert unreadable[0]["metrics"]["status"]["availability"] == "available"


class TestRoutes:
    def test_runs_pages_and_data(self, runs_env, pipeline_server):
        status, headers, body = _request(pipeline_server, "/history")
        assert status == 200
        assert headers["Content-Type"].startswith("text/html")
        page = body.decode("utf-8")
        assert 'href="/"' in page
        assert "Current run" in page
        assert "<!--runs-back-->" not in page
        assert _request(pipeline_server, "/runs")[0] == 404

        status, payload = _json(pipeline_server, "/history/data")
        assert status == 200
        assert payload["records"]

        status, _headers, body = _request(
            pipeline_server, "/history/abcdef123456")
        assert status == 200
        assert "Current run" in body.decode("utf-8")

        status, detail = _json(
            pipeline_server, "/history/abcdef123456/data")
        assert status == 200
        assert detail["run_id"] == "abcdef123456"

    def test_unknown_run_is_404_json(self, runs_env, pipeline_server):
        status, payload = _json(pipeline_server, "/history/nope/data")
        assert status == 404
        assert "error" in payload

    def test_row_run_id_resolves_detail_route(self, runs_env,
                                               pipeline_server):
        payload = runs_view.list_payload(None, None, [])
        record = next(r for r in payload["records"]
                      if r["run_id"] == "111111111111")
        assert record["thread_id"] != record["run_id"]
        status, detail = _json(
            pipeline_server, "/history/" + record["run_id"] + "/data")
        assert status == 200
        assert detail["run_id"] == "111111111111"
        status, _payload = _json(
            pipeline_server, "/history/" + record["thread_id"] + "/data")
        assert status == 404

    def test_invalid_filters_are_400_json(self, runs_env, pipeline_server):
        status, payload = _json(
            pipeline_server, "/history/data?since=not-a-date")
        assert status == 400
        assert "error" in payload

    def test_non_get_is_405_with_allow(self, runs_env, pipeline_server):
        status, headers, body = _request(
            pipeline_server, "/history/data", method="POST")
        assert status == 405
        assert headers["Allow"] == "GET"
        assert json.loads(body.decode("utf-8"))["error"]

    def test_pipeline_mode_keeps_topology_and_live_page(
            self, runs_env, pipeline_server):
        status, payload = _json(pipeline_server, "/topology")
        assert status == 200
        assert payload["subject"] == "subject"
        status, _headers, body = _request(pipeline_server, "/")
        assert status == 200
        assert body.decode("utf-8") == PAGE
        assert 'href="/history"' in PAGE

    def test_history_mode_serves_runs_without_topology(
            self, runs_env, history_server):
        for path in ("/", "/history"):
            status, headers, body = _request(history_server, path)
            assert status == 200
            assert body.decode("utf-8") == RUNS_PAGE
            assert "Current run" not in body.decode("utf-8")
            assert "<!--runs-back-->" in body.decode("utf-8")
        assert _request(history_server, "/topology")[0] == 404
        assert _request(history_server, "/events")[0] == 404
        assert _request(history_server, "/runs")[0] == 404
        status, payload = _json(history_server, "/history/data")
        assert status == 200
        assert payload["records"]


class TestBuildPipeline:
    def test_generated_page_matches_rebuild(self):
        tool = _load_build_tool()
        assert tool.main(["--check"]) == 0

    def test_generated_page_carries_both_pages(self):
        assert PAGE
        assert RUNS_PAGE
        assert "id=\"runs-root\"" in RUNS_PAGE
        assert "echarts" in RUNS_PAGE.lower()
        assert RUNS_PAGE.isascii()

    def test_runs_page_has_back_marker_and_expander_affordances(self):
        # The back-to-current-run link is injected by the pipeline server in
        # place of the marker; standalone history mode serves the marker
        # (an inert HTML comment) so no navbar button appears there.
        assert RUNS_PAGE.count("<!--runs-back-->") == 1
        assert "Current run" not in RUNS_PAGE
        assert "Show more..." in RUNS_PAGE
        assert "Show less" in RUNS_PAGE
        assert "metric-summary-less" in RUNS_PAGE
        # The nav once carried a "Runs" link, but on the history page it is a
        # pointless self-link; the "All runs" breadcrumb covers back-to-list.
        assert '<a class="hdr-link" href="/history">Runs</a>' not in RUNS_PAGE

    def test_vendored_echarts_is_pinned_and_ascii(self):
        vendor = (ROOT / "src" / "fabriek" / "viz" / "assets"
                  / "echarts.min.js")
        data = vendor.read_bytes()
        assert len(data) == 1122885
        assert hashlib.sha256(data).hexdigest() == (
            "182157aedac7b25b5ea8f5d2ddb1a3a3eb6c3116492c157156ef6dda86270757")
        data.decode("ascii")

    @pytest.mark.skipif(shutil.which("node") is None,
                        reason="node required to exercise echarts")
    def test_vendored_echarts_renders_gauge_series(self):
        # Regression: the common bundle registered a gauge series that
        # rendered nothing (empty SVG shell), leaving the key-stat gauges
        # blank on the runs page. The vendored bundle must render real
        # gauge output.
        vendor = (ROOT / "src" / "fabriek" / "viz" / "assets"
                  / "echarts.min.js")
        driver = r"""
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(process.argv[1], "utf8");
const ctx = {
  console, setTimeout: () => 0, clearTimeout: () => 0,
  setInterval: () => 0, clearInterval: () => 0,
  requestAnimationFrame: () => 0, cancelAnimationFrame: () => 0
};
vm.createContext(ctx);
vm.runInContext(code, ctx);
const chart = ctx.echarts.init(null, null, {
  renderer: "svg", ssr: true, width: 400, height: 300
});
chart.setOption({ series: [{ type: "gauge", data: [{ value: 50 }] }] });
console.log(chart.renderToSVGString().length);
process.exit(0);
"""
        result = subprocess.run(
            ["node", "-e", driver, str(vendor)],
            capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr
        svg_len = int(result.stdout.strip())
        assert svg_len > 1000


def _load_build_tool():
    spec = importlib.util.spec_from_file_location(
        "build_viz_page_unit13", ROOT / "tools" / "build_viz_page.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _record(thread_id="t1", *, run_id=None, status="success",
            subject="subject", fanout_id="", repo="", repo_id="", branch="",
            slug="", pending=None, terminal_step=None,
            ts_start="2026-12-03T12:00:00Z",
            ts_end="2026-12-03T12:10:00Z"):
    from fabriek.reporting.sources import Attempt, RunRecord, StepVerdict
    final = {}
    for key, value in (
        ("fanout_id", fanout_id), ("fanout_repo", repo),
        ("fanout_repo_id", repo_id), ("fanout_branch", branch),
        ("fanout_slug", slug),
    ):
        if value:
            final[key] = value
    attempts = []
    if terminal_step:
        attempts = [Attempt(number=1, terminal_step=terminal_step,
                            verdicts=[StepVerdict(terminal_step, "pass")])]
    run_id = run_id or thread_id
    return RunRecord(
        thread_id=thread_id, run_id=run_id, dir=Path("/runs") / run_id,
        subject=subject, ts_start=ts_start, ts_end=ts_end, status=status,
        attempts=attempts, final=final, pending=pending or [])


class TestFanoutSummary:
    def test_summary_exposes_new_fields(self):
        record = _record(repo="api", repo_id="/repos/api",
                         fanout_id="fid", branch="loop/fanout/a", slug="a")
        summary = runs_view.record_summary(record)
        assert summary["repo"] == "api"
        assert summary["repo_id"] == "/repos/api"
        assert summary["fanout"] == "fid"
        assert summary["branch"] == "loop/fanout/a"
        assert summary["source"] == "a"

    def test_summary_exposes_run_id(self):
        record = _record("thread-uuid", run_id="run-dir")
        summary = runs_view.record_summary(record)
        assert summary["run_id"] == "run-dir"
        assert summary["thread_id"] == "thread-uuid"

    def test_old_record_metadata_is_blank(self):
        summary = runs_view.record_summary(_record())
        assert summary["repo"] == ""
        assert summary["repo_id"] == ""
        assert summary["fanout"] == ""

    def test_step_is_first_pending_while_running(self):
        record = _record(status="running", pending=["dev", "test"])
        assert runs_view.record_summary(record)["step"] == "dev"

    def test_step_is_terminal_step_for_finished_record(self):
        record = _record(status="success", terminal_step="qa")
        assert runs_view.record_summary(record)["step"] == "qa"


class TestMetadataFilters:
    def test_repo_group_is_or_and_selects_unattributed(self):
        api = _record("a", repo="api", repo_id="/repos/api")
        web = _record("w", repo="web", repo_id="/repos/web")
        old = _record("o")
        assert runs_view._matches_metadata(api, ["/repos/api"], None, None)
        assert runs_view._matches_metadata(web, ["/repos/api", "/repos/web"],
                                           None, None)
        assert not runs_view._matches_metadata(web, ["/repos/api"], None, None)
        assert runs_view._matches_metadata(
            old, [runs_view.UNATTRIBUTED], None, None)
        assert not runs_view._matches_metadata(api, [runs_view.UNATTRIBUTED],
                                               None, None)

    def test_groups_compose_with_and(self):
        record = _record(repo="api", repo_id="/repos/api", fanout_id="fid",
                         slug="unit-7")
        assert runs_view._matches_metadata(record, ["/repos/api"], "fid", "unit")
        assert not runs_view._matches_metadata(record, ["/repos/api"],
                                               "other", "unit")
        assert not runs_view._matches_metadata(record, ["/repos/api"], "fid",
                                               "absent")

    def test_search_covers_repo_source_branch_and_subject(self):
        record = _record(subject="Fix auth", repo="Api", repo_id="/api",
                         branch="loop/fanout/PLAN", slug="plan-x")
        assert runs_view._matches_metadata(record, None, None, "fix")
        assert runs_view._matches_metadata(record, None, None, "api")
        assert runs_view._matches_metadata(record, None, None, "plan")
        assert runs_view._matches_metadata(record, None, None, "AUTH")
        assert not runs_view._matches_metadata(record, None, None, "nope")


class TestFanoutPayloads:
    def test_unattributed_repo_filter_selects_all_fixture_records(self,
                                                                  runs_env):
        payload = runs_view.list_payload(
            None, None, [], repos=[runs_view.UNATTRIBUTED])
        assert len(payload["records"]) == 6

    def test_unknown_repo_id_selects_nothing(self, runs_env):
        payload = runs_view.list_payload(None, None, [], repos=["/nope"])
        assert payload["records"] == []

    def test_search_matches_subject_in_fixture(self, runs_env):
        every = runs_view.list_payload(None, None, [])
        subject = every["records"][0]["subject"]
        payload = runs_view.list_payload(None, None, [], q=subject)
        assert any(record["thread_id"] == every["records"][0]["thread_id"]
                   for record in payload["records"])

    def test_unknown_fanout_selects_nothing(self, runs_env):
        payload = runs_view.list_payload(None, None, [], fanout="absent")
        assert payload["records"] == []

    def test_stats_payload_groups_unattributed_fixture(self, runs_env):
        payload = runs_view.stats_payload(None, None)
        assert payload["stats"]["total_runs"] == 6
        rows = payload["stats"]["repos"]
        assert len(rows) == 1
        assert rows[0]["repo_id"] == ""
        assert rows[0]["repo"] == "(unattributed)"
        assert rows[0]["runs"] == 6
        json.dumps(payload, ensure_ascii=True)


class TestStatsRoutes:
    def test_stats_page_redirects_to_analytics(self, runs_env,
                                               history_server):
        status, headers, _body = _request(history_server, "/stats")
        assert status == 302
        assert headers["Location"] == "/history"

        status, headers, _body = _request(
            history_server, "/stats?fanout=fid")
        assert status == 302
        assert headers["Location"] == "/history?fanout=fid"

        status, payload = _json(history_server, "/stats/data")
        assert status == 200
        assert payload["stats"]["total_runs"] == 6

    def test_header_safe_strips_cr_and_lf(self):
        assert _header_safe("a\rb") == "ab"
        assert _header_safe("a\nb") == "ab"
        assert _header_safe("a\r\nb") == "ab"
        assert _header_safe("/history?window=7") == "/history?window=7"

    def test_stats_window_redirect_keeps_query_without_crlf(
            self, runs_env, history_server):
        status, headers, _body = _request(
            history_server, "/stats?window=7")
        assert status == 302
        assert headers["Location"] == "/history?window=7"
        assert "\r" not in headers["Location"]
        assert "\n" not in headers["Location"]

    def test_stats_data_repo_and_window_filters(self, runs_env,
                                                history_server):
        status, payload = _json(
            history_server, "/stats/data?repo=(unattributed)")
        assert status == 200
        assert payload["stats"]["total_runs"] == 6

        status, payload = _json(
            history_server, "/stats/data?repo=%2Fnope")
        assert status == 200
        assert payload["stats"]["total_runs"] == 0

        status, payload = _json(
            history_server, "/stats/data?since=2099-01-01")
        assert status == 200
        assert payload["stats"]["total_runs"] == 0

    def test_stats_invalid_datetime_is_400(self, runs_env, history_server):
        status, payload = _json(
            history_server, "/stats/data?since=not-a-date")
        assert status == 400
        assert "error" in payload

    def test_runs_data_repo_param_is_not_comma_split(self, runs_env,
                                                     history_server):
        status, payload = _json(
            history_server, "/history/data?repo=%2Frepos%2Ca%2Cb")
        assert status == 200
        assert payload["records"] == []
        assert payload["filters"]["repos"] == ["/repos,a,b"]


def _dir_data(run_id, fanout_repo, fanout_repo_id, ts_start):
    from fabriek.reporting.sources import Checkpoint, DirData, ThreadRaw
    values = {
        "subject": run_id,
        "outcome": "success",
        "attempt": 1,
        "fanout_id": "fid",
        "fanout_repo": fanout_repo,
        "fanout_repo_id": fanout_repo_id,
        "fanout_branch": "loop/fanout/" + run_id,
        "fanout_slug": run_id,
    }
    checkpoint = Checkpoint(ts=ts_start, checkpoint_ns="", checkpoint_id="1",
                            channel_values=values, rowid=0)
    thread = ThreadRaw(thread_id=run_id, checkpoints=[checkpoint])
    return DirData(run_id=run_id, path=Path("/runs") / run_id,
                   threads=[thread])


class TestRenameAndAliasReuse:
    def _records(self):
        from fabriek.reporting.sources import build_run_records
        dirs = [
            _dir_data("old", "api-old", "/repos/api",
                      "2026-12-01T10:00:00+00:00"),
            _dir_data("new", "api-new", "/repos/api",
                      "2026-12-02T10:00:00+00:00"),
            _dir_data("other", "api-new", "/repos/other",
                      "2026-12-02T11:00:00+00:00"),
        ]
        return build_run_records(dirs, [])

    def test_history_filter_by_id_returns_the_whole_renamed_repo(self):
        records = self._records()
        selected = [r for r in records
                    if runs_view._matches_metadata(r, ["/repos/api"], "fid",
                                                   None)]
        assert {r.run_id for r in selected} == {"old", "new"}

    def test_stats_drill_down_id_equals_history_filter(self):
        from fabriek.reporting.metrics import repo_stats
        records = self._records()
        stats = repo_stats(records)
        api = next(row for row in stats["repos"]
                   if row["repo_id"] == "/repos/api")
        assert api["runs"] == 2
        # /repos/other reuses the api-new alias, so the label carries its id.
        assert api["repo"] == "api-new (/repos/api)"
        history = [r for r in records
                   if runs_view._matches_metadata(
                       r, [api["repo_id"]], None, None)]
        assert len(history) == api["runs"]

    def test_reused_alias_does_not_merge_paths(self):
        from fabriek.reporting.metrics import repo_stats
        records = self._records()
        other = [r for r in records
                 if runs_view._matches_metadata(r, ["/repos/other"], None,
                                                None)]
        assert {r.run_id for r in other} == {"other"}
        stats = repo_stats(records)
        assert len(stats["repos"]) == 2

    def test_repo_options_disambiguate_equal_aliases(self):
        from fabriek.reporting.sources import build_run_records
        dirs = [
            _dir_data("one", "api", "/repos/one",
                      "2026-12-01T10:00:00+00:00"),
            _dir_data("two", "api", "/repos/two",
                      "2026-12-02T10:00:00+00:00"),
        ]
        options = runs_view._repo_options(build_run_records(dirs, []))
        labels = {option["id"]: option["repo"] for option in options}
        assert labels["/repos/one"] == "api (/repos/one)"
        assert labels["/repos/two"] == "api (/repos/two)"


class _FakeProgress:
    fanout_id = "20261203T163341Z-82300"

    def snapshot(self):
        return {
            "fanout_id": self.fanout_id,
            "state": "running",
            "started_at": "2026-12-03T16:33:41+00:00",
            "finished_at": "",
            "interrupted": False,
            "summary": {"repos": 1, "runs": 0, "passed": 0, "failed": 0,
                        "elapsed_seconds": 3},
            "rows": [{"repo": "api", "source": "(resolving)", "branch": "",
                      "state": "starting", "age": "<1m", "live": ""}],
        }


@pytest.fixture
def fanout_server():
    httpd, thread = serve_history(0, fanout=_FakeProgress())
    yield httpd.server_address[1]
    httpd.shutdown()
    thread.join(timeout=5)


class TestRealProgressRoutes:
    """The shared in-repo progress store renders through the same routes."""

    def test_one_row_snapshot_is_served(self):
        progress = FanoutProgress(
            "20261203T163341Z-82300", [ProgressRepo("api", "/repos/api")])
        progress.repo_started("api")
        progress.entry_planned("api", {"slug": "plan-a", "label": "plan a",
                                       "branch": "loop/fanout/plan-a"})
        progress.entry_started("api", {"slug": "plan-a",
                                       "viz_url": "http://127.0.0.1:9001"})
        progress.entry_final("api", {
            "slug": "plan-a", "branch": "loop/fanout/plan-a",
            "viz_url": "http://127.0.0.1:9001", "outcome": "PASSED",
            "started_at": "2026-12-03T16:33:41+00:00",
            "finished_at": "2026-12-03T16:34:41+00:00"})
        progress.repo_outcome("api", "SUCCESS")
        progress.finish(0, False)

        httpd, thread = serve_history(0, fanout=progress)
        try:
            port = httpd.server_address[1]
            base = f"/fanout/{progress.fanout_id}"
            status, _headers, body = _request(port, base)
            assert status == 200
            assert body.decode("utf-8") == FANOUT_PAGE
            status, payload = _json(port, base + "/data")
            assert status == 200
            assert payload == progress.snapshot()
            assert payload["state"] == "finished"
            assert len(payload["rows"]) == 1
            assert payload["rows"][0]["source"] == "plan-a"
            assert payload["rows"][0]["live"] == "http://127.0.0.1:9001"
            assert payload["summary"]["passed"] == 1
        finally:
            httpd.shutdown()
            thread.join(timeout=5)

    def test_home_url_replaces_the_page_header(self):
        progress = FanoutProgress(
            "20261203T163341Z-82300", [ProgressRepo("api", "/repos/api")])
        httpd, thread = serve_history(
            0, fanout=progress, home_url="http://outer/board")
        try:
            port = httpd.server_address[1]
            for path in (f"/fanout/{progress.fanout_id}", "/history"):
                status, _headers, body = _request(port, path)
                page = body.decode("utf-8")
                assert status == 200
                assert '<cds-header-name href="http://outer/board">' in page
                assert '<cds-header-name href="/">' not in page
        finally:
            httpd.shutdown()
            thread.join(timeout=5)

    def test_home_url_is_escaped_in_the_page_header(self):
        hostile = 'http://outer/board"><script>alert(1)</script>'
        progress = FanoutProgress(
            "20261203T163341Z-82300", [ProgressRepo("api", "/repos/api")])
        httpd, thread = serve_history(
            0, fanout=progress, home_url=hostile)
        try:
            port = httpd.server_address[1]
            for path in (f"/fanout/{progress.fanout_id}", "/history"):
                status, _headers, body = _request(port, path)
                page = body.decode("utf-8")
                assert status == 200
                assert ("<cds-header-name href="
                        '"http://outer/board&quot;&gt;&lt;script&gt;'
                        'alert(1)&lt;/script&gt;">') in page
                assert "<script>alert(1)</script>" not in page
        finally:
            httpd.shutdown()
            thread.join(timeout=5)


class TestFanoutRoutes:
    def test_root_and_fanout_redirect_to_landing_page(self, fanout_server):
        progress = _FakeProgress()
        for path in ("/", "/fanout"):
            status, headers, body = _request(fanout_server, path)
            assert status == 302
            assert headers["Location"] == (
                f"/fanout/{progress.fanout_id}")

    def test_landing_page_and_data(self, fanout_server):
        progress = _FakeProgress()
        base = f"/fanout/{progress.fanout_id}"
        status, _headers, body = _request(fanout_server, base)
        assert status == 200
        assert body.decode("utf-8") == FANOUT_PAGE
        assert 'id="fanout-root"' in body.decode("utf-8")
        status, payload = _json(fanout_server, base + "/data")
        assert status == 200
        assert payload == progress.snapshot()

    def test_wrong_id_is_404(self, fanout_server):
        progress = _FakeProgress()
        assert _request(
            fanout_server, "/fanout/other-id")[0] == 404
        assert _request(
            fanout_server, "/fanout/other-id/data")[0] == 404

    def test_run_page_logo_links_to_landing_when_configured(self):
        url = "http://127.0.0.1:8501/fanout/fid"
        httpd, thread = serve_viz(
            VizBus(), "graph TD;\n", "subject", 0, fanout_url=url)
        try:
            status, _headers, body = _request(
                httpd.server_address[1], "/")
        finally:
            httpd.shutdown()
            thread.join(timeout=5)
        page = body.decode("utf-8")
        assert status == 200
        assert f'<cds-header-name href="{url}">' in page
        assert ">Fanout</a>" not in page

    def test_run_page_has_no_fanout_link_without_a_landing_page(
            self, pipeline_server):
        status, _headers, body = _request(pipeline_server, "/")
        page = body.decode("utf-8")
        assert status == 200
        assert ">Fanout</a>" not in page

    def test_plain_server_has_no_fanout_route(self, history_server):
        status, _headers, body = _request(history_server, "/")
        assert status == 200
        assert body.decode("utf-8") == RUNS_PAGE
        assert 'href="/fanout/' not in body.decode("utf-8")
        assert _request(history_server, "/fanout")[0] == 404
        assert _request(history_server, "/fanout/any-id")[0] == 404
        assert _request(history_server, "/fanout/any-id/data")[0] == 404

    def test_history_has_no_fanout_toolbar_link(self, fanout_server):
        status, _headers, body = _request(fanout_server, "/history")
        assert status == 200
        assert 'href="/fanout/' not in body.decode("utf-8")

    def test_history_stays_unchanged_without_progress(self, history_server):
        status, _headers, body = _request(history_server, "/history")
        assert status == 200
        assert "/fanout/" not in body.decode("utf-8")


class TestPageShell:
    def test_every_page_logo_links_home(self):
        for page in (PAGE, RUNS_PAGE, FANOUT_PAGE):
            assert '<cds-header-name href="/">' in page

    def test_page_titles(self):
        assert "<title>live - fabriek</title>" in PAGE
        assert "<title>analytics - fabriek</title>" in RUNS_PAGE
        assert "<title>fabriek</title>" in FANOUT_PAGE
