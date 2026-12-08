"""Opt-in real AKS proof: prepare, execute, logs, binary seed, export, prune.

Run with FABRIEK_UNIT15_AKS=1 and the variables named in ``_required`` set. A
skipped run is not the real proof. The test drives the production
``KubernetesBackendProvider`` session: an 8 MiB incompressible binary is
verified inside the Job and again after export, two executes produce ordered
LogEvents, a seeded file deleted remotely is removed locally, a local extra
under a write path survives, off-profile public and metadata egress fail, run
resources are cleaned up, and ``egress prune`` removes the proxy stack.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

pytestmark = pytest.mark.skipif(
    os.environ.get("FABRIEK_UNIT15_AKS") != "1",
    reason="set FABRIEK_UNIT15_AKS=1 to run the real AKS proof")


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"{name} is required for the AKS proof")
    return value


def _connect_command(host: str, port: int = 80) -> str:
    return (
        "python3 -c \"import socket; "
        f"socket.create_connection(('{host}', {port}), timeout=5)\"")


async def _collect(session, events):
    async for event in session.logs():
        events.append(event)


def test_real_aks_prepare_execute_logs_export_prune_and_cleanup(tmp_path):
    from fabriek.plugin import (
        BackendOpenRequest, ExecutionRequest, ExportRequest, PluginConfig,
        PrepareRequest)
    from fabriek_kubernetes.cli import OperatorCli
    from fabriek_kubernetes.cluster.gateway import KubernetesClientFactory
    from fabriek_kubernetes.credentials import ClusterCredentials
    from fabriek_kubernetes.egress.profiles import EgressProfileCatalog
    from fabriek_kubernetes.provider import KubernetesBackendProvider
    from fabriek_kubernetes.settings import SettingsResolver

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    payload = os.urandom(8 * 1024 * 1024)
    (workspace / "blob.bin").write_bytes(payload)
    (workspace / "seed.txt").write_text("seed\n")
    state = tmp_path / "state"
    config = {
        "kubeconfig": _required("FABRIEK_UNIT15_AKS_KUBECONFIG"),
        "namespace": _required("FABRIEK_UNIT15_AKS_NAMESPACE"),
        "storage_class": _required("FABRIEK_UNIT15_AKS_STORAGE_CLASS"),
        "image": _required("FABRIEK_UNIT15_AKS_STEP_IMAGE"),
        "transfer_image": _required("FABRIEK_UNIT15_AKS_TRANSFER_IMAGE"),
        "proxy_image": _required("FABRIEK_UNIT15_AKS_PROXY_IMAGE"),
        "egress_profile": "internet",
        "egress_profiles": {"internet": ["pypi.org:443"]},
    }
    policy = {
        "format": 1, "state_dir": str(state),
        "exclude_paths": [".git"], "cache_paths": [],
        "write_paths": ["."],
        "steps": {"verify": {"mounts": [{"path": ".", "mode": "rw"}]}},
    }
    request = BackendOpenRequest(
        run_id="aks-proof", workspace=str(workspace), state_dir=str(state),
        config=PluginConfig(config),
        metadata={"workspace_policy": json.dumps(policy)})
    session = KubernetesBackendProvider().open(request)
    digest = hashlib.sha256(payload).hexdigest()
    events: list = []

    async def scenario():
        collector = asyncio.create_task(_collect(session, events))
        try:
            await session.prepare(
                PrepareRequest(workspace=str(workspace), state_dir=str(state)))
            first = await session.execute(ExecutionRequest(
                command=(
                    "test \"$(sha256sum blob.bin | cut -d' ' -f1)\" = "
                    f"{digest} && printf first"),
                step="verify", cwd=str(workspace)))
            assert first.exit_code == 0, first.stdout
            second = await session.execute(ExecutionRequest(
                command="printf second", step="verify", cwd=str(workspace)))
            assert second.exit_code == 0, second.stdout
            assert first.stdout == "first"
            assert second.stdout == "second"
            removed = await session.execute(ExecutionRequest(
                command="rm -f seed.txt", step="verify", cwd=str(workspace)))
            assert removed.exit_code == 0
            public = await session.execute(ExecutionRequest(
                command=_connect_command("1.1.1.1"), step="verify",
                cwd=str(workspace)))
            assert public.exit_code != 0, \
                "off-profile public egress must be denied"
            metadata = await session.execute(ExecutionRequest(
                command=_connect_command("169.254.169.254"), step="verify",
                cwd=str(workspace)))
            assert metadata.exit_code != 0, \
                "metadata egress must be denied"
            (workspace / "extra.txt").write_text("keep me")
            report = await session.export(ExportRequest())
            assert report.exported is True
        finally:
            await session.close()
        await collector

    asyncio.run(scenario())

    assert not (workspace / "seed.txt").exists()
    assert (workspace / "extra.txt").read_text() == "keep me"
    assert hashlib.sha256((workspace / "blob.bin").read_bytes()).hexdigest() \
        == digest

    sequences = [event.sequence for event in events]
    assert sequences == sorted(sequences)
    assert len(sequences) == len(set(sequences))
    created = [event for event in events
               if event.message.startswith("job created")]
    finished = [event for event in events
                if event.message.startswith("execute finished")]
    assert len(created) >= 2 and len(finished) >= 2
    assert created[0].sequence < created[1].sequence
    assert finished[0].sequence < created[1].sequence

    settings = SettingsResolver().resolve(PluginConfig(config))
    identity = session.identity
    gateway = KubernetesClientFactory().create(
        ClusterCredentials(kubeconfig_path=config["kubeconfig"]))
    assert gateway.list_jobs(
        settings.namespace, identity.selector(role="step")) == ()
    assert gateway.list_pods(
        settings.namespace, identity.selector(role="step")) == ()
    assert gateway.get_pvc(identity.name("pvc"), settings.namespace) is None

    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    prune_config = dict(config)
    prune_config.pop("egress_profile", None)
    prune_config["egress_profiles"] = {}
    prune_settings = SettingsResolver().resolve(PluginConfig(prune_config))
    exit_code = OperatorCli(
        gateway=gateway, settings=prune_settings,
        state_dir=str(state)).prune_egress(None)
    assert exit_code == 0
    proxy_name = f"fk-proxy-{profile.label_value[:12]}"
    assert gateway.get_deployment(proxy_name, settings.namespace) is None
    assert gateway.get_service(proxy_name, settings.namespace) is None
    assert gateway.get_config_map(proxy_name, settings.namespace) is None
    assert gateway.get_network_policy(proxy_name, settings.namespace) is None
