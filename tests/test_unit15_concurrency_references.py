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


def test_labels_are_normalized_while_data_keeps_the_raw_ids():
    from fabriek_kubernetes.identity import normalize

    gateway = FakeClusterGateway()
    run_id = "run with spaces " + "x" * 80
    session_id = "session with spaces " + "y" * 80
    store = RunReferenceStore(
        gateway, RunKey("c", "fabriek", run_id), session_id, "owner-1",
        LeaseSettings(), profile_label="work", profile_generation="g1")
    store.publish()
    state = gateway.get_config_map(store._name(), "fabriek")
    assert state.data["runId"] == run_id
    assert state.data["sessionId"] == session_id
    assert state.labels["fabriek.io/run"] == normalize(run_id)
    assert state.labels["fabriek.io/session"] == normalize(session_id)
    assert len(state.labels["fabriek.io/run"]) <= 63
    assert len(state.labels["fabriek.io/session"]) <= 63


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


def test_a_stale_owner_cannot_delete_a_republished_reference():
    from fabriek_kubernetes.errors import ReferenceConflictError

    gateway = FakeClusterGateway()
    stale = _store(gateway)
    stale.publish()
    current = RunReferenceStore(
        gateway, stale.key, stale.session_id, "owner-2", LeaseSettings(),
        profile_label="work", profile_generation="g1")
    current.publish()
    with pytest.raises(ReferenceConflictError):
        stale.delete()
    state = gateway.get_config_map(stale._name(), "fabriek")
    assert state is not None
    assert state.data["ownerToken"] == "owner-2"


def test_a_stale_owner_cannot_patch_a_republished_reference():
    from fabriek_kubernetes.errors import ReferenceConflictError

    gateway = FakeClusterGateway()
    stale = _store(gateway)
    stale.publish()
    stale.activate()
    before = gateway.get_config_map(stale._name(), "fabriek")
    assert before is not None
    current = RunReferenceStore(
        gateway, stale.key, stale.session_id, "owner-2", LeaseSettings(),
        profile_label="work", profile_generation="g1")
    current.publish()
    current.activate()
    republished = gateway.get_config_map(stale._name(), "fabriek")
    assert republished is not None
    with pytest.raises(ReferenceConflictError):
        stale.renew()
    with pytest.raises(ReferenceConflictError):
        stale.drain()
    after = gateway.get_config_map(stale._name(), "fabriek")
    assert after is not None
    assert after.data["ownerToken"] == "owner-2"
    assert after.data["state"] == "active"
    assert after.data["expiresAt"] == republished.data["expiresAt"]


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
        "transfer_image": _IMAGE, "proxy_image": _IMAGE,
        "egress_profile": "work",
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
    with pytest.raises(BackendConfigurationError):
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
    assert not gateway.list_network_policies(
        "fabriek", "fabriek.io/role=egress-proxy")


def test_prune_removes_a_policy_only_partial_stack():
    from fabriek_kubernetes.manifests import ManifestRenderer

    settings = _settings()
    catalog = EgressProfileCatalog.from_settings(settings)
    profile = catalog.get("work")
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    manifest = ManifestRenderer().proxy_network_policy(
        profile, settings, _identity())
    gateway.apply_network_policy(manifest)
    pruned = installer.prune()
    assert "work" in pruned
    assert not gateway.list_network_policies(
        "fabriek", "fabriek.io/role=egress-proxy")


from datetime import datetime, timezone

from fabriek_kubernetes.concurrency.supervisor import ProfileSupervisor
from fabriek_kubernetes.errors import LeaseLostError


class _Factory:
    def __init__(self, gateway):
        self.gateway = gateway

    def create(self):
        return self.gateway


def _stack(gateway, settings):
    catalog = EgressProfileCatalog.from_settings(settings)
    profile = catalog.get("work")
    installer = EgressProxyInstaller(gateway, settings, _identity())
    supervisor = ProfileSupervisor(installer, settings, _Factory(gateway))
    installer.ensure(profile)
    return installer, supervisor, profile


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _run_lease(gateway, *, profile="work", renew=None, labels=None):
    if labels is None:
        labels = {"fabriek.io/run": "run"}
        if profile is not None:
            labels["fabriek.io/profile"] = profile
    gateway.create_lease({
        "metadata": {"name": "fk-lock-run-run", "namespace": "fabriek",
                     "labels": dict(labels)},
        "spec": {"holderIdentity": "holder", "leaseDurationSeconds": 30,
                 "renewTime": renew or _now()}})


def _profile_of(catalog, name="work"):
    return catalog.get(name)


def test_prune_preserves_an_unexpired_run_lease():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer, supervisor, _ = _stack(gateway, settings)
    _run_lease(gateway)
    assert installer.prune(supervisor.hold) == ()
    assert gateway.list_deployments("fabriek", "fabriek.io/role=egress-proxy")


def test_prune_preserves_a_bare_run_lease():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer, supervisor, _ = _stack(gateway, settings)
    _run_lease(gateway, labels={"fabriek.io/run": "run"})
    assert installer.prune(supervisor.hold) == ()


def test_prune_ignores_an_expired_run_lease():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer, supervisor, _ = _stack(gateway, settings)
    _run_lease(gateway, renew="2000-01-01T00:00:00.000000Z")
    assert installer.prune(supervisor.hold) == ("work",)


def test_the_profile_lease_does_not_self_match():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer, _, _ = _stack(gateway, settings)
    gateway.create_lease({
        "metadata": {"name": "fk-lock-profile-work", "namespace": "fabriek",
                     "labels": {"fabriek.io/profile": "work",
                                "fabriek.io/role": "profile-lease"}},
        "spec": {"holderIdentity": "other", "leaseDurationSeconds": 30,
                 "renewTime": _now()}})
    assert installer.prune() == ("work",)


def _unfinished_job(gateway, *, labels):
    gateway.create_job({
        "metadata": {"name": "fk-job-unfinished", "namespace": "fabriek",
                     "labels": {}},
        "spec": {
            "template": {"metadata": {"labels": dict(labels)},
                         "spec": {"containers": [{"args": ["-c",
                                                           "sleep 30"]}]}},
            "activeDeadlineSeconds": 30}})
    return gateway.jobs["fk-job-unfinished"]


def test_prune_preserves_an_unfinished_job_for_the_profile():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer, supervisor, _ = _stack(gateway, settings)
    job = _unfinished_job(gateway, labels={"fabriek.io/run": "run",
                                           "fabriek.io/profile": "work"})
    try:
        assert installer.prune(supervisor.hold) == ()
    finally:
        job.terminate()


def test_prune_preserves_all_stacks_for_an_unlabelled_unfinished_job():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer, supervisor, _ = _stack(gateway, settings)
    job = _unfinished_job(gateway, labels={"fabriek.io/run": "run"})
    try:
        with pytest.warns(RuntimeWarning):
            assert installer.prune(supervisor.hold) == ()
    finally:
        job.terminate()


def _orphan_stack(gateway, digest="abc", profile_name="work", kind="deployment"):
    labels = {"fabriek.io/role": "egress-proxy",
              "fabriek.io/profile": digest,
              "fabriek.io/profile-name": profile_name}
    manifest = {
        "metadata": {"name": f"fk-proxy-{digest}", "namespace": "fabriek",
                     "labels": labels},
        "spec": {}}
    if kind == "config_map":
        gateway.apply_config_map(manifest)
    elif kind == "service":
        gateway.apply_service(manifest)
    else:
        gateway.apply_deployment(manifest)


def test_prune_discovers_a_config_map_only_stack():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    _orphan_stack(gateway, kind="config_map")
    assert installer.prune() == ("work",)
    assert gateway.config_maps == {}


def test_prune_discovers_a_service_only_stack():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    _orphan_stack(gateway, kind="service")
    assert installer.prune() == ("work",)
    assert gateway.services == {}


def test_prune_deletes_missing_config_map_and_service_as_success():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    _orphan_stack(gateway, kind="deployment")
    assert installer.prune() == ("work",)
    assert gateway.deployments == {}


def test_two_digests_for_one_profile_are_two_candidates():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    _orphan_stack(gateway, digest="aaa")
    _orphan_stack(gateway, digest="bbb")
    assert installer.prune() == ("work", "work")
    assert gateway.deployments == {}


def test_stack_without_a_digest_is_skipped_with_a_warning():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    gateway.apply_deployment({"metadata": {
        "name": "fk-proxy-abc", "namespace": "fabriek",
        "labels": {"fabriek.io/role": "egress-proxy",
                   "fabriek.io/profile-name": "work"}}})
    with pytest.warns(RuntimeWarning):
        assert installer.prune() == ()
    assert gateway.deployments


def test_stack_without_a_profile_name_is_skipped_with_a_warning():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    gateway.apply_deployment({"metadata": {
        "name": "fk-proxy-abc", "namespace": "fabriek",
        "labels": {"fabriek.io/role": "egress-proxy",
                   "fabriek.io/profile": "abc"}}})
    with pytest.warns(RuntimeWarning):
        assert installer.prune() == ()
    assert gateway.deployments


class _ExpiringHandle:
    def __init__(self):
        self.calls = 0

    def assert_live(self):
        self.calls += 1
        if self.calls >= 2:
            raise LeaseLostError("profile Lease expired")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None


def test_a_lease_expiry_during_prune_stops_before_the_next_delete():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    _orphan_stack(gateway, kind="config_map")
    handle = _ExpiringHandle()
    with pytest.raises(LeaseLostError):
        installer.prune(lambda name: handle)
    assert gateway.config_maps


class _PublishingHandle:
    def __init__(self, store):
        self.store = store

    def assert_live(self):
        return None

    def __enter__(self):
        self.store.publish()
        return self

    def __exit__(self, exc_type, exc, tb):
        return None


def test_a_concurrent_publisher_is_never_deleted():
    settings = _settings()
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    _orphan_stack(gateway, kind="deployment")
    store = RunReferenceStore(
        gateway, RunKey("c", "fabriek", "run"), "sess", "owner",
        settings.leases, profile_label="work")
    assert installer.prune(lambda name: _PublishingHandle(store)) == ()
    assert gateway.deployments
