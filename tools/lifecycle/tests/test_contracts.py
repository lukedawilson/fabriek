"""Runtime contracts, pure decision helpers, and registry invariants."""

from dataclasses import asdict, dataclass

import icontract
import pytest
from transitions import Machine

from lifecycle_core.contracts import LifecycleContractError
from lifecycle_core.engine import (
    EffectResult,
    InvariantViolation,
    LifecycleEngine,
)
from lifecycle_core.example import REGISTRY, initial_state
from lifecycle_core.helpers import (
    all_globally_routable,
    archive_is_complete,
    at_most_one,
    is_quiescent,
)
from lifecycle_core.machine import build_machine
from lifecycle_core.spec import (
    EffectSpec,
    FaultSpec,
    LifecycleRegistry,
    StateField,
    action,
    invariant,
)


def _engine():
    from lifecycle_core.example import make_engine

    return make_engine()


def test_icontract_is_the_runtime_gate_for_source_state_and_guards():
    engine = _engine()
    with pytest.raises(LifecycleContractError) as excinfo:
        engine.execute("Export")
    assert isinstance(excinfo.value.__cause__, icontract.ViolationError)
    assert "source state" in str(excinfo.value)

    state = engine.state
    state.lifecycle_state = "Prepared"
    with pytest.raises(LifecycleContractError) as excinfo:
        engine.execute("CreateJob")
    assert isinstance(excinfo.value.__cause__, icontract.ViolationError)
    assert "guard" in str(excinfo.value)


def test_transitions_machine_is_built_from_the_registry():
    machine = build_machine(REGISTRY)
    assert isinstance(machine, Machine)
    assert set(machine.states) == REGISTRY.states
    assert "PrepareClaim" in machine.get_triggers("Empty")
    assert "CreateJob" in machine.get_triggers("Prepared")
    assert "Export" in machine.get_triggers("Executing")
    assert "ConfirmCleanup" in machine.get_triggers("Cleaning")
    assert machine.get_triggers("Closed") == []


def test_transitions_machine_has_a_fault_edge_for_failure_states():
    machine = build_machine(REGISTRY)
    assert "Export__fault" in machine.get_triggers("Executing")
    assert "PrepareClaim__fault" in machine.get_triggers("Empty")


def test_deal_cases_cover_at_most_one():
    import deal

    @deal.cases(at_most_one, check_types=False, count=20)
    def run_case(case):
        case()

    run_case()


def test_pure_egress_helper_rejects_non_global_answers():
    assert all_globally_routable(("93.184.216.34",))
    assert not all_globally_routable(("10.0.0.5",))
    assert not all_globally_routable(("127.0.0.1",))
    assert not all_globally_routable(("169.254.169.254",))
    assert not all_globally_routable(("93.184.216.34", "10.0.0.5"))
    assert not all_globally_routable(())


def test_pure_quiescence_and_archive_helpers():
    assert is_quiescent(0, "gone", "succeeded")
    assert not is_quiescent(1, "gone", "succeeded")
    assert not is_quiescent(0, "running", "succeeded")
    assert archive_is_complete(0, 2, 3, "failed")
    assert archive_is_complete(1, 3, 3, "ok")
    assert not archive_is_complete(1, 2, 3, "ok")
    assert not archive_is_complete(1, 3, 3, "failed")


def test_single_writer_invariant_rejects_two_writers():
    state = initial_state()
    state.writers = 2
    assert REGISTRY.invariant("SingleWriter").predicate.evaluate(state) is False


def test_known_claim_identity_rejects_adopted_uid_mismatch():
    state = initial_state()
    state.claim_adopted = 1
    state.claim_prepared = 1
    state.claim_uid = "uid-old"
    state.observed_pvc_uid = "uid-new"
    assert (
        REGISTRY.invariant("KnownClaimIdentity").predicate.evaluate(state)
        is False
    )


def test_no_unresolved_intent_rejects_unresolved_active_job():
    state = initial_state()
    state.unresolved_jobs = 1
    state.job_status = "active"
    assert (
        REGISTRY.invariant("NoUnresolvedIntent").predicate.evaluate(state)
        is False
    )


def test_quiescent_export_rejects_complete_archive_with_writer():
    state = initial_state()
    state.archive_complete = 1
    state.writers = 1
    assert (
        REGISTRY.invariant("QuiescentExport").predicate.evaluate(state)
        is False
    )


def test_completed_cleanup_rejects_closed_with_unobserved_delete():
    state = initial_state()
    state.lifecycle_state = "Closed"
    state.delete_observed = 0
    state.job_status = "gone"
    state.pod_status = "gone"
    state.claim_deleted = 1
    state.policy_present = 0
    assert (
        REGISTRY.invariant("CompletedCleanup").predicate.evaluate(state)
        is False
    )


def test_complete_archive_rejects_partial_entries():
    state = initial_state()
    state.archive_complete = 1
    state.archive_entries = 2
    state.expected_entries = 3
    state.archive_metadata_status = "ok"
    assert (
        REGISTRY.invariant("CompleteArchive").predicate.evaluate(state)
        is False
    )


def test_global_egress_rejects_private_accept():
    state = initial_state()
    state.egress_accepted = 1
    state.egress_global = 0
    state.egress_address_count = 1
    assert REGISTRY.invariant("GlobalEgress").predicate.evaluate(state) is False


def test_fenced_mutation_rejects_mutation_after_loss():
    state = initial_state()
    state.mutations_after_lease_loss = 1
    assert (
        REGISTRY.invariant("FencedMutation").predicate.evaluate(state) is False
    )


def test_stale_owner_rejects_reference_with_old_token():
    state = initial_state()
    state.reference_present = 1
    state.owner_token = "token-b"
    state.reference_owner_token = "token-a"
    assert REGISTRY.invariant("StaleOwner").predicate.evaluate(state) is False


def test_no_orphan_policy_rejects_policy_removed_with_active_job():
    state = initial_state()
    state.policy_present = 0
    state.job_status = "active"
    state.pod_status = "running"
    assert (
        REGISTRY.invariant("NoOrphanPolicy").predicate.evaluate(state) is False
    )


def test_removing_the_fence_guard_breaks_the_invariant():
    """A destructive action without the lease guard trips FencedMutation."""

    @dataclass
    class State:
        lifecycle_state: str = "Armed"
        mutations_after_lease_loss: int = 0

        def as_dict(self):
            return asdict(self)

    registry = LifecycleRegistry()
    registry.add_state_field(StateField("lifecycle_state", initial="Armed"))
    registry.add_state_field(
        StateField("mutations_after_lease_loss", initial=0)
    )
    registry.add_fault(FaultSpec("lease_expired", "lease lost", "lose_lease"))

    @action(
        registry,
        name="UnfencedDelete",
        from_states=("Armed",),
        to_state="Armed",
        guards={"armed": 'state.lifecycle_state == "Armed"'},
        effects=(EffectSpec("delete_thing", destructive=True),),
        durable_fields=("mutations_after_lease_loss",),
        faults=("lease_expired",),
        tests=("test_removing_the_fence_guard_breaks_the_invariant",),
        writes=("mutations_after_lease_loss",),
    )
    def unfenced_delete(ctx):
        return EffectResult(
            "success", {"mutations_after_lease_loss": 1}
        )

    @invariant(
        registry,
        name="FencedMutation",
        expr="state.mutations_after_lease_loss == 0",
        scope="lease",
        message="no destructive mutation after lease loss",
        durable_fields=("mutations_after_lease_loss",),
        faults=("lease_expired",),
        tests=("test_removing_the_fence_guard_breaks_the_invariant",),
    )
    def fenced(state):
        return state.mutations_after_lease_loss == 0

    registry.finalize()
    state = State()
    engine = LifecycleEngine(registry, object(), state)
    with pytest.raises(InvariantViolation) as excinfo:
        engine.execute("UnfencedDelete")
    assert "FencedMutation" in str(excinfo.value)
    assert state.mutations_after_lease_loss == 0
