"""Hypothesis state machine generated from the same registry."""

from hypothesis import settings
from hypothesis.stateful import run_state_machine_as_test

from lifecycle_core.example import REGISTRY, make_engine
from lifecycle_core.machine import build_state_machine_class


Machine = build_state_machine_class(REGISTRY, engine_factory=make_engine)


def test_machine_has_one_rule_per_registered_action():
    rule_names = {
        name[len("rule_"):]
        for name in dir(Machine)
        if name.startswith("rule_")
    }
    assert rule_names == {spec.name for spec in REGISTRY.actions}
    assert len(rule_names) == len(REGISTRY.actions)


def test_machine_has_one_invariant_check_per_registered_invariant():
    invariant_names = {
        name[len("invariant_"):]
        for name in dir(Machine)
        if name.startswith("invariant_")
    }
    assert invariant_names == {spec.name for spec in REGISTRY.invariants}


def test_rules_use_each_actions_declared_fault_hooks():
    import inspect

    for spec in REGISTRY.actions:
        function = Machine.__dict__[f"rule_{spec.name}"]
        assert function.__name__ == f"rule_{spec.name}"
        parameters = inspect.signature(function).parameters
        assert "fault" in parameters, spec.name
        assert spec.faults, spec.name


def test_state_machine_explores_the_registry_with_faults():
    run_state_machine_as_test(
        Machine,
        settings=settings(
            max_examples=20,
            stateful_step_count=15,
            deadline=None,
            database=None,
        ),
    )
