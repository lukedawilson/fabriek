"""Registry tests for the generic declarations and the example lifecycle."""

import pytest

from lifecycle_core.example import (
    INVARIANT_NAMES,
    REGISTRY,
    LifecycleState,
    initial_state,
)
from lifecycle_core.spec import (
    ActionSpec,
    EffectSpec,
    FaultSpec,
    LifecycleRegistry,
    StateField,
    action,
    invariant,
)


def test_example_declares_the_expected_states():
    assert REGISTRY.states == {
        "Empty",
        "Prepared",
        "Executing",
        "Exported",
        "Cleaning",
        "Quarantined",
        "Closed",
    }


def test_every_action_carries_the_full_contract():
    for spec in REGISTRY.actions:
        assert isinstance(spec, ActionSpec)
        assert spec.from_states, spec.name
        assert spec.to_state, spec.name
        assert spec.guards, spec.name
        assert spec.effects, spec.name
        assert spec.durable_fields, spec.name
        assert spec.faults, spec.name
        assert spec.tests, spec.name
        assert spec.tla_id, spec.name
        assert callable(spec.handler), spec.name
        assert "lifecycle_state" in spec.writes, spec.name


def test_every_invariant_carries_the_full_contract():
    for spec in REGISTRY.invariants:
        assert spec.expr, spec.name
        assert spec.predicate is not None, spec.name
        assert spec.durable_fields, spec.name
        assert spec.faults, spec.name
        assert spec.tests, spec.name
        assert spec.tla_id, spec.name
        assert spec.scope, spec.name
        assert spec.message, spec.name


def test_invariant_names_match_the_proposal_set():
    assert set(INVARIANT_NAMES) == {
        "SingleWriter",
        "KnownClaimIdentity",
        "NoUnresolvedIntent",
        "QuiescentExport",
        "CompletedCleanup",
        "CompleteArchive",
        "GlobalEgress",
        "FencedMutation",
        "StaleOwner",
        "NoOrphanPolicy",
    }
    assert {spec.name for spec in REGISTRY.invariants} == set(
        INVARIANT_NAMES
    )


def test_action_lookup_and_guard_compilation():
    create = REGISTRY.action("CreateJob")
    assert create.from_states == ("Prepared",)
    assert create.to_state == "Executing"
    assert create.tla_id == "CreateJob"
    guard_names = [guard.name for guard in create.guards]
    assert "claim_identity_known" in guard_names
    assert "no_unresolved_job" in guard_names
    state = initial_state()
    state.lifecycle_state = "Prepared"
    state.claim_uid = "uid-old"
    state.observed_pvc_uid = "uid-old"
    state.claim_prepared = 1
    state.claim_adopted = 1
    assert create.guards_satisfied(state)


def test_state_fields_declare_durability_or_transience():
    for field in REGISTRY.state_fields:
        assert isinstance(field, StateField)
        if field.durable:
            assert field.transient_reason is None
        else:
            assert field.transient_reason, field.name
        assert field.tla_module in (
            None,
            "KubernetesEnv",
            "FilesystemEnv",
        ), field.name


def test_initial_state_satisfies_all_invariants():
    state = initial_state()
    for spec in REGISTRY.invariants:
        assert spec.predicate.evaluate(state), spec.name


def test_state_defaults_match_registry_initial_values():
    state = initial_state()
    for field in REGISTRY.state_fields:
        assert getattr(state, field.name) == field.initial, field.name


def test_duplicate_action_is_rejected():
    registry = LifecycleRegistry()
    registry.add_state_field(StateField("lifecycle_state", initial="Empty"))

    @action(
        registry,
        name="Go",
        from_states=("Empty",),
        to_state="Done",
        guards={"not_done": 'state.lifecycle_state != "Done"'},
        effects=(EffectSpec("go"),),
        durable_fields=("lifecycle_state",),
        faults=("go_failed",),
        tests=("test_go",),
    )
    def go(state):
        return None

    registry.add_fault(FaultSpec("go_failed", "go fails", "go"))
    registry.finalize()

    with pytest.raises(ValueError, match="duplicate action"):
        action(
            registry,
            name="Go",
            from_states=("Empty",),
            to_state="Done",
            guards={"not_done": 'state.lifecycle_state != "Done"'},
            effects=(EffectSpec("go"),),
            durable_fields=("lifecycle_state",),
            faults=("go_failed",),
            tests=("test_go",),
        )(go)


def test_unknown_guard_field_is_rejected_at_finalize():
    registry = LifecycleRegistry()
    registry.add_state_field(StateField("lifecycle_state", initial="Empty"))
    registry.add_fault(FaultSpec("go_failed", "go fails", "go"))

    @action(
        registry,
        name="Go",
        from_states=("Empty",),
        to_state="Done",
        guards={"bad": "state.missing_field == 1"},
        effects=(EffectSpec("go"),),
        durable_fields=("lifecycle_state",),
        faults=("go_failed",),
        tests=("test_go",),
    )
    def go(state):
        return None

    with pytest.raises(ValueError, match="missing_field"):
        registry.finalize()


def test_durable_field_must_be_declared_durable():
    registry = LifecycleRegistry()
    registry.add_state_field(
        StateField(
            "lifecycle_state",
            initial="Empty",
            durable=False,
            transient_reason="test field",
        )
    )
    registry.add_fault(FaultSpec("go_failed", "go fails", "go"))

    @action(
        registry,
        name="Go",
        from_states=("Empty",),
        to_state="Done",
        guards={"not_done": 'state.lifecycle_state != "Done"'},
        effects=(EffectSpec("go"),),
        durable_fields=("lifecycle_state",),
        faults=("go_failed",),
        tests=("test_go",),
    )
    def go(state):
        return None

    with pytest.raises(ValueError, match="not durable"):
        registry.finalize()


def test_invariant_registration_and_duplicate_rejection():
    registry = LifecycleRegistry()
    registry.add_state_field(StateField("writers", initial=0))
    registry.add_fault(FaultSpec("writer_race", "race", "writers"))

    @invariant(
        registry,
        name="SingleWriter",
        expr="state.writers <= 1",
        scope="claim",
        message="at most one writer",
        durable_fields=("writers",),
        faults=("writer_race",),
        tests=("test_single_writer",),
    )
    def single_writer(state):
        return state.writers <= 1

    registry.finalize()
    assert registry.invariant("SingleWriter").predicate.evaluate(
        LifecycleState(writers=1)
    )

    with pytest.raises(ValueError, match="duplicate invariant"):
        invariant(
            registry,
            name="SingleWriter",
            expr="state.writers <= 1",
            scope="claim",
            message="at most one writer",
            durable_fields=("writers",),
            faults=("writer_race",),
            tests=("test_single_writer",),
        )(single_writer)


def test_unfinalized_registry_refuses_compiled_lookups():
    registry = LifecycleRegistry()
    registry.add_state_field(StateField("writers", initial=0))
    with pytest.raises(RuntimeError, match="finalize"):
        registry.finalized_invariants()
