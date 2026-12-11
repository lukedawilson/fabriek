"""Public conformance and lifecycle wiring for the Kubernetes provider."""

from __future__ import annotations

from fabriek.plugin import PluginConfig, run_conformance
from fabriek_kubernetes.provider import KubernetesBackendProvider
from tests.support.unit15_fake_gateway import FakeClusterGateway


def _digest(tag: str) -> str:
    return f"registry.example/{tag}@sha256:" + "a" * 64


def _config(tmp_path) -> PluginConfig:
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("clusters: []\ncontexts: []\n", encoding="utf-8")
    return PluginConfig({
        "kubeconfig": str(kubeconfig),
        "namespace": "fabriek",
        "storage_class": "standard",
        "image": _digest("step"),
        "transfer_image": _digest("transfer"),
    })


class _Factory:
    def __init__(self) -> None:
        self.gateways: list[FakeClusterGateway] = [FakeClusterGateway()]

    def create(self, credentials):
        return self.gateways[0]


def test_provider_passes_public_conformance(tmp_path):
    factory = _Factory()
    provider = KubernetesBackendProvider(client_factory=factory)
    result = run_conformance(provider, _config(tmp_path))
    assert result.passed, list(result.failures)
    assert result.plugin == "kubernetes"
    assert result.api_version == 1
    checks = {check.name: check.passed for check in result.checks}
    for name in ("registration", "version", "capabilities", "open",
                 "prepare", "execute", "execute_failure", "export", "cancel",
                 "missing_credential", "close", "log_stream"):
        assert checks.get(name) is True, (name, result.failures)


def test_open_returns_independent_sessions(tmp_path):
    factory = _Factory()
    provider = KubernetesBackendProvider(client_factory=factory)
    from fabriek.plugin import BackendOpenRequest
    config = _config(tmp_path)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    request = BackendOpenRequest(
        run_id="run-a", workspace=str(workspace), state_dir=str(tmp_path),
        config=config, metadata={})
    first = provider.open(request)
    second = provider.open(request)
    assert first is not second
    assert first.backend_name == "kubernetes"


def test_missing_credentials_hook_raises():
    import pytest
    from fabriek.plugin import BackendAuthenticationError
    provider = KubernetesBackendProvider(client_factory=_Factory())
    with pytest.raises(BackendAuthenticationError):
        provider.conformance_missing_credential()


def test_public_export_report_has_exactly_exported_and_detail():
    from dataclasses import fields

    from fabriek.plugin import ExportReport

    assert [field.name for field in fields(ExportReport)] == [
        "exported", "detail"]


def test_local_apply_report_is_not_public():
    import fabriek.plugin as plugin

    assert not hasattr(plugin, "ExportApplyReport")
