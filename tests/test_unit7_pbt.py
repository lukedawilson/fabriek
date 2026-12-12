"""Unit-7 property-based tests: round trips and invariants (Hypothesis)."""

from __future__ import annotations

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import given, settings, strategies as st

from fabriek.core.backend import BackendCapabilities, BackendResult
from fabriek.core.backend import BackendRegistry
from fabriek.core.fanout import (
    Fanout,
    FanoutEntry,
    FanoutEntryState,
    FanoutOutcome,
    FanoutState,
)
from fabriek.core.orchestration import outcome_from_update
from fabriek.core.run import (
    LOOP_STATE_KEYS,
    Run,
    StepOutcome,
    loop_state_from_run_snapshot,
    run_snapshot_from_loop_state,
)
from fabriek.core.run.projection import FANOUT_KEYS

RESERVED_STATE_KEYS = frozenset(LOOP_STATE_KEYS) | frozenset(FANOUT_KEYS)


def _extra_key():
    return st.text(min_size=1, max_size=6).filter(
        lambda key: key not in RESERVED_STATE_KEYS)

TERMINAL_ENTRY_STATES = [
    FanoutEntryState.PASSED,
    FanoutEntryState.FAILED,
    FanoutEntryState.SKIPPED,
]

outcomes = st.sampled_from([None, "SUCCEEDED", "FAILED", "CANCELLED"])
verdicts = st.one_of(st.none(), st.sampled_from(["pass", "fail",
                                                 "unverifiable", "env"]))


@settings(max_examples=50, deadline=None)
@given(
    subject=st.text(max_size=20),
    attempt=st.integers(min_value=1, max_value=20),
    max_attempts=st.integers(min_value=1, max_value=20),
    failed=st.booleans(),
    outcome=outcomes,
    notes=st.lists(st.text(max_size=10), max_size=4),
    artifacts=st.dictionaries(st.text(min_size=1, max_size=4),
                              st.text(max_size=10), max_size=4),
    extra_key=_extra_key(),
    extra_value=st.integers(),
)
def test_run_projection_round_trip(subject, attempt, max_attempts, failed,
                                   outcome, notes, artifacts, extra_key,
                                   extra_value):
    state = {
        "thread_id": "r1",
        "subject": subject,
        "attempt": attempt,
        "max_attempts": max_attempts,
        "failed": failed,
        "failed_step": None,
        "resume_target": None,
        "resume_prefix": [],
        "outcome": outcome,
        "step_verdicts": {},
        "failure_class": None,
        "mechanical_notes": [],
        "verified_state": {},
        "retry_target": None,
        "brief_hashes": {},
        "brief_retries": {},
        "artifacts": artifacts,
        "state_dir": "/s",
        "commit_allowed": False,
        "tooling_paths": [],
        "notes": notes,
        extra_key: extra_value,
    }
    snapshot = run_snapshot_from_loop_state(state)
    rebuilt = loop_state_from_run_snapshot(snapshot)
    again = run_snapshot_from_loop_state(rebuilt)
    assert again == snapshot
    assert rebuilt[extra_key] == extra_value


@settings(max_examples=100, deadline=None)
@given(
    verdict=verdicts,
    failed=st.booleans(),
    retry=st.one_of(st.none(), st.text(min_size=1, max_size=5)),
    verified_failed=st.booleans(),
)
def test_step_outcome_passes_only_under_approved_conditions(
        verdict, failed, retry, verified_failed):
    update = {
        "failed": failed,
        "step_verdicts": {} if verdict is None else {"step": verdict},
        "retry_target": retry,
        "verified_state": (
            {"step": "failed: check rejected"} if verified_failed else {}),
    }
    outcome, _failure_class, _artifact = outcome_from_update("step", update)
    if failed:
        assert outcome is StepOutcome.FAILED
    elif verdict == "fail":
        assert outcome is StepOutcome.FAILED
    elif verdict in ("unverifiable", "env"):
        assert outcome is StepOutcome.UNVERIFIABLE
    elif verified_failed:
        assert outcome is StepOutcome.FAILED
    elif verdict is None and retry is not None:
        assert outcome is StepOutcome.UNVERIFIABLE
    else:
        assert outcome is StepOutcome.PASSED


@settings(max_examples=50, deadline=None)
@given(step=st.text(min_size=1, max_size=10),
       count=st.integers(min_value=1, max_value=5))
def test_attempt_identity_is_unique_and_monotonic(step, count):
    run = Run.start("s", "p", count, run_id="r1")
    attempts = [run.begin_step(step) for _ in range(count)]
    numbers = [a.attempt_no for a in attempts]
    assert numbers == list(range(1, count + 1))
    invocations = [a.invocation_no for a in attempts]
    assert invocations == list(range(1, count + 1))


@settings(max_examples=50, deadline=None)
@given(
    states=st.lists(st.sampled_from(TERMINAL_ENTRY_STATES),
                    min_size=1, max_size=4),
    repo_success=st.booleans(),
    interrupted=st.booleans(),
)
def test_fanout_exit_zero_iff_all_passed_and_repos_succeeded(
        states, repo_success, interrupted):
    entries = [FanoutEntry(repo="r", slug=f"e{i}") for i in range(len(states))]
    fanout = Fanout.plan(entries, "host", fanout_id="f1")
    for entry, state in zip(fanout.entries, states):
        entry.state = state
    fanout.repo_finished("r", "success" if repo_success else "failed")
    if interrupted:
        fanout.cancel("ctrl+c")
    fanout.finish()
    expected = (not interrupted and repo_success
                and all(s is FanoutEntryState.PASSED for s in states))
    assert fanout.exit_code() == (0 if expected else 1)


@settings(max_examples=50, deadline=None)
@given(
    names=st.lists(st.sampled_from(["a", "b", "c", "d"]), unique=True,
                   min_size=1, max_size=4)
)
def test_registry_names_are_unique_and_sorted(names):
    registry = BackendRegistry()

    class _P:
        capabilities = BackendCapabilities()

        def __init__(self, name):
            self.name = name

        def open(self, request):
            return object()

    for name in names:
        registry.register(_P(name))
    assert registry.names() == tuple(sorted(names))
    with pytest.raises(ValueError):
        registry.register(_P(names[0]))


@settings(max_examples=50, deadline=None)
@given(states=st.lists(st.sampled_from(TERMINAL_ENTRY_STATES),
                       min_size=1, max_size=4))
def test_fanout_snapshot_is_internally_consistent_and_immutable(states):
    entries = [FanoutEntry(repo="r", slug=f"e{i}") for i in range(len(states))]
    fanout = Fanout.plan(entries, "host", fanout_id="f1")
    for entry, state in zip(fanout.entries, states):
        entry.state = state
    snapshot = fanout.snapshot()
    assert snapshot.counts["runs"] == len(states)
    assert snapshot.counts["passed"] == states.count(FanoutEntryState.PASSED)
    assert len(snapshot.rows) == len(states)
    with pytest.raises(Exception):
        snapshot.state = FanoutState.STARTING  # type: ignore[misc]


@settings(max_examples=50, deadline=None)
@given(
    exit_code=st.one_of(st.none(), st.integers(min_value=-5, max_value=5)),
    stdout=st.text(max_size=20),
    stderr=st.text(max_size=20),
    timeout=st.one_of(st.none(), st.floats(min_value=0, max_value=120,
                                           allow_nan=False)),
    network=st.booleans(),
)
def test_execution_request_round_trips_prepared_facts(exit_code, stdout,
                                                      stderr, timeout,
                                                      network):
    from fabriek.core.backend import ExecutionRequest
    request = ExecutionRequest(
        command="pytest", cwd="/w", env={"A": "1"}, timeout=timeout,
        network=network, step="test")
    assert request.command == "pytest" and request.cwd == "/w"
    assert request.env == {"A": "1"} and request.timeout == timeout
    assert request.network is network
    result = BackendResult(exit_code=exit_code, stdout=stdout,
                           stderr=stderr, timed_out=(timeout == 0))
    assert result.exit_code == exit_code
    assert result.succeeded() == (exit_code == 0 and not result.timed_out)


@settings(max_examples=50, deadline=None)
@given(
    exit_code=st.one_of(st.none(), st.integers(min_value=-5, max_value=5)),
    timed_out=st.booleans(),
    backend=st.sampled_from(["host", "container", ""]),
)
def test_backend_result_succeeded_iff_zero_and_not_timed_out(
        exit_code, timed_out, backend):
    result = BackendResult(exit_code=exit_code, timed_out=timed_out,
                           backend_name=backend)
    assert result.succeeded() == (exit_code == 0 and not timed_out)


@settings(max_examples=50, deadline=None)
@given(
    step=st.text(min_size=1, max_size=8),
    attempt=st.integers(min_value=1, max_value=5),
    verdict=verdicts,
)
def test_step_attempt_to_step_result_is_stable(step, attempt, verdict):
    from fabriek.core.run import StepAttempt
    attempt_obj = StepAttempt(step_name=step, attempt_no=attempt)
    result = BackendResult(exit_code=0, backend_name="host")
    update = {} if verdict is None else {"step_verdicts": {step: verdict}}
    outcome, _failure_class, _artifact = outcome_from_update(step, update)
    attempt_obj.complete(result, outcome)
    projected = attempt_obj.to_step_result()
    assert projected.step_name == step and projected.attempt_no == attempt
    assert projected.to_dict() == projected.to_dict()
    assert projected.outcome is outcome


@settings(max_examples=25, deadline=None)
@given(
    states=st.lists(st.sampled_from(TERMINAL_ENTRY_STATES),
                    min_size=1, max_size=4),
)
def test_view_payload_is_stable_for_the_same_fanout_snapshot(states):
    from fabriek.core.view import ViewReadModel

    class _Source:
        def __init__(self, snapshot):
            self.snapshot_value = snapshot

        def snapshot(self):
            return self.snapshot_value

    entries = [FanoutEntry(repo="r", slug=f"e{i}") for i in range(len(states))]
    fanout = Fanout.plan(entries, "host", fanout_id="f1")
    for entry, state in zip(fanout.entries, states):
        entry.state = state
    fanout.finish()
    model = ViewReadModel(fanout_source=_Source(fanout.snapshot()))
    first = model.fanout_data()
    second = model.fanout_data()
    assert first == second
    assert first.fanout_id == "f1"


@settings(max_examples=25, deadline=None)
@given(step=st.text(min_size=1, max_size=10),
       attempt_no=st.integers(min_value=1, max_value=8),
       exit_code=st.one_of(st.none(), st.integers(min_value=-2, max_value=3)),
       is_replay=st.booleans())
def test_step_attempt_round_trip_preserves_identity(step, attempt_no,
                                                    exit_code, is_replay):
    from fabriek.core.run import Run, StepOutcome

    run = Run.start("s", "p", 3, run_id="r1")
    while run._step_counters.get(step, 0) < attempt_no - 1:
        run.begin_step(step)
    attempt = run.begin_step(step, is_replay=is_replay)
    result = BackendResult(exit_code=exit_code, backend_name="peer")
    attempt.complete(result, StepOutcome.PASSED)
    run.record_step_result(attempt)
    restored = Run.from_checkpoint_state(run.to_checkpoint_state())
    record = restored.step_attempts[-1]
    assert record.step_name == step
    assert record.attempt_no == attempt_no
    assert record.invocation_no == attempt.invocation_no
    assert record.is_replay is is_replay
    assert record.backend_result.exit_code == exit_code


@settings(max_examples=25, deadline=None)
@given(step=st.text(min_size=1, max_size=10), outcome=st.sampled_from(
    ["PASSED", "FAILED", "CANCELLED", "UNVERIFIABLE"]))
def test_every_completed_attempt_has_a_terminal_outcome(step, outcome):
    from fabriek.core.run import Run, StepOutcome

    run = Run.start("s", "p", 2, run_id="r1")
    attempt = run.begin_step(step)
    attempt.complete(BackendResult(exit_code=0), StepOutcome(outcome))
    run.record_step_result(attempt)
    assert attempt.is_terminal()
    assert attempt.to_record().outcome == outcome
