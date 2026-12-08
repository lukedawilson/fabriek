"""Unit-15: documentation covers installation, configuration, and versions."""

from __future__ import annotations

from pathlib import Path

README = (Path(__file__).resolve().parents[1] / "plugins"
          / "fabriek-kubernetes" / "README.md").read_text("utf-8")


def test_required_sections_and_extension_ref():
    for heading in ("## Installation", "## Registration", "## backend_config",
                    "## Cluster prerequisites", "## Storage and workspace size",
                    "## Egress profiles", "## Cleanup and abandonment",
                    "## Troubleshooting", "## Trust boundary",
                    "## Supported version matrix", "## Extraction checklist"):
        assert heading in README
    assert "fabriek_kubernetes.extension:KubernetesExtension" in README


def test_backend_config_keys_are_documented():
    for key in ("kubeconfig", "namespace", "storage_class", "image",
                "transfer_image", "egress_profile", "workspace_size",
                "commit_archive", "run_scope"):
        assert key in README


def test_supported_version_matrix_is_published():
    assert "public plugin api" in README.lower()
    assert "2.x" in README


def test_readme_declares_proxy_image_and_the_image_contract():
    assert "proxy_image" in README
    assert "/bin/sh" in README
    assert "python3" in README
    assert "fabriek.core.execution.egress_proxy" in README


def test_readme_documents_abandonment_and_dns_residual():
    assert "ordered teardown" in README
    assert "preserves the PVC" in README
    assert "DNS exfiltration" in README
    assert "residual risk" in README
