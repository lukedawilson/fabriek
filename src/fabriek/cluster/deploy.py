"""Deploy the control-plane manifests (unit 6, ID-10).

Plain versioned YAML, no templating engine: the files are read, validated
against the fixed safety rules (no LoadBalancer, no Ingress, digest-pinned
images, PSA restricted namespaces), and applied with the official client.
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path
from typing import Any, Iterable

import yaml

MANIFESTS_DIR = Path(__file__).with_name("manifests")
TEMPLATES_DIR = MANIFESTS_DIR / "templates"
FORBIDDEN_KINDS = {"Ingress"}
FORBIDDEN_SERVICE_TYPES = {"LoadBalancer", "NodePort"}
ENGINE_IMAGE_PLACEHOLDER = "__ENGINE_IMAGE__"
RUN_DATA_ACCESS_MODE_PLACEHOLDER = "__RUN_DATA_ACCESS_MODE__"
RUN_DATA_STORAGE_CLASS_PLACEHOLDER = "__RUN_DATA_STORAGE_CLASS__"
TENANT_MAP_JSON_PLACEHOLDER = "__TENANT_MAP_JSON__"
TENANT_MAP_HASH_PLACEHOLDER = "__TENANT_MAP_HASH__"
TENANT_MAP_ENV = "FABRIEK_TENANT_MAP"
EGRESS_PROFILE_SET_HASH_PLACEHOLDER = "__EGRESS_PROFILE_SET_HASH__"
NO_PROXY_IPS_PLACEHOLDER = "__EGRESS_NO_PROXY_IPS__"
ROLLOUT_TIMEOUT_SECONDS = 300.0


class ManifestError(RuntimeError):
    """A manifest violates a fixed deployment rule."""


def manifest_files(directory: str | Path | None = None) -> list[Path]:
    base = Path(directory) if directory else MANIFESTS_DIR
    return sorted(path for path in base.glob("*.yaml") if path.is_file())


def load_manifests(directory: str | Path | None = None, *,
                   engine_image: str | None = None,
                   run_data_access_mode: str | None = None,
                   run_data_storage_class: str | None = None,
                   tenant_map: Any = None,
                   egress_profiles: Any = None,
                   submission_api_ip: str = "",
                   kubernetes_api_ip: str = "",
                   kubernetes_endpoint_ip: str = "") -> list[dict[str, Any]]:
    """Load and substitute the bundled manifests.

    The shared run-data claim requires an explicit storage class and access
    mode: there is no provider default, because a class name alone does not
    prove a working RWX backend.
    """
    if not run_data_storage_class:
        raise ManifestError(
            "the run-data claim needs an explicit storage class: pass "
            "--run-data-storage-class (kind uses local-path; a real RWX class "
            "must first pass the bind/two-pod mount check)")
    if not run_data_access_mode:
        raise ManifestError(
            "the run-data claim needs an explicit access mode: pass "
            "--run-data-access-mode (kind uses ReadWriteOnce; RWX requires a "
            "probed backend)")
    documents: list[dict[str, Any]] = []
    for path in manifest_files(directory):
        loaded = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
        documents.extend(doc for doc in loaded if doc)
    _substitute_engine_image(documents, engine_image)
    _substitute_run_data_claim(
        documents, access_mode=run_data_access_mode,
        storage_class=run_data_storage_class)
    _substitute_tenant_map(documents, tenant_map)
    _substitute_egress_hash(documents, egress_profiles)
    _substitute_service_ips(
        documents, submission_api_ip=submission_api_ip,
        kubernetes_api_ip=kubernetes_api_ip)
    if egress_profiles is not None:
        documents.extend(_generated_egress_documents(
            egress_profiles, engine_image=engine_image,
            submission_api_ip=submission_api_ip,
            kubernetes_api_ip=kubernetes_api_ip,
            kubernetes_endpoint_ip=kubernetes_endpoint_ip))
    return documents


def _generated_egress_documents(profiles: Any, *, engine_image: str | None,
                                submission_api_ip: str,
                                kubernetes_api_ip: str,
                                kubernetes_endpoint_ip: str = ""
                                ) -> list[dict[str, Any]]:
    from .egress import render_egress_documents

    if not engine_image:
        raise ManifestError(
            "generated egress proxies need the engine image: pass "
            "--engine-image")
    return render_egress_documents(
        profiles, engine_image=engine_image,
        submission_api_ip=submission_api_ip,
        kubernetes_api_ip=kubernetes_api_ip,
        kubernetes_endpoint_ip=kubernetes_endpoint_ip)


def _substitute_service_ips(documents: Iterable[dict[str, Any]], *,
                            submission_api_ip: str,
                            kubernetes_api_ip: str) -> None:
    """Append the discovered control-plane Service IPs to the worker NO_PROXY.

    ``load_incluster_config`` targets the Kubernetes API by Service IP, and the
    worker reaches the submission API by Service IP too; both must bypass the
    worker proxy or the address filter would reject them.
    """
    ips = [ip for ip in (submission_api_ip, kubernetes_api_ip) if ip]
    suffix = "," + ",".join(ips) if ips else ""
    for doc in documents:
        for container in _containers(doc):
            for entry in container.get("env") or []:
                value = entry.get("value")
                if isinstance(value, str) and NO_PROXY_IPS_PLACEHOLDER in value:
                    entry["value"] = value.replace(NO_PROXY_IPS_PLACEHOLDER, suffix)


def _substitute_run_data_claim(
        documents: Iterable[dict[str, Any]], *, access_mode: str,
        storage_class: str) -> None:
    text_mode = str(access_mode)
    text_class = str(storage_class)
    for doc in documents:
        spec = doc.get("spec") or {}
        modes = spec.get("accessModes")
        if isinstance(modes, list):
            for index, value in enumerate(modes):
                if value == RUN_DATA_ACCESS_MODE_PLACEHOLDER:
                    modes[index] = text_mode
        if spec.get("storageClassName") == RUN_DATA_STORAGE_CLASS_PLACEHOLDER:
            spec["storageClassName"] = text_class


def _substitute_tenant_map(documents: Iterable[dict[str, Any]],
                           tenant_map: Any) -> None:
    """Fill the non-sensitive map ConfigMap, its hash, and the Secret Role."""
    from .secret_provider import TenantSecretMap

    try:
        mapping = (tenant_map if isinstance(tenant_map, TenantSecretMap)
                   else TenantSecretMap(tenant_map or {}))
    except ValueError as exc:
        # Tenant-map validation failures are operator usage errors: surface
        # one clean line, never a raw traceback from the apply entry point.
        raise ManifestError(str(exc)) from exc
    canonical = mapping.canonical_json()
    secret_names = list(mapping.secret_names())
    for doc in documents:
        kind = doc.get("kind")
        name = str((doc.get("metadata") or {}).get("name", ""))
        if kind == "ConfigMap" and name == "fabriek-tenant-map":
            data = doc.setdefault("data", {})
            if data.get("map") == TENANT_MAP_JSON_PLACEHOLDER:
                data["map"] = canonical
        if kind == "Role" and name == "fabriek-tenant-secrets":
            doc["rules"] = ([{
                "apiGroups": [""],
                "resources": ["secrets"],
                "resourceNames": secret_names,
                "verbs": ["get"],
            }] if secret_names else [])
        if kind in {"Deployment", "CronJob"}:
            template = _pod_template(doc)
            meta = template.get("metadata") if template else None
            if isinstance(meta, dict):
                annotations = meta.setdefault("annotations", {})
                digest = _map_hash(canonical)
                for key, value in list(annotations.items()):
                    if value == TENANT_MAP_HASH_PLACEHOLDER:
                        annotations[key] = digest


def _substitute_egress_hash(documents: Iterable[dict[str, Any]],
                            profiles: Any) -> None:
    from .egress import profile_set_hash

    digest = profile_set_hash(tuple(profiles or ()))
    for doc in documents:
        if doc.get("kind") not in {"Deployment", "CronJob", "Pod"}:
            continue
        template = _pod_template(doc)
        meta = template.get("metadata") if template else None
        if isinstance(meta, dict):
            annotations = meta.setdefault("annotations", {})
            for key, value in list(annotations.items()):
                if value == EGRESS_PROFILE_SET_HASH_PLACEHOLDER:
                    annotations[key] = digest


def _map_hash(canonical: str) -> str:
    import hashlib
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _pod_template(doc: dict[str, Any]) -> dict[str, Any] | None:
    spec = doc.get("spec") or {}
    if doc.get("kind") == "CronJob":
        spec = ((spec.get("jobTemplate") or {}).get("spec") or {})
    template = spec.get("template")
    return template if isinstance(template, dict) else None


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
                    client: Any | None = None,
                    waiter: Any | None = None,
                    rollout_timeout: float = ROLLOUT_TIMEOUT_SECONDS) -> int:
    """Apply every document as create-or-replace (idempotent re-apply).

    Documents are applied in dependency stages, and each stage's Deployments
    are waited on until ready before the next stage starts, so a proxy stack
    and its control-plane clients are healthy before they roll. ``waiter`` is
    injectable for tests; the default waits on the live cluster's Deployments.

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
    staged = _stage_documents(docs)
    for group in _stage_groups(staged):
        for doc in group:
            _apply_one_document(api, k8s_client, k8s_utils, doc)
        if waiter is not None:
            waiter(group)
        else:
            _wait_group_ready(api, k8s_client, group,
                              timeout=rollout_timeout)
    return len(docs)


def _apply_one_document(api: Any, k8s_client: Any, k8s_utils: Any,
                        doc: dict[str, Any]) -> None:
    try:
        k8s_utils.create_from_dict(api, doc, verbose=False)
    except Exception as exc:  # noqa: BLE001 - classify below
        if not _is_conflict(exc):
            raise
        _replace_existing(api, k8s_client, doc)


def _wait_group_ready(api: Any, k8s_client: Any,
                      group: Iterable[dict[str, Any]], *,
                      timeout: float) -> None:
    deployments = [doc for doc in group if doc.get("kind") == "Deployment"]
    if not deployments:
        return
    apps = k8s_client.AppsV1Api(api_client=api)
    for doc in deployments:
        meta = doc.get("metadata") or {}
        _wait_deployment_ready(
            apps, str(meta.get("namespace") or "default"),
            str(meta.get("name")), timeout=timeout)


def _wait_deployment_ready(apps: Any, namespace: str, name: str, *,
                           timeout: float,
                           poll_interval: float = 2.0) -> None:
    """Poll a Deployment until every desired replica is updated and available.

    On a ``Recreate`` Deployment this proves the new pod (a fresh UID) is
    serving before the caller rolls its dependents; a template change cannot
    look ready while an old pod is still up. Bounded so a stuck rollout fails
    with its own message instead of hanging.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            live = apps.read_namespaced_deployment_status(name, namespace)
        except Exception as exc:  # noqa: BLE001 - 404 means not visible yet
            if getattr(exc, "status", None) != 404:
                raise
        else:
            if _deployment_ready(live):
                return
        if time.monotonic() >= deadline:
            raise ManifestError(
                f"Deployment {namespace}/{name} did not become ready within "
                f"{timeout:.0f}s")
        time.sleep(poll_interval)


def _deployment_ready(deployment: Any) -> bool:
    spec = getattr(deployment, "spec", None)
    status = getattr(deployment, "status", None)
    if status is None:
        return False
    desired = getattr(spec, "replicas", 1)
    desired = 1 if desired is None else int(desired)
    available = int(getattr(status, "available_replicas", 0) or 0)
    updated = int(getattr(status, "updated_replicas", 0) or 0)
    observed = int(getattr(status, "observed_generation", 0) or 0)
    generation = int(getattr(getattr(deployment, "metadata", None),
                             "generation", 0) or 0)
    return (available >= desired and updated >= desired
            and observed >= generation)


def _stage_group(doc: dict[str, Any]) -> int:
    from .egress import EGRESS_NAMESPACE

    kind = doc.get("kind")
    namespace = (doc.get("metadata") or {}).get("namespace")
    if kind == "Namespace":
        return 0
    if kind in {"ServiceAccount", "ConfigMap", "Role", "RoleBinding",
                "ClusterRole", "ClusterRoleBinding", "Secret"}:
        return 1 if namespace == EGRESS_NAMESPACE else 3
    if namespace == EGRESS_NAMESPACE and kind in {
            "Deployment", "Service", "NetworkPolicy"}:
        return 1
    if kind == "NetworkPolicy":
        return 2
    if kind in {"PersistentVolumeClaim"}:
        return 2
    return 4


def _stage_documents(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order the apply so dependencies exist before the workloads that use
    them: namespaces and egress config/proxies first, then the sandbox deny and
    worker egress policy, then the control-plane workloads last."""
    return sorted(documents, key=_stage_group)


def _stage_groups(documents: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    for doc in documents:
        group = _stage_group(doc)
        if groups and _stage_group(groups[-1][0]) == group:
            groups[-1].append(doc)
        else:
            groups.append([doc])
    return groups


def _is_conflict(exc: Exception) -> bool:
    errors = getattr(exc, "api_exceptions", None)
    if errors:
        return all(getattr(error, "status", None) == 409 for error in errors)
    return getattr(exc, "status", None) == 409


def _replace_existing(api: Any, k8s_client: Any,
                      doc: dict[str, Any]) -> None:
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
    """A PVC is create-only; a size/class/mode change fails with the remedy."""
    spec = doc.get("spec") or {}
    name = (doc.get("metadata") or {}).get("name")
    existing_spec = getattr(existing, "spec", None)
    resources = getattr(existing_spec, "resources", None)
    current_size = None
    if resources is not None:
        requests = getattr(resources, "requests", None)
        if requests:
            current_size = requests.get("storage")
    requested = (spec.get("resources") or {}).get("requests", {}).get("storage")
    if current_size is not None and requested and str(current_size) != str(
            requested):
        raise ManifestError(
            f"PersistentVolumeClaim {name!r} already exists at {current_size} "
            f"and the manifest requests {requested}: a PVC size is immutable. "
            "Delete the claim (and its data) before re-applying at the new "
            "size.")
    requested_class = spec.get("storageClassName")
    current_class = getattr(existing_spec, "storage_class_name", None)
    requested_modes = spec.get("accessModes")
    current_modes = getattr(existing_spec, "access_modes", None)
    if requested_class is not None and str(current_class or "") != str(
            requested_class):
        raise ManifestError(
            f"PersistentVolumeClaim {name!r} already exists with storageClass "
            f"{current_class!r} and the manifest requests "
            f"{requested_class!r}: a PVC storage class is immutable. Take a "
            "backup, delete/recreate the claim at the selected class, and "
            "restore every byte (the claim is never deleted automatically).")
    if requested_modes is not None and current_modes is not None and set(
            current_modes) != set(requested_modes):
        raise ManifestError(
            f"PersistentVolumeClaim {name!r} already exists with accessModes "
            f"{sorted(current_modes)} and the manifest requests "
            f"{sorted(requested_modes)}: access modes are immutable. Take a "
            "backup, delete/recreate the claim, and restore every byte (the "
            "claim is never deleted automatically).")


def _parse_tenant_secrets(values: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for entry in values or []:
        tenant, sep, secret = entry.partition("=")
        if not sep or not tenant.strip() or not secret.strip():
            raise ManifestError(
                f"--tenant-secret must be TENANT=SECRET; got {entry!r}")
        if tenant in mapping:
            raise ManifestError(
                f"--tenant-secret repeats tenant {tenant!r}")
        mapping[tenant] = secret
    return mapping


def run_cluster_apply(argv: list[str], *, api: Any | None = None,
                      reader: Any | None = None,
                      apply_fn: Any | None = None,
                      environ: dict[str, str] | None = None) -> int:
    """Apply the control-plane manifests, discovering the two Service IPs the
    worker needs to reach the submission API and the Kubernetes API."""
    parser = _apply_parser()
    args = parser.parse_args(argv)
    allowed = ({args.engine_image}
               if args.engine_image and args.allow_unpinned_engine_image
               else set())
    env = os.environ if environ is None else environ
    client_api = client_reader = None
    submission_api_ip = kubernetes_api_ip = kubernetes_endpoint_ip = ""
    try:
        tenant_map = _parse_tenant_secrets(args.tenant_secret)
        if args.egress_profile_file is not None:
            from .egress import EgressProfileError, load_profile_file

            try:
                profiles = load_profile_file(args.egress_profile_file)
            except (OSError, EgressProfileError) as exc:
                raise ManifestError(
                    f"cannot load --egress-profile-file "
                    f"{args.egress_profile_file!s}: {exc}") from exc
        else:
            profiles = ()
        if not args.dry_run:
            client_api, client_reader = _ensure_clients(api, reader)
            submission_api_ip, kubernetes_api_ip = discover_control_plane_ips(
                client_reader, environ=env)
            kubernetes_endpoint_ip = discover_kubernetes_endpoint(client_reader)
        documents = load_manifests(
            args.manifests, engine_image=args.engine_image,
            run_data_access_mode=args.run_data_access_mode,
            run_data_storage_class=args.run_data_storage_class,
            tenant_map=tenant_map, egress_profiles=profiles,
            submission_api_ip=submission_api_ip,
            kubernetes_api_ip=kubernetes_api_ip,
            kubernetes_endpoint_ip=kubernetes_endpoint_ip)
        validate_manifests(documents, allowed_unpinned=allowed)
    except ManifestError as exc:
        print(f"fabriek: {exc}", file=__import__("sys").stderr)
        return 1
    if args.dry_run:
        print(yaml.safe_dump_all(documents, sort_keys=False))
        return 0
    apply = apply_fn if apply_fn is not None else apply_manifests
    try:
        count = apply(documents, allowed_unpinned=allowed, client=client_api)
        if not submission_api_ip and client_reader is not None:
            submission_api_ip, refreshed_kube = discover_control_plane_ips(
                client_reader, environ=env)
            kubernetes_api_ip = kubernetes_api_ip or refreshed_kube
            if submission_api_ip:
                refreshed = load_manifests(
                    args.manifests, engine_image=args.engine_image,
                    run_data_access_mode=args.run_data_access_mode,
                    run_data_storage_class=args.run_data_storage_class,
                    tenant_map=tenant_map, egress_profiles=profiles,
                    submission_api_ip=submission_api_ip,
                    kubernetes_api_ip=kubernetes_api_ip,
                    kubernetes_endpoint_ip=kubernetes_endpoint_ip)
                ip_docs = [doc for doc in refreshed
                           if _is_worker_ip_document(doc)]
                if ip_docs:
                    apply(ip_docs, allowed_unpinned=allowed,
                          client=client_api)
    except ManifestError as exc:
        print(f"fabriek: {exc}", file=__import__("sys").stderr)
        return 1
    print(f"applied {count} manifest(s)")
    return 0


def _ensure_clients(api: Any | None,
                    reader: Any | None) -> tuple[Any, Any]:
    if api is None or reader is None:
        try:
            from kubernetes import client as k8s_client
            from kubernetes import config as k8s_config
        except ImportError as exc:
            raise ManifestError(
                "the kubernetes client is not installed - install fabriek "
                "with the [cloud] extra") from exc
        if api is None:
            k8s_config.load_kube_config()
            api = k8s_client.ApiClient()
        if reader is None:
            reader = k8s_client.CoreV1Api(api_client=api)
    return api, reader


def discover_control_plane_ips(reader: Any, *,
                               environ: dict[str, str] | None = None
                               ) -> tuple[str, str]:
    """Return (submission API, Kubernetes API) Service ClusterIPs.

    The Kubernetes API IP comes from the in-cluster environment when present
    (the worker reaches the API by IP) and otherwise from the ``kubernetes``
    Service. A missing Service reads as empty so a first apply can render the
    worker stack before the submission API Service exists.
    """
    from .egress import SUBMISSION_API_SERVICE, SYSTEM_NAMESPACE

    env = os.environ if environ is None else environ
    submission = _read_service_ip(
        reader, SYSTEM_NAMESPACE, SUBMISSION_API_SERVICE)
    kubernetes = env.get("KUBERNETES_SERVICE_HOST", "") or _read_service_ip(
        reader, "default", "kubernetes")
    return submission, kubernetes


def _read_service_ip(reader: Any, namespace: str, name: str) -> str:
    try:
        service = reader.read_namespaced_service(name, namespace)
    except Exception as exc:  # noqa: BLE001 - 404 means not created yet
        if getattr(exc, "status", None) != 404:
            raise
        return ""
    spec = getattr(service, "spec", None)
    return str(getattr(spec, "cluster_ip", "") or "")


def discover_kubernetes_endpoint(reader: Any) -> str:
    """Return the Endpoints address for the Kubernetes API, if published.

    A Service ClusterIP is only a virtual address. NetworkPolicy egress is
    evaluated against the endpoint after DNAT, so the worker policy needs the
    actual API endpoint address. AKS publishes the public API address here; in
    kind the endpoint may equal the node address.
    """
    try:
        endpoints = reader.read_namespaced_endpoints("kubernetes", "default")
    except Exception as exc:  # noqa: BLE001 - absent endpoint is not fatal
        if getattr(exc, "status", None) == 404:
            return ""
        raise
    for subset in getattr(endpoints, "subsets", None) or []:
        for address in getattr(subset, "addresses", None) or []:
            value = str(getattr(address, "ip", "") or "")
            if value:
                return value
    return ""


def _is_worker_ip_document(doc: dict[str, Any]) -> bool:
    from .egress import SYSTEM_NAMESPACE, WORKER_EGRESS_POLICY_NAME

    kind = doc.get("kind")
    meta = doc.get("metadata") or {}
    name = meta.get("name")
    if kind == "Deployment" and name == "fabriek-workers":
        return True
    # The worker proxy policy shares this name in the egress namespace; only
    # the worker egress policy in the system namespace depends on the IPs.
    return (kind == "NetworkPolicy" and name == WORKER_EGRESS_POLICY_NAME
            and meta.get("namespace") == SYSTEM_NAMESPACE)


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
    parser.add_argument("--run-data-storage-class", default=None,
                        help="storage class for the shared run-data claim "
                             "(required; kind uses local-path, a real RWX "
                             "class must first pass the bind/mount probe)")
    parser.add_argument("--run-data-access-mode", default=None,
                        help="access mode for the shared run-data claim "
                             "(required; kind uses ReadWriteOnce)")
    parser.add_argument("--tenant-secret", action="append", default=[],
                        metavar="TENANT=SECRET",
                        help="map a tenant to its Kubernetes Secret (repeat "
                             "per tenant; names only, never values)")
    parser.add_argument("--egress-profile-file", type=Path, default=None,
                        help="operator egress profile file; omitted means a "
                             "no-egress deployment for step pods")
    parser.add_argument("--allow-unpinned-engine-image", action="store_true",
                        help="kind-only: allow a non-digest engine image")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the manifests after validating them")
    return parser
