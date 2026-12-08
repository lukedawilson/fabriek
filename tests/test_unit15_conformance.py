"""Unit-15: the public conformance seam against the Kubernetes provider."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import PluginConfig, run_conformance  # noqa: E402
from fabriek_kubernetes.provider import KubernetesBackendProvider  # noqa: E402

from unit15_fake_gateway import FakeClusterGateway, fake_client_factory  # noqa: E402

_IMAGE = "ghcr.io/example/step@sha256:" + "a" * 64
_TRANSFER = "ghcr.io/example/transfer@sha256:" + "b" * 64


@pytest.fixture
def config(tmp_path):
    kubeconfig = tmp_path / "config"
    kubeconfig.write_text("apiVersion: v1\n")
    return {
        "kubeconfig": str(kubeconfig),
        "namespace": "fabriek",
        "storage_class": "standard",
        "image": _IMAGE,
        "transfer_image": _TRANSFER,
    }


def test_provider_passes_the_public_conformance_seam(config):
    gateway = FakeClusterGateway()
    provider = KubernetesBackendProvider(client_factory=fake_client_factory(gateway))
    result = run_conformance(provider, PluginConfig(config))
    assert result.passed, result.failures
    assert result.plugin == "kubernetes"


def test_missing_credential_hook_raises_authentication_error(config):
    from fabriek.plugin import BackendAuthenticationError

    provider = KubernetesBackendProvider(
        client_factory=fake_client_factory(FakeClusterGateway()))
    with pytest.raises(BackendAuthenticationError):
        provider.conformance_missing_credential()


def test_api_timeout_setting_reaches_the_client_factory(config):
    gateway = FakeClusterGateway()
    config = dict(config, timeouts={"api_seconds": 12})
    provider = KubernetesBackendProvider(
        client_factory=fake_client_factory(gateway))
    from fabriek.plugin import BackendOpenRequest

    provider.open(BackendOpenRequest(
        run_id="run", workspace="/workspace", state_dir="/state",
        config=PluginConfig(config)))
    assert gateway.request_timeout == 12
