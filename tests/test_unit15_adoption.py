"""Cross-process re-adoption through the provider entry point.

A later process with the same run id must adopt the ledger's recorded session
identity and claim: it never creates a second PVC, never re-seeds over the
adopted claim, and attaches to the recorded active Job instead of creating a
second one. Cleanup and export use the adopted identity.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from fabriek.plugin import (
    BackendExecutionError,
    BackendOpenRequest,
    ExecutionRequest,
    ExportRequest,
    PluginConfig,
    PrepareRequest,
)
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.provider import KubernetesBackendProvider
from fabriek_kubernetes.recovery import RecoveryLedger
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
        "image": _IMAGE, "transfer_image": _IMAGE, "proxy_image": _IMAGE,
        "egress_profiles": {"work": {"targets": ["example.com"]}},
        "egress_profile": "work",
    })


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
        config=_config(), metadata={"workspace_policy": _policy()}))


def _ExportRequest():
    return ExportRequest()


def _req(tmp_path, name="run"):
    return PrepareRequest(workspace=str(tmp_path / name),
                          state_dir=str(tmp_path))


def _stage_crashed_attempt(tmp_path, factory, command="sleep 2"):
    """Prepare once, then simulate a crash with an active Job and no lease."""
    session_a = _open(tmp_path, factory)
    asyncio.run(session_a.prepare(_req(tmp_path)))
    ledger = RecoveryLedger(str(tmp_path))
    entry = ledger.load("run")
    assert entry is not None and entry.pvc_name
    adopted = ResourceIdentity(
        run=entry.run, session=entry.session, entry=entry.entry,
        namespace=entry.namespace)
    # Simulate a dead process: drop the run Lease and the local guard the OS
    # would close on exit, leaving the claim and the active Job behind.
    factory.current.leases.clear()
    session_a._guard.release()
    job_name = adopted.name("step", step="dev", execution=1)
    labels = dict(adopted.labels("step", step="dev", execution=1))
    factory.current.create_job({
        "metadata": {"name": job_name, "namespace": "fabriek",
                     "labels": labels},
        "spec": {
            "activeDeadlineSeconds": 120,
            "template": {"metadata": {"labels": labels},
                         "spec": {"containers": [
                             {"args": ["-c", command]}]}},
        },
    })
    entry.active_job = {"name": job_name, "step": "dev", "role": "step",
                        "execution": 1, "pod": job_name + "-pod"}
    ledger.save(entry)
    return entry, job_name


def test_adoption_reuses_claim_skips_seed_and_attaches_job(tmp_path):
    factory = _Factory()
    entry, job_name = _stage_crashed_attempt(tmp_path, factory)
    pvc_names = set(factory.current.pvcs)
    assert pvc_names, "the crashed attempt must have created a claim"
    seeded_bytes = factory.current.seeded

    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))

    # No second claim, no re-seed over the adopted claim.
    assert set(factory.current.pvcs) == pvc_names
    assert factory.current.seeded == seeded_bytes
    # The adopted ledger identity, not the fresh session id, owns resources.
    assert session_b._resource_identity.session == entry.session
    assert session_b._volume.pvc_name == entry.pvc_name
    # Exactly the pre-existing Job; prepare created no second Job.
    assert set(factory.current.jobs) == {job_name}

    result = asyncio.run(session_b.execute(
        ExecutionRequest(command="sleep 2", step="dev", timeout=30.0)))
    assert result.exit_code == 0
    # The execute attached to the adopted Job rather than creating a new one.
    assert set(factory.current.jobs) == {job_name}

    # Export reconciles against the prior session's baseline recorded through
    # the ledger session, even though the in-memory seed is gone.
    report = asyncio.run(session_b.export(_ExportRequest()))
    assert report.exported is True
    assert "deleted=1" in report.detail
    assert not (tmp_path / "run" / "src" / "app.py").exists()
    asyncio.run(session_b.close())
    assert factory.current.get_pvc(entry.pvc_name, "fabriek") is None


def test_export_refuses_an_adopted_job_that_is_still_active(tmp_path):
    factory = _Factory()
    _entry, job_name = _stage_crashed_attempt(tmp_path, factory,
                                              command="sleep 30")
    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))
    with pytest.raises(BackendExecutionError) as exc:
        asyncio.run(session_b.export(_ExportRequest()))
    assert job_name in str(exc.value)
    assert "moving workspace" in str(exc.value)
    saved = RecoveryLedger(str(tmp_path)).load("run")
    assert saved is not None and saved.export_completed is False
    assert (tmp_path / "run" / "src" / "app.py").read_text() == "initial\n"
    factory.current.jobs[job_name].terminate()
    factory.current.delete_job(job_name, "fabriek")
    asyncio.run(session_b.close())


def test_rebound_claim_restores_the_execution_high_water_mark(tmp_path):
    factory = _Factory()
    session_a = _open(tmp_path, factory)
    asyncio.run(session_a.prepare(_req(tmp_path)))
    asyncio.run(session_a.execute(ExecutionRequest(
        command="printf first", step="dev")))
    entry = RecoveryLedger(str(tmp_path)).load("run")
    assert entry is not None and not entry.active_job
    session_a._supervisor.stop()
    session_a._guard.release()
    factory.current.leases.clear()

    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))
    identity = session_b._resource_identity
    asyncio.run(session_b.execute(ExecutionRequest(
        command="printf second", step="dev")))
    names = set(factory.current.jobs)
    first = identity.name("step", step="dev", execution=1)
    second = identity.name("step", step="dev", execution=2)
    assert first in names, "the completed Job is retained until cleanup"
    assert second in names, "a rebound claim continues past execution 1"
    asyncio.run(session_b.close())


def test_provision_job_role_survives_into_the_ledger_and_adoption(tmp_path):
    from fabriek_kubernetes.execution.jobs import JobHandle

    factory = _Factory()
    session_a = _open(tmp_path, factory)
    asyncio.run(session_a.prepare(_req(tmp_path)))
    identity = session_a._resource_identity
    name = identity.name("provision", execution=1)
    labels = dict(identity.labels("provision", execution=1))
    factory.current.create_job({
        "metadata": {"name": name, "namespace": "fabriek",
                     "labels": labels},
        "spec": {
            "activeDeadlineSeconds": 30,
            "template": {"metadata": {"labels": labels},
                         "spec": {"containers": [
                             {"args": ["-c", "sleep 2"]}]}},
        },
    })
    session_a._record_active_job(JobHandle(
        name=name, namespace="fabriek", pod_name=name + "-pod",
        step=None, execution=1, role="provision"))
    saved = RecoveryLedger(str(tmp_path)).load("run")
    assert saved is not None
    assert saved.active_job["role"] == "provision", (
        "a provision Job must not be recorded with the step role")
    session_a._supervisor.stop()
    session_a._guard.release()
    factory.current.leases.clear()

    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))
    asyncio.run(session_b.provision("sleep 2", {}))
    assert set(factory.current.jobs) == {name}
    asyncio.run(session_b.close())


def test_adoption_mismatched_step_fails_loudly_and_preserves(tmp_path):
    factory = _Factory()
    entry, job_name = _stage_crashed_attempt(tmp_path, factory,
                                             command="sleep 5")
    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))
    with pytest.raises(BackendExecutionError):
        asyncio.run(session_b.execute(
            ExecutionRequest(command="true", step="test")))
    # The adopted Job and claim are preserved rather than guessed away.
    assert job_name in factory.current.jobs
    assert factory.current.get_pvc(entry.pvc_name, "fabriek") is not None


def test_adopted_session_has_no_seed_and_removes_no_local_only_path(tmp_path):
    factory = _Factory()
    entry, job_name = _stage_crashed_attempt(tmp_path, factory)
    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))
    assert session_b._seed is None
    workspace = tmp_path / "run"
    (workspace / "local-only.txt").write_text("local\n")
    asyncio.run(session_b.execute(
        ExecutionRequest(command="sleep 2", step="dev", timeout=30.0)))
    report = asyncio.run(session_b.export(_ExportRequest()))
    assert report.exported is True
    assert (workspace / "local-only.txt").read_text() == "local\n"
    from fabriek_kubernetes.workspace.baseline import (
        BaselineStatus, SeedBaselineStore)
    store = SeedBaselineStore(str(tmp_path))
    status = store.status(session_b._resource_identity.run,
                          session_b._resource_identity.session)
    assert status is BaselineStatus.COMPLETE, (
        "an adopted no-baseline export writes the durable empty baseline")
    from fabriek_kubernetes.workspace.baseline import (
        Baseline, SeedBaselineStore as _Store)
    loaded = _Store(str(tmp_path)).load(
        session_b._resource_identity.run,
        session_b._resource_identity.session,
        session_b._claim(session_b._volume.pvc_uid))
    assert isinstance(loaded, Baseline)
    assert loaded.header.status == "complete"
    asyncio.run(session_b.close())


def test_adopt_prior_persists_adopted_flag_and_live_uid(tmp_path):
    factory = _Factory()
    entry, job_name = _stage_crashed_attempt(tmp_path, factory)
    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))
    saved = RecoveryLedger(str(tmp_path)).load("run")
    live = factory.current.get_pvc(entry.pvc_name, "fabriek")
    assert saved.adopted is True
    assert saved.pvc_uid
    assert saved.pvc_uid == live.uid
    asyncio.run(session_b.close())


def test_adoption_flag_survives_failure_before_final_persist(tmp_path,
                                                              monkeypatch):
    factory = _Factory()
    entry, job_name = _stage_crashed_attempt(tmp_path, factory)
    session_b = _open(tmp_path, factory)

    def boom():
        raise BackendExecutionError("simulated crash after adoption")

    monkeypatch.setattr(session_b, "_ensure_profile_and_policy", boom)
    with pytest.raises(BackendExecutionError):
        asyncio.run(session_b.prepare(_req(tmp_path)))

    saved = RecoveryLedger(str(tmp_path)).load("run")
    # Adoption is durable before the risky prepare step, so a later export
    # will not refuse this run for a missing baseline.
    assert saved.adopted is True
    assert saved.pvc_uid


def test_reacquire_does_not_erase_a_durable_adoption(tmp_path):
    factory = _Factory()
    entry, job_name = _stage_crashed_attempt(tmp_path, factory)
    session_b = _open(tmp_path, factory)
    asyncio.run(session_b.prepare(_req(tmp_path)))
    assert session_b._adopted is True

    session_b._reacquire()
    assert session_b._adopted is False
    session_b._persist_ledger()

    saved = RecoveryLedger(str(tmp_path)).load("run")
    assert saved.adopted is True
    asyncio.run(session_b.close())
