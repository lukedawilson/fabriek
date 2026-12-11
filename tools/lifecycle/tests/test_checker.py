"""Contract checker tests, including the import guard."""

from pathlib import Path

import pytest

from lifecycle_core.checker import (
    ContractIssue,
    check_contract,
    scan_destructive_imports,
)
from lifecycle_core.example import REGISTRY
from lifecycle_core.import_guard import (
    DestructiveCallBlocked,
    protect_callable,
)
from lifecycle_core.spec import (
    EffectSpec,
    FaultSpec,
    LifecycleRegistry,
    StateField,
    action,
    invariant,
)
from lifecycle_core.tla_generator import generate_tla

LIFECYCLE_ROOT = Path(__file__).resolve().parents[1]


def test_real_registry_passes_the_contract_checker():
    issues = check_contract(
        REGISTRY,
        repo_root=LIFECYCLE_ROOT,
        lifecycle_root=LIFECYCLE_ROOT,
    )
    assert issues == [], "\n".join(str(issue) for issue in issues)


def _bad_registry():
    registry = LifecycleRegistry()
    registry.add_state_field(StateField("lifecycle_state", initial="Empty"))
    registry.add_state_field(StateField("writers", initial=0))
    registry.add_fault(FaultSpec("delete_failed", "delete fails", "delete"))

    @action(
        registry,
        name="Destroy",
        from_states=("Empty",),
        to_state="Empty",
        guards={},
        effects=(EffectSpec("delete_thing", destructive=True),),
        durable_fields=(),
        faults=(),
        tests=(),
    )
    def destroy(state):
        return None

    @invariant(
        registry,
        name="MaybeSingleWriter",
        expr="state.writers <= 1",
        scope="claim",
        message="maybe one writer",
        durable_fields=(),
        faults=(),
        tests=(),
    )
    def maybe_single_writer(state):
        return state.writers <= 1

    registry.finalize()
    return registry


def test_checker_reports_every_missing_contract_piece():
    registry = _bad_registry()
    empty_tla = "---- MODULE Lifecycle ----\n====\n"
    issues = check_contract(
        registry,
        repo_root=LIFECYCLE_ROOT,
        lifecycle_root=LIFECYCLE_ROOT,
        tla_text=empty_tla,
        generated_tla=empty_tla,
    )
    codes = {issue.code for issue in issues}
    assert "action.missing_guards" in codes
    assert "action.missing_durable_fields" in codes
    assert "action.missing_faults" in codes
    assert "action.missing_tests" in codes
    assert "action.missing_tla" in codes
    assert "action.destructive_without_fault" in codes
    assert "invariant.missing_durable_fields" in codes
    assert "invariant.missing_faults" in codes
    assert "invariant.missing_tests" in codes
    assert "invariant.missing_tla" in codes


def test_checker_reports_missing_named_tests():
    registry = _bad_registry()
    action_spec = registry.action("Destroy")
    from dataclasses import replace

    broken = replace(action_spec, tests=("test_that_does_not_exist",))
    registry._actions = (broken,)
    empty_tla = "---- MODULE Lifecycle ----\n====\n"
    issues = check_contract(
        registry,
        repo_root=LIFECYCLE_ROOT,
        lifecycle_root=LIFECYCLE_ROOT,
        tla_text=empty_tla,
        generated_tla=empty_tla,
    )
    assert any(
        issue.code == "action.missing_test" for issue in issues
    ), issues


def test_checker_reports_generated_tla_drift():
    issues = check_contract(
        REGISTRY,
        repo_root=LIFECYCLE_ROOT,
        lifecycle_root=LIFECYCLE_ROOT,
        tla_text="---- MODULE Lifecycle ----\n====\n",
        generated_tla=generate_tla(REGISTRY),
    )
    assert any(issue.code == "generated_tla.drift" for issue in issues)


def test_static_import_scan_finds_destructive_calls_outside_lifecycle(tmp_path):
    allowed = tmp_path / "tools" / "lifecycle"
    allowed.mkdir(parents=True)
    (allowed / "ok.py").write_text(
        "from kubernetes import client\n", encoding="utf-8"
    )
    outside = tmp_path / "src"
    outside.mkdir()
    (outside / "bad.py").write_text(
        "from kubernetes import client\n", encoding="utf-8"
    )
    findings = scan_destructive_imports(
        tmp_path, allow_root=allowed
    )
    assert len(findings) == 1
    assert str(outside / "bad.py") in findings[0].path
    assert "kubernetes" in findings[0].pattern


def test_static_import_scan_ignores_unrelated_imports(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ok.py").write_text(
        "import json\n", encoding="utf-8"
    )
    assert scan_destructive_imports(
        tmp_path, allow_root=tmp_path / "lifecycle"
    ) == []


def test_runtime_import_guard_blocks_callers_outside_lifecycle(tmp_path):
    allowed = tmp_path / "tools" / "lifecycle"
    allowed.mkdir(parents=True)

    def destroy_resource():
        return "deleted"

    guarded = protect_callable(destroy_resource, allow_root=allowed)
    with pytest.raises(DestructiveCallBlocked) as excinfo:
        guarded()
    assert "outside the lifecycle folder" in str(excinfo.value)


def test_runtime_import_guard_allows_callers_inside_lifecycle(tmp_path):
    allowed = tmp_path / "tools" / "lifecycle"
    allowed.mkdir(parents=True)
    caller = allowed / "caller.py"

    def destroy_resource():
        return "deleted"

    guarded = protect_callable(destroy_resource, allow_root=allowed)
    namespace = {"guarded": guarded, "result": None}
    exec(compile("result = guarded()", str(caller), "exec"), namespace)
    assert namespace["result"] == "deleted"


def test_contract_issue_is_readable():
    issue = ContractIssue("x.y", "subject", "message")
    assert issue.code == "x.y"
    assert "subject" in str(issue)
    assert "message" in str(issue)
