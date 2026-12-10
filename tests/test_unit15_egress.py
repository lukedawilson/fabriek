"""Egress profile safety and the per-run NetworkPolicy."""

from __future__ import annotations

import pytest

from fabriek.plugin import (BackendConfigurationError, ExecutionRequest,
                            PluginConfig)
from fabriek_kubernetes.egress.network_policy import NetworkPolicyFactory
from fabriek_kubernetes.egress.profiles import EgressProfileCatalog
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.settings import SettingsResolver
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/proxy@sha256:" + "a" * 64


def _catalog(profiles):
    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE, "egress_profile": "work",
        "egress_profiles": profiles}))
    return settings, EgressProfileCatalog.from_settings(settings)


def test_valid_profile_and_stable_digest():
    settings, catalog = _catalog(
        {"work": {"targets": ["example.com:443", "93.184.216.34"]}})
    profile = catalog.get("work")
    assert profile.render_targets() == ("example.com:443",
                                        "93.184.216.34")
    _, again = _catalog(
        {"work": {"targets": ["93.184.216.34", "example.com:443"]}})
    assert again.get("work").digest == profile.digest


@pytest.mark.parametrize("target", [
    "10.0.0.0/8", "*.example.com", "https://example.com/x", "127.0.0.1",
    "169.254.169.254", "64:ff9b::1", "2002::1", "2001::1",
    "svc.cluster.local", "kubernetes.default.svc",
    "10.1.2.3", "192.168.1.10", "172.16.5.4", "localhost",
])
def test_unsafe_targets_rejected(target):
    with pytest.raises(BackendConfigurationError):
        _catalog({"work": {"targets": [target]}})


def test_unknown_profile_rejected():
    _, catalog = _catalog({"work": {"targets": ["example.com"]}})
    with pytest.raises(BackendConfigurationError):
        catalog.get("other")


def test_request_profile_mismatch_rejected():
    _, catalog = _catalog({"work": {"targets": ["example.com"]}})
    request = ExecutionRequest(command="true", egress="other")
    with pytest.raises(BackendConfigurationError):
        catalog.resolve_for_request(request, "work")


def test_network_policy_denies_and_allows_only_dns_and_proxy():
    settings, catalog = _catalog(
        {"work": {"targets": ["example.com:443"]}})
    profile = catalog.get("work")
    identity = ResourceIdentity(run="run", session="sess", entry="run",
                                namespace="fabriek")
    gateway = FakeClusterGateway()
    factory = NetworkPolicyFactory(gateway, settings, identity)
    name = factory.apply(profile)
    manifest = gateway.network_policies[name]
    spec = manifest["spec"]
    assert spec["policyTypes"] == ["Ingress", "Egress"]
    assert spec["ingress"] == []
    ports = []
    for rule in spec["egress"]:
        for port in rule.get("ports", []):
            ports.append((port.get("protocol"), port.get("port")))
    assert ("UDP", 53) in ports
    assert ("TCP", 53) in ports
    assert ("TCP", profile.proxy_port) in ports
