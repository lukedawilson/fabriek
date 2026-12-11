"""Fault paths: API failures, transfer failures, and reference loss."""

from __future__ import annotations

import asyncio

import pytest

from fabriek.plugin import BackendCleanupError, BackendExecutionError, PluginConfig
from fabriek_kubernetes.cleanup import CleanupCoordinator
from fabriek_kubernetes.concurrency.keys import RunKey
from fabriek_kubernetes.concurrency.lease import LeaseGuard
from fabriek_kubernetes.concurrency.maintenance import (
    LeaseHeartbeat,
    ReferenceHeartbeat,
)
from fabriek_kubernetes.concurrency.references import RunReferenceStore
from fabriek_kubernetes.concurrency.supervisor import CommandQueue, RunSupervisor
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.settings import LeaseSettings, SettingsResolver
from fabriek_kubernetes.workspace.archive import WorkspaceArchive
from fabriek_kubernetes.workspace.policy import WorkspacePolicyDecoder
from fabriek_kubernetes.workspace.transfer import WorkspaceTransfer
from fabriek_kubernetes.workspace.volume import RunVolume
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


class _ExecFails(FakeClusterGateway):
    def exec_stream(self, pod, namespace, *, container, command, stdin=None,
                    stdout=None, timeout=60, binary=True):
        raise BackendExecutionError("exec stream broke")


def test_transfer_export_failure_is_loud_and_deletes_pod(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = WorkspacePolicyDecoder().decode({}, str(workspace))
    gateway = _ExecFails()
    transfer = WorkspaceTransfer(gateway, _settings(), _identity(),
                                 ManifestRenderer())
    with pytest.raises(BackendExecutionError):
        transfer.export(str(workspace), policy)
    # The transfer pod cleanup path ran even though the stream failed.
    assert gateway.list_pods("fabriek", "") == ()


def test_cleanup_failure_aggregates_listing_error():
    class _ListFails(FakeClusterGateway):
        def list_secrets(self, namespace, selector):
            raise RuntimeError("secret list failed")

    gateway = _ListFails()
    volume = RunVolume(gateway, _settings(), _identity(), ManifestRenderer())
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings())
    with pytest.raises(BackendCleanupError) as exc:
        coordinator.execute(coordinator.plan(
            export_completed=True, abandoned=False, workspace_unique=True))
    assert "secrets" in str(exc.value)


def test_supervisor_does_not_recreate_deleted_reference():
    import threading
    settings = LeaseSettings(duration_seconds=30, renew_seconds=0.05,
                             acquire_timeout_seconds=5)

    async def scenario():
        gateway = FakeClusterGateway()
        key = RunKey("c", "fabriek", "thread-2")
        lease = LeaseGuard(gateway, "fabriek", key.lease_name(), "holder",
                           settings)
        lease.acquire()
        reference = RunReferenceStore(gateway, key, "sess", "holder",
                                      settings)
        reference.publish()
        reference.activate()
        lease_lost = threading.Event()
        reference_lost = threading.Event()
        supervisor = RunSupervisor(
            CommandQueue(),
            LeaseHeartbeat(lease, settings.renew_seconds, lease_lost),
            ReferenceHeartbeat(reference, settings.renew_seconds,
                               reference_lost),
            lease_lost, reference_lost)
        supervisor.start_lease_heartbeat()
        supervisor.start_reference_heartbeat()
        gateway.config_maps.clear()
        await asyncio.sleep(0.2)
        supervisor.stop()
        return (gateway.get_config_map(reference._name(), "fabriek"),
                reference_lost.is_set(), lease_lost.is_set())

    recreated, reference_lost, lease_lost = asyncio.run(scenario())
    # The reference heartbeat never recreates a missing ConfigMap; it marks the
    # reference lost instead, and never raises a Lease loss.
    assert recreated is None
    assert reference_lost is True
    assert lease_lost is False


def _losing_session(tmp_path):
    import json
    from fabriek.plugin import BackendOpenRequest, PrepareRequest
    from fabriek_kubernetes.provider import KubernetesBackendProvider
    from tests.support.unit15_fake_gateway import FakeClusterGateway as _Fake

    gateway = _Fake()
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    image = "registry.example/step@sha256:" + "a" * 64

    class _Factory:
        def create(self, credentials):
            return gateway

    config = PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": image, "transfer_image": image})
    policy = json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."],
        "steps": {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}}})
    session = KubernetesBackendProvider(client_factory=_Factory()).open(
        BackendOpenRequest(run_id="ws", workspace=str(workspace),
                           state_dir=str(tmp_path), config=config,
                           metadata={"workspace_policy": policy}))
    asyncio.run(session.prepare(PrepareRequest(
        workspace=str(workspace), state_dir=str(tmp_path))))
    return gateway, workspace, session


def test_lease_loss_during_a_long_transfer_is_detected_at_the_next_fence(
        tmp_path):
    from fabriek.plugin import ExportRequest
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.recovery import RecoveryLedger

    import io
    import tarfile

    gateway, workspace, session = _losing_session(tmp_path)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        data = b"changed\n"
        info = tarfile.TarInfo("src/app.py")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    gateway.export_archive = buffer.getvalue()
    original = session._transfer

    class _Losing(original.__class__):
        def export(self, workspace, policy):
            archive = super().export(workspace, policy)
            session._lease_lost.set()
            return archive

    session._transfer = _Losing(
        session._gateway, session._settings, session._resource_identity,
        ManifestRenderer())
    with pytest.raises(LeaseLostError):
        asyncio.run(session.export(ExportRequest()))
    entry = RecoveryLedger(str(tmp_path)).load("ws")
    assert entry is not None and entry.export_completed is False
    try:
        session._supervisor.stop()
        session._lease.release()
        session._guard.release()
    except Exception:
        pass


def test_failed_seed_is_quarantined_and_never_reseeded(tmp_path):
    import json
    from fabriek.plugin import BackendOpenRequest, PrepareRequest
    from fabriek_kubernetes.errors import WorkspaceQuarantineError
    from fabriek_kubernetes.provider import KubernetesBackendProvider
    from tests.support.unit15_fake_gateway import FakeClusterGateway as _Fake

    class _SeedFails(_Fake):
        def exec_stream(self, pod, namespace, *, container, command,
                        stdin=None, stdout=None, timeout=60, binary=True):
            if stdin is not None:
                raise BackendExecutionError("seed upload broke")
            return super().exec_stream(
                pod, namespace, container=container, command=command,
                stdin=stdin, stdout=stdout, timeout=timeout, binary=binary)

    gateway = _SeedFails()
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    image = "registry.example/step@sha256:" + "a" * 64

    class _Factory:
        def create(self, credentials):
            return gateway

    config = PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": image, "transfer_image": image})
    policy = json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."], "steps": {}})

    def open_session():
        return KubernetesBackendProvider(client_factory=_Factory()).open(
            BackendOpenRequest(run_id="ws", workspace=str(workspace),
                               state_dir=str(tmp_path), config=config,
                               metadata={"workspace_policy": policy}))

    session = open_session()
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.prepare(PrepareRequest(
            workspace=str(workspace), state_dir=str(tmp_path))))
    seeded = gateway.seeded
    retry = open_session()
    with pytest.raises(WorkspaceQuarantineError):
        asyncio.run(retry.prepare(PrepareRequest(
            workspace=str(workspace), state_dir=str(tmp_path))))
    assert gateway.seeded == seeded, "a quarantined PVC is never re-seeded"
    assert gateway.pvcs


def _export_tar():
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        data = b"remote\n"
        info = tarfile.TarInfo("src/app.py")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_fence_failure_before_transfer_writes_nothing(tmp_path):
    from fabriek.plugin import ExportRequest
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    gateway, workspace, session = _losing_session(tmp_path)
    gateway.export_archive = _export_tar()
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio.run(session.export(ExportRequest()))
    assert (workspace / "src" / "app.py").read_text() == "initial\n"
    entry = RecoveryLedger(str(tmp_path)).load("ws")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def test_fence_failure_between_transfer_and_apply_writes_nothing(tmp_path):
    from fabriek.plugin import ExportRequest
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.recovery import RecoveryLedger

    gateway, workspace, session = _losing_session(tmp_path)
    gateway.export_archive = _export_tar()
    original = session._transfer

    class _LosingTransfer(original.__class__):
        def export(self, workspace, policy):
            archive = super().export(workspace, policy)
            session._lease_lost.set()
            return archive

    session._transfer = _LosingTransfer(
        session._gateway, session._settings, session._resource_identity,
        ManifestRenderer())
    with pytest.raises(LeaseLostError):
        asyncio.run(session.export(ExportRequest()))
    assert (workspace / "src" / "app.py").read_text() == "initial\n"
    entry = RecoveryLedger(str(tmp_path)).load("ws")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def test_fence_failure_after_apply_leaves_files_without_completion(tmp_path):
    from fabriek.plugin import ExportRequest
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    gateway, workspace, session = _losing_session(tmp_path)
    gateway.export_archive = _export_tar()
    original = session._mirror.apply

    def apply_then_lose(*args, **kwargs):
        result = original(*args, **kwargs)
        session._lease_lost.set()
        return result

    session._mirror.apply = apply_then_lose
    with pytest.raises(LeaseLostError):
        asyncio.run(session.export(ExportRequest()))
    assert (workspace / "src" / "app.py").read_text() == "remote\n"
    entry = RecoveryLedger(str(tmp_path)).load("ws")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def _dispose(session):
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
