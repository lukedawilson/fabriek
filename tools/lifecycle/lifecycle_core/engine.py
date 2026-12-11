"""Runtime lifecycle dispatcher and durable intent/outcome ledger."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, NamedTuple

import icontract

from lifecycle_core.spec import ActionSpec, InvariantSpec, LifecycleRegistry


class LifecycleContractError(Exception):
    """Base class for a refused or failed lifecycle transition."""


class IllegalTransition(LifecycleContractError):
    """The action is not legal from the current lifecycle state."""


class GuardFailed(LifecycleContractError):
    """A declared guard predicate is false in the current state."""


class InvariantViolation(LifecycleContractError):
    """A registered invariant is false after a transition."""


class UnresolvedIntentError(LifecycleContractError):
    """A durable intent with an unknown outcome must be reconciled first."""


class UndeclaredWrite(LifecycleContractError):
    """A handler changed a state field the action did not declare."""


class EffectFailed(LifecycleContractError):
    """The effect failed without producing a fail-closed transition."""


@dataclass(frozen=True)
class EffectResult:
    outcome: str
    changes: Mapping[str, Any] = field(default_factory=dict)
    detail: str = ""

    def __post_init__(self) -> None:
        if self.outcome not in ("success", "failed", "unknown"):
            raise ValueError(f"invalid effect outcome {self.outcome!r}")


@dataclass(frozen=True)
class ActionContext:
    state: Any
    gateway: Any
    action: ActionSpec
    fault: str | None


@dataclass(frozen=True)
class ExecutionResult:
    action: str
    outcome: str
    applied: bool
    detail: str = ""


class TraceStep(NamedTuple):
    action: str
    outcome: str
    before: dict[str, Any]
    after: dict[str, Any]
    fault: str | None


@dataclass
class LedgerEntry:
    action: str
    durable: dict[str, Any]
    outcome: str | None = None
    detail: str = ""

    @property
    def resolved(self) -> bool:
        return self.outcome is not None and self.outcome != "unknown"


class DurableLedger:
    """The crash-recovery source: intent before effect, outcome after."""

    def __init__(self) -> None:
        self.entries: list[LedgerEntry] = []

    def record_intent(
        self, action: ActionSpec, state: Any
    ) -> LedgerEntry:
        entry = LedgerEntry(
            action=action.name,
            durable={
                name: getattr(state, name) for name in action.durable_fields
            },
        )
        self.entries.append(entry)
        return entry

    def record_outcome(
        self, entry: LedgerEntry, outcome: str, detail: str = ""
    ) -> None:
        entry.outcome = outcome
        entry.detail = detail

    def unresolved(self) -> list[LedgerEntry]:
        return [entry for entry in self.entries if not entry.resolved]

    def resolve_unresolved(self) -> None:
        for entry in self.unresolved():
            entry.outcome = "reconciled"


class LifecycleEngine:
    """The only caller of the effects gateway for a lifecycle."""

    def __init__(
        self,
        registry: LifecycleRegistry,
        gateway: Any,
        state: Any,
        ledger: DurableLedger | None = None,
    ) -> None:
        self.registry = registry
        self.gateway = gateway
        self.state = state
        self.ledger = ledger or DurableLedger()
        self.trace: list[TraceStep] = []

    def execute(
        self, action_name: str, *, fault: str | None = None
    ) -> ExecutionResult:
        action = self.registry.action(action_name)
        try:
            return self._execute_checked(action, fault)
        except icontract.ViolationError as error:
            message = str(error)
            if "source state" in message:
                raise IllegalTransition(message) from error
            if "guard" in message:
                raise GuardFailed(message) from error
            raise LifecycleContractError(message) from error

    @icontract.require(
        lambda self, action, fault: action.guards_satisfied(self.state),
        description="action guard predicate is false",
    )
    @icontract.require(
        lambda self, action, fault: (
            self.state.lifecycle_state in action.from_states
        ),
        description="action source state does not allow this action",
    )
    @icontract.ensure(
        lambda self, action, fault, result: result.action == action.name,
        description="execution result must name the action it executed",
    )
    def _execute_checked(
        self, action: ActionSpec, fault: str | None
    ) -> ExecutionResult:
        unresolved_execution = [
            entry
            for entry in self.ledger.unresolved()
            if self.registry.action(entry.action).creates_execution
        ]
        if unresolved_execution and not action.reconciles:
            raise UnresolvedIntentError(
                "an execution intent has an unknown create outcome; "
                f"reconcile it before {action.name!r}"
            )
        entry = self.ledger.record_intent(action, self.state)
        before = self.state.as_dict()
        context = ActionContext(
            state=self.state,
            gateway=self.gateway,
            action=action,
            fault=fault,
        )
        try:
            effect = action.handler(context)
        except EffectFailed as error:
            self.ledger.record_outcome(entry, "failed", str(error))
            raise
        if not isinstance(effect, EffectResult):
            raise LifecycleContractError(
                f"handler for {action.name!r} returned "
                f"{type(effect).__name__}, expected EffectResult"
            )
        self._validate_changes(action, effect.changes)
        if effect.outcome == "failed" and action.failure_postcondition is None:
            self.ledger.record_outcome(entry, "failed", effect.detail)
            return ExecutionResult(
                action=action.name,
                outcome="failed",
                applied=False,
                detail=effect.detail,
            )
        self._apply_changes(effect.changes)
        failed_postcondition = (
            action.failure_postcondition is not None
            and action.failure_postcondition.evaluate(self.state)
        )
        target = action.failure_state if failed_postcondition else action.to_state
        self.state.lifecycle_state = target
        try:
            self._check_invariants(action)
        except InvariantViolation as error:
            self._restore(before)
            self.ledger.record_outcome(
                entry, "invariant_violation", str(error)
            )
            raise
        outcome = effect.outcome
        if failed_postcondition and outcome == "success":
            outcome = "failed"
        self.ledger.record_outcome(entry, outcome, effect.detail)
        if action.reconciles and outcome != "unknown":
            self.ledger.resolve_unresolved()
        self.trace.append(
            TraceStep(
                action=action.name,
                outcome=outcome,
                before=before,
                after=self.state.as_dict(),
                fault=fault,
            )
        )
        return ExecutionResult(
            action=action.name,
            outcome=outcome,
            applied=True,
            detail=effect.detail,
        )

    def _apply_changes(self, changes: Mapping[str, Any]) -> None:
        for name, value in changes.items():
            if not hasattr(self.state, name):
                raise UndeclaredWrite(
                    f"state has no field {name!r} for declared write"
                )
            setattr(self.state, name, value)

    def _restore(self, snapshot: Mapping[str, Any]) -> None:
        for name, value in snapshot.items():
            setattr(self.state, name, value)

    def _validate_changes(
        self, action: ActionSpec, changes: Mapping[str, Any]
    ) -> None:
        allowed = set(action.writes) - {"lifecycle_state"}
        undeclared = set(changes) - allowed
        if undeclared:
            raise UndeclaredWrite(
                f"action {action.name!r} wrote undeclared fields "
                f"{sorted(undeclared)}; declared writes are "
                f"{sorted(allowed)}"
            )

    def _check_invariants(self, action: ActionSpec) -> None:
        for invariant in self.registry.invariants:
            if not invariant.predicate.evaluate(self.state):
                raise InvariantViolation(
                    f"invariant {invariant.name!r} failed after "
                    f"{action.name!r}: {invariant.message}"
                )

    def is_allowed(self, action_name: str) -> bool:
        action = self.registry.action(action_name)
        return (
            self.state.lifecycle_state in action.from_states
            and action.guards_satisfied(self.state)
        )
