"""Opt-in kind proof for the generated manifests, proxy stack, and transfer.

Run with FABRIEK_UNIT15_KIND=1 and the step/transfer/proxy image variables
set. The test is skipped otherwise; a skipped run is not the real proof. It
applies the plugin-generated per-run NetworkPolicy, proxy ConfigMap, Service,
Deployment, and proxy NetworkPolicy plus a client pod, proves DNS allow, proxy
allow, direct deny, DNS-rebinding / NAT64 / 6to4 / IPv4-mapped metadata deny,
a multi-MiB binary seed round trip, and that narrowing the profile removes a
target.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

pytestmark = pytest.mark.skipif(
    os.environ.get("FABRIEK_UNIT15_KIND") != "1",
    reason="set FABRIEK_UNIT15_KIND=1 to run the kind manifest/proxy proof")


def _settings(step_image, transfer_image, proxy_image, profiles):
    from fabriek_kubernetes.settings import KubernetesSettings

    return KubernetesSettings(
        namespace="fabriek-unit15", service_account="default",
        image=step_image, transfer_image=transfer_image,
        storage_class="standard", proxy_image=proxy_image, proxy_port=8443,
        egress_profile="internet", egress_profiles=profiles)


def _client_pod(identity, step_image):
    from fabriek_kubernetes.security import (
        container_security_context, pod_security_context)

    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {
            "name": "fk-client", "namespace": identity.namespace,
            "labels": identity.labels("step"),
        },
        "spec": {
            "restartPolicy": "Never",
            "automountServiceAccountToken": False,
            "securityContext": pod_security_context(),
            "containers": [{
                "name": "client", "image": step_image,
                "imagePullPolicy": "IfNotPresent",
                "command": ["/bin/sh", "-c"], "args": ["sleep 3600"],
                "securityContext": container_security_context(),
            }],
        },
    }


def test_generated_stack_enforces_dns_proxy_and_rebinding_boundaries():
    from unit15_kind_harness import (
        apply_manifest, create_cluster, delete_cluster, exec_in_pod,
        find_pod, load_image, wait_for, wait_pod_running)

    from fabriek.plugin import BackendOpenRequest
    from fabriek_kubernetes.credentials import ClusterCredentials
    from fabriek_kubernetes.cluster.gateway import KubernetesClientFactory
    from fabriek_kubernetes.egress.profiles import EgressProfileCatalog
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.workspace.archive import WorkspaceArchive
    from fabriek_kubernetes.workspace.policy import WorkspacePolicy
    from fabriek_kubernetes.workspace.transfer import WorkspaceTransfer

    step_image = os.environ["FABRIEK_UNIT15_STEP_IMAGE"]
    transfer_image = os.environ["FABRIEK_UNIT15_TRANSFER_IMAGE"]
    proxy_image = os.environ["FABRIEK_UNIT15_PROXY_IMAGE"]
    settings = _settings(
        step_image, transfer_image, proxy_image,
        {"internet": ("example.com:443", "pypi.org:443", "localtest.me:8080")})
    cluster = create_cluster()
    renderer = ManifestRenderer()
    request = BackendOpenRequest(
        run_id="kind", workspace="/workspace", state_dir="/state")
    identity = ResourceIdentity.create(request, settings)
    namespace = settings.namespace
    try:
        for image in (step_image, transfer_image, proxy_image):
            load_image(cluster, image)
        catalog = EgressProfileCatalog.from_settings(settings)
        profile = catalog.get("internet")
        for manifest in (
                renderer.pvc(identity, settings, "1Gi"),
                renderer.network_policy(identity, settings, profile),
                renderer.proxy_config_map(profile, settings),
                renderer.proxy_service(profile, settings),
                renderer.proxy_deployment(profile, settings),
                renderer.proxy_network_policy(profile, settings),
                _client_pod(identity, step_image)):
            apply_manifest(cluster, dict(manifest))
        proxy_name = f"fk-proxy-{profile.label_value[:12]}"
        wait_for(cluster, "Deployment", proxy_name, namespace)
        wait_pod_running(cluster, "fk-client", namespace)
        proxy_url = f"http://{proxy_name}:{profile.proxy_port}"

        rc, out, _err = exec_in_pod(
            cluster, "fk-client", namespace,
            ["getent", "hosts", "kubernetes.default.svc"])
        assert rc == 0 and out.strip(), "DNS must resolve inside the run"

        rc, _out, err = exec_in_pod(
            cluster, "fk-client", namespace,
            ["curl", "-sSf", "--max-time", "15", "-x", proxy_url,
             "https://example.com"])
        assert rc == 0, f"proxy allow failed: {err}"

        rc, _out, _err = exec_in_pod(
            cluster, "fk-client", namespace,
            ["curl", "-sS", "--max-time", "5", "http://1.1.1.1"])
        assert rc != 0, "direct off-profile egress must be denied"

        # An allowlisted name that resolves to loopback must not reach a
        # local service. First start a controlled listener in the client pod
        # and prove the target is otherwise reachable, then prove the proxy
        # rejects the loopback destination.
        exec_in_pod(
            cluster, "fk-client", namespace,
            ["sh", "-c",
             "python3 -m http.server 8080 --bind 127.0.0.1 "
             ">/tmp/fk-loopback.log 2>&1 &"])
        listener_ready = False
        for _ in range(30):
            rc, _out, _err = exec_in_pod(
                cluster, "fk-client", namespace,
                ["curl", "-sSf", "--max-time", "1",
                 "http://127.0.0.1:8080/"])
            if rc == 0:
                listener_ready = True
                break
            time.sleep(0.1)
        assert listener_ready, "loopback listener must be reachable"
        rc, _out, _err = exec_in_pod(
            cluster, "fk-client", namespace,
            ["curl", "-sSf", "--max-time", "8", "-x", proxy_url,
             "http://localtest.me:8080"])
        assert rc != 0, "a DNS-rebinding name resolving to loopback must fail"

        # Prove the proxy NetworkPolicy CIDR boundary directly: run inside the
        # proxy pod (which carries the egress-proxy labels) and confirm that
        # internal, metadata, and IPv6 transition addresses never connect.
        proxy_pod = find_pod(
            cluster,
            f"fabriek.io/role=egress-proxy,"
            f"fabriek.io/profile={profile.label_value}",
            namespace)
        for target in (
                "169.254.169.254",
                "64:ff9b::7f00:1",
                "2002:7f00:1::",
                "::ffff:169.254.169.254"):
            rc, _out, _err = exec_in_pod(
                cluster, proxy_pod, namespace,
                ["python3", "-c",
                 "import socket; "
                 f"socket.create_connection(('{target}', 80), timeout=5)"])
            assert rc != 0, \
                f"{target} must be denied at the proxy network boundary"

        rc, _out, err = exec_in_pod(
            cluster, proxy_pod, namespace,
            ["python3", "-m", "fabriek.core.execution.egress_proxy", "--help"])
        assert rc == 0, f"proxy image entrypoint probe failed: {err}"

        _assert_binary_round_trip(
            cluster, settings, identity, WorkspaceArchive, WorkspacePolicy,
            WorkspaceTransfer, KubernetesClientFactory, ClusterCredentials)

        _assert_profile_narrowing(
            cluster, renderer, identity, settings, step_image, transfer_image,
            proxy_image, "fk-client", namespace, apply_manifest, wait_for,
            exec_in_pod, EgressProfileCatalog)
    finally:
        delete_cluster(cluster)


def _assert_binary_round_trip(cluster, settings, identity, WorkspaceArchive,
                              WorkspacePolicy, WorkspaceTransfer,
                              KubernetesClientFactory, ClusterCredentials):
    import tarfile
    import tempfile

    gateway = KubernetesClientFactory().create(
        ClusterCredentials(kubeconfig_path=cluster.kubeconfig))
    workspace = Path(tempfile.mkdtemp())
    payload = os.urandom(2 * 1024 * 1024)
    (workspace / "blob.bin").write_bytes(payload)
    policy = WorkspacePolicy(
        format=1, state_dir=str(workspace / "state"), exclude_paths=[".git"],
        cache_paths=[], write_paths=["."])
    archive = WorkspaceArchive()
    plan = archive.plan_local(str(workspace), policy)
    transfer = WorkspaceTransfer(gateway, settings, identity)
    stream = archive.open_seed_stream(plan)
    try:
        transfer.seed(plan, stream)
    finally:
        stream.close()
    exported = transfer.export(policy)
    try:
        assert exported.complete
        assert "blob.bin" in exported.entries
        exported.stream.seek(0)
        with tarfile.open(fileobj=exported.stream, mode="r") as tar:
            members = {
                (member.name[2:] if member.name.startswith("./")
                 else member.name): member
                for member in tar.getmembers() if member.isfile()}
            handle = tar.extractfile(members["blob.bin"])
            assert handle is not None
            assert hashlib.sha256(handle.read()).hexdigest() == \
                hashlib.sha256(payload).hexdigest()
    finally:
        exported.close()


def _assert_profile_narrowing(cluster, renderer, identity, settings,
                              step_image, transfer_image, proxy_image,
                              client, namespace, apply_manifest, wait_for,
                              exec_in_pod, EgressProfileCatalog):
    narrowed_settings = _settings(step_image, transfer_image, proxy_image,
                                  {"internet": ("pypi.org:443",)})
    narrowed = EgressProfileCatalog.from_settings(narrowed_settings).get(
        "internet")
    config = renderer.proxy_config_map(narrowed, settings)
    policy = json.loads(config["data"]["policy.json"])
    assert {target["host"] for target in policy["targets"]} == {"pypi.org"}
    for manifest in (
            renderer.network_policy(identity, settings, narrowed),
            renderer.proxy_config_map(narrowed, settings),
            renderer.proxy_service(narrowed, settings),
            renderer.proxy_deployment(narrowed, settings),
            renderer.proxy_network_policy(narrowed, settings)):
        apply_manifest(cluster, dict(manifest))
    narrowed_name = f"fk-proxy-{narrowed.label_value[:12]}"
    wait_for(cluster, "Deployment", narrowed_name, namespace)
    narrowed_url = f"http://{narrowed_name}:{narrowed.proxy_port}"
    rc, _out, _err = exec_in_pod(
        cluster, client, namespace,
        ["curl", "-sSf", "--max-time", "8", "-x", narrowed_url,
         "https://example.com"])
    assert rc != 0, "a target removed by narrowing must be denied"
