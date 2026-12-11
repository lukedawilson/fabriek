"""ProfileSupervisor is the only profile-Lease owner and pins the order."""

from __future__ import annotations

import types

import pytest

from fabriek.plugin import BackendConfigurationError, PluginConfig
from fabriek_kubernetes.concurrency.maintenance import Fence
from fabriek_kubernetes.concurrency.supervisor import ProfileSupervisor
from fabriek_kubernetes.errors import LeaseLostError
from fabriek_kubernetes.settings import SettingsResolver
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))


class _Factory:
    def __init__(self, gateway):
        self.gateway = gateway

    def create(self):
        return self.gateway


class _Reference:
    def __init__(self, order, gateway=None, name=None):
        self.order = order
        self._gateway = gateway
        self._name = name
        self.published = False

    def publish(self):
        self.order.append("publish")
        self.published = True

    def set_generation(self, digest):
        self.order.append(("set_generation", digest))

    def activate(self):
        self.order.append("activate")

    def drain(self):
        self.order.append("drain")

    def delete(self):
        self.order.append("delete")


class _Proxy:
    def __init__(self, order, on_ensure=None):
        self.order = order
        self.on_ensure = on_ensure

    def ensure(self, profile):
        self.order.append("proxy.ensure")
        if self.on_ensure is not None:
            self.on_ensure()

    def check_generation(self, profile):
        self.order.append("check_generation")

    def health(self, profile):
        return True


def _profile():
    return types.SimpleNamespace(name="work", targets=("example.com",),
                                 digest="digest-1")


def test_ensure_publishes_in_order_and_releases_the_profile_lease():
    order = []
    gateway = FakeClusterGateway()
    supervisor = ProfileSupervisor(
        _Proxy(order), _settings(), _Factory(gateway),
        run_fence=Fence(__import__("threading").Event(), lambda: None))
    reference = _Reference(order)
    published = supervisor.ensure(_profile(), reference)
    assert published is True
    assert order == ["proxy.ensure", "publish", ("set_generation", "digest-1"),
                     "check_generation", "activate"]
    assert gateway.leases == {}, "the profile Lease is released after ensure"


def test_no_target_profile_publishes_nothing():
    order = []
    gateway = FakeClusterGateway()
    supervisor = ProfileSupervisor(
        _Proxy(order), _settings(), _Factory(gateway),
        run_fence=Fence(__import__("threading").Event(), lambda: None))
    profile = types.SimpleNamespace(name="deny", targets=(), digest="d")
    reference = _Reference(order)
    assert supervisor.ensure(profile, reference) is False
    assert order == []
    assert gateway.leases == {}


def test_ensure_requires_a_run_fence():
    supervisor = ProfileSupervisor(_Proxy([]), _settings(),
                                   _Factory(FakeClusterGateway()))
    with pytest.raises(BackendConfigurationError):
        supervisor.ensure(_profile(), _Reference([]))


def test_profile_lease_loss_during_readiness_stops_before_publish():
    order = []
    gateway = FakeClusterGateway()

    def lose_lease():
        gateway.leases.clear()

    supervisor = ProfileSupervisor(
        _Proxy(order, on_ensure=lose_lease), _settings(),
        _Factory(gateway),
        run_fence=Fence(__import__("threading").Event(), lambda: None))
    reference = _Reference(order)
    with pytest.raises(LeaseLostError):
        supervisor.ensure(_profile(), reference)
    assert "publish" not in order
    assert reference.published is False


def test_fence_failure_after_publish_drains_the_reference():
    order = []
    gateway = FakeClusterGateway()
    calls = {"n": 0}
    event = __import__("threading").Event()

    def fence():
        calls["n"] += 1
        if calls["n"] >= 3:
            raise LeaseLostError("lost")

    supervisor = ProfileSupervisor(
        _Proxy(order), _settings(), _Factory(gateway),
        run_fence=Fence(event, fence))
    reference = _Reference(order)
    with pytest.raises(LeaseLostError):
        supervisor.ensure(_profile(), reference)
    assert "publish" in order
    assert "drain" in order and "delete" in order
    assert gateway.leases == {}


def test_hold_assert_live_raises_after_takeover_and_releases():
    gateway = FakeClusterGateway()
    supervisor = ProfileSupervisor(_Proxy([]), _settings(),
                                   _Factory(gateway))
    handle = supervisor.hold("work")
    handle.assert_live()
    assert gateway.leases, "hold acquires the profile Lease"
    gateway.leases.clear()  # a takeover removed the Lease
    with pytest.raises(LeaseLostError):
        handle.assert_live()
    handle.__exit__(None, None, None)


def _session_with_profile(tmp_path):
    import asyncio
    import json

    from fabriek.plugin import BackendOpenRequest, PrepareRequest
    from fabriek_kubernetes.provider import KubernetesBackendProvider
    from tests.support.unit15_fake_gateway import FakeClusterGateway

    gateway = FakeClusterGateway()
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")

    class _Factory:
        def create(self, credentials):
            return gateway

    config = PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE, "proxy_image": _IMAGE,
        "egress_profiles": {"work": {"targets": ["example.com"]}},
        "egress_profile": "work"})
    policy = json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."], "steps": {}})
    session = KubernetesBackendProvider(client_factory=_Factory()).open(
        BackendOpenRequest(run_id="ws", workspace=str(workspace),
                           state_dir=str(tmp_path), config=config,
                           metadata={"workspace_policy": policy}))
    asyncio.run(session.prepare(PrepareRequest(
        workspace=str(workspace), state_dir=str(tmp_path))))
    return gateway, session


def test_session_never_holds_the_profile_lease(tmp_path):
    gateway, session = _session_with_profile(tmp_path)
    profile_leases = [lease for lease in gateway.leases.values()
                      if lease["state"].labels.get("fabriek.io/role")
                      == "profile-lease"]
    assert profile_leases == [], (
        "only ProfileSupervisor holds the profile Lease, and it is released")
    import asyncio
    asyncio.run(session.close())


def test_run_lease_loss_stops_the_reference_heartbeat():
    import threading
    import time

    from fabriek_kubernetes.concurrency.maintenance import (
        LeaseHeartbeat,
        ReferenceHeartbeat,
    )
    from fabriek_kubernetes.concurrency.supervisor import (
        CommandQueue,
        RunSupervisor,
    )

    class _LostGuard:
        def renew(self):
            raise RuntimeError("gone")

        def check(self):
            raise LeaseLostError("gone")

    class _Store:
        def renew(self):
            return None

        def is_live(self):
            return True

    lease_lost = threading.Event()
    reference_lost = threading.Event()
    lease_heartbeat = LeaseHeartbeat(_LostGuard(), 0.01, lease_lost)
    reference_heartbeat = ReferenceHeartbeat(_Store(), 0.01, reference_lost)
    supervisor = RunSupervisor(CommandQueue(), lease_heartbeat,
                               reference_heartbeat, lease_lost, reference_lost)
    supervisor.start_lease_heartbeat()
    supervisor.start_reference_heartbeat()
    deadline = time.monotonic() + 2.0
    while not lease_lost.is_set() and time.monotonic() < deadline:
        time.sleep(0.01)
    while (reference_heartbeat._thread is not None
           and reference_heartbeat._thread.is_alive()
           and time.monotonic() < deadline):
        time.sleep(0.01)
    supervisor.stop()
    assert lease_lost.is_set()
    assert reference_heartbeat._thread is None or not \
        reference_heartbeat._thread.is_alive(), (
        "a run-Lease loss stops the reference heartbeat immediately")
