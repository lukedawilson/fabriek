"""Deterministic identity, labels, and selectors."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendConfigurationError, BackendOpenRequest, PluginConfig
from fabriek_kubernetes.identity import ResourceIdentity, normalize
from fabriek_kubernetes.settings import SettingsResolver

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE}))


def _identity(run="thread-123", session="sess-1"):
    return ResourceIdentity(run=run, session=session, entry=run,
                            namespace="fabriek")


def test_names_are_dns_safe_and_bounded():
    identity = _identity(run="A" * 100)
    name = identity.name("job", step="Step With Spaces", execution=3)
    assert name == name.lower()
    assert len(name) <= 63
    assert "-" in name
    assert " " not in name


def test_names_are_deterministic():
    identity = _identity()
    assert identity.name("job", step="dev", execution=1) == \
        identity.name("job", step="dev", execution=1)


def test_labels_carry_run_session_role_and_no_scope():
    labels = _identity().labels("job", step="dev", execution=2)
    assert labels["fabriek.io/run"] == "thread-123"
    assert labels["fabriek.io/session"] == "sess-1"
    assert labels["fabriek.io/role"] == "job"
    assert labels["fabriek.io/execution"] == "2"
    assert "fabriek.io/scope" not in labels
    assert all("scope" not in key for key in labels)


def test_selector_includes_run_and_session():
    identity = _identity()
    selector = identity.selector(role="job")
    assert "fabriek.io/run=thread-123" in selector
    assert "fabriek.io/session=sess-1" in selector
    assert "fabriek.io/role=job" in selector


def test_run_id_with_path_separator_rejected():
    with pytest.raises(BackendConfigurationError):
        ResourceIdentity.create(
            BackendOpenRequest(run_id="a/b", workspace="/tmp", state_dir="/tmp",
                               config=PluginConfig({})), _settings())


def test_normalize_hashes_long_values():
    full = "x" * 200
    short = normalize(full)
    assert len(short) <= 63
    assert short.startswith("x" * 10)
