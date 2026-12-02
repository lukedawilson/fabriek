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
                                         build_namespace_manifest,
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


def test_namespace_enforces_psa_restricted():
    manifest = build_namespace_manifest(namespace="ns", run_id="r1",
                                        tenant_id="t", owner_id="o")
    labels = manifest["metadata"]["labels"]
    assert labels["pod-security.kubernetes.io/enforce"] == "restricted"
    assert labels["fabriek.io/owner-id"] == "o"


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

    kubeconfig = decode_kubeconfig(KUBECONFIG)
    k8s_config.load_kube_config_from_dict(kubeconfig)
    namespace = f"fabriek-test-{uuid.uuid4().hex[:8]}"
    config = K8sBackendConfig(
        namespace=namespace, image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="r1", tenant_id="t", owner_id="o",
        audit_path=tmp_path / "audit.jsonl", kubeconfig=kubeconfig,
        timeout=300.0)
    backend = K8sBackend(config)
    try:
        backend.ensure_namespace()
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
        backend.delete_namespace()
        backend.close()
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


def test_rbac_manifests_are_namespaced_and_scoped():
    from fabriek.cluster.k8s_backend import (build_service_account,
                                             build_worker_role,
                                             build_worker_role_binding)

    account = build_service_account(name="fabriek-worker", namespace="ns",
                                    run_id="r1")
    assert account["metadata"]["namespace"] == "ns"
    assert account["automountServiceAccountToken"] is False

    role = build_worker_role(name="fabriek-worker", namespace="ns",
                             run_id="r1")
    resources = {res for rule in role["rules"] for res in rule["resources"]}
    assert {"pods", "persistentvolumeclaims", "configmaps", "secrets",
            "pods/log"} <= resources
    assert "ClusterRole" not in json.dumps(role)
    for rule in role["rules"]:
        assert rule["verbs"]
        assert all(verb in {"create", "get", "list", "watch", "delete"}
                   for verb in rule["verbs"])

    binding = build_worker_role_binding(
        name="fabriek-worker", namespace="ns", run_id="r1",
        service_account="fabriek-worker",
        service_account_namespace="fabriek-system")
    assert binding["roleRef"] == {
        "apiGroup": "rbac.authorization.k8s.io", "kind": "Role",
        "name": "fabriek-worker"}
    assert binding["subjects"][0]["namespace"] == "fabriek-system"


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
    assert pod["spec"]["serviceAccountName"] == "fabriek-worker"
    assert pod["metadata"]["labels"]["fabriek.io/step"] == "sync"


def test_role_binding_can_grant_the_pod_creator_alongside_the_step_sa():
    from fabriek.cluster.k8s_backend import build_worker_role_binding

    binding = build_worker_role_binding(
        name="fabriek-worker", namespace="ns", run_id="r1",
        service_account="fabriek-worker",
        service_account_namespace="fabriek-system",
        extra_subjects=[{"kind": "ServiceAccount",
                         "name": "fabriek-control-plane",
                         "namespace": "fabriek-system"}])
    names = {subject["name"] for subject in binding["subjects"]}
    assert names == {"fabriek-worker", "fabriek-control-plane"}
    assert binding["roleRef"]["kind"] == "Role"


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


def test_ensure_rbac_binds_the_sandbox_and_control_plane_identities():
    from fabriek.cluster.k8s_backend import worker_role_binding_manifest

    config = K8sBackendConfig(
        namespace="run-ns", image=DIGEST_IMAGE, workspace_pvc="workspace",
        run_id="run-1", tenant_id="t", owner_id="o")
    binding = worker_role_binding_manifest(config)
    by_name = {subject["name"]: subject for subject in binding["subjects"]}

    assert by_name["fabriek-worker"]["namespace"] == "run-ns"
    assert by_name["fabriek-control-plane"]["namespace"] == "fabriek-system"
    assert binding["roleRef"]["kind"] == "Role"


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
