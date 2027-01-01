"""Unit 12 - run-history reporting CLI.

The fixture is a sanitized slice of checkpoint databases produced by the real
engine (LangGraph ``SqliteSaver`` + engine graph nodes) with only the SDK
network boundary stubbed; see ``tests/fixtures/unit12/PROVENANCE.md`` and
``regen_fixture.py``. Synthetic rows appear only for the two documented edge
cases (corrupt blob, legacy prose).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import fabriek.engine.cli as cli

import pytest

from fabriek.engine.cli import main
from fabriek.reporting import (
    apply_filters,
    build_run_records,
    discover,
    pure_metrics,
    read_audit,
    read_dir,
    render_markdown,
)
from fabriek.reporting.sources import (
    AuditRecord,
    RunRecord,
    _join_audit,
    _status,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "unit12"
FIXTURE_RUNS = FIXTURES / "runs"
FIXTURE_STATE = FIXTURES / "state"
ALL_RUN_IDS = ["111111111111", "222222222222", "333333333333",
               "444444444444", "abcdef123456"]


def _records(run_ids=None, audit=None):
    ids = ALL_RUN_IDS if run_ids is None else run_ids
    dirs = [read_dir(FIXTURE_RUNS / name) for name in ids]
    return build_run_records(dirs, audit or [])


def _by_status(records, status):
    matches = [record for record in records if record.status == status]
    assert matches, f"no {status} record in {[r.status for r in records]}"
    return matches[0]


def test_fixture_is_a_real_engine_dump():
    provenance = (FIXTURES / "PROVENANCE.md").read_text(encoding="utf-8")
    assert "real engine" in provenance
    assert "sanitized" in provenance
    assert (FIXTURES / "regen_fixture.py").is_file()
    for name in ALL_RUN_IDS:
        assert (FIXTURE_RUNS / name / "loop-checkpoints-v2.sqlite").is_file()


# --- discovery / reading -------------------------------------------------

def test_discover_skips_dirs_without_sqlite(tmp_path):
    root = tmp_path / "runs"
    shutil.copytree(FIXTURE_RUNS, root)
    (root / "bbbbbbbbbbbb").mkdir()
    (root / "junk.txt").write_text("x", encoding="utf-8")
    assert [p.name for p in discover(root)] == ALL_RUN_IDS


def test_missing_runs_root_is_empty_not_error(tmp_path):
    assert discover(tmp_path / "nope") == []


def test_read_dir_is_read_only_and_never_needs_wal():
    run_dir = FIXTURE_RUNS / "abcdef123456"
    before = sorted(path.name for path in run_dir.iterdir())
    data = read_dir(run_dir)
    after = sorted(path.name for path in run_dir.iterdir())
    assert before == after
    assert not (run_dir / "loop-checkpoints-v2.sqlite-wal").exists()
    assert not (run_dir / "loop-checkpoints-v2.sqlite-shm").exists()
    assert len(data.threads) == 2


def test_unreadable_blob_marks_thread_only():
    records = _records(["abcdef123456", "222222222222"])
    unreadable = _by_status(records, "unreadable")
    assert unreadable.thread_id == "bad"
    assert unreadable.error
    assert any(record.status == "success" for record in records)


def test_audit_reader_keeps_only_command_rows_and_reads_rotation():
    rows = read_audit(FIXTURE_STATE)
    assert [row.step for row in rows] == ["test", "dev", "dev", "test"]
    assert all(row.exit_code is not None for row in rows)
    assert any(row.source == "sandbox-audit.jsonl.1" for row in rows)
    assert not any(row.step == "" for row in rows)


def test_missing_audit_files_yield_empty_pool(tmp_path):
    assert read_audit(tmp_path / "none") == []


# --- normalization -------------------------------------------------------

def test_attempts_segmented_by_verdict_reset():
    record = _by_status(_records(["abcdef123456"]), "success")
    assert [attempt.number for attempt in record.attempts] == [1, 2]
    assert [(v.step, v.verdict) for v in record.attempts[0].verdicts] == [
        ("brief", "pass"), ("dev", "pass"), ("test", "pass"),
        ("review", "fail")]
    assert [v.step for v in record.attempts[1].verdicts] == [
        "dev", "test", "review", "qa"]


def test_status_classification_success_failed_running_interrupted():
    records = _records(["abcdef123456", "333333333333", "111111111111"])
    assert _by_status(records, "success").run_id == "abcdef123456"
    assert _by_status(records, "failed").run_id == "333333333333"
    running = _by_status(records, "running")
    assert running.run_id == "111111111111"
    assert running.pending == ["qa"]
    interrupted = _by_status(records, "interrupted")
    assert interrupted.run_id == "abcdef123456"
    assert interrupted.pending == ["dev"]


def test_status_classification_recognizes_terminal_failure_outcome():
    assert _status({"outcome": "FAILED"}, [], False) == "failed"
    assert _status({"outcome": "failed"}, ["dev"], True) == "failed"


def test_crashed_runs_carry_last_error_marker():
    records = _records(["111111111111", "333333333333"])
    assert all(record.prose.has_last_error for record in records)


def test_prose_facts_only_on_latest_thread():
    records = _records(["abcdef123456"])
    success = _by_status(records, "success")
    interrupted = _by_status(records, "interrupted")
    assert success.prose.review_findings_count == 2
    assert success.prose.review_verdict == "APPROVED"
    assert success.prose.qa_verdict == "PASS"
    assert interrupted.prose.review_findings_count is None


def test_audit_join_excludes_ambiguous_overlap():
    """Pure join rule: a row inside two thread ranges belongs to neither."""
    common = dict(run_id="x", dir=Path("."), subject="", attempts=[],
                  final={})
    first = RunRecord(thread_id="a", ts_start="2026-11-08T10:00:00+00:00",
                      ts_end="2026-11-08T10:10:00+00:00", status="success",
                      **common)
    second = RunRecord(thread_id="b", ts_start="2026-11-08T10:05:00+00:00",
                       ts_end="2026-11-08T10:15:00+00:00", status="success",
                       **common)
    _join_audit([first, second], [
        AuditRecord(timestamp="2026-11-08T10:07:00+00:00", step="dev",
                    exit_code=0)])
    assert first.audit_rows == [] and second.audit_rows == []
    assert first.audit_ambiguous == 1 and second.audit_ambiguous == 1


def test_audit_join_attributes_unambiguous_rows():
    records = _records(["abcdef123456"], audit=read_audit(FIXTURE_STATE))
    success = _by_status(records, "success")
    assert [row.step for row in success.audit_rows] == [
        "test", "dev", "dev", "test"]


# --- metrics -------------------------------------------------------------

def test_red_then_green_and_zero_test_verdicts():
    metrics = pure_metrics([_by_status(_records(["abcdef123456"]), "success")])
    tdd = metrics["tdd"]
    assert tdd["attempts_total"].value == 2
    assert tdd["attempts_red_then_green"].value == 0
    assert tdd["attempts_zero_test_verdicts"].value == 0
    assert "n=2" in tdd["pct_attempts_red_then_green"].basis


def test_dev_lane_unavailable_without_audit():
    record = _by_status(_records(["abcdef123456"]), "success")
    metric = pure_metrics([record])["tdd"]["dev_lane_red_then_green"]
    assert metric.availability != "available"
    assert "audit" in metric.availability.lower()


def test_dev_lane_counts_real_audit_test_commands():
    records = _records(["abcdef123456"], audit=read_audit(FIXTURE_STATE))
    record = _by_status(records, "success")
    metric = pure_metrics([record])["tdd"]["dev_lane_red_then_green"]
    assert metric.availability == "available"
    assert metric.value == 1


def test_qa_and_review_metrics():
    metrics = pure_metrics([_by_status(_records(["abcdef123456"]), "success")])
    assert metrics["review"]["defect_yield"].value == 2
    assert metrics["qa"]["qa_pass_rate"].value == 100.0
    assert metrics["loop_health"]["thread_count"].value == 1
    assert metrics["loop_health"]["success_rate"].value == 100.0


def test_filters_since_until_and_status():
    records = _records(["abcdef123456", "111111111111"])
    assert len(apply_filters(records)) == 3
    assert [record.run_id for record in
            apply_filters(records, statuses=["running"])] == ["111111111111"]
    ordered = sorted(records, key=lambda record: record.ts_start)
    assert {record.ts_start for record in
            apply_filters(records, since=ordered[1].ts_start)} == {
        ordered[1].ts_start, ordered[2].ts_start}
    assert {record.ts_start for record in
            apply_filters(records, until=ordered[1].ts_start)} == {
        ordered[0].ts_start}
    with pytest.raises(ValueError):
        apply_filters(records, since="not-a-date")


def test_every_metric_carries_value_provenance_basis_availability():
    metrics = pure_metrics(_records())
    for section, entries in metrics.items():
        groups = entries.values() if section == "threads" else [entries]
        for group in groups:
            for name, metric in group.items():
                assert metric.provenance in {
                    "mechanical", "parsed", "claimed"}, name
                assert metric.basis, name
                assert metric.availability, name


# --- render --------------------------------------------------------------

def test_render_ascii_fixed_sections_and_provenance():
    records = _records()
    text = render_markdown(records, pure_metrics(records))
    assert "\u2014" not in text
    assert text.isascii()
    for heading in ("## Loop health", "## TDD", "## Review", "## QA",
                    "## Threads"):
        assert heading in text
    assert "[mechanical]" in text
    assert "unavailable (" in text


def test_deep_dive_renders_attempt_tables():
    record = _by_status(_records(["abcdef123456"]), "success")
    text = render_markdown([record], pure_metrics([record]),
                           deep_dive=True, notice=None)
    assert "Attempt 1" in text and "Attempt 2" in text
    assert "abcdef123456" in text


# --- CLI -----------------------------------------------------------------

def test_cli_markdown_aggregate_and_deep_dive(capsys):
    assert main(["report", "--markdown", "--runs-root", str(FIXTURE_RUNS),
                 "--audit-dir", str(FIXTURE_STATE)]) == 0
    out = capsys.readouterr().out
    assert "# Run history report" in out
    assert "abcdef123456" in out

    assert main(["report", "--markdown", "abcdef123456",
                 "--runs-root", str(FIXTURE_RUNS),
                 "--audit-dir", str(FIXTURE_STATE)]) == 0
    assert "Attempt 2" in capsys.readouterr().out


def test_cli_unknown_run_id_and_bad_datetime_are_clean_nonzero(tmp_path,
                                                               capsys):
    root = tmp_path / "runs"
    root.mkdir()
    assert main(["report", "--markdown", "ffffffffffff",
                 "--runs-root", str(root)]) == 1
    assert "unknown run id" in capsys.readouterr().err
    assert main(["report", "--markdown", "--runs-root", str(root),
                 "--since", "nope"]) == 1
    assert "since" in capsys.readouterr().err.lower()


def test_cli_missing_root_still_succeeds(tmp_path, capsys):
    code = main(["report", "--markdown",
                 "--runs-root", str(tmp_path / "absent")])
    assert code == 0
    assert "unavailable" in capsys.readouterr().out.lower()


def test_loop_report_wrapper_exists():
    path = (Path(__file__).resolve().parents[1]
            / ".opencode" / "commands" / "loop-report.md")
    text = path.read_text(encoding="utf-8")
    assert "fabriek report" in text
    assert "$ARGUMENTS" in text


def test_legacy_prose_verdict_is_parsed_and_normalized():
    record = _by_status(_records(["444444444444"]), "success")
    verdicts = {verdict.step: verdict for verdict in record.attempts[0].verdicts}
    assert verdicts["review"].provenance == "parsed"
    assert verdicts["review"].verdict == "pass"
    assert verdicts["qa"].provenance == "parsed"
    assert verdicts["qa"].verdict == "pass"


def test_crash_rate_from_last_error(tmp_path):
    root = tmp_path / "runs"
    shutil.copytree(FIXTURE_RUNS / "333333333333", root / "333333333333")
    (root / "333333333333" / "last-error.md").write_text(
        "boom\n", encoding="utf-8")
    records = build_run_records([read_dir(root / "333333333333")], [])
    metrics = pure_metrics(records)
    assert metrics["loop_health"]["last_error_threads"].value == 1
    assert metrics["loop_health"]["crash_rate"].value == 100.0


def _interrupt():
    raise KeyboardInterrupt


class TestReportServer:
    @staticmethod
    def _fake_server(captured, bound=45123):
        class FakeHTTP:
            server_address = ("127.0.0.1", bound)

            def shutdown(self):
                captured["shutdown"] = True

        def fake_serve_history(port, runs_root=None, audit_dir=None):
            captured.update(port=port, runs_root=runs_root,
                            audit_dir=audit_dir)
            return FakeHTTP(), object()

        return fake_serve_history

    def test_server_is_the_default_mode(self, monkeypatch, capsys):
        captured = {}
        monkeypatch.setattr("fabriek.viz.serve_history",
                            self._fake_server(captured))
        monkeypatch.setattr(cli, "_wait_for_interrupt", _interrupt)

        code = main(["report", "--runs-root", str(FIXTURE_RUNS),
                     "--audit-dir", str(FIXTURE_STATE), "--port", "0"])

        assert code == 0
        assert captured["port"] == 0
        assert captured["runs_root"] == str(FIXTURE_RUNS)
        assert captured["audit_dir"] == str(FIXTURE_STATE)
        assert captured["shutdown"] is True
        assert "http://127.0.0.1:45123" in capsys.readouterr().out

    def test_default_port_is_8321(self, monkeypatch):
        captured = {}
        monkeypatch.setattr("fabriek.viz.serve_history",
                            self._fake_server(captured))
        monkeypatch.setattr(cli, "_wait_for_interrupt", _interrupt)

        assert main(["report"]) == 0

        assert captured["port"] == 8321

    def test_markdown_and_port_are_mutually_exclusive(self, capsys):
        assert main(["report", "--markdown", "--port", "0"]) == 2
        assert "mutually exclusive" in capsys.readouterr().err

    def test_markdown_only_options_require_markdown(self, capsys):
        assert main(["report", "--since", "2026-01-01"]) == 2
        assert "--markdown" in capsys.readouterr().err


def _fanout_record(thread_id, *, status="success",
                   ts_start="2026-12-03T12:00:00+00:00",
                   ts_end="2026-12-03T12:10:00+00:00",
                   fanout_id="", repo="", repo_id="", branch="", slug=""):
    final = {}
    if fanout_id:
        final["fanout_id"] = fanout_id
    if repo:
        final["fanout_repo"] = repo
    if repo_id:
        final["fanout_repo_id"] = repo_id
    if branch:
        final["fanout_branch"] = branch
    if slug:
        final["fanout_slug"] = slug
    return RunRecord(
        thread_id=thread_id, run_id=thread_id, dir=Path("/runs") / thread_id,
        subject=thread_id, ts_start=ts_start, ts_end=ts_end, status=status,
        attempts=[], final=final)


class TestRunMetadata:
    def test_old_checkpoint_returns_blank_fields(self):
        record = _fanout_record("old")
        assert (record.fanout_id, record.fanout_repo, record.fanout_repo_id,
                record.fanout_branch, record.fanout_slug) == ("",) * 5

    def test_new_checkpoint_round_trips_all_five_fields(self):
        record = _fanout_record(
            "new", fanout_id="20261203T120000Z-1", repo="api",
            repo_id="/repos/api", branch="loop/fanout/a", slug="a")
        assert record.fanout_id == "20261203T120000Z-1"
        assert record.fanout_repo == "api"
        assert record.fanout_repo_id == "/repos/api"
        assert record.fanout_branch == "loop/fanout/a"
        assert record.fanout_slug == "a"


class TestRepoStats:
    def _records(self):
        return [
            _fanout_record("a1", status="success", repo="api",
                           repo_id="/repos/api", slug="a",
                           ts_start="2026-12-01T10:00:00+00:00",
                           ts_end="2026-12-01T10:10:00+00:00"),
            _fanout_record("a2", status="failed", repo="api",
                           repo_id="/repos/api", slug="b",
                           ts_start="2026-12-01T11:00:00+00:00",
                           ts_end="2026-12-01T11:05:00+00:00"),
            _fanout_record("a3", status="interrupted", repo="api",
                           repo_id="/repos/api", slug="c",
                           ts_start="2026-12-02T09:00:00+00:00",
                           ts_end="2026-12-02T09:01:00+00:00"),
            _fanout_record("w1", status="running", repo="web",
                           repo_id="/repos/web", slug="d",
                           ts_start="2026-12-02T12:00:00+00:00",
                           ts_end="2026-12-02T12:02:00+00:00"),
            _fanout_record("u1", status="unreadable",
                           ts_start="2026-12-03T12:00:00+00:00",
                           ts_end="2026-12-03T12:00:00+00:00"),
        ]

    def test_counts_and_rates_over_all_records(self):
        from fabriek.reporting.metrics import repo_stats
        stats = repo_stats(self._records())
        api = next(row for row in stats["repos"]
                   if row["repo_id"] == "/repos/api")
        assert api["runs"] == 3
        assert api["counts"] == {
            "success": 1, "failed": 1, "interrupted": 1,
            "running": 0, "unreadable": 0}
        assert api["rates"]["success"] == round(100 / 3, 1)
        assert api["rates"]["failed"] == round(100 / 3, 1)

    def test_wall_time_and_daily_buckets(self):
        from fabriek.reporting.metrics import repo_stats
        api = next(row for row in repo_stats(self._records())["repos"]
                   if row["repo_id"] == "/repos/api")
        assert api["wall_time_seconds"] == 960.0
        assert api["runs_per_day"] == {"2026-12-01": 2, "2026-12-02": 1}

    def test_unattributed_group_reconciles_totals(self):
        from fabriek.reporting.metrics import repo_stats
        stats = repo_stats(self._records())
        unattributed = next(row for row in stats["repos"]
                            if row["repo_id"] == "")
        assert unattributed["repo"] == "(unattributed)"
        assert unattributed["runs"] == 1
        assert stats["unattributed_runs"] == 1
        assert stats["total_runs"] == 5

    def test_grouping_follows_repo_id_across_alias_rename(self):
        from fabriek.reporting.metrics import repo_stats
        records = [
            _fanout_record("old", repo="api-old", repo_id="/repos/api",
                           ts_start="2026-12-01T10:00:00+00:00"),
            _fanout_record("new", repo="api-new", repo_id="/repos/api",
                           ts_start="2026-12-02T10:00:00+00:00"),
        ]
        stats = repo_stats(records)
        assert len(stats["repos"]) == 1
        assert stats["repos"][0]["runs"] == 2
        assert stats["repos"][0]["repo"] == "api-new"

    def test_equal_aliases_with_different_paths_stay_separate(self):
        from fabriek.reporting.metrics import repo_stats
        records = [
            _fanout_record("one", repo="api", repo_id="/repos/one"),
            _fanout_record("two", repo="api", repo_id="/repos/two"),
        ]
        stats = repo_stats(records)
        labels = {row["repo_id"]: row["repo"] for row in stats["repos"]}
        assert set(labels) == {"/repos/one", "/repos/two"}
        assert labels["/repos/one"] == "api (/repos/one)"
        assert labels["/repos/two"] == "api (/repos/two)"
        assert labels["/repos/one"] != labels["/repos/two"]


import os
import sqlite3

import msgpack

from fabriek.viz.runs_view import detail_payload, list_payload


def _create_wal_run(root: Path):
    run_dir = root / "walrun"
    run_dir.mkdir(parents=True)
    db = run_dir / "loop-checkpoints-v2.sqlite"
    writer = sqlite3.connect(str(db))
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute(
        "CREATE TABLE checkpoints (thread_id TEXT, checkpoint_ns TEXT, "
        "checkpoint_id TEXT, parent_checkpoint_id TEXT, type TEXT, "
        "checkpoint BLOB, metadata BLOB)")
    writer.execute(
        "CREATE TABLE writes (thread_id TEXT, checkpoint_ns TEXT, "
        "checkpoint_id TEXT, task_id TEXT, task_path TEXT, idx INTEGER, "
        "channel TEXT, type TEXT, value BLOB)")

    def insert(thread_id: str, ts: str) -> None:
        channel_values = {
            "subject": thread_id, "attempt": 1, "max_attempts": 1,
            "outcome": "success", "failed": False, "failed_step": None,
            "retry_target": None, "step_verdicts": {}, "artifacts": {},
            "brief_retries": {},
            "verdict_retry_counts": {},
        }
        blob = msgpack.packb({
            "v": 4, "ts": ts, "id": "cp-" + thread_id,
            "channel_values": channel_values, "channel_versions": {},
            "versions_seen": {}, "updated_channels": [],
        })
        writer.execute(
            "INSERT INTO checkpoints VALUES (?, '', ?, NULL, 'msgpack', ?, ?)",
            (thread_id, "cp-" + thread_id, blob,
             msgpack.packb({"source": "loop"})))
        writer.commit()

    insert("old-thread", "2026-11-01T00:00:00+00:00")
    writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    insert("wal-thread", "2026-12-01T00:00:00+00:00")
    return run_dir, writer


def _copy_fixture_db(tmp_path: Path) -> Path:
    source = FIXTURE_RUNS / "111111111111" / "loop-checkpoints-v2.sqlite"
    run_dir = tmp_path / "copied"
    run_dir.mkdir()
    shutil.copy2(source, run_dir / "loop-checkpoints-v2.sqlite")
    for sidecar in ("-wal", "-shm"):
        candidate = run_dir / ("loop-checkpoints-v2.sqlite" + sidecar)
        if candidate.exists():
            candidate.unlink()
    return run_dir


def test_read_dir_live_sees_committed_wal_record(tmp_path):
    run_dir, writer = _create_wal_run(tmp_path / "runs")
    try:
        live = read_dir(run_dir, live=True)
        assert {thread.thread_id for thread in live.threads} == {
            "old-thread", "wal-thread"}
        offline = read_dir(run_dir, live=False)
        assert {thread.thread_id for thread in offline.threads} == {
            "old-thread"}
    finally:
        writer.close()


def test_list_payload_reads_committed_wal_record(tmp_path):
    root = tmp_path / "runs"
    _run_dir, writer = _create_wal_run(root)
    try:
        payload = list_payload(runs_root=str(root))
        ids = [record["thread_id"] for record in payload["records"]]
        assert "wal-thread" in ids
    finally:
        writer.close()


def test_detail_payload_reads_committed_wal_record(tmp_path):
    root = tmp_path / "runs"
    _run_dir, writer = _create_wal_run(root)
    try:
        payload = detail_payload("walrun", runs_root=str(root))
        assert payload is not None
        ids = [thread["thread_id"] for thread in payload["threads"]]
        assert "wal-thread" in ids
    finally:
        writer.close()


def test_read_dir_live_falls_back_to_immutable_on_read_only_directory(
        tmp_path):
    run_dir = _copy_fixture_db(tmp_path)
    before = sorted(path.name for path in run_dir.iterdir())
    run_dir.chmod(0o555)
    try:
        data = read_dir(run_dir, live=True)
        assert data.threads
        assert "using immutable snapshot" in (data.notice or "")
        assert "live WAL read unavailable" in (data.notice or "")
        assert sorted(path.name for path in run_dir.iterdir()) == before
    finally:
        run_dir.chmod(0o755)


def test_read_dir_offline_uses_immutable_and_creates_no_sidecars(tmp_path):
    run_dir = _copy_fixture_db(tmp_path)
    data = read_dir(run_dir, live=False)
    assert data.threads
    assert not (run_dir / "loop-checkpoints-v2.sqlite-wal").exists()
    assert not (run_dir / "loop-checkpoints-v2.sqlite-shm").exists()
