"""Cluster egress trust boundary (084): profiles, generated stack, RunEgress."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from fabriek.cluster.deploy import load_manifests, _stage_documents
from fabriek.cluster.egress import (
    API_MANAGER, EGRESS_CONFIG_NAME, EGRESS_NAMESPACE, MANAGED_BY_LABEL,
    PROFILE_LABEL, PROXY_NAME, PROXY_NAME_LABEL, RUN_LABEL,
    WORKER_EGRESS_SERVICE, WORKER_PROXY_NAME, EgressProfile,
    EgressProfileError, RunEgress, build_egress_config,
    build_profile_configmap, build_proxy_deployment,
    build_proxy_network_policy, build_proxy_service, build_run_network_policy,
    build_worker_egress_network_policy, build_worker_proxy_deployment,
    build_worker_proxy_network_policy, build_worker_proxy_service,
    canonical_profile_set, load_profile_file, parse_profile_document,
    profile_names, profile_set_hash, profile_targets_hash,
    render_egress_documents, run_policy_name)
from fabriek.cluster.k8s_backend import build_pod_manifest

DIGEST_IMAGE = ("ghcr.io/lukedawilson/fabriek/engine@sha256:" + "a" * 64)
PROFILE_FILE = Path(__file__).parents[1] / "fabriek/egress-profiles.yaml"


def _doc(**targets):
    return {"profiles": [{"name": "pkg", "targets": list(targets.get("t", [
        "pypi.org:443", "github.com:443"]))}]}


def test_parses_the_tracked_dogfood_profile_file():
    profiles = load_profile_file(PROFILE_FILE)
    assert profile_names(profiles) == ("package-registries",)
    assert len(profiles[0].targets) == 15
    assert all(target.endswith(":443") for target in profiles[0].targets)
    assert "pypi.org:443" in profiles[0].targets


def test_rejects_duplicate_names_unknown_keys_and_empty_lists():
    with pytest.raises(EgressProfileError, match="duplicate"):
        parse_profile_document({"profiles": [
            {"name": "a", "targets": ["x.example:443"]},
            {"name": "a", "targets": ["y.example:443"]}]})
    with pytest.raises(EgressProfileError, match="unknown"):
        parse_profile_document({"profiles": [], "extra": True})
    with pytest.raises(EgressProfileError, match="non-empty"):
        parse_profile_document({"profiles": [
            {"name": "a", "targets": []}]})
    with pytest.raises(EgressProfileError, match="at least one"):
        parse_profile_document({"profiles": []})


@pytest.mark.parametrize("target", [
    "pypi.org",                    # bare host, no port
    "pypi.org:443/path",
    "https://pypi.org:443",
    "user:pass@pypi.org:443",
    "*.pypi.org:443",
    "10.0.0.1:443",
    "10.0.0.0/8:443",
    "pypi.org:0",
    "pypi.org:70000",
    "PYPI.ORG:443",
])
def test_rejects_malformed_targets(target):
    with pytest.raises(EgressProfileError):
        parse_profile_document({"profiles": [
            {"name": "pkg", "targets": [target]}]})


def test_rejects_invalid_names():
    with pytest.raises(EgressProfileError, match="DNS label"):
        parse_profile_document({"profiles": [
            {"name": "Bad_Name", "targets": ["x.example:443"]}]})


def test_profile_hash_changes_with_targets_and_is_canonical():
    first = (EgressProfile("pkg", ("a.example:443",)),)
    second = (EgressProfile("pkg", ("a.example:8443",)),)
    assert profile_set_hash(first) != profile_set_hash(second)
    assert canonical_profile_set(first) == canonical_profile_set(
        (EgressProfile("pkg", ("a.example:443",)),))
    assert profile_targets_hash(first[0]) != profile_targets_hash(second[0])


def test_configmap_carries_only_its_single_profile():
    profile = EgressProfile("pkg", ("a.example:443",))
    configmap = build_profile_configmap(profile)
    assert configmap["metadata"]["namespace"] == EGRESS_NAMESPACE
    document = yaml.safe_load(configmap["data"]["policy.json"])
    assert document == {"name": "pkg", "targets": ["a.example:443"]}


def test_egress_config_carries_names_namespace_and_hash_only():
    profiles = (EgressProfile("pkg", ("a.example:443",)),)
    configmap = build_egress_config(profiles)
    assert configmap["metadata"]["name"] == EGRESS_CONFIG_NAME
    assert configmap["metadata"]["namespace"] == "fabriek-system"
    assert configmap["data"]["profiles"] == "pkg"
    assert configmap["data"]["namespace"] == EGRESS_NAMESPACE
    assert configmap["data"]["hash"] == profile_set_hash(profiles)
    assert set(configmap["data"]) == {"profiles", "namespace", "hash"}


def test_one_configmap_deployment_service_and_policy_per_profile():
    profiles = (EgressProfile("a", ("a.example:443",)),
                EgressProfile("b", ("b.example:443",)))
    docs = render_egress_documents(profiles, engine_image=DIGEST_IMAGE)
    kinds = {}
    for doc in docs:
        kinds.setdefault((doc["kind"], doc["metadata"]["name"]), 0)
    for name in ("a", "b"):
        assert ("ConfigMap", f"fabriek-egress-policy-{name}") in kinds
        assert ("Deployment", f"fabriek-egress-{name}") in kinds
        assert ("Service", f"fabriek-egress-{name}") in kinds
        assert ("NetworkPolicy", f"fabriek-egress-{name}") in kinds
    # Removed profiles are not silently retained: only what was passed is
    # rendered.
    assert not any("fabriek-egress-policy-c" in key[1] for key in kinds)


def test_proxy_deployment_is_hardened_recreate_and_hash_annotated():
    profile = EgressProfile("pkg", ("a.example:443",))
    deployment = build_proxy_deployment(profile, DIGEST_IMAGE)
    spec = deployment["spec"]
    assert spec["strategy"] == {"type": "Recreate"}
    template = spec["template"]
    assert template["metadata"]["labels"] == {
        "app.kubernetes.io/part-of": "fabriek",
        PROXY_NAME_LABEL: PROXY_NAME,
        PROFILE_LABEL: "pkg",
        "app.kubernetes.io/component": "egress-proxy"}
    annotations = template["metadata"]["annotations"]
    assert annotations["fabriek.io/egress-targets"] == '["a.example:443"]'
    assert annotations["fabriek.io/egress-targets-hash"] == (
        profile_targets_hash(profile))
    pod = template["spec"]
    assert pod["automountServiceAccountToken"] is False
    container = pod["containers"][0]
    assert container["args"] == [
        "python", "-m", "fabriek.engine.egress_proxy",
        "--policy-file", "/etc/fabriek/policy.json", "--events", "-",
        "--host", "0.0.0.0", "--port", "3128"]
    assert container["readinessProbe"]["exec"]["command"]
    assert "tcpSocket" not in container["readinessProbe"]
    context = container["securityContext"]
    assert context["runAsUser"] == 1000
    assert context["readOnlyRootFilesystem"] is True
    assert context["capabilities"] == {"drop": ["ALL"]}
    assert context["seccompProfile"] == {"type": "RuntimeDefault"}
    assert container["volumeMounts"][0]["readOnly"] is True


def test_proxy_service_is_headless():
    service = build_proxy_service(EgressProfile("pkg", ("a.example:443",)))
    assert service["spec"]["clusterIP"] == "None"
    assert service["spec"]["ports"][0]["port"] == 3128


def test_proxy_policy_selects_proxy_pods_never_step_pods():
    profile = EgressProfile("pkg", ("a.example:443",))
    policy = build_proxy_network_policy(profile)
    selector = policy["spec"]["podSelector"]["matchLabels"]
    assert selector[PROXY_NAME_LABEL] == PROXY_NAME
    assert selector[PROFILE_LABEL] == "pkg"
    step = build_pod_manifest(
        run_id="r1", step_name="dev", tenant_id="t", owner_id="o",
        image=DIGEST_IMAGE, command=["true"], workspace_pvc="ws",
        egress_profile="pkg")
    labels = step["metadata"]["labels"]
    assert PROXY_NAME_LABEL not in labels
    assert not all(labels.get(key) == value
                   for key, value in selector.items())


def test_two_runs_same_profile_share_the_proxy_different_do_not():
    same_a = build_run_network_policy("run-a", "pkg")
    same_b = build_run_network_policy("run-b", "pkg")
    other = build_run_network_policy("run-c", "other")
    def proxy_rule(policy):
        return policy["spec"]["egress"][1]["to"][0]["podSelector"]["matchLabels"]
    assert proxy_rule(same_a) == proxy_rule(same_b)
    assert proxy_rule(same_a) != proxy_rule(other)


def test_no_profile_run_policy_is_empty_ingress_and_egress():
    policy = build_run_network_policy("run-x", None)
    assert policy["spec"]["ingress"] == []
    assert policy["spec"]["egress"] == []


def test_run_policy_name_and_labels_are_deterministic():
    first = build_run_network_policy("run-a", "pkg")
    second = build_run_network_policy("run-a", "pkg")
    assert first["metadata"]["name"] == second["metadata"]["name"]
    assert first["metadata"]["name"] == run_policy_name("run-a")
    assert first["metadata"]["labels"] == {
        RUN_LABEL: "run-a", MANAGED_BY_LABEL: API_MANAGER}
    assert first["spec"]["podSelector"]["matchLabels"] == {RUN_LABEL: "run-a"}
    assert run_policy_name("run-a") != run_policy_name("run-b")


def test_profile_policy_egress_targets_the_profile_proxy():
    policy = build_run_network_policy("run-a", "pkg")
    egress = policy["spec"]["egress"]
    assert egress[0]["ports"][0] == {"protocol": "UDP", "port": 53}
    rule = egress[1]
    assert rule["to"][0]["namespaceSelector"]["matchLabels"] == {
        "kubernetes.io/metadata.name": EGRESS_NAMESPACE}
    assert rule["to"][0]["podSelector"]["matchLabels"] == {
        PROXY_NAME_LABEL: PROXY_NAME, PROFILE_LABEL: "pkg"}
    assert rule["ports"] == [{"protocol": "TCP", "port": 3128}]


def test_worker_proxy_and_egress_policy_are_generated():
    deployment = build_worker_proxy_deployment(DIGEST_IMAGE)
    labels = deployment["spec"]["template"]["metadata"]["labels"]
    assert labels[PROXY_NAME_LABEL] == WORKER_PROXY_NAME
    args = deployment["spec"]["template"]["spec"]["containers"][0]["args"]
    assert "--allow-public" in args
    service = build_worker_proxy_service()
    assert service["metadata"]["name"] == WORKER_EGRESS_SERVICE
    policy = build_worker_proxy_network_policy()
    assert policy["spec"]["podSelector"]["matchLabels"] == {
        PROXY_NAME_LABEL: WORKER_PROXY_NAME}
    ingress = policy["spec"]["ingress"][0]["from"][0]
    assert ingress["namespaceSelector"]["matchLabels"] == {
        "kubernetes.io/metadata.name": "fabriek-system"}


def test_worker_egress_policy_allows_only_control_plane_and_proxy():
    policy = build_worker_egress_network_policy(
        submission_api_ip="10.96.0.10", kubernetes_api_ip="10.96.0.1")
    egress = policy["spec"]["egress"]
    assert egress[0]["ports"][0] == {"protocol": "UDP", "port": 53}
    cidrs = []
    for rule in egress:
        if rule["to"][0].get("ipBlock"):
            cidrs.append(rule["to"][0]["ipBlock"]["cidr"])
    assert cidrs == ["10.96.0.10/32", "10.96.0.1/32"]
    api_rule = egress[1]
    assert api_rule["to"][0]["podSelector"]["matchLabels"] == {
        "app": "fabriek-submission-api"}
    # No broad public egress rule is present.
    assert "0.0.0.0/0" not in cidrs
    proxy_rule = egress[-1]
    assert proxy_rule["to"][0]["podSelector"]["matchLabels"] == {
        PROXY_NAME_LABEL: WORKER_PROXY_NAME}


def test_staged_apply_orders_egress_before_control_plane_workloads():
    profiles = (EgressProfile("pkg", ("a.example:443",)),)
    docs = load_manifests(
        engine_image=DIGEST_IMAGE, run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce", egress_profiles=profiles,
        submission_api_ip="10.96.0.10", kubernetes_api_ip="10.96.0.1")
    staged = _stage_documents(docs)
    index = {(doc["kind"], doc["metadata"]["name"]): position
             for position, doc in enumerate(staged)}
    assert index[("Namespace", "fabriek-egress")] < index[
        ("Deployment", "fabriek-egress-pkg")]
    assert index[("ConfigMap", "fabriek-egress-config")] < index[
        ("Deployment", "fabriek-submission-api")]
    assert index[("Deployment", "fabriek-egress-pkg")] < index[
        ("Deployment", "fabriek-workers")]
    assert index[("NetworkPolicy", "fabriek-sandbox-default-deny")] < index[
        ("Deployment", "fabriek-workers")]


class _ApiError(Exception):
    def __init__(self, status):
        super().__init__(f"status {status}")
        self.status = status


class _FakeNetworking:
    def __init__(self, *, existing=None, fail_create_status=None,
                 fail_delete_status=None):
        self.stored = dict(existing or {})
        self.created = []
        self.replaced = []
        self.deleted = []
        self.fail_create_status = fail_create_status
        self.fail_delete_status = fail_delete_status

    def replace_namespaced_network_policy(self, name, namespace, manifest):
        if name not in self.stored:
            raise _ApiError(404)
        self.stored[name] = manifest
        self.replaced.append(name)

    def create_namespaced_network_policy(self, namespace, manifest):
        if self.fail_create_status is not None:
            raise _ApiError(self.fail_create_status)
        name = manifest["metadata"]["name"]
        self.stored[name] = manifest
        self.created.append(name)

    def delete_namespaced_network_policy(self, name, namespace):
        if self.fail_delete_status is not None:
            raise _ApiError(self.fail_delete_status)
        if name not in self.stored:
            raise _ApiError(404)
        del self.stored[name]
        self.deleted.append(name)

    def list_namespaced_network_policy(self, namespace, label_selector=None):
        items = []
        for manifest in self.stored.values():
            labels = manifest["metadata"]["labels"]
            if label_selector and (
                    f"{MANAGED_BY_LABEL}={API_MANAGER}" not in label_selector):
                continue
            if label_selector and labels.get(MANAGED_BY_LABEL) != API_MANAGER:
                continue
            items.append(SimpleNamespace(
                metadata=SimpleNamespace(
                    name=manifest["metadata"]["name"], labels=labels)))
        return SimpleNamespace(items=items)


def test_run_egress_creates_one_named_policy():
    fake = _FakeNetworking()
    egress = RunEgress(client=fake)
    name = egress.ensure_run("run-a", "pkg")
    assert name == run_policy_name("run-a")
    assert fake.created == [name]
    stored = fake.stored[name]
    assert stored["metadata"]["labels"][MANAGED_BY_LABEL] == API_MANAGER


def test_run_egress_creates_without_requiring_networkpolicy_update():
    name = run_policy_name("run-a")
    fake = _FakeNetworking(existing={name: build_run_network_policy(
        "run-a", "old")})
    RunEgress(client=fake).ensure_run("run-a", "pkg")
    assert fake.replaced == []
    assert name in fake.stored


def test_run_egress_creation_failure_is_loud():
    fake = _FakeNetworking(fail_create_status=500)
    with pytest.raises(_ApiError):
        RunEgress(client=fake).ensure_run("run-a", "pkg")
    assert fake.stored == {}


def test_run_egress_delete_treats_missing_as_success():
    assert RunEgress(client=_FakeNetworking()).delete_run("run-a") is True


def test_run_egress_delete_keeps_row_on_forbidden_or_server_error():
    for status in (403, 500):
        fake = _FakeNetworking(existing={
            run_policy_name("run-a"): build_run_network_policy("run-a", "pkg")},
            fail_delete_status=status)
        with pytest.raises(_ApiError):
            RunEgress(client=fake).delete_run("run-a")


def test_run_egress_reconciles_orphan_managed_policies():
    orphan = run_policy_name("gone")
    keep = run_policy_name("kept")
    fake = _FakeNetworking(existing={
        orphan: build_run_network_policy("gone", "pkg"),
        keep: build_run_network_policy("kept", "pkg")})
    removed = RunEgress(client=fake).reconcile(["kept"])
    assert removed == [orphan]
    assert keep in fake.stored
    assert orphan not in fake.stored
    assert fake.deleted == [orphan]
