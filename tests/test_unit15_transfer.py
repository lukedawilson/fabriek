"""Unit-15: seed and export transfer over the fake exec stream."""

from __future__ import annotations

import asyncio
import io
import sys
import tarfile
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


def test_export_archive_entries_are_normalised_from_real_tar_names(tmp_path):
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.policy import WorkspacePolicy
    from fabriek_kubernetes.workspace.transfer import WorkspaceTransfer

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, request = open_session(
        gateway, tmp_path, workspace_files={"blob.bin": "data"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    settings = SettingsResolver().resolve(request.config)
    transfer = WorkspaceTransfer(gateway, settings, session.identity)
    policy_obj = WorkspacePolicy(
        format=1, state_dir=str(state), exclude_paths=[".git"],
        cache_paths=[], write_paths=["."])
    archive = transfer.export(policy_obj)
    try:
        assert archive.complete
        assert archive.entries == ("blob.bin",)
        archive.stream.seek(0)
        with tarfile.open(fileobj=archive.stream, mode="r") as tar:
            assert "./blob.bin" in tar.getnames()
    finally:
        archive.close()


def _config(tmp_path, **overrides):
    from unit15_helpers import backend_config
    return backend_config(tmp_path, **overrides)


def test_consecutive_exports_use_unique_pod_names(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    names = []
    original = gateway.create_pod

    def capture(manifest):
        names.append(manifest["metadata"]["name"])
        original(manifest)

    gateway.create_pod = capture
    asyncio.run(session.export(ExportRequest()))
    asyncio.run(session.export(ExportRequest()))
    assert len(names) == 2
    assert names[0] != names[1]


def test_a_transfer_pod_is_deleted_when_readiness_fails(tmp_path):
    import pytest
    from fabriek.plugin import BackendExecutionError
    from unit15_helpers import backend_config, open_session
    from fabriek_kubernetes.cluster.gateway import PodState

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path,
        config=backend_config(tmp_path, timeouts={"pod_start_seconds": 0.05}),
        workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))

    def pending(manifest):
        meta = manifest["metadata"]
        gateway.pods[(meta["namespace"], meta["name"])] = PodState(
            name=meta["name"], namespace=meta["namespace"], phase="Pending",
            ready=False)

    gateway.create_pod = pending
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.prepare(
            PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    assert not [name for _ns, name in gateway.pods]


def test_a_transfer_failure_preserves_the_exec_error_and_deletion_context(tmp_path):
    import pytest
    from fabriek_kubernetes.errors import BackendStreamError

    class _Broken(FakeClusterGateway):
        fail_delete = False

        def exec_stream(self, pod, namespace, *, container, command,
                        stdin=None, stdout=None, stderr=None, timeout):
            if "-c" in command:
                raise BackendStreamError("websocket closed")
            return super().exec_stream(
                pod, namespace, container=container, command=command,
                stdin=stdin, stdout=stdout, stderr=stderr, timeout=timeout)

        def delete_pod(self, name, namespace, *, timeout=None):
            if self.fail_delete:
                raise RuntimeError("delete denied")
            return super().delete_pod(name, namespace)

    gateway = _Broken()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    gateway.fail_delete = True
    with pytest.raises(BackendStreamError) as excinfo:
        asyncio.run(session.export(ExportRequest()))
    message = str(excinfo.value)
    assert "websocket closed" in message
    assert "delete denied" in message


def test_a_failed_exec_is_a_typed_stream_error(tmp_path):
    import pytest
    from fabriek_kubernetes.errors import BackendStreamError

    class _Broken(FakeClusterGateway):
        def exec_stream(self, pod, namespace, *, container, command,
                        stdin=None, stdout=None, stderr=None, timeout):
            if "-c" in command:
                raise RuntimeError("socket lost")
            return super().exec_stream(
                pod, namespace, container=container, command=command,
                stdin=stdin, stdout=stdout, stderr=stderr, timeout=timeout)

    gateway = _Broken()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    with pytest.raises(BackendStreamError):
        asyncio.run(session.export(ExportRequest()))


def test_a_multi_mib_incompressible_binary_round_trips(tmp_path):
    import os

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    payload = os.urandom(2 * 1024 * 1024)
    workspace.mkdir()
    (workspace / "blob.bin").write_bytes(payload)
    session, _ = open_session(
        gateway, tmp_path, workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    assert gateway.volume["blob.bin"] == payload
    changed = os.urandom(2 * 1024 * 1024)
    gateway.volume["blob.bin"] = changed
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is True
    assert (workspace / "blob.bin").read_bytes() == changed


def test_export_allocation_failure_still_deletes_the_transfer_pod(tmp_path):
    import pytest
    from fabriek.plugin import BackendExecutionError
    from fabriek_kubernetes.workspace import transfer as transfer_module

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))

    def fail_mkstemp(*args, **kwargs):
        raise OSError("disk full")

    original = transfer_module.tempfile.mkstemp
    transfer_module.tempfile.mkstemp = fail_mkstemp
    try:
        with pytest.raises(BackendExecutionError, match="could not allocate"):
            asyncio.run(session.export(ExportRequest()))
    finally:
        transfer_module.tempfile.mkstemp = original
    assert not [name for _ns, name in gateway.pods]


def test_export_flushes_before_reading_the_tar_back(tmp_path):
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.policy import WorkspacePolicy
    from fabriek_kubernetes.workspace.transfer import WorkspaceTransfer

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, request = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    gateway.volume["a.txt"] = b"new"
    settings = SettingsResolver().resolve(request.config)
    transfer = WorkspaceTransfer(gateway, settings, session.identity)
    policy_obj = WorkspacePolicy(
        format=1, state_dir=str(state), exclude_paths=[".git"],
        cache_paths=[], write_paths=["."])

    original = gateway.exec_stream

    def chunked(pod, namespace, *, container, command, stdin=None,
                stdout=None, stderr=None, timeout):
        if "-c" not in command:
            return original(pod, namespace, container=container,
                            command=command, stdin=stdin, stdout=stdout,
                            stderr=stderr, timeout=timeout)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            root = tarfile.TarInfo(".")
            root.type = tarfile.DIRTYPE
            tar.addfile(root)
            info = tarfile.TarInfo("./a.txt")
            data = b"new"
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        raw = buffer.getvalue()
        for index in range(0, len(raw), 7):
            stdout.write(raw[index:index + 7])
        return 0

    gateway.exec_stream = chunked
    archive = transfer.export(policy_obj)
    try:
        assert archive.complete
        assert archive.entries == ("a.txt",)
    finally:
        archive.close()
