"""The proxy Deployment consumes the policy ConfigMap and the core contract."""

from __future__ import annotations

import json

import pytest

from fabriek.core.execution.egress_proxy import policy_from_json
from fabriek.plugin import BackendConfigurationError, PluginConfig
from fabriek_kubernetes.egress.profiles import EgressProfileCatalog
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.settings import SettingsResolver

_STEP = "registry.example/step@sha256:" + "a" * 64
_PROXY = "registry.example/proxy@sha256:" + "b" * 64


def _settings(**overrides):
    data = {
        "kubeconfig_content": "clusters: []",
        "namespace": "fabriek",
        "storage_class": "standard",
        "image": _STEP,
        "transfer_image": _STEP,
        "proxy_image": _PROXY,
        "egress_profile": "work",
        "egress_profiles": {
            "work": {"targets": ["example.com:443", "api.example.com"]}},
    }
    data.update(overrides)
    return SettingsResolver().resolve(PluginConfig(data))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def test_config_map_uses_the_core_policy_shape_and_round_trips():
    settings = _settings()
    profile = EgressProfileCatalog.from_settings(settings).get("work")
    config_map = ManifestRenderer().proxy_config_map(
        profile, settings, _identity())
    data = json.loads(config_map["data"]["policy.json"])
    assert data == {
        "class": "allowlist",
        "public_addresses_only": True,
        "targets": [
            {"host": "example.com", "port": 443},
            {"host": "api.example.com", "port": None},
        ],
    }
    policy = policy_from_json(config_map["data"]["policy.json"])
    assert policy.public_addresses_only is True
    assert [(t.host, t.port) for t in policy.targets] == [
        ("example.com", 443), ("api.example.com", None)]


def test_deployment_runs_the_core_entrypoint_with_the_policy_file():
    settings = _settings()
    profile = EgressProfileCatalog.from_settings(settings).get("work")
    deployment = ManifestRenderer().proxy_deployment(
        profile, settings, _identity())
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["command"] == [
        "python3", "-m", "fabriek.core.execution.egress_proxy"]
    assert container["args"] == [
        "--policy-file", "/etc/fabriek-proxy/policy.json",
        "--events", "/var/run/fabriek-proxy/events.jsonl",
        "--host", "0.0.0.0", "--port", str(profile.proxy_port)]
    mounts = {m["name"]: m for m in container["volumeMounts"]}
    assert mounts["proxy-policy"]["mountPath"] == "/etc/fabriek-proxy"
    assert mounts["proxy-policy"]["readOnly"] is True
    assert mounts["proxy-events"]["mountPath"] == "/var/run/fabriek-proxy"
    assert container["readinessProbe"] == {
        "tcpSocket": {"port": profile.proxy_port}}
    volumes = {v["name"]: v for v in deployment["spec"]["template"]["spec"][
        "volumes"]}
    assert volumes["proxy-policy"]["configMap"]["name"] == (
        f"fk-proxy-{profile.digest}")
    assert "emptyDir" in volumes["proxy-events"]


def test_proxy_ingress_policy_allows_the_proxy_port():
    settings = _settings()
    profile = EgressProfileCatalog.from_settings(settings).get("work")
    policy = ManifestRenderer().proxy_network_policy(
        profile, settings, _identity())
    assert policy["spec"]["podSelector"]["matchLabels"] == {
        "fabriek.io/role": "egress-proxy",
        "fabriek.io/profile": profile.digest}
    assert policy["spec"]["policyTypes"] == ["Ingress"]
    rule = policy["spec"]["ingress"][0]
    assert rule["ports"] == [{"protocol": "TCP", "port": profile.proxy_port}]
    assert rule["from"][0]["namespaceSelector"]["matchLabels"][
        "kubernetes.io/metadata.name"] == "fabriek"


def test_target_profile_without_proxy_image_is_rejected():
    settings = _settings(proxy_image=None)
    with pytest.raises(BackendConfigurationError) as exc:
        EgressProfileCatalog.from_settings(settings)
    message = str(exc.value)
    assert "work" in message and "proxy_image" in message


def test_mutable_per_profile_proxy_image_is_rejected():
    settings = _settings(egress_profiles={
        "work": {"targets": ["example.com"],
                 "proxy_image": "registry.example/proxy:latest"}})
    with pytest.raises(BackendConfigurationError) as exc:
        EgressProfileCatalog.from_settings(settings)
    assert "proxy_image" in str(exc.value)


def test_proxy_image_differs_from_the_step_image():
    settings = _settings()
    profile = EgressProfileCatalog.from_settings(settings).get("work")
    assert profile.proxy_image == _PROXY != settings.image


def test_no_target_profile_has_no_proxy_and_no_egress_rule():
    settings = _settings(proxy_image=None, egress_profile="deny",
                         egress_profiles={})
    catalog = EgressProfileCatalog.from_settings(settings)
    deny = catalog.get("deny")
    assert deny.requires_proxy is False
    assert deny.proxy_image is None
    assert deny.digest == ""
    policy = ManifestRenderer().network_policy(
        _identity(), settings, deny)
    ports = [port for rule in policy["spec"]["egress"]
             for port in rule.get("ports", [])]
    assert {"protocol": "TCP", "port": deny.proxy_port} not in ports
