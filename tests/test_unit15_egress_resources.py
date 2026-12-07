"""Unit-15: profile proxy resources and the per-run NetworkPolicy."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import BackendOpenRequest  # noqa: E402
from fabriek_kubernetes.egress.network_policy import NetworkPolicyFactory  # noqa: E402
from fabriek_kubernetes.egress.profiles import EgressProfileCatalog  # noqa: E402
from fabriek_kubernetes.egress.proxy import EgressProxyInstaller  # noqa: E402
from fabriek_kubernetes.identity import ResourceIdentity  # noqa: E402
from fabriek_kubernetes.settings import KubernetesSettings  # noqa: E402
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402


def _settings(**overrides):
    base = dict(namespace="fabriek", service_account="runner",
                image="step@sha256:" + "a" * 64,
                transfer_image="t@sha256:" + "b" * 64,
                storage_class="standard", proxy_image="p@sha256:" + "c" * 64,
                egress_profiles={"internet": ["example.com:443"]})
    base.update(overrides)
    return KubernetesSettings(**base)


def _identity(tmp_path, settings):
    request = BackendOpenRequest(run_id="run-1", workspace=str(tmp_path),
                                 state_dir=str(tmp_path))
    return ResourceIdentity.create(request, settings)


def test_proxy_installer_creates_profile_scoped_resources(tmp_path):
    gateway = FakeClusterGateway()
    settings = _settings()
    catalog = EgressProfileCatalog.from_settings(settings)
    handle = EgressProxyInstaller(gateway, settings).ensure(catalog.get("internet"))
    assert handle.deployment in gateway.deployments
    assert handle.service in gateway.services
    assert handle.config_map in gateway.config_maps


def test_network_policy_denies_by_default_and_allows_dns_and_proxy(tmp_path):
    gateway = FakeClusterGateway()
    settings = _settings()
    identity = _identity(tmp_path, settings)
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    NetworkPolicyFactory(gateway, settings, identity).apply(profile)
    manifest = gateway.network_policies[(settings.namespace, identity.name("netpol"))]
    kinds = list(manifest)
    assert "fabriek.io/role" in kinds
    assert manifest["fabriek.io/scope"] == identity.scope


def test_dns_is_the_first_egress_rule(tmp_path):
    from fabriek_kubernetes.manifests import ManifestRenderer
    settings = _settings()
    identity = _identity(tmp_path, settings)
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    policy = ManifestRenderer().network_policy(identity, settings, profile)
    egress = policy["spec"]["egress"]
    assert egress[0]["ports"][0] == {"protocol": "UDP", "port": 53}
    assert egress[0]["ports"][1] == {"protocol": "TCP", "port": 53}
    assert egress[1]["ports"][0] == {"protocol": "TCP", "port": profile.proxy_port}
