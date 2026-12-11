"""Replay recorded lifecycle traces against the registry and generated TLA+."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from lifecycle_core.checker import _tla_operators
from lifecycle_core.spec import LifecycleRegistry
from lifecycle_core.tla_generator import generate_tla


def validate_trace(
    registry: LifecycleRegistry,
    trace: list[object],
    *,
    tla_text: str | None = None,
) -> list[str]:
    """Return the first error for each step not allowed by the model."""

    operators = _tla_operators(
        tla_text if tla_text is not None else generate_tla(registry)
    )
    errors: list[str] = []
    for index, step in enumerate(trace):
        action_name = getattr(step, "action", None)
        before = getattr(step, "before", None)
        after = getattr(step, "after", None)
        if action_name is None or before is None or after is None:
            errors.append(f"step {index}: malformed trace step")
            continue
        try:
            action = registry.action(action_name)
        except KeyError:
            errors.append(f"step {index}: unknown action {action_name!r}")
            continue
        if action.tla_id not in operators:
            errors.append(
                f"step {index}: {action_name} has no TLA+ declaration "
                f"{action.tla_id!r}"
            )
        source = before.get("lifecycle_state")
        if source not in action.from_states:
            errors.append(
                f"step {index}: {action_name} is not allowed from source "
                f"state {source!r}; allowed: {action.from_states}"
            )
            continue
        state = SimpleNamespace(**before)
        for guard in action.guards:
            if not guard.predicate.evaluate(state):
                errors.append(
                    f"step {index}: {action_name} guard {guard.name!r} is "
                    f"false in the recorded before-state"
                )
                break
        allowed_targets = {action.to_state}
        if action.failure_state is not None:
            allowed_targets.add(action.failure_state)
        target = after.get("lifecycle_state")
        if target not in allowed_targets:
            errors.append(
                f"step {index}: {action_name} moved to {target!r}; model "
                f"allows {sorted(allowed_targets)}"
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path, help="JSON trace file")
    parser.add_argument(
        "--tla",
        type=Path,
        default=None,
        help="generated Lifecycle.tla to check action IDs against",
    )
    args = parser.parse_args(argv)
    from lifecycle_core.example import REGISTRY
    from lifecycle_core.engine import TraceStep

    payload = json.loads(args.trace.read_text(encoding="utf-8"))
    trace = [
        TraceStep(
            action=item["action"],
            outcome=item["outcome"],
            before=item["before"],
            after=item["after"],
            fault=item.get("fault"),
        )
        for item in payload
    ]
    tla_text = (
        args.tla.read_text(encoding="utf-8")
        if args.tla is not None
        else None
    )
    errors = validate_trace(REGISTRY, trace, tla_text=tla_text)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print(f"trace validation passed: {len(trace)} step(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
