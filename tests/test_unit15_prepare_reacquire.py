"""Repeated prepare, lost-Lease reacquire, adoption wiring, and refusal."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from fabriek.plugin import (
    BackendConfigurationError,
    BackendOpenRequest,
    ExecutionRequest,
    PluginConfig,
    PrepareRequest,
)
from fabriek_kubernetes.cluster.gateway import LeaseState
from fabriek_kubernetes.concurrency.keys import RunKey
from fabriek_kubernetes.provider import KubernetesBackendProvider
from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


class _Factory:
    def __init__(self):
        self.current = FakeClusterGateway()

    def create(self, credentials):
        return self.current


def _config():
    return PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE,
    })


def _egress_config():
    return PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE,
        "proxy_image": _IMAGE,
        "egress_profiles": {"work": {"targets": ["example.com"]}},
        "egress_profile": "work",
    })


def _policy():
    return json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."],
        "steps": {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}},
    })


def _open(tmp_path, factory, name="run", config=None):
    workspace = tmp_path / name
    (workspace / "src").mkdir(parents=True, exist_ok=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    provider = KubernetesBackendProvider(client_factory=factory)
    return provider.open(BackendOpenRequest(
        run_id=name, workspace=str(workspace), state_dir=str(tmp_path),
        config=config or _config(),
        metadata={"workspace_policy": _policy()}))


def _req(tmp_path, name="run"):
    return PrepareRequest(workspace=str(tmp_path / name),
                          state_dir=str(tmp_path))


def _netpol_calls(gateway):
    return sum(1 for call, _ in gateway.calls if call == "apply_network_policy")


def _take_over(gateway, run="run"):
    name = RunKey("c", "fabriek", run).lease_name()
    key = next(k for k in gateway.leases if k == name)
    old = gateway.leases[key]["state"]
    gateway.leases[key] = {"manifest": {}, "state": LeaseState(
        name=key, resource_version=old.resource_version,
        holder_identity="intruder",
        renew_time="2000-01-01T00:00:00.000000Z",
        lease_duration_seconds=30,
        annotations={"fabriek.io/epoch": "5"})}


def test_repeated_prepare_returns_early_without_reseeding(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    first = asyncio.run(session.prepare(_req(tmp_path)))
    seeded = factory.current.seeded
    netpol = _netpol_calls(factory.current)
    second = asyncio.run(session.prepare(_req(tmp_path)))
    assert second.root == first.root
    assert factory.current.seeded == seeded, "the early return must not re-seed"
    assert _netpol_calls(factory.current) == netpol


def test_prepare_after_takeover_does_not_return_the_cached_workspace(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    first_epoch = session._prepared_epoch
    before = _netpol_calls(factory.current)
    _take_over(factory.current)
    asyncio.run(session.prepare(_req(tmp_path)))
    assert session._prepared_epoch != first_epoch
    assert _netpol_calls(factory.current) > before, (
        "a lost-Lease reacquire must re-ensure the profile and policy")


def test_different_ledger_run_is_refused_before_adoption(tmp_path):
    factory = _Factory()
    ledger = RecoveryLedger(str(tmp_path))
    ledger.path("run").parent.mkdir(parents=True, exist_ok=True)
    ledger.path("run").write_text(LedgerEntry(run="other").to_json())
    session = _open(tmp_path, factory)
    with pytest.raises(BackendConfigurationError):
        asyncio.run(session.prepare(_req(tmp_path)))


def test_adoption_rebuilds_claim_bound_collaborators(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    entry = RecoveryLedger(str(tmp_path)).load("run")
    assert entry is not None and entry.prepared is True
    session._adopt_prior(entry)
    assert session._reference.session_id == entry.session
    assert session._reaper._identity.session == entry.session
    assert session._profile_supervisor is not None
    asyncio.run(session.close())


def test_lost_lease_reacquire_uses_a_new_holder_and_rebuilds_supervisor(
        tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    seeded = factory.current.seeded
    old_holder = session._holder
    old_supervisor = session._supervisor
    old_heartbeat = old_supervisor.lease_heartbeat
    session._lease_lost.set()
    asyncio.run(session.prepare(_req(tmp_path)))
    assert session._holder != old_holder, "a lost Lease gets a fresh holder"
    assert session._supervisor is not old_supervisor
    assert not (old_heartbeat._thread and old_heartbeat._thread.is_alive()), (
        "the old lease heartbeat is stopped and joined")
    assert factory.current.seeded == seeded, "reacquire never re-seeds"
    assert len(factory.current.leases) == 1
    asyncio.run(session.close())


def test_lost_lease_reacquire_restores_the_claim_preservation_state(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    asyncio.run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    assert session._volume.job_started is True
    assert session._volume.workspace_may_be_unique is True
    session._lease_lost.set()
    asyncio.run(session.prepare(_req(tmp_path)))
    assert session._volume.job_started is True, (
        "same-identity rebinding must keep the prior Job-start flag")
    assert session._volume.workspace_may_be_unique is True, (
        "same-identity rebinding must keep the unique-workspace flag")
    pvc_name = next(iter(factory.current.pvcs))
    asyncio.run(session.close())
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None, (
        "an unexported workspace must be preserved after a lost-Lease "
        "reacquire")


def test_repeated_prepare_starts_only_one_lease_heartbeat(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    first = session._supervisor.lease_heartbeat
    asyncio.run(session.prepare(_req(tmp_path)))
    assert session._supervisor.lease_heartbeat is first, (
        "the early return does not rebuild the supervisor")
    assert first._thread is not None and first._thread.is_alive(), (
        "exactly one lease heartbeat is running for the session")
    asyncio.run(session.close())


def test_repeated_prepare_republishes_a_lost_reference(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, config=_egress_config())
    asyncio.run(session.prepare(_req(tmp_path)))
    gateway = factory.current
    name = session._reference._name()
    owner = session._reference.owner_token
    seeded = gateway.seeded
    gateway.config_maps.pop(name)
    session._reference_lost.set()
    asyncio.run(session.prepare(_req(tmp_path)))
    state = gateway.get_config_map(name, "fabriek")
    assert state is not None
    assert state.data["ownerToken"] == owner
    assert state.data["state"] == "active"
    assert session._reference.is_live() is True
    assert gateway.seeded == seeded, (
        "re-establishing the reference must not reseed the PVC")
    heartbeat = session._supervisor.reference_heartbeat
    assert heartbeat is not None and heartbeat._thread is not None
    assert heartbeat._thread.is_alive(), (
        "reference renewal restarts after the reference is republished")
    asyncio.run(session.close())


def test_repeated_prepare_refreshes_an_expired_reference(tmp_path):
    from fabriek_kubernetes.cluster.gateway import ConfigMapState

    factory = _Factory()
    session = _open(tmp_path, factory, config=_egress_config())
    asyncio.run(session.prepare(_req(tmp_path)))
    gateway = factory.current
    name = session._reference._name()
    cm = gateway.config_maps[name]
    data = dict(cm.data)
    data["expiresAt"] = str(int(time.time()) - 5)
    gateway.config_maps[name] = ConfigMapState(
        name=cm.name, resource_version=cm.resource_version, data=data,
        labels=cm.labels)
    assert session._reference.is_live() is False
    asyncio.run(session.prepare(_req(tmp_path)))
    refreshed = gateway.get_config_map(name, "fabriek")
    assert refreshed is not None
    assert int(refreshed.data["expiresAt"]) > int(time.time())
    assert session._reference.is_live() is True
    asyncio.run(session.close())
