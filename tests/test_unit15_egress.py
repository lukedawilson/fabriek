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
        "proxy_image": _IMAGE, "egress_profiles": profiles}))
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
    "2130706433", "0xA9FEA9FE", "0x7f.0.0.1", "127.1", "0177.0.0.1",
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


def test_request_matrix_returns_the_run_profile_and_injection_flag():
    _, catalog = _catalog({"work": {
        "targets": ["example.com:443", "api.example.com"]}})
    cases = {
        "example.com:443": True,
        "api.example.com": True,
        "api.example.com:8443": True,
        "deny": False,
        "": False,
    }
    for requested, inject in cases.items():
        step = catalog.resolve_for_request(
            ExecutionRequest(command="true", egress=requested), "work")
        assert step.profile.name == "work"
        assert step.inject_proxy is inject
    none = catalog.resolve_for_request(
        ExecutionRequest(command="true"), "work")
    assert none.inject_proxy is False


def test_request_multiple_targets_are_all_checked():
    _, catalog = _catalog({"work": {
        "targets": ["a.example.com:443", "b.example.com:443"]}})
    step = catalog.resolve_for_request(
        ExecutionRequest(command="true",
                         egress="a.example.com:443,b.example.com:443"),
        "work")
    assert step.inject_proxy is True
    with pytest.raises(BackendConfigurationError):
        catalog.resolve_for_request(
            ExecutionRequest(command="true",
                             egress="a.example.com:443,c.example.com:443"),
            "work")


def test_a_port_bearing_profile_target_does_not_subsume_another_port():
    _, catalog = _catalog({"work": {"targets": ["example.com:443"]}})
    with pytest.raises(BackendConfigurationError):
        catalog.resolve_for_request(
            ExecutionRequest(command="true", egress="example.com"), "work")
    with pytest.raises(BackendConfigurationError):
        catalog.resolve_for_request(
            ExecutionRequest(command="true", egress="example.com:8443"),
            "work")


def test_request_outside_or_browser_is_rejected():
    _, catalog = _catalog({"work": {"targets": ["example.com:443"]}})
    with pytest.raises(BackendConfigurationError):
        catalog.resolve_for_request(
            ExecutionRequest(command="true", egress="evil.example.com:443"),
            "work")
    with pytest.raises(BackendConfigurationError) as exc:
        catalog.resolve_for_request(
            ExecutionRequest(command="true", egress="browser"), "work")
    assert "browser" in str(exc.value)


def test_canonical_profile_names_are_required():
    with pytest.raises(BackendConfigurationError):
        _catalog({"Work": {"targets": ["example.com"]}})
    with pytest.raises(BackendConfigurationError):
        _catalog({"bad_name": {"targets": ["example.com"]}})
    with pytest.raises(BackendConfigurationError):
        _catalog({"a" * 64: {"targets": ["example.com"]}})
    with pytest.raises(BackendConfigurationError) as exc:
        _catalog({"browser": {"targets": ["example.com"]}})
    assert "browser" in str(exc.value)


def test_user_defined_deny_with_targets_is_rejected():
    with pytest.raises(BackendConfigurationError):
        _catalog({"deny": {"targets": ["example.com"]}})
