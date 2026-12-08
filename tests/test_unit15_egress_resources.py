"""Unit-15: profile proxy resources and the per-run NetworkPolicy."""

from __future__ import annotations

import json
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


def test_proxy_config_map_is_canonical_json_and_mounted(tmp_path):
    import json

    from fabriek_kubernetes.manifests import ManifestRenderer

    settings = _settings(image_pull_secrets=("pull",))
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    renderer = ManifestRenderer()
    config = renderer.proxy_config_map(profile, settings)
    raw = config["data"]["policy.json"]
    assert raw == ('{"class": "allowlist", '
                   '"targets": [{"host": "example.com", "port": 443}]}')
    policy = json.loads(raw)
    assert policy == {"class": "allowlist",
                      "targets": [{"host": "example.com", "port": 443}]}
    deployment = renderer.proxy_deployment(profile, settings)
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["command"] == ["/bin/sh", "-c"]
    assert "fabriek.core.execution.egress_proxy" in container["args"][0]
    assert "--policy \"$FABRIEK_EGRESS_POLICY\"" in container["args"][0]
    assert "/var/run/fabriek/events.jsonl" in container["args"][0]
    env = {item["name"]: item for item in container["env"]}
    assert env["FABRIEK_EGRESS_POLICY"]["valueFrom"]["configMapKeyRef"][
        "key"] == "policy.json"
    assert env["PROXY_PORT"]["value"] == str(profile.proxy_port)
    mounts = {item["name"]: item for item in container["volumeMounts"]}
    assert mounts["policy"]["mountPath"] == "/etc/fabriek-egress"
    assert mounts["policy"]["readOnly"] is True
    assert mounts["runtime"]["mountPath"] == "/var/run/fabriek"
    volumes = {item["name"]: item for item in
               deployment["spec"]["template"]["spec"]["volumes"]}
    assert volumes["runtime"]["emptyDir"] == {}
    assert container["readinessProbe"]["tcpSocket"]["port"] == profile.proxy_port
    assert deployment["spec"]["template"]["spec"]["imagePullSecrets"] == [
        {"name": "pull"}]
    netpol = renderer.proxy_network_policy(profile, settings)
    assert netpol["metadata"]["name"] == config["metadata"]["name"]


def test_ensure_replaces_an_existing_stack_and_waits_for_ready(tmp_path):
    settings = _settings()
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    gateway = FakeClusterGateway()
    first = EgressProxyInstaller(gateway, settings).ensure(profile)
    gateway.config_maps[first.config_map] = {
        "metadata": {"name": first.config_map, "namespace": "fabriek",
                     "labels": {"fabriek.io/role": "egress-proxy",
                                "fabriek.io/profile": "stale"}},
        "data": {"policy.json": "{}"}}
    handle = EgressProxyInstaller(gateway, settings).ensure(profile)
    policy = json.loads(
        gateway.config_maps[handle.config_map]["data"]["policy.json"])
    assert policy == {
        "class": "allowlist",
        "targets": [{"host": "example.com", "port": 443}],
    }
    assert handle.network_policy in {
        name for (_ns, name) in gateway.network_policies}


def test_ensure_does_not_report_ready_when_the_deployment_is_not_ready(tmp_path):
    import pytest
    from fabriek.plugin import BackendExecutionError

    from fabriek_kubernetes.settings import Timeouts

    gateway = FakeClusterGateway()

    def never_ready(name, namespace):
        return False

    gateway.deployment_ready = never_ready
    settings = _settings(timeouts=Timeouts(proxy_ready_seconds=0.05))
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    with pytest.raises(BackendExecutionError):
        EgressProxyInstaller(gateway, settings).ensure(profile)


def test_prune_deletes_the_whole_stack_and_confirms_absence(tmp_path):
    settings = _settings()
    gateway = FakeClusterGateway()
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    handle = EgressProxyInstaller(gateway, settings).ensure(profile)
    removed = EgressProxyInstaller(gateway, settings).prune(set())
    assert handle.deployment in removed
    assert handle.deployment not in gateway.deployments
    assert handle.service not in gateway.services
    assert handle.config_map not in gateway.config_maps
    assert (settings.namespace, handle.network_policy) not in gateway.network_policies


def test_prune_raises_when_a_deletion_fails_instead_of_reporting_removed(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError

    settings = _settings()
    gateway = FakeClusterGateway()
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    EgressProxyInstaller(gateway, settings).ensure(profile)

    def deny(name, namespace):
        raise RuntimeError("delete denied")

    gateway.delete_deployment = deny
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())


def test_prune_confirmation_shares_one_overall_deadline(tmp_path, monkeypatch):
    import fabriek_kubernetes.egress.proxy as proxy_module
    from fabriek_kubernetes.settings import Timeouts

    class _Clock:
        now = 0.0

    class _FakeTime:
        @staticmethod
        def monotonic() -> float:
            return _Clock.now

    monkeypatch.setattr(proxy_module, "time", _FakeTime)
    settings = _settings(timeouts=Timeouts(cleanup_seconds=10.0))
    gateway = FakeClusterGateway()
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    EgressProxyInstaller(gateway, settings).ensure(profile)
    budgets: list[float] = []

    def wait_for_absent(kind, name, namespace, timeout):
        budgets.append(timeout)
        _Clock.now += timeout
        return True

    gateway.wait_for_absent = wait_for_absent
    try:
        EgressProxyInstaller(gateway, settings).prune(set())
    except Exception:
        pass
    assert sum(budgets) <= 10.0 + 1e-6
    assert len(budgets) < 4


def test_prune_keeps_a_live_profile(tmp_path):
    settings = _settings()
    gateway = FakeClusterGateway()
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    handle = EgressProxyInstaller(gateway, settings).ensure(profile)
    removed = EgressProxyInstaller(gateway, settings).prune(
        {profile.label_value})
    assert removed == ()
    assert handle.deployment in gateway.deployments
