"""Build the runtime state graph and the Hypothesis state machine."""

from __future__ import annotations

from typing import Any, Callable

from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
)
from transitions import Machine

from lifecycle_core.engine import LifecycleContractError, LifecycleEngine
from lifecycle_core.spec import LifecycleRegistry


class _Model:
    def __init__(self) -> None:
        self.state = "Empty"


def build_machine(registry: LifecycleRegistry) -> Machine:
    """Build a transitions.Machine whose edges are the registry actions."""

    transitions: list[dict[str, str]] = []
    for action in registry.actions:
        for source in action.from_states:
            transitions.append(
                {
                    "trigger": action.name,
                    "source": source,
                    "dest": action.to_state,
                }
            )
            if action.failure_state is not None:
                transitions.append(
                    {
                        "trigger": f"{action.name}__fault",
                        "source": source,
                        "dest": action.failure_state,
                    }
                )
    return Machine(
        model=_Model(),
        states=sorted(registry.states),
        transitions=transitions,
        initial="Empty",
        auto_transitions=False,
    )


def build_state_machine_class(
    registry: LifecycleRegistry,
    *,
    engine_factory: Callable[[], LifecycleEngine],
) -> type[RuleBasedStateMachine]:
    """Create one Hypothesis rule per action and one check per invariant."""

    def _init(self: RuleBasedStateMachine) -> None:
        RuleBasedStateMachine.__init__(self)
        self.engine = engine_factory()
        self.accepted_steps = 0
        self.refused_steps = 0

    def _step(
        self: RuleBasedStateMachine, action_name: str, fault: str | None
    ) -> None:
        engine: LifecycleEngine = self.engine  # type: ignore[attr-defined]
        before = engine.state.as_dict()
        try:
            result = engine.execute(action_name, fault=fault)
        except LifecycleContractError:
            assert engine.state.as_dict() == before
            self.refused_steps += 1  # type: ignore[attr-defined]
            return
        if result.applied:
            self.accepted_steps += 1  # type: ignore[attr-defined]
        else:
            assert engine.state.as_dict() == before

    attributes: dict[str, Any] = {
        "__init__": _init,
        "_step": _step,
    }

    for action in registry.actions:
        def make_rule(
            action_name: str,
            faults: tuple[str, ...],
            from_states: tuple[str, ...],
        ) -> Callable[..., None]:
            def body(
                self: RuleBasedStateMachine,
                fault: str | None = st.sampled_from([None, *faults]),
            ) -> None:
                self._step(action_name, fault)  # type: ignore[attr-defined]

            body.__name__ = f"rule_{action_name}"
            body.__qualname__ = f"LifecycleMachine.rule_{action_name}"
            guarded = precondition(
                lambda self: (
                    self.engine.state.lifecycle_state in from_states  # type: ignore[attr-defined]
                )
            )(body)
            return rule()(guarded)

        attributes[f"rule_{action.name}"] = make_rule(
            action.name, action.faults, action.from_states
        )

    for spec in registry.invariants:
        def make_invariant(invariant_name: str) -> Callable[[Any], None]:
            def body(self: RuleBasedStateMachine) -> None:
                engine: LifecycleEngine = self.engine  # type: ignore[attr-defined]
                assert registry.invariant(
                    invariant_name
                ).predicate.evaluate(engine.state)

            body.__name__ = f"invariant_{invariant_name}"
            body.__qualname__ = (
                f"LifecycleMachine.invariant_{invariant_name}"
            )
            return invariant()(body)

        attributes[f"invariant_{spec.name}"] = make_invariant(spec.name)

    return type("LifecycleMachine", (RuleBasedStateMachine,), attributes)
