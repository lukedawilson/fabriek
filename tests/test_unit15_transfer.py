"""Workspace transfer streams archive bytes through the gateway port."""

from __future__ import annotations

import io
import json
import tarfile

from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.settings import SettingsResolver
from fabriek_kubernetes.workspace.archive import WorkspaceArchive
from fabriek_kubernetes.workspace.policy import WorkspacePolicyDecoder
from fabriek_kubernetes.workspace.transfer import WorkspaceTransfer
from tests.support.unit15_fake_gateway import FakeClusterGateway
from fabriek.plugin import PluginConfig

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def _policy():
    return json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."], "steps": {}})


def _tar(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_seed_streams_exact_archive_bytes(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("hello\n")
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy()}, str(workspace))
    plan = WorkspaceArchive().plan_local(str(workspace), policy)
    stream = WorkspaceArchive().open_seed_stream(plan)
    expected = stream.stream.getvalue()
    gateway = FakeClusterGateway()
    transfer = WorkspaceTransfer(gateway, _settings(), _identity(),
                                 ManifestRenderer())
    report = transfer.seed(plan, WorkspaceArchive().open_seed_stream(plan))
    assert gateway.seeded == expected
    assert report.entries == len(plan.entries)
    assert gateway.list_pods("fabriek", "") == ()


def test_export_returns_streamed_bytes(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = WorkspacePolicyDecoder().decode(
        {"workspace_policy": _policy()}, str(workspace))
    archive_bytes = _tar({"src/app.py": "remote\n"})
    gateway = FakeClusterGateway(export_archive=archive_bytes)
    transfer = WorkspaceTransfer(gateway, _settings(), _identity(),
                                 ManifestRenderer())
    archive = transfer.export(policy)
    assert archive.size_bytes == len(archive_bytes)
    assert archive.stream.getvalue() == archive_bytes
    assert gateway.list_pods("fabriek", "") == ()
