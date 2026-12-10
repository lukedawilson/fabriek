"""Run-reference publication, activation, TTL, recreation, and prune."""

from __future__ import annotations

import time

import pytest

from fabriek.plugin import BackendConfigurationError, BackendExecutionError, PluginConfig
from fabriek_kubernetes.concurrency.keys import RunKey
from fabriek_kubernetes.concurrency.references import RunReferenceStore
from fabriek_kubernetes.egress.profiles import EgressProfileCatalog
from fabriek_kubernetes.egress.proxy import EgressProxyInstaller
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.settings import LeaseSettings, SettingsResolver
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/proxy@sha256:" + "a" * 64


def _store(gateway, generation="g1"):
    key = RunKey("c", "fabriek", "thread-123")
    return RunReferenceStore(
        gateway, key, "sess-1", "owner-1", LeaseSettings(),
        profile_label="work", profile_generation=generation)


def test_lifecycle_and_transitions():
    gateway = FakeClusterGateway()
    store = _store(gateway)
    store.publish()
    assert store.is_live() is True
    store.activate()
    assert gateway.get_config_map(store._name(), "fabriek").data["state"] == \
        "active"
    store.drain()
    assert gateway.get_config_map(store._name(), "fabriek").data["state"] == \
        "draining"
    store.delete()
    assert gateway.get_config_map(store._name(), "fabriek") is None


def test_drain_from_preparing_is_terminal():
    gateway = FakeClusterGateway()
    store = _store(gateway)
    store.publish()
    store.drain()
    assert gateway.get_config_map(store._name(), "fabriek").data["state"] == \
        "deleted"


def test_renewal_after_delete_does_not_recreate():
    gateway = FakeClusterGateway()
    store = _store(gateway)
    store.publish()
    store.activate()
    store.delete()
    with pytest.raises(BackendExecutionError):
        store.renew()
    # The reference heartbeat must never recreate a missing ConfigMap; a later
    # prepare re-publishes it under the profile Lease instead.
    assert gateway.get_config_map(store._name(), "fabriek") is None


def test_ttl_expiry_is_not_live():
    gateway = FakeClusterGateway()
    store = _store(gateway)
    store.publish()
    cm = gateway.config_maps[store._name()]
    data = dict(cm.data)
    data["expiresAt"] = str(int(time.time()) - 5)
    from fabriek_kubernetes.cluster.gateway import ConfigMapState
    gateway.config_maps[store._name()] = ConfigMapState(
        name=cm.name, resource_version=cm.resource_version, data=data,
        labels=cm.labels)
    assert store.is_live() is False


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE, "egress_profile": "work",
        "egress_profiles": {"work": {"targets": ["example.com"]}}}))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def test_prune_keeps_live_reference_and_generation_mismatch():
    settings = _settings()
    catalog = EgressProfileCatalog.from_settings(settings)
    profile = catalog.get("work")
    gateway = FakeClusterGateway()
    identity = _identity()
    installer = EgressProxyInstaller(gateway, settings, identity)
    installer.ensure(profile)
    reference = RunReferenceStore(
        gateway, RunKey("c", "fabriek", "run"), "sess", "owner",
        settings.leases, profile_label="work",
        profile_generation=profile.digest)
    reference.publish()
    reference.activate()
    assert installer.prune() == ()
    assert gateway.list_deployments("fabriek",
                                    "fabriek.io/role=egress-proxy")
    # A different generation is rejected while the live reference holds the
    # current one.
    from fabriek_kubernetes.egress.profiles import EgressProfile
    changed = EgressProfile(name="work", targets=profile.targets,
                            proxy_image=profile.proxy_image,
                            proxy_port=profile.proxy_port, digest="other")
    with pytest.raises(BackendExecutionError):
        installer.check_generation(changed)


def test_prune_removes_unreferenced_stack():
    settings = _settings()
    catalog = EgressProfileCatalog.from_settings(settings)
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    installer.ensure(catalog.get("work"))
    pruned = installer.prune()
    assert "work" in pruned
    assert not gateway.list_deployments(
        "fabriek", "fabriek.io/role=egress-proxy")
