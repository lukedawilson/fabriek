"""Generate Lifecycle.tla and Lifecycle.cfg from the registry."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from lifecycle_core.spec import ActionSpec, LifecycleRegistry, StateField


HEADER = "---- MODULE Lifecycle ----"
FOOTER = "===="


def _tla_value(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, str):
        if '"' in value:
            raise ValueError(
                f"TLA+ string value containing a quote is not supported: {value!r}"
            )
        return f'"{value}"'
    if isinstance(value, int):
        return str(value)
    raise ValueError(f"unsupported TLA+ constant value {value!r}")


def _all_variables(registry: LifecycleRegistry) -> list[str]:
    return [field.tla_name for field in registry.state_fields]


def _unchanged(
    registry: LifecycleRegistry, action: ActionSpec
) -> list[str]:
    written = set(action.writes)
    return [
        field.tla_name
        for field in registry.state_fields
        if field.name not in written
    ]


def _tla_type(field: StateField) -> str:
    if isinstance(field.initial, bool):
        return "Bool"
    if isinstance(field.initial, int):
        return "Int"
    if isinstance(field.initial, str):
        return "Str"
    raise ValueError(
        f"cannot infer an Apalache type for state field {field.name!r} "
        f"with initial value {field.initial!r}"
    )


def _action_source(action: ActionSpec) -> str:
    states = ", ".join(f'"{state}"' for state in action.from_states)
    return f"lifecycle_state \\in {{{states}}}"


def _action_body(
    registry: LifecycleRegistry, action: ActionSpec
) -> list[str]:
    lines = [f"{action.tla_id} =="]
    lines.append(f"    /\\ {_action_source(action)}")
    for guard in action.guards:
        lines.append(f"    /\\ {guard.predicate.to_tla()}")
    if action.env_action:
        lines.append(f"    /\\ {action.env_action}")
    if action.failure_postcondition is not None:
        condition = action.failure_postcondition.to_tla(prime=True)
        lines.append(
            "    /\\ lifecycle_state' = IF "
            f"{condition} THEN \"{action.failure_state}\" "
            f"ELSE \"{action.to_state}\""
        )
    else:
        lines.append(f'    /\\ lifecycle_state\' = "{action.to_state}"')
    unchanged = _unchanged(registry, action)
    if unchanged:
        lines.append(f"    /\\ UNCHANGED <<{', '.join(unchanged)}>>")
    return lines


def _init_line(registry: LifecycleRegistry) -> list[str]:
    lines = ["Init =="]
    for field in registry.lifecycle_fields():
        lines.append(f"    /\\ {field.tla_name} = {_tla_value(field.initial)}")
    lines.append("    /\\ K8sInit")
    lines.append("    /\\ FsInit")
    return lines


def generate_tla(registry: LifecycleRegistry) -> str:
    """Render the generated Lifecycle module."""

    lines: list[str] = [HEADER]
    lines.append(
        "\\* Generated from the lifecycle registry. Do not edit by hand."
    )
    lines.append("\\*")
    lines.append("\\* Contract ID mapping:")
    for action in registry.actions:
        lines.append(f"\\* contract action: {action.name}")
        lines.append(f"\\* tla action: {action.tla_id}")
    for invariant in registry.invariants:
        lines.append(f"\\* contract invariant: {invariant.name}")
        lines.append(f"\\* tla invariant: {invariant.tla_id}")
    lines.append("")
    lines.append("EXTENDS Naturals, KubernetesEnv, FilesystemEnv")
    lines.append("")
    lifecycle_fields = registry.lifecycle_fields()
    lines.append("VARIABLES")
    for index, field in enumerate(lifecycle_fields):
        lines.append(f"    \\* @type: {_tla_type(field)};")
        comma = "," if index < len(lifecycle_fields) - 1 else ""
        lines.append(f"    {field.tla_name}{comma}")
    env_fields = [
        field for field in registry.state_fields if field.tla_module is not None
    ]
    if env_fields:
        lines.append("")
        lines.append(
            "\\* Environment variables declared by the hand-written modules:"
        )
        for module in ("KubernetesEnv", "FilesystemEnv"):
            names = [
                field.tla_name
                for field in registry.environment_fields(module)
            ]
            if names:
                lines.append(f"\\*   {module}: {', '.join(names)}")
    lines.append("")
    lines.append("vars == <<")
    variables = _all_variables(registry)
    for index, name in enumerate(variables):
        comma = "," if index < len(variables) - 1 else ""
        lines.append(f"    {name}{comma}")
    lines.append(">>")
    lines.append("")
    lines.extend(_init_line(registry))
    lines.append("")
    for action in registry.actions:
        lines.append(f"\\* BEGIN ACTION {action.name}")
        lines.append(f"\\* contract action: {action.name}")
        lines.append(f"\\* tla action: {action.tla_id}")
        lines.extend(_action_body(registry, action))
        lines.append(f"\\* END ACTION {action.name}")
        lines.append("")
    lines.append("Next ==")
    for index, action in enumerate(registry.actions):
        prefix = "\\/" if index == 0 else "\\/"
        lines.append(f"    {prefix} {action.tla_id}")
    lines.append("")
    lines.append("Spec == Init /\\ [][Next]_vars")
    lines.append("")
    for spec in registry.invariants:
        lines.append(f"\\* BEGIN INVARIANT {spec.name}")
        lines.append(f"\\* contract invariant: {spec.name}")
        lines.append(f"\\* tla invariant: {spec.tla_id}")
        lines.append(f"{spec.tla_id} == {spec.predicate.to_tla()}")
        lines.append(f"\\* END INVARIANT {spec.name}")
        lines.append("")
    lines.append(FOOTER)
    return "\n".join(lines) + "\n"


def generate_config(registry: LifecycleRegistry) -> str:
    """Render the TLC configuration file."""

    lines = [
        "\\* Generated from the lifecycle registry. Do not edit by hand.",
        "SPECIFICATION Spec",
    ]
    for spec in registry.invariants:
        lines.append(f"INVARIANT {spec.tla_id}")
    lines.append("CHECK_DEADLOCK FALSE")
    return "\n".join(lines) + "\n"


def render_artifacts(registry: LifecycleRegistry) -> dict[str, str]:
    return {
        "spec/Lifecycle.tla": generate_tla(registry),
        "spec/Lifecycle.cfg": generate_config(registry),
    }


def check_generated_drift(
    registry: LifecycleRegistry, output_dir: Path
) -> list[str]:
    issues: list[str] = []
    for relative, expected in render_artifacts(registry).items():
        filename = Path(relative).name
        path = output_dir / filename
        if not path.is_file():
            issues.append(f"{relative} is missing")
            continue
        actual = path.read_text(encoding="utf-8")
        if actual != expected:
            issues.append(
                f"{relative} has drifted from the registry; regenerate it"
            )
    return issues


def write_artifacts(registry: LifecycleRegistry, output_dir: Path) -> list[Path]:
    output_dir = output_dir / "spec"
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for relative, text in render_artifacts(registry).items():
        path = output_dir.parent / relative
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="lifecycle tooling root; spec/ is written below it",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when checked-in artifacts have drifted",
    )
    args = parser.parse_args(argv)
    try:
        from lifecycle_core.example import REGISTRY
    except ModuleNotFoundError as error:
        print(
            "cannot import the example registry; install the lifecycle "
            f"tooling dependencies first. Import error: {error}",
            file=sys.stderr,
        )
        return 2

    if args.check:
        issues = check_generated_drift(REGISTRY, args.output_dir / "spec")
        for issue in issues:
            print(issue, file=sys.stderr)
        return 1 if issues else 0
    written = write_artifacts(REGISTRY, args.output_dir)
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
