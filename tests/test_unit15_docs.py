"""Operator documentation covers the documented surface."""

from __future__ import annotations

from pathlib import Path

_PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "fabriek-kubernetes"
_README = _PLUGIN / "README.md"
_CONCURRENCY = _PLUGIN / "CONCURRENCY.md"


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
    for needle in ("no local deletion reconciliation", "Plan 100",
                   "state directory", "`.git` at any depth", "no-follow",
                   "v4", "transfer_ready_timeout_seconds", "binary"):
        assert needle in text, needle


def test_concurrency_documents_export_fences_and_no_new_lock():
    text = _CONCURRENCY.read_text(encoding="utf-8")
    for needle in ("preflight", "export_completed", "deletion reconciliation",
                   "plan 100", "No new lock"):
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
