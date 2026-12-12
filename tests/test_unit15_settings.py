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


def _profiles(targets):
    return {"work": {"targets": list(targets)}}


def test_settings_hash_changes_when_an_egress_profile_target_is_added():
    base = SettingsResolver().resolve(_base(egress_profiles=_profiles(
        ["a.example.com"])))
    changed = SettingsResolver().resolve(_base(egress_profiles=_profiles(
        ["a.example.com", "b.example.com"])))
    assert base.settings_hash() != changed.settings_hash()


def test_settings_hash_is_stable_for_an_unchanged_config():
    first = SettingsResolver().resolve(_base(egress_profiles=_profiles(
        ["a.example.com"])))
    second = SettingsResolver().resolve(_base(egress_profiles=_profiles(
        ["a.example.com"])))
    assert first.settings_hash() == second.settings_hash()


def test_settings_hash_includes_proxy_image_and_port():
    base = SettingsResolver().resolve(_base(egress_profiles=_profiles(
        ["a.example.com"])))
    image = SettingsResolver().resolve(_base(
        egress_profiles=_profiles(["a.example.com"]), proxy_image=_IMAGE))
    port = SettingsResolver().resolve(_base(
        egress_profiles=_profiles(["a.example.com"]), proxy_port=9999))
    assert len({base.settings_hash(), image.settings_hash(),
                port.settings_hash()}) == 3


def test_settings_hash_is_stable_across_mapping_order():
    left = SettingsResolver().resolve(_base(egress_profiles={
        "work": {"targets": ["a.example.com"]},
        "other": {"targets": ["b.example.com"]}}))
    right = SettingsResolver().resolve(_base(egress_profiles={
        "other": {"targets": ["b.example.com"]},
        "work": {"targets": ["a.example.com"]}}))
    assert left.settings_hash() == right.settings_hash()


def test_transfer_ready_timeout_defaults_to_120():
    settings = SettingsResolver().resolve(_base())
    assert settings.timeouts.transfer_ready_seconds == 120.0


def test_transfer_ready_timeout_accepts_an_override():
    settings = SettingsResolver().resolve(
        _base(transfer_ready_timeout_seconds=5))
    assert settings.timeouts.transfer_ready_seconds == 5.0


def test_transfer_ready_timeout_rejects_invalid_values():
    for value in (0, -1, "soon"):
        with pytest.raises(BackendConfigurationError):
            SettingsResolver().resolve(
                _base(transfer_ready_timeout_seconds=value))


def _profile_with_image(image=None):
    profile = {"targets": ["a.example.com"]}
    if image is not None:
        profile["proxy_image"] = image
    return {"work": profile}


def test_settings_hash_includes_a_per_profile_proxy_image_only_when_set():
    plain = SettingsResolver().resolve(_base(
        egress_profiles=_profile_with_image()))
    overridden = SettingsResolver().resolve(_base(
        egress_profiles=_profile_with_image(_IMAGE)))
    assert plain.settings_hash() != overridden.settings_hash()


def test_settings_hash_is_stable_for_an_unchanged_per_profile_image():
    first = SettingsResolver().resolve(_base(
        egress_profiles=_profile_with_image(_IMAGE)))
    second = SettingsResolver().resolve(_base(
        egress_profiles=_profile_with_image(_IMAGE)))
    assert first.settings_hash() == second.settings_hash()


def test_changing_a_per_profile_image_changes_the_hash():
    first = SettingsResolver().resolve(_base(
        egress_profiles=_profile_with_image(_IMAGE)))
    second = SettingsResolver().resolve(_base(
        egress_profiles=_profile_with_image(_TRANSFER)))
    assert first.settings_hash() != second.settings_hash()


def test_top_level_proxy_image_changes_a_deny_run_hash():
    plain = SettingsResolver().resolve(_base(
        egress_profile="deny", egress_profiles={}))
    with_image = SettingsResolver().resolve(_base(
        egress_profile="deny", egress_profiles={}, proxy_image=_IMAGE))
    assert plain.settings_hash() != with_image.settings_hash()


def test_proxy_ready_timeout_defaults_and_accepts_an_override():
    assert SettingsResolver().resolve(_base()).proxy_ready_timeout_seconds \
        == 120.0
    assert SettingsResolver().resolve(
        _base(proxy_ready_timeout_seconds=5)
    ).proxy_ready_timeout_seconds == 5.0
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_base(proxy_ready_timeout_seconds=0))
