"""Shared unit-15 test helpers.

Builds real production open requests and sessions against the test-only fake
cluster gateway. Nothing here reaches a real cluster.
"""

from __future__ import annotations

import json
from pathlib import Path

from fabriek.plugin import BackendOpenRequest, PluginConfig

from fabriek_kubernetes.provider import KubernetesBackendProvider

from unit15_fake_gateway import FakeClusterGateway, fake_client_factory

STEP_IMAGE = "ghcr.io/example/step@sha256:" + "a" * 64
TRANSFER_IMAGE = "ghcr.io/example/transfer@sha256:" + "b" * 64
PROXY_IMAGE = "ghcr.io/example/proxy@sha256:" + "c" * 64


def backend_config(tmp_path: Path, **overrides) -> dict:
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("apiVersion: v1\n")
    config = {
        "kubeconfig": str(kubeconfig),
        "namespace": "fabriek",
        "storage_class": "standard",
        "image": STEP_IMAGE,
        "transfer_image": TRANSFER_IMAGE,
    }
    config.update(overrides)
    return config


def policy(workspace: Path, state_dir: Path, *, excludes=(".git",),
           caches=(), write_paths=(".",), steps=None) -> dict:
    return {
        "format": 1,
        "state_dir": str(state_dir),
        "exclude_paths": list(excludes),
        "cache_paths": list(caches),
        "write_paths": list(write_paths),
        "steps": steps or {},
    }


def open_session(gateway: FakeClusterGateway, tmp_path: Path, *,
                 config: dict | None = None,
                 workspace_files: dict[str, str] | None = None,
                 workspace_policy: dict | None = None,
                 state_dir: Path | None = None,
                 client_factory=None):
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    for rel, content in (workspace_files or {}).items():
        target = workspace / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    state = state_dir or (tmp_path / "state")
    state.mkdir(parents=True, exist_ok=True)
    metadata = {}
    if workspace_policy is not None:
        metadata["workspace_policy"] = json.dumps(workspace_policy)
    config = config or backend_config(tmp_path)
    request = BackendOpenRequest(
        run_id="run-1", workspace=str(workspace), state_dir=str(state),
        config=PluginConfig(config), metadata=metadata)
    factory = client_factory or fake_client_factory(gateway)
    provider = KubernetesBackendProvider(client_factory=factory)
    session = provider.open(request)
    return session, request
