"""Fault paths: API failures, transfer failures, and reference loss."""

from __future__ import annotations

import asyncio

import pytest

from fabriek.plugin import BackendCleanupError, BackendExecutionError, PluginConfig
from fabriek_kubernetes.cleanup import CleanupCoordinator
from fabriek_kubernetes.concurrency.keys import RunKey
from fabriek_kubernetes.concurrency.lease import LeaseGuard
from fabriek_kubernetes.concurrency.references import RunReferenceStore
from fabriek_kubernetes.concurrency.supervisor import RunSupervisor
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
                    stdout=None, timeout=60):
        raise BackendExecutionError("exec stream broke")


def test_transfer_export_failure_is_loud_and_deletes_pod(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = WorkspacePolicyDecoder().decode({}, str(workspace))
    gateway = _ExecFails()
    transfer = WorkspaceTransfer(gateway, _settings(), _identity(),
                                 ManifestRenderer())
    with pytest.raises(BackendExecutionError):
        transfer.export(policy)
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


def test_supervisor_recreates_deleted_reference():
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
        supervisor = RunSupervisor(lease, reference,
                                   settings.renew_seconds)
        supervisor.start()
        gateway.config_maps.clear()
        await asyncio.sleep(0.2)
        recreated = gateway.get_config_map(reference._name(), "fabriek")
        await supervisor.stop()
        return recreated, supervisor.reference_lost

    recreated, lost = asyncio.run(scenario())
    assert recreated is not None
    assert recreated.data["state"] == "active"
    assert lost is False
