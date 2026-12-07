"""Unit-15: seed and export transfer over the fake exec stream."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import ExportRequest, PrepareRequest  # noqa: E402

from unit15_fake_gateway import FakeClusterGateway  # noqa: E402
from unit15_helpers import open_session, policy  # noqa: E402


def test_prepare_seeds_the_claim_and_deletes_the_transfer_pod(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    session, request = open_session(
        gateway, tmp_path, workspace_files={"src/app.py": "print(1)\n"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    assert gateway.volume["src/app.py"] == b"print(1)\n"
    assert not any(name.startswith("fk-") and name.endswith("-transfer")
                   for _ns, name in gateway.pods)


def test_export_round_trips_a_change_into_the_local_workspace(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "a.txt").write_text("old")
    state = tmp_path / "state"
    session, _request = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "old"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    gateway.volume["a.txt"] = b"new"
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is True
    assert (workspace / "a.txt").read_text() == "new"
