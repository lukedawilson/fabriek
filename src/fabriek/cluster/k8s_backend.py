"""Kubernetes sandbox backend (unit 6, FR-6.4).

The only module in the package that speaks to the Kubernetes API. Everything
that can be rendered without a live cluster is a pure function here so the
pod, namespace, PVC, and NetworkPolicy shapes are testable offline; the
backend class itself imports the official client lazily.

Security invariants (probe facts V8-V11, V16): namespaces carry
``pod-security.kubernetes.io/enforce=restricted``, step pods run as uid 1000
with a RuntimeDefault seccomp profile, privilege escalation disabled, and ALL
capabilities dropped. Step pod images must be digest-pinned; the backend never
emits a privileged context or a hostPath volume.
"""

from __future__ import annotations

import ast
import base64
import io
import ipaddress
import json
import os
import re
import shutil
import tarfile
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fabriek.engine.egress_policy import BROWSER, EgressPolicy
from fabriek.engine.isolation import (Sandbox, SandboxError,
                                      SandboxExecutionRequest,
                                      SandboxExecutionResult)
from fabriek.engine.mounts import MountSet

KUBECONFIG_ENV = "FABRIEK_KUBECONFIG_B64"
PSA_ENFORCE_LABEL = "pod-security.kubernetes.io/enforce"
PSA_ENFORCE_VALUE = "restricted"
RUN_LABEL = "fabriek.io/run-id"
STEP_LABEL = "fabriek.io/step"
TENANT_LABEL = "fabriek.io/tenant-id"
OWNER_LABEL = "fabriek.io/owner-id"
WORKER_SA = "fabriek-worker"
CONTROL_PLANE_SA = "fabriek-control-plane"

RUN_AS_USER = 1000

_DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
_CIDR_RE = re.compile(r"^[0-9a-fA-F:.]+/[0-9]{1,3}$")


class ImageReferenceError(ValueError):
    """A step pod image is not digest-pinned (NFR-6.5)."""


class ClusterConfigError(RuntimeError):
    """The cluster backend cannot resolve its kubeconfig (fail fast)."""


def is_digest_reference(image: str) -> bool:
    """True when ``image`` is pinned by an sha256 digest."""
    return bool(_DIGEST_RE.search(image))


def require_digest(image: str) -> str:
    """Return ``image`` or raise naming the offending tag-only reference."""
    if not is_digest_reference(image):
        raise ImageReferenceError(
            f"step images must be digest-pinned (repo@sha256:<digest>); "
            f"got {image!r}")
    return image


def decode_kubeconfig(value: str) -> dict[str, Any]:
    """Decode the single-line base64 kubeconfig delivered via the env file."""
    try:
        raw = base64.b64decode(value, validate=True)
    except Exception as exc:  # noqa: BLE001 - boundary translation
        raise ClusterConfigError(
            f"{KUBECONFIG_ENV} is not valid base64: {exc}") from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ClusterConfigError(
            f"{KUBECONFIG_ENV} does not decode to a kubeconfig object: "
            f"{exc}") from exc
    data = _parse_kubeconfig_document(text)
    if not isinstance(data, dict) or "clusters" not in data:
        raise ClusterConfigError(
            f"{KUBECONFIG_ENV} does not contain a kubeconfig clusters list")
    return data


def _parse_kubeconfig_document(text: str) -> Any:
    """Parse a kubeconfig payload as JSON or YAML.

    ``kubectl config view --raw`` emits YAML, which is what the dev cluster
    runbook base64-encodes; JSON is accepted too so a programmatic writer can
    emit either.
    """
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        import yaml

        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ClusterConfigError(
            f"{KUBECONFIG_ENV} does not decode to a kubeconfig object: "
            f"{exc}") from exc


def kubeconfig_from_env(value: str | None = None) -> dict[str, Any]:
    """Resolve the kubeconfig from ``FABRIEK_KUBECONFIG_B64`` (fail fast)."""
    raw = value if value is not None else os.environ.get(KUBECONFIG_ENV)
    if not raw:
        raise ClusterConfigError(
            f"{KUBECONFIG_ENV} is not set - prepare a cluster and export the "
            "single-line base64 kubeconfig (see the dev cluster runbook)")
    return decode_kubeconfig(raw.strip())


def load_k8s_config(kubeconfig: dict[str, Any] | None = None) -> None:
    """Load auth once, preferring an explicit kubeconfig, then the env value,
    then the in-cluster ServiceAccount. Fail loud when none is available."""
    try:
        from kubernetes import config as k8s_config
    except ImportError as exc:
        raise ClusterConfigError(
            "the kubernetes client is not installed - install fabriek with "
            "the [cloud] extra") from exc
    if kubeconfig is not None:
        k8s_config.load_kube_config_from_dict(kubeconfig)
        return
    if os.environ.get(KUBECONFIG_ENV):
        k8s_config.load_kube_config_from_dict(kubeconfig_from_env())
        return
    try:
        k8s_config.load_incluster_config()
    except Exception as exc:  # noqa: BLE001 - all auth sources exhausted
        raise ClusterConfigError(
            f"no cluster auth: set {KUBECONFIG_ENV} or run in a pod with a "
            f"ServiceAccount token ({exc})") from exc


def pod_security_context() -> dict[str, Any]:
    """Pod-level security context shared by every step and setup pod."""
    return {
        "runAsNonRoot": True,
        "runAsUser": RUN_AS_USER,
        "runAsGroup": RUN_AS_USER,
        "fsGroup": RUN_AS_USER,
        "seccompProfile": {"type": "RuntimeDefault"},
    }


def container_security_context() -> dict[str, Any]:
    """Container-level security context: no escalation, no capabilities."""
    return {
        "allowPrivilegeEscalation": False,
        "runAsNonRoot": True,
        "runAsUser": RUN_AS_USER,
        "capabilities": {"drop": ["ALL"]},
        "readOnlyRootFilesystem": False,
    }


_MEMORY_SUFFIX = {"k": "Ki", "m": "Mi", "g": "Gi", "t": "Ti"}


def translate_memory_quantity(value: str) -> str:
    """Translate a container-engine memory string (``4g``) to a K8s quantity.

    Kubernetes does not accept the bare ``g``/``m`` suffixes; a value that
    already carries a K8s binary suffix (``4Gi``) passes through.
    """
    text = str(value).strip()
    if not text:
        return text
    if text[-2:].lower() in ("ki", "mi", "gi", "ti"):
        return text
    suffix = text[-1:].lower()
    if suffix in _MEMORY_SUFFIX:
        return f"{text[:-1]}{_MEMORY_SUFFIX[suffix]}"
    return text


def _resource_requirements(memory: str | None = None,
                           cpus: float | str | None = None
                           ) -> dict[str, Any]:
    requests: dict[str, str] = {}
    limits: dict[str, str] = {}
    if memory:
        quantity = translate_memory_quantity(memory)
        requests["memory"] = quantity
        limits["memory"] = quantity
    if cpus is not None:
        cpu = str(cpus)
        requests["cpu"] = cpu
        limits["cpu"] = cpu
    if not requests:
        return {}
    return {"requests": requests, "limits": limits}


def _volumes(workspace_pvc: str, inputs: Iterable[dict[str, Any]] = (),
             extra: Iterable[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    volumes = [{"name": "workspace",
                "persistentVolumeClaim": {"claimName": workspace_pvc}}]
    volumes.extend(inputs)
    volumes.extend(extra)
    return volumes


def _volume_mounts(mount_path: str = "/workspace") -> list[dict[str, Any]]:
    return [{"name": "workspace", "mountPath": mount_path}]


def workspace_mounts(mount_set: MountSet | None,
                     mount_path: str = "/workspace"
                     ) -> tuple[list[dict[str, Any]], bool]:
    """Translate a resolved per-step mount set into pod volumeMounts.

    ``None`` keeps the legacy whole-workspace read-write mount. A declared set
    is strict-by-default (unit-5 BR-1): the workspace is read-only unless the
    step declares ``path: "."`` as ``rw``, and every declared subpath becomes
    its own rw/ro submount. Returns ``(volumeMounts, workspace_read_only)``.
    """
    if mount_set is None:
        return _volume_mounts(mount_path), False
    mounts = list(mount_set.mounts)
    if not mounts:
        return ([{"name": "workspace", "mountPath": mount_path,
                  "readOnly": True}], True)
    base_rw = any(m.path in (".", "") and m.mode == "rw" for m in mounts)
    affected = [{"name": "workspace", "mountPath": mount_path,
                 "readOnly": not base_rw}]
    for mount in mounts:
        if mount.path in (".", ""):
            continue
        affected.append({
            "name": "workspace",
            "mountPath": f"{mount_path}/{mount.path}",
            "subPath": mount.path,
            "readOnly": mount.mode != "rw",
        })
    return affected, not base_rw


def egress_allowlist(policy: EgressPolicy | None, *,
                     resolve: Any | None = None
                     ) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """Map a resolved egress policy into NetworkPolicy (cidrs, ports).

    The cluster NetworkPolicy speaks ipBlock CIDRs, so hostname targets are
    resolved at worker runtime. ``resolve(host) -> iterable[str]`` is injectable
    so the mapping is testable without DNS. An allowlist miss is impossible
    here: every declared target must resolve or the mapping fails loud.
    """
    if policy is None:
        return (), ()
    if policy.policy_class == BROWSER:
        return ("0.0.0.0/0",), ()
    resolver = resolve or _default_resolve
    cidrs: set[str] = set()
    ports: set[int] = set()
    for target in policy.targets:
        if target.port is not None:
            ports.add(int(target.port))
        host = target.host
        if is_cidr(host):
            cidrs.add(host)
            continue
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None:
            cidrs.add(f"{host}/{'128' if literal.version == 6 else '32'}")
            continue
        try:
            addresses = list(resolver(host))
        except OSError as exc:
            raise ClusterConfigError(
                f"cannot resolve egress host {host!r}: {exc}") from exc
        if not addresses:
            raise ClusterConfigError(
                f"egress host {host!r} resolved to no addresses")
        for address in addresses:
            parsed = ipaddress.ip_address(address)
            cidrs.add(
                f"{address}/{'128' if parsed.version == 6 else '32'}")
    return tuple(sorted(cidrs)), tuple(sorted(ports))


def _default_resolve(host: str) -> list[str]:
    import socket
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def build_pod_manifest(
    *,
    run_id: str,
    step_name: str,
    tenant_id: str,
    owner_id: str,
    image: str,
    command: list[str],
    workspace_pvc: str,
    service_account: str = WORKER_SA,
    memory: str | None = None,
    cpus: float | str | None = None,
    env: Mapping[str, str] | None = None,
    inputs: Iterable[dict[str, Any]] = (),
    mount_set: MountSet | None = None,
    mount_path: str = "/workspace",
    active_deadline_seconds: int | None = None,
) -> dict[str, Any]:
    """Render one step pod. Digest-pinned image, restricted context, PVC."""
    require_digest(image)
    if not command:
        raise ValueError("step pod command must not be empty")
    volume_mounts, _read_only = workspace_mounts(mount_set, mount_path)
    container: dict[str, Any] = {
        "name": "step",
        "image": image,
        "command": list(command),
        "workingDir": mount_path,
        "securityContext": container_security_context(),
        "volumeMounts": volume_mounts,
        "resources": _resource_requirements(memory, cpus),
    }
    if env:
        container["env"] = [{"name": key, "value": value}
                            for key, value in sorted(env.items())]
    spec: dict[str, Any] = {
        "serviceAccountName": service_account,
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "securityContext": pod_security_context(),
        "containers": [container],
        "volumes": _volumes(workspace_pvc, inputs),
    }
    if active_deadline_seconds is not None:
        spec["activeDeadlineSeconds"] = active_deadline_seconds
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {
            "generateName": f"fabriek-{step_name}-",
            "labels": {
                RUN_LABEL: run_id,
                STEP_LABEL: step_name,
                TENANT_LABEL: tenant_id,
                OWNER_LABEL: owner_id,
            },
        },
        "spec": spec,
    }


def build_namespace_manifest(*, namespace: str, run_id: str, tenant_id: str,
                             owner_id: str) -> dict[str, Any]:
    """Render a per-run namespace with PSA restricted enforcement (V10)."""
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": namespace,
            "labels": {
                RUN_LABEL: run_id,
                TENANT_LABEL: tenant_id,
                OWNER_LABEL: owner_id,
                PSA_ENFORCE_LABEL: PSA_ENFORCE_VALUE,
            },
        },
    }


def build_workspace_pvc(*, name: str, namespace: str, run_id: str,
                        size: str = "50Gi",
                        storage_class: str | None = None) -> dict[str, Any]:
    """Render the run workspace PVC; its provisioned size is the cap (V5-V7)."""
    spec: dict[str, Any] = {
        "accessModes": ["ReadWriteOnce"],
        "resources": {"requests": {"storage": size}},
    }
    if storage_class:
        spec["storageClassName"] = storage_class
    return {
        "apiVersion": "v1",
        "kind": "PersistentVolumeClaim",
        "metadata": {"name": name, "namespace": namespace,
                     "labels": {RUN_LABEL: run_id}},
        "spec": spec,
    }


def build_service_account(*, name: str, namespace: str, run_id: str,
                          ) -> dict[str, Any]:
    """Render the sandbox ServiceAccount step pods run under (probe V8-V11)."""
    return {
        "apiVersion": "v1",
        "kind": "ServiceAccount",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": {RUN_LABEL: run_id, "app": "fabriek-worker"},
        },
        "automountServiceAccountToken": False,
    }


def build_worker_role(*, name: str, namespace: str, run_id: str,
                      ) -> dict[str, Any]:
    """Namespaced Role for the worker ServiceAccount (probe V8).

    Only the verbs a worker needs inside one sandbox namespace: create/watch/
    delete pods, read pod logs, exec for workspace transfer, manage PVCs,
    ConfigMaps and Jobs. No Secrets and nothing cluster-scoped.
    """
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "Role",
        "metadata": {"name": name, "namespace": namespace,
                     "labels": {RUN_LABEL: run_id}},
        "rules": [
            {
                "apiGroups": [""],
                "resources": ["pods", "persistentvolumeclaims",
                              "configmaps"],
                "verbs": ["create", "get", "list", "watch", "delete"],
            },
            {"apiGroups": [""], "resources": ["pods/log"],
             "verbs": ["get"]},
            {"apiGroups": [""], "resources": ["pods/exec"],
             "verbs": ["create"]},
            {"apiGroups": ["batch"], "resources": ["jobs"],
             "verbs": ["create", "get", "list", "watch", "delete"]},
        ],
    }


def build_worker_role_binding(*, name: str, namespace: str, run_id: str,
                              service_account: str,
                              service_account_namespace: str,
                              extra_subjects: Iterable[dict[str, str]] = (),
                              ) -> dict[str, Any]:
    """Bind identities into the sandbox namespace's Role (infra ID-3).

    The step identity gets the namespaced grants the design specifies. When
    the worker process itself creates the pods it runs under the control-plane
    identity, which is added as an extra subject. Both grants are namespaced;
    the worker identity carries no cluster-scoped grant.
    """
    subjects = [{
        "kind": "ServiceAccount",
        "name": service_account,
        "namespace": service_account_namespace,
    }]
    subjects.extend(dict(subject) for subject in extra_subjects)
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "RoleBinding",
        "metadata": {"name": name, "namespace": namespace,
                     "labels": {RUN_LABEL: run_id}},
        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role",
                    "name": name},
        "subjects": subjects,
    }


def _cidr_rule(cidr: str, port: int = 443) -> dict[str, Any]:
    return {
        "to": [{"ipBlock": {"cidr": cidr}}],
        "ports": [{"protocol": "TCP", "port": port}],
    }


def dns_egress_rule() -> dict[str, Any]:
    """DNS to kube-dns needs BOTH UDP and TCP 53 (probe V3)."""
    return {
        "to": [{
            "namespaceSelector": {
                "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
            },
            "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
        }],
        "ports": [
            {"protocol": "UDP", "port": 53},
            {"protocol": "TCP", "port": 53},
        ],
    }


def pod_selector_rule(*, run_id: str, port: int | None = None
                      ) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "to": [{"podSelector": {"matchLabels": {RUN_LABEL: run_id}}}]
    }
    if port is not None:
        rule["ports"] = [{"protocol": "TCP", "port": port}]
    return rule


def build_network_policy(*, name: str, namespace: str, run_id: str,
                         cidrs: Iterable[str] = (),
                         cidr_port: int = 443,
                         internal_ports: Iterable[int] = ()) -> dict[str, Any]:
    """Deny all, then allow DNS, internal pod traffic, and ipBlock CIDRs."""
    egress: list[dict[str, Any]] = [dns_egress_rule()]
    for port in internal_ports:
        egress.append(pod_selector_rule(run_id=run_id, port=port))
    for cidr in cidrs:
        if not is_cidr(cidr):
            raise ValueError(f"egress allowlist entry is not a CIDR: {cidr!r}")
        egress.append(_cidr_rule(cidr, cidr_port))
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": name, "namespace": namespace,
                     "labels": {RUN_LABEL: run_id}},
        "spec": {
            "podSelector": {"matchLabels": {RUN_LABEL: run_id}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [],
            "egress": egress,
        },
    }


def is_cidr(value: str) -> bool:
    if not _CIDR_RE.match(value):
        return False
    try:
        ipaddress.ip_network(value, strict=False)
    except ValueError:
        return False
    return True


def build_provision_pod(*, run_id: str, tenant_id: str, owner_id: str,
                        image: str, setup_cmd: str, workspace_pvc: str,
                        service_account: str = WORKER_SA,
                        memory: str | None = None,
                        cpus: float | str | None = None) -> dict[str, Any]:
    """Init-style setup pod: the provisioned environment lands on the PVC."""
    return build_pod_manifest(
        run_id=run_id, step_name="provision", tenant_id=tenant_id,
        owner_id=owner_id, image=image,
        command=["/bin/sh", "-c", setup_cmd],
        workspace_pvc=workspace_pvc, service_account=service_account,
        memory=memory, cpus=cpus)


def build_transfer_pod(*, run_id: str, tenant_id: str, owner_id: str,
                       image: str, workspace_pvc: str,
                       service_account: str = WORKER_SA
                       ) -> dict[str, Any]:
    """A long-lived pod used to stream the workspace in and out of the PVC.

    The worker cannot mount the run PVC (it lives in the sandbox namespace),
    so it execs ``tar`` inside a pod that can. The pod is deleted after the
    transfer.
    """
    return build_pod_manifest(
        run_id=run_id, step_name="sync", tenant_id=tenant_id,
        owner_id=owner_id, image=image,
        command=["/bin/sh", "-c", "sleep 3600"],
        workspace_pvc=workspace_pvc, service_account=service_account)


def workspace_archive(root: str | Path) -> bytes:
    """Tar the working tree, never the engine-owned ``.git`` directory."""
    root = Path(root)
    if not root.is_dir():
        raise SandboxError(f"workspace export source is not a directory: {root}")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path in sorted(root.rglob("*")):
            if ".git" in path.relative_to(root).parts:
                continue
            arcname = path.relative_to(root).as_posix()
            if path.is_dir():
                info = archive.gettarinfo(str(path), arcname=arcname)
                archive.addfile(info)
            elif path.is_file():
                archive.add(str(path), arcname=arcname, recursive=False)
    return buffer.getvalue()


def extract_workspace_archive(data: bytes, root: str | Path) -> list[str]:
    """Overlay a tar archive onto ``root``; refuse path traversal."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r") as archive:
        for member in archive.getmembers():
            target = (root / member.name).resolve()
            if target != root and root not in target.parents:
                raise SandboxError(
                    f"workspace archive entry escapes the root: {member.name}")
            archive.extract(member, path=root, filter="data")
            written.append(member.name)
    return written


def extract_workspace_mirror(data: bytes, root: str | Path) -> list[str]:
    """Extract an archive onto ``root`` and remove paths the pod deleted.

    The archive is the pod's whole workspace (minus ``.git``), so a path that
    exists in ``root`` but not in the archive was deleted inside the sandbox;
    the clone must drop it too or the deletion never reaches the branch. The
    engine-owned ``.git`` directory is preserved untouched.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    staging = root.parent / f".{root.name}.incoming"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        written = extract_workspace_archive(data, staging)
        for child in list(root.iterdir()):
            if child.name == ".git":
                continue
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
        for child in list(staging.iterdir()):
            shutil.move(str(child), str(root / child.name))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return written


def pod_audit_event(*, run_id: str, step_name: str, namespace: str,
                    pod_name: str, state: str,
                    timestamp: str | None = None) -> dict[str, Any]:
    """One audit JSONL event tagged with pod identity (FR-6.4)."""
    return {
        "ts": timestamp or datetime.now(timezone.utc).isoformat(),
        "event": "step_pod",
        "run_id": run_id,
        "step": step_name,
        "namespace": namespace,
        "pod": pod_name,
        "state": state,
    }


def decode_pod_log(payload: Any) -> str:
    """Return raw pod log text.

    The pinned client's ``read_namespaced_pod_log`` with ``_preload_content``
    left on returns ``str(bytes)``: an escaped bytes literal that corrupts the
    log pane and defeats command-step verdict parsing. Callers read with
    ``_preload_content=False`` and hand the raw body here; the bytes-repr
    branch keeps such a wrapper from ever leaking through.
    """
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload).decode("utf-8", errors="replace")
    if isinstance(payload, str):
        return _unwrap_bytes_repr(payload)
    data = getattr(payload, "data", None)
    if isinstance(data, (bytes, bytearray)):
        return bytes(data).decode("utf-8", errors="replace")
    return "" if payload is None else str(payload)


def _unwrap_bytes_repr(text: str) -> str:
    stripped = text.strip()
    if len(stripped) >= 2 and stripped[0] == "b" and stripped[1] in "'\"":
        try:
            literal = ast.literal_eval(stripped)
        except (ValueError, SyntaxError):
            return text
        if isinstance(literal, bytes):
            return literal.decode("utf-8", errors="replace")
    return text


@dataclass
class K8sBackendConfig:
    """Everything the backend needs that is resolved before a run starts."""

    namespace: str
    image: str
    workspace_pvc: str
    run_id: str
    tenant_id: str
    owner_id: str
    service_account: str = WORKER_SA
    control_plane_service_account: str = CONTROL_PLANE_SA
    control_plane_namespace: str = "fabriek-system"
    memory: str | None = None
    cpus: float | str | None = None
    egress_cidrs: tuple[str, ...] = ()
    internal_ports: tuple[int, ...] = ()
    audit_path: Path | None = None
    kubeconfig: dict[str, Any] | None = None
    poll_interval: float = 2.0
    timeout: float = 3600.0
    # When false the namespace is operator-owned: a namespaced identity cannot
    # read or create the cluster-scoped Namespace, and retention must not
    # delete a shared namespace.
    manage_namespace: bool = True


def worker_role_binding_manifest(config: K8sBackendConfig) -> dict[str, Any]:
    """Bind only the sandbox ServiceAccount into the per-run Role.

    The worker identity (``fabriek-worker`` in ``fabriek-system``) provisions
    the namespace through its ClusterRole, so it needs no per-run binding; the
    API identity must never gain pods/exec or pod access here.
    """
    return build_worker_role_binding(
        name="fabriek-worker", namespace=config.namespace,
        run_id=config.run_id, service_account=config.service_account,
        service_account_namespace=config.namespace)


class K8sBackend(Sandbox):
    """Run engine steps as pods in a prepared sandbox namespace.

    ``client`` is injectable only so the pure-spec tests stay offline; the
    production path loads the kubeconfig and the official client lazily.
    """

    def __init__(self, config: K8sBackendConfig, *, client: Any | None = None):
        self._config = config
        require_digest(config.image)
        self._client = client
        self._pods: Any | None = None
        self._networking: Any | None = None
        self._rbac: Any | None = None
        self._closed = False
        self._pod_names: list[str] = []
        self._logs: dict[str, str] = {}
        self._step_pods: dict[str, str] = {}
        self._step_log_refs: dict[str, str] = {}
        self._running_steps: set[str] = set()

    @property
    def config(self) -> K8sBackendConfig:
        return self._config

    def _load(self) -> tuple[Any, Any]:
        if self._client is not None:
            return self._client, self._client
        if self._pods is not None:
            return self._pods, self._networking
        try:
            from kubernetes import client as k8s_client
        except ImportError as exc:
            raise ClusterConfigError(
                "the kubernetes client is not installed - install fabriek "
                "with the [cloud] extra") from exc
        load_k8s_config(self._config.kubeconfig)
        self._pods = k8s_client.CoreV1Api()
        self._networking = k8s_client.NetworkingV1Api()
        self._rbac = k8s_client.RbacAuthorizationV1Api()
        return self._pods, self._networking

    def _rbac_api(self) -> Any:
        self._load()
        if self._client is not None:
            return self._client
        return self._rbac

    def ensure_namespace(self) -> dict[str, Any]:
        """Create the run namespace with PSA restricted if it is absent.

        Provisioning the namespace also writes the sandbox ServiceAccount and
        the namespaced Role/RoleBinding that let the control-plane worker run
        step pods here (infra design ID-3, probe V8).
        """
        pods, _ = self._load()
        manifest = build_namespace_manifest(
            namespace=self._config.namespace, run_id=self._config.run_id,
            tenant_id=self._config.tenant_id, owner_id=self._config.owner_id)
        if not self._config.manage_namespace:
            # A namespaced Role cannot read or create the cluster-scoped
            # Namespace. The operator owns it; the first namespaced RBAC write
            # below fails loudly if it is absent.
            self.ensure_rbac()
            return manifest
        try:
            pods.read_namespace(self._config.namespace)
        except Exception:  # noqa: BLE001 - 404 class from the client
            pods.create_namespace(manifest)
        self.ensure_rbac()
        return manifest

    def ensure_rbac(self) -> dict[str, Any]:
        """Write the sandbox ServiceAccount, Role, and RoleBinding."""
        pods, _ = self._load()
        rbac = self._rbac_api()
        account = build_service_account(
            name=self._config.service_account,
            namespace=self._config.namespace, run_id=self._config.run_id)
        try:
            pods.read_namespaced_service_account(
                self._config.service_account, self._config.namespace)
        except Exception:  # noqa: BLE001 - 404 class from the client
            pods.create_namespaced_service_account(
                self._config.namespace, account)
        role = build_worker_role(
            name="fabriek-worker", namespace=self._config.namespace,
            run_id=self._config.run_id)
        # Replace unconditionally: a re-adopted namespace may still carry the
        # old Role with the Secrets grant, and `create` alone never removes it.
        try:
            rbac.replace_namespaced_role("fabriek-worker",
                                         self._config.namespace, role)
        except Exception:  # noqa: BLE001 - absent role cannot be replaced
            try:
                rbac.create_namespaced_role(self._config.namespace, role)
            except Exception:  # noqa: BLE001 - concurrent create is fine
                pass
        binding = worker_role_binding_manifest(self._config)
        try:
            rbac.read_namespaced_role_binding(
                "fabriek-worker", self._config.namespace)
        except Exception:  # noqa: BLE001 - 404 class from the client
            rbac.create_namespaced_role_binding(
                self._config.namespace, binding)
        return {"service_account": account, "role": role,
                "role_binding": binding}

    def ensure_workspace_pvc(self, size: str = "50Gi") -> dict[str, Any]:
        """Create the run workspace PVC; its size is the workspace cap."""
        pods, _ = self._load()
        manifest = build_workspace_pvc(
            name=self._config.workspace_pvc,
            namespace=self._config.namespace, run_id=self._config.run_id,
            size=size)
        try:
            pods.read_namespaced_persistent_volume_claim(
                self._config.workspace_pvc, self._config.namespace)
        except Exception:  # noqa: BLE001 - 404 class from the client
            pods.create_namespaced_persistent_volume_claim(
                self._config.namespace, manifest)
        return manifest

    def ensure_network_policy(self) -> dict[str, Any]:
        pods, networking = self._load()
        manifest = build_network_policy(
            name=f"fabriek-{self._config.run_id}",
            namespace=self._config.namespace, run_id=self._config.run_id,
            cidrs=self._config.egress_cidrs,
            internal_ports=self._config.internal_ports)
        try:
            networking.replace_namespaced_network_policy(
                manifest["metadata"]["name"], self._config.namespace, manifest)
        except Exception:  # noqa: BLE001 - absent policy cannot be replaced
            try:
                networking.create_namespaced_network_policy(
                    self._config.namespace, manifest)
            except Exception:  # noqa: BLE001 - concurrent create is fine
                pass
        return manifest

    def _create_pod(self, manifest: dict[str, Any]) -> str:
        pods, _ = self._load()
        created = pods.create_namespaced_pod(self._config.namespace, manifest)
        name = created.metadata.name
        self._pod_names.append(name)
        self._audit(step_name=manifest["metadata"]["labels"].get(STEP_LABEL,
                                                                 "step"),
                    pod_name=name, state="created")
        return name

    def _wait(self, name: str) -> str:
        deadline = time.monotonic() + self._config.timeout
        pods, _ = self._load()
        while time.monotonic() < deadline:
            pod = pods.read_namespaced_pod(name, self._config.namespace)
            phase = pod.status.phase
            if phase in ("Succeeded", "Failed"):
                return phase
            time.sleep(self._config.poll_interval)
        raise SandboxError(
            f"step pod {name} did not finish within {self._config.timeout}s")

    def _pod_logs(self, name: str) -> str:
        pods, _ = self._load()
        try:
            response = pods.read_namespaced_pod_log(
                name, self._config.namespace, _preload_content=False)
        except Exception as exc:  # noqa: BLE001 - logs are best effort
            return f"[fabriek] pod log read failed: {exc}"
        return decode_pod_log(response)

    def _exit_code(self, name: str) -> int:
        pods, _ = self._load()
        pod = pods.read_namespaced_pod(name, self._config.namespace)
        for status in pod.status.container_statuses or ():
            term = getattr(status.state, "terminated", None)
            if term is not None:
                return int(term.exit_code)
        return 1 if pod.status.phase == "Failed" else 0

    def _delete_pod(self, name: str) -> None:
        pods, _ = self._load()
        try:
            pods.delete_namespaced_pod(name, self._config.namespace)
        except Exception:  # noqa: BLE001 - already gone is fine
            return None

    def _audit(self, *, step_name: str, pod_name: str, state: str) -> None:
        path = self._config.audit_path
        if path is None:
            return
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        event = pod_audit_event(
            run_id=self._config.run_id, step_name=step_name,
            namespace=self._config.namespace, pod_name=pod_name, state=state)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")

    def provision(self, setup_cmd: str, *,
                  env: dict[str, str] | None = None) -> None:
        manifest = build_provision_pod(
            run_id=self._config.run_id, tenant_id=self._config.tenant_id,
            owner_id=self._config.owner_id, image=self._config.image,
            setup_cmd=setup_cmd, workspace_pvc=self._config.workspace_pvc,
            service_account=self._config.service_account,
            memory=self._config.memory, cpus=self._config.cpus)
        name = self._create_pod(manifest)
        phase = self._wait(name)
        logs = self._pod_logs(name)
        self._audit(step_name="provision", pod_name=name,
                    state=f"finished:{phase}")
        self._delete_pod(name)
        if phase != "Succeeded":
            raise SandboxError(
                f"provision pod {name} ended {phase}: {logs[-2000:]}")

    def _apply_step_egress(self, policy: EgressPolicy | None) -> None:
        """Fold a step's egress policy into the run NetworkPolicy before the
        pod is created, so a step that declares targets can reach them."""
        if policy is None:
            return
        cidrs, ports = egress_allowlist(policy)
        merged_cidrs = tuple(sorted(set(self._config.egress_cidrs) | set(cidrs)))
        merged_ports = tuple(
            sorted(set(self._config.internal_ports) | set(ports)))
        manifest = build_network_policy(
            name=f"fabriek-{self._config.run_id}",
            namespace=self._config.namespace, run_id=self._config.run_id,
            cidrs=merged_cidrs, internal_ports=merged_ports)
        _, networking = self._load()
        try:
            networking.replace_namespaced_network_policy(
                manifest["metadata"]["name"], self._config.namespace, manifest)
        except Exception:  # noqa: BLE001 - absent policy cannot be replaced
            try:
                networking.create_namespaced_network_policy(
                    self._config.namespace, manifest)
            except Exception:  # noqa: BLE001 - already exists is fine
                pass

    def _wait_running(self, name: str) -> None:
        deadline = time.monotonic() + self._config.timeout
        pods, _ = self._load()
        while time.monotonic() < deadline:
            pod = pods.read_namespaced_pod(name, self._config.namespace)
            if pod.status.phase == "Running":
                return
            if pod.status.phase in ("Succeeded", "Failed"):
                raise SandboxError(
                    f"transfer pod {name} ended {pod.status.phase} before "
                    "the workspace transfer")
            time.sleep(self._config.poll_interval)
        raise SandboxError(
            f"transfer pod {name} did not start within "
            f"{self._config.timeout}s")

    def _exec(self, name: str, command: list[str], *,
              stdin: bytes | None = None,
              sentinel: str | None = None) -> bytes:
        from kubernetes.stream import stream

        self._load()
        response = stream(
            self._pods.connect_get_namespaced_pod_exec,
            name, self._config.namespace, command=command,
            stdin=stdin is not None, stdout=True, stderr=True, tty=False,
            _preload_content=False)
        stdout = bytearray()
        deadline = time.monotonic() + self._config.timeout
        try:
            if stdin is not None:
                for start in range(0, len(stdin), 65536):
                    response.write_stdin(stdin[start:start + 65536])
                if sentinel is not None:
                    response.write_stdin(b"\n" + sentinel.encode() + b"\n")
                    while time.monotonic() < deadline:
                        response.update(timeout=self._config.poll_interval)
                        if response.peek_stdout():
                            stdout.extend(
                                response.read_stdout().encode("utf-8"))
                        if response.peek_stderr():
                            response.read_stderr()
                        if sentinel.encode() in stdout:
                            break
                else:
                    response.close()
            else:
                while response.is_open() and time.monotonic() < deadline:
                    response.update(timeout=self._config.poll_interval)
                    if response.peek_stdout():
                        stdout.extend(response.read_stdout().encode("utf-8"))
                    if response.peek_stderr():
                        response.read_stderr()
        finally:
            try:
                response.close()
            except Exception:  # noqa: BLE001 - already closed is fine
                pass
        if sentinel is not None and sentinel.encode() not in stdout:
            raise SandboxError(
                f"workspace transfer in pod {name} did not complete: "
                f"{bytes(stdout)[-500:]!r}")
        return bytes(stdout)

    def _transfer_pod(self) -> str:
        name = self._create_pod(build_transfer_pod(
            run_id=self._config.run_id, tenant_id=self._config.tenant_id,
            owner_id=self._config.owner_id, image=self._config.image,
            workspace_pvc=self._config.workspace_pvc,
            service_account=self._config.service_account))
        self._wait_running(name)
        return name

    _SYNC_SENTINEL = "__FABRIEK_SYNC_DONE__"

    def export_workspace(self, root: str | Path) -> int:
        """Copy the control-plane working tree into the run workspace PVC."""
        archive = base64.b64encode(workspace_archive(root))
        name = self._transfer_pod()
        try:
            self._exec(
                name, ["/bin/sh", "-c",
                       "sed '/^__FABRIEK_SYNC_DONE__$/q' | base64 -d | "
                       "tar -x -C /workspace && echo "
                       + self._SYNC_SENTINEL],
                stdin=archive, sentinel=self._SYNC_SENTINEL)
        finally:
            self._delete_pod(name)
        self._audit(step_name="sync", pod_name=name, state="exported")
        return len(archive)

    def import_workspace(self, root: str | Path) -> int:
        """Copy step results from the run workspace PVC back to the worker."""
        name = self._transfer_pod()
        try:
            payload = self._exec(
                name, ["/bin/sh", "-c", "tar -c -C /workspace . | base64"])
        finally:
            self._delete_pod(name)
        data = base64.b64decode(b"".join(payload.split()))
        extract_workspace_mirror(data, root)
        self._audit(step_name="sync", pod_name=name, state="imported")
        return len(data)

    def run_step(self,
                 request: SandboxExecutionRequest) -> SandboxExecutionResult:
        step_name = request.step or "step"
        self._apply_step_egress(request.egress_policy)
        manifest = build_pod_manifest(
            run_id=self._config.run_id, step_name=step_name,
            tenant_id=self._config.tenant_id, owner_id=self._config.owner_id,
            image=self._config.image, command=request.argv,
            workspace_pvc=self._config.workspace_pvc,
            service_account=self._config.service_account,
            memory=self._config.memory, cpus=self._config.cpus,
            env=request.env, mount_set=request.mount_set,
            mount_path=str(request.cwd),
            active_deadline_seconds=(int(request.timeout)
                                     if request.timeout else None))
        started = time.monotonic()
        # Drop a previous attempt's cached result for a retried step so a log
        # pump cannot emit stale content before this pod starts.
        self._step_pods.pop(step_name, None)
        self._logs.pop(step_name, None)
        self._step_log_refs.pop(step_name, None)
        # Mark the step running before pod creation so a log pump that starts
        # first cannot observe an empty set and exit before the pod exists.
        self._running_steps.add(step_name)
        try:
            name = self._create_pod(manifest)
            self._step_pods[step_name] = name
            phase = self._wait(name)
        finally:
            self._running_steps.discard(step_name)
        logs = self._pod_logs(name)
        self._logs[step_name] = logs
        log_ref = self._write_step_log(step_name, logs)
        if log_ref is not None:
            self._step_log_refs[step_name] = str(log_ref)
        exit_code = self._exit_code(name)
        self._audit(step_name=step_name, pod_name=name,
                    state=f"finished:{phase}")
        self._delete_pod(name)
        return SandboxExecutionResult(
            exit_code=exit_code, stdout=logs, stderr="",
            duration_seconds=time.monotonic() - started, backend="k8s")

    def run(self, request: SandboxExecutionRequest) -> SandboxExecutionResult:
        return self.run_step(request)

    def stream_logs(self, step_name: str, *,
                    wait_timeout: float = 5.0) -> Iterable[str]:
        """Yield the step pod's log chunks while it runs, then the final log.

        A tester/fake may return the already-collected log; the cluster path
        tails ``read_namespaced_pod_log`` until the pod leaves the running set.
        The pump starts before ``run_step`` in the worker, so wait (bounded)
        for the step to appear rather than exiting on the first empty check.
        """
        seen = 0
        emitted = False
        deadline = time.monotonic() + max(0.0, wait_timeout)
        while (step_name not in self._running_steps
               and step_name not in self._step_pods):
            if time.monotonic() >= deadline:
                break
            time.sleep(min(self._config.poll_interval, 0.1))
        while step_name in self._running_steps:
            name = self._step_pods.get(step_name)
            if name:
                try:
                    text = self._pod_logs(name)
                except Exception:  # noqa: BLE001 - pod may not exist yet
                    text = ""
                if len(text) > seen:
                    emitted = True
                    yield text[seen:]
                    seen = len(text)
            time.sleep(min(self._config.poll_interval, 0.5))
        text = self._logs.get(step_name, "")
        if text and len(text) > seen and not emitted:
            yield text[seen:]

    def pod_name_for(self, step_name: str) -> str | None:
        """The pod that ran ``step_name`` (None for non-pod steps)."""
        return self._step_pods.get(step_name)

    def log_ref_for(self, step_name: str) -> str | None:
        """The persisted log file for ``step_name`` (None without an audit dir)."""
        return self._step_log_refs.get(step_name)

    def _write_step_log(self, step_name: str, logs: str) -> Path | None:
        if self._config.audit_path is None:
            return None
        log_dir = Path(self._config.audit_path).parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / f"{step_name}.log"
        path.write_text(logs, encoding="utf-8")
        return path

    def delete_namespace(self) -> None:
        """Retention hook: remove the run's sandbox namespace.

        A shared (operator-owned) namespace is never deleted by retention.
        """
        if not self._config.manage_namespace:
            return None
        pods, _ = self._load()
        try:
            pods.delete_namespace(self._config.namespace)
        except Exception:  # noqa: BLE001 - already gone is fine
            return None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for name in list(self._pod_names):
            self._delete_pod(name)

    def destroy(self) -> None:
        self.close()
