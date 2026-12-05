"""Cluster CLI parsing, test-auth kubeconfig, and deploy validation (step 8/10)."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fabriek.cluster.cli import run_cluster
from fabriek.cluster.deploy import (ManifestError, _is_conflict,
                                    _replace_existing, apply_manifests,
                                    load_manifests, manifest_files,
                                    validate_manifests)
from fabriek.cluster.test_auth import (build_kubeconfig, encode_kubeconfig,
                                       role_binding_manifest, role_manifest)


ENGINE_IMAGE = "fabriek-engine:test"


def test_cluster_help_exits_zero(capsys):
    assert run_cluster([]) == 0
    assert "apply" in capsys.readouterr().out


def test_unknown_cluster_command_is_loud(capsys):
    assert run_cluster(["nope"]) == 2
    assert "unknown cluster command" in capsys.readouterr().err


def test_apply_dry_run_prints_valid_manifests(capsys):
    assert run_cluster(
        ["apply", "--dry-run", "--engine-image", ENGINE_IMAGE,
         "--allow-unpinned-engine-image",
         "--run-data-storage-class", "local-path",
         "--run-data-access-mode", "ReadWriteOnce"]) == 0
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


def test_bundled_worker_role_allows_exec_get_and_create():
    docs = load_manifests(engine_image=ENGINE_IMAGE,
                          run_data_storage_class="local-path",
                          run_data_access_mode="ReadWriteOnce")
    role = next(doc for doc in docs
                if doc.get("kind") == "Role"
                and doc.get("metadata", {}).get("name") == "fabriek-worker")
    exec_rule = next(rule for rule in role["rules"]
                     if rule.get("resources") == ["pods/exec"])
    assert {"create", "get"} <= set(exec_rule["verbs"])


def test_bundled_manifests_validate():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    assert documents
    validate_manifests(documents, allowed_unpinned={ENGINE_IMAGE})


def test_manifests_have_no_public_surface():
    text = "\n".join(path.read_text() for path in manifest_files())
    assert "kind: Ingress" not in text
    assert "type: LoadBalancer" not in text
    assert "type: NodePort" not in text


def test_manifests_are_digest_pinned_except_the_engine_override():
    text = "\n".join(path.read_text() for path in manifest_files())
    for line in text.splitlines():
        if "image:" in line:
            assert "@sha256:" in line or "__ENGINE_IMAGE__" in line


def test_static_sandbox_namespace_enforces_psa_restricted():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    ns = next(d for d in documents if d.get("kind") == "Namespace"
              and d["metadata"]["name"] == "fabriek-sandbox")
    labels = ns["metadata"]["labels"]
    assert labels["pod-security.kubernetes.io/enforce"] == "restricted"
    assert labels["pod-security.kubernetes.io/audit"] == "restricted"
    assert labels["pod-security.kubernetes.io/warn"] == "restricted"
    sa = next(d for d in documents if d.get("kind") == "ServiceAccount"
              and d["metadata"].get("namespace") == "fabriek-sandbox")
    assert sa["automountServiceAccountToken"] is False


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
        apply_manifests(load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce"),
                        allowed_unpinned={ENGINE_IMAGE})


def test_control_plane_deployments_carry_runtime_env():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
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
    # The viz reads through the submission API, never the store file.
    assert viz_env["FABRIEK_API_URL"].startswith("http://fabriek-submission")
    assert "FABRIEK_RUN_STORE" not in viz_env


def test_control_plane_uses_the_engine_image_not_the_sandbox_image():
    text = "\n".join(path.read_text() for path in manifest_files())
    assert "ghcr.io/lukedawilson/fabriek/dev@" not in text
    assert "__ENGINE_IMAGE__" in text
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    images = set()
    for doc in documents:
        if doc.get("kind") == "CronJob":
            spec = doc["spec"]["jobTemplate"]["spec"]
        elif doc.get("kind") == "Deployment":
            spec = doc["spec"]
        else:
            continue
        for container in spec["template"]["spec"]["containers"]:
            images.add(container["image"])
    assert images == {ENGINE_IMAGE}


def test_no_cluster_scoped_roles_or_bindings_remain():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    assert not [d for d in documents if d.get("kind") == "ClusterRole"]
    assert not [d for d in documents
                if d.get("kind") == "ClusterRoleBinding"]
    by_name = {(d.get("kind"), d.get("metadata", {}).get("name")): d
               for d in documents}
    worker_spec = by_name[("Deployment", "fabriek-workers")]["spec"][
        "template"]["spec"]
    assert worker_spec["serviceAccountName"] == "fabriek-worker"
    worker_role = by_name[("Role", "fabriek-worker")]
    assert worker_role["metadata"]["namespace"] == "fabriek-sandbox"
    granted = {resource for rule in worker_role["rules"]
               for resource in rule.get("resources", [])}
    assert "secrets" not in granted
    assert "namespaces" not in granted
    assert "serviceaccounts" not in granted


def test_tenant_secrets_role_is_exact_and_binds_the_worker():
    documents = load_manifests(
        engine_image=ENGINE_IMAGE,
        run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce",
        tenant_map={"alpha": "tenant-alpha", "beta": "tenant-beta"})
    roles = {(d.get("kind"), d.get("metadata", {}).get("namespace"),
              d.get("metadata", {}).get("name")): d for d in documents}
    role = roles[("Role", "fabriek-system", "fabriek-tenant-secrets")]
    assert role["rules"] == [{
        "apiGroups": [""], "resources": ["secrets"],
        "resourceNames": ["tenant-alpha", "tenant-beta"], "verbs": ["get"]}]
    binding = roles[("RoleBinding", "fabriek-system",
                     "fabriek-tenant-secrets")]
    subjects = {(s["kind"], s["name"], s["namespace"])
                for s in binding["subjects"]}
    assert ("ServiceAccount", "fabriek-worker", "fabriek-system") in subjects
    config_map = roles[("ConfigMap", "fabriek-system",
                        "fabriek-tenant-map")]
    assert config_map["data"]["map"] == '{"alpha":"tenant-alpha","beta":"tenant-beta"}'


def _workload(documents, name):
    return next(d for d in documents
                if d.get("kind") in {"Deployment", "CronJob"}
                and d["metadata"]["name"] == name)


def _pod_annotations(doc):
    spec = doc["spec"]
    if doc["kind"] == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    return spec["template"]["metadata"].get("annotations", {})


def test_tenant_map_change_rolls_both_api_and_worker_pod_templates():
    base = load_manifests(
        engine_image=ENGINE_IMAGE,
        run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce",
        tenant_map={"alpha": "tenant-alpha"})
    changed = load_manifests(
        engine_image=ENGINE_IMAGE,
        run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce",
        tenant_map={"alpha": "tenant-alpha", "beta": "tenant-beta"})
    for name in ("fabriek-submission-api", "fabriek-workers"):
        before = _pod_annotations(_workload(base, name))[
            "fabriek.io/tenant-map-hash"]
        after = _pod_annotations(_workload(changed, name))[
            "fabriek.io/tenant-map-hash"]
        assert before != after, name
        # Removing a mapping rolls the pods the same way adding one does.
    removed = load_manifests(
        engine_image=ENGINE_IMAGE,
        run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce",
        tenant_map={})
    for name in ("fabriek-submission-api", "fabriek-workers"):
        assert _pod_annotations(_workload(base, name))[
            "fabriek.io/tenant-map-hash"] != _pod_annotations(
                _workload(removed, name))["fabriek.io/tenant-map-hash"]


def test_api_and_worker_never_import_every_tenant_secret():
    documents = load_manifests(
        engine_image=ENGINE_IMAGE,
        run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce",
        tenant_map={"alpha": "tenant-alpha"})
    for name in ("fabriek-submission-api", "fabriek-workers"):
        for container in _workload(
                documents, name)["spec"]["template"]["spec"]["containers"]:
            assert "envFrom" not in container
            env_names = {entry["name"]
                         for entry in container.get("env", [])}
            assert "FABRIEK_TENANT_MAP" in env_names


def test_apply_rejects_an_ambiguous_tenant_map_with_one_clean_line(capsys):
    code = run_cluster(
        ["apply", "--dry-run", "--engine-image", ENGINE_IMAGE,
         "--run-data-storage-class", "local-path",
         "--run-data-access-mode", "ReadWriteOnce",
         "--tenant-secret", "a=shared", "--tenant-secret", "b=shared"])
    assert code == 1
    err = capsys.readouterr().err
    assert err.startswith("fabriek: ")
    assert "more than one tenant" in err
    assert "Traceback" not in err


def test_apply_rejects_an_invalid_tenant_secret_name_with_one_clean_line(
        capsys):
    code = run_cluster(
        ["apply", "--dry-run", "--engine-image", ENGINE_IMAGE,
         "--run-data-storage-class", "local-path",
         "--run-data-access-mode", "ReadWriteOnce",
         "--tenant-secret", "a=Bad_Name"])
    assert code == 1
    err = capsys.readouterr().err
    assert err.startswith("fabriek: ")
    assert "invalid Kubernetes Secret name" in err
    assert "Traceback" not in err


def test_tenant_secrets_role_is_empty_without_mappings():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    role = next(d for d in documents if d.get("kind") == "Role"
                and d["metadata"]["name"] == "fabriek-tenant-secrets")
    assert role["rules"] == []


def test_retention_identity_is_bound_to_labelled_cleanup_only():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    role = next(d for d in documents if d.get("kind") == "Role"
                and d["metadata"]["name"] == "fabriek-retention")
    assert role["metadata"]["namespace"] == "fabriek-sandbox"
    resources = {res for rule in role["rules"] for res in rule["resources"]}
    assert resources == {"pods", "persistentvolumeclaims"}
    assert "namespaces" not in resources
    for rule in role["rules"]:
        assert "deletecollection" in rule["verbs"]
    binding = next(d for d in documents if d.get("kind") == "RoleBinding"
                   and d["metadata"]["name"] == "fabriek-retention")
    subjects = {(s["kind"], s["name"], s["namespace"])
                for s in binding["subjects"]}
    assert ("ServiceAccount", "fabriek-retention", "fabriek-system") in subjects


def test_retention_cronjob_deletes_through_the_api():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    cron = next(d for d in documents
                if d.get("kind") == "CronJob"
                and d["metadata"]["name"] == "fabriek-retention")
    pod = cron["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    container = pod["containers"][0]
    env = {entry["name"]: entry.get("value")
           for entry in container.get("env", [])}
    # The API is the only writer in the deployed shape (TS-6.4, NFR-Q4): the
    # cron job never opens the SQLite file. The shared run-data volume is
    # mounted only so retention can delete each run's workspace/audit/logs.
    assert env["FABRIEK_API_URL"].startswith("http://fabriek-submission-api")
    assert "FABRIEK_RUN_STORE" not in env
    assert env["FABRIEK_CLUSTER_WORKSPACES"] == "/var/lib/fabriek/cluster"
    mount = next(item for item in container["volumeMounts"]
                 if item["name"] == "run-data")
    assert mount["mountPath"] == "/var/lib/fabriek"
    assert pod["volumes"][0]["persistentVolumeClaim"]["claimName"] == \
        "fabriek-run-data"


def test_worker_deployment_shares_the_run_data_volume():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    worker = next(d for d in documents
                  if d.get("kind") == "Deployment"
                  and d["metadata"]["name"] == "fabriek-workers")
    pod = worker["spec"]["template"]["spec"]
    container = pod["containers"][0]
    env = {entry["name"]: entry.get("value")
           for entry in container.get("env", [])}
    assert env["FABRIEK_CLUSTER_WORKSPACES"] == "/var/lib/fabriek/cluster"
    mount = next(item for item in container["volumeMounts"]
                 if item["name"] == "run-data")
    assert mount["mountPath"] == "/var/lib/fabriek"


def test_viz_deployment_mounts_run_data_read_only():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    viz = next(d for d in documents
               if d.get("kind") == "Deployment"
               and d["metadata"]["name"] == "fabriek-viz")
    pod = viz["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert pod["serviceAccountName"] == "default"
    assert pod["automountServiceAccountToken"] is False
    assert all(item["name"] != "run-store" for item in container["volumeMounts"])
    mount = next(item for item in container["volumeMounts"]
                 if item["name"] == "run-data")
    assert mount["mountPath"] == "/var/lib/fabriek"
    assert mount.get("readOnly") is True
    env = {entry["name"]: entry.get("value")
           for entry in container.get("env", [])}
    assert env["FABRIEK_CLUSTER_WORKSPACES"] == "/var/lib/fabriek/cluster"


def test_token_request_omits_audiences_for_the_cluster_default():
    from fabriek.cluster.test_auth import token_request_body
    body = token_request_body(3600)
    assert body["spec"]["expirationSeconds"] == 3600
    assert "audiences" not in body["spec"]


def test_submission_api_deployment_wires_the_worker_autoscaler():
    docs = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    api = next(doc for doc in docs if doc.get("kind") == "Deployment"
               and doc["metadata"]["name"] == "fabriek-submission-api")
    containers = api["spec"]["template"]["spec"]["containers"]
    env = {entry["name"]: entry.get("value")
           for container in containers for entry in container.get("env", [])}
    assert env.get("FABRIEK_WORKER_DEPLOYMENT") == "fabriek-workers"
    assert env.get("FABRIEK_WORKER_NAMESPACE") == "fabriek-system"


def test_worker_autoscale_rbac_is_a_namespaced_api_role():
    docs = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    role = next(doc for doc in docs if doc.get("kind") == "Role"
                and doc["metadata"]["name"] == "fabriek-api-autoscale")
    assert role["metadata"]["namespace"] == "fabriek-system"
    assert any("deployments/scale" in rule["resources"]
               for rule in role["rules"])
    binding = next(doc for doc in docs if doc.get("kind") == "RoleBinding"
                   and doc["metadata"]["name"] == "fabriek-api-autoscale")
    subjects = {(s["kind"], s["name"]) for s in binding["subjects"]}
    assert ("ServiceAccount", "fabriek-control-plane") in subjects


def test_bundled_manifests_require_an_engine_image_override():
    with pytest.raises(ManifestError, match="--engine-image"):
        load_manifests(run_data_storage_class="local-path",
                       run_data_access_mode="ReadWriteOnce")


def test_engine_image_override_reaches_every_control_plane_workload():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    images = []
    for doc in documents:
        if doc.get("kind") not in {"Deployment", "CronJob"}:
            continue
        spec = doc["spec"]
        if doc["kind"] == "CronJob":
            spec = spec["jobTemplate"]["spec"]
        containers = spec["template"]["spec"]["containers"]
        images.extend(container["image"] for container in containers)
    assert images
    assert set(images) == {ENGINE_IMAGE}
    validate_manifests(documents, allowed_unpinned={ENGINE_IMAGE})


def test_apply_dry_run_requires_and_substitutes_the_engine_image(capsys):
    assert run_cluster(
        ["apply", "--dry-run", "--run-data-storage-class", "local-path",
         "--run-data-access-mode", "ReadWriteOnce"]) == 1
    assert "--engine-image" in capsys.readouterr().err
    # A real apply rejects an unpinned engine image unless the explicit
    # kind-only flag is passed.
    assert run_cluster(
        ["apply", "--dry-run", "--engine-image", ENGINE_IMAGE,
         "--run-data-storage-class", "local-path",
         "--run-data-access-mode", "ReadWriteOnce"]) == 1
    assert "digest-pinned" in capsys.readouterr().err
    assert run_cluster(
        ["apply", "--dry-run", "--engine-image", ENGINE_IMAGE,
         "--allow-unpinned-engine-image",
         "--run-data-storage-class", "local-path",
         "--run-data-access-mode", "ReadWriteOnce"]) == 0
    output = capsys.readouterr().out
    assert ENGINE_IMAGE in output
    assert "__ENGINE_IMAGE__" not in output


def _env_entries(documents, kind, name):
    doc = next(d for d in documents
               if d.get("kind") == kind and d["metadata"]["name"] == name)
    spec = doc["spec"]
    if kind == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    containers = spec["template"]["spec"]["containers"]
    return {entry["name"]: entry for container in containers
            for entry in container.get("env", [])}


def test_control_plane_mounts_the_token_secrets():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    api_env = _env_entries(documents, "Deployment", "fabriek-submission-api")
    assert api_env["FABRIEK_API_TOKENS"]["valueFrom"]["secretKeyRef"] == {
        "name": "fabriek-viewer-tokens", "key": "tokens"}
    assert api_env["FABRIEK_SYSTEM_TOKENS"]["valueFrom"]["secretKeyRef"] == {
        "name": "fabriek-system-tokens", "key": "tokens"}

    worker_env = _env_entries(documents, "Deployment", "fabriek-workers")
    assert worker_env["FABRIEK_API_TOKEN"]["valueFrom"]["secretKeyRef"] == {
        "name": "fabriek-worker-token", "key": "token"}

    viz_env = _env_entries(documents, "Deployment", "fabriek-viz")
    assert viz_env["FABRIEK_API_TOKENS"]["valueFrom"]["secretKeyRef"] == {
        "name": "fabriek-viewer-tokens", "key": "tokens"}
    assert "FABRIEK_SYSTEM_TOKENS" not in viz_env

    retention_env = _env_entries(documents, "CronJob", "fabriek-retention")
    assert retention_env["FABRIEK_API_TOKEN"]["valueFrom"]["secretKeyRef"] == {
        "name": "fabriek-retention-token", "key": "token"}


def test_control_plane_ingress_network_policy_denies_then_allows_the_namespace():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    policies = [d for d in documents if d.get("kind") == "NetworkPolicy"
                and d["metadata"]["namespace"] == "fabriek-system"]
    assert policies
    deny = [p for p in policies
            if p["spec"].get("policyTypes") == ["Ingress"]
            and not p["spec"].get("ingress")]
    assert deny, "a default-deny ingress policy is required"
    allow = [p for p in policies if p["spec"].get("ingress")]
    assert allow
    assert all(p["spec"]["podSelector"] == {} for p in policies)
    rules = [rule for policy in allow for rule in policy["spec"]["ingress"]]
    assert any(rule.get("from") == [{"podSelector": {}}] for rule in rules)


def test_generated_html_carries_no_viewer_query(tmp_path):
    from fabriek.cluster.run_store import RunStore
    from fabriek.viz.cluster_views import (render_landing, render_login,
                                           render_per_run, render_reporting)

    store = RunStore(tmp_path / "runs.sqlite")
    try:
        run = store.submit_run(tenant_id="t", owner_id="o1", repo_url="u",
                               git_ref="main")
        html = "".join([
            render_login(),
            render_landing("o1", [run]),
            render_reporting(viewer_id="o1", aggregates=[]),
            render_per_run(viewer_id="o1", run=run, steps=[]),
        ])
    finally:
        store.close()
    assert "?viewer=" not in html
    assert "X-Fabriek-Viewer" not in html

class _FakeApi:
    """Records replace calls against an in-memory existing object."""

    def __init__(self, existing):
        self.existing = existing
        self.replaced: list[dict] = []

    def read_namespaced_service(self, name, namespace):
        return self.existing

    def replace_namespaced_service(self, name, namespace, doc):
        self.replaced.append(doc)
        return doc

    def read_namespaced_persistent_volume_claim(self, name, namespace):
        return self.existing

    def replace_namespaced_persistent_volume_claim(self, name, namespace, doc):
        self.replaced.append(doc)
        return doc


class _FakeClient:
    def __init__(self, api):
        self._api = api

    def CoreV1Api(self):
        return self._api

    def RbacAuthorizationV1Api(self):
        return self._api

    def NetworkingV1Api(self):
        return self._api

    def AppsV1Api(self):
        return self._api

    def BatchV1Api(self):
        return self._api


def _existing_service():
    return SimpleNamespace(
        metadata=SimpleNamespace(resource_version="42"),
        spec=SimpleNamespace(cluster_ip="10.0.0.7",
                             cluster_ips=["10.0.0.7"],
                             ip_families=["IPv4"]))


def test_replace_existing_service_keeps_immutable_fields():
    api = _FakeApi(_existing_service())
    doc = {"apiVersion": "v1", "kind": "Service",
           "metadata": {"name": "svc", "namespace": "fabriek-system"},
           "spec": {"type": "ClusterIP", "ports": [{"port": 80}]}}
    _replace_existing(api, _FakeClient(api), doc)
    assert api.replaced
    sent = api.replaced[0]
    assert sent["metadata"]["resourceVersion"] == "42"
    assert sent["spec"]["clusterIP"] == "10.0.0.7"
    assert sent["spec"]["clusterIPs"] == ["10.0.0.7"]


def test_replace_existing_pvc_is_create_only_and_rejects_a_size_change():
    existing = SimpleNamespace(
        metadata=SimpleNamespace(resource_version="7"),
        spec=SimpleNamespace(resources=SimpleNamespace(
            requests={"storage": "5Gi"})))
    api = _FakeApi(existing)
    doc = {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
           "metadata": {"name": "fabriek-run-store",
                        "namespace": "fabriek-system"},
           "spec": {"resources": {"requests": {"storage": "9Gi"}}}}
    with pytest.raises(ManifestError, match="Delete the claim"):
        _replace_existing(api, _FakeClient(api), doc)
    assert api.replaced == []


def test_replace_existing_does_not_require_the_kubernetes_client(tmp_path):
    """CI installs only the dev extra, so _replace_existing must not import
    the optional [cloud] client. Run the helper in a child process with
    kubernetes blocked from import, against the real duck-typed fakes."""
    src_dir = Path(__file__).resolve().parents[1] / "src"
    script = tmp_path / "replace_without_kubernetes.py"
    script.write_text(
        "import sys\n"
        "class _Block:\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname == 'kubernetes' or fullname.startswith('kubernetes.'):\n"
        "            raise ModuleNotFoundError('blocked', name=fullname)\n"
        "sys.meta_path.insert(0, _Block())\n"
        "from types import SimpleNamespace\n"
        "from fabriek.cluster.deploy import _replace_existing\n"
        "class _FakeApi:\n"
        "    def __init__(self, existing):\n"
        "        self.existing = existing\n"
        "        self.replaced = []\n"
        "    def read_namespaced_service(self, name, namespace):\n"
        "        return self.existing\n"
        "    def replace_namespaced_service(self, name, namespace, doc):\n"
        "        self.replaced.append(doc)\n"
        "class _FakeClient:\n"
        "    def __init__(self, api):\n"
        "        self._api = api\n"
        "    def CoreV1Api(self):\n"
        "        return self._api\n"
        "    def RbacAuthorizationV1Api(self):\n"
        "        return self._api\n"
        "    def NetworkingV1Api(self):\n"
        "        return self._api\n"
        "    def AppsV1Api(self):\n"
        "        return self._api\n"
        "    def BatchV1Api(self):\n"
        "        return self._api\n"
        "existing = SimpleNamespace(\n"
        "    metadata=SimpleNamespace(resource_version='42'),\n"
        "    spec=SimpleNamespace(cluster_ip='10.0.0.7',\n"
        "                         cluster_ips=['10.0.0.7'],\n"
        "                         ip_families=['IPv4']))\n"
        "api = _FakeApi(existing)\n"
        "doc = {'apiVersion': 'v1', 'kind': 'Service',\n"
        "       'metadata': {'name': 'svc', 'namespace': 'fabriek-system'},\n"
        "       'spec': {'type': 'ClusterIP', 'ports': [{'port': 80}]}}\n"
        "_replace_existing(api, _FakeClient(api), doc)\n"
        "assert api.replaced\n"
        "print('replace-existing-ok')\n",
        encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(src_dir), str(tmp_path)])
    result = subprocess.run([sys.executable, str(script)],
                            capture_output=True, text=True, env=env,
                            timeout=60)
    assert result.returncode == 0, result.stderr
    assert "replace-existing-ok" in result.stdout


def test_a_second_apply_detects_the_already_exists_conflict():
    class _Conflict(Exception):
        def __init__(self):
            super().__init__("exists")
            self.api_exceptions = [SimpleNamespace(status=409)]

    assert _is_conflict(_Conflict())
    assert not _is_conflict(SimpleNamespace(api_exceptions=[],
                                            status=None))
    assert not _is_conflict(SimpleNamespace(api_exceptions=[],
                                            status=403))

def test_submission_api_deployment_uses_recreate_strategy():
    docs = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    api = next(doc for doc in docs if doc.get("kind") == "Deployment"
               and doc["metadata"]["name"] == "fabriek-submission-api")
    assert api["spec"]["strategy"] == {"type": "Recreate"}


def test_test_auth_ca_comes_from_ssl_ca_cert_only(tmp_path):
    pytest.importorskip("kubernetes")
    from fabriek.cluster.test_auth import _ca_data

    ca = tmp_path / "ca.crt"
    ca.write_bytes(b"the-ca-bundle")
    client_cert = tmp_path / "client.crt"
    client_cert.write_bytes(b"the-client-cert")

    config = SimpleNamespace(ssl_ca_cert=str(ca), cert_file=str(client_cert))
    api = SimpleNamespace(api_client=SimpleNamespace(configuration=config))
    assert base64.b64decode(_ca_data(api)) == b"the-ca-bundle"

    client_only = SimpleNamespace(ssl_ca_cert=None,
                                  cert_file=str(client_cert))
    api = SimpleNamespace(api_client=SimpleNamespace(configuration=client_only))
    with pytest.raises(RuntimeError, match="--ca-data"):
        _ca_data(api)


def test_test_auth_tolerates_an_all_409_create_failure():
    k8s_utils = pytest.importorskip("kubernetes.utils")
    from kubernetes.client.rest import ApiException

    from fabriek.cluster.test_auth import create_or_tolerate

    calls: list[str] = []

    def create(_client, manifest, **_kwargs):
        calls.append(manifest["metadata"]["name"])
        raise k8s_utils.FailToCreateError([ApiException(status=409)])

    create_or_tolerate(object(), [{"metadata": {"name": "a"}},
                                  {"metadata": {"name": "b"}}], create)
    assert calls == ["a", "b"]


def test_test_auth_rejects_a_mixed_create_failure():
    k8s_utils = pytest.importorskip("kubernetes.utils")
    from kubernetes.client.rest import ApiException

    from fabriek.cluster.test_auth import create_or_tolerate

    def create(_client, _manifest, **_kwargs):
        raise k8s_utils.FailToCreateError(
            [ApiException(status=409), ApiException(status=403)])

    with pytest.raises(k8s_utils.FailToCreateError):
        create_or_tolerate(object(), [{"metadata": {"name": "a"}}], create)


def test_test_auth_identity_never_collides_with_the_sandbox_identity():
    from fabriek.cluster import test_auth

    assert test_auth.TEST_AUTH_SERVICE_ACCOUNT != "fabriek-worker"
    role = test_auth.role_manifest(namespace="ns")
    binding = test_auth.role_binding_manifest(namespace="ns",
                                              service_account="sa")
    assert role["metadata"]["name"] != "fabriek-worker"
    assert binding["metadata"]["name"] != "fabriek-worker"
    assert binding["roleRef"]["name"] == role["metadata"]["name"]
    parsed = test_auth._test_auth_parser_for_tests().parse_args([])
    assert parsed.service_account == test_auth.TEST_AUTH_SERVICE_ACCOUNT


def test_test_auth_role_grants_only_the_live_test_resources():
    from fabriek.cluster.test_auth import ROLE_RULES

    resources = {res for rule in ROLE_RULES for res in rule["resources"]}
    assert {"pods", "pods/log", "pods/exec", "persistentvolumeclaims",
            "secrets"} == resources


def test_test_auth_role_never_writes_production_rbac():
    from fabriek.cluster.test_auth import ROLE_RULES

    resources = {res for rule in ROLE_RULES for res in rule["resources"]}
    forbidden = {"serviceaccounts", "roles", "rolebindings", "jobs",
                 "configmaps", "namespaces"}
    assert resources.isdisjoint(forbidden)


def test_worker_pod_cost_rbac_is_namespaced_and_binds_the_worker():
    docs = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    role = next(doc for doc in docs if doc.get("kind") == "Role"
                and doc["metadata"]["name"] == "fabriek-worker-pod-cost")
    assert role["metadata"]["namespace"] == "fabriek-system"
    verbs = {verb for rule in role["rules"]
             if "pods" in rule["resources"] for verb in rule["verbs"]}
    assert {"get", "patch"} <= verbs
    binding = next(doc for doc in docs if doc.get("kind") == "RoleBinding"
                   and doc["metadata"]["name"] == "fabriek-worker-pod-cost")
    subjects = {(subject["kind"], subject["name"])
                for subject in binding["subjects"]}
    assert ("ServiceAccount", "fabriek-worker") in subjects


def test_worker_deployment_carries_its_pod_namespace():
    docs = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    env = _env_entries(docs, "Deployment", "fabriek-workers")
    assert env["FABRIEK_POD_NAMESPACE"]["valueFrom"]["fieldRef"] == {
        "fieldPath": "metadata.namespace"}


def test_viz_deployment_uses_the_recreate_strategy():
    docs = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    viz = next(doc for doc in docs if doc.get("kind") == "Deployment"
               and doc["metadata"]["name"] == "fabriek-viz")
    assert viz["spec"]["strategy"] == {"type": "Recreate"}


def test_default_deny_sorts_before_the_workload_manifests():
    names = [path.name for path in manifest_files()]
    assert names.index("15-control-plane-ingress.yaml") < names.index(
        "16-sandbox-egress-deny.yaml") < names.index("20-run-store-pvc.yaml")
    text = (Path(__file__).parents[1]
            / "src/fabriek/cluster/manifests/16-sandbox-egress-deny.yaml")
    import yaml as _yaml

    doc = next(iter(_yaml.safe_load_all(text.read_text())))
    assert doc["metadata"]["namespace"] == "fabriek-sandbox"
    assert doc["spec"]["podSelector"] == {}
    assert doc["spec"]["egress"] == []


def test_api_egress_role_verbs_are_create_get_list_delete_deletecollection():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    role = next(d for d in documents if d.get("kind") == "Role"
                and d["metadata"]["name"] == "fabriek-api-egress")
    assert role["metadata"]["namespace"] == "fabriek-sandbox"
    verbs = {v for rule in role["rules"] for v in rule["verbs"]}
    assert verbs == {"create", "get", "list", "delete", "deletecollection"}
    binding = next(d for d in documents if d.get("kind") == "RoleBinding"
                   and d["metadata"]["name"] == "fabriek-api-egress")
    assert binding["subjects"] == [{
        "kind": "ServiceAccount", "name": "fabriek-control-plane",
        "namespace": "fabriek-system"}]


def test_worker_and_retention_have_no_networkpolicy_verbs():
    documents = load_manifests(engine_image=ENGINE_IMAGE,
                        run_data_storage_class="local-path",
                        run_data_access_mode="ReadWriteOnce")
    for name in ("fabriek-worker", "fabriek-retention"):
        role = next(d for d in documents if d.get("kind") == "Role"
                    and d["metadata"]["name"] == name
                    and d["metadata"]["namespace"] == "fabriek-sandbox")
        for rule in role["rules"]:
            assert "networkpolicies" not in rule.get("resources", [])


def test_generated_egress_stack_and_worker_proxy():
    from fabriek.cluster.egress import load_profile_file

    profiles = load_profile_file(
        Path(__file__).parents[1] / "fabriek/egress-profiles.yaml")
    documents = load_manifests(
        engine_image=ENGINE_IMAGE, run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce", egress_profiles=profiles,
        submission_api_ip="10.96.0.10", kubernetes_api_ip="10.96.0.1",
        kubernetes_endpoint_ip="57.169.5.7")
    by = {(d.get("kind"), d["metadata"]["name"]): d for d in documents}
    assert ("ConfigMap", "fabriek-egress-config") in by
    assert ("ConfigMap", "fabriek-egress-policy-package-registries") in by
    deployment = by[("Deployment", "fabriek-egress-package-registries")]
    assert deployment["metadata"]["namespace"] == "fabriek-egress"
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    assert deployment["spec"]["template"]["metadata"]["labels"][
        "app.kubernetes.io/name"] == "fabriek-egress-proxy"
    assert deployment["spec"]["template"]["metadata"]["labels"][
        "fabriek.io/egress-profile"] == "package-registries"
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert "--policy-file" in container["args"]
    assert "--events" in container["args"]
    assert container["readinessProbe"]["exec"]["command"]
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    service = by[("Service", "fabriek-egress-package-registries")]
    assert service["spec"]["clusterIP"] == "None"
    proxy_policy = by[("NetworkPolicy", "fabriek-egress-package-registries")]
    assert proxy_policy["spec"]["podSelector"]["matchLabels"] == {
        "app.kubernetes.io/name": "fabriek-egress-proxy",
        "fabriek.io/egress-profile": "package-registries"}
    worker_proxy = by[("Deployment", "fabriek-worker-egress")]
    assert worker_proxy["spec"]["template"]["metadata"]["labels"][
        "app.kubernetes.io/name"] == "fabriek-worker-egress-proxy"
    assert "--allow-public" in (
        worker_proxy["spec"]["template"]["spec"]["containers"][0]["args"])
    worker_egress = by[("NetworkPolicy", "fabriek-worker-egress")]
    assert worker_egress["metadata"]["namespace"] == "fabriek-system"
    assert worker_egress["spec"]["policyTypes"] == ["Egress"]
    cidrs = [rule["to"][0]["ipBlock"]["cidr"]
             for rule in worker_egress["spec"]["egress"]
             if rule["to"][0].get("ipBlock")]
    assert cidrs == ["10.96.0.10/32", "10.96.0.1/32", "57.169.5.7/32"]


def test_profile_target_change_rolls_proxy_annotation():
    from fabriek.cluster.egress import (EgressProfile, build_proxy_deployment,
                                        profile_targets_hash)

    first = build_proxy_deployment(
        EgressProfile("p", ("a.example:443",)), ENGINE_IMAGE)
    second = build_proxy_deployment(
        EgressProfile("p", ("a.example:8443",)), ENGINE_IMAGE)
    assert (first["spec"]["template"]["metadata"]["annotations"]
            ["fabriek.io/egress-targets-hash"]
            != second["spec"]["template"]["metadata"]["annotations"]
            ["fabriek.io/egress-targets-hash"])
    assert profile_targets_hash(EgressProfile("p", ("a.example:443",))) == (
        first["spec"]["template"]["metadata"]["annotations"]
        ["fabriek.io/egress-targets-hash"])


def _container_env(deployment):
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    return {entry["name"]: entry for entry in container.get("env") or []}


def test_api_and_worker_carry_the_egress_config_and_hash():
    from fabriek.cluster.egress import EgressProfile

    profiles = (EgressProfile("pkg", ("a.example:443",)),)
    docs = load_manifests(
        engine_image=ENGINE_IMAGE, run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce", egress_profiles=profiles)
    by = {(doc["kind"], doc["metadata"]["name"]): doc for doc in docs}
    for name in ("fabriek-submission-api", "fabriek-workers"):
        env = _container_env(by[("Deployment", name)])
        for var in ("FABRIEK_EGRESS_PROFILES", "FABRIEK_EGRESS_NAMESPACE",
                    "FABRIEK_EGRESS_PROFILE_HASH"):
            assert env[var]["valueFrom"]["configMapKeyRef"]["name"] == (
                "fabriek-egress-config")
        annotation = by[("Deployment", name)]["spec"]["template"]["metadata"][
            "annotations"]["fabriek.io/egress-profile-set-hash"]
        assert annotation and annotation != "__EGRESS_PROFILE_SET_HASH__"
    api_env = _container_env(by[("Deployment", "fabriek-submission-api")])
    assert api_env["FABRIEK_MAINTENANCE_MODE"]["value"] == "false"


def test_worker_proxy_env_is_namespace_qualified_with_service_ips():
    docs = load_manifests(
        engine_image=ENGINE_IMAGE, run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce",
        submission_api_ip="10.96.0.10", kubernetes_api_ip="10.96.0.1")
    worker = next(doc for doc in docs if doc.get("kind") == "Deployment"
                  and doc["metadata"]["name"] == "fabriek-workers")
    env = {entry["name"]: entry.get("value")
           for entry in worker["spec"]["template"]["spec"]["containers"][0][
               "env"]}
    url = "http://fabriek-worker-egress.fabriek-egress.svc:3128"
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        assert env[var] == url
    for var in ("NO_PROXY", "no_proxy"):
        assert "10.96.0.10" in env[var]
        assert "10.96.0.1" in env[var]
        assert "fabriek-submission-api.fabriek-system.svc" in env[var]
        assert "kubernetes.default.svc" in env[var]


class _MissingService(Exception):
    status = 404


class _ServiceReader:
    def __init__(self, addresses=None, *, hide_submission_until=None):
        self.addresses = dict(addresses or {})
        self.hide_submission_until = hide_submission_until
        self.calls = 0

    def read_namespaced_service(self, name, namespace):
        self.calls += 1
        if (self.hide_submission_until is not None
                and name == "fabriek-submission-api"
                and self.calls <= self.hide_submission_until):
            raise _MissingService()
        key = (namespace, name)
        if key not in self.addresses:
            raise _MissingService()
        return SimpleNamespace(
            spec=SimpleNamespace(cluster_ip=self.addresses[key]))

    def read_namespaced_endpoints(self, name, namespace):
        if name != "kubernetes":
            raise _MissingService()
        return SimpleNamespace(subsets=[SimpleNamespace(
            addresses=[SimpleNamespace(ip="57.169.5.7")])])


def test_run_cluster_apply_discovers_control_plane_ips(tmp_path):
    from fabriek.cluster.deploy import run_cluster_apply

    profile_file = tmp_path / "profiles.yaml"
    profile_file.write_text(
        "profiles:\n  - name: pkg\n    targets:\n      - a.example:443\n",
        encoding="utf-8")
    reader = _ServiceReader({
        ("fabriek-system", "fabriek-submission-api"): "10.96.0.10",
        ("default", "kubernetes"): "10.96.0.1"})
    applied = []

    def fake_apply(documents, **kwargs):
        applied.append(documents)
        return len(documents)

    rc = run_cluster_apply([
        "--engine-image", ENGINE_IMAGE, "--allow-unpinned-engine-image",
        "--run-data-storage-class", "local-path",
        "--run-data-access-mode", "ReadWriteOnce",
        "--egress-profile-file", str(profile_file)],
        api=object(), reader=reader, apply_fn=fake_apply, environ={})
    assert rc == 0
    assert len(applied) == 1
    docs = applied[0]
    policy = next(doc for doc in docs if doc.get("kind") == "NetworkPolicy"
                  and doc["metadata"]["name"] == "fabriek-worker-egress"
                  and doc["metadata"]["namespace"] == "fabriek-system")
    cidrs = [rule["to"][0]["ipBlock"]["cidr"]
             for rule in policy["spec"]["egress"]
             if rule["to"][0].get("ipBlock")]
    assert cidrs == ["10.96.0.10/32", "10.96.0.1/32", "57.169.5.7/32"]
    worker = next(doc for doc in docs if doc.get("kind") == "Deployment"
                  and doc["metadata"]["name"] == "fabriek-workers")
    no_proxy = next(entry["value"] for entry in
                    worker["spec"]["template"]["spec"]["containers"][0]["env"]
                    if entry["name"] == "NO_PROXY")
    assert "10.96.0.10" in no_proxy and "10.96.0.1" in no_proxy


def test_run_cluster_apply_reapplies_worker_after_service_is_created(tmp_path):
    from fabriek.cluster.deploy import run_cluster_apply

    profile_file = tmp_path / "profiles.yaml"
    profile_file.write_text(
        "profiles:\n  - name: pkg\n    targets:\n      - a.example:443\n",
        encoding="utf-8")
    # First read of the submission Service is 404; once the first apply has
    # created it, the second read finds the assigned IP.
    reader = _ServiceReader({
        ("default", "kubernetes"): "10.96.0.1"},
        hide_submission_until=2)
    applied = []

    def fake_apply(documents, **kwargs):
        applied.append(documents)
        if len(applied) == 1:
            reader.addresses[
                ("fabriek-system", "fabriek-submission-api")] = "10.96.0.10"
        return len(documents)

    rc = run_cluster_apply([
        "--engine-image", ENGINE_IMAGE, "--allow-unpinned-engine-image",
        "--run-data-storage-class", "local-path",
        "--run-data-access-mode", "ReadWriteOnce",
        "--egress-profile-file", str(profile_file)],
        api=object(), reader=reader, apply_fn=fake_apply, environ={})
    assert rc == 0
    assert len(applied) == 2
    second = applied[1]
    names = {(doc["kind"], doc["metadata"]["name"]) for doc in second}
    assert ("Deployment", "fabriek-workers") in names
    assert ("NetworkPolicy", "fabriek-worker-egress") in names
    policy = next(doc for doc in second if doc.get("kind") == "NetworkPolicy"
                  and doc["metadata"]["name"] == "fabriek-worker-egress")
    cidrs = [rule["to"][0]["ipBlock"]["cidr"]
             for rule in policy["spec"]["egress"]
             if rule["to"][0].get("ipBlock")]
    assert cidrs == ["10.96.0.10/32", "10.96.0.1/32", "57.169.5.7/32"]


def test_apply_waits_for_generated_proxies_before_rolling_workloads(monkeypatch):
    from fabriek.cluster import deploy as deploy_mod
    from fabriek.cluster.egress import EgressProfile

    profiles = (EgressProfile("pkg", ("a.example:443",)),)
    docs = load_manifests(
        engine_image=ENGINE_IMAGE, run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce", egress_profiles=profiles,
        submission_api_ip="10.96.0.10", kubernetes_api_ip="10.96.0.1")
    events = []

    def fake_apply_one(api, k8s_client, k8s_utils, doc):
        events.append(("apply", doc["kind"], doc["metadata"]["name"]))

    monkeypatch.setattr(deploy_mod, "_apply_one_document", fake_apply_one)

    def waiter(group):
        events.append(("wait", {
            (doc["kind"], doc["metadata"]["name"]) for doc in group}))

    applied_count = deploy_mod.apply_manifests(
        docs, client=object(), allowed_unpinned={ENGINE_IMAGE}, waiter=waiter)
    assert applied_count == len(docs)
    proxy_apply = next(
        index for index, event in enumerate(events)
        if event[0] == "apply" and event[2] == "fabriek-egress-pkg")
    proxy_wait = next(
        index for index, event in enumerate(events)
        if event[0] == "wait"
        and ("Deployment", "fabriek-egress-pkg") in event[1])
    worker_apply = next(
        index for index, event in enumerate(events)
        if event[0] == "apply" and event[2] == "fabriek-workers")
    assert proxy_apply < proxy_wait < worker_apply
