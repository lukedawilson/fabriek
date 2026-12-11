"""Operator CLI: doctor, orphans, workspace export/abandon, egress prune."""

from __future__ import annotations

import io
import json
import tarfile

from fabriek.plugin import PluginConfig
from fabriek_kubernetes.cli import OperatorCli
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
from fabriek_kubernetes.settings import SettingsResolver
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


class _Factory:
    def __init__(self, gateway):
        self.gateway = gateway

    def create(self, credentials):
        return self.gateway


def _raw_config():
    return {
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE, "proxy_image": _IMAGE,
        "egress_profiles": {"work": {"targets": ["example.com"]}},
        "egress_profile": "work",
    }


def _config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(_raw_config()), encoding="utf-8")
    return str(path)


def _tar(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _settings():
    return SettingsResolver().resolve(PluginConfig(_raw_config()))


def _seed_ledger(tmp_path, gateway, *, pvc=True):
    settings = _settings()
    identity = ResourceIdentity(run="run-1", session="sess-1",
                                entry="run-1", namespace="fabriek")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "src").mkdir()
    (workspace / "src" / "app.py").write_text("local\n")
    ledger = RecoveryLedger(str(tmp_path / "state"))
    entry = LedgerEntry(
        run="run-1", session="sess-1", entry="run-1", namespace="fabriek",
        pvc_name=identity.name("pvc"), workspace=str(workspace),
        cluster_id=gateway.cluster_identity(),
        settings_hash=settings.settings_hash(),
        policy={
            "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
            "cache_paths": [], "write_paths": ["."], "steps": {}},
        resources={"all": [identity.name("pvc")]})
    ledger.save(entry)
    if pvc:
        gateway.create_pvc(
            ManifestRenderer().pvc(identity, settings, "1Gi"))
    return entry, workspace, ledger


def test_doctor_reports_pass_lines(tmp_path, capsys):
    gateway = FakeClusterGateway()
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "doctor"])
    out = capsys.readouterr().out
    assert code == 0
    for name in ("server-version", "namespace", "psa", "storage-class",
                 "permissions", "version-matrix"):
        assert f"PASS {name}" in out


def test_list_orphans_uses_the_ledger(tmp_path, capsys):
    gateway = FakeClusterGateway()
    _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "orphans", "list"])
    out = capsys.readouterr().out
    assert code == 0
    assert "run-1" in out


def test_workspace_export_then_deletes_preserved_resources(tmp_path, capsys):
    gateway = FakeClusterGateway(export_archive=_tar(
        {"src/app.py": "remote-update\n"}))
    entry, workspace, ledger = _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    assert code == 0
    assert (workspace / "src" / "app.py").read_text() == "remote-update\n"
    assert gateway.get_pvc(entry.pvc_name, "fabriek") is None
    assert ledger.load("run-1") is None


def test_workspace_abandon_deletes_without_export(tmp_path, capsys):
    gateway = FakeClusterGateway()
    entry, workspace, ledger = _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "abandon",
                     "--run", "run-1"])
    assert code == 0
    assert (workspace / "src" / "app.py").read_text() == "local\n"
    assert gateway.get_pvc(entry.pvc_name, "fabriek") is None
    assert ledger.load("run-1") is None


def test_prune_egress_removes_unreferenced_stack(tmp_path, capsys):
    gateway = FakeClusterGateway()
    gateway.apply_deployment({
        "metadata": {"name": "fk-proxy-abc", "namespace": "fabriek",
                     "labels": {"fabriek.io/role": "egress-proxy",
                                "fabriek.io/profile": "abc",
                                "fabriek.io/profile-name": "work"}}})
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "egress", "prune"])
    assert code == 0
    assert gateway.list_deployments(
        "fabriek", "fabriek.io/role=egress-proxy") == ()


def test_failed_export_keeps_preserved_pvc(tmp_path, capsys):
    class _ExecFails(FakeClusterGateway):
        def exec_stream(self, pod, namespace, *, container, command,
                        stdin=None, stdout=None, timeout=60, binary=True):
            from fabriek.plugin import BackendExecutionError
            raise BackendExecutionError("stream broke")

    gateway = _ExecFails()
    entry, _workspace, ledger = _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    assert code == 1
    assert gateway.get_pvc(entry.pvc_name, "fabriek") is not None
    assert ledger.load("run-1") is not None


def test_bad_config_reports_fail_without_a_traceback(tmp_path, capsys):
    path = tmp_path / "broken.json"
    path.write_text("{ this is not json", encoding="utf-8")
    code = OperatorCli().main(["--config", str(path), "doctor"])
    out = capsys.readouterr().out
    assert code == 1
    assert out.startswith("FAIL:")
    assert "Traceback" not in out


def test_missing_config_file_reports_fail_without_a_traceback(tmp_path,
                                                              capsys):
    code = OperatorCli().main(
        ["--config", str(tmp_path / "missing.json"), "doctor"])
    out = capsys.readouterr().out
    assert code == 1
    assert out.startswith("FAIL:")
    assert "Traceback" not in out


def test_reset_deletes_an_exported_run(tmp_path, capsys):
    gateway = FakeClusterGateway()
    entry, _workspace, ledger = _seed_ledger(tmp_path, gateway)
    entry.export_completed = True
    ledger.save(entry)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "reset"])
    assert code == 0
    assert gateway.get_pvc(entry.pvc_name, "fabriek") is None
    assert ledger.load("run-1") is None


def test_reset_refuses_a_preserved_run_without_export(tmp_path, capsys):
    gateway = FakeClusterGateway()
    entry, _workspace, ledger = _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "reset"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL" in out and "run-1" in out
    assert gateway.get_pvc(entry.pvc_name, "fabriek") is not None
    assert ledger.load("run-1") is not None


class _LeaseRecording(FakeClusterGateway):
    def __init__(self):
        super().__init__()
        self.lease_manifests = []

    def create_lease(self, manifest):
        self.lease_manifests.append(manifest)
        return super().create_lease(manifest)


def test_maintenance_commands_label_and_stop_the_run_lease(tmp_path, capsys,
                                                          monkeypatch):
    from fabriek_kubernetes.concurrency.maintenance import LeaseHeartbeat

    started = []
    original_start = LeaseHeartbeat.start

    def recording_start(self):
        started.append(self)
        return original_start(self)

    monkeypatch.setattr(LeaseHeartbeat, "start", recording_start)
    gateway = _LeaseRecording()
    _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "abandon",
                     "--run", "run-1"])
    assert code == 0
    assert gateway.lease_manifests, "the command takes the run Lease"
    labels = gateway.lease_manifests[0]["metadata"]["labels"]
    assert labels["fabriek.io/run"] == "run-1"
    assert labels["fabriek.io/profile"] == "work"
    assert started, "the command renews the run Lease on a heartbeat"
    for heartbeat in started:
        assert (heartbeat._thread is None
                or not heartbeat._thread.is_alive()), (
            "the heartbeat is stopped and joined before release")


def test_export_acquires_the_lease_before_loading_the_ledger(
        tmp_path, monkeypatch, capsys):
    gateway = _LeaseRecording()
    _seed_ledger(tmp_path, gateway)
    observed = []
    original = RecoveryLedger.load_verified

    def probe(self, run_id, cluster_id, settings_hash):
        observed.append(bool(gateway.leases))
        return original(self, run_id, cluster_id, settings_hash)

    monkeypatch.setattr(RecoveryLedger, "load_verified", probe)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    assert code == 0
    assert observed == [True], "the Lease is held before the ledger is read"


def test_lost_lease_prints_fail_and_returns_one(tmp_path, capsys):
    from fabriek_kubernetes.cluster.gateway import LeaseState

    class _LeaseStolen(FakeClusterGateway):
        def get_lease(self, name, namespace):
            state = super().get_lease(name, namespace)
            if state is None:
                return None
            return LeaseState(
                name=state.name, resource_version=state.resource_version,
                holder_identity="intruder", renew_time=state.renew_time,
                lease_duration_seconds=state.lease_duration_seconds,
                labels=state.labels, annotations=state.annotations)

    gateway = _LeaseStolen()
    _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL:" in out
    assert "exported run" not in out


def test_quarantined_run_prints_the_reset_instruction(tmp_path, capsys):
    gateway = FakeClusterGateway()
    entry, _workspace, ledger = _seed_ledger(tmp_path, gateway)
    entry.quarantine = True
    ledger.save(entry)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    out = capsys.readouterr().out
    assert code == 1
    assert "workspace reset --run run-1" in out


def test_reset_lock_lives_under_the_state_dir(tmp_path):
    import fcntl

    gateway = FakeClusterGateway()
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    state = tmp_path / "state"
    lock = cli._reset_lock(str(state))
    try:
        assert (state / "fabriek-kubernetes" / "locks" / "reset.lock").is_file()
    finally:
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()


def test_export_without_a_seed_keeps_local_only_files(tmp_path, capsys):
    gateway = FakeClusterGateway(export_archive=_tar(
        {"src/app.py": "remote\n"}))
    entry, workspace, ledger = _seed_ledger(tmp_path, gateway)
    (workspace / "local-only.txt").write_text("local\n")
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    out = capsys.readouterr().out
    assert code == 0
    assert (workspace / "src" / "app.py").read_text() == "remote\n"
    assert (workspace / "local-only.txt").read_text() == "local\n"
    assert "absent=unknown" in out


def test_export_of_a_valid_empty_tar_succeeds_with_zero_writes(tmp_path,
                                                             capsys):
    gateway = FakeClusterGateway(export_archive=b"\x00" * 1024)
    entry, workspace, ledger = _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    out = capsys.readouterr().out
    assert code == 0
    assert "wrote=0" in out
    assert (workspace / "src" / "app.py").read_text() == "local\n"
    assert ledger.load("run-1") is None


def test_zero_byte_export_prints_fail_and_leaves_the_ledger_unset(tmp_path,
                                                                  capsys):
    gateway = FakeClusterGateway(export_archive=b"")
    entry, _workspace, ledger = _seed_ledger(tmp_path, gateway)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL:" in out
    assert "exported run" not in out
    assert ledger.load("run-1").export_completed is False


def test_final_fence_failure_prints_fail_without_a_success_line(
        tmp_path, capsys, monkeypatch):
    from fabriek_kubernetes.cluster.gateway import LeaseState
    from fabriek_kubernetes.workspace.export import ExportMirror

    class _LateStolen(FakeClusterGateway):
        def __init__(self):
            super().__init__(export_archive=_tar({"src/app.py": "remote\n"}))
            self.stolen = False

        def get_lease(self, name, namespace):
            state = super().get_lease(name, namespace)
            if state is None or not self.stolen:
                return state
            return LeaseState(
                name=state.name, resource_version=state.resource_version,
                holder_identity="intruder", renew_time=state.renew_time,
                lease_duration_seconds=state.lease_duration_seconds,
                labels=state.labels, annotations=state.annotations)

    gateway = _LateStolen()
    _seed_ledger(tmp_path, gateway)
    original = ExportMirror.apply

    def apply_then_steal(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        gateway.stolen = True
        return result

    monkeypatch.setattr(ExportMirror, "apply", apply_then_steal)
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "--state-dir",
                     str(tmp_path / "state"), "workspace", "export",
                     "--run", "run-1"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL:" in out
    assert "exported run" not in out
    assert "export_completed" not in out


def test_doctor_checks_and_prints_every_required_verb(tmp_path, capsys):
    gateway = FakeClusterGateway()
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "doctor"])
    out = capsys.readouterr().out
    checks = {(check.verb, check.group, check.resource)
              for check in gateway.permission_checks}
    required = {
        ("create", "networking.k8s.io", "networkpolicies"),
        ("update", "networking.k8s.io", "networkpolicies"),
        ("create", "apps", "deployments"),
        ("update", "apps", "deployments"),
        ("delete", "apps", "deployments"),
        ("create", "", "services"),
        ("update", "", "services"),
        ("create", "", "configmaps"),
        ("update", "", "configmaps"),
    }
    assert required <= checks
    assert code == 0
    for verb, group, resource in required:
        label = f"{group or 'core'}/{resource}:{verb}"
        assert f"permission {label}" in out


def test_doctor_fails_when_a_target_profile_has_no_proxy_image(tmp_path,
                                                               capsys):
    raw = _raw_config()
    raw.pop("proxy_image")
    path = tmp_path / "config.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    gateway = FakeClusterGateway()
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", str(path), "doctor"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL proxy-image" in out


def test_prune_takes_only_the_profile_lease(tmp_path):
    gateway = FakeClusterGateway()
    gateway.apply_deployment({
        "metadata": {"name": "fk-proxy-abc", "namespace": "fabriek",
                     "labels": {"fabriek.io/role": "egress-proxy",
                                "fabriek.io/profile": "abc",
                                "fabriek.io/profile-name": "work"}}})
    cli = OperatorCli(gateway_factory=_Factory(gateway))
    code = cli.main(["--config", _config_file(tmp_path), "egress", "prune"])
    assert code == 0
    leases = [args[0] for call, args in gateway.calls
              if call in ("create_lease", "update_lease")]
    assert leases
    assert all(name.startswith("fk-lock-profile-") for name in leases)
    assert gateway.list_deployments(
        "fabriek", "fabriek.io/role=egress-proxy") == ()
