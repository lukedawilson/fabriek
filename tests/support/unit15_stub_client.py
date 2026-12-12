"""A minimal fake ``kubernetes`` client module for real-gateway tests.

It exposes just enough of the client surface for ``RealClusterGateway`` and
``build_real_gateway`` to run without a cluster or network. Tests inject
errors and pre-built objects through ``state``.
"""

from __future__ import annotations

import types


class ApiError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"status {status}")
        self.status = status


def pvc_object(name="pvc", namespace="fabriek", uid="uid-1",
               labels=None, annotations=None, size="1Gi", phase="Bound",
               resource_version="7"):
    return types.SimpleNamespace(
        metadata=types.SimpleNamespace(
            name=name, namespace=namespace, uid=uid,
            labels=labels or {}, annotations=annotations or {},
            resource_version=resource_version),
        spec=types.SimpleNamespace(
            resources=types.SimpleNamespace(requests={"storage": size}),
            storage_class_name="standard"),
        status=types.SimpleNamespace(capacity={"storage": size}, phase=phase))


def lease_object(name="lease", namespace="fabriek", holder="h",
                 renew_time="2026-12-10T22:00:00.000000Z",
                 duration=30, labels=None, annotations=None,
                 resource_version="3"):
    return types.SimpleNamespace(
        metadata=types.SimpleNamespace(
            name=name, namespace=namespace, labels=labels or {},
            annotations=annotations or {}, resource_version=resource_version),
        spec=types.SimpleNamespace(
            holder_identity=holder, renew_time=renew_time,
            lease_duration_seconds=duration))


def config_map_object(name="cm", namespace="fabriek", data=None,
                      labels=None, resource_version="2"):
    return types.SimpleNamespace(
        metadata=types.SimpleNamespace(
            name=name, namespace=namespace,
            labels=labels or {}, resource_version=resource_version),
        data=data or {})


class _PodLogResponse:
    """Stand in for the urllib3 HTTPResponse the client returns for logs.

    Its ``stream`` signature matches urllib3 (``amt`` and ``decode_content``
    only), so passing an unsupported keyword fails exactly as it does against
    a real cluster.
    """

    def __init__(self, state: "State", chunks) -> None:
        self._state = state
        self._chunks = list(chunks)

    def stream(self, amt=None, decode_content=None):
        self._state.pod_log_stream_kwargs = {
            "amt": amt, "decode_content": decode_content}
        yield from self._chunks

    def close(self) -> None:
        self._state.pod_log_closed = True


class State:
    def __init__(self):
        self.errors: dict[str, int] = {}
        self.pvcs = {}
        self.pods = {}
        self.leases = {}
        self.config_maps = {}
        self.calls: list[tuple] = []
        self.patch_bodies: list[tuple] = []
        self.delete_bodies: list[tuple] = []
        self.access_reviews: list = []
        self.pod_log_chunks: list = []
        self.pod_log_kwargs: dict = {}
        self.pod_log_stream_kwargs: dict = {}
        self.pod_log_closed = False
        self.sent_bodies: dict[str, list] = {}

    def record_body(self, name: str, body) -> None:
        self.sent_bodies.setdefault(name, []).append(body)

    def maybe_raise(self, method: str) -> None:
        status = self.errors.get(method)
        if status is not None:
            raise ApiError(status)


def build(state: State):
    class _Core:
        def create_namespaced_persistent_volume_claim(self, namespace,
                                                      manifest):
            state.maybe_raise("create_pvc")
            state.record_body("create_pvc", manifest)
            meta = manifest["metadata"]
            spec = manifest["spec"]
            return pvc_object(
                name=meta["name"], namespace=namespace,
                labels=meta.get("labels", {}),
                annotations=meta.get("annotations", {}),
                size=spec["resources"]["requests"]["storage"])

        def create_namespaced_pod(self, namespace, manifest):
            state.maybe_raise("create_pod")
            state.record_body("create_pod", manifest)

        def create_namespaced_config_map(self, namespace, manifest):
            state.maybe_raise("create_config_map")
            state.record_body("create_config_map", manifest)
            meta = manifest["metadata"]
            return config_map_object(
                name=meta["name"], namespace=namespace,
                data=manifest.get("data", {}),
                labels=meta.get("labels", {}))

        def replace_namespaced_config_map(self, name, namespace, manifest):
            state.maybe_raise("replace_config_map")
            state.record_body("replace_config_map", manifest)
            return config_map_object(
                name=name, namespace=namespace,
                data=manifest.get("data", {}),
                labels=manifest["metadata"].get("labels", {}))

        def create_namespaced_secret(self, namespace, manifest):
            state.maybe_raise("create_secret")
            state.record_body("create_secret", manifest)

        def create_namespaced_service(self, namespace, manifest):
            state.maybe_raise("create_service")
            state.record_body("create_service", manifest)

        def replace_namespaced_service(self, name, namespace, manifest):
            state.maybe_raise("replace_service")
            state.record_body("replace_service", manifest)

        def read_namespaced_persistent_volume_claim(self, name, namespace):
            state.maybe_raise("get_pvc")
            return state.pvcs[name]

        def list_namespaced_persistent_volume_claim(self, namespace,
                                                    label_selector=None):
            state.maybe_raise("list_pvcs")
            state.calls.append(("list_pvcs", label_selector))
            return types.SimpleNamespace(items=list(state.pvcs.values()))

        def patch_namespaced_persistent_volume_claim(self, name, namespace,
                                                     body):
            state.maybe_raise("patch_pvc")
            state.patch_bodies.append((name, body))
            obj = state.pvcs[name]
            annotations = dict(obj.metadata.annotations)
            annotations.update(body.get("metadata", {}).get("annotations", {}))
            obj.metadata.annotations = annotations
            return obj

        def delete_namespaced_persistent_volume_claim(self, name, namespace):
            state.maybe_raise("delete_pvc")
            state.pvcs.pop(name, None)

        def read_namespaced_config_map(self, name, namespace):
            state.maybe_raise("get_config_map")
            return state.config_maps[name]

        def patch_namespaced_config_map(self, name, namespace, body):
            state.maybe_raise("patch_config_map")
            state.patch_bodies.append((name, body))
            return state.config_maps[name]

        def delete_namespaced_config_map(self, name, namespace, body=None):
            state.maybe_raise("delete_config_map")
            state.delete_bodies.append((name, body))
            state.config_maps.pop(name, None)

        def delete_namespaced_pod(self, name, namespace):
            state.maybe_raise("delete_pod")

        def delete_namespaced_secret(self, name, namespace):
            state.maybe_raise("delete_secret")

        def read_namespaced_pod(self, name, namespace):
            state.maybe_raise("get_pod")
            return state.pods.get(name)

        def read_namespaced_pod_log(self, name, namespace, **kwargs):
            state.maybe_raise("read_pod_log")
            state.pod_log_kwargs = dict(kwargs)
            return _PodLogResponse(state, state.pod_log_chunks)

        def connect_get_namespaced_pod_exec(self, *args, **kwargs):
            return None

        def delete_namespaced_service(self, name, namespace):
            state.maybe_raise("delete_service")

    class _Batch:
        def create_namespaced_job(self, namespace, manifest):
            state.maybe_raise("create_job")
            state.record_body("create_job", manifest)

        def delete_namespaced_job(self, name, namespace, body=None):
            state.maybe_raise("delete_job")

    class _Apps:
        def create_namespaced_deployment(self, namespace, manifest):
            state.maybe_raise("create_deployment")
            state.record_body("create_deployment", manifest)

        def replace_namespaced_deployment(self, name, namespace, manifest):
            state.maybe_raise("replace_deployment")
            state.record_body("replace_deployment", manifest)

        def delete_namespaced_deployment(self, name, namespace):
            state.maybe_raise("delete_deployment")

    class _Networking:
        def create_namespaced_network_policy(self, namespace, manifest):
            state.maybe_raise("create_network_policy")
            state.record_body("create_network_policy", manifest)

        def replace_namespaced_network_policy(self, name, namespace,
                                              manifest):
            state.maybe_raise("replace_network_policy")
            state.record_body("replace_network_policy", manifest)

        def list_namespaced_network_policy(self, namespace,
                                           label_selector=None):
            state.maybe_raise("list_network_policies")
            return types.SimpleNamespace(items=[])

        def delete_namespaced_network_policy(self, name, namespace):
            state.maybe_raise("delete_network_policy")

    class _Coordination:
        def create_namespaced_lease(self, namespace, manifest):
            state.maybe_raise("create_lease")
            state.record_body("create_lease", manifest)
            return lease_object(
                name=manifest["metadata"]["name"],
                annotations=manifest["metadata"].get("annotations", {}))

        def read_namespaced_lease(self, name, namespace):
            state.maybe_raise("get_lease")
            return state.leases[name]

        def replace_namespaced_lease(self, name, namespace, manifest):
            state.maybe_raise("update_lease")
            state.record_body("replace_lease", manifest)
            return lease_object(
                name=name,
                annotations=manifest["metadata"].get("annotations", {}))

        def delete_namespaced_lease(self, name, namespace, body=None):
            state.maybe_raise("delete_lease")
            state.delete_bodies.append((name, body))

        def list_namespaced_lease(self, namespace, label_selector=None):
            state.maybe_raise("list_leases")
            return types.SimpleNamespace(items=list(state.leases.values()))

    class _Version:
        def get_code(self):
            return types.SimpleNamespace(git_version="v1.36.0")

    class _Preconditions:
        def __init__(self, resource_version=None):
            self.resource_version = resource_version

    class _DeleteOptions:
        def __init__(self, propagation_policy=None, preconditions=None):
            self.propagation_policy = propagation_policy
            self.preconditions = preconditions

    class _ResourceAttributes:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class _SelfSubjectAccessReviewSpec:
        def __init__(self, resource_attributes=None):
            self.resource_attributes = resource_attributes

    class _SelfSubjectAccessReview:
        def __init__(self, spec=None):
            self.spec = spec

    class _Auth:
        def create_self_subject_access_review(self, body):
            state.access_reviews.append(body)
            return types.SimpleNamespace(
                status=types.SimpleNamespace(allowed=True, reason="ok"))

    module = types.SimpleNamespace(
        CoreV1Api=_Core, BatchV1Api=_Batch, NetworkingV1Api=_Networking,
        AppsV1Api=_Apps,
        CoordinationV1Api=_Coordination, AuthorizationV1Api=_Auth,
        StorageV1Api=type("_Storage", (), {}),
        VersionApi=_Version, V1Preconditions=_Preconditions,
        V1DeleteOptions=_DeleteOptions,
        V1SelfSubjectAccessReview=_SelfSubjectAccessReview,
        V1SelfSubjectAccessReviewSpec=_SelfSubjectAccessReviewSpec,
        V1ResourceAttributes=_ResourceAttributes)
    return module
