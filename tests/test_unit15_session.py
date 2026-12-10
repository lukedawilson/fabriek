"""Session lifecycle through the real production entry points."""

from __future__ import annotations

import io
import tarfile

import pytest

from fabriek.plugin import (
    BackendCancelledError,
    BackendExecutionError,
    BackendOpenRequest,
    ExecutionRequest,
    PluginConfig,
    PrepareRequest,
)
from fabriek_kubernetes.provider import KubernetesBackendProvider
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _tar(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class _Factory:
    def __init__(self) -> None:
        self.current = None

    def create(self, credentials):
        self.current = FakeClusterGateway()
        return self.current


def _config():
    return PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE,
        "egress_profiles": {"work": {"targets": ["example.com"]}},
        "egress_profile": "work",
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


def test_full_lifecycle_exports_and_cleans(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    prepared = asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "run"), state_dir=str(tmp_path))))
    assert prepared.root.endswith("run")
    result = asyncio_run(session.execute(ExecutionRequest(
        command="printf hello", step="dev")))
    assert result.exit_code == 0
    assert "hello" in result.stdout
    assert result.wrote_workspace is True
    factory.current.export_archive = _tar({"src/app.py": "updated\n"})
    report = asyncio_run(session.export(_ExportRequest()))
    assert report.exported is True
    assert (tmp_path / "run" / "src" / "app.py").read_text() == "updated\n"
    pvc_name = list(factory.current.pvcs)[0]
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None
    asyncio_run(session.close())
    assert factory.current.get_pvc(pvc_name, "fabriek") is None


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)


def _ExportRequest():
    from fabriek.plugin import ExportRequest
    return ExportRequest()


def test_execute_before_prepare_fails(tmp_path):
    factory = _Factory()
    workspace = tmp_path / "empty"
    workspace.mkdir()
    provider = KubernetesBackendProvider(client_factory=factory)
    session = provider.open(BackendOpenRequest(
        run_id="run", workspace=str(workspace), state_dir=str(tmp_path),
        config=_config(), metadata={}))
    with pytest.raises(BackendExecutionError):
        asyncio_run(session.execute(ExecutionRequest(command="true")))


def test_close_preserves_without_export(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="preserve")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "preserve"), state_dir=str(tmp_path))))
    asyncio_run(session.execute(ExecutionRequest(command="printf hi",
                                                 step="dev")))
    pvc_names = list(factory.current.pvcs)
    asyncio_run(session.close())
    assert pvc_names and factory.current.get_pvc(pvc_names[0], "fabriek")


def test_provision_empty_is_noop_and_failure_raises(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="prov")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "prov"), state_dir=str(tmp_path))))
    asyncio_run(session.provision("", {}))
    with pytest.raises(BackendExecutionError):
        asyncio_run(session.provision("false", {}))


def test_cancel_raises_backend_cancelled(tmp_path):
    """Cancellation that wins raises BackendCancelledError, never success.

    Reconciliation: the public conformance seam and the shared engine both
    require execute to finish, so ``run_conformance`` tolerates this raised
    cancel. A cancelled Job is never reported as a passing result.
    """
    factory = _Factory()
    session = _open(tmp_path, factory, name="cancel")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "cancel"), state_dir=str(tmp_path))))
    import asyncio

    async def run():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="sleep 30", step="dev", timeout=20.0)))
        await asyncio.sleep(0.05)
        await session.cancel("test")
        try:
            await asyncio.wait_for(task, timeout=5.0)
        except BackendCancelledError:
            return "cancelled"
        return "returned"

    assert asyncio.run(run()) == "cancelled"


def test_session_takes_run_lease_and_publishes_reference(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="lease")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "lease"), state_dir=str(tmp_path))))
    assert len(factory.current.leases) == 1
    references = [cm for cm in factory.current.config_maps.values()
                  if cm.labels.get("fabriek.io/role") == "run-reference"]
    assert references and references[0].data["state"] == "active"
    asyncio_run(session.close())
    assert factory.current.leases == {}
