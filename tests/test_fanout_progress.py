"""The shared, stdlib-only fanout progress model and history-page helpers.

``FanoutProgress`` is the single live-state store behind the landing page for
both the in-repo fanout (fed directly from ``_execute``) and the cross-repo
fanout (fed from child protocol lines). The tests pin the row lifecycle, the
snapshot payload shape, age formatting, and the history-server/browser helpers
that both callers share.
"""

from __future__ import annotations

import threading

import pytest

from fabriek.engine import fanout_progress
from fabriek.engine.fanout_progress import (
    ABORTED,
    FAILED,
    PASSED,
    PENDING,
    RUNNING,
    SKIPPED,
    STARTING,
    FanoutProgress,
    ProgressRepo,
    _format_age,
    _parse_iso,
    new_fanout_id,
    open_fanout_page,
    start_fanout_browser,
    unique_fanout_id,
)


def _progress(*names: str) -> FanoutProgress:
    return FanoutProgress(
        "20261203T163341Z-82300", [ProgressRepo(name, "/" + name)
                                   for name in names])


class TestProgressRepos:
    def test_accepts_plain_progress_repos_not_engine_repos(self):
        progress = _progress("api", "web")
        assert [repo.name for repo in progress.repos] == ["api", "web"]

    def test_initial_snapshot_has_placeholders_in_manifest_order(self):
        snapshot = _progress("api", "web").snapshot()
        assert snapshot["state"] == "starting"
        assert snapshot["fanout_id"] == "20261203T163341Z-82300"
        assert [row["repo"] for row in snapshot["rows"]] == ["api", "web"]
        assert [row["source"] for row in snapshot["rows"]] == [
            "(resolving)", "(resolving)"]
        assert all(row["state"] == "starting" for row in snapshot["rows"])
        assert snapshot["summary"]["repos"] == 2
        assert snapshot["summary"]["runs"] == 0


class TestProgressLifecycle:
    def test_repo_started_moves_top_state_only(self):
        progress = _progress("api")
        progress.repo_started("api")
        snapshot = progress.snapshot()
        assert snapshot["state"] == "running"
        assert snapshot["rows"][0]["state"] == "starting"

    def test_planned_line_replaces_placeholder(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "demo", "label": "plan demo.md",
            "branch": "loop/fanout/demo"})
        snapshot = progress.snapshot()
        assert len(snapshot["rows"]) == 1
        row = snapshot["rows"][0]
        assert row["source"] == "demo"
        assert row["label"] == "plan demo.md"
        assert row["branch"] == "loop/fanout/demo"
        assert row["state"] == PENDING.lower()
        assert row["age"] != "-"
        assert snapshot["summary"]["runs"] == 1
        assert snapshot["summary"]["passed"] == 0

    def test_show_placeholders_false_starts_empty_and_plans_on_demand(self):
        progress = FanoutProgress(
            "20261203T163341Z-82300", [ProgressRepo("api")],
            show_placeholders=False)
        assert progress.snapshot()["rows"] == []
        progress.add_repo("web")
        assert [repo.name for repo in progress.repos] == ["api", "web"]
        assert progress.snapshot()["rows"] == []
        progress.entry_planned("web", {
            "slug": "story", "label": "Story title", "branch": "b"})
        row = progress.snapshot()["rows"][0]
        assert row["repo"] == "web"
        assert row["source"] == "story"
        assert row["label"] == "Story title"
        assert row["state"] == PENDING.lower()

    def test_add_repo_with_placeholders_adds_a_resolving_row(self):
        progress = _progress("api")
        progress.add_repo("web")
        rows = progress.snapshot()["rows"]
        assert [row["repo"] for row in rows] == ["api", "web"]
        assert [row["source"] for row in rows] == [
            "(resolving)", "(resolving)"]

    def test_add_repo_rejects_empty_and_duplicate(self):
        progress = _progress("api")
        with pytest.raises(ValueError):
            progress.add_repo("")
        with pytest.raises(ValueError):
            progress.add_repo("api")

    def test_second_planned_line_appends_in_emission_order(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "unit-7", "label": "unit unit-7",
            "branch": "loop/fanout/unit-7"})
        progress.entry_planned("api", {
            "slug": "plan-b", "label": "plan b",
            "branch": "loop/fanout/plan-b"})
        rows = progress.snapshot()["rows"]
        assert [row["source"] for row in rows] == ["unit-7", "plan-b"]
        assert progress.snapshot()["summary"]["runs"] == 2

    def test_entry_started_promotes_row_and_stores_url(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        assert progress.entry_started("api", {
            "slug": "a", "viz_url": "http://127.0.0.1:9"}) is True
        row = progress.snapshot()["rows"][0]
        assert row["state"] == "running"
        assert row["live"] == "http://127.0.0.1:9"
        assert row["age"] != "-"

    def test_unknown_entry_started_is_ignored(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        assert progress.entry_started("api", {
            "slug": "ghost", "viz_url": "http://x"}) is False
        assert progress.snapshot()["rows"][0]["live"] == ""

    def test_final_line_updates_the_planned_row_once(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "demo", "label": "plan demo.md",
            "branch": "loop/fanout/demo"})
        progress.entry_started("api", {
            "slug": "demo", "viz_url": "http://127.0.0.1:50201"})
        progress.entry_final("api", {
            "slug": "demo", "label": "plan demo.md",
            "branch": "loop/fanout/demo", "worktree": "w",
            "viz_url": "http://127.0.0.1:50201", "outcome": PASSED,
            "started_at": "2026-12-03T12:00:00+00:00",
            "finished_at": "2026-12-03T12:01:00+00:00"})
        snapshot = progress.snapshot()
        assert len(snapshot["rows"]) == 1
        row = snapshot["rows"][0]
        assert row["state"] == "passed"
        assert row["live"] == "http://127.0.0.1:50201"
        assert snapshot["summary"]["runs"] == 1
        assert snapshot["summary"]["passed"] == 1
        assert snapshot["summary"]["failed"] == 0

    def test_final_without_planned_replaces_placeholder(self):
        progress = _progress("api")
        progress.entry_final("api", {
            "slug": "a", "branch": "b", "viz_url": "http://x",
            "outcome": SKIPPED, "started_at": "", "finished_at": ""})
        rows = progress.snapshot()["rows"]
        assert len(rows) == 1
        assert rows[0]["source"] == "a"
        assert rows[0]["state"] == "skipped"
        assert rows[0]["live"] == "http://x"

    def test_failed_repo_without_entries_reports_one_orchestrator_row(self):
        progress = _progress("api")
        progress.repo_started("api")
        progress.repo_outcome("api", "FAILURE")
        snapshot = progress.snapshot()
        assert len(snapshot["rows"]) == 1
        row = snapshot["rows"][0]
        assert row["source"] == "(orchestrator)"
        assert row["state"] == "failed"
        assert snapshot["summary"]["failed"] == 1
        assert snapshot["summary"]["runs"] == 1

    def test_successful_repo_aborts_unresolved_planned_rows(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        progress.repo_outcome("api", "SUCCESS")
        rows = progress.snapshot()["rows"]
        assert [row["source"] for row in rows] == ["a"]
        assert rows[0]["state"] == "aborted"

    def test_finish_sets_terminal_state_and_elapsed(self):
        progress = _progress("api")
        progress.finish(1, True)
        snapshot = progress.snapshot()
        assert snapshot["state"] == "finished"
        assert snapshot["finished_at"]
        assert snapshot["interrupted"] is True
        assert snapshot["summary"]["elapsed_seconds"] >= 0

    def test_engine_states_lowercase_for_display(self):
        progress = _progress("api")
        assert progress.snapshot()["rows"][0]["state"] == STARTING.lower()
        progress.entry_planned("api", {"slug": "a", "label": "a",
                                       "branch": "b"})
        progress.entry_started("api", {"slug": "a", "viz_url": "http://x"})
        assert progress.snapshot()["rows"][0]["state"] == RUNNING.lower()

    def test_concurrent_mutators_and_snapshot_do_not_raise(self):
        progress = _progress("api", "web")
        errors: list[BaseException] = []

        def mutate():
            try:
                for index in range(50):
                    progress.repo_started("api")
                    progress.entry_planned("api", {
                        "slug": f"e{index}", "label": "l", "branch": "b"})
                    progress.entry_started("api", {
                        "slug": f"e{index}", "viz_url": "http://x"})
                    progress.entry_final("api", {
                        "slug": f"e{index}", "branch": "b",
                        "viz_url": "http://x", "outcome": PASSED,
                        "started_at": "", "finished_at": ""})
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        workers = [threading.Thread(target=mutate) for _ in range(3)]
        for worker in workers:
            worker.start()
        snapshots = []
        while any(worker.is_alive() for worker in workers):
            snapshots.append(progress.snapshot())
        for worker in workers:
            worker.join(timeout=5)
        snapshots.append(progress.snapshot())
        assert not errors
        assert snapshots
        last = snapshots[-1]
        assert {row["repo"] for row in last["rows"]} == {"api", "web"}


class TestOutcomeConstants:
    def test_constants_are_the_wire_outcomes(self):
        assert PASSED == "PASSED"
        assert FAILED == "FAILED"
        assert ABORTED == "ABORTED"
        assert SKIPPED == "SKIPPED"


class TestFormatting:
    def test_format_age_buckets(self):
        assert _format_age("", "") == "-"
        assert _format_age("2026-12-03T12:00:00+00:00",
                           "2026-12-03T12:00:30+00:00") == "<1m"
        assert _format_age("2026-12-03T12:00:00+00:00",
                           "2026-12-03T12:05:00+00:00") == "5m"
        assert _format_age("2026-12-03T12:00:00+00:00",
                           "2026-12-03T15:00:00+00:00") == "3h"
        assert _format_age("2026-12-03T12:00:00+00:00",
                           "2026-12-05T12:00:00+00:00") == "2d"

    def test_parse_iso_accepts_naive_and_rejects_junk(self):
        parsed = _parse_iso("2026-12-03T12:00:00")
        assert parsed is not None and parsed.tzinfo is not None
        assert _parse_iso("") is None
        assert _parse_iso("not a date") is None

    def test_new_fanout_id_shape(self):
        value = new_fanout_id(pid=4210)
        assert value.endswith("-4210")
        assert "T" in value and "Z-" in value


class TestHistoryHelpers:
    def test_start_history_lazy_imports_and_forwards_progress(self, monkeypatch):
        import types
        import fabriek.viz.server

        calls = {}
        fake = (types.SimpleNamespace(server_address=("127.0.0.1", 1234)),
                object())

        def fake_serve_history(port, fanout=None, home_url=None):
            calls["port"] = port
            calls["fanout"] = fanout
            calls["home_url"] = home_url
            return fake

        monkeypatch.setattr(
            fabriek.viz.server, "serve_history", fake_serve_history)
        progress = _progress("api")
        result = fanout_progress.start_history(
            0, fanout=progress, home_url="http://outer/board")
        assert result is fake
        assert calls == {
            "port": 0, "fanout": progress,
            "home_url": "http://outer/board"}

    def test_open_fanout_page_prints_notice_on_false(self, monkeypatch, capsys):
        monkeypatch.setattr("webbrowser.open", lambda url: False)
        open_fanout_page("http://127.0.0.1:9/fanout/x")
        assert "http://127.0.0.1:9/fanout/x" in capsys.readouterr().out

    def test_open_fanout_page_prints_notice_on_exception(self, monkeypatch,
                                                         capsys):
        def boom(url):
            raise RuntimeError("no display")

        monkeypatch.setattr("webbrowser.open", boom)
        open_fanout_page("http://127.0.0.1:9/fanout/x")
        assert "http://127.0.0.1:9/fanout/x" in capsys.readouterr().out

    def test_start_fanout_browser_uses_daemon_thread(self, monkeypatch):
        started = threading.Event()
        release = threading.Event()

        def blocking_open(url):
            started.set()
            release.wait(timeout=5)

        thread = start_fanout_browser("http://x/fanout/y",
                                      opener=blocking_open)
        try:
            assert thread.daemon is True
            assert started.wait(timeout=5)
        finally:
            release.set()
            thread.join(timeout=5)
        assert not thread.is_alive()


class TestProgressEntryStep:
    def _running(self) -> FanoutProgress:
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        progress.entry_started("api", {"slug": "a", "viz_url": "http://x"})
        return progress

    def test_step_reaches_the_running_row(self):
        progress = self._running()
        assert progress.entry_step("api", {"slug": "a",
                                           "step": "check"}) is True
        row = progress.snapshot()["rows"][0]
        assert row["state"] == "running"
        assert row["step"] == "check"

    def test_step_before_entry_started_is_refused(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        assert progress.entry_step("api", {"slug": "a",
                                           "step": "check"}) is False
        assert progress.snapshot()["rows"][0]["step"] == ""

    def test_unknown_slug_is_refused_without_creating_a_row(self):
        progress = self._running()
        assert progress.entry_step("api", {"slug": "ghost",
                                           "step": "check"}) is False
        rows = progress.snapshot()["rows"]
        assert [row["source"] for row in rows] == ["a"]
        assert rows[0]["step"] == ""

    def test_later_step_replaces_the_previous_one(self):
        progress = self._running()
        progress.entry_step("api", {"slug": "a", "step": "check"})
        progress.entry_step("api", {"slug": "a", "step": "review"})
        assert progress.snapshot()["rows"][0]["step"] == "review"

    @pytest.mark.parametrize("outcome", [PASSED, FAILED, ABORTED, SKIPPED])
    def test_terminal_outcome_hides_a_recorded_step(self, outcome):
        progress = self._running()
        progress.entry_step("api", {"slug": "a", "step": "check"})
        progress.entry_final("api", {
            "slug": "a", "branch": "b", "viz_url": "http://x",
            "outcome": outcome, "started_at": "", "finished_at": ""})
        row = progress.snapshot()["rows"][0]
        assert row["state"] == outcome.lower()
        assert row["step"] == ""

    def test_snapshot_row_exposes_the_step_key(self):
        row = self._running().snapshot()["rows"][0]
        assert "step" in row and row["step"] == ""


class TestSnapshotMetadata:
    def test_default_snapshot_has_no_optional_metadata(self):
        snapshot = _progress("api").snapshot()
        assert "title" not in snapshot
        assert "labels" not in snapshot
        assert "hint" not in snapshot
        assert "live_label" not in snapshot
        assert snapshot["show_analytics"] is True

    def test_metadata_round_trips_and_keeps_row_and_summary_shape(self):
        progress = FanoutProgress(
            "fid", [ProgressRepo("api")], title="Delivery",
            labels={"repos": "Stories", "runs": "Phases"},
            show_analytics=False, hint="", live_label="phase")
        snapshot = progress.snapshot()
        assert snapshot["title"] == "Delivery"
        assert snapshot["labels"] == {"repos": "Stories", "runs": "Phases"}
        assert snapshot["show_analytics"] is False
        assert snapshot["hint"] == ""
        assert snapshot["live_label"] == "phase"
        assert snapshot["summary"]["repos"] == 1
        assert snapshot["rows"][0]["source"] == "(resolving)"

    def test_clear_link_clears_a_planned_row_only(self):
        progress = _progress("api")
        progress.entry_planned("api", {"slug": "a", "label": "a",
                                       "branch": "b"})
        progress.entry_started("api", {"slug": "a",
                                       "viz_url": "http://x"})
        assert progress.clear_link("api", "a") is True
        assert progress.snapshot()["rows"][0]["live"] == ""
        assert progress.clear_link("api", "ghost") is False
        assert progress.clear_link("api", "(resolving)") is False

    def test_replan_resets_a_terminal_row(self):
        progress = _progress("api")
        progress.entry_planned("api", {"slug": "a", "label": "a",
                                       "branch": "b"})
        progress.entry_started("api", {"slug": "a", "viz_url": "http://x"})
        progress.entry_final("api", {"slug": "a", "outcome": PASSED,
                                     "viz_url": "http://x"})
        row = progress.snapshot()["rows"][0]
        assert row["state"] == "passed"
        progress.entry_planned("api", {"slug": "a", "label": "a2",
                                       "branch": "b"})
        row = progress.snapshot()["rows"][0]
        assert row["state"] == PENDING.lower()
        assert row["label"] == "a2"
        assert row["live"] == ""


class TestUniqueFanoutId:
    def test_two_same_second_ids_differ_and_keep_the_base_prefix(self):
        first = unique_fanout_id()
        second = unique_fanout_id()
        assert first != second
        base = new_fanout_id()
        assert first.startswith(base + "-")
        suffix = first.rsplit("-", 1)[1]
        assert len(suffix) == 4
        int(suffix, 16)
