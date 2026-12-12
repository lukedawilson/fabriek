"""Unit-7: fanout aggregate, entry lifecycle, and final outcome."""

from __future__ import annotations

import pytest

from fabriek.core.fanout import (
    Fanout,
    FanoutEntry,
    FanoutEntryState,
    FanoutOutcome,
    FanoutProgress,
    FanoutState,
)


def _entry(repo: str, slug: str) -> FanoutEntry:
    return FanoutEntry(repo=repo, slug=slug, label=slug)


def test_plan_requires_one_backend_and_unique_entries():
    with pytest.raises(ValueError, match="exactly one backend"):
        Fanout.plan([_entry("r", "a")], "", fanout_id="f")
    with pytest.raises(ValueError, match="duplicate fanout entry"):
        Fanout.plan([_entry("r", "a"), _entry("r", "a")], "container",
                    fanout_id="f")


def test_entry_lifecycle():
    entry = _entry("r", "a")
    entry.start("http://live")
    assert entry.state is FanoutEntryState.RUNNING
    entry.finish(FanoutEntryState.PASSED, branch="loop/a")
    assert entry.state is FanoutEntryState.PASSED
    assert entry.branch == "loop/a" and entry.finished_at
    assert entry.to_view_row()["state"] == "PASSED"


def test_pending_entry_is_active_and_aborts():
    entry = FanoutEntry(
        repo="r", slug="a", state=FanoutEntryState.PENDING)
    assert entry.state.active
    entry.abort("repository finished")
    assert entry.state is FanoutEntryState.ABORTED


def test_finish_rejects_non_terminal_state():
    entry = _entry("r", "a")
    with pytest.raises(ValueError):
        entry.finish(FanoutEntryState.RUNNING)


def test_child_failure_does_not_abort_siblings():
    good = _entry("r", "good")
    bad = _entry("r", "bad")
    fanout = Fanout.plan([good, bad], "container", fanout_id="f")
    fanout.entry_started(good)
    fanout.entry_started(bad)
    fanout.entry_final(FanoutEntry(repo="r", slug="bad",
                                   state=FanoutEntryState.FAILED))
    assert fanout.entries[0].state is FanoutEntryState.RUNNING
    fanout.repo_finished("r", "failed")
    assert fanout.entries[0].state is FanoutEntryState.ABORTED


def test_exit_zero_only_when_all_pass_and_repos_succeed():
    a = _entry("r", "a")
    b = _entry("r", "b")
    fanout = Fanout.plan([a, b], "container", fanout_id="f")
    for e in fanout.entries:
        e.state = FanoutEntryState.PASSED
    fanout.repo_finished("r", "success")
    assert fanout.finish().outcome is FanoutOutcome.SUCCEEDED
    assert fanout.exit_code() == 0


def test_repo_with_no_entries_is_not_success():
    a = _entry("r", "a")
    fanout = Fanout.plan([a], "container", fanout_id="f")
    a.state = FanoutEntryState.PASSED
    fanout.repo_finished("r", "success")
    fanout.repo_started("empty")
    assert fanout.finish().outcome is FanoutOutcome.FAILED
    assert fanout.exit_code() == 1


def test_planned_repo_with_no_entries_fails_even_when_the_other_passes():
    """A two-repo plan where one repo produced no entry at all is a failure:
    the other repo reporting success and passing must not mask it."""
    a = _entry("repo-a", "a")
    fanout = Fanout.plan([a], "container", fanout_id="f")
    a.state = FanoutEntryState.PASSED
    fanout.repo_finished("repo-a", "success")
    fanout.repo_started("repo-b")
    fanout.repo_finished("repo-b", "success")
    assert fanout.finish().outcome is FanoutOutcome.FAILED
    assert fanout.exit_code() == 1


def test_failed_entry_yields_failure_exit_one():
    a = _entry("r", "a")
    fanout = Fanout.plan([a], "container", fanout_id="f")
    a.state = FanoutEntryState.FAILED
    fanout.repo_finished("r", "failed")
    assert fanout.exit_code() == 1


def test_interruption_cancels_and_aborts_active_entries():
    a = _entry("r", "a")
    b = _entry("r", "b")
    fanout = Fanout.plan([a, b], "container", fanout_id="f")
    fanout.entry_started(a)
    fanout.cancel("ctrl+c")
    assert fanout.state is FanoutState.CANCELLED
    assert fanout.interrupted is True
    assert all(e.state is FanoutEntryState.ABORTED for e in fanout.entries)
    assert fanout.finish().outcome is FanoutOutcome.CANCELLED
    assert fanout.exit_code() == 1


def test_snapshot_counts_and_immutability():
    a = _entry("r", "a")
    b = _entry("r2", "b")
    fanout = Fanout.plan([a, b], "container", fanout_id="f")
    fanout.entries[0].state = FanoutEntryState.PASSED
    fanout.entries[1].state = FanoutEntryState.FAILED
    snap = fanout.snapshot()
    assert snap.counts["passed"] == 1 and snap.counts["failed"] == 1
    assert snap.backend_name == "container"
    with pytest.raises(Exception):
        snap.state = FanoutState.STARTING  # type: ignore[misc]


def test_progress_store_records_rows():
    progress = FanoutProgress("f1")
    progress.add_entry("repo", "a", branch="loop/a")
    progress.entry_started("repo", "a", "http://live")
    progress.entry_final("repo", "a", FanoutEntryState.PASSED)
    progress.repo_finished("repo", "success")
    snap = progress.finish()
    assert snap.rows[0]["repo"] == "repo"
    assert snap.rows[0]["live"] == "http://live"
    assert snap.outcome is FanoutOutcome.SUCCEEDED
    assert snap.exit_code == 0


class TestEntryStep:
    def test_new_entry_has_no_step(self):
        entry = _entry("r", "a")
        assert entry.step == ""
        assert entry.to_view_row()["step"] == ""

    def test_mark_step_records_while_running(self):
        entry = _entry("r", "a")
        entry.start()
        assert entry.mark_step("check") is True
        assert entry.step == "check"
        assert entry.to_view_row()["step"] == "check"

    def test_mark_step_ignored_before_running(self):
        entry = _entry("r", "a")
        assert entry.mark_step("check") is False
        assert entry.step == ""

    @pytest.mark.parametrize("state", [FanoutEntryState.PASSED,
                                       FanoutEntryState.FAILED,
                                       FanoutEntryState.SKIPPED])
    def test_mark_step_ignored_after_terminal(self, state):
        entry = _entry("r", "a")
        entry.start()
        entry.mark_step("check")
        entry.finish(state)
        assert entry.mark_step("review") is False
        assert entry.step == ""

    def test_finish_clears_a_recorded_step(self):
        entry = _entry("r", "a")
        entry.start()
        entry.mark_step("check")
        entry.finish(FanoutEntryState.PASSED)
        assert entry.step == ""
        assert entry.to_view_row()["step"] == ""

    def test_abort_clears_a_recorded_step(self):
        entry = _entry("r", "a")
        entry.start()
        entry.mark_step("check")
        entry.abort("interrupted")
        assert entry.state is FanoutEntryState.ABORTED
        assert entry.step == ""

    def test_aggregate_entry_final_clears_a_recorded_step(self):
        a = _entry("r", "a")
        fanout = Fanout.plan([a], "container", fanout_id="f")
        fanout.entry_started(a)
        fanout.entries[0].mark_step("check")
        assert fanout.snapshot().rows[0]["step"] == "check"
        fanout.entry_final(FanoutEntry(repo="r", slug="a",
                                       state=FanoutEntryState.PASSED))
        assert fanout.entries[0].step == ""
        assert fanout.snapshot().rows[0]["step"] == ""
