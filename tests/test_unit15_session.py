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
        self.current = FakeClusterGateway()

    def create(self, credentials):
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


def _prepare(session, name):
    return asyncio_run(session.prepare(PrepareRequest(
        workspace=str(session._workspace), state_dir=str(
            session._open_request.state_dir))))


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


def test_provision_fence_failure_creates_no_job_and_preserves_pvc(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    factory = _Factory()
    session = _open(tmp_path, factory, name="provf")
    _prepare(session, "provf")
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.provision("echo hi", {}))
    assert factory.current.jobs == {}
    assert factory.current.pvcs, "the PVC is preserved on a lost Lease"
    _dispose(session)


def test_execute_fence_failure_at_start_creates_no_job(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    factory = _Factory()
    session = _open(tmp_path, factory, name="execf")
    _prepare(session, "execf")
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.execute(ExecutionRequest(
            command="printf hi", step="dev")))
    assert factory.current.jobs == {}
    _dispose(session)


def test_execute_fence_failure_after_job_preserves_the_active_job(tmp_path):
    import asyncio
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="execafter")
    _prepare(session, "execafter")

    async def run():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="sleep 0.4", step="dev", timeout=10.0)))
        deadline = asyncio.get_running_loop().time() + 2.0
        while not factory.current.jobs:
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("the Job never started")
            await asyncio.sleep(0.01)
        session._lease_lost.set()
        with pytest.raises(LeaseLostError):
            await task

    asyncio.run(run())
    assert session._jobs.active_job is not None, (
        "a fence loss after the Job finishes keeps it for the reaper")
    entry = RecoveryLedger(str(tmp_path)).load("execafter")
    assert entry is not None and entry.active_job.get("name")
    _dispose(session)


def test_export_fence_failure_does_not_record_completion(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="exportf")
    _prepare(session, "exportf")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.export(_ExportRequest()))
    entry = RecoveryLedger(str(tmp_path)).load("exportf")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def test_close_fence_failure_preserves_resources(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    factory = _Factory()
    session = _open(tmp_path, factory, name="closef")
    _prepare(session, "closef")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    pvc_name = list(factory.current.pvcs)[0]
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.close())
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None


def test_cancel_before_create_creates_no_job(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="cancelnone")
    _prepare(session, "cancelnone")
    asyncio_run(session.cancel("test"))
    assert factory.current.jobs == {}
    _dispose(session)


def test_cancel_after_create_deletes_the_active_job_once(tmp_path):
    import asyncio

    class _Counting(FakeClusterGateway):
        def __init__(self):
            super().__init__()
            self.deletes = 0

        def delete_job(self, name, namespace, *, propagation="Foreground"):
            self.deletes += 1
            return super().delete_job(name, namespace,
                                      propagation=propagation)

    factory = _Factory()
    factory.current = _Counting()
    session = _open(tmp_path, factory, name="cancelone")
    _prepare(session, "cancelone")

    async def run():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="sleep 30", step="dev", timeout=20.0)))
        while not factory.current.jobs:
            await asyncio.sleep(0.01)
        await session.cancel("test")
        with pytest.raises(BackendCancelledError):
            await task

    asyncio.run(run())
    assert factory.current.deletes == 1
    _dispose(session)


def test_delete_active_keeps_the_handle_when_the_delete_fails():
    import asyncio
    from fabriek_kubernetes.execution.jobs import JobHandle, StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    class _DeleteFails(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground"):
            raise RuntimeError("delete failed")

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = _DeleteFails()
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    finished = []
    runner = StepJobRunner(
        gateway, settings, identity, volume, LogStreamer(),
        on_finished=lambda: finished.append(True))
    runner._active = JobHandle(name="job", namespace="fabriek",
                               pod_name=None, step="dev", execution=1)
    runner._delete_active()
    assert runner.active_job is not None
    assert finished == [], "_on_finished fires only after a successful delete"


def test_wait_for_pod_checks_cancel():
    import asyncio
    from fabriek.plugin import BackendCancelledError
    from fabriek_kubernetes.execution.jobs import StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = FakeClusterGateway()
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    runner = StepJobRunner(gateway, settings, identity, volume, LogStreamer())
    runner._cancelled = True
    from fabriek_kubernetes.execution.jobs import JobSpec
    with pytest.raises(BackendCancelledError):
        asyncio.run(runner._wait_for_pod(JobSpec(role="step", command="true"),
                                         1e9))


def test_stale_holder_deleting_an_adopted_job_leaves_no_adoption(tmp_path):
    from fabriek_kubernetes.execution.jobs import JobHandle, StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.recovery import OrphanReaper, RecoveryLedger
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = FakeClusterGateway()
    gateway.create_job(ManifestRenderer().job(
        identity, settings, __import__(
            "fabriek_kubernetes.execution.jobs", fromlist=["JobSpec"]).JobSpec(
            role="step", command="sleep 30", step="dev")))
    job_name = next(iter(gateway.jobs))
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    runner = StepJobRunner(gateway, settings, identity, volume,
                           LogStreamer())
    runner._active = JobHandle(name=job_name, namespace="fabriek",
                               pod_name=None, step="dev", execution=1)
    runner._delete_active()
    assert gateway.get_job(job_name, "fabriek") is None
    ledger = RecoveryLedger(str(tmp_path))
    from fabriek_kubernetes.recovery import LedgerEntry
    entry = LedgerEntry(run="r", session="s", entry="r", namespace="fabriek",
                        resources={"all": []},
                        active_job={"name": job_name, "step": "dev",
                                    "role": "step", "execution": 1})
    ledger.save(entry)
    report = OrphanReaper(gateway, identity, ledger, settings).recover(
        entry=entry, own_claim=True)
    assert report.adopted == (), "a deleted adopted Job cannot be adopted"


def test_prepare_stores_the_seed_before_transfer(tmp_path):
    from fabriek_kubernetes.workspace.archive import SeedArchive

    factory = _Factory()
    session = _open(tmp_path, factory, name="seedsnap")
    seen = {}
    original = session._transfer.seed

    def record(plan, seed):
        seen["at_transfer"] = session._seed
        seen["seed"] = seed
        return original(plan, seed)

    session._transfer.seed = record
    _prepare(session, "seedsnap")
    assert isinstance(seen["seed"], SeedArchive)
    assert seen["at_transfer"] is seen["seed"]
    assert session._seed is seen["seed"]
    assert {entry.path for entry in session._seed.entries} >= {"src/app.py"}
    _dispose(session)


def test_export_passes_the_seed_and_fence_to_apply(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="exportargs")
    _prepare(session, "exportargs")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    seen = {}
    original = session._mirror.apply

    def record(archive, plan, policy, seed=None, fence=None):
        seen["seed"] = seed
        seen["fence"] = fence
        return original(archive, plan, policy, seed=seed, fence=fence)

    session._mirror.apply = record
    asyncio_run(session.export(_ExportRequest()))
    assert seen["seed"] is session._seed
    assert seen["fence"] is session._fence
    _dispose(session)


def test_fence_failure_before_apply_writes_nothing(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError

    factory = _Factory()
    session = _open(tmp_path, factory, name="prewrite")
    _prepare(session, "prewrite")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.export(_ExportRequest()))
    assert (tmp_path / "prewrite" / "src" / "app.py").read_text() == "initial\n"
    _dispose(session)


def test_fence_failure_after_apply_leaves_no_completion(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="postwrite")
    _prepare(session, "postwrite")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    original = session._mirror.apply

    def apply_then_lose(*args, **kwargs):
        result = original(*args, **kwargs)
        session._lease_lost.set()
        return result

    session._mirror.apply = apply_then_lose
    with pytest.raises(LeaseLostError):
        asyncio_run(session.export(_ExportRequest()))
    assert (tmp_path / "postwrite" / "src" / "app.py").read_text() == "changed\n"
    entry = RecoveryLedger(str(tmp_path)).load("postwrite")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def test_valid_empty_tar_records_completion_with_zero_writes(tmp_path):
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="emptyremote")
    _prepare(session, "emptyremote")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = b"\x00" * 1024
    report = asyncio_run(session.export(_ExportRequest()))
    assert report.exported is False
    assert "wrote=0" in report.detail
    entry = RecoveryLedger(str(tmp_path)).load("emptyremote")
    assert entry is not None and entry.export_completed is True
    _dispose(session)


def test_absent_seeded_path_is_reported_and_kept(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="absent")
    workspace = tmp_path / "absent"
    (workspace / "gone.txt").write_text("seed-gone")
    _prepare(session, "absent")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    report = asyncio_run(session.export(_ExportRequest()))
    assert (workspace / "gone.txt").read_text() == "seed-gone"
    assert "absent=1" in report.detail
    _dispose(session)
