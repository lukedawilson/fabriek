"""The plugin's single Kubernetes client boundary.

No other module imports ``kubernetes``. The gateway exposes narrow typed
operations and translates client exceptions into the public error taxonomy at
this boundary, so callers never receive a raw client object.
"""

from __future__ import annotations

import time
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
from ..errors import BackendStreamError

#: Binary stdin write size; large enough to be efficient, small enough to
#: interleave with stdout reads without buffering a whole archive.
STDIN_CHUNK_BYTES = 32 * 1024
_STDERR_SNIPPET_BYTES = 4096


def _stderr_detail(buffer: bytearray) -> str:
    if not buffer:
        return ""
    text = bytes(buffer).decode("utf-8", "replace").strip()
    return f"; stderr: {text}" if text else ""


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
    ready: bool = False

    @property
    def running(self) -> bool:
        return self.phase == "Running" and self.ready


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
    def delete_pvc(self, name: str, namespace: str, *,
                   timeout: float | None = None) -> None: ...
    def patch_pvc_size(self, name: str, namespace: str, size: str) -> PvcState: ...
    def create_job(self, manifest: Mapping[str, object]) -> None: ...
    def get_job(self, name: str, namespace: str) -> JobState | None: ...
    def list_jobs(self, namespace: str, selector: str) -> tuple[JobState, ...]: ...
    def delete_job(self, name: str, namespace: str, *,
                   propagation: str = "Foreground",
                   timeout: float | None = None) -> None: ...
    def create_pod(self, manifest: Mapping[str, object]) -> None: ...
    def get_pod(self, name: str, namespace: str) -> PodState | None: ...
    def list_pods(self, namespace: str, selector: str, *,
                  timeout: float | None = None) -> tuple[PodState, ...]: ...
    def delete_pod(self, name: str, namespace: str, *,
                   timeout: float | None = None) -> None: ...
    def read_pod_log(self, name: str, namespace: str, *,
                     container: str | None = None, follow: bool = True,
                     tail_lines: int | None = None) -> Iterator[str]: ...
    def exec_stream(self, pod: str, namespace: str, *,
                    container: str, command: Sequence[str],
                    stdin: BinaryIO | None = None,
                    stdout: BinaryIO | None = None,
                    stderr: BinaryIO | None = None,
                    timeout: float) -> int: ...
    def apply_network_policy(self, manifest: Mapping[str, object]) -> None: ...
    def replace_network_policy(self, manifest: Mapping[str, object]) -> None: ...
    def delete_network_policy(self, name: str, namespace: str, *,
                              timeout: float | None = None) -> None: ...
    def get_network_policy(self, name: str, namespace: str, *,
                           timeout: float | None = None) -> ResourceState | None: ...
    def apply_config_map(self, manifest: Mapping[str, object]) -> None: ...
    def replace_config_map(self, manifest: Mapping[str, object]) -> None: ...
    def delete_config_map(self, name: str, namespace: str, *,
                          timeout: float | None = None) -> None: ...
    def get_config_map(self, name: str, namespace: str, *,
                       timeout: float | None = None) -> ResourceState | None: ...
    def apply_service(self, manifest: Mapping[str, object]) -> None: ...
    def replace_service(self, manifest: Mapping[str, object]) -> None: ...
    def delete_service(self, name: str, namespace: str, *,
                       timeout: float | None = None) -> None: ...
    def get_service(self, name: str, namespace: str, *,
                    timeout: float | None = None) -> ResourceState | None: ...
    def apply_deployment(self, manifest: Mapping[str, object]) -> None: ...
    def replace_deployment(self, manifest: Mapping[str, object]) -> None: ...
    def delete_deployment(self, name: str, namespace: str, *,
                          timeout: float | None = None) -> None: ...
    def get_deployment(self, name: str, namespace: str, *,
                       timeout: float | None = None) -> ResourceState | None: ...
    def deployment_ready(self, name: str, namespace: str) -> bool: ...
    def create_secret(self, manifest: Mapping[str, object]) -> None: ...
    def get_secret(self, name: str, namespace: str) -> Mapping[str, str] | None: ...
    def delete_secret(self, name: str, namespace: str, *,
                      timeout: float | None = None) -> None: ...
    def wait_for_absent(self, kind: str, name: str, namespace: str,
                        timeout: float) -> bool: ...
    def list_by_role(self, namespace: str, selector: str,
                     role: str) -> tuple[ResourceState, ...]: ...
    def network_policy_profile_values(self, namespace: str) -> set[str]: ...


def _meta(manifest: Mapping[str, object]) -> Mapping[str, object]:
    return manifest.get("metadata", {})  # type: ignore[return-value]


class KubernetesClientFactory:
    """Build the real gateway. Importing this module alone needs no client."""

    def __init__(self, request_timeout: float = 30.0) -> None:
        self._request_timeout = request_timeout

    def create(self, credentials: ClusterCredentials, *,
               request_timeout: float | None = None) -> "KubernetesClusterGateway":
        timeout = (self._request_timeout if request_timeout is None
                   else request_timeout)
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
        return KubernetesClusterGateway(client, request_timeout=timeout)


class KubernetesClusterGateway:
    """Real gateway over the pinned Kubernetes client."""

    def __init__(self, client_module, *,
                 request_timeout: float = 30.0) -> None:  # pragma: no cover
        self._client = client_module
        self._request_timeout = request_timeout
        self._core = client_module.CoreV1Api()
        self._batch = client_module.BatchV1Api()
        self._networking = client_module.NetworkingV1Api()
        self._apps = client_module.AppsV1Api()
        self._auth = client_module.AuthorizationV1Api()

    def _bound(self, timeout: float | None) -> float:
        return self._request_timeout if timeout is None else timeout

    def server_version(self) -> str:  # pragma: no cover - live only
        return self._client.VersionApi().get_code().git_version

    def namespace_facts(self, namespace: str) -> NamespaceFacts:  # pragma: no cover
        try:
            ns = self._core.read_namespace(
                namespace, _request_timeout=self._request_timeout)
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
                _meta(manifest)["namespace"], manifest,
                _request_timeout=self._request_timeout)
        except Exception as exc:
            raise BackendConfigurationError(
                "the PersistentVolumeClaim was rejected") from exc
        return self._pvc_state(pvc)

    def get_pvc(self, name, namespace):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            return self._pvc_state(
                self._core.read_namespaced_persistent_volume_claim(
                    name, namespace, _request_timeout=self._request_timeout))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError("could not read the claim") from exc

    def delete_pvc(self, name, namespace, *, timeout=None):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            self._core.delete_namespaced_persistent_volume_claim(
                name, namespace, _request_timeout=self._bound(timeout))
        except ApiException as exc:
            if exc.status == 404:
                return
            raise BackendCleanupError(
                f"could not delete claim {name!r}") from exc

    def patch_pvc_size(self, name, namespace, size):  # pragma: no cover
        body = {"spec": {"resources": {"requests": {"storage": size}}}}
        try:
            pvc = self._core.patch_namespaced_persistent_volume_claim(
                name, namespace, body, _request_timeout=self._request_timeout)
        except Exception as exc:
            raise BackendConfigurationError(
                f"the storage class does not support expanding claim "
                f"{name!r} to {size!r}") from exc
        return self._pvc_state(pvc)

    def create_job(self, manifest):  # pragma: no cover - live only
        try:
            self._batch.create_namespaced_job(
                _meta(manifest)["namespace"], manifest,
                _request_timeout=self._request_timeout)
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
            return self._job_state(self._batch.read_namespaced_job(
                name, namespace, _request_timeout=self._request_timeout))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError("could not read the Job") from exc

    def list_jobs(self, namespace, selector):  # pragma: no cover - live only
        jobs = self._batch.list_namespaced_job(
            namespace, label_selector=selector,
            _request_timeout=self._request_timeout)
        return tuple(self._job_state(job) for job in jobs.items)

    def delete_job(self, name, namespace, *, propagation="Foreground",
                   timeout=None):
        from kubernetes.client.rest import ApiException
        request_timeout = self._bound(timeout)
        try:  # pragma: no cover - live only
            self._batch.delete_namespaced_job(
                name, namespace, propagation_policy=propagation,
                _request_timeout=request_timeout)
        except ApiException as exc:
            if exc.status == 404:
                return
            raise BackendCleanupError(
                f"could not delete Job {name!r}") from exc
        deadline = time.monotonic() + request_timeout
        while True:
            pods = self._core.list_namespaced_pod(
                namespace, label_selector=f"job-name={name}",
                _request_timeout=request_timeout).items
            if not pods:
                return
            if time.monotonic() >= deadline:
                raise BackendCleanupError(
                    f"Job {name!r} pods did not disappear within "
                    f"{request_timeout:.0f}s")
            time.sleep(0.2)

    def create_pod(self, manifest):  # pragma: no cover - live only
        try:
            self._core.create_namespaced_pod(
                _meta(manifest)["namespace"], manifest,
                _request_timeout=self._request_timeout)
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
        ready = any(
            condition.type == "Ready" and condition.status == "True"
            for condition in ((pod.status.conditions or [])
                              if pod.status else []))
        return PodState(name=pod.metadata.name, namespace=pod.metadata.namespace,
                        phase=(pod.status.phase if pod.status else "Pending"),
                        container_statuses=statuses, ready=ready)

    def get_pod(self, name, namespace):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            return self._pod_state(self._core.read_namespaced_pod(
                name, namespace, _request_timeout=self._request_timeout))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError("could not read the pod") from exc

    def list_pods(self, namespace, selector, *, timeout=None):  # pragma: no cover
        pods = self._core.list_namespaced_pod(
            namespace, label_selector=selector,
            _request_timeout=self._bound(timeout))
        return tuple(self._pod_state(pod) for pod in pods.items)

    def delete_pod(self, name, namespace, *, timeout=None):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            self._core.delete_namespaced_pod(
                name, namespace, _request_timeout=self._bound(timeout))
        except ApiException as exc:
            if exc.status == 404:
                return
            raise BackendCleanupError(f"could not delete pod {name!r}") from exc

    def read_pod_log(self, name, namespace, *, container=None, follow=True,
                     tail_lines=None):  # pragma: no cover - live only
        try:
            response = self._core.read_namespaced_pod_log(
                name, namespace, container=container, follow=follow,
                tail_lines=tail_lines, _preload_content=False,
                _request_timeout=self._request_timeout)
        except Exception as exc:
            raise BackendExecutionError("could not read the pod log") from exc
        for raw in response.stream():
            yield raw.decode("utf-8", "replace").rstrip("\n")

    def exec_stream(self, pod, namespace, *, container, command,
                    stdin=None, stdout=None, stderr=None,
                    timeout):  # pragma: no cover
        from kubernetes.stream import stream
        from kubernetes.stream.ws_client import WebSocketConnectionClosedException
        from kubernetes.client.rest import ApiException

        label = _redacted_command(command)
        deadline = time.monotonic() + max(float(timeout), 0.001)
        try:
            client = stream(
                self._core.connect_get_namespaced_pod_exec, pod, namespace,
                container=container, command=list(command), stderr=True,
                stdin=stdin is not None, stdout=True, tty=False, binary=True)
        except (ApiException, WebSocketConnectionClosedException, TypeError,
                KeyError, IndexError, AttributeError) as exc:
            raise BackendStreamError(
                f"exec stream to pod {pod!r} could not open running {label}: "
                f"{type(exc).__name__}: {exc}") from exc
        stderr_buffer = bytearray()
        try:
            stdin_eof = stdin is None
            while True:
                if time.monotonic() >= deadline:
                    raise BackendStreamError(
                        f"exec stream to pod {pod!r} exceeded {timeout:.0f}s "
                        f"running {label}")
                if not stdin_eof:
                    chunk = stdin.read(STDIN_CHUNK_BYTES)
                    if chunk:
                        client.write_stdin(chunk)
                    else:
                        stdin_eof = True
                client.update(timeout=1)
                data = client.read_stdout(timeout=1)
                if data and stdout is not None:
                    payload = data.encode("utf-8") if isinstance(data, str) else data
                    stdout.write(payload)
                error = client.read_stderr(timeout=1)
                if error:
                    payload = (error.encode("utf-8")
                               if isinstance(error, str) else error)
                    if stderr is not None:
                        stderr.write(payload)
                    elif len(stderr_buffer) < _STDERR_SNIPPET_BYTES:
                        room = _STDERR_SNIPPET_BYTES - len(stderr_buffer)
                        stderr_buffer.extend(payload[:room])
                if not client.is_open() and stdin_eof:
                    break
            code = client.returncode
        except (ApiException, WebSocketConnectionClosedException, TypeError,
                KeyError, IndexError, AttributeError) as exc:
            raise BackendStreamError(
                f"exec stream to pod {pod!r} failed running {label}: "
                f"{type(exc).__name__}: {exc}"
                f"{_stderr_detail(stderr_buffer)}") from exc
        finally:
            try:
                client.close()
            except Exception:
                pass
        if code is None:
            raise BackendStreamError(
                f"exec stream to pod {pod!r} closed running {label} with no "
                f"definite return code{_stderr_detail(stderr_buffer)}")
        return int(code)

    def apply_network_policy(self, manifest):  # pragma: no cover - live only
        self.replace_network_policy(manifest)

    def replace_network_policy(self, manifest):  # pragma: no cover - live only
        self._replace(self._networking.read_namespaced_network_policy,
                      self._networking.create_namespaced_network_policy,
                      self._networking.patch_namespaced_network_policy,
                      manifest)

    def delete_network_policy(self, name, namespace, *,
                              timeout=None):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            self._networking.delete_namespaced_network_policy(
                name, namespace, _request_timeout=self._bound(timeout))
        except ApiException as exc:
            if exc.status == 404:
                return
            raise BackendCleanupError(
                f"could not delete NetworkPolicy {name!r}") from exc

    def get_network_policy(self, name, namespace, *, timeout=None):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            item = self._networking.read_namespaced_network_policy(
                name, namespace, _request_timeout=self._bound(timeout))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError(
                f"could not read NetworkPolicy {name!r}") from exc
        return ResourceState(kind="NetworkPolicy", name=item.metadata.name,
                             labels=dict(item.metadata.labels or {}))

    def apply_config_map(self, manifest):  # pragma: no cover - live only
        self.replace_config_map(manifest)

    def replace_config_map(self, manifest):  # pragma: no cover - live only
        self._replace(self._core.read_namespaced_config_map,
                      self._core.create_namespaced_config_map,
                      self._core.patch_namespaced_config_map, manifest)

    def delete_config_map(self, name, namespace, *, timeout=None):  # pragma: no cover
        self._delete(self._core.delete_namespaced_config_map, name, namespace,
                     timeout)

    def get_config_map(self, name, namespace, *, timeout=None):  # pragma: no cover
        return self._get(self._core.read_namespaced_config_map, "ConfigMap",
                         name, namespace, timeout)

    def apply_service(self, manifest):  # pragma: no cover - live only
        self.replace_service(manifest)

    def replace_service(self, manifest):  # pragma: no cover - live only
        self._replace(self._core.read_namespaced_service,
                      self._core.create_namespaced_service,
                      self._core.patch_namespaced_service, manifest)

    def delete_service(self, name, namespace, *, timeout=None):  # pragma: no cover
        self._delete(self._core.delete_namespaced_service, name, namespace,
                     timeout)

    def get_service(self, name, namespace, *, timeout=None):  # pragma: no cover
        return self._get(self._core.read_namespaced_service, "Service",
                         name, namespace, timeout)

    def apply_deployment(self, manifest):  # pragma: no cover - live only
        self.replace_deployment(manifest)

    def replace_deployment(self, manifest):  # pragma: no cover - live only
        self._replace(self._apps.read_namespaced_deployment,
                      self._apps.create_namespaced_deployment,
                      self._apps.patch_namespaced_deployment, manifest)

    def delete_deployment(self, name, namespace, *, timeout=None):  # pragma: no cover
        self._delete(self._apps.delete_namespaced_deployment, name, namespace,
                     timeout)

    def get_deployment(self, name, namespace, *, timeout=None):  # pragma: no cover
        return self._get(self._apps.read_namespaced_deployment, "Deployment",
                         name, namespace, timeout)

    def deployment_ready(self, name, namespace):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            item = self._apps.read_namespaced_deployment(
                name, namespace, _request_timeout=self._request_timeout)
        except ApiException as exc:
            if exc.status == 404:
                return False
            raise BackendExecutionError(
                f"could not read Deployment {name!r}") from exc
        wanted = item.spec.replicas or 1
        available = item.status.available_replicas or 0 if item.status else 0
        return available >= wanted

    def create_secret(self, manifest):  # pragma: no cover - live only
        self._apply(self._core.create_namespaced_secret, manifest)

    def get_secret(self, name, namespace):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            item = self._core.read_namespaced_secret(
                name, namespace, _request_timeout=self._request_timeout)
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError(
                f"could not read Secret {name!r}") from exc
        import base64
        result: dict[str, str] = {}
        for key, value in (item.data or {}).items():
            try:
                result[key] = base64.b64decode(value).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                continue
        return result

    def delete_secret(self, name, namespace, *,
                      timeout=None):  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            self._core.delete_namespaced_secret(
                name, namespace, _request_timeout=self._bound(timeout))
        except ApiException as exc:
            if exc.status == 404:
                return
            raise BackendCleanupError(f"could not delete secret {name!r}") from exc

    def _apply(self, create, manifest) -> None:  # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        try:
            create(_meta(manifest)["namespace"], manifest,
                   _request_timeout=self._request_timeout)
        except ApiException as exc:
            if exc.status == 409:
                return
            raise BackendExecutionError(
                f"{manifest.get('kind')} was rejected") from exc

    def _replace(self, read, create, patch, manifest) -> None:
        # pragma: no cover - live only
        from kubernetes.client.rest import ApiException
        namespace = _meta(manifest)["namespace"]
        name = _meta(manifest)["name"]
        try:
            read(name, namespace, _request_timeout=self._request_timeout)
        except ApiException as exc:
            if exc.status != 404:
                raise BackendExecutionError(
                    f"{manifest.get('kind')} could not be read") from exc
            try:
                create(namespace, manifest,
                       _request_timeout=self._request_timeout)
            except ApiException as create_exc:
                if create_exc.status == 409:
                    patch(name, namespace, manifest,
                          _request_timeout=self._request_timeout)
                    return
                raise BackendExecutionError(
                    f"{manifest.get('kind')} was rejected") from create_exc
            return
        try:
            patch(name, namespace, manifest,
                  _request_timeout=self._request_timeout)
        except Exception as exc:
            raise BackendExecutionError(
                f"{manifest.get('kind')} could not be updated") from exc

    def _get(self, read, kind, name, namespace, timeout=None):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            item = read(name, namespace,
                        _request_timeout=self._bound(timeout))
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise BackendExecutionError(f"could not read {kind} {name!r}") from exc
        return ResourceState(kind=kind, name=item.metadata.name,
                             labels=dict(item.metadata.labels or {}))

    def _delete(self, delete, name, namespace,
                timeout=None) -> None:  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            delete(name, namespace, _request_timeout=self._bound(timeout))
        except ApiException as exc:
            if exc.status == 404:
                return
            raise BackendCleanupError(f"could not delete {name!r}") from exc

    def wait_for_absent(self, kind, name, namespace, timeout):  # pragma: no cover
        getter = {
            "Deployment": self.get_deployment,
            "Service": self.get_service,
            "ConfigMap": self.get_config_map,
            "NetworkPolicy": self.get_network_policy,
        }.get(kind)
        if getter is None:
            raise BackendConfigurationError(f"unknown resource kind {kind!r}")
        deadline = time.monotonic() + max(float(timeout), 0.0)
        while True:
            if getter(name, namespace, timeout=timeout) is None:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def network_policy_profile_values(self, namespace):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        try:
            items = self._networking.list_namespaced_network_policy(
                namespace, _request_timeout=self._request_timeout).items
        except ApiException as exc:
            raise BackendExecutionError(
                "could not list NetworkPolicies") from exc
        values: set[str] = set()
        for item in items:
            spec = item.spec
            for rule in (spec.egress or []):
                for peer in (rule.to or []):
                    selector = getattr(peer, "pod_selector", None)
                    labels = getattr(selector, "match_labels", None) or {}
                    value = labels.get("fabriek.io/profile")
                    if value:
                        values.add(value)
        return values

    def list_by_role(self, namespace, selector, role):  # pragma: no cover
        from kubernetes.client.rest import ApiException
        role_selector = f"fabriek.io/role={role}"
        full = f"{selector},{role_selector}" if selector else role_selector
        try:
            if role == "egress-proxy":
                resources: list[ResourceState] = []
                for kind, list_fn in (
                        ("Deployment", self._apps.list_namespaced_deployment),
                        ("Service", self._core.list_namespaced_service),
                        ("ConfigMap", self._core.list_namespaced_config_map),
                        ("NetworkPolicy",
                         self._networking.list_namespaced_network_policy)):
                    for item in list_fn(
                            namespace, label_selector=full,
                            _request_timeout=self._request_timeout).items:
                        resources.append(ResourceState(
                            kind=kind, name=item.metadata.name,
                            labels=dict(item.metadata.labels or {})))
                return tuple(resources)
            items = self._core.list_namespaced_secret(
                namespace, label_selector=full,
                _request_timeout=self._request_timeout).items
        except ApiException as exc:
            raise BackendExecutionError(
                f"could not list {role!r} resources") from exc
        return tuple(ResourceState(
            kind="Secret", name=item.metadata.name,
            labels=dict(item.metadata.labels or {})) for item in items)


def _redacted_command(command: Sequence[str]) -> str:
    """Name the first token only; never leak the full command or its args."""
    if not command:
        return "<empty command>"
    return f"{command[0]}"
