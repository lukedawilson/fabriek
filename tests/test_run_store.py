"""Run store tests: real SQLite in temp dirs (unit 6, step 4)."""

from __future__ import annotations

import pytest

from fabriek.cluster.run_store import (HEARTBEAT_INTERVAL, LEASE_EXPIRY,
                                       RunState, RunStore, StepState,
                                       StoreError)


@pytest.fixture()
def store(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    yield store
    store.close()


def _submit(store, **overrides):
    fields = dict(tenant_id="tenant-a", owner_id="owner-a",
                  repo_url="https://example.test/repo.git", git_ref="main")
    fields.update(overrides)
    return store.submit_run(**fields)


def test_tenant_id_is_mandatory(store):
    with pytest.raises(StoreError, match="tenant"):
        _submit(store, tenant_id="")
    with pytest.raises(StoreError, match="owner"):
        _submit(store, owner_id="")


def test_submit_records_state_and_event(store):
    run = _submit(store)
    assert run.state is RunState.SUBMITTED
    assert run.lease_heartbeat is None
    assert [event["state"] for event in store.events_for_run(run.run_id)] == [
        "SUBMITTED"]


def test_claim_writes_lease_and_is_exclusive(store):
    run = _submit(store)
    claimed = store.claim_run("worker-1")
    assert claimed.run_id == run.run_id
    assert claimed.worker_id == "worker-1"
    assert store.claim_run("worker-2") is None


def test_lease_expires_after_30_seconds(store):
    run = _submit(store)
    now = 1_000.0
    claimed = store.claim_run("worker-1", now=now)
    assert claimed.lease_expired(now=now + LEASE_EXPIRY - 1) is False
    readopted = store.claim_run("worker-2", now=now + LEASE_EXPIRY + 1)
    assert readopted.worker_id == "worker-2"
    assert readopted.lease_expired(now=now + LEASE_EXPIRY + 2) is False


def test_heartbeat_refreshes_only_the_holder(store):
    store.submit_run(tenant_id="t", owner_id="o", repo_url="u", git_ref="m")
    run = store.claim_run("worker-1", now=100.0)
    assert store.heartbeat(run.run_id, "worker-2", now=120.0) is False
    assert store.heartbeat(run.run_id, "worker-1", now=120.0) is True
    assert store.get_run(run.run_id).lease_heartbeat == 120.0


def test_transitions_are_append_only(store):
    run = _submit(store)
    for state in (RunState.CLONING, RunState.PROVISIONING, RunState.READY,
                  RunState.RUNNING):
        store.transition(run.run_id, state)
    assert [event["state"] for event in store.events_for_run(run.run_id)] == [
        "SUBMITTED", "CLONING", "PROVISIONING", "READY", "RUNNING"]
    store.transition(run.run_id, RunState.COMPLETED)
    assert store.get_run(run.run_id).completed_at is not None


def test_step_results_are_append_only_per_attempt(store):
    run = _submit(store)
    store.record_step(run_id=run.run_id, step_name="test", attempt=0,
                      state=StepState.FAILED, exit_code=1)
    store.record_step(run_id=run.run_id, step_name="test", attempt=1,
                      state=StepState.PASSED, exit_code=0)
    steps = store.steps_for_run(run.run_id)
    assert [(step.attempt, step.state) for step in steps] == [
        (0, StepState.FAILED), (1, StepState.PASSED)]
    assert store.last_completed_step(run.run_id) == "test"


def test_cancel_and_retention_delete(store):
    run = _submit(store)
    assert store.cancel_run(run.run_id).state is RunState.CANCELLED
    store.record_step(run_id=run.run_id, step_name="dev",
                      state=StepState.PASSED)
    assert store.delete_run(run.run_id) is True
    assert store.get_run(run.run_id) is None
    assert store.steps_for_run(run.run_id) == []
    assert store.events_for_run(run.run_id) == []


def test_owner_scoping_and_pending_depth(store):
    first = _submit(store, owner_id="o1")
    _submit(store, owner_id="o2")
    assert [run.run_id for run in store.list_runs(owner_id="o1")] == [
        first.run_id]
    assert store.pending_depth() == 2
    store.claim_run("worker-1")
    assert store.pending_depth() == 2
    store.transition(first.run_id, RunState.COMPLETED)
    assert store.pending_depth() == 1


def test_branch_is_recorded(store):
    run = _submit(store)
    assert store.set_branch(run.run_id, "loop/fanout/x").branch == (
        "loop/fanout/x")


def test_lease_constants_match_the_nfr():
    assert HEARTBEAT_INTERVAL == 10.0
    assert LEASE_EXPIRY == 30.0


def test_intra_attempt_transitions_are_appended_not_overwritten(store):
    run = _submit(store)
    for state in (StepState.POD_PENDING, StepState.POD_RUNNING,
                  StepState.PASSED):
        store.record_step(run_id=run.run_id, step_name="dev", state=state)
    history = store.step_history(run.run_id, "dev")
    assert [record.state for record in history] == [
        StepState.POD_PENDING, StepState.POD_RUNNING, StepState.PASSED]
    assert store.step(run.run_id, "dev").state is StepState.PASSED
    assert [record.state for record in store.steps_for_run(run.run_id)] == [
        StepState.PASSED]


def test_read_only_handle_never_writes(tmp_path):
    import sqlite3

    path = tmp_path / "runs.sqlite"
    writer = RunStore(path)
    run = _submit(writer)
    writer.close()

    reader = RunStore(path, read_only=True)
    try:
        assert reader.get_run(run.run_id).run_id == run.run_id
        with pytest.raises(sqlite3.OperationalError):
            reader.transition(run.run_id, RunState.COMPLETED)
    finally:
        reader.close()


def test_read_only_handle_does_not_create_a_missing_store(tmp_path):
    import sqlite3

    with pytest.raises(sqlite3.OperationalError):
        RunStore(tmp_path / "absent.sqlite", read_only=True)
