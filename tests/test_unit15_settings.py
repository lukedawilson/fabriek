"""Unit-15: closed backend_config validation."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendConfigurationError, PluginConfig

from fabriek_kubernetes.settings import SettingsResolver, format_size, parse_size


def _config(**overrides):
    base = {
        "kubeconfig": "/tmp/kubeconfig",
        "namespace": "fabriek",
        "storage_class": "standard",
        "image": "repo/step@sha256:" + "a" * 64,
        "transfer_image": "repo/transfer@sha256:" + "b" * 64,
    }
    base.update(overrides)
    return PluginConfig(base)


def test_required_and_optional_keys_resolve():
    settings = SettingsResolver().resolve(_config(
        context="ctx", workspace_size="4Gi", service_account="runner",
        image_pull_secrets=["pull"], proxy_port=9443, commit_archive=True,
        run_scope="nightly",
        labels={"team": "platform"},
        egress_profiles={"internet": ["example.com:443"]}))
    assert settings.namespace == "fabriek"
    assert settings.workspace_size == "4Gi"
    assert settings.image_pull_secrets == ("pull",)
    assert settings.commit_archive is True
    assert settings.labels["team"] == "platform"
    assert settings.egress_profiles["internet"] == ("example.com:443",)


def test_unknown_key_fails_loudly():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_config(typo_key="x"))


def test_both_kubeconfig_sources_fail():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_config(kubeconfig_content="apiVersion: v1"))


def test_missing_kubeconfig_fails():
    base = _config()
    data = dict(base)
    data.pop("kubeconfig")
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(PluginConfig(data))


def test_mutable_image_tag_is_rejected():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_config(image="repo/step:latest"))


def test_invalid_namespace_is_rejected():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_config(namespace="Bad_Name"))


def test_invalid_workspace_size_is_rejected():
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_config(workspace_size="ten gigs"))


def test_size_round_trip():
    assert parse_size("2Gi") == 2 * 1024**3
    assert format_size(2 * 1024**3) == "2Gi"
    assert format_size(1536 * 1024**2) == "1536Mi"


def test_hardening_timeouts_have_defaults_and_are_overridable():
    from fabriek_kubernetes.settings import Timeouts

    defaults = Timeouts()
    assert defaults.pod_start_seconds > 0
    assert defaults.log_eof_grace_seconds > 0
    assert defaults.proxy_ready_seconds > 0
    assert defaults.api_seconds > 0
    settings = SettingsResolver().resolve(_config(timeouts={
        "pod_start_seconds": 11,
        "log_eof_grace_seconds": 12,
        "proxy_ready_seconds": 13,
        "cleanup_seconds": 14,
        "api_seconds": 15,
    }))
    assert settings.timeouts.pod_start_seconds == 11
    assert settings.timeouts.log_eof_grace_seconds == 12
    assert settings.timeouts.proxy_ready_seconds == 13
    assert settings.timeouts.cleanup_seconds == 14
    assert settings.timeouts.api_seconds == 15


@pytest.mark.parametrize("timeout", [
    "pod_start_seconds", "log_eof_grace_seconds", "proxy_ready_seconds",
    "cleanup_seconds", "api_seconds",
])
@pytest.mark.parametrize("value", [0, -1])
def test_hardening_timeouts_reject_non_positive_values(timeout, value):
    with pytest.raises(BackendConfigurationError):
        SettingsResolver().resolve(_config(timeouts={timeout: value}))
