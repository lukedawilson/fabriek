"""Settings validation and credential handling."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendConfigurationError, PluginConfig
from fabriek_kubernetes.credentials import ClusterCredentials, CredentialResolver
from fabriek_kubernetes.settings import (SettingsResolver,
                                         validate_workspace_size)

_IMAGE = "registry.example/step@sha256:" + "a" * 64
_TRANSFER = "registry.example/transfer@sha256:" + "b" * 64


def _base(**overrides):
    data = {
        "kubeconfig": "/tmp/does-not-matter",
        "namespace": "fabriek",
        "storage_class": "standard",
        "image": _IMAGE,
        "transfer_image": _TRANSFER,
    }
    data.update(overrides)
    return PluginConfig(data)


def test_valid_config_resolves():
    settings = SettingsResolver().resolve(_base())
    assert settings.namespace == "fabriek"
    assert settings.storage_class == "standard"
    assert settings.image == _IMAGE
    assert settings.workspace_mount_path == "/workspace"
    assert settings.timeouts.job_seconds == 3600.0


def test_unknown_key_rejected():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(run_scope="x"))


def test_duplicate_kubeconfig_sources_rejected():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(kubeconfig_content="clusters: []"))


def test_missing_kubeconfig_source_rejected():
    config = PluginConfig({
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _TRANSFER})
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(config)


def test_unpinned_image_rejected():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(image="registry.example/step:latest"))


def test_invalid_namespace_rejected():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(namespace="Bad_Namespace"))


def test_workspace_size_parsing():
    assert validate_workspace_size("1Gi") == 1024 ** 3
    assert validate_workspace_size("500Mi") == 500 * 1024 ** 2
    with pytest.raises(BackendConfigurationError):
        validate_workspace_size("lots")


def test_credentials_repr_is_redacted(tmp_path):
    creds = ClusterCredentials(kubeconfig_path=str(tmp_path / "kc"),
                               kubeconfig_content="clusters: secret-body",
                               namespace="fabriek")
    text = repr(creds)
    assert "secret-body" not in text
    assert "redacted" in text


def test_missing_kubeconfig_file_raises(tmp_path):
    config = _base(kubeconfig=str(tmp_path / "missing"))
    settings = SettingsResolver().resolve(config)
    resolver = CredentialResolver(client_factory=_NoopFactory())
    with pytest.raises(Exception) as exc:
        resolver.resolve(settings)
    assert "unreadable" in str(exc.value)


def test_no_environment_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("KUBECONFIG", str(tmp_path / "from-env"))
    config = PluginConfig({
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _TRANSFER})
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(config)


class _NoopFactory:
    def create(self, credentials):
        return object()


def test_workspace_retention_defaults_to_delete_and_accepts_keep():
    settings = SettingsResolver().resolve(_base())
    assert settings.workspace_retention == "delete"
    kept = SettingsResolver().resolve(_base(workspace_retention="keep"))
    assert kept.workspace_retention == "keep"
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(workspace_retention="forever"))


def test_commit_archive_must_be_boolean():
    resolved = SettingsResolver().resolve(_base(commit_archive=True))
    assert resolved.commit_archive is True
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(commit_archive="yes"))


def test_operator_labels_are_validated():
    resolved = SettingsResolver().resolve(_base(labels={"team": "platform"}))
    assert dict(resolved.labels) == {"team": "platform"}
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(labels={"team": ""}))
