"""Reference and profile state transitions."""

from __future__ import annotations

from enum import StrEnum


class ProfileState(StrEnum):
    PREPARING = "preparing"
    ACTIVE = "active"
    DRAINING = "draining"
    DELETED = "deleted"


class RunReferenceState(StrEnum):
    PREPARING = "preparing"
    ACTIVE = "active"
    DRAINING = "draining"
    DELETED = "deleted"


_ALLOWED: dict[RunReferenceState, frozenset[RunReferenceState]] = {
    RunReferenceState.PREPARING: frozenset(
        {RunReferenceState.ACTIVE, RunReferenceState.DELETED}),
    RunReferenceState.ACTIVE: frozenset(
        {RunReferenceState.DRAINING, RunReferenceState.DELETED}),
    RunReferenceState.DRAINING: frozenset({RunReferenceState.DELETED}),
    RunReferenceState.DELETED: frozenset(),
}


class InvalidTransition(Exception):
    pass


def transition(current: RunReferenceState,
               target: RunReferenceState) -> RunReferenceState:
    if target not in _ALLOWED[current]:
        raise InvalidTransition(
            f"cannot move from {current.value} to {target.value}")
    return target
