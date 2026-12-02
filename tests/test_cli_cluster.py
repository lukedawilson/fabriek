"""Cluster CLI parsing, test-auth kubeconfig, and deploy validation (step 8/10)."""

from __future__ import annotations

import base64
import json

import pytest

from fabriek.cluster.cli import run_cluster
from fabriek.cluster.deploy import (ManifestError, apply_manifests,
                                    load_manifests, manifest_files,
                                    validate_manifests)
from fabriek.cluster.test_auth import (build_kubeconfig, encode_kubeconfig,
                                       role_binding_manifest, role_manifest)


def test_cluster_help_exits_zero(capsys):
    assert run_cluster([]) == 0
    assert "apply" in capsys.readouterr().out


def test_unknown_cluster_command_is_loud(capsys):
    assert run_cluster(["nope"]) == 2
    assert "unknown cluster command" in capsys.readouterr().err


def test_apply_dry_run_prints_valid_manifests(capsys):
    assert run_cluster(["apply", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "kind: Namespace" in output
    assert "fabriek-system" in output


def test_test_auth_kubeconfig_is_one_base64_line():
    config = build_kubeconfig(server="https://api.test:6443", token="tok",
                              ca_data="Y2E=", namespace="sandbox")
    encoded = encode_kubeconfig(config)
    assert "\n" not in encoded
    decoded = json.loads(base64.b64decode(encoded).decode())
    assert decoded["clusters"][0]["cluster"]["server"] == (
        "https://api.test:6443")
    assert decoded["users"][0]["user"]["token"] == "tok"
    assert decoded["contexts"][0]["context"]["namespace"] == "sandbox"


def test_worker_role_is_namespaced_and_least_privilege():
    role = role_manifest(namespace="ns")
    assert role["kind"] == "Role"
    assert role["metadata"]["namespace"] == "ns"
    verbs = {verb for rule in role["rules"] for verb in rule["verbs"]}
    assert "create" in verbs and "get" in verbs
    assert "escalate" not in verbs
    binding = role_binding_manifest(namespace="ns", service_account="sa")
    assert binding["roleRef"]["kind"] == "Role"


def test_bundled_manifests_validate():
    documents = load_manifests()
    assert documents
    validate_manifests(documents)


def test_manifests_have_no_public_surface():
    text = "\n".join(path.read_text() for path in manifest_files())
    assert "kind: Ingress" not in text
    assert "type: LoadBalancer" not in text
    assert "type: NodePort" not in text


def test_manifests_are_digest_pinned():
    text = "\n".join(path.read_text() for path in manifest_files())
    for line in text.splitlines():
        if "image:" in line:
            assert "@sha256:" in line


def test_per_run_template_enforces_psa_and_dual_dns():
    from fabriek.cluster.deploy import TEMPLATES_DIR
    text = (TEMPLATES_DIR / "per-run-namespace.yaml").read_text()
    assert "pod-security.kubernetes.io/enforce: restricted" in text
    assert "protocol: UDP" in text
    assert "protocol: TCP" in text
    assert "k8s-app: kube-dns" in text


def test_validation_rejects_a_load_balancer():
    docs = [{"apiVersion": "v1", "kind": "Service",
             "metadata": {"name": "x"},
             "spec": {"type": "LoadBalancer"}}]
    with pytest.raises(ManifestError, match="ClusterIP"):
        validate_manifests(docs)


def test_validation_rejects_a_tag_image():
    docs = [{"apiVersion": "apps/v1", "kind": "Deployment",
             "metadata": {"name": "x"},
             "spec": {"template": {"spec": {"containers": [
                 {"name": "c", "image": "img:latest"}]}}}}]
    with pytest.raises(ManifestError, match="digest-pinned"):
        validate_manifests(docs)


def test_apply_refuses_without_the_client(monkeypatch):
    import importlib.util
    if importlib.util.find_spec("kubernetes") is not None:
        pytest.skip("kubernetes is installed in this environment")
    with pytest.raises(ManifestError, match="cloud"):
        apply_manifests(load_manifests())


def test_control_plane_deployments_carry_runtime_env():
    documents = load_manifests()
    by_name = {(d.get("kind"), d.get("metadata", {}).get("name")): d
               for d in documents}

    def env_of(kind, name):
        doc = by_name[(kind, name)]
        spec = doc["spec"]["template"]["spec"]
        container = spec["containers"][0]
        return {entry["name"]: entry.get("value")
                for entry in container.get("env", [])}

    api_env = env_of("Deployment", "fabriek-submission-api")
    assert api_env["FABRIEK_RUN_STORE"] == "/var/lib/fabriek/runs.sqlite"
    assert api_env["FABRIEK_BIND_HOST"] == "0.0.0.0"
    worker_env = env_of("Deployment", "fabriek-workers")
    assert worker_env["FABRIEK_API_URL"].startswith("http://fabriek-submission")
    viz_env = env_of("Deployment", "fabriek-viz")
    assert viz_env["FABRIEK_BIND_HOST"] == "0.0.0.0"
    assert viz_env["FABRIEK_RUN_STORE"].endswith("runs.sqlite")


def test_control_plane_uses_the_engine_image_not_the_sandbox_image():
    text = "\n".join(path.read_text() for path in manifest_files())
    assert "ghcr.io/lukedawilson/fabriek/dev@" not in text
    assert "ghcr.io/lukedawilson/fabriek/engine@" in text


def test_worker_service_account_is_bound_to_provisioning_grants():
    documents = load_manifests()
    bindings = [d for d in documents if d.get("kind") == "ClusterRoleBinding"]
    subjects = {(s["kind"], s["name"], s["namespace"])
                for binding in bindings for s in binding["subjects"]}
    # The worker Deployment runs as fabriek-worker and provisions each
    # sandbox namespace (creates the namespace, SA, Role, RoleBinding). Without
    # this binding pod creation in that namespace is rejected (ID-3, probe V8).
    assert ("ServiceAccount", "fabriek-worker", "fabriek-system") in subjects
    assert ("ServiceAccount", "fabriek-control-plane",
            "fabriek-system") in subjects
    cluster_roles = {d["metadata"]["name"]: d for d in documents
                     if d.get("kind") == "ClusterRole"}
    assert cluster_roles
    for binding in bindings:
        assert binding["roleRef"]["name"] in cluster_roles
    # The cluster-scoped role never grants secrets: pod/secret access stays
    # namespaced through the per-run Role (probe V9).
    granted = {resource
               for role in cluster_roles.values()
               for rule in role.get("rules", [])
               for resource in rule.get("resources", [])}
    assert "secrets" not in granted
