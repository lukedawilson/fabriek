"""Unit-15: the plugin-owned operator CLI."""

from __future__ import annotations

import sys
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
