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
from fabriek.core.orchestration import compute_outcome
from fabriek.core.run import (
    Run,
    StepOutcome,
    loop_state_from_run_snapshot,
    run_snapshot_from_loop_state,
)

TERMINAL_ENTRY_STATES = [
    FanoutEntryState.PASSED,
    FanoutEntryState.FAILED,
    FanoutEntryState.SKIPPED,
]

outcomes = st.sampled_from([None, "SUCCEEDED", "FAILED", "CANCELLED"])
verdicts = st.one_of(st.none(), st.sampled_from(["pass", "fail",
                                                 "unverifiable", "clear"]))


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
    extra_key=st.text(min_size=1, max_size=6),
    extra_value=st.integers(),
)
def test_run_projection_round_trip(subject, attempt, max_attempts, failed,
                                   outcome, notes, artifacts, extra_key,
                                   extra_value):
    result = compute_outcome(BackendResult(exit_code=0))
    assert result is StepOutcome.PASSED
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
    exit_code=st.one_of(st.none(), st.integers(min_value=-5, max_value=5)),
    timed_out=st.booleans(),
    verdict=verdicts,
    has_verdict=st.booleans(),
    retry=st.one_of(st.none(), st.text(min_size=1, max_size=5)),
    cancelled=st.booleans(),
)
def test_step_outcome_passes_only_under_approved_conditions(
        exit_code, timed_out, verdict, has_verdict, retry, cancelled):
    result = BackendResult(exit_code=exit_code, timed_out=timed_out)
    outcome = compute_outcome(result, cancelled=cancelled, verdict=verdict,
                              has_verdict=has_verdict, retry_target=retry)
    if outcome is StepOutcome.PASSED:
        assert not cancelled
        assert exit_code == 0 and not timed_out
        assert retry is None
        if has_verdict:
            assert verdict in ("pass", "unverifiable")
    if not cancelled and (exit_code not in (0, None) or timed_out):
        assert outcome is StepOutcome.FAILED
    if cancelled:
        assert outcome is StepOutcome.CANCELLED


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
    outcome = compute_outcome(result, has_verdict=verdict is not None,
                              verdict=verdict)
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
