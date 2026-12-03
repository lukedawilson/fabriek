"""Deploy the control-plane manifests (unit 6, ID-10).

Plain versioned YAML, no templating engine: the files are read, validated
against the fixed safety rules (no LoadBalancer, no Ingress, digest-pinned
images, PSA restricted namespaces), and applied with the official client.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Iterable

import yaml

MANIFESTS_DIR = Path(__file__).with_name("manifests")
TEMPLATES_DIR = MANIFESTS_DIR / "templates"
FORBIDDEN_KINDS = {"Ingress"}
FORBIDDEN_SERVICE_TYPES = {"LoadBalancer", "NodePort"}
ENGINE_IMAGE_PLACEHOLDER = "__ENGINE_IMAGE__"
RUN_DATA_ACCESS_MODE_PLACEHOLDER = "__RUN_DATA_ACCESS_MODE__"
DEFAULT_RUN_DATA_ACCESS_MODE = "ReadWriteMany"


class ManifestError(RuntimeError):
    """A manifest violates a fixed deployment rule."""


def manifest_files(directory: str | Path | None = None) -> list[Path]:
    base = Path(directory) if directory else MANIFESTS_DIR
    return sorted(path for path in base.glob("*.yaml") if path.is_file())


def load_manifests(directory: str | Path | None = None, *,
                   engine_image: str | None = None,
                   run_data_access_mode: str | None = None
                   ) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for path in manifest_files(directory):
        loaded = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
        documents.extend(doc for doc in loaded if doc)
    _substitute_engine_image(documents, engine_image)
    _substitute_run_data_access_mode(
        documents, run_data_access_mode or DEFAULT_RUN_DATA_ACCESS_MODE)
    return documents


def _substitute_run_data_access_mode(documents: Iterable[dict[str, Any]],
                                     access_mode: str) -> None:
    text_mode = str(access_mode)
    for doc in documents:
        spec = doc.get("spec") or {}
        modes = spec.get("accessModes")
        if not isinstance(modes, list):
            continue
        for index, value in enumerate(modes):
            if value == RUN_DATA_ACCESS_MODE_PLACEHOLDER:
                modes[index] = text_mode


def _substitute_engine_image(documents: Iterable[dict[str, Any]],
                             engine_image: str | None) -> None:
    for doc in documents:
        for container in _containers(doc):
            if container.get("image") != ENGINE_IMAGE_PLACEHOLDER:
                continue
            if not engine_image:
                raise ManifestError(
                    "the control-plane manifests need an engine image: pass "
                    "--engine-image (the ACR-imported digest, or a local tag "
                    "such as fabriek-engine:test for a kind cluster)")
            container["image"] = engine_image


def validate_manifests(documents: Iterable[dict[str, Any]],
                       allowed_unpinned: Iterable[str] = ()) -> None:
    allowed = set(allowed_unpinned)
    for doc in documents:
        kind = doc.get("kind")
        name = str((doc.get("metadata") or {}).get("name", "<unnamed>"))
        if kind in FORBIDDEN_KINDS:
            raise ManifestError(
                f"{kind} {name} is forbidden: the control plane is internal")
        if kind == "Service":
            service_type = (doc.get("spec") or {}).get("type", "ClusterIP")
            if service_type in FORBIDDEN_SERVICE_TYPES:
                raise ManifestError(
                    f"Service {name} must stay ClusterIP, got {service_type}")
        if kind == "Namespace":
            labels = (doc.get("metadata") or {}).get("labels") or {}
            if labels.get("fabriek.io/run-id") is not None:
                if labels.get("pod-security.kubernetes.io/enforce") != "restricted":
                    raise ManifestError(
                        f"sandbox namespace {name} must enforce PSA restricted")
        if kind in {"Deployment", "Pod", "CronJob"}:
            _validate_images(doc, name, allowed)


def _validate_images(doc: dict[str, Any], name: str,
                     allowed_unpinned: set[str]) -> None:
    for container in _containers(doc):
        image = str(container.get("image") or "")
        if image in allowed_unpinned:
            continue
        if "@sha256:" not in image:
            raise ManifestError(
                f"{doc.get('kind')} {name} container image is not "
                f"digest-pinned: {image!r}")


def _containers(doc: dict[str, Any]) -> list[dict[str, Any]]:
    spec = doc.get("spec") or {}
    if doc.get("kind") == "CronJob":
        spec = ((spec.get("jobTemplate") or {}).get("spec") or {})
    if doc.get("kind") == "Pod":
        return list(spec.get("containers") or [])
    template = (spec.get("template") or {}).get("spec") or {}
    containers = list(template.get("containers") or [])
    containers.extend(template.get("initContainers") or [])
    return containers


def apply_manifests(documents: Iterable[dict[str, Any]],
                    *, kubeconfig: dict[str, Any] | None = None,
                    allowed_unpinned: Iterable[str] = (),
                    client: Any | None = None) -> int:
    """Apply every document as create-or-replace (idempotent re-apply).

    Immutable cases are handled explicitly: a Service keeps its assigned
    ``clusterIP`` and a PVC is create-only (its spec is immutable); a requested
    PVC size change fails loudly with the delete instruction rather than
    silently leaving the old size.
    """
    docs = list(documents)
    validate_manifests(docs, allowed_unpinned=allowed_unpinned)
    try:
        from kubernetes import client as k8s_client
        from kubernetes import config as k8s_config
        from kubernetes import utils as k8s_utils
    except ImportError as exc:
        raise ManifestError(
            "the kubernetes client is not installed - install fabriek with "
            "the [cloud] extra") from exc
    if client is not None:
        api = client
    else:
        if kubeconfig is not None:
            k8s_config.load_kube_config_from_dict(kubeconfig)
        else:
            k8s_config.load_kube_config()
        api = k8s_client.ApiClient()
    for doc in docs:
        try:
            k8s_utils.create_from_dict(api, doc, verbose=False)
        except Exception as exc:  # noqa: BLE001 - classify below
            if not _is_conflict(exc):
                raise
            _replace_existing(api, k8s_client, doc)
    return len(docs)


def _is_conflict(exc: Exception) -> bool:
    errors = getattr(exc, "api_exceptions", None)
    if errors:
        return all(getattr(error, "status", None) == 409 for error in errors)
    return getattr(exc, "status", None) == 409


def _replace_existing(api: Any, k8s_client: Any,
                      doc: dict[str, Any]) -> None:
    from kubernetes.client.exceptions import ApiException

    kind = doc.get("kind")
    meta = doc.get("metadata") or {}
    name = str(meta.get("name"))
    namespace = str(meta.get("namespace") or "default")
    reader, replacer, read_name, replace_name = _api_calls(k8s_client, kind)
    namespaced = "namespaced" in read_name
    try:
        if namespaced:
            existing = getattr(reader, read_name)(name, namespace)
        else:
            existing = getattr(reader, read_name)(name)
    except Exception as exc:  # noqa: BLE001 - vanished between create and replace
        if getattr(exc, "status", None) == 404:
            return
        raise
    if kind == "PersistentVolumeClaim":
        _assert_pvc_size(existing, doc)
        return
    meta = dict(meta)
    meta["resourceVersion"] = getattr(
        getattr(existing, "metadata", None), "resource_version", None)
    doc = dict(doc)
    doc["metadata"] = meta
    if kind == "Service":
        existing_spec = getattr(existing, "spec", None)
        doc_spec = dict(doc.get("spec") or {})
        doc_spec["clusterIP"] = getattr(existing_spec, "cluster_ip", None)
        cluster_ips = getattr(existing_spec, "cluster_ips", None)
        if cluster_ips:
            doc_spec["clusterIPs"] = list(cluster_ips)
        ip_families = getattr(existing_spec, "ip_families", None)
        if ip_families:
            doc_spec["ipFamilies"] = list(ip_families)
        doc["spec"] = doc_spec
    if namespaced:
        getattr(replacer, replace_name)(name, namespace, doc)
    else:
        getattr(replacer, replace_name)(name, doc)


def _api_calls(k8s_client: Any, kind: str) -> tuple[Any, Any, str]:
    """The typed read/replace call names for a manifest kind."""
    core = k8s_client.CoreV1Api()
    rbac = k8s_client.RbacAuthorizationV1Api()
    networking = k8s_client.NetworkingV1Api()
    apps = k8s_client.AppsV1Api()
    batch = k8s_client.BatchV1Api()
    table = {
        "Namespace": (core, core, "read_namespace"),
        "ServiceAccount": (core, core, "read_namespaced_service_account"),
        "Service": (core, core, "read_namespaced_service"),
        "ConfigMap": (core, core, "read_namespaced_config_map"),
        "PersistentVolumeClaim":
            (core, core, "read_namespaced_persistent_volume_claim"),
        "ClusterRole": (rbac, rbac, "read_cluster_role"),
        "ClusterRoleBinding": (rbac, rbac, "read_cluster_role_binding"),
        "Role": (rbac, rbac, "read_namespaced_role"),
        "RoleBinding": (rbac, rbac, "read_namespaced_role_binding"),
        "NetworkPolicy":
            (networking, networking, "read_namespaced_network_policy"),
        "Deployment": (apps, apps, "read_namespaced_deployment"),
        "CronJob": (batch, batch, "read_namespaced_cron_job"),
    }
    if kind not in table:
        raise ManifestError(f"create-or-replace does not support kind {kind!r}")
    reader, replacer, read_name = table[kind]
    replace_name = read_name.replace("read_", "replace_", 1)
    return reader, replacer, read_name, replace_name


def _assert_pvc_size(existing: Any, doc: dict[str, Any]) -> None:
    """A PVC is create-only; a requested size change fails with the remedy."""
    requested = (((doc.get("spec") or {}).get("resources") or {})
                 .get("requests") or {}).get("storage")
    if not requested:
        return
    existing_spec = getattr(existing, "spec", None)
    resources = getattr(existing_spec, "resources", None)
    current = None
    if resources is not None:
        requests = getattr(resources, "requests", None)
        if requests:
            current = requests.get("storage")
    if current is not None and str(current) != str(requested):
        name = (doc.get("metadata") or {}).get("name")
        raise ManifestError(
            f"PersistentVolumeClaim {name!r} already exists at {current} and "
            f"the manifest requests {requested}: a PVC size is immutable. "
            "Delete the claim (and its data) before re-applying at the new "
            "size.")


def run_cluster_apply(argv: list[str]) -> int:
    parser = _apply_parser()
    args = parser.parse_args(argv)
    allowed = {args.engine_image} if args.engine_image else set()
    try:
        documents = load_manifests(
            args.manifests, engine_image=args.engine_image,
            run_data_access_mode=args.run_data_access_mode)
        validate_manifests(documents, allowed_unpinned=allowed)
    except ManifestError as exc:
        print(f"fabriek: {exc}", file=__import__("sys").stderr)
        return 1
    if args.dry_run:
        print(yaml.safe_dump_all(documents, sort_keys=False))
        return 0
    try:
        count = apply_manifests(documents, allowed_unpinned=allowed)
    except ManifestError as exc:
        print(f"fabriek: {exc}", file=__import__("sys").stderr)
        return 1
    print(f"applied {count} manifest(s)")
    return 0


def _apply_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek cluster apply",
        description="Deploy the control-plane manifests to the current cluster.")
    parser.add_argument("--manifests", type=Path, default=None,
                        help="manifest directory (default: the bundled set)")
    parser.add_argument("--engine-image", default=None,
                        help="control-plane image reference injected into the "
                             "manifests (required: the bundled set ships a "
                             "placeholder; use the ACR-imported digest, or a "
                             "local tag for a kind cluster)")
    parser.add_argument("--run-data-access-mode", default=None,
                        help="access mode for the shared run-data claim "
                             "(default: ReadWriteMany; kind uses "
                             "ReadWriteOnce on its single node)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the manifests after validating them")
    return parser
