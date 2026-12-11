"""CI gate: bind every lifecycle declaration to code, tests, and TLA+."""

from __future__ import annotations

import argparse
import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from lifecycle_core.import_guard import (
    ImportFinding,
    scan_destructive_imports,
)
from lifecycle_core.spec import ActionSpec, InvariantSpec, LifecycleRegistry
from lifecycle_core.tla_generator import generate_tla


@dataclass(frozen=True)
class ContractIssue:
    code: str
    subject: str
    message: str

    def __str__(self) -> str:
        return f"{self.code}: {self.subject}: {self.message}"


_OPERATOR = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*==")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _test_names(test_dir: Path) -> set[str]:
    names: set[str] = set()
    if not test_dir.is_dir():
        return names
    for path in sorted(test_dir.rglob("test_*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as error:
            raise RuntimeError(
                f"cannot parse test file {path}: {error}"
            ) from error
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                names.add(node.name)
    return names


def _tla_operators(text: str) -> set[str]:
    operators: set[str] = set()
    for line in text.splitlines():
        match = _OPERATOR.match(line)
        if match:
            operators.add(match.group(1))
    return operators


def _tla_variables(text: str) -> set[str]:
    names: set[str] = set()
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith("VARIABLES"):
            chunk = stripped[len("VARIABLES"):]
            next_index = index + 1
            while next_index < len(lines):
                candidate = lines[next_index].strip()
                if not candidate or "==" in candidate:
                    break
                if candidate.startswith("\\*"):
                    next_index += 1
                    continue
                chunk += " " + candidate
                next_index += 1
            names.update(_IDENTIFIER.findall(chunk))
            index = next_index
            continue
        index += 1
    return names


def _env_tla_text(lifecycle_root: Path) -> str:
    texts: list[str] = []
    for name in ("KubernetesEnv.tla", "FilesystemEnv.tla"):
        path = lifecycle_root / "spec" / name
        if path.is_file():
            texts.append(path.read_text(encoding="utf-8"))
    return "\n".join(texts)


def _check_action(
    action: ActionSpec,
    *,
    operators: set[str],
    tests: set[str],
    issues: list[ContractIssue],
) -> None:
    subject = f"action {action.name}"
    if action.handler is None:
        issues.append(
            ContractIssue(
                "action.missing_handler", subject, "no code handler registered"
            )
        )
    if not action.guards:
        issues.append(
            ContractIssue("action.missing_guards", subject, "no code guard")
        )
    if not action.effects:
        issues.append(
            ContractIssue("action.missing_effects", subject, "no declared effect")
        )
    if not action.durable_fields:
        issues.append(
            ContractIssue(
                "action.missing_durable_fields",
                subject,
                "no durable ledger field",
            )
        )
    if not action.faults:
        issues.append(
            ContractIssue(
                "action.missing_faults", subject, "no fault hook"
            )
        )
    if action.destructive and not action.faults:
        issues.append(
            ContractIssue(
                "action.destructive_without_fault",
                subject,
                "destructive effect has no fault hook",
            )
        )
    if not action.tests:
        issues.append(
            ContractIssue(
                "action.missing_tests", subject, "no negative test named"
            )
        )
    for test in action.tests:
        if test not in tests:
            issues.append(
                ContractIssue(
                    "action.missing_test",
                    subject,
                    f"named test {test!r} was not found under tests/",
                )
            )
    if not action.tla_id or action.tla_id not in operators:
        issues.append(
            ContractIssue(
                "action.missing_tla",
                subject,
                f"no TLA+ action named {action.tla_id!r}",
            )
        )
    if action.env_action is None:
        issues.append(
            ContractIssue(
                "action.missing_env_effect",
                subject,
                "no hand-written environment effect",
            )
        )


def _check_invariant(
    spec: InvariantSpec,
    *,
    operators: set[str],
    tests: set[str],
    issues: list[ContractIssue],
) -> None:
    subject = f"invariant {spec.name}"
    if spec.predicate is None:
        issues.append(
            ContractIssue(
                "invariant.missing_predicate",
                subject,
                "no compiled Python predicate",
            )
        )
    if not spec.durable_fields:
        issues.append(
            ContractIssue(
                "invariant.missing_durable_fields",
                subject,
                "no durable ledger field",
            )
        )
    if not spec.faults:
        issues.append(
            ContractIssue(
                "invariant.missing_faults", subject, "no fault hook"
            )
        )
    if not spec.tests:
        issues.append(
            ContractIssue(
                "invariant.missing_tests", subject, "no negative test named"
            )
        )
    for test in spec.tests:
        if test not in tests:
            issues.append(
                ContractIssue(
                    "invariant.missing_test",
                    subject,
                    f"named test {test!r} was not found under tests/",
                )
            )
    if not spec.tla_id or spec.tla_id not in operators:
        issues.append(
            ContractIssue(
                "invariant.missing_tla",
                subject,
                f"no TLA+ invariant named {spec.tla_id!r}",
            )
        )


def _check_state_fields(
    registry: LifecycleRegistry,
    *,
    variables: set[str],
    issues: list[ContractIssue],
) -> None:
    for field in registry.state_fields:
        subject = f"state field {field.name}"
        if not field.durable and not field.transient_reason:
            issues.append(
                ContractIssue(
                    "state_field.not_durable_or_transient",
                    subject,
                    "field is neither durable nor explicitly transient",
                )
            )
        if field.tla_name not in variables:
            issues.append(
                ContractIssue(
                    "state_field.missing_from_tla",
                    subject,
                    f"TLA+ variable {field.tla_name!r} is not declared",
                )
            )


def _check_fault_hooks(
    registry: LifecycleRegistry, gateway: object, issues: list[ContractIssue]
) -> None:
    for fault in registry.faults:
        if not hasattr(gateway, fault.gateway_method):
            issues.append(
                ContractIssue(
                    "fault.missing_gateway_method",
                    f"fault {fault.name}",
                    f"fake gateway has no method {fault.gateway_method!r}",
                )
            )


def _import_issues(
    findings: list[ImportFinding],
) -> list[ContractIssue]:
    return [
        ContractIssue(
            "import_guard.destructive_import",
            f"{finding.path}:{finding.line}",
            f"destructive call pattern {finding.pattern!r} outside lifecycle/",
        )
        for finding in findings
    ]


def check_contract(
    registry: LifecycleRegistry,
    *,
    repo_root: Path,
    lifecycle_root: Path,
    tla_text: str | None = None,
    generated_tla: str | None = None,
    scan_imports: bool = True,
    gateway: object | None = None,
) -> list[ContractIssue]:
    """Return every contract violation. An empty list is a passing gate."""

    issues: list[ContractIssue] = []
    generated = (
        generated_tla if generated_tla is not None else generate_tla(registry)
    )
    spec_path = lifecycle_root / "spec" / "Lifecycle.tla"
    if tla_text is not None:
        actual = tla_text
    elif spec_path.is_file():
        actual = spec_path.read_text(encoding="utf-8")
    else:
        actual = ""
        issues.append(
            ContractIssue(
                "generated_tla.missing",
                str(spec_path),
                "generated Lifecycle.tla is missing",
            )
        )
    if generated != actual:
        issues.append(
            ContractIssue(
                "generated_tla.drift",
                str(spec_path),
                "checked-in Lifecycle.tla differs from the registry; "
                "run tools/generate_lifecycle_tla.py",
            )
        )
    operators = _tla_operators(actual)
    variables = _tla_variables(actual) | _tla_variables(
        _env_tla_text(lifecycle_root)
    )
    tests = _test_names(lifecycle_root / "tests")
    for action in registry.actions:
        _check_action(
            action, operators=operators, tests=tests, issues=issues
        )
    for spec in registry.invariants:
        _check_invariant(
            spec, operators=operators, tests=tests, issues=issues
        )
    _check_state_fields(registry, variables=variables, issues=issues)
    if gateway is None:
        from lifecycle_core.faults import FaultInjectingGateway

        gateway = FaultInjectingGateway()
    _check_fault_hooks(registry, gateway, issues)
    if scan_imports:
        findings = scan_destructive_imports(
            repo_root, allow_root=lifecycle_root
        )
        issues.extend(_import_issues(findings))
    return issues


def main(argv: list[str] | None = None) -> int:
    lifecycle_root = Path(__file__).resolve().parents[1]
    repo_root = lifecycle_root.parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=repo_root,
        help="repository root scanned by the destructive import guard",
    )
    parser.add_argument(
        "--lifecycle-root",
        type=Path,
        default=lifecycle_root,
        help="the self-contained tools/lifecycle folder",
    )
    parser.add_argument(
        "--no-import-scan",
        action="store_true",
        help="skip the repository-wide destructive import scan",
    )
    args = parser.parse_args(argv)
    try:
        from lifecycle_core.example import REGISTRY
    except ModuleNotFoundError as error:
        print(
            "cannot import the example registry; install the lifecycle "
            "tooling dependencies first (icontract, deal, hypothesis, "
            f"transitions, crosshair-tool). Import error: {error}",
            file=sys.stderr,
        )
        return 2

    issues = check_contract(
        REGISTRY,
        repo_root=args.repo_root,
        lifecycle_root=args.lifecycle_root,
        scan_imports=not args.no_import_scan,
    )
    if issues:
        for issue in issues:
            print(issue, file=sys.stderr)
        print(
            f"lifecycle contract check failed: {len(issues)} issue(s)",
            file=sys.stderr,
        )
        return 1
    print(
        "lifecycle contract check passed: "
        f"{len(REGISTRY.actions)} actions, "
        f"{len(REGISTRY.invariants)} invariants, "
        f"{len(REGISTRY.state_fields)} state fields"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
