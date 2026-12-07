"""The plugin's single Kubernetes client boundary.

No other module imports ``kubernetes``. The gateway exposes narrow typed
operations and translates client exceptions into the public error taxonomy at
this boundary, so callers never receive a raw client object.
"""

from __future__ import annotations

import io
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import BinaryIO, Protocol

from fabriek.plugin import (
    BackendAuthenticationError,
    BackendCleanupError,
    BackendConfigurationError,
    BackendExecutionError,
    BackendTimeoutError,
)

from ..credentials import ClusterCredentials


@dataclass(frozen=True)
class NamespaceFacts:
    name: str
    labels: Mapping[str, str] = field(default_factory=dict)
    psa_enforced: str | None = None


@dataclass(frozen=True)
class PvcState:
    name: str
    namespace: str
    requested_size: str
    bound_size: str | None
    phase: str
    storage_class: str


@dataclass(frozen=True)
class ContainerStatus:
    name: str
    exit_code: int | None = None
    reason: str | None = None
    message: str | None = None


@dataclass(frozen=True)
class JobState:
    name: str
    namespace: str
    active: bool = False
    succeeded: int = 0
    failed: int = 0
    start_time: str | None = None
    completion_time: str | None = None
    pod_name: str | None = None
    conditions: tuple[tuple[str, str], ...] = ()

    @property
    def terminal(self) -> bool:
        if self.succeeded or self.failed:
            return True
        return any(kind in ("Complete", "Failed")
                   for kind, _reason in self.conditions)


@dataclass(frozen=True)
class PodState:
    name: str
    namespace: str
    phase: str
    container_statuses: tuple[ContainerStatus, ...] = ()

    @property
    def running(self) -> bool:
        return self.phase in ("Running", "Succeeded", "Failed")


@dataclass(frozen=True)
class ResourceState:
    kind: str
    name: str
    labels: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PermissionCheck:
    verb: str
    group: str
    resource: str
    name: str | None = None


@dataclass(frozen=True)
class PermissionResult:
    check: PermissionCheck
    allowed: bool
    reason: str = ""


class ClusterGateway(Protocol):
    """Typed operations the plugin needs; callers never see a raw client."""

    def server_version(self) -> str: ...
    def namespace_facts(self, namespace: str) -> NamespaceFacts: ...
    def check_permissions(
        self, checks: Sequence[PermissionCheck]) -> tuple[PermissionResult, ...]: ...
    def create_pvc(self, manifest: Mapping[str, object]) -> PvcState: ...
    def get_pvc(self, name: str, namespace: str) -> PvcState | None: ...
    def delete_pvc(self, name: str, namespace: str) -> None: ...
    def patch_pvc_size(self, name: str, namespace: str, size: str) -> PvcState: ...
    def create_job(self, manifest: Mapping[str, object]) -> None: ...
    def get_job(self, name: str, namespace: str) -> JobState | None: ...
    def list_jobs(self, namespace: str, selector: str) -> tuple[JobState, ...]: ...
    def delete_job(self, name: str, namespace: str, *,
                   propagation: str = "Foreground") -> None: ...
    def create_pod(self, manifest: Mapping[str, object]) -> None: ...
    def get_pod(self, name: str, namespace: str) -> PodState | None: ...
    def list_pods(self, namespace: str, selector: str) -> tuple[PodState, ...]: ...
    def delete_pod(self, name: str, namespace: str) -> None: ...
    def read_pod_log(self, name: str, namespace: str, *,
                     container: str | None = None, follow: bool = True,
                     tail_lines: int | None = None) -> Iterator[str]: ...
    def exec_stream(self, pod: str, namespace: str, *,
                    container: str, command: Sequence[str],
                    stdin: BinaryIO | None = None,
                    stdout: BinaryIO | None = None,
                    timeout: float) -> int: ...
    def apply_network_policy(self, manifest: Mapping[str, object]) -> None: ...
    def delete_network_policy(self, name: str, namespace: str) -> None: ...
    def apply_config_map(self, manifest: Mapping[str, object]) -> None: ...
    def delete_config_map(self, name: str, namespace: str) -> None: ...
    def apply_service(self, manifest: Mapping[str, object]) -> None: ...
    def delete_service(self, name: str, namespace: str) -> None: ...
    def apply_deployment(self, manifest: Mapping[str, object]) -> None: ...
    def delete_deployment(self, name: str, namespace: str) -> None: ...
    def create_secret(self, manifest: Mapping[str, object]) -> None: ...
    def delete_secret(self, name: str, namespace: str) -> None: ...
    def list_by_role(self, namespace: str, selector: str,
                     role: str) -> tuple[ResourceState, ...]: ...


def _meta(manifest: Mapping[str, object]) -> Mapping[str, object]:
    return manifest.get("metadata", {})  # type: ignore[return-value]


class KubernetesClientFactory:
    """Build the real gateway. Importing this module alone needs no client."""

    def create(self, credentials: ClusterCredentials) -> "KubernetesClusterGateway":
        try:
            from kubernetes import client, config
        except ImportError as exc:  # pragma: no cover - exercised only offline
            raise BackendAuthenticationError(
                "the pinned 'kubernetes' client is not installed") from exc
        temp_path: str | None = None
        try:
            if credentials.kubeconfig_content:
                import os
                import tempfile
                with tempfile.NamedTemporaryFile(
                        "w", suffix=".kubeconfig", delete=False) as handle:
                    handle.write(credentials.kubeconfig_content)
                    temp_path = handle.name
                config.load_kube_config(config_file=temp_path,
                                        context=credentials.context)
            else:
                config.load_kube_config(config_file=credentials.kubeconfig_path,
                                        context=credentials.context)
        except Exception as exc:  # pragma: no cover - needs a real cluster
            raise BackendAuthenticationError(
                "could not load the kubeconfig: "
                f"{type(exc).__name__}") from exc
        finally:
            if temp_path is not None:  # pragma: no cover - needs a real cluster
                import os
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
        return KubernetesClusterGateway(client)


class KubernetesClusterGateway:
    """Real gateway over the pinned Kubernetes client."""

    def __init__(self, client_module) -> None:  # pragma: no cover - live only
        self._client = client_module
        self._core = client_module.CoreV1Api()
        self._batch = client_module.BatchV1Api()
        self._networking = client_module.NetworkingV1Api()
        self._apps = client_module.AppsV1Api()
        self._auth = client_module.AuthorizationV1Api()

    def server_version(self) -> str:  # pragma: no cover - live only
        return self._client.VersionApi().get_code().git_version

    def namespace_facts(self, namespace: str) -> NamespaceFacts:  # pragma: no cover
        try:
            ns = self._core.read_namespace(namespace)
        except Exception as exc:
            raise BackendConfigurationError(
                f"namespace {namespace!r} is not readable") from exc
        labels = dict(ns.metadata.labels or {})
        return NamespaceFacts(name=namespace, labels=labels,
                              psa_enforced=labels.get(
                                  "pod-security.kubernetes.io/enforce"))

    def check_permissions(self, checks):  # pragma: no cover - live only
        results = []
        for check in checks:
            body = self._client.V1SelfSubjectAccessReview(
                spec=self._client.V1SelfSubjectAccessReviewSpec(
                    resource_attributes=self._client.V1ResourceAttributes(
                        verb=check.verb, group=check.group,
                        resource=check.resource, name=check.name)))
            review = self._auth.create_self_subject_access_review(body)
            results.append(PermissionResult(
                check=check, allowed=bool(review.status.allowed),
                reason=review.status.reason or ""))
        return tuple(results)

    def _pvc_state(self, pvc) -> PvcState:  # pragma: no cover - live only
        request = pvc.spec.resources.requests.get("storage", "")
        bound = (pvc.status.capacity or {}).get("storage") if pvc.status else None
        return PvcState(
            name=pvc.metadata.name, namespace=pvc.metadata.namespace,
            requested_size=request, bound_size=bound,
            phase=(pvc.status.phase if pvc.status else "Pending"),
            storage_class=pvc.spec.storage_class_name or "")

    def create_pvc(self, manifest):  # pragma: no cover - live only
        try:
            pvc = self._core.create_namespaced_persistent_volume_claim(
                _meta(manifest)["namespace"], manifest)
        except Exception as exc:
            raise BackendConfigurationError(
                "the PersistentVolumeClaim was rejected") from exc
        return self._pvc_state(pvc)

    def get_pvc(self, name, namespace):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            return self._pvc_state(
                self._core.read_namespaced_persistent_volume_claim(name, namespace))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError("could not read the claim") from exc

    def delete_pvc(self, name, namespace):  # pragma: no cover - live only
        try:
            self._core.delete_namespaced_persistent_volume_claim(name, namespace)
        except Exception as exc:
            raise BackendCleanupError(
                f"could not delete claim {name!r}") from exc

    def patch_pvc_size(self, name, namespace, size):  # pragma: no cover
        body = {"spec": {"resources": {"requests": {"storage": size}}}}
        try:
            pvc = self._core.patch_namespaced_persistent_volume_claim(
                name, namespace, body)
        except Exception as exc:
            raise BackendConfigurationError(
                f"the storage class does not support expanding claim "
                f"{name!r} to {size!r}") from exc
        return self._pvc_state(pvc)

    def create_job(self, manifest):  # pragma: no cover - live only
        try:
            self._batch.create_namespaced_job(
                _meta(manifest)["namespace"], manifest)
        except Exception as exc:
            raise BackendExecutionError("the Job was rejected") from exc

    def _job_state(self, job) -> JobState:  # pragma: no cover - live only
        status = job.status
        conditions = tuple(
            (condition.type, condition.reason or "")
            for condition in (status.conditions or [])) if status else ()
        return JobState(
            name=job.metadata.name, namespace=job.metadata.namespace,
            active=bool(status.active) if status else False,
            succeeded=(status.succeeded or 0) if status else 0,
            failed=(status.failed or 0) if status else 0,
            start_time=str(status.start_time) if status and status.start_time else None,
            completion_time=(str(status.completion_time)
                             if status and status.completion_time else None),
            conditions=conditions)

    def get_job(self, name, namespace):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            return self._job_state(self._batch.read_namespaced_job(name, namespace))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError("could not read the Job") from exc

    def list_jobs(self, namespace, selector):  # pragma: no cover - live only
        jobs = self._batch.list_namespaced_job(
            namespace, label_selector=selector)
        return tuple(self._job_state(job) for job in jobs.items)

    def delete_job(self, name, namespace, *, propagation="Foreground"):
        try:  # pragma: no cover - live only
            self._batch.delete_namespaced_job(
                name, namespace, propagation_policy=propagation)
        except Exception as exc:
            raise BackendCleanupError(
                f"could not delete Job {name!r}") from exc

    def create_pod(self, manifest):  # pragma: no cover - live only
        try:
            self._core.create_namespaced_pod(_meta(manifest)["namespace"], manifest)
        except Exception as exc:
            raise BackendExecutionError("the pod was rejected") from exc

    def _pod_state(self, pod) -> PodState:  # pragma: no cover - live only
        statuses = tuple(ContainerStatus(
            name=status.name,
            exit_code=(status.state.terminated.exit_code
                       if status.state and status.state.terminated else None),
            reason=(status.state.terminated.reason
                    if status.state and status.state.terminated else None),
            message=(status.state.terminated.message
                     if status.state and status.state.terminated else None),
        ) for status in (pod.status.container_statuses or [])) if pod.status else ()
        return PodState(name=pod.metadata.name, namespace=pod.metadata.namespace,
                        phase=(pod.status.phase if pod.status else "Pending"),
                        container_statuses=statuses)

    def get_pod(self, name, namespace):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            return self._pod_state(self._core.read_namespaced_pod(name, namespace))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError("could not read the pod") from exc

    def list_pods(self, namespace, selector):  # pragma: no cover - live only
        pods = self._core.list_namespaced_pod(namespace, label_selector=selector)
        return tuple(self._pod_state(pod) for pod in pods.items)

    def delete_pod(self, name, namespace):  # pragma: no cover - live only
        try:
            self._core.delete_namespaced_pod(name, namespace)
        except Exception as exc:
            raise BackendCleanupError(f"could not delete pod {name!r}") from exc

    def read_pod_log(self, name, namespace, *, container=None, follow=True,
                     tail_lines=None):  # pragma: no cover - live only
        try:
            response = self._core.read_namespaced_pod_log(
                name, namespace, container=container, follow=follow,
                tail_lines=tail_lines, _preload_content=False)
        except Exception as exc:
            raise BackendExecutionError("could not read the pod log") from exc
        for raw in response.stream():
            yield raw.decode("utf-8", "replace").rstrip("\n")

    def exec_stream(self, pod, namespace, *, container, command,
                    stdin=None, stdout=None, timeout):  # pragma: no cover
        from kubernetes.stream import stream
        client = stream(
            self._core.connect_get_namespaced_pod_exec, pod, namespace,
            container=container, command=list(command), stderr=True,
            stdin=stdin is not None, stdout=True, tty=False)
        try:
            if stdin is not None:
                data = stdin.read()
                client.write_stdin(data.decode("utf-8", "replace"))
                client.write_stdin("\x04")
            while client.is_open():
                client.update(timeout=1)
                if stdout is not None:
                    text = client.read_stdout(timeout=1)
                    if text:
                        stdout.write(text.encode("utf-8"))
            return client.returncode or 0
        finally:
            client.close()

    def apply_network_policy(self, manifest):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        namespace = _meta(manifest)["namespace"]
        try:
            self._networking.create_namespaced_network_policy(namespace, manifest)
        except ApiException as exc:
            if exc.status == 409:
                return
            raise BackendExecutionError("the NetworkPolicy was rejected") from exc

    def delete_network_policy(self, name, namespace):  # pragma: no cover
        try:
            self._networking.delete_namespaced_network_policy(name, namespace)
        except Exception as exc:
            raise BackendCleanupError(
                f"could not delete NetworkPolicy {name!r}") from exc

    def apply_config_map(self, manifest):  # pragma: no cover - live only
        self._apply(self._core.create_namespaced_config_map, manifest)

    def delete_config_map(self, name, namespace):  # pragma: no cover - live only
        self._delete(self._core.delete_namespaced_config_map, name, namespace)

    def apply_service(self, manifest):  # pragma: no cover - live only
        self._apply(self._core.create_namespaced_service, manifest)

    def delete_service(self, name, namespace):  # pragma: no cover - live only
        self._delete(self._core.delete_namespaced_service, name, namespace)

    def apply_deployment(self, manifest):  # pragma: no cover - live only
        self._apply(self._apps.create_namespaced_deployment, manifest)

    def delete_deployment(self, name, namespace):  # pragma: no cover - live only
        self._delete(self._apps.delete_namespaced_deployment, name, namespace)

    def create_secret(self, manifest):  # pragma: no cover - live only
        self._apply(self._core.create_namespaced_secret, manifest)

    def delete_secret(self, name, namespace):  # pragma: no cover - live only
        self._delete(self._core.delete_namespaced_secret, name, namespace)

    def _apply(self, create, manifest) -> None:  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            create(_meta(manifest)["namespace"], manifest)
        except ApiException as exc:
            if exc.status == 409:
                return
            raise BackendExecutionError(
                f"{manifest.get('kind')} was rejected") from exc

    def _delete(self, delete, name, namespace) -> None:  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            delete(name, namespace)
        except ApiException as exc:
            if exc.status == 404:
                return
            raise BackendCleanupError(f"could not delete {name!r}") from exc

    def list_by_role(self, namespace, selector, role):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        role_selector = f"fabriek.io/role={role}"
        full = f"{selector},{role_selector}" if selector else role_selector
        try:
            if role == "egress-proxy":
                items = self._apps.list_namespaced_deployment(
                    namespace, label_selector=full).items
                return tuple(ResourceState(
                    kind="Deployment", name=item.metadata.name,
                    labels=dict(item.metadata.labels or {})) for item in items)
            items = self._core.list_namespaced_secret(
                namespace, label_selector=full).items
        except ApiException as exc:
            raise BackendExecutionError(
                f"could not list {role!r} resources") from exc
        return tuple(ResourceState(
            kind="Secret", name=item.metadata.name,
            labels=dict(item.metadata.labels or {})) for item in items)
