"""Session wiring: serialization, lease loss, ledger verification, transfer."""

from __future__ import annotations

import asyncio

import pytest

from fabriek.plugin import (
    BackendConfigurationError,
    BackendExecutionError,
    BackendOpenRequest,
    ExecutionRequest,
    PluginConfig,
    PrepareRequest,
)
from fabriek_kubernetes.provider import KubernetesBackendProvider
from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
from fabriek_kubernetes.settings import SettingsResolver
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


class _Factory:
    def __init__(self) -> None:
        self.current = FakeClusterGateway()

    def create(self, credentials):
        return self.current


def _config():
    return PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE,
    })


def _policy():
    import json
    return json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."],
        "steps": {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}},
    })


def _open(tmp_path, factory, name="run"):
    workspace = tmp_path / name
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    provider = KubernetesBackendProvider(client_factory=factory)
    return provider.open(BackendOpenRequest(
        run_id=name, workspace=str(workspace), state_dir=str(tmp_path),
        config=_config(), metadata={"workspace_policy": _policy()}))


def _req(tmp_path, name="run"):
    return PrepareRequest(workspace=str(tmp_path / name),
                          state_dir=str(tmp_path))


def test_seed_streams_bytes_through_the_gateway(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    assert factory.current.seeded, "seed must pipe archive bytes to the pod"
    asyncio.run(session.close())


def test_concurrent_prepare_refused(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)

    async def run():
        return await asyncio.gather(
            session.prepare(_req(tmp_path)),
            session.prepare(_req(tmp_path)), return_exceptions=True)

    results = asyncio.run(run())
    assert any(isinstance(item, BackendExecutionError) for item in results)
    asyncio.run(session.close())


def test_overlapping_execute_refused(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))

    async def run():
        first = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 0.5", step="dev")))
        await asyncio.sleep(0.05)
        try:
            await session.execute(ExecutionRequest(command="true", step="dev"))
        except BackendExecutionError:
            refused = True
        else:
            refused = False
        await first
        return refused

    assert asyncio.run(run()) is True
    asyncio.run(session.close())


def test_lease_loss_halts_mutation(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    factory.current.leases.clear()
    with pytest.raises(BackendExecutionError):
        session._lease.renew()
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.execute(ExecutionRequest(command="true",
                                                     step="dev")))


def test_cross_cluster_ledger_refused(tmp_path):
    factory = _Factory()
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(run="run", session="old", cluster_id="other",
                            settings_hash="x", pvc_name="pvc"))
    session = _open(tmp_path, factory)
    with pytest.raises(BackendConfigurationError):
        asyncio.run(session.prepare(_req(tmp_path)))


def test_settings_hash_mismatch_refused(tmp_path):
    factory = _Factory()
    settings = SettingsResolver().resolve(_config())
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(run="run", session="old",
                            cluster_id=factory.current.cluster_identity(),
                            settings_hash="mismatch", pvc_name="pvc"))
    session = _open(tmp_path, factory)
    with pytest.raises(BackendConfigurationError):
        asyncio.run(session.prepare(_req(tmp_path)))


def test_live_pod_output_reaches_the_log_stream(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    asyncio.run(session.execute(ExecutionRequest(
        command="printf 'live-line\\n'; sleep 0.05; printf 'second-line\\n'",
        step="dev")))
    messages = [event.message for event in session._logs.retained()]
    assert any("live-line" in message for message in messages)
    assert any("second-line" in message for message in messages)
    asyncio.run(session.close())


def test_export_while_executing_is_refused(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))

    async def run():
        task = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 0.4", step="dev")))
        await asyncio.sleep(0.05)
        try:
            await session.export(_Export())
        except BackendExecutionError:
            refused = True
        else:
            refused = False
        await task
        return refused

    assert asyncio.run(run()) is True
    asyncio.run(session.close())


def _Export():
    from fabriek.plugin import ExportRequest
    return ExportRequest()


def test_commit_archive_falls_back_to_local_and_records_the_source(tmp_path):
    factory = _Factory()
    workspace = tmp_path / "run"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    provider = KubernetesBackendProvider(client_factory=factory)
    session = provider.open(BackendOpenRequest(
        run_id="run", workspace=str(workspace), state_dir=str(tmp_path),
        config=PluginConfig({
            "kubeconfig_content": "clusters: []\ncontexts: []\n",
            "namespace": "fabriek", "storage_class": "standard",
            "image": _IMAGE, "transfer_image": _IMAGE,
            "commit_archive": True}),
        metadata={"workspace_policy": _policy()}))
    asyncio.run(session.prepare(_req(tmp_path)))
    messages = [event.message for event in session._logs.retained()]
    assert any("seed_source_selected" in message for message in messages)
    assert factory.current.seeded, "the local archive is streamed as fallback"
    asyncio.run(session.close())


def test_workspace_retention_keep_preserves_the_run_resource_set(tmp_path):
    factory = _Factory()
    workspace = tmp_path / "run"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    provider = KubernetesBackendProvider(client_factory=factory)
    session = provider.open(BackendOpenRequest(
        run_id="run", workspace=str(workspace), state_dir=str(tmp_path),
        config=PluginConfig({
            "kubeconfig_content": "clusters: []\ncontexts: []\n",
            "namespace": "fabriek", "storage_class": "standard",
            "image": _IMAGE, "transfer_image": _IMAGE,
            "workspace_retention": "keep"}),
        metadata={"workspace_policy": _policy()}))
    asyncio.run(session.prepare(_req(tmp_path)))
    asyncio.run(session.execute(ExecutionRequest(command="true", step="dev")))
    pvc_name = list(factory.current.pvcs)[0]
    asyncio.run(session.close())
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None
    entry = RecoveryLedger(str(tmp_path)).load("run")
    assert entry is not None and entry.export_completed is False


def test_session_constructs_the_baseline_store_from_state_dir(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    assert str(session._baselines._root).startswith(str(tmp_path))
    asyncio.run(session.close())


def test_prepare_writes_a_complete_seed_baseline(tmp_path):
    from fabriek_kubernetes.workspace.baseline import (
        BaselineStatus, SeedBaselineStore)

    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    identity = session._resource_identity
    status = SeedBaselineStore(str(tmp_path)).status(
        identity.run, identity.session)
    assert status is BaselineStatus.COMPLETE
    asyncio.run(session.close())


def test_close_clears_the_baseline_when_resources_are_deleted(tmp_path):
    from fabriek_kubernetes.workspace.baseline import SeedBaselineStore

    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    identity = session._resource_identity
    asyncio.run(session.close())
    assert not SeedBaselineStore(str(tmp_path)).has_run(identity.run)


def test_retention_keeps_the_baseline(tmp_path):
    from fabriek_kubernetes.workspace.baseline import SeedBaselineStore

    factory = _Factory()
    workspace = tmp_path / "keep"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    provider = KubernetesBackendProvider(client_factory=factory)
    session = provider.open(BackendOpenRequest(
        run_id="keep", workspace=str(workspace), state_dir=str(tmp_path),
        config=PluginConfig({
            "kubeconfig_content": "clusters: []\ncontexts: []\n",
            "namespace": "fabriek", "storage_class": "standard",
            "image": _IMAGE, "transfer_image": _IMAGE,
            "workspace_retention": "keep"}),
        metadata={"workspace_policy": _policy()}))
    asyncio.run(session.prepare(_req(tmp_path, "keep")))
    identity = session._resource_identity
    asyncio.run(session.close())
    assert SeedBaselineStore(str(tmp_path)).has_run(identity.run)


def test_persist_ledger_never_overwrites_a_durable_pvc_uid(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    asyncio.run(session.prepare(_req(tmp_path)))
    ledger = RecoveryLedger(str(tmp_path))
    entry = ledger.load("run")
    entry.pvc_uid = "durable-uid"
    ledger.save(entry)
    session._volume.pvc_uid = "stale-in-memory-uid"
    session._persist_ledger()
    reloaded = RecoveryLedger(str(tmp_path)).load("run")
    assert reloaded.pvc_uid == "durable-uid"
    session._volume.pvc_uid = session._volume.state.uid
    asyncio.run(session.close())
