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
        "image": _IMAGE, "transfer_image": _IMAGE,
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
                        stdin=None, stdout=None, timeout=60):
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
