"""Seed failure quarantine, retry refusal, reset deletion, and unledgered PVCs."""

from __future__ import annotations

import asyncio
import json

import pytest

from fabriek.plugin import (
    BackendExecutionError,
    BackendOpenRequest,
    PluginConfig,
    PrepareRequest,
)
from fabriek_kubernetes.cli import OperatorCli
from fabriek_kubernetes.errors import WorkspaceQuarantineError
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.provider import KubernetesBackendProvider
from fabriek_kubernetes.recovery import OrphanReaper, RecoveryLedger
from fabriek_kubernetes.workspace.baseline import SeedBaselineStore
from fabriek_kubernetes.settings import SettingsResolver
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


class _SeedFails(FakeClusterGateway):
    def exec_stream(self, pod, namespace, *, container, command, stdin=None,
                    stdout=None, timeout=60, binary=True):
        if stdin is not None:
            raise BackendExecutionError("seed upload broke")
        return super().exec_stream(
            pod, namespace, container=container, command=command,
            stdin=stdin, stdout=stdout, timeout=timeout, binary=binary)


class _Factory:
    def __init__(self, gateway):
        self.current = gateway

    def create(self, credentials):
        return self.current


def _raw_config():
    return {
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE,
    }


def _policy():
    return json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."],
        "steps": {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}},
    })


def _open(tmp_path, factory, name="run"):
    workspace = tmp_path / name
    (workspace / "src").mkdir(parents=True, exist_ok=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    provider = KubernetesBackendProvider(client_factory=factory)
    return provider.open(BackendOpenRequest(
        run_id=name, workspace=str(workspace), state_dir=str(tmp_path),
        config=PluginConfig(_raw_config()),
        metadata={"workspace_policy": _policy()}))


def _req(tmp_path, name="run"):
    return PrepareRequest(workspace=str(tmp_path / name),
                          state_dir=str(tmp_path))


def _failed_seed(tmp_path):
    gateway = _SeedFails()
    session = _open(tmp_path, _Factory(gateway))
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.prepare(_req(tmp_path)))
    ledger = RecoveryLedger(str(tmp_path))
    entry = ledger.load("run")
    return gateway, session, ledger, entry


def test_seed_failure_quarantines_and_preserves_the_pvc(tmp_path):
    gateway, _session, ledger, entry = _failed_seed(tmp_path)
    assert gateway.pvcs, "the PVC is preserved, not deleted"
    pvc = next(iter(gateway.pvcs.values()))
    assert pvc.annotations.get("fabriek.io/quarantine") == "run"
    assert entry is not None
    assert entry.prepared is False and entry.prepared_generation == 0
    assert entry.quarantine is True
    from fabriek_kubernetes.workspace.baseline import (
        BaselineStatus, SeedBaselineStore)
    assert SeedBaselineStore(str(tmp_path)).status(
        "run", entry.session) is BaselineStatus.FAILED


def test_retry_of_a_quarantined_pvc_names_reset(tmp_path):
    _gateway, _session, _ledger, _entry = _failed_seed(tmp_path)
    session = _open(tmp_path, _Factory(_gateway))
    with pytest.raises(WorkspaceQuarantineError) as exc:
        asyncio.run(session.prepare(_req(tmp_path)))
    assert "workspace reset" not in str(exc.value)
    assert "reset --run run" in str(exc.value)


def _config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_raw_config()), encoding="utf-8")
    return str(path)


def test_reset_deletes_a_quarantined_pvc_without_export(tmp_path, capsys):
    gateway, _session, ledger, entry = _failed_seed(tmp_path)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path), "reset", "--run", "run"])
    assert code == 0
    assert gateway.pvcs == {}, "reset is the only delete path for quarantine"
    assert ledger.load("run") is None


def test_export_and_abandon_refuse_a_quarantined_ledger(tmp_path, capsys):
    gateway, _session, _ledger, _entry = _failed_seed(tmp_path)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    for action in ("export", "abandon"):
        code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                         str(tmp_path), "workspace", action, "--run", "run"])
        out = capsys.readouterr().out
        assert code == 1
        assert "workspace reset" not in out
        assert "reset --run run" in out
    assert gateway.pvcs, "export and abandon never delete a quarantined PVC"


def test_legacy_entry_without_export_is_not_reset_eligible(tmp_path, capsys):
    gateway = FakeClusterGateway()
    settings = SettingsResolver().resolve(PluginConfig(_raw_config()))
    identity = ResourceIdentity(run="run", session="s", entry="run",
                                namespace="fabriek")
    gateway.create_pvc(ManifestRenderer().pvc(identity, settings, "1Gi"))
    ledger = RecoveryLedger(str(tmp_path))
    from fabriek_kubernetes.recovery import LedgerEntry
    ledger.save(LedgerEntry(
        run="run", session="s", entry="run", namespace="fabriek",
        pvc_name=identity.name("pvc"), prepared=None,
        cluster_id=gateway.cluster_identity(),
        settings_hash=settings.settings_hash()))
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path), "reset", "--run", "run"])
    out = capsys.readouterr().out
    assert code == 1
    assert "refusing to delete" in out
    assert gateway.pvcs


def test_recover_unledgered_records_a_quarantined_claim(tmp_path):
    gateway = FakeClusterGateway()
    settings = SettingsResolver().resolve(PluginConfig(_raw_config()))
    identity = ResourceIdentity(run="run-x", session="sess-1", entry="run-x",
                                namespace="fabriek")
    pvc = gateway.create_pvc(
        ManifestRenderer().pvc(identity, settings, "1Gi"))
    ledger = RecoveryLedger(str(tmp_path))
    foreign = ResourceIdentity(run="run-x", session="sess-2", entry="run-x",
                               namespace="fabriek")
    report = OrphanReaper(gateway, foreign, ledger, settings,
                          SeedBaselineStore(str(tmp_path))).recover()
    entry = ledger.load("run-x")
    assert entry is not None
    assert entry.quarantine is True
    assert entry.pvc_uid == pvc.uid
    assert entry.session == "sess-1"
    assert entry.cluster_id == gateway.cluster_identity()
    assert gateway.pvcs, "an unledgered PVC is preserved, never deleted"
    assert identity.name("pvc") in report.preserved


def test_reset_refuses_a_pvc_recreated_after_unledgered_discovery(tmp_path,
                                                               capsys):
    from fabriek_kubernetes.cluster.gateway import PvcState

    gateway = FakeClusterGateway()
    settings = SettingsResolver().resolve(PluginConfig(_raw_config()))
    identity = ResourceIdentity(run="run-x", session="sess-1", entry="run-x",
                                namespace="fabriek")
    created = gateway.create_pvc(
        ManifestRenderer().pvc(identity, settings, "1Gi"))
    ledger = RecoveryLedger(str(tmp_path))
    foreign = ResourceIdentity(run="run-x", session="sess-2", entry="run-x",
                               namespace="fabriek")
    OrphanReaper(gateway, foreign, ledger, settings,
                 SeedBaselineStore(str(tmp_path))).recover()
    gateway.pvcs[created.name] = PvcState(
        name=created.name, namespace=created.namespace,
        requested_size=created.requested_size,
        bound_size=created.bound_size, phase=created.phase,
        storage_class=created.storage_class, uid="uid-replacement",
        labels=dict(created.labels),
        annotations=dict(created.annotations))
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path), "reset", "--run", "run-x"])
    out = capsys.readouterr().out
    assert code == 1
    assert "recreated with UID" in out
    assert gateway.get_pvc(created.name, "fabriek") is not None


def _release_without_cleanup(session):
    try:
        session._supervisor.stop()
    except Exception:
        pass
    try:
        session._lease.release()
    except Exception:
        pass
    try:
        session._guard.release()
    except Exception:
        pass


def test_crash_after_the_prepared_annotation_is_promoted(tmp_path):
    gateway = FakeClusterGateway()
    session = _open(tmp_path, _Factory(gateway))
    asyncio.run(session.prepare(_req(tmp_path)))
    ledger = RecoveryLedger(str(tmp_path))
    entry = ledger.load("run")
    assert entry is not None and entry.prepared is True
    entry.prepared = False
    entry.prepared_generation = 0
    ledger.save(entry)
    seeded = gateway.seeded
    _release_without_cleanup(session)
    retry = _open(tmp_path, _Factory(gateway))
    asyncio.run(retry.prepare(_req(tmp_path)))
    assert gateway.seeded == seeded, (
        "the annotation generation is adopted without re-seeding")
    promoted = RecoveryLedger(str(tmp_path)).load("run")
    assert promoted.prepared is True
    assert not gateway.pvcs[next(iter(gateway.pvcs))].annotations.get(
        "fabriek.io/quarantine")
    asyncio.run(retry.close())


def test_crash_after_a_complete_baseline_is_promoted_not_quarantined(tmp_path):
    from fabriek_kubernetes.recovery import LedgerEntry
    from fabriek_kubernetes.workspace.baseline import BaselineClaim

    gateway = FakeClusterGateway()
    session = _open(tmp_path, _Factory(gateway))
    identity = session._resource_identity
    settings = session._settings
    manifest = ManifestRenderer().pvc(identity, settings, "1Gi")
    pvc = gateway.create_pvc(manifest)
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        run="run", session=identity.session, entry=identity.entry,
        namespace="fabriek", pvc_name=identity.name("pvc"),
        cluster_id=gateway.cluster_identity(),
        settings_hash=settings.settings_hash(),
        prepared=False, prepared_generation=0, quarantine=False))
    claim = BaselineClaim(
        run="run", session=identity.session, entry=identity.entry,
        namespace="fabriek", cluster_id=gateway.cluster_identity(),
        settings_hash=settings.settings_hash(),
        workspace=str(tmp_path / "run"), pvc_name=identity.name("pvc"),
        pvc_uid=pvc.uid)
    SeedBaselineStore(str(tmp_path)).adopt_empty(claim)
    asyncio.run(session.prepare(_req(tmp_path)))
    pvc = gateway.get_pvc(identity.name("pvc"), "fabriek")
    assert pvc.annotations.get("fabriek.io/prepared") is not None
    assert not pvc.annotations.get("fabriek.io/quarantine")
    assert gateway.seeded == b"", "a promoted baseline is never re-seeded"
    entry = RecoveryLedger(str(tmp_path)).load("run")
    assert entry.prepared is True
    asyncio.run(session.close())
