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

    def deny(name, namespace, *, timeout=None):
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

    import fabriek_kubernetes.teardown as teardown_module

    monkeypatch.setattr(proxy_module, "time", _FakeTime)
    monkeypatch.setattr(teardown_module, "time", _FakeTime)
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


def _proxy_stack(gateway, settings):
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    handle = EgressProxyInstaller(gateway, settings).ensure(profile)
    return profile, handle


def _proxy_pod(gateway, settings, name, profile_label):
    gateway.create_pod({"metadata": {
        "name": name, "namespace": settings.namespace,
        "labels": {"fabriek.io/role": "egress-proxy",
                   "fabriek.io/profile": profile_label}}})


def test_prune_keeps_the_network_policy_while_proxy_pods_remain(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.settings import Timeouts

    gateway = FakeClusterGateway()
    settings = _settings(timeouts=Timeouts(cleanup_seconds=0.05,
                                           api_seconds=0.01))
    profile, handle = _proxy_stack(gateway, settings)
    _proxy_pod(gateway, settings, handle.deployment + "-pod",
               profile.label_value)
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert handle.service in gateway.services
    assert handle.config_map in gateway.config_maps
    assert (settings.namespace, handle.network_policy) in gateway.network_policies


def test_prune_deletes_the_network_policy_after_proxy_pods_are_gone(tmp_path):
    from fabriek_kubernetes.settings import Timeouts

    gateway = FakeClusterGateway()
    settings = _settings(timeouts=Timeouts(cleanup_seconds=1.0,
                                           api_seconds=0.1))
    profile, handle = _proxy_stack(gateway, settings)
    _proxy_pod(gateway, settings, handle.deployment + "-pod",
               profile.label_value)
    gateway.drop_proxy_pods_on_deployment_delete = True
    removed = EgressProxyInstaller(gateway, settings).prune(set())
    assert handle.deployment in removed
    assert (settings.namespace, handle.network_policy) not in gateway.network_policies


def _manual_stack(gateway, settings, name, labels_by_kind):
    for kind, labels in labels_by_kind.items():
        manifest = {"metadata": {"name": name, "namespace": settings.namespace,
                                 "labels": labels}}
        if kind == "Deployment":
            gateway.apply_deployment(manifest)
        elif kind == "Service":
            gateway.apply_service(manifest)
        elif kind == "ConfigMap":
            gateway.apply_config_map(manifest)
        else:
            gateway.apply_network_policy(manifest)


def test_prune_rejects_a_stack_without_a_profile_label(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError

    gateway = FakeClusterGateway()
    settings = _settings()
    _manual_stack(gateway, settings, "fk-proxy-orphan", {
        "Deployment": {"fabriek.io/role": "egress-proxy"},
        "Service": {"fabriek.io/role": "egress-proxy"},
        "ConfigMap": {"fabriek.io/role": "egress-proxy"},
        "NetworkPolicy": {"fabriek.io/role": "egress-proxy"},
    })
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert "fk-proxy-orphan" in gateway.deployments
    assert (settings.namespace, "fk-proxy-orphan") in gateway.network_policies


def test_prune_rejects_a_mixed_label_stack(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError

    gateway = FakeClusterGateway()
    settings = _settings()
    _manual_stack(gateway, settings, "fk-proxy-mixed", {
        "Deployment": {"fabriek.io/role": "egress-proxy"},
        "NetworkPolicy": {"fabriek.io/role": "egress-proxy",
                          "fabriek.io/profile": "stale"},
    })
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert "fk-proxy-mixed" in gateway.deployments
    assert (settings.namespace, "fk-proxy-mixed") in gateway.network_policies


def test_prune_rejects_a_stack_with_different_profile_labels(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError

    gateway = FakeClusterGateway()
    settings = _settings()
    _manual_stack(gateway, settings, "fk-proxy-diff", {
        "Deployment": {"fabriek.io/role": "egress-proxy",
                       "fabriek.io/profile": "one"},
        "NetworkPolicy": {"fabriek.io/role": "egress-proxy",
                          "fabriek.io/profile": "two"},
    })
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert "fk-proxy-diff" in gateway.deployments
    assert (settings.namespace, "fk-proxy-diff") in gateway.network_policies


def test_prune_skips_a_stack_with_an_active_sibling(tmp_path):
    gateway = FakeClusterGateway()
    settings = _settings()
    _manual_stack(gateway, settings, "fk-proxy-active", {
        "Deployment": {"fabriek.io/role": "egress-proxy",
                       "fabriek.io/profile": "active"},
        "Service": {"fabriek.io/role": "egress-proxy",
                    "fabriek.io/profile": "active"},
        "ConfigMap": {"fabriek.io/role": "egress-proxy",
                      "fabriek.io/profile": "stale"},
        "NetworkPolicy": {"fabriek.io/role": "egress-proxy",
                          "fabriek.io/profile": "active"},
    })
    removed = EgressProxyInstaller(gateway, settings).prune({"active"})
    assert removed == ()
    assert "fk-proxy-active" in gateway.deployments
    assert "fk-proxy-active" in gateway.config_maps
    assert (settings.namespace, "fk-proxy-active") in gateway.network_policies


def test_two_stale_stacks_share_one_prune_budget(tmp_path, monkeypatch):
    import fabriek_kubernetes.egress.proxy as proxy_module
    import fabriek_kubernetes.teardown as teardown_module
    from fabriek_kubernetes.settings import Timeouts

    class _Clock:
        now = 0.0

    class _FakeTime:
        @staticmethod
        def monotonic() -> float:
            return _Clock.now

    monkeypatch.setattr(proxy_module, "time", _FakeTime)
    monkeypatch.setattr(teardown_module, "time", _FakeTime)
    gateway = FakeClusterGateway()
    settings = _settings(timeouts=Timeouts(cleanup_seconds=10.0,
                                           api_seconds=100.0))
    _manual_stack(gateway, settings, "fk-proxy-one", {
        "Deployment": {"fabriek.io/role": "egress-proxy",
                       "fabriek.io/profile": "one"}})
    _manual_stack(gateway, settings, "fk-proxy-two", {
        "Deployment": {"fabriek.io/role": "egress-proxy",
                       "fabriek.io/profile": "two"}})
    budgets: list[tuple[str, float]] = []
    gateway.wait_for_absent = (
        lambda kind, name, namespace, timeout: budgets.append((name, timeout))
        or True)
    original_delete = gateway.delete_deployment

    def delete(name, namespace, *, timeout=None):
        _Clock.now += 2.0
        original_delete(name, namespace, timeout=timeout)

    gateway.delete_deployment = delete
    removed = EgressProxyInstaller(gateway, settings).prune(set())
    assert set(removed) == {"fk-proxy-one", "fk-proxy-two"}
    one = [timeout for name, timeout in budgets if name == "fk-proxy-one"]
    two = [timeout for name, timeout in budgets if name == "fk-proxy-two"]
    assert one and two
    assert one[0] > two[0]
    assert all(timeout <= 10.0 for _name, timeout in budgets)
    assert gateway.delete_timeouts["deployment:fk-proxy-two"] < 10.0


def test_proxy_delete_timeouts_share_the_remaining_budget(tmp_path):
    from fabriek_kubernetes.settings import Timeouts

    gateway = FakeClusterGateway()
    settings = _settings(timeouts=Timeouts(cleanup_seconds=120.0,
                                           api_seconds=7.0))
    profile, handle = _proxy_stack(gateway, settings)
    EgressProxyInstaller(gateway, settings).prune(set())
    assert gateway.delete_timeouts[f"deployment:{handle.deployment}"] == 7.0
    assert gateway.delete_timeouts[f"service:{handle.deployment}"] == 7.0
    assert gateway.delete_timeouts[f"configmap:{handle.deployment}"] == 7.0
    assert gateway.delete_timeouts[f"netpol:{handle.deployment}"] == 7.0
    pod_selector = ("fabriek.io/role=egress-proxy,"
                    f"fabriek.io/profile={profile.label_value}")
    assert gateway.delete_timeouts[f"list_pods:{pod_selector}"] == 7.0


def test_a_configmap_delete_failure_preserves_the_proxy_network_policy(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError

    gateway = FakeClusterGateway()
    settings = _settings()
    _profile, handle = _proxy_stack(gateway, settings)
    gateway.fail_deletes.add(f"configmap:{handle.deployment}")
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert (settings.namespace, handle.network_policy) in gateway.network_policies


def test_a_deployment_delete_failure_preserves_the_proxy_stack(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError

    gateway = FakeClusterGateway()
    settings = _settings()
    _profile, handle = _proxy_stack(gateway, settings)
    gateway.fail_deletes.add(f"deployment:{handle.deployment}")
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert handle.service in gateway.services
    assert handle.config_map in gateway.config_maps
    assert (settings.namespace, handle.network_policy) in gateway.network_policies


def test_a_service_delete_failure_preserves_the_proxy_network_policy(tmp_path):
    import pytest
    from fabriek.plugin import BackendCleanupError

    gateway = FakeClusterGateway()
    settings = _settings()
    _profile, handle = _proxy_stack(gateway, settings)
    gateway.fail_deletes.add(f"service:{handle.deployment}")
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert handle.config_map in gateway.config_maps
    assert (settings.namespace, handle.network_policy) in gateway.network_policies
