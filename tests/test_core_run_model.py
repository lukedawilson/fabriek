"""Unit-7: Run aggregate identity, attempt rules, and checkpoint projection."""

from __future__ import annotations

import pytest

from fabriek.core.backend import BackendResult
from fabriek.core.run import (
    Run,
    RunIdentity,
    RunStatus,
    StepAttempt,
    StepOutcome,
    loop_state_from_run_snapshot,
    run_snapshot_from_loop_state,
)


def test_identity_rejects_empty_or_blank():
    assert str(RunIdentity("run-1")) == "run-1"
    with pytest.raises(ValueError):
        RunIdentity("")
    with pytest.raises(ValueError):
        RunIdentity("   ")


def test_start_creates_pending_run_with_first_attempt():
    run = Run.start("subject", "pipe", max_attempts=3, run_id="r1")
    assert run.status is RunStatus.PENDING
    assert run.attempt == 1 and run.max_attempts == 3
    assert str(run.run_id) == "r1"


def test_begin_step_is_unique_and_enters_running():
    run = Run.start("s", "p", 2, run_id="r1")
    first = run.begin_step("dev")
    second = run.begin_step("dev")
    assert (first.attempt_no, second.attempt_no) == (1, 2)
    assert (first.invocation_no, second.invocation_no) == (1, 2)
    assert run.status is RunStatus.RUNNING


def test_duplicate_step_attempt_is_rejected_loudly():
    run = Run.start("s", "p", 2, run_id="r1")
    run.begin_step("dev")
    run.step_attempts.append(StepAttempt(step_name="dev", attempt_no=2))
    with pytest.raises(ValueError, match="duplicate step attempt"):
        run.begin_step("dev")


def test_terminal_run_accepts_no_new_attempt():
    run = Run.start("s", "p", 2, run_id="r1")
    run.fail("dev", "COMPLETION")
    with pytest.raises(ValueError, match="terminal"):
        run.begin_step("dev")


def test_fail_records_step_and_class():
    run = Run.start("s", "p", 2, run_id="r1")
    run.fail("qa", "INFRA")
    assert run.status is RunStatus.FAILED
    assert run.failed is True
    assert run.failed_step == "qa" and run.failure_class == "INFRA"


def test_succeed_rejects_already_terminal_run():
    run = Run.start("s", "p", 2, run_id="r1")
    run.succeed()
    assert run.status is RunStatus.SUCCEEDED
    with pytest.raises(ValueError, match="already terminal"):
        run.succeed()


def test_cancel_is_idempotent_and_leaves_terminal_runs_unchanged():
    run = Run.start("s", "p", 2, run_id="r1")
    attempt = run.begin_step("dev")
    run.cancel("ctrl+c")
    assert run.status is RunStatus.CANCELLED
    assert attempt.outcome is StepOutcome.CANCELLED
    run.cancel("again")
    assert run.status is RunStatus.CANCELLED


def test_complete_and_record_step_result_updates_aggregate():
    run = Run.start("s", "p", 2, run_id="r1")
    attempt = run.begin_step("test")
    attempt.complete(BackendResult(exit_code=0, backend_name="host"),
                     StepOutcome.PASSED, artifact="passed.md")
    run.record_step_result(attempt)
    assert run.artifacts["test"] == "passed.md"
    assert attempt.is_terminal() is True
    with pytest.raises(ValueError):
        attempt.complete(BackendResult(exit_code=1), StepOutcome.FAILED)


def test_record_step_result_rejects_foreign_attempt():
    run = Run.start("s", "p", 2, run_id="r1")
    foreign = StepAttempt(step_name="dev", attempt_no=1,
                          outcome=StepOutcome.PASSED)
    with pytest.raises(ValueError, match="does not belong"):
        run.record_step_result(foreign)


def test_projection_round_trip_preserves_known_and_unknown_keys():
    state = {
        "thread_id": "r1",
        "subject": "subj",
        "attempt": 2,
        "max_attempts": 4,
        "failed": False,
        "failed_step": None,
        "resume_target": "test",
        "resume_prefix": ["restore"],
        "outcome": None,
        "step_verdicts": {"review": "pass"},
        "failure_class": None,
        "mechanical_notes": ["ok"],
        "verified_state": {"x": "y"},
        "retry_target": None,
        "brief_hashes": {"brief": "abc"},
        "brief_retries": {"brief": 1},
        "artifacts": {"dev": "summary"},
        "state_dir": "/state",
        "commit_allowed": True,
        "tooling_paths": ["docs/"],
        "notes": ["n1"],
        "docs": {"plan": "body"},
        "doc_sources": {"plan": "/p"},
        "fanout_id": "f1",
        "fanout_repo": "repo",
    }
    snapshot = run_snapshot_from_loop_state(state)
    assert snapshot.subject == "subj" and snapshot.attempt == 2
    assert snapshot.fanout["id"] == "f1"
    rebuilt = loop_state_from_run_snapshot(snapshot)
    assert rebuilt["docs"] == {"plan": "body"}
    assert rebuilt["doc_sources"] == {"plan": "/p"}
    assert rebuilt["fanout_id"] == "f1"
    again = run_snapshot_from_loop_state(rebuilt)
    assert again == snapshot


def test_run_to_and_from_checkpoint_state_round_trips_fields():
    run = Run.start("subj", "pipe", 5, run_id="r1")
    run.state_dir = "/state"
    run.commit_allowed = True
    run.record_verdict("review", "pass")
    run.notes.append("a note")
    run.request_retry("dev")
    state = run.to_checkpoint_state()
    restored = Run.from_checkpoint_state(state)
    assert restored.subject == "subj" and restored.max_attempts == 5
    assert restored.verdicts == {"review": "pass"}
    assert restored.notes == ["a note"]
    assert restored.retry_target == "dev"


def test_resume_from_missing_checkpoint_is_loud():
    with pytest.raises(ValueError, match="cannot resume"):
        Run.resume_from(None)


def test_resume_from_restores_and_sets_entry_point():
    state = Run.start("s", "p", 3, run_id="r1").to_checkpoint_state()
    resumed = Run.resume_from(state, entry_point="test")
    assert resumed.resume_target == "test"
    assert resumed.status is RunStatus.RUNNING
