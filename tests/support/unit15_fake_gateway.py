"""In-memory ClusterGateway for unit-15 tests.

This is a test asset: production code never imports it. It models PVCs, Jobs,
pods, pod logs, exec streams, NetworkPolicies, Services, Deployments,
ConfigMaps, Secrets, and Leases. Jobs actually run their shell command in a
background thread so the conformance seam can exercise real execution facts
without a cluster.
"""

from __future__ import annotations

import hashlib
import subprocess
import threading
import time

from fabriek.plugin import BackendExecutionError, BackendTimeoutError
from fabriek_kubernetes.errors import LeaseConflictError, ReferenceConflictError
from fabriek_kubernetes.cluster.gateway import (
    ConfigMapState,
    ContainerStatus,
    DeploymentStatus,
    JobState,
    LeaseState,
    NamespaceFacts,
    PermissionResult,
    PvcState,
    PodState,
    ResourceState,
)


def _locked(method):
    """Serialize a gateway method against the heartbeat threads."""

    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    wrapper.__name__ = getattr(method, "__name__", "locked")
    return wrapper


def _matches(labels: dict, selector: str) -> bool:
    if not selector:
        return True
    for term in selector.split(","):
        if not term:
            continue
        if "=" in term:
            key, _, value = term.partition("=")
            if labels.get(key) != value:
                return False
        elif term not in labels:
            return False
    return True


class _FakeJob:
    def __init__(self, name, namespace, command, labels, deadline):
        self.name = name
        self.namespace = namespace
        self.command = command
        self.labels = labels
        self.deadline = deadline
        self.process: subprocess.Popen | None = None
        self.lines: list[str] = []
        self.output = ""
        self.exit_code: int | None = None
        self.running = True
        self.finished = False
        self.timed_out = False
        self.started = time.monotonic()
        self.pod_name = f"{name}-pod"
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        try:
            self.process = subprocess.Popen(
                ["/bin/sh", "-c", self.command],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                bufsize=1)
            limit = self.started + float(self.deadline)
            while True:
                line = self.process.stdout.readline()
                if line:
                    self.lines.append(line.rstrip("\n"))
                    continue
                if self.process.poll() is not None:
                    break
                if time.monotonic() > limit:
                    self.process.kill()
                    self.timed_out = True
                    break
                time.sleep(0.005)
            returncode = self.process.wait()
            self.exit_code = 124 if self.timed_out else returncode
            self.output = "\n".join(self.lines)
        except Exception as exc:  # pragma: no cover - defensive
            self.output = f"fake-gateway error: {exc}"
            self.exit_code = 1
        finally:
            self.finished = True
            self.running = False

    def terminate(self):
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.terminate()
            except Exception:
                pass


EMPTY_TAR = b"\x00" * 1024


def gnu_export_tar(files: dict[str, bytes | str] | None = None,
                   dirs: tuple[str, ...] = (),
                   symlinks: dict[str, str] | None = None,
                   fifos: tuple[str, ...] = (),
                   devices: tuple[str, ...] = ()) -> bytes:
    """Build a GNU-shaped capture: a ``./`` root, ``./`` names, dir slashes."""
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w",
                      format=tarfile.GNU_FORMAT) as tar:
        root = tarfile.TarInfo(".")
        root.type = tarfile.DIRTYPE
        root.mode = 0o755
        tar.addfile(root)
        for name in dirs:
            info = tarfile.TarInfo(name if name.endswith("/") else name + "/")
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            tar.addfile(info)
        for name, content in (files or {}).items():
            data = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(name if name.startswith("./") else "./" + name)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
        for name, target in (symlinks or {}).items():
            info = tarfile.TarInfo(name if name.startswith("./") else "./" + name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            info.mode = 0o777
            tar.addfile(info)
        for name in fifos:
            info = tarfile.TarInfo(name if name.startswith("./") else "./" + name)
            info.type = tarfile.FIFOTYPE
            info.mode = 0o644
            tar.addfile(info)
        for name in devices:
            info = tarfile.TarInfo(name if name.startswith("./") else "./" + name)
            info.type = tarfile.CHRTYPE
            info.devmajor = 1
            info.devminor = 3
            info.mode = 0o600
            tar.addfile(info)
    return buffer.getvalue()


class FakeClusterGateway:
    def __init__(self, export_archive: bytes | None = None) -> None:
        self.pvcs: dict[str, PvcState] = {}
        self.jobs: dict[str, _FakeJob] = {}
        self.job_manifests: dict[str, dict] = {}
        self.pods: dict[str, PodState] = {}
        self.pod_labels: dict[str, dict] = {}
        self.secrets: dict[str, dict] = {}
        self.network_policies: dict[str, dict] = {}
        self.config_maps: dict[str, ConfigMapState] = {}
        self.services: dict[str, dict] = {}
        self.deployments: dict[str, dict] = {}
        self.deployment_statuses: dict[str, DeploymentStatus] = {}
        self.leases: dict[str, dict] = {}
        self.permission_checks: list = []
        self.denied_permissions: set[tuple[str, str]] = set()
        self.export_archive = (EMPTY_TAR if export_archive is None
                               else export_archive)
        self.seeded = b""
        self.exec_binary: bool | None = None
        self.stdin_closed = False
        self.exec_returncode: int | None = 0
        self.exec_stderr = ""
        self.pod_pending_polls = 0
        self._pod_pending: dict[str, int] = {}
        self.pod_container: dict[str, str] = {}
        self.storage_class_expandable = True
        self.calls: list[tuple[str, tuple]] = []
        self.namespace = "fabriek"
        self._lock = threading.RLock()

    def _record(self, name, *args):
        self.calls.append((name, args))

    def called(self, name: str) -> bool:
        return any(call == name for call, _ in self.calls)

    # namespace and discovery
    def server_version(self) -> str:
        return "v1.36.0-fake"

    def cluster_identity(self) -> str:
        return hashlib.sha256(
            f"fake|{self.namespace}".encode("utf-8")).hexdigest()[:16]

    def storage_class_allows_expansion(self, name: str) -> bool | None:
        return self.storage_class_expandable

    def namespace_facts(self, namespace: str) -> NamespaceFacts:
        return NamespaceFacts(name=namespace, labels={
            "pod-security.kubernetes.io/enforce": "restricted",
        }, psa_enforced="restricted")

    def check_permissions(self, checks):
        self.permission_checks.extend(checks)
        return tuple(
            PermissionResult(
                check, (check.verb, check.resource)
                not in self.denied_permissions, "fake")
            for check in checks)

    # pvc
    def create_pvc(self, manifest):
        name = manifest["metadata"]["name"]
        spec = manifest["spec"]
        meta = manifest["metadata"]
        state = PvcState(
            name=name, namespace=meta["namespace"],
            requested_size=spec["resources"]["requests"]["storage"],
            bound_size=spec["resources"]["requests"]["storage"],
            phase="Bound", storage_class=spec.get("storageClassName", ""),
            uid=f"uid-{name}", labels=dict(meta.get("labels", {})),
            annotations=dict(meta.get("annotations", {})))
        self.pvcs[name] = state
        self._record("create_pvc", name)
        return state

    def list_pvcs(self, namespace, selector):
        return tuple(state for state in self.pvcs.values()
                     if _matches(dict(state.labels), selector))

    def patch_pvc_metadata(self, name, namespace, annotations,
                           resource_version=None):
        state = self.pvcs[name]
        updated = PvcState(
            name=state.name, namespace=state.namespace,
            requested_size=state.requested_size, bound_size=state.bound_size,
            phase=state.phase, storage_class=state.storage_class,
            uid=state.uid, labels=dict(state.labels),
            annotations={**dict(state.annotations), **dict(annotations)})
        self.pvcs[name] = updated
        self._record("patch_pvc_metadata", name)
        return updated

    def get_pvc(self, name, namespace):
        return self.pvcs.get(name)

    def patch_pvc_size(self, name, namespace, size):
        state = self.pvcs[name]
        updated = PvcState(name=state.name, namespace=state.namespace,
                           requested_size=size, bound_size=size,
                           phase="Bound", storage_class=state.storage_class,
                           uid=state.uid, labels=dict(state.labels),
                           annotations=dict(state.annotations))
        self.pvcs[name] = updated
        return updated

    def delete_pvc(self, name, namespace):
        self.pvcs.pop(name, None)
        self._record("delete_pvc", name)

    # jobs
    def create_job(self, manifest):
        name = manifest["metadata"]["name"]
        container = manifest["spec"]["template"]["spec"]["containers"][0]
        command = container.get("args", ["-c", ""])[-1]
        labels = dict(manifest["spec"]["template"]["metadata"]["labels"])
        deadline = manifest["spec"].get("activeDeadlineSeconds", 60)
        job = _FakeJob(name, manifest["metadata"]["namespace"], command,
                       labels, min(float(deadline), 60.0))
        self.jobs[name] = job
        self.job_manifests[name] = manifest
        self.pods[job.pod_name] = PodState(
            name=job.pod_name, namespace=job.namespace, phase="Running")
        self._record("create_job", name, command)

    @_locked
    def get_job(self, name, namespace):
        job = self.jobs.get(name)
        if job is None:
            return None
        if job.running:
            return JobState(name=name, namespace=namespace, active=True,
                            pod_name=job.pod_name,
                            labels=dict(job.labels))
        succeeded = 1 if job.exit_code == 0 else 0
        failed = 0 if job.exit_code == 0 else 1
        return JobState(name=name, namespace=namespace, active=False,
                        succeeded=succeeded, failed=failed,
                        pod_name=job.pod_name, labels=dict(job.labels))

    @_locked
    def list_jobs(self, namespace, selector):
        out = []
        for job in self.jobs.values():
            if _matches(job.labels, selector):
                state = self.get_job(job.name, job.namespace)
                if state:
                    out.append(state)
        return tuple(out)

    @_locked
    def delete_job(self, name, namespace, *, propagation="Foreground"):
        job = self.jobs.pop(name, None)
        if job is not None:
            job.terminate()
            self.pods.pop(job.pod_name, None)
        self._record("delete_job", name)

    def create_pod(self, manifest):
        name = manifest["metadata"]["name"]
        labels = dict(manifest["metadata"].get("labels", {}))
        spec = manifest.get("spec", {})
        containers = spec.get("containers", [{}])
        container = containers[0].get("name", "transfer")
        self.pod_container[name] = container
        self._pod_pending[name] = self.pod_pending_polls
        phase = "Running" if self.pod_pending_polls == 0 else "Pending"
        statuses = ()
        if phase == "Running":
            statuses = (ContainerStatus(name=container, running=True),)
        self.pods[name] = PodState(
            name=name, namespace=manifest["metadata"]["namespace"],
            phase=phase, container_statuses=statuses)
        self.pod_labels[name] = labels
        self._record("create_pod", name)

    def get_pod(self, name, namespace):
        job = next((j for j in self.jobs.values() if j.pod_name == name), None)
        if job is not None and not job.running:
            return PodState(
                name=name, namespace=namespace, phase="Succeeded"
                if job.exit_code == 0 else "Failed",
                container_statuses=(ContainerStatus(
                    name="step", exit_code=job.exit_code,
                    reason=None if job.exit_code == 0 else "Error"),))
        state = self.pods.get(name)
        if state is None:
            return None
        pending = self._pod_pending.get(name)
        if pending is None:
            return state
        container = self.pod_container.get(name, "transfer")
        if pending > 0:
            self._pod_pending[name] = pending - 1
            return PodState(name=name, namespace=namespace, phase="Pending",
                            container_statuses=(ContainerStatus(
                                name=container, running=False),))
        state = PodState(name=name, namespace=namespace, phase="Running",
                         container_statuses=(ContainerStatus(
                             name=container, running=True),))
        self.pods[name] = state
        return state

    def wait_for_container_started(self, pod, namespace, *, container,
                                   timeout):
        deadline = time.monotonic() + float(timeout)
        self._record("wait_for_container_started", pod)
        while True:
            state = self.get_pod(pod, namespace)
            if state is not None:
                for status in state.container_statuses:
                    if status.name == container and status.running:
                        return
                if state.phase in ("Failed", "Succeeded"):
                    raise BackendExecutionError(
                        f"pod {pod} was {state.phase}")
            if time.monotonic() >= deadline:
                raise BackendTimeoutError(
                    f"pod {pod} did not start within {timeout}s")
            time.sleep(0.001)

    @_locked
    def list_pods(self, namespace, selector):
        out = []
        for name, state in self.pods.items():
            labels = dict(self.pod_labels.get(name, {}))
            job = next((j for j in self.jobs.values()
                        if j.pod_name == name), None)
            if job is not None:
                labels = job.labels
            if _matches(labels, selector):
                out.append(self.get_pod(name, namespace) or state)
        return tuple(out)

    @_locked
    def delete_pod(self, name, namespace):
        self.pods.pop(name, None)
        self.pod_labels.pop(name, None)
        self._record("delete_pod", name)

    def read_pod_log(self, name, namespace, *, container=None, follow=True,
                     tail_lines=None):
        job = next((j for j in self.jobs.values() if j.pod_name == name), None)
        if job is None:
            return iter(())
        return _follow(job, follow)

    def exec_stream(self, pod, namespace, *, container, command, stdin=None,
                    stdout=None, timeout=60, binary=True):
        self._record("exec_stream", pod, tuple(command))
        self.exec_binary = binary
        self.stdin_closed = stdin is not None
        if stdin is not None:
            data = stdin.read()
            if isinstance(data, str):
                data = data.encode()
            self.seeded += data
        if self.exec_returncode not in (0, None):
            raise BackendExecutionError(
                self.exec_stderr or f"transfer exited {self.exec_returncode}")
        if self.exec_returncode is None:
            raise BackendExecutionError("transfer ended without an exit code")
        if stdout is not None and "tar" in command:
            stdout.write(self.export_archive)
        return 0

    # policy and support resources
    def apply_network_policy(self, manifest):
        self.network_policies[manifest["metadata"]["name"]] = manifest
        self._record("apply_network_policy", manifest["metadata"]["name"])

    def list_network_policies(self, namespace, selector):
        out = []
        for name, manifest in self.network_policies.items():
            labels = dict(manifest.get("metadata", {}).get("labels", {}))
            if _matches(labels, selector):
                out.append(ResourceState(kind="NetworkPolicy", name=name,
                                         labels=labels))
        return tuple(out)

    def delete_network_policy(self, name, namespace):
        self.network_policies.pop(name, None)
        self._record("delete_network_policy", name)

    @_locked
    def apply_config_map(self, manifest):
        meta = manifest["metadata"]
        self.config_maps[meta["name"]] = ConfigMapState(
            name=meta["name"], resource_version="1",
            data=dict(manifest.get("data", {})),
            labels=dict(meta.get("labels", {})))

    @_locked
    def get_config_map(self, name, namespace):
        return self.config_maps.get(name)

    @_locked
    def patch_config_map(self, name, namespace, patch, resource_version):
        state = self.config_maps[name]
        if resource_version is not None and \
                state.resource_version != resource_version:
            raise ReferenceConflictError("configmap resourceVersion conflict")
        data = dict(state.data)
        data.update(patch.get("data", {}))
        updated = ConfigMapState(
            name=name, resource_version=str(int(state.resource_version) + 1),
            data=data, labels=state.labels)
        self.config_maps[name] = updated
        return updated

    @_locked
    def delete_config_map(self, name, namespace, resource_version=None):
        self.config_maps.pop(name, None)

    def list_config_maps(self, namespace, selector):
        return tuple(cm for cm in self.config_maps.values()
                     if _matches(dict(cm.labels), selector))

    def apply_service(self, manifest):
        self.services[manifest["metadata"]["name"]] = manifest

    def delete_service(self, name, namespace):
        self.services.pop(name, None)
        self._record("delete_service", name)

    def list_services(self, namespace, selector):
        out = []
        for name, manifest in self.services.items():
            labels = dict(manifest.get("metadata", {}).get("labels", {}))
            if _matches(labels, selector):
                out.append(ResourceState(kind="Service", name=name,
                                         labels=labels))
        return tuple(out)

    def apply_deployment(self, manifest):
        name = manifest["metadata"]["name"]
        self.deployments[name] = manifest
        self.deployment_statuses[name] = DeploymentStatus(
            generation=1, observed_generation=1, ready_replicas=1,
            available_replicas=1, updated_replicas=1)

    def get_deployment_status(self, namespace, name):
        return self.deployment_statuses.get(name)

    def set_deployment_status(self, name, **fields):
        self.deployment_statuses[name] = DeploymentStatus(**fields)

    def list_deployments(self, namespace, selector):
        out = []
        for name, manifest in self.deployments.items():
            labels = dict(manifest.get("metadata", {}).get("labels", {}))
            if _matches(labels, selector):
                out.append(ResourceState(kind="Deployment", name=name,
                                         labels=labels))
        return tuple(out)

    def delete_deployment(self, name, namespace):
        self.deployments.pop(name, None)

    def create_secret(self, manifest):
        self.secrets[manifest["metadata"]["name"]] = manifest
        self._record("create_secret", manifest["metadata"]["name"])

    @_locked
    def list_secrets(self, namespace, selector):
        out = []
        for name, manifest in self.secrets.items():
            labels = dict(manifest.get("metadata", {}).get("labels", {}))
            if _matches(labels, selector):
                out.append(ResourceState(kind="Secret", name=name,
                                         labels=labels))
        return tuple(out)

    @_locked
    def delete_secret(self, name, namespace):
        self.secrets.pop(name, None)
        self._record("delete_secret", name)

    # leases
    @_locked
    def create_lease(self, manifest):
        name = manifest["metadata"]["name"]
        if name in self.leases:
            raise LeaseConflictError("lease already exists")
        spec = manifest["spec"]
        state = LeaseState(
            name=name, resource_version="1",
            holder_identity=spec.get("holderIdentity", ""),
            renew_time=str(spec.get("renewTime", "")),
            lease_duration_seconds=int(spec.get("leaseDurationSeconds", 0)),
            labels=dict(manifest["metadata"].get("labels", {})),
            annotations=dict(manifest["metadata"].get("annotations", {})))
        self.leases[name] = {"state": state, "manifest": manifest}
        self._record("create_lease", name)
        return state

    @_locked
    def get_lease(self, name, namespace):
        entry = self.leases.get(name)
        return entry["state"] if entry else None

    @_locked
    def update_lease(self, name, namespace, manifest, resource_version):
        entry = self.leases.get(name)
        if entry is None or entry["state"].resource_version != resource_version:
            raise LeaseConflictError("lease resourceVersion conflict")
        spec = manifest["spec"]
        state = LeaseState(
            name=name,
            resource_version=str(int(resource_version) + 1),
            holder_identity=spec.get("holderIdentity", ""),
            renew_time=str(spec.get("renewTime", "")),
            lease_duration_seconds=int(spec.get("leaseDurationSeconds", 0)),
            labels=dict(manifest["metadata"].get("labels", {})),
            annotations=dict(manifest["metadata"].get("annotations", {})))
        self.leases[name] = {"state": state, "manifest": manifest}
        return state

    @_locked
    def delete_lease(self, name, namespace, resource_version):
        entry = self.leases.get(name)
        if entry and entry["state"].resource_version == resource_version:
            self.leases.pop(name, None)

    def list_leases(self, namespace, selector):
        return tuple(entry["state"] for entry in self.leases.values()
                     if _matches(dict(entry["state"].labels), selector))

    def list_by_role(self, namespace, selector, role):
        out = []
        if role in ("step", "provision", "transfer", "job"):
            for name in self.pods:
                labels = dict(self.pod_labels.get(name, {}))
                job = next((j for j in self.jobs.values()
                            if j.pod_name == name), None)
                if job is not None:
                    labels = job.labels
                if _matches(labels, selector):
                    out.append(ResourceState(kind="Pod", name=name,
                                             labels=labels))
        if role in ("step", "provision", "job"):
            for job in self.jobs.values():
                if _matches(job.labels, selector):
                    out.append(ResourceState(kind="Job", name=job.name,
                                             labels=dict(job.labels)))
        if role in ("secret", "step", "provision"):
            out.extend(self.list_secrets(namespace, selector))
        return tuple(out)


def _follow(job, follow: bool):
    index = 0
    while True:
        while index < len(job.lines):
            yield job.lines[index]
            index += 1
        if not follow or job.finished:
            break
        time.sleep(0.005)
