"""K8s backend shapes (offline) plus real-cluster boundary tests (T2)."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import uuid

import pytest

from fabriek.cluster.k8s_backend import (K8sBackend, K8sBackendConfig,
                                         ImageReferenceError,
                                         build_network_policy,
                                         build_pod_manifest,
                                         build_provision_pod,
                                         build_workspace_pvc,
                                         decode_kubeconfig, dns_egress_rule,
                                         is_cidr, is_digest_reference,
                                         kubeconfig_from_env,
                                         pod_audit_event, require_digest,
                                         ClusterConfigError)
from fabriek.engine.isolation import SandboxExecutionRequest

DIGEST_IMAGE = ("ghcr.io/lukedawilson/fabriek/dev@sha256:"
                "029ee8ba6dec2be26828e3a145e1b13068195f5fd0d32c21e133af16b17ecbfe")


def _pod(**overrides):
    fields = dict(run_id="r1", step_name="dev", tenant_id="t", owner_id="o",
                  image=DIGEST_IMAGE, command=["true"],
                  workspace_pvc="workspace")
    fields.update(overrides)
    return build_pod_manifest(**fields)


def test_tag_only_image_is_rejected():
    assert is_digest_reference(DIGEST_IMAGE) is True
    assert is_digest_reference("ghcr.io/x/y:latest") is False
    with pytest.raises(ImageReferenceError, match="digest-pinned"):
        require_digest("ghcr.io/x/y:latest")


def test_pod_security_context_is_restricted():
    pod = _pod()
    spec = pod["spec"]
    assert spec["securityContext"]["runAsNonRoot"] is True
    assert spec["securityContext"]["runAsUser"] == 1000
    assert spec["securityContext"]["seccompProfile"] == {
        "type": "RuntimeDefault"}
    container = spec["containers"][0]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["capabilities"] == {"drop": ["ALL"]}
    assert "hostPath" not in json.dumps(pod)
    assert "privileged" not in json.dumps(pod)


def test_pod_carries_run_labels_and_pvc():
    pod = _pod()
    labels = pod["metadata"]["labels"]
    assert labels["fabriek.io/run-id"] == "r1"
    assert labels["fabriek.io/step"] == "dev"
    volume = pod["spec"]["volumes"][0]
    assert volume["persistentVolumeClaim"]["claimName"] == "workspace"


def test_pod_requires_a_command():
    with pytest.raises(ValueError):
        _pod(command=[])


def test_provision_pod_uses_shell_setup():
    pod = build_provision_pod(run_id="r1", tenant_id="t", owner_id="o",
                              image=DIGEST_IMAGE, setup_cmd='python -m pip install -e .',
                              workspace_pvc="workspace")
    assert pod["spec"]["containers"][0]["command"] == [
        "/bin/sh", "-c", 'python -m pip install -e .']

def test_network_policy_denies_all_then_allows_dns_and_cidrs():
    policy = build_network_policy(name="np", namespace="ns", run_id="r1",
                                  cidrs=["203.0.113.0/24"],
                                  internal_ports=[8080])
    spec = policy["spec"]
    assert spec["podSelector"]["matchLabels"]["fabriek.io/run-id"] == "r1"
    assert spec["policyTypes"] == ["Ingress", "Egress"]
    assert spec["ingress"] == []
    dns = spec["egress"][0]
    ports = {(port["protocol"], port["port"]) for port in dns["ports"]}
    assert ports == {("UDP", 53), ("TCP", 53)}
    cidr_rule = spec["egress"][-1]
    assert cidr_rule["to"][0]["ipBlock"]["cidr"] == "203.0.113.0/24"


def test_network_policy_rejects_a_non_cidr_entry():
    with pytest.raises(ValueError):
        build_network_policy(name="np", namespace="ns", run_id="r1",
                             cidrs=["example.com"])
    assert is_cidr("10.0.0.0/8") is True
    assert is_cidr("example.com") is False


def test_dns_rule_names_kube_dns():
    rule = dns_egress_rule()
    target = rule["to"][0]
    assert target["podSelector"]["matchLabels"]["k8s-app"] == "kube-dns"
    assert target["namespaceSelector"]["matchLabels"][
        "kubernetes.io/metadata.name"] == "kube-system"


def test_workspace_pvc_size_is_the_cap():
    manifest = build_workspace_pvc(name="workspace", namespace="ns",
                                   run_id="r1", size="80Gi")
    assert manifest["spec"]["resources"]["requests"]["storage"] == "80Gi"


def test_audit_event_tags_pod_identity():
    event = pod_audit_event(run_id="r1", step_name="dev", namespace="ns",
                            pod_name="pod-1", state="created")
    assert event["pod"] == "pod-1"
    assert event["step"] == "dev"
    assert event["namespace"] == "ns"


def test_kubeconfig_decoding_rejects_garbage():
    with pytest.raises(ClusterConfigError):
        decode_kubeconfig("not-base64")
    payload = base64.b64encode(json.dumps(
        {"clusters": [], "users": [], "contexts": []}).encode()).decode()
    assert decode_kubeconfig(payload)["clusters"] == []
    with pytest.raises(ClusterConfigError, match="FABRIEK_KUBECONFIG_B64"):
        kubeconfig_from_env("")


def test_kubeconfig_decoding_accepts_the_runbook_yaml_payload():
    """The dev cluster runbook base64-encodes `kubectl config view --raw`,
    which is YAML, not JSON."""
    server = "https://host.docker.internal:6443"
    yaml_document = (
        "apiVersion: v1\n"
        "kind: Config\n"
        "clusters:\n"
        "  - name: kind-fabriek-dev\n"
        "    cluster:\n"
        "      server: " + server + "\n"
        "contexts: []\n"
        "users: []\n"
        "current-context: kind-fabriek-dev\n")
    payload = base64.b64encode(yaml_document.encode()).decode()
    decoded = decode_kubeconfig(payload)
    assert decoded["clusters"][0]["cluster"]["server"] == server
    assert decoded["current-context"] == "kind-fabriek-dev"


def test_backend_rejects_tag_only_image_at_construction():
    config = K8sBackendConfig(namespace="ns", image="img:latest",
                              workspace_pvc="workspace", run_id="r1",
                              tenant_id="t", owner_id="o")
    with pytest.raises(ImageReferenceError):
        K8sBackend(config)


def test_declared_cloud_pin_and_version_guard():
    from pathlib import Path
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    assert 'kubernetes==36.0.3' in pyproject.read_text(encoding="utf-8")
    if importlib.util.find_spec("kubernetes") is None:
        pytest.skip("kubernetes is an optional [cloud] dependency")
    import kubernetes
    assert kubernetes.__version__ == "36.0.3"


KUBECONFIG = os.environ.get("FABRIEK_KUBECONFIG_B64")


def _cluster_ready() -> bool:
    return bool(KUBECONFIG) and importlib.util.find_spec("kubernetes") is not None


@pytest.mark.k8s
@pytest.mark.skipif(not _cluster_ready(),
                    reason="needs a prepared cluster and FABRIEK_KUBECONFIG_B64")
def test_real_cluster_provisions_namespace_pvc_and_step_pod(tmp_path):
    from kubernetes import client as k8s_client
    from kubernetes import config as k8s_config

    from tests.conftest import k8s_test_namespace

    kubeconfig = decode_kubeconfig(KUBECONFIG)
    k8s_config.load_kube_config_from_dict(kubeconfig)
    namespace, manage_namespace = k8s_test_namespace()
    config = K8sBackendConfig(
        namespace=namespace, image=DIGEST_IMAGE,
        workspace_pvc=f"workspace-{uuid.uuid4().hex[:8]}",
        run_id="r1", tenant_id="t", owner_id="o",
        audit_path=tmp_path / "audit.jsonl", kubeconfig=kubeconfig,
        timeout=300.0)
    backend = K8sBackend(config)
    try:
        backend.ensure_workspace_pvc("1Gi")
        backend.ensure_network_policy()
        result = backend.run_step(SandboxExecutionRequest(
            argv=["python3", "-c", "print('hello from a pod')"],
            cwd="/workspace", env={}, step="smoke"))
        assert result.exit_code == 0
        assert result.stdout.splitlines() == ["hello from a pod"]
        assert "b'" not in result.stdout
        events = (tmp_path / "audit.jsonl").read_text().splitlines()
        assert any(json.loads(line)["step"] == "smoke" for line in events)
    finally:
        backend.cleanup_run()
        backend.close()
        if manage_namespace:
            api = k8s_client.CoreV1Api()
            api.delete_namespace(namespace)


def test_workspace_mounts_are_strict_by_default():
    from fabriek.cluster.k8s_backend import workspace_mounts
    from fabriek.engine.mounts import Mount, MountSet

    legacy, read_only = workspace_mounts(None)
    assert read_only is False
    assert "readOnly" not in legacy[0]

    empty, read_only = workspace_mounts(MountSet())
    assert read_only is True
    assert empty[0]["readOnly"] is True

    declared = MountSet(mounts=(Mount(".", "rw"), Mount("src", "ro")))
    mounts, read_only = workspace_mounts(declared)
    assert read_only is False
    assert mounts[0]["readOnly"] is False
    sub = {m["mountPath"]: m for m in mounts if "subPath" in m}
    assert sub["/workspace/src"]["readOnly"] is True


def test_pod_manifest_uses_the_mount_set():
    from fabriek.engine.mounts import Mount, MountSet

    pod = build_pod_manifest(
        run_id="r1", step_name="dev", tenant_id="t", owner_id="o",
        image=DIGEST_IMAGE, command=["true"], workspace_pvc="workspace",
        mount_set=MountSet(mounts=(Mount(".", "rw"), Mount("out", "ro"))))
    mounts = pod["spec"]["containers"][0]["volumeMounts"]
    assert mounts[0] == {"name": "workspace", "mountPath": "/workspace",
                         "readOnly": False}
    assert any(m.get("subPath") == "out" and m["readOnly"] for m in mounts)


def test_egress_allowlist_maps_policy_to_cidrs_and_ports():
    from fabriek.cluster.k8s_backend import egress_allowlist
    from fabriek.engine.egress_policy import EgressPolicy, TargetEntry

    policy = EgressPolicy(targets=(
        TargetEntry(host="203.0.113.0/24", port=443),
        TargetEntry(host="api.example.test", port=6443)))
    cidrs, ports = egress_allowlist(
        policy, resolve=lambda host: ["198.51.100.7"])
    assert "203.0.113.0/24" in cidrs
    assert "198.51.100.7/32" in cidrs
    assert ports == (443, 6443)


def test_egress_allowlist_browser_policy_allows_all():
    from fabriek.cluster.k8s_backend import egress_allowlist
    from fabriek.engine.egress_policy import BROWSER, EgressPolicy

    cidrs, ports = egress_allowlist(EgressPolicy(policy_class=BROWSER))
    assert cidrs == ("0.0.0.0/0",)
    assert ports == ()

def test_engine_image_installs_the_cloud_extra():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert "[cloud]" in (root / "Dockerfile.engine").read_text(encoding="utf-8")


def test_workspace_archive_round_trip_skips_git(tmp_path):
    from fabriek.cluster.k8s_backend import (extract_workspace_archive,
                                             workspace_archive)

    source = tmp_path / "source"
    (source / "src").mkdir(parents=True)
    (source / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (source / "README.md").write_text("docs\n", encoding="utf-8")
    (source / ".git").mkdir()
    (source / ".git" / "config").write_text("secret\n", encoding="utf-8")

    archive = workspace_archive(source)
    destination = tmp_path / "destination"
    written = extract_workspace_archive(archive, destination)

    assert (destination / "src" / "app.py").read_text() == "print('hi')\n"
    assert (destination / "README.md").read_text() == "docs\n"
    assert not (destination / ".git").exists()
    assert all(".git" not in name for name in written)


def test_workspace_archive_rejects_traversal(tmp_path):
    import io
    import tarfile

    from fabriek.cluster.k8s_backend import extract_workspace_archive
    from fabriek.engine.isolation import SandboxError

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        archive.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(SandboxError, match="escapes"):
        extract_workspace_archive(buffer.getvalue(), tmp_path / "root")


def test_transfer_pod_mounts_the_workspace_pvc():
    from fabriek.cluster.k8s_backend import build_transfer_pod

    pod = build_transfer_pod(run_id="r1", tenant_id="t", owner_id="o",
                             image=DIGEST_IMAGE, workspace_pvc="workspace")
    assert pod["spec"]["containers"][0]["command"] == [
        "/bin/sh", "-c", "sleep 3600"]
    assert pod["spec"]["volumes"][0]["persistentVolumeClaim"] == {
        "claimName": "workspace"}
    assert pod["spec"]["serviceAccountName"] == "fabriek-sandbox"
    assert pod["metadata"]["labels"]["fabriek.io/step"] == "sync"

def test_workspace_mirror_removes_paths_deleted_in_the_pod(tmp_path):
    from fabriek.cluster.k8s_backend import (extract_workspace_mirror,
                                             workspace_archive)

    pod_workspace = tmp_path / "pod"
    pod_workspace.mkdir()
    (pod_workspace / "keep.txt").write_text("keep\n", encoding="utf-8")
    archive = workspace_archive(pod_workspace)

    clone = tmp_path / "clone"
    (clone / "sub").mkdir(parents=True)
    (clone / "keep.txt").write_text("old\n", encoding="utf-8")
    (clone / "sub" / "deleted.txt").write_text("gone\n", encoding="utf-8")
    (clone / ".git").mkdir()
    (clone / ".git" / "HEAD").write_text("ref\n", encoding="utf-8")

    extract_workspace_mirror(archive, clone)

    assert (clone / "keep.txt").read_text() == "keep\n"
    assert not (clone / "sub" / "deleted.txt").exists()
    assert not (clone / "sub").exists()
    assert (clone / ".git" / "HEAD").read_text() == "ref\n"


def test_step_logs_and_audit_are_written_to_the_run_path(tmp_path):
    config = K8sBackendConfig(
        namespace="run-ns", image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="run-1", tenant_id="t", owner_id="o",
        audit_path=tmp_path / "audit.jsonl")
    backend = K8sBackend(config, client=object())

    log_ref = backend._write_step_log("dev", "hello from the pod\n")
    assert log_ref is not None
    assert log_ref.read_text() == "hello from the pod\n"

    backend._audit(step_name="dev", pod_name="pod-dev", state="created")
    text = (tmp_path / "audit.jsonl").read_text()
    assert "pod-dev" in text
    assert '"step": "dev"' in text


def test_the_backend_never_provisions_namespace_or_rbac():
    client = _RecordingNamespaceClient()
    config = K8sBackendConfig(
        namespace="fabriek-sandbox", image=DIGEST_IMAGE,
        workspace_pvc="workspace-r1", run_id="run-1",
        tenant_id="t", owner_id="o")
    backend = K8sBackend(config, client=client)
    # The backend exposes no namespace/RBAC provisioning surface at all.
    for name in ("ensure_namespace", "ensure_rbac", "delete_namespace"):
        assert not hasattr(backend, name)
    assert backend.config.namespace == "fabriek-sandbox"
    assert client.calls == []  # the fake records only namespace/RBAC calls


def test_decode_pod_log_returns_raw_text_from_bytes():
    from fabriek.cluster.k8s_backend import decode_pod_log
    text = decode_pod_log(b"line one\nline two\nVERDICT: PASS\n")
    assert text == "line one\nline two\nVERDICT: PASS\n"
    assert text.splitlines() == ["line one", "line two", "VERDICT: PASS"]


def test_decode_pod_log_unwraps_a_bytes_repr_string():
    from fabriek.cluster.k8s_backend import decode_pod_log
    assert decode_pod_log("b'line one\\nline two\\n'") == "line one\nline two\n"


def test_decode_pod_log_passes_plain_text_through():
    from fabriek.cluster.k8s_backend import decode_pod_log
    assert decode_pod_log("already text\n") == "already text\n"


def test_a_metacharacter_command_runs_under_a_shell():
    from fabriek.cluster.workers import StepSpec, step_request

    spec = StepSpec(name="test", command="pytest tests && echo done",
                    shell=True)
    request = step_request(spec, "r1")
    assert request.argv == ["sh", "-c", "pytest tests && echo done"]


def test_the_step_timeout_reaches_the_pod_deadline():
    from fabriek.cluster.workers import StepSpec, step_request

    spec = StepSpec(name="test", command="true", shell=True, timeout=600.0)
    request = step_request(spec, "r1")
    assert request.timeout == 600.0
    pod = _pod(command=request.argv,
               active_deadline_seconds=int(request.timeout))
    assert pod["spec"]["activeDeadlineSeconds"] == 600


def test_docker_memory_suffixes_become_kubernetes_quantities():
    from fabriek.cluster.k8s_backend import translate_memory_quantity

    assert translate_memory_quantity("4g") == "4Gi"
    assert translate_memory_quantity("512m") == "512Mi"
    assert translate_memory_quantity("4Gi") == "4Gi"
    assert _pod(memory="4g")["spec"]["containers"][0]["resources"][
        "limits"]["memory"] == "4Gi"


class _FakeNetworking:
    def __init__(self, *, replace_fails=False):
        self.replace_fails = replace_fails
        self.replaced: list[dict] = []
        self.created: list[dict] = []

    def replace_namespaced_network_policy(self, name, namespace, manifest):
        self.replaced.append(manifest)
        if self.replace_fails:
            raise RuntimeError("404 not found")

    def create_namespaced_network_policy(self, namespace, manifest):
        self.created.append(manifest)


def _backend_with_networking(fake):
    config = K8sBackendConfig(
        namespace="run-ns", image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="run-1", tenant_id="t", owner_id="o", poll_interval=0.01)
    return K8sBackend(config, client=fake)


def test_network_policy_is_replaced_when_it_already_exists():
    fake = _FakeNetworking()
    backend = _backend_with_networking(fake)
    backend.ensure_network_policy()
    assert fake.replaced and not fake.created
    assert fake.replaced[0]["metadata"]["namespace"] == "run-ns"


def test_network_policy_falls_back_to_create_when_replace_fails():
    fake = _FakeNetworking(replace_fails=True)
    backend = _backend_with_networking(fake)
    backend.ensure_network_policy()
    assert fake.created and len(fake.created) == 1


def test_workspace_transfer_uses_pods_exec(monkeypatch, tmp_path):
    pytest.importorskip("kubernetes")
    config = K8sBackendConfig(
        namespace="run-ns", image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="run-1", tenant_id="t", owner_id="o", poll_interval=0.01)
    backend = K8sBackend(config)
    backend._pods = type("Pods", (), {"connect_get_namespaced_pod_exec": None})()
    calls: list[dict] = []

    class _Response:
        def is_open(self):
            return False

        def close(self):
            pass

    def fake_stream(func, name, namespace, **kwargs):
        calls.append({"func": func, "name": name, "namespace": namespace,
                      "kwargs": kwargs})
        return _Response()

    monkeypatch.setattr("kubernetes.stream.stream", fake_stream)
    backend._exec("pod-sync", ["/bin/sh", "-c", "true"])
    assert calls and calls[0]["name"] == "pod-sync"
    assert calls[0]["kwargs"]["command"] == ["/bin/sh", "-c", "true"]
    assert calls[0]["func"] == backend._pods.connect_get_namespaced_pod_exec


def test_export_and_import_round_trip_through_exec(monkeypatch, tmp_path):
    import base64

    from fabriek.cluster.k8s_backend import workspace_archive

    config = K8sBackendConfig(
        namespace="run-ns", image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="run-1", tenant_id="t", owner_id="o", poll_interval=0.01)
    backend = K8sBackend(config, client=object())
    backend._transfer_pod = lambda: "pod-sync"
    backend._delete_pod = lambda name: None
    commands: list[list[str]] = []
    archive = base64.b64encode(workspace_archive(tmp_path))

    def fake_exec(name, command, *, stdin=None, sentinel=None):
        commands.append(list(command))
        return archive if "tar -c" in " ".join(command) else b""

    backend._exec = fake_exec
    backend.export_workspace(tmp_path)
    backend.import_workspace(tmp_path)
    assert any("tar -x" in " ".join(command) for command in commands)
    assert any("tar -c" in " ".join(command) for command in commands)


def test_stream_logs_yields_chunks_while_the_pod_runs():
    config = K8sBackendConfig(
        namespace="run-ns", image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="run-1", tenant_id="t", owner_id="o", poll_interval=0.01)
    backend = K8sBackend(config, client=object())
    backend._step_pods["dev"] = "pod-dev"
    backend._pod_logs = lambda name: "first chunk\n"

    class _RunningTwice:
        def __init__(self):
            self.seen = 0

        def __contains__(self, item):
            self.seen += 1
            return self.seen <= 2

    backend._running_steps = _RunningTwice()
    assert list(backend.stream_logs("dev")) == ["first chunk\n"]


def test_stream_logs_waits_for_a_late_started_step():
    import threading
    import time

    config = K8sBackendConfig(
        namespace="run-ns", image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="run-1", tenant_id="t", owner_id="o", poll_interval=0.01)
    backend = K8sBackend(config, client=object())
    tail_calls: list[str] = []

    def tail(name: str) -> str:
        tail_calls.append(name)
        return "chunk\n"

    backend._pod_logs = tail
    backend._logs["dev"] = "chunk\n"
    running: set[str] = set()
    backend._running_steps = running

    def start_late() -> None:
        time.sleep(0.05)
        backend._step_pods["dev"] = "pod-dev"
        running.add("dev")
        time.sleep(0.1)
        running.discard("dev")

    thread = threading.Thread(target=start_late, daemon=True)
    thread.start()
    try:
        assert list(backend.stream_logs("dev", wait_timeout=2.0)) == [
            "chunk\n"]
    finally:
        thread.join(timeout=1.0)
    # The pump tailed the pod while it was running, not just the final buffer.
    assert tail_calls and set(tail_calls) == {"pod-dev"}


class _RecordingNamespaceClient:
    """Records the namespace-scoped calls a backend makes."""

    def __init__(self, *, namespace_exists=False):
        self.namespace_exists = namespace_exists
        self.calls: list[tuple[str, ...]] = []

    def read_namespace(self, namespace):
        self.calls.append(("read_namespace", namespace))
        if not self.namespace_exists:
            raise RuntimeError("404 not found")
        return object()

    def create_namespace(self, manifest):
        self.calls.append(("create_namespace", manifest["metadata"]["name"]))
        self.namespace_exists = True

    def read_namespaced_service_account(self, *_args):
        self.calls.append(("read_sa",))
        raise RuntimeError("404 not found")

    def create_namespaced_service_account(self, namespace, _manifest):
        self.calls.append(("create_sa", namespace))

    def replace_namespaced_role(self, _name, _namespace, _role):
        self.calls.append(("replace_role",))

    def create_namespaced_role(self, _namespace, _role):
        self.calls.append(("create_role",))

    def read_namespaced_role_binding(self, *_args):
        self.calls.append(("read_binding",))
        raise RuntimeError("404 not found")

    def create_namespaced_role_binding(self, namespace, _binding):
        self.calls.append(("create_binding", namespace))

    def delete_namespace(self, namespace):
        self.calls.append(("delete_namespace", namespace))


class _CleanupClient:
    def __init__(self, *, fail_status=None, residual=None):
        self.deleted: list[tuple[str, str, str]] = []
        self.fail_status = fail_status
        self.residual = residual or set()

    def _delete(self, kind, namespace, label_selector=None):
        self.deleted.append((kind, namespace, label_selector))
        if self.fail_status is not None:
            raise type("ApiError", (Exception,), {"status": self.fail_status})()

    def delete_collection_namespaced_pod(self, namespace, **kwargs):
        self._delete("pods", namespace, kwargs.get("label_selector"))

    def delete_collection_namespaced_persistent_volume_claim(
            self, namespace, **kwargs):
        self._delete("persistentvolumeclaims", namespace,
                     kwargs.get("label_selector"))

    def delete_collection_namespaced_network_policy(self, namespace, **kwargs):
        self._delete("networkpolicies", namespace,
                     kwargs.get("label_selector"))

    def _items(self, kind):
        return type("L", (), {"items": [1] if kind in self.residual else []})()

    def list_namespaced_pod(self, namespace, **kwargs):
        return self._items("pods")

    def list_namespaced_persistent_volume_claim(self, namespace, **kwargs):
        return self._items("persistentvolumeclaims")

    def list_namespaced_network_policy(self, namespace, **kwargs):
        return self._items("networkpolicies")


def _cleanup_backend(client, run_id="run-1"):
    config = K8sBackendConfig(
        namespace="fabriek-sandbox", image=DIGEST_IMAGE,
        workspace_pvc=f"workspace-{run_id}", run_id=run_id, tenant_id="t",
        owner_id="o", poll_interval=0.001, cleanup_timeout=0.05)
    return K8sBackend(config, client=client)


def test_cleanup_uses_the_exact_run_selector_and_drains_empty_lists():
    client = _CleanupClient()
    _cleanup_backend(client).cleanup_run()
    kinds = [call[0] for call in client.deleted]
    assert kinds == ["pods", "persistentvolumeclaims", "networkpolicies"]
    for _kind, namespace, selector in client.deleted:
        assert namespace == "fabriek-sandbox"
        assert selector == "fabriek.io/run-id=run-1"


def test_cleanup_raises_on_a_forbidden_delete():
    from fabriek.engine.isolation import SandboxError

    client = _CleanupClient(fail_status=403)
    with pytest.raises(Exception) as excinfo:
        _cleanup_backend(client).cleanup_run()
    assert getattr(excinfo.value, "status", None) == 403


def test_cleanup_raises_when_labelled_resources_remain():
    from fabriek.engine.isolation import SandboxError

    client = _CleanupClient(residual={"pods"})
    with pytest.raises(SandboxError, match="did not drain"):
        _cleanup_backend(client).cleanup_run()


def test_cleanup_raises_on_a_server_error():
    client = _CleanupClient(fail_status=500)
    with pytest.raises(Exception) as excinfo:
        _cleanup_backend(client).cleanup_run()
    assert getattr(excinfo.value, "status", None) == 500


def test_cleanup_times_out_when_resources_do_not_drain():
    from fabriek.engine.isolation import SandboxError

    client = _CleanupClient(residual={"networkpolicies"})
    with pytest.raises(SandboxError, match="did not drain"):
        _cleanup_backend(client).cleanup_run(timeout=0.0)


def test_cleanup_preserves_another_run_and_unlabelled_objects():
    from types import SimpleNamespace

    class _Stateful:
        def __init__(self):
            self.resources = {
                "pods": {"run-a": ["pod-a"], "run-b": ["pod-b"],
                         "": ["kube-root-ca"]},
                "persistentvolumeclaims": {"run-a": ["pvc-a"],
                                           "run-b": ["pvc-b"]},
                "networkpolicies": {"run-a": ["np-a"], "run-b": ["np-b"]},
            }
            self.deleted: list[tuple[str, str]] = []

        def _selected(self, kind, selector):
            run_id = selector.split("=", 1)[1]
            return list(self.resources[kind].get(run_id, []))

        def _delete(self, kind, selector):
            run_id = selector.split("=", 1)[1]
            self.deleted.append((kind, selector))
            self.resources[kind].pop(run_id, None)

        def delete_collection_namespaced_pod(self, namespace, **kwargs):
            self._delete("pods", kwargs["label_selector"])

        def delete_collection_namespaced_persistent_volume_claim(
                self, namespace, **kwargs):
            self._delete("persistentvolumeclaims", kwargs["label_selector"])

        def delete_collection_namespaced_network_policy(
                self, namespace, **kwargs):
            self._delete("networkpolicies", kwargs["label_selector"])

        def _items(self, kind, selector):
            return SimpleNamespace(
                items=self._selected(kind, selector))

        def list_namespaced_pod(self, namespace, **kwargs):
            return self._items("pods", kwargs["label_selector"])

        def list_namespaced_persistent_volume_claim(self, namespace, **kwargs):
            return self._items("persistentvolumeclaims",
                               kwargs["label_selector"])

        def list_namespaced_network_policy(self, namespace, **kwargs):
            return self._items("networkpolicies", kwargs["label_selector"])

    client = _Stateful()
    _cleanup_backend(client, run_id="run-a").cleanup_run()
    assert client.resources["pods"] == {
        "run-b": ["pod-b"], "": ["kube-root-ca"]}
    assert client.resources["persistentvolumeclaims"] == {"run-b": ["pvc-b"]}
    assert client.resources["networkpolicies"] == {"run-b": ["np-b"]}


def test_two_runs_share_no_name_or_selector():
    def resources(run_id):
        pvc = build_workspace_pvc(name=f"workspace-{run_id}",
                                  namespace="fabriek-sandbox", run_id=run_id)
        policy = build_network_policy(name=f"fabriek-{run_id}",
                                      namespace="fabriek-sandbox",
                                      run_id=run_id)
        pod = _pod(run_id=run_id, workspace_pvc=f"workspace-{run_id}")
        return pvc, policy, pod

    first = resources("run-a")
    second = resources("run-b")
    assert first[0]["metadata"]["name"] != second[0]["metadata"]["name"]
    assert first[1]["metadata"]["name"] != second[1]["metadata"]["name"]
    assert (first[1]["spec"]["podSelector"]
            != second[1]["spec"]["podSelector"])
    assert (first[2]["metadata"]["labels"]["fabriek.io/run-id"]
            != second[2]["metadata"]["labels"]["fabriek.io/run-id"])
    for pvc, policy, pod in (first, second):
        for doc in (pvc, policy, pod):
            assert "fabriek.io/run-id" in doc["metadata"]["labels"]


def test_cleanup_tolerates_an_already_absent_pvc_collection():
    class _Absent(_CleanupClient):
        def delete_collection_namespaced_persistent_volume_claim(
                self, namespace, **kwargs):
            raise type("ApiError", (Exception,), {"status": 404})()

    client = _Absent()
    _cleanup_backend(client).cleanup_run()
    assert "pods" in [call[0] for call in client.deleted]


def test_k8s_test_namespace_helper(monkeypatch):
    from tests.conftest import k8s_test_namespace

    monkeypatch.delenv("FABRIEK_TEST_NAMESPACE", raising=False)
    fresh, manage = k8s_test_namespace()
    assert fresh.startswith("fabriek-test-")
    assert manage is True

    monkeypatch.setenv("FABRIEK_TEST_NAMESPACE", "operator-ns")
    assert k8s_test_namespace() == ("operator-ns", False)
