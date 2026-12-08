"""Unit-15: the plugin-owned operator CLI."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek_kubernetes.cli import OperatorCli  # noqa: E402
from fabriek_kubernetes.settings import SettingsResolver  # noqa: E402
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402
from unit15_helpers import backend_config  # noqa: E402


def _cli(tmp_path):
    gateway = FakeClusterGateway()
    settings = SettingsResolver().resolve(backend_config(tmp_path))
    return OperatorCli(gateway=gateway, settings=settings), gateway


def test_doctor_reports_pass_lines(tmp_path, capsys):
    cli, _gateway = _cli(tmp_path)
    assert cli.main(["doctor"]) == 0
    output = capsys.readouterr().out
    assert "PASS namespace psa: restricted" in output
    assert "PASS permissions" in output


def test_doctor_fails_when_psa_is_unset(tmp_path, capsys):
    cli, gateway = _cli(tmp_path)
    gateway.namespace_labels = {}
    assert cli.main(["doctor"]) == 1
    assert "FAIL namespace psa" in capsys.readouterr().out


def test_prune_and_orphans_run(tmp_path, capsys):
    cli, _gateway = _cli(tmp_path)
    assert cli.main(["egress", "prune"]) == 0
    assert cli.main(["orphans"]) == 0
    assert "no labelled resources" in capsys.readouterr().out


def _preserved(tmp_path):
    from fabriek.plugin import BackendOpenRequest
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from unit15_helpers import policy

    gateway = FakeClusterGateway()
    settings = SettingsResolver().resolve(backend_config(tmp_path))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "a.txt").write_text("old")
    state = tmp_path / "state"
    request = BackendOpenRequest(run_id="run-1", workspace=str(workspace),
                                 state_dir=str(state))
    identity = ResourceIdentity.create(request, settings)
    pvc = identity.name("pvc")
    gateway.pvcs[(settings.namespace, pvc)] = PvcState(
        name=pvc, namespace=settings.namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    gateway.volume["a.txt"] = b"new"
    ledger = RecoveryLedger(str(state))
    ledger.save(LedgerEntry(
        scope=identity.scope, run=identity.run, session=identity.session,
        entry=identity.entry, namespace=settings.namespace, pvc_name=pvc,
        workspace=str(workspace), policy=policy(workspace, state),
        export_completed=False, abandoned=False))
    return gateway, settings, ledger, identity, pvc, workspace


def test_workspace_export_reapplies_changes_and_cleans_up(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "export", "--scope", identity.scope]) == 0
    assert (workspace / "a.txt").read_text() == "new"
    assert (settings.namespace, pvc) not in gateway.pvcs
    assert ledger.load(identity.scope) is None
    assert "exported=True" in capsys.readouterr().out


def test_workspace_abandon_deletes_without_export(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "abandon", "--scope", identity.scope]) == 0
    assert (workspace / "a.txt").read_text() == "old"
    assert (settings.namespace, pvc) not in gateway.pvcs
    assert ledger.load(identity.scope) is None


def test_egress_prune_removes_an_unreferenced_proxy(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    gateway.apply_deployment({
        "metadata": {"name": "fk-proxy-deadbeef", "namespace": settings.namespace,
                     "labels": {"fabriek.io/role": "egress-proxy",
                                "fabriek.io/profile": "deadbeef"}}})
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["egress", "prune"]) == 0
    assert "fk-proxy-deadbeef" not in gateway.deployments
    assert "removed" in capsys.readouterr().out


def test_orphans_list_subcommand_is_accepted(tmp_path, capsys):
    cli, _gateway = _cli(tmp_path)
    assert cli.main(["orphans", "list"]) == 0
    assert "no labelled resources" in capsys.readouterr().out


def test_main_wires_a_real_client_factory_through_config(tmp_path, capsys):
    import json
    from fabriek_kubernetes import cli as cli_module
    from fabriek_kubernetes.settings import SettingsResolver
    from unit15_fake_gateway import fake_client_factory

    gateway = FakeClusterGateway()
    config_path = tmp_path / "backend.json"
    config_path.write_text(json.dumps(backend_config(tmp_path)))
    original = cli_module.KubernetesClientFactory
    cli_module.KubernetesClientFactory = lambda: fake_client_factory(gateway)
    try:
        assert cli_module.main(["--config", str(config_path), "doctor"]) == 0
    finally:
        cli_module.KubernetesClientFactory = original
    assert "PASS namespace psa: restricted" in capsys.readouterr().out


def _hold_child(state_dir: Path, scope: str):
    marker = state_dir / "cli-child-acquired"
    script = (
        "import sys, time\n"
        "from fabriek_kubernetes.recovery import RecoveryLedger\n"
        "ledger = RecoveryLedger(sys.argv[1])\n"
        "ledger.acquire_scope(sys.argv[2])\n"
        "open(sys.argv[3], 'w').write('ok')\n"
        "time.sleep(30)\n"
    )
    env = dict(os.environ)
    plugin_src = str(Path(__file__).resolve().parents[1] / "plugins" /
                     "fabriek-kubernetes" / "src")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (plugin_src if not existing
                         else plugin_src + os.pathsep + existing)
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(state_dir), scope, str(marker)],
        env=env)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if marker.is_file():
            return process
        if process.poll() is not None:
            raise AssertionError(
                f"child exited before acquiring: {process.returncode}")
        time.sleep(0.02)
    process.kill()
    raise AssertionError("child did not acquire the scope within 10s")


def test_maintenance_acquires_and_releases_the_scope(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "export", "--scope", identity.scope]) == 0
    lock = (tmp_path / "state" / "fabriek-kubernetes" / "ledger" /
            f"{identity.scope}.lock")
    assert lock.is_file()


def test_maintenance_refuses_a_scope_held_by_a_live_child(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    process = _hold_child(tmp_path / "state", identity.scope)
    try:
        cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
        assert cli.main(["workspace", "export", "--scope",
                         identity.scope]) == 1
        assert "FAIL" in capsys.readouterr().err
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_maintenance_reacquires_after_the_child_exits(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    process = _hold_child(tmp_path / "state", identity.scope)
    process.terminate()
    process.wait(timeout=10)
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "export", "--scope", identity.scope]) == 0


def test_a_leftover_pid_file_does_not_block_maintenance(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    lock = (tmp_path / "state" / "fabriek-kubernetes" / "ledger" /
            f"{identity.scope}.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("999999")
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "export", "--scope", identity.scope]) == 0


def test_maintenance_refuses_an_active_job(tmp_path, capsys):
    from unit15_fake_gateway import FakeJob

    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    job = FakeJob(name=identity.name("step", step="dev", execution=1),
                  namespace=settings.namespace, command="sleep 30",
                  role="step",
                  labels=identity.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="pending", active=True)
    gateway.jobs[(settings.namespace, job.name)] = job
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "export", "--scope", identity.scope]) == 1
    assert "active Job" in capsys.readouterr().err


def test_maintenance_refuses_recorded_settings_mismatch(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    entry = ledger.load(identity.scope)
    entry.namespace = "other-namespace"
    ledger.save(entry)
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "export", "--scope", identity.scope]) == 1
    assert "FAIL" in capsys.readouterr().err


def test_abandon_preserves_the_pvc_and_ledger_after_a_failed_job_delete(tmp_path, capsys):
    from unit15_fake_gateway import FakeJob

    class _FailJob(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground",
                       timeout=None):
            raise RuntimeError("job delete denied")

    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    failing = _FailJob()
    failing.pvcs = gateway.pvcs
    failing.volume = gateway.volume
    job = FakeJob(name=identity.name("step", step="dev", execution=1),
                  namespace=settings.namespace, command="true", role="step",
                  labels=identity.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    failing.jobs[(settings.namespace, job.name)] = job
    cli = OperatorCli(gateway=failing, settings=settings, ledger=ledger)
    assert cli.main(["workspace", "abandon", "--scope", identity.scope]) == 1
    assert (settings.namespace, pvc) in failing.pvcs
    assert ledger.load(identity.scope) is not None
    assert "FAIL" in capsys.readouterr().out


def test_prune_uses_live_network_policy_profiles(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    gateway.apply_deployment({
        "metadata": {"name": "fk-proxy-live", "namespace": settings.namespace,
                     "labels": {"fabriek.io/role": "egress-proxy",
                                "fabriek.io/profile": "liveprofile"}}})
    gateway.apply_network_policy({
        "metadata": {"name": "run-netpol", "namespace": settings.namespace,
                     "labels": {"fabriek.io/role": "network-policy"}},
        "spec": {"egress": [{"to": [{"podSelector": {"matchLabels": {
            "fabriek.io/profile": "liveprofile"}}}]}]}})
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["egress", "prune"]) == 0
    assert "fk-proxy-live" in gateway.deployments


def test_prune_reports_a_deletion_failure_as_failure(tmp_path, capsys):
    gateway, settings, ledger, identity, pvc, workspace = _preserved(tmp_path)
    gateway.apply_deployment({
        "metadata": {"name": "fk-proxy-dead", "namespace": settings.namespace,
                     "labels": {"fabriek.io/role": "egress-proxy",
                                "fabriek.io/profile": "deadprofile"}}})

    def deny(name, namespace, *, timeout=None):
        raise RuntimeError("delete denied")

    gateway.delete_deployment = deny
    cli = OperatorCli(gateway=gateway, settings=settings, ledger=ledger)
    assert cli.main(["egress", "prune"]) == 1
    out = capsys.readouterr()
    assert "FAIL" in out.err
    assert "removed" not in out.out


def test_preflight_permission_set_is_exact():
    from fabriek_kubernetes.security import permission_matrix

    matrix = {(check.verb, check.group, check.resource)
              for check in permission_matrix()}
    required = {
        ("get", "", "secrets"),
        ("list", "", "secrets"),
        ("create", "", "secrets"),
        ("delete", "", "secrets"),
        ("get", "networking.k8s.io", "networkpolicies"),
        ("list", "networking.k8s.io", "networkpolicies"),
        ("create", "networking.k8s.io", "networkpolicies"),
        ("patch", "networking.k8s.io", "networkpolicies"),
        ("delete", "networking.k8s.io", "networkpolicies"),
        ("get", "batch", "jobs"),
        ("list", "batch", "jobs"),
        ("create", "batch", "jobs"),
        ("delete", "batch", "jobs"),
        ("get", "", "pods"),
        ("list", "", "pods"),
        ("create", "", "pods"),
        ("delete", "", "pods"),
        ("get", "", "pods/exec"),
        ("get", "", "pods/log"),
        ("get", "", "persistentvolumeclaims"),
        ("create", "", "persistentvolumeclaims"),
        ("patch", "", "persistentvolumeclaims"),
        ("delete", "", "persistentvolumeclaims"),
        ("get", "apps", "deployments"),
        ("list", "apps", "deployments"),
        ("create", "apps", "deployments"),
        ("patch", "apps", "deployments"),
        ("delete", "apps", "deployments"),
        ("get", "", "services"),
        ("list", "", "services"),
        ("create", "", "services"),
        ("patch", "", "services"),
        ("delete", "", "services"),
        ("get", "", "configmaps"),
        ("list", "", "configmaps"),
        ("create", "", "configmaps"),
        ("patch", "", "configmaps"),
        ("delete", "", "configmaps"),
    }
    assert matrix == required
