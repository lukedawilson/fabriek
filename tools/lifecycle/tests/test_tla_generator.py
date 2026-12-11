"""Generated Lifecycle.tla and hand-written environment module tests."""

from pathlib import Path

from lifecycle_core.example import REGISTRY
from lifecycle_core.tla_generator import (
    check_generated_drift,
    generate_config,
    generate_tla,
    render_artifacts,
)

LIFECYCLE_ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = LIFECYCLE_ROOT / "spec"


def test_generated_module_has_variables_actions_invariants_next_and_spec():
    text = generate_tla(REGISTRY)
    assert text.startswith("---- MODULE Lifecycle ----")
    assert "EXTENDS Naturals, KubernetesEnv, FilesystemEnv" in text
    assert "VARIABLES" in text
    assert "@type: Str;" in text
    assert "@type: Int;" in text
    assert "lifecycle_state" in text
    assert "expected_entries" in text
    assert "vars == <<" in text
    for spec in REGISTRY.actions:
        assert f"{spec.tla_id} ==" in text
    for spec in REGISTRY.invariants:
        assert f"{spec.tla_id} ==" in text
    assert "Next ==\n" in text
    assert "Spec == Init /\\ [][Next]_vars" in text
    assert "K8sCreateJobEffect" in text
    assert "FsExportEffect(expected_entries)" in text
    assert "UNCHANGED <<" in text
    assert text.rstrip().endswith("====")


def test_generated_contract_mapping_comments_are_present():
    text = generate_tla(REGISTRY)
    for spec in REGISTRY.actions:
        assert f"\\* contract action: {spec.name}" in text
        assert f"\\* tla action: {spec.tla_id}" in text
    for spec in REGISTRY.invariants:
        assert f"\\* contract invariant: {spec.name}" in text
        assert f"\\* tla invariant: {spec.tla_id}" in text


def test_failure_postcondition_generates_a_conditional_transition():
    text = generate_tla(REGISTRY)
    export = REGISTRY.action("Export")
    assert export.failure_state == "Quarantined"
    assert export.failure_postcondition is not None
    assert (
        'lifecycle_state\' = IF (archive_complete\' = 0) '
        'THEN "Quarantined" ELSE "Exported"'
    ) in text


def test_generated_configuration_lists_every_invariant():
    config = generate_config(REGISTRY)
    assert "SPECIFICATION Spec" in config
    for spec in REGISTRY.invariants:
        assert spec.tla_id in config
    assert "CHECK_DEADLOCK FALSE" in config


def test_render_artifacts_has_stable_paths():
    artifacts = render_artifacts(REGISTRY)
    assert set(artifacts) == {
        "spec/Lifecycle.tla",
        "spec/Lifecycle.cfg",
    }
    assert artifacts["spec/Lifecycle.tla"] == generate_tla(REGISTRY)
    assert artifacts["spec/Lifecycle.cfg"] == generate_config(REGISTRY)


def test_generation_is_deterministic():
    assert generate_tla(REGISTRY) == generate_tla(REGISTRY)


def test_checked_in_generated_files_have_no_drift():
    issues = check_generated_drift(REGISTRY, SPEC_DIR)
    assert issues == []


def test_hand_written_kubernetes_environment_models_failures():
    text = (SPEC_DIR / "KubernetesEnv.tla").read_text(encoding="utf-8")
    assert text.startswith("---- MODULE KubernetesEnv ----")
    for marker in (
        "CreateOutcomes",
        '"success"',
        '"failed"',
        '"unknown"',
        "K8sCreateJobEffect",
        "K8sDeleteJobEffect",
        "K8sDeletePodEffect",
        "K8sDeleteClaimEffect",
        "K8sDeletePolicyEffect",
        "PVCUIDs",
        "MetadataStatuses",
        "DNSAnswerCounts",
        "lease_held",
        "PodLingers",
    ):
        assert marker in text, marker


def test_hand_written_filesystem_environment_models_failures():
    text = (SPEC_DIR / "FilesystemEnv.tla").read_text(encoding="utf-8")
    assert text.startswith("---- MODULE FilesystemEnv ----")
    for marker in (
        "ArchiveOutcomes",
        '"complete"',
        '"partial"',
        "FsExportEffect",
        "archive_metadata_status",
        "archive_entries",
        "expected_entries",
    ):
        assert marker in text, marker


def test_generated_tla_has_no_non_ascii_characters():
    text = generate_tla(REGISTRY)
    text.encode("ascii")
    assert "\u2014" not in text
