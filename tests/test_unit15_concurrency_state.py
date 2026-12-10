"""Reference state machine transitions."""

from __future__ import annotations

import pytest

from fabriek_kubernetes.concurrency.state import (
    InvalidTransition,
    RunReferenceState,
    transition,
)


def test_valid_transitions():
    assert transition(RunReferenceState.PREPARING,
                      RunReferenceState.ACTIVE) is RunReferenceState.ACTIVE
    assert transition(RunReferenceState.ACTIVE,
                      RunReferenceState.DRAINING) is RunReferenceState.DRAINING
    assert transition(RunReferenceState.DRAINING,
                      RunReferenceState.DELETED) is RunReferenceState.DELETED


@pytest.mark.parametrize("current,target", [
    (RunReferenceState.DELETED, RunReferenceState.ACTIVE),
    (RunReferenceState.DRAINING, RunReferenceState.ACTIVE),
    (RunReferenceState.PREPARING, RunReferenceState.DRAINING),
])
def test_invalid_transitions_rejected(current, target):
    with pytest.raises(InvalidTransition):
        transition(current, target)
