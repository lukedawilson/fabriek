"""The only module that imports the Kubernetes client.

The gateway exposes typed operations, never raw client objects. Every call
translates client exceptions into the public plugin error taxonomy at this
boundary. The Kubernetes client is imported lazily so the package and its fake
gateway can be used without it installed.
"""

from __future__ import annotations

import codecs
import io
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import BinaryIO, Protocol

from fabriek.plugin import (
    BackendAuthenticationError,
    BackendCapabilityError,
    BackendConfigurationError,
    BackendExecutionError,
    BackendTimeoutError,
)

from ..credentials import ClusterCredentials
from ..errors import LeaseConflictError, ReferenceConflictError


@dataclass(frozen=True)
class NamespaceFacts:
    name: str
    labels: Mapping[str, str] = field(default_factory=dict)
    psa_enforced: str | None = None


@dataclass(frozen=True)
class ContainerStatus:
    name: str
    running: bool = False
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
    labels: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PodState:
    name: str
    namespace: str
    phase: str = "Pending"
    container_statuses: tuple[ContainerStatus, ...] = ()


@dataclass(frozen=True)
class ResourceState:
    kind: str
    name: str
    labels: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class LeaseState:
    name: str
    resource_version: str
    holder_identity: str
    renew_time: str
    lease_duration_seconds: int
    labels: Mapping[str, str] = field(default_factory=dict)
    annotations: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ConfigMapState:
    name: str
    resource_version: str
    data: Mapping[str, str] = field(default_factory=dict)
    labels: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DeploymentStatus:
    generation: int = 0
    observed_generation: int = 0
    ready_replicas: int = 0
    available_replicas: int = 0
    updated_replicas: int = 0


@dataclass(frozen=True)
class PvcState:
    name: str
    namespace: str
    requested_size: str
    bound_size: str | None = None
    phase: str = "Pending"
    storage_class: str = ""
    uid: str = ""
    labels: Mapping[str, str] = field(default_factory=dict)
    annotations: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PermissionCheck:
    verb: str
    group: str
    resource: str
    name: str | None = None
    namespace: str | None = None


@dataclass(frozen=True)
class PermissionResult:
    check: PermissionCheck
    allowed: bool
    reason: str = ""


class ClusterGateway(Protocol):
    def server_version(self) -> str: ...
    def cluster_identity(self) -> str: ...
    def namespace_facts(self, namespace: str) -> NamespaceFacts: ...
    def check_permissions(
        self, checks: Sequence[PermissionCheck],
    ) -> tuple[PermissionResult, ...]: ...
    def create_pvc(self, manifest: Mapping[str, object]) -> PvcState: ...
    def get_pvc(self, name: str, namespace: str) -> PvcState | None: ...
    def list_pvcs(self, namespace: str,
                  selector: str) -> tuple[PvcState, ...]: ...
    def patch_pvc_size(self, name: str, namespace: str,
                       size: str) -> PvcState: ...
    def patch_pvc_metadata(self, name: str, namespace: str,
                           annotations: Mapping[str, str],
                           resource_version: str | None = None) -> PvcState: ...
    def delete_pvc(self, name: str, namespace: str) -> None: ...
    def storage_class_allows_expansion(self, name: str) -> bool | None: ...
    def create_job(self, manifest: Mapping[str, object]) -> None: ...
    def get_job(self, name: str, namespace: str) -> JobState | None: ...
    def list_jobs(self, namespace: str,
                  selector: str) -> tuple[JobState, ...]: ...
    def delete_job(self, name: str, namespace: str, *,
                   propagation: str = "Foreground") -> None: ...
    def create_pod(self, manifest: Mapping[str, object]) -> None: ...
    def get_pod(self, name: str, namespace: str) -> PodState | None: ...
    def list_pods(self, namespace: str,
                  selector: str) -> tuple[PodState, ...]: ...
    def delete_pod(self, name: str, namespace: str) -> None: ...
    def wait_for_container_started(
        self, pod: str, namespace: str, *, container: str,
        timeout: float) -> None: ...
    def read_pod_log(self, name: str, namespace: str, *,
                     container: str | None = None,
                     follow: bool = True,
                     tail_lines: int | None = None) -> Iterator[str]: ...
    def exec_stream(self, pod: str, namespace: str, *,
                    container: str,
                    command: Sequence[str],
                    stdin: BinaryIO | None = None,
                    stdout: BinaryIO | None = None,
                    timeout: float,
                    binary: bool = True) -> int: ...
    def apply_network_policy(self, manifest: Mapping[str, object]) -> None: ...
    def list_network_policies(self, namespace: str,
                              selector: str) -> tuple[ResourceState, ...]: ...
    def delete_network_policy(self, name: str, namespace: str) -> None: ...
    def apply_config_map(self, manifest: Mapping[str, object]) -> None: ...
    def get_config_map(self, name: str,
                       namespace: str) -> ConfigMapState | None: ...
    def patch_config_map(self, name: str, namespace: str,
                         patch: Mapping[str, object],
                         resource_version: str) -> ConfigMapState: ...
    def delete_config_map(self, name: str, namespace: str,
                          resource_version: str | None = None) -> None: ...
    def list_config_maps(self, namespace: str,
                         selector: str) -> tuple[ConfigMapState, ...]: ...
    def apply_service(self, manifest: Mapping[str, object]) -> None: ...
    def delete_service(self, name: str, namespace: str) -> None: ...
    def list_services(self, namespace: str,
                      selector: str) -> tuple[ResourceState, ...]: ...
    def apply_deployment(self, manifest: Mapping[str, object]) -> None: ...
    def list_deployments(self, namespace: str,
                         selector: str) -> tuple[ResourceState, ...]: ...
    def get_deployment_status(self, namespace: str,
                              name: str) -> DeploymentStatus | None: ...
    def delete_deployment(self, name: str, namespace: str) -> None: ...
    def create_secret(self, manifest: Mapping[str, object]) -> None: ...
    def list_secrets(self, namespace: str,
                     selector: str) -> tuple[ResourceState, ...]: ...
    def delete_secret(self, name: str, namespace: str) -> None: ...
    def create_lease(self, manifest: Mapping[str, object]) -> LeaseState: ...
    def get_lease(self, name: str, namespace: str) -> LeaseState | None: ...
    def update_lease(self, name: str, namespace: str,
                     manifest: Mapping[str, object],
                     resource_version: str) -> LeaseState: ...
    def delete_lease(self, name: str, namespace: str,
                     resource_version: str) -> None: ...
    def list_leases(self, namespace: str,
                    selector: str) -> tuple[LeaseState, ...]: ...
    def list_by_role(self, namespace: str, selector: str,
                     role: str) -> tuple[ResourceState, ...]: ...


_STDERR_LIMIT = 8192


def _accumulate_stderr(current: str, chunk: object) -> str:
    if not chunk:
        return current
    text = chunk if isinstance(chunk, str) else str(chunk)
    combined = current + text
    return combined[-_STDERR_LIMIT:]


def _safe_returncode(resp: object, stderr_text: str) -> int:
    try:
        code = resp.returncode
    except Exception as exc:
        raise BackendExecutionError(
            f"the transfer command ended without a readable exit status: "
            f"{exc}; stderr: {stderr_text or 'none'}") from exc
    if code is None:
        raise BackendExecutionError(
            "the transfer command ended without an exit status; "
            f"stderr: {stderr_text or 'none'}")
    if code != 0:
        raise BackendExecutionError(
            f"the transfer command exited {code}; "
            f"stderr: {stderr_text or 'none'}")
    return 0


def _translate(exc: Exception) -> Exception:
    status = getattr(exc, "status", None)
    if status == 401 or status == 403:
        return BackendAuthenticationError(
            "Kubernetes rejected the supplied credentials")
    if status == 404:
        return BackendExecutionError("Kubernetes resource not found")
    if status == 409:
        return BackendExecutionError("Kubernetes resource conflict")
    if status == 422:
        return BackendConfigurationError(
            "Kubernetes rejected the manifest")
    if status == 408 or status == 504:
        return BackendTimeoutError("Kubernetes API timed out")
    return BackendExecutionError(
        f"Kubernetes API call failed: {type(exc).__name__}")


def _plain(value):
    """Return a JSON-ready copy with every mapping as a plain ``dict``.

    Manifest renderers return ``MappingProxyType`` wrappers. The pinned
    Kubernetes client's ``sanitize_for_serialization`` only recognizes plain
    dicts and generated models, so a wrapper is mistaken for a model and
    rejected for missing ``openapi_types``. Convert at the client boundary so
    the renderers stay immutable.
    """
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


_LOG_CHUNK_BYTES = 65536


def _pod_log_lines(response: object) -> Iterator[str]:
    """Frame an urllib3 byte stream into decoded text lines.

    ``read_namespaced_pod_log(_preload_content=False)`` returns an urllib3
    ``HTTPResponse``; its ``stream`` accepts ``amt``/``decode_content`` and
    yields bytes. Decode incrementally so a multibyte character split across
    chunks is never corrupted, and hold back a partial line until its newline
    arrives.
    """
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    pending = ""
    try:
        for chunk in response.stream(amt=_LOG_CHUNK_BYTES):
            if isinstance(chunk, str):
                chunk = chunk.encode("utf-8")
            pending += decoder.decode(chunk)
            while "\n" in pending:
                line, pending = pending.split("\n", 1)
                yield line
        pending += decoder.decode(b"", final=True)
        if pending:
            yield pending
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            try:
                close()
            except Exception:  # pragma: no cover - defensive
                pass



def build_real_gateway(credentials: ClusterCredentials) -> "RealClusterGateway":
    """Build a real gateway with a fresh, isolated client configuration.

    Each call constructs its own ``client.Configuration`` and ``ApiClient`` and
    injects the ``ApiClient`` into every API class. The global Kubernetes
    configuration is never loaded, copied, or mutated, so a heartbeat thread
    can hold its own gateway without racing the session.
    """
    try:
        from kubernetes import client, config  # type: ignore
    except Exception as exc:  # pragma: no cover - client not installed
        raise BackendAuthenticationError(
            "the Kubernetes client is not installed") from exc
    configuration = client.Configuration()
    try:
        if credentials.kubeconfig_content:
            import tempfile
            from pathlib import Path
            with tempfile.NamedTemporaryFile(
                    "w", suffix=".kubeconfig", delete=False) as handle:
                handle.write(credentials.kubeconfig_content)
                path = handle.name
            try:
                config.load_kube_config(
                    client_configuration=configuration, config_file=path,
                    context=credentials.context)
            finally:
                Path(path).unlink(missing_ok=True)
        else:
            config.load_kube_config(
                client_configuration=configuration,
                config_file=credentials.kubeconfig_path,
                context=credentials.context)
    except BackendAuthenticationError:
        raise
    except Exception as exc:
        raise BackendAuthenticationError(
            "could not load the supplied kubeconfig") from exc
    api_client = client.ApiClient(configuration=configuration)
    return RealClusterGateway(client, context=credentials.context,
                              configuration=configuration,
                              api_client=api_client)


class RealClientFactory:
    """A ClientFactory that builds one isolated real gateway per call."""

    def create(self, credentials: ClusterCredentials) -> "RealClusterGateway":
        return build_real_gateway(credentials)


class RealClusterGateway:
    """Thin typed wrapper around the Kubernetes API client."""

    def __init__(self, client_module, *, context=None,
                 configuration=None, api_client=None) -> None:
        self._client = client_module
        self._context = context
        self._configuration = configuration
        self._api_client = api_client

        def api(cls):
            if api_client is not None:
                return cls(api_client=api_client)
            return cls()

        self._core = api(client_module.CoreV1Api)
        self._batch = api(client_module.BatchV1Api)
        self._networking = api(client_module.NetworkingV1Api)
        self._apps = api(client_module.AppsV1Api)
        self._coordination = api(client_module.CoordinationV1Api)
        self._auth = api(client_module.AuthorizationV1Api)
        self._version = api(client_module.VersionApi)
        try:
            self._storage = api(client_module.StorageV1Api)
        except Exception:  # pragma: no cover - defensive
            self._storage = None

    def cluster_identity(self) -> str:
        from ..concurrency.keys import ClusterIdentity
        host = ""
        ca_data = ""
        if self._configuration is not None:
            host = getattr(self._configuration, "host", "") or ""
            ca_path = getattr(self._configuration, "ssl_ca_cert", None)
            if ca_path:
                try:
                    with open(ca_path, "r", encoding="utf-8") as handle:
                        ca_data = handle.read()
                except OSError:
                    ca_data = ""
        return ClusterIdentity.compute(host, ca_data,
                                       self._context or "").value

    def server_version(self) -> str:
        try:
            return self._version.get_code().git_version
        except Exception as exc:
            raise _translate(exc) from exc

    def namespace_facts(self, namespace: str) -> NamespaceFacts:
        try:
            ns = self._core.read_namespace(namespace)
        except Exception as exc:
            raise _translate(exc) from exc
        labels = dict(ns.metadata.labels or {})
        return NamespaceFacts(
            name=namespace,
            labels=labels,
            psa_enforced=labels.get(
                "pod-security.kubernetes.io/enforce"),
        )

    def check_permissions(self, checks) -> tuple[PermissionResult, ...]:
        results = []
        for check in checks:
            try:
                body = self._client.V1SelfSubjectAccessReview(
                    spec=self._client.V1SelfSubjectAccessReviewSpec(
                        resource_attributes=self._client.V1ResourceAttributes(
                            verb=check.verb, group=check.group,
                            resource=check.resource, name=check.name,
                            namespace=check.namespace)))
                review = self._auth.create_self_subject_access_review(body)
                allowed = bool(review.status.allowed)
                results.append(PermissionResult(check, allowed,
                                                review.status.reason or ""))
            except Exception as exc:
                raise _translate(exc) from exc
        return tuple(results)

    def create_pvc(self, manifest) -> PvcState:
        manifest = _plain(manifest)
        try:
            obj = self._core.create_namespaced_persistent_volume_claim(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            raise _translate(exc) from exc
        return self._pvc_state(obj)

    def get_pvc(self, name, namespace):
        try:
            obj = self._core.read_namespaced_persistent_volume_claim(
                name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise _translate(exc) from exc
        return self._pvc_state(obj)

    def list_pvcs(self, namespace, selector):
        try:
            objs = self._core.list_namespaced_persistent_volume_claim(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(self._pvc_state(obj) for obj in objs.items)

    def patch_pvc_size(self, name, namespace, size) -> PvcState:
        body = {"spec": {"resources": {"requests": {"storage": size}}}}
        try:
            obj = self._core.patch_namespaced_persistent_volume_claim(
                name, namespace, body)
        except Exception as exc:
            raise _translate(exc) from exc
        return self._pvc_state(obj)

    def patch_pvc_metadata(self, name, namespace, annotations,
                           resource_version=None) -> PvcState:
        metadata = {"annotations": dict(annotations)}
        if resource_version:
            metadata["resourceVersion"] = resource_version
        body = {"metadata": metadata}
        try:
            obj = self._core.patch_namespaced_persistent_volume_claim(
                name, namespace, body)
        except Exception as exc:
            raise _translate(exc) from exc
        return self._pvc_state(obj)

    def delete_pvc(self, name, namespace) -> None:
        try:
            self._core.delete_namespaced_persistent_volume_claim(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            raise _translate(exc) from exc

    def storage_class_allows_expansion(self, name) -> bool | None:
        if self._storage is None:
            return None
        try:
            obj = self._storage.read_storage_class(name)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise _translate(exc) from exc
        return bool(getattr(obj, "allow_volume_expansion", False))

    @staticmethod
    def _pvc_state(obj) -> PvcState:
        spec = obj.spec
        return PvcState(
            name=obj.metadata.name,
            namespace=obj.metadata.namespace,
            requested_size=spec.resources.requests.get("storage", ""),
            bound_size=(getattr(obj.status, "capacity", None)
                        or {}).get("storage"),
            phase=obj.status.phase or "Pending",
            storage_class=spec.storage_class_name or "",
            uid=obj.metadata.uid or "",
            labels=dict(obj.metadata.labels or {}),
            annotations=dict(obj.metadata.annotations or {}),
        )

    def create_job(self, manifest) -> None:
        manifest = _plain(manifest)
        try:
            self._batch.create_namespaced_job(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            raise _translate(exc) from exc

    def get_job(self, name, namespace):
        try:
            obj = self._batch.read_namespaced_job(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise _translate(exc) from exc
        return self._job_state(obj)

    def _job_state(self, obj) -> JobState:
        status = obj.status
        return JobState(
            name=obj.metadata.name,
            namespace=obj.metadata.namespace,
            active=bool(status.active),
            succeeded=int(status.succeeded or 0),
            failed=int(status.failed or 0),
            start_time=str(status.start_time) if status.start_time else None,
            completion_time=str(status.completion_time)
            if status.completion_time else None,
            labels=dict(obj.metadata.labels or {}),
        )

    def list_jobs(self, namespace, selector):
        try:
            objs = self._batch.list_namespaced_job(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(self._job_state(obj) for obj in objs.items)

    def delete_job(self, name, namespace, *, propagation="Foreground") -> None:
        body = self._client.V1DeleteOptions(propagation_policy=propagation)
        try:
            self._batch.delete_namespaced_job(name, namespace, body=body)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            raise _translate(exc) from exc

    def create_pod(self, manifest) -> None:
        manifest = _plain(manifest)
        try:
            self._core.create_namespaced_pod(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            raise _translate(exc) from exc

    def get_pod(self, name, namespace):
        try:
            obj = self._core.read_namespaced_pod(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise _translate(exc) from exc
        return self._pod_state(obj)

    def _pod_state(self, obj) -> PodState:
        statuses = []
        for cs in (obj.status.container_statuses or []):
            state = cs.state
            terminated = getattr(state, "terminated", None)
            statuses.append(ContainerStatus(
                name=cs.name,
                running=getattr(state, "running", None) is not None,
                exit_code=getattr(terminated, "exit_code", None),
                reason=getattr(terminated, "reason", None),
                message=getattr(terminated, "message", None),
            ))
        return PodState(name=obj.metadata.name,
                        namespace=obj.metadata.namespace,
                        phase=obj.status.phase or "Pending",
                        container_statuses=tuple(statuses))

    def list_pods(self, namespace, selector):
        try:
            objs = self._core.list_namespaced_pod(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(self._pod_state(obj) for obj in objs.items)

    def delete_pod(self, name, namespace) -> None:
        try:
            self._core.delete_namespaced_pod(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            raise _translate(exc) from exc

    def read_pod_log(self, name, namespace, *, container=None, follow=True,
                     tail_lines=None):
        try:
            response = self._core.read_namespaced_pod_log(
                name, namespace, container=container, follow=follow,
                tail_lines=tail_lines, _preload_content=False)
        except Exception as exc:
            raise _translate(exc) from exc
        return _pod_log_lines(response)

    def wait_for_container_started(self, pod, namespace, *, container,
                                   timeout):
        import time as _time
        deadline = _time.monotonic() + float(timeout)
        while True:
            state = self.get_pod(pod, namespace)
            if state is not None:
                for status in state.container_statuses:
                    if status.name != container:
                        continue
                    if status.running:
                        return
                    if status.reason is not None or status.exit_code is not None:
                        raise BackendExecutionError(
                            f"the transfer container {container!r} exited "
                            f"before it was Running: {status.reason or 'no reason'}")
                if state.phase in ("Failed", "Succeeded"):
                    raise BackendExecutionError(
                        f"the transfer pod {pod!r} was {state.phase} before "
                        "its container was Running")
            if _time.monotonic() >= deadline:
                raise BackendTimeoutError(
                    f"the transfer pod {pod!r} did not reach Running within "
                    f"{timeout} seconds")
            _time.sleep(0.05)

    def exec_stream(self, pod, namespace, *, container, command,
                    stdin=None, stdout=None, timeout, binary=True):
        import time as _time
        try:
            from kubernetes.stream import stream  # type: ignore
            resp = stream(
                self._core.connect_get_namespaced_pod_exec, pod, namespace,
                command=list(command), container=container, stderr=True,
                stdin=stdin is not None, stdout=stdout is not None,
                tty=False, binary=binary, _preload_content=False)
        except Exception as exc:
            raise _translate(exc) from exc
        protocol = getattr(resp, "subprotocol", None)
        if protocol != "v5.channel.k8s.io":
            try:
                resp.close()
            except Exception:  # pragma: no cover - defensive
                pass
            raise BackendCapabilityError(
                "the cluster did not negotiate the v5 exec subprotocol "
                f"(observed {protocol!r}); a remote backend requires v5")
        deadline = _time.monotonic() + float(timeout)
        stderr_text = ""
        try:
            if stdin is not None:
                while True:
                    if _time.monotonic() > deadline:
                        raise BackendTimeoutError(
                            "transfer upload exceeded its bound")
                    chunk = stdin.read(32768)
                    if not chunk:
                        break
                    if isinstance(chunk, str):
                        chunk = chunk.encode()
                    resp.write_stdin(chunk)
                resp.close_channel(0)
            while resp.is_open():
                if _time.monotonic() > deadline:
                    raise BackendTimeoutError(
                        "transfer download exceeded its bound")
                resp.update(timeout=1)
                if stdout is not None:
                    data = resp.read_stdout()
                    if data:
                        stdout.write(data.encode() if isinstance(data, str)
                                     else data)
                stderr_text = _accumulate_stderr(stderr_text,
                                                 resp.read_stderr())
            if stdout is not None:
                data = resp.read_stdout()
                if data:
                    stdout.write(data.encode() if isinstance(data, str)
                                 else data)
            return _safe_returncode(resp, stderr_text)
        except BackendTimeoutError:
            raise
        except BackendCapabilityError:
            raise
        except BackendExecutionError:
            raise
        except Exception as exc:
            raise _translate(exc) from exc
        finally:
            try:
                resp.close()
            except Exception:  # pragma: no cover - defensive
                pass

    def apply_network_policy(self, manifest) -> None:
        manifest = _plain(manifest)
        try:
            self._networking.create_namespaced_network_policy(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            if getattr(exc, "status", None) == 409:
                self._networking.replace_namespaced_network_policy(
                    manifest["metadata"]["name"],
                    manifest["metadata"]["namespace"], manifest)
                return
            raise _translate(exc) from exc

    def list_network_policies(self, namespace, selector):
        try:
            objs = self._networking.list_namespaced_network_policy(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(ResourceState(
            kind="NetworkPolicy", name=obj.metadata.name,
            labels=dict(obj.metadata.labels or {})) for obj in objs.items)

    def delete_network_policy(self, name, namespace) -> None:
        try:
            self._networking.delete_namespaced_network_policy(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            raise _translate(exc) from exc

    def apply_config_map(self, manifest) -> None:
        manifest = _plain(manifest)
        try:
            self._core.create_namespaced_config_map(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            if getattr(exc, "status", None) == 409:
                self._core.replace_namespaced_config_map(
                    manifest["metadata"]["name"],
                    manifest["metadata"]["namespace"], manifest)
                return
            raise _translate(exc) from exc

    def get_config_map(self, name, namespace):
        try:
            obj = self._core.read_namespaced_config_map(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise _translate(exc) from exc
        return ConfigMapState(
            name=obj.metadata.name,
            resource_version=obj.metadata.resource_version or "",
            data=dict(obj.data or {}),
            labels=dict(obj.metadata.labels or {}),
        )

    def patch_config_map(self, name, namespace, patch, resource_version):
        body = {"metadata": {"resourceVersion": resource_version},
                **_plain(patch)}
        try:
            obj = self._core.patch_namespaced_config_map(name, namespace, body)
        except Exception as exc:
            if getattr(exc, "status", None) == 409:
                raise ReferenceConflictError(
                    "run-reference ConfigMap patch conflict") from exc
            raise _translate(exc) from exc
        return ConfigMapState(
            name=obj.metadata.name,
            resource_version=obj.metadata.resource_version or "",
            data=dict(obj.data or {}),
            labels=dict(obj.metadata.labels or {}),
        )

    def delete_config_map(self, name, namespace, resource_version=None):
        body = None
        if resource_version:
            body = self._client.V1DeleteOptions(
                preconditions=self._client.V1Preconditions(
                    resource_version=resource_version))
        try:
            self._core.delete_namespaced_config_map(name, namespace, body=body)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            if getattr(exc, "status", None) == 409:
                raise ReferenceConflictError(
                    "run-reference ConfigMap delete conflict") from exc
            raise _translate(exc) from exc

    def list_config_maps(self, namespace, selector):
        try:
            objs = self._core.list_namespaced_config_map(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(ConfigMapState(
            name=obj.metadata.name,
            resource_version=obj.metadata.resource_version or "",
            data=dict(obj.data or {}),
            labels=dict(obj.metadata.labels or {}),
        ) for obj in objs.items)

    def apply_service(self, manifest) -> None:
        manifest = _plain(manifest)
        try:
            self._core.create_namespaced_service(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            if getattr(exc, "status", None) == 409:
                self._core.replace_namespaced_service(
                    manifest["metadata"]["name"],
                    manifest["metadata"]["namespace"], manifest)
                return
            raise _translate(exc) from exc

    def apply_deployment(self, manifest) -> None:
        manifest = _plain(manifest)
        try:
            self._apps.create_namespaced_deployment(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            if getattr(exc, "status", None) == 409:
                self._apps.replace_namespaced_deployment(
                    manifest["metadata"]["name"],
                    manifest["metadata"]["namespace"], manifest)
                return
            raise _translate(exc) from exc

    def delete_service(self, name, namespace) -> None:
        try:
            self._core.delete_namespaced_service(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            raise _translate(exc) from exc

    def list_services(self, namespace, selector):
        try:
            objs = self._core.list_namespaced_service(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(ResourceState(
            kind="Service", name=obj.metadata.name,
            labels=dict(obj.metadata.labels or {})) for obj in objs.items)

    def list_deployments(self, namespace, selector):
        try:
            objs = self._apps.list_namespaced_deployment(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(ResourceState(
            kind="Deployment", name=obj.metadata.name,
            labels=dict(obj.metadata.labels or {})) for obj in objs.items)

    def get_deployment_status(self, namespace, name):
        try:
            obj = self._apps.read_namespaced_deployment(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise _translate(exc) from exc
        status = getattr(obj, "status", None)
        if status is None:
            return DeploymentStatus()
        return DeploymentStatus(
            generation=int(getattr(obj.metadata, "generation", 0) or 0),
            observed_generation=int(
                getattr(status, "observed_generation", 0) or 0),
            ready_replicas=int(getattr(status, "ready_replicas", 0) or 0),
            available_replicas=int(
                getattr(status, "available_replicas", 0) or 0),
            updated_replicas=int(
                getattr(status, "updated_replicas", 0) or 0),
        )

    def delete_deployment(self, name, namespace) -> None:
        try:
            self._apps.delete_namespaced_deployment(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            raise _translate(exc) from exc

    def create_secret(self, manifest) -> None:
        manifest = _plain(manifest)
        try:
            self._core.create_namespaced_secret(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            raise _translate(exc) from exc

    def list_secrets(self, namespace, selector):
        try:
            objs = self._core.list_namespaced_secret(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(ResourceState(
            kind="Secret", name=obj.metadata.name,
            labels=dict(obj.metadata.labels or {})) for obj in objs.items)

    def delete_secret(self, name, namespace) -> None:
        try:
            self._core.delete_namespaced_secret(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            raise _translate(exc) from exc

    def _lease_state(self, obj) -> LeaseState:
        spec = obj.spec
        return LeaseState(
            name=obj.metadata.name,
            resource_version=obj.metadata.resource_version or "",
            holder_identity=spec.holder_identity or "",
            renew_time=str(spec.renew_time) if spec.renew_time else "",
            lease_duration_seconds=int(spec.lease_duration_seconds or 0),
            labels=dict(obj.metadata.labels or {}),
            annotations=dict(obj.metadata.annotations or {}),
        )

    def create_lease(self, manifest) -> LeaseState:
        manifest = _plain(manifest)
        try:
            obj = self._coordination.create_namespaced_lease(
                manifest["metadata"]["namespace"], manifest)
        except Exception as exc:
            if getattr(exc, "status", None) == 409:
                raise LeaseConflictError(
                    "Kubernetes Lease create conflict") from exc
            raise _translate(exc) from exc
        return self._lease_state(obj)

    def get_lease(self, name, namespace):
        try:
            obj = self._coordination.read_namespaced_lease(name, namespace)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return None
            raise _translate(exc) from exc
        return self._lease_state(obj)

    def update_lease(self, name, namespace, manifest, resource_version):
        manifest = _plain(manifest)
        manifest.setdefault("metadata", {})
        manifest["metadata"] = {**manifest["metadata"],
                                "resourceVersion": resource_version}
        try:
            obj = self._coordination.replace_namespaced_lease(
                name, namespace, manifest)
        except Exception as exc:
            if getattr(exc, "status", None) == 409:
                raise LeaseConflictError(
                    "Kubernetes Lease update conflict") from exc
            raise _translate(exc) from exc
        return self._lease_state(obj)

    def delete_lease(self, name, namespace, resource_version) -> None:
        body = self._client.V1DeleteOptions(
            preconditions=self._client.V1Preconditions(
                resource_version=resource_version))
        try:
            self._coordination.delete_namespaced_lease(
                name, namespace, body=body)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return
            if getattr(exc, "status", None) == 409:
                raise LeaseConflictError(
                    "Kubernetes Lease delete conflict") from exc
            raise _translate(exc) from exc

    def list_leases(self, namespace, selector):
        try:
            objs = self._coordination.list_namespaced_lease(
                namespace, label_selector=selector)
        except Exception as exc:
            raise _translate(exc) from exc
        return tuple(self._lease_state(obj) for obj in objs.items)

    def list_by_role(self, namespace, selector, role):
        out: list[ResourceState] = []
        if role in ("step", "provision", "transfer", "job"):
            try:
                pods = self._core.list_namespaced_pod(
                    namespace, label_selector=selector)
                for obj in pods.items:
                    out.append(ResourceState(
                        kind="Pod", name=obj.metadata.name,
                        labels=dict(obj.metadata.labels or {})))
            except Exception as exc:
                raise _translate(exc) from exc
        if role in ("step", "provision", "job"):
            try:
                jobs = self._batch.list_namespaced_job(
                    namespace, label_selector=selector)
                for obj in jobs.items:
                    out.append(ResourceState(
                        kind="Job", name=obj.metadata.name,
                        labels=dict(obj.metadata.labels or {})))
            except Exception as exc:
                raise _translate(exc) from exc
        if role in ("secret", "step", "provision"):
            out.extend(self.list_secrets(namespace, selector))
        return tuple(out)
