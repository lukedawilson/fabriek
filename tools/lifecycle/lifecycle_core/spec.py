"""Code-first action, invariant, state-field, and fault registry."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Mapping, Sequence

from lifecycle_core.predicates import Predicate, compile_predicate


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ENV_MODULES = frozenset({"KubernetesEnv", "FilesystemEnv"})
_MISSING = object()


def _check_identifier(value: str, what: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.match(value):
        raise ValueError(f"{what} must be a TLA+ identifier, got {value!r}")
    return value


@dataclass(frozen=True)
class StateField:
    """One lifecycle state field.

    ``tla_module`` is ``None`` for fields declared in the generated Lifecycle
    module, or the hand-written environment module that declares the field.
    Every field is either durable or carries a reason it is transient.
    """

    name: str
    tla_name: str = ""
    durable: bool = True
    transient_reason: str | None = None
    tla_module: str | None = None
    initial: Any = _MISSING

    def __post_init__(self) -> None:
        _check_identifier(self.name, "state field name")
        if not self.tla_name:
            object.__setattr__(self, "tla_name", self.name)
        _check_identifier(self.tla_name, "state field TLA name")
        if self.tla_module is not None and self.tla_module not in _ENV_MODULES:
            raise ValueError(
                f"state field {self.name!r} has unknown TLA module "
                f"{self.tla_module!r}; expected one of {sorted(_ENV_MODULES)}"
            )
        if not self.durable and not self.transient_reason:
            raise ValueError(
                f"state field {self.name!r} is transient but has no "
                "transient_reason"
            )

    @property
    def has_initial(self) -> bool:
        return self.initial is not _MISSING


@dataclass(frozen=True)
class EffectSpec:
    """One external effect. Destructive effects need a fault hook."""

    name: str
    destructive: bool = False
    adapter: str = "kubernetes"


@dataclass(frozen=True)
class FaultSpec:
    """One injectable environment fault."""

    name: str
    description: str
    gateway_method: str


@dataclass(frozen=True)
class GuardSpec:
    """A named guard expression and its compiled predicate."""

    name: str
    source: str
    predicate: Predicate | None = None


@dataclass(frozen=True)
class ActionSpec:
    """A finalized lifecycle action contract."""

    name: str
    from_states: tuple[str, ...]
    to_state: str
    guards: tuple[GuardSpec, ...]
    effects: tuple[EffectSpec, ...]
    durable_fields: tuple[str, ...]
    faults: tuple[str, ...]
    tests: tuple[str, ...]
    tla_id: str
    handler: Callable[[Any], Any] | None
    writes: tuple[str, ...]
    env_action: str | None = None
    failure_state: str | None = None
    failure_postcondition: Predicate | None = None
    failure_postcondition_source: str | None = None
    reconciles: bool = False
    creates_execution: bool = False

    def __post_init__(self) -> None:
        _check_identifier(self.name, "action name")
        _check_identifier(self.tla_id, "action TLA id")
        if not self.from_states:
            raise ValueError(f"action {self.name!r} has no source states")
        if not self.to_state:
            raise ValueError(f"action {self.name!r} has no target state")

    @property
    def destructive(self) -> bool:
        return any(effect.destructive for effect in self.effects)

    def guards_satisfied(self, state: Any) -> bool:
        return all(
            guard.predicate is not None and guard.predicate.evaluate(state)
            for guard in self.guards
        )


@dataclass(frozen=True)
class InvariantSpec:
    """A finalized lifecycle invariant contract."""

    name: str
    expr: str
    scope: str
    message: str
    durable_fields: tuple[str, ...]
    faults: tuple[str, ...]
    tests: tuple[str, ...]
    tla_id: str
    predicate: Predicate | None = None

    def __post_init__(self) -> None:
        _check_identifier(self.name, "invariant name")
        _check_identifier(self.tla_id, "invariant TLA id")
        if not self.expr:
            raise ValueError(f"invariant {self.name!r} has no expression")
        if not self.scope:
            raise ValueError(f"invariant {self.name!r} has no scope")
        if not self.message:
            raise ValueError(f"invariant {self.name!r} has no message")


@dataclass(frozen=True)
class _ActionDraft:
    name: str
    from_states: tuple[str, ...]
    to_state: str
    guards: tuple[GuardSpec, ...]
    effects: tuple[EffectSpec, ...]
    durable_fields: tuple[str, ...]
    faults: tuple[str, ...]
    tests: tuple[str, ...]
    tla_id: str
    handler: Callable[[Any], Any]
    writes: tuple[str, ...]
    env_action: str | None
    failure_state: str | None
    failure_postcondition_source: str | None
    reconciles: bool = False
    creates_execution: bool = False


@dataclass(frozen=True)
class _InvariantDraft:
    name: str
    expr: str
    scope: str
    message: str
    durable_fields: tuple[str, ...]
    faults: tuple[str, ...]
    tests: tuple[str, ...]
    tla_id: str


class LifecycleRegistry:
    """The single source of truth for lifecycle actions and invariants."""

    def __init__(self) -> None:
        self._state_fields: list[StateField] = []
        self._action_drafts: list[_ActionDraft] = []
        self._invariant_drafts: list[_InvariantDraft] = []
        self._actions: list[ActionSpec] = []
        self._invariants: list[InvariantSpec] = []
        self._faults: dict[str, FaultSpec] = {}
        self._finalized = False

    def add_state_field(self, state_field: StateField) -> StateField:
        self._assert_open("state field")
        if any(existing.name == state_field.name for existing in self._state_fields):
            raise ValueError(f"duplicate state field {state_field.name!r}")
        self._state_fields.append(state_field)
        return state_field

    def add_fault(self, fault: FaultSpec) -> FaultSpec:
        self._assert_open("fault")
        if fault.name in self._faults:
            raise ValueError(f"duplicate fault {fault.name!r}")
        self._faults[fault.name] = fault
        return fault

    def add_action(self, draft: _ActionDraft) -> None:
        if any(action.name == draft.name for action in self._action_drafts):
            raise ValueError(f"duplicate action {draft.name!r}")
        self._assert_open("action")
        self._action_drafts.append(draft)

    def add_invariant(self, draft: _InvariantDraft) -> None:
        if any(inv.name == draft.name for inv in self._invariant_drafts):
            raise ValueError(f"duplicate invariant {draft.name!r}")
        self._assert_open("invariant")
        self._invariant_drafts.append(draft)

    def _assert_open(self, what: str) -> None:
        if self._finalized:
            raise RuntimeError(
                f"registry is finalized; cannot add {what} after finalize()"
            )

    def _finalize_action_draft(self, draft: _ActionDraft) -> ActionSpec:
        fields = self._field_names()
        guards = tuple(
            replace(
                guard,
                predicate=compile_predicate(guard.source, fields),
            )
            for guard in draft.guards
        )
        postcondition = (
            compile_predicate(draft.failure_postcondition_source, fields)
            if draft.failure_postcondition_source
            else None
        )
        return ActionSpec(
            name=draft.name,
            from_states=draft.from_states,
            to_state=draft.to_state,
            guards=guards,
            effects=draft.effects,
            durable_fields=draft.durable_fields,
            faults=draft.faults,
            tests=draft.tests,
            tla_id=draft.tla_id,
            handler=draft.handler,
            writes=draft.writes,
            env_action=draft.env_action,
            failure_state=draft.failure_state,
            failure_postcondition=postcondition,
            failure_postcondition_source=draft.failure_postcondition_source,
            reconciles=draft.reconciles,
            creates_execution=draft.creates_execution,
        )

    def _finalize_invariant_draft(self, draft: _InvariantDraft) -> InvariantSpec:
        fields = self._field_names()
        return InvariantSpec(
            name=draft.name,
            expr=draft.expr,
            scope=draft.scope,
            message=draft.message,
            durable_fields=draft.durable_fields,
            faults=draft.faults,
            tests=draft.tests,
            tla_id=draft.tla_id,
            predicate=compile_predicate(draft.expr, fields),
        )

    def _field_names(self) -> set[str]:
        return {field.name for field in self._state_fields}

    def finalize(self) -> LifecycleRegistry:
        if self._finalized:
            return self
        field_names = self._field_names()
        if not field_names:
            raise ValueError("lifecycle registry has no state fields")
        for state_field in self._state_fields:
            if state_field.tla_module is None and not state_field.has_initial:
                raise ValueError(
                    f"lifecycle state field {state_field.name!r} has no initial value"
                )
        compiled_actions = tuple(
            self._finalize_action_draft(draft)
            for draft in self._action_drafts
        )
        compiled_invariants = tuple(
            self._finalize_invariant_draft(draft)
            for draft in self._invariant_drafts
        )
        for action in compiled_actions:
            self._validate_action(action, field_names)
        for invariant in compiled_invariants:
            self._validate_invariant(invariant, field_names)
        self._actions = list(compiled_actions)
        self._invariants = list(compiled_invariants)
        self._finalized = True
        return self

    def _validate_action(self, action: ActionSpec, fields: set[str]) -> None:
        for state in action.from_states:
            if not isinstance(state, str) or not state:
                raise ValueError(
                    f"action {action.name!r} has invalid source state {state!r}"
                )
        for name in action.durable_fields:
            if name not in fields:
                raise ValueError(
                    f"action {action.name!r} durable field {name!r} is not declared"
                )
            if not self.field(name).durable:
                raise ValueError(
                    f"action {action.name!r} durable field {name!r} is not durable"
                )
        for name in action.writes:
            if name not in fields:
                raise ValueError(
                    f"action {action.name!r} write field {name!r} is not declared"
                )
        for fault in action.faults:
            if fault not in self._faults:
                raise ValueError(
                    f"action {action.name!r} references unknown fault {fault!r}"
                )
        if (action.failure_state is None) != (
            action.failure_postcondition is None
        ):
            raise ValueError(
                f"action {action.name!r} must declare failure_state and "
                "failure_postcondition together"
            )
        for guard in action.guards:
            unknown = set(guard.predicate.references) - fields
            if unknown:
                raise ValueError(
                    f"action {action.name!r} guard {guard.name!r} references "
                    f"unknown fields {sorted(unknown)}"
                )

    def _validate_invariant(
        self, invariant: InvariantSpec, fields: set[str]
    ) -> None:
        for name in invariant.durable_fields:
            if name not in fields:
                raise ValueError(
                    f"invariant {invariant.name!r} durable field {name!r} "
                    "is not declared"
                )
            if not self.field(name).durable:
                raise ValueError(
                    f"invariant {invariant.name!r} durable field {name!r} "
                    "is not durable"
                )
        for fault in invariant.faults:
            if fault not in self._faults:
                raise ValueError(
                    f"invariant {invariant.name!r} references unknown fault "
                    f"{fault!r}"
                )
        unknown = set(invariant.predicate.references) - fields
        if unknown:
            raise ValueError(
                f"invariant {invariant.name!r} references unknown fields "
                f"{sorted(unknown)}"
            )

    @property
    def state_fields(self) -> tuple[StateField, ...]:
        return tuple(self._state_fields)

    @property
    def actions(self) -> tuple[ActionSpec, ...]:
        self._require_finalized()
        return tuple(self._actions)

    @property
    def invariants(self) -> tuple[InvariantSpec, ...]:
        self._require_finalized()
        return tuple(self._invariants)

    @property
    def faults(self) -> tuple[FaultSpec, ...]:
        self._require_finalized()
        return tuple(self._faults.values())

    def action(self, name: str) -> ActionSpec:
        for action in self.actions:
            if action.name == name:
                return action
        raise KeyError(f"unknown action {name!r}")

    def invariant(self, name: str) -> InvariantSpec:
        for invariant in self.invariants:
            if invariant.name == name:
                return invariant
        raise KeyError(f"unknown invariant {name!r}")

    def field(self, name: str) -> StateField:
        for state_field in self._state_fields:
            if state_field.name == name:
                return state_field
        raise KeyError(f"unknown state field {name!r}")

    @property
    def states(self) -> set[str]:
        states: set[str] = set()
        drafts: Sequence[_ActionDraft | ActionSpec]
        drafts = self._action_drafts if not self._finalized else self._actions
        for action in drafts:
            states.update(action.from_states)
            states.add(action.to_state)
            if action.failure_state:
                states.add(action.failure_state)
        return states

    def finalized_actions(self) -> tuple[ActionSpec, ...]:
        self._require_finalized()
        return tuple(self._actions)

    def finalized_invariants(self) -> tuple[InvariantSpec, ...]:
        self._require_finalized()
        return tuple(self._invariants)

    def lifecycle_fields(self) -> tuple[StateField, ...]:
        return tuple(
            field for field in self._state_fields if field.tla_module is None
        )

    def environment_fields(self, module: str) -> tuple[StateField, ...]:
        return tuple(
            field for field in self._state_fields if field.tla_module == module
        )

    def _require_finalized(self) -> None:
        if not self._finalized:
            raise RuntimeError(
                "registry is not finalized; call finalize() before lookups"
            )


def _normalize_guards(
    guards: Mapping[str, str] | Sequence[GuardSpec | tuple[str, str]],
) -> tuple[GuardSpec, ...]:
    if isinstance(guards, Mapping):
        return tuple(
            GuardSpec(name=name, source=source)
            for name, source in guards.items()
        )
    normalized: list[GuardSpec] = []
    for item in guards:
        if isinstance(item, GuardSpec):
            normalized.append(item)
        elif isinstance(item, tuple) and len(item) == 2:
            normalized.append(GuardSpec(name=item[0], source=item[1]))
        else:
            raise ValueError(f"invalid guard declaration {item!r}")
    return tuple(normalized)


def _normalize_effects(
    effects: Iterable[EffectSpec | str],
) -> tuple[EffectSpec, ...]:
    normalized: list[EffectSpec] = []
    for effect in effects:
        if isinstance(effect, EffectSpec):
            normalized.append(effect)
        elif isinstance(effect, str):
            normalized.append(
                EffectSpec(
                    name=effect,
                    destructive=effect.startswith("delete_")
                    or effect.startswith("destroy_"),
                )
            )
        else:
            raise ValueError(f"invalid effect declaration {effect!r}")
    return tuple(normalized)


def action(
    registry: LifecycleRegistry,
    *,
    name: str,
    from_states: Sequence[str],
    to_state: str,
    guards: Mapping[str, str] | Sequence[GuardSpec | tuple[str, str]],
    effects: Iterable[EffectSpec | str],
    durable_fields: Sequence[str],
    faults: Sequence[str],
    tests: Sequence[str],
    tla_id: str | None = None,
    writes: Sequence[str] | None = None,
    env_action: str | None = None,
    failure_state: str | None = None,
    failure_postcondition: str | None = None,
    reconciles: bool = False,
    creates_execution: bool = False,
) -> Callable[[Callable[[Any], Any]], Callable[[Any], Any]]:
    """Register one lifecycle action. The handler is the code guard/effect."""

    def decorator(handler: Callable[[Any], Any]) -> Callable[[Any], Any]:
        write_fields = tuple(writes or durable_fields)
        if "lifecycle_state" not in write_fields:
            write_fields = write_fields + ("lifecycle_state",)
        registry.add_action(
            _ActionDraft(
                name=name,
                from_states=tuple(from_states),
                to_state=to_state,
                guards=_normalize_guards(guards),
                effects=_normalize_effects(effects),
                durable_fields=tuple(durable_fields),
                faults=tuple(faults),
                tests=tuple(tests),
                tla_id=tla_id or name,
                handler=handler,
                writes=write_fields,
                env_action=env_action,
                failure_state=failure_state,
                failure_postcondition_source=failure_postcondition,
                reconciles=reconciles,
                creates_execution=creates_execution,
            )
        )
        return handler

    return decorator


def invariant(
    registry: LifecycleRegistry,
    *,
    name: str,
    expr: str,
    scope: str,
    message: str,
    durable_fields: Sequence[str],
    faults: Sequence[str],
    tests: Sequence[str],
    tla_id: str | None = None,
) -> Callable[[Callable[[Any], bool]], Callable[[Any], bool]]:
    """Register one lifecycle invariant from a DSL expression."""

    def decorator(handler: Callable[[Any], bool]) -> Callable[[Any], bool]:
        registry.add_invariant(
            _InvariantDraft(
                name=name,
                expr=expr,
                scope=scope,
                message=message,
                durable_fields=tuple(durable_fields),
                faults=tuple(faults),
                tests=tuple(tests),
                tla_id=tla_id or name,
            )
        )
        return handler

    return decorator
