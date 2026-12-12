"""Operator documentation covers the documented surface."""

from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PLUGIN = _ROOT / "plugins" / "fabriek-kubernetes"
_README = _PLUGIN / "README.md"
_CONCURRENCY = _PLUGIN / "CONCURRENCY.md"
_BUSINESS_RULES = (_ROOT / "aidlc-docs" / "construction" / "unit-15" /
                   "functional-design" / "business-rules.md")


def _text() -> str:
    return _README.read_text(encoding="utf-8")


def test_documents_extension_and_backend_config():
    text = _text()
    assert "fabriek_kubernetes.extension:KubernetesExtension" in text
    for key in ("kubeconfig", "kubeconfig_content", "namespace",
                "storage_class", "image", "transfer_image", "workspace_size",
                "egress_profile", "labels"):
        assert key in text, key


def test_documents_concurrency_and_recovery():
    text = _text()
    assert "checkpoint thread ID" in text
    assert "local workspace guard" in text
    assert "Lease" in text
    assert "run-reference ConfigMap" in text
    assert "Reset" in text
    assert "Extraction checklist" in text


def test_documents_version_support():
    text = _text()
    assert "Fabriek 2.x" in text
    assert "public plugin API major 1" in text


def test_documents_concurrency_model():
    text = _CONCURRENCY.read_text(encoding="utf-8")
    for needle in ("LeaseGuard", "RunReferenceStore", "profileGeneration",
                   "RunSupervisor", "local workspace guard",
                   "unexported", "resourceVersion"):
        assert needle in text, needle


def test_documents_export_and_transfer_safety():
    text = _text()
    for needle in ("local deletion reconciliation", "seed baseline",
                   "state directory", "`.git` at any depth", "no-follow",
                   "v4", "transfer_ready_timeout_seconds", "binary"):
        assert needle in text, needle


def test_documents_the_deletion_reconciliation_rules():
    text = _text()
    for needle in (
            "Local deletion reconciliation",
            "baselines/<sha256(run)>/<sha256(session)>.json",
            "same state directory",
            "GNU tar",
            "WSL2",
            "before deploying this version",
            "no one-time baseline adoption",
            "at most 64 candidate paths",
            "follows a symlink"):
        assert needle in text, needle


def test_concurrency_documents_export_fences_and_no_new_lock():
    text = _CONCURRENCY.read_text(encoding="utf-8")
    for needle in ("preflight", "export_completed",
                   "Local deletion reconciliation", "64-path deletion chunk",
                   "No new lock", "Window 1", "Window 2",
                   "LocalDeletion.tla"):
        assert needle in text, needle


def test_documents_the_egress_proxy_contract_and_upgrade_note():
    text = _text()
    for needle in (
            "proxy_image",
            "python3 -m fabriek.core.execution.egress_proxy",
            "policy.json",
            "One `image_pull_secrets` list covers the step, transfer, and "
            "proxy images",
            "proxy_ready_timeout_seconds",
            "Export or abandon every preserved run",
            "Reset is not a recovery path"):
        assert needle in text, needle


def test_concurrency_documents_prune_authority():
    text = _CONCURRENCY.read_text(encoding="utf-8")
    for needle in ("unfinished Job", "fabriek.io/run",
                   "ConfigMap, Service, Deployment", "404",
                   "no per-profile"):
        assert needle in text, needle


def test_committed_local_deletion_tla_model():
    model = (_PLUGIN.parents[1] / "tests" / "tla" / "LocalDeletion.tla")
    config = model.with_suffix(".cfg")
    text = model.read_text(encoding="utf-8")
    for needle in ("MODULE LocalDeletion", "AtMostOneRunHolder",
                   "NoDeleteWithoutObservedFence",
                   "NoDeleteWithoutSeededObservation",
                   "NoSuccessAfterActualLeaseLoss", "fenced", "observed",
                   "deletedBy", "CompleteExport", "Delete"):
        assert needle in text, needle
    cfg = config.read_text(encoding="utf-8")
    assert "SPECIFICATION Spec" in cfg
    assert "CHECK_DEADLOCK FALSE" in cfg

def test_business_rules_define_local_deletion():
    text = _BUSINESS_RULES.read_text(encoding="utf-8")
    assert "**BR-WS-19**" in text
    for needle in (
            "Local export deletion is limited to a complete durable seed",
            "a validated remote inventory, and unchanged seeded files.",
            "never recurses and never follows a",
            "64-path chunk"):
        assert needle in text, needle
