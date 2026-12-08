"""Unit-15: credential resolution and redaction."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendAuthenticationError

from fabriek_kubernetes.credentials import (
    ClusterCredentials,
    CredentialResolver,
)
from fabriek_kubernetes.settings import KubernetesSettings


def _settings(**overrides):
    base = dict(
        kubeconfig_path=None, kubeconfig_content=None, namespace="fabriek",
        service_account="runner", image="step@sha256:" + "a" * 64,
        transfer_image="transfer@sha256:" + "b" * 64,
        storage_class="standard")
    base.update(overrides)
    return KubernetesSettings(**base)


class _Factory:
    def __init__(self):
        self.received = None
        self.request_timeout = None

    def create(self, credentials, *, request_timeout=None):
        self.received = credentials
        self.request_timeout = request_timeout
        return object()


def test_path_source_resolves(tmp_path):
    kubeconfig = tmp_path / "config"
    kubeconfig.write_text("apiVersion: v1\n")
    factory = _Factory()
    gateway = CredentialResolver(factory).resolve(
        _settings(kubeconfig_path=str(kubeconfig)))
    assert gateway is not None
    assert factory.received.kubeconfig_path == str(kubeconfig)


def test_inline_content_source_resolves():
    factory = _Factory()
    CredentialResolver(factory).resolve(
        _settings(kubeconfig_content="apiVersion: v1\n"))
    assert factory.received.kubeconfig_content.startswith("apiVersion")


def test_missing_file_raises_authentication_error(tmp_path):
    with pytest.raises(BackendAuthenticationError):
        CredentialResolver(_Factory()).resolve(
            _settings(kubeconfig_path=str(tmp_path / "absent")))


def test_inline_content_does_not_read_the_environment(monkeypatch):
    monkeypatch.setenv("KUBECONFIG", "/somewhere/else")
    factory = _Factory()
    CredentialResolver(factory).resolve(
        _settings(kubeconfig_content="apiVersion: v1\n"))
    assert factory.received.kubeconfig_path is None


def test_credentials_repr_is_redacted():
    credentials = ClusterCredentials(
        kubeconfig_content="secret-token-material", context="ctx",
        namespace="fabriek")
    text = repr(credentials)
    assert "secret-token-material" not in text
    assert "set" in text
