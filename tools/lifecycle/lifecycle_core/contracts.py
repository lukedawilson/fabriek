"""Runtime contract helpers shared by the engine and tests.

The engine applies :mod:`icontract` preconditions and postconditions on every
dispatched action. This module re-exports the contract errors and provides the
invariant checker used outside a transition.
"""

from __future__ import annotations

from typing import Any

from lifecycle_core.engine import (
    EffectFailed,
    GuardFailed,
    IllegalTransition,
    InvariantViolation,
    LifecycleContractError,
    UndeclaredWrite,
    UnresolvedIntentError,
)
from lifecycle_core.spec import LifecycleRegistry


def check_invariants(registry: LifecycleRegistry, state: Any) -> None:
    """Raise :class:`InvariantViolation` on the first false invariant."""

    for invariant in registry.invariants:
        if not invariant.predicate.evaluate(state):
            raise InvariantViolation(
                f"invariant {invariant.name!r} failed: {invariant.message}"
            )


__all__ = [
    "EffectFailed",
    "GuardFailed",
    "IllegalTransition",
    "InvariantViolation",
    "LifecycleContractError",
    "UndeclaredWrite",
    "UnresolvedIntentError",
    "check_invariants",
]
