"""In-memory ClusterGateway for unit-15 tests.

This is a test-only double of the plugin's external cluster boundary. It models
PVCs, Jobs, pods, logs, exec tar streams, NetworkPolicies, Deployments,
Services, ConfigMaps, and Secrets so the production session, Job runner,
transfer, and cleanup paths run unchanged.
"""

from __future__ import annotations

import io
import tarfile
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import BinaryIO

from fabriek_kubernetes.cluster.gateway import (
    ContainerStatus,
    JobState,
    NamespaceFacts,
    PermissionResult,
    PodState,
    PvcState,
    ResourceState,
)


def _labels(manifest: Mapping[str, object]) -> dict[str, str]:
    return dict(manifest.get("metadata", {}).get("labels", {}))


def _matches(selector: str, labels: Mapping[str, str]) -> bool:
    if not selector:
        return True
    for clause in selector.split(","):
        key, _, value = clause.partition("=")
        if labels.get(key) != value:
            return False
    return True


@dataclass
class FakeJob:
    name: str
    namespace: str
    command: str
    role: str
    labels: dict[str, str]
    pod_name: str
    outcome: str = "succeeded"  # succeeded | failed | pending
    deleted: bool = False
    active: bool = False
    log_lines: list[str] = field(default_factory=list)
    pod_ready: bool = True
    secret_name: str | None = None


class FakeClusterGateway:
    def __init__(self) -> None:
        self.jobs: dict[tuple[str, str], FakeJob] = {}
        self.pvcs: dict[tuple[str, str], PvcState] = {}
        self.pods: dict[tuple[str, str], PodState] = {}
        self.secrets: dict[tuple[str, str], dict[str, str]] = {}
        self.network_policies: dict[tuple[str, str], dict[str, str]] = {}
        self.network_policy_manifests: dict[
            tuple[str, str], dict[str, object]] = {}
        self.deployments: dict[str, dict[str, object]] = {}
        self.services: dict[str, dict[str, object]] = {}
        self.config_maps: dict[str, dict[str, object]] = {}
        self.volume: dict[str, bytes] = {}
        self.namespace_labels = {"pod-security.kubernetes.io/enforce": "restricted"}
        self.deleted: list[str] = []
        self.deployment_ready_names: set[str] = set()
        self.request_timeout: float | None = None
        self.delete_timeouts: dict[str, float | None] = {}
        self.fail_deletes: set[str] = set()
        self.drop_proxy_pods_on_deployment_delete = False
        self.pod_delete_grace = 0.0
        self.terminal_override: dict[str, str] = {}
        self._pod_removal_at: dict[tuple[str, str], float] = {}
        self._pod_labels_cache: dict[tuple[str, str], dict[str, str]] = {}

    def _maybe_fail(self, kind: str, name: str) -> None:
        if f"{kind}:{name}" in self.fail_deletes:
            raise RuntimeError(f"{kind} delete denied for {name}")

    # namespace and discovery
    def server_version(self) -> str:
        return "v1.36.0"

    def namespace_facts(self, namespace: str) -> NamespaceFacts:
        return NamespaceFacts(name=namespace, labels=dict(self.namespace_labels),
                              psa_enforced=self.namespace_labels.get(
                                  "pod-security.kubernetes.io/enforce"))

    def check_permissions(self, checks: Sequence) -> tuple[PermissionResult, ...]:
        return tuple(PermissionResult(check=check, allowed=True,
                                      reason="allowed") for check in checks)

    # persistent volume claims
    def create_pvc(self, manifest: Mapping[str, object]) -> PvcState:
        meta = manifest["metadata"]
        spec = manifest["spec"]
        size = spec["resources"]["requests"]["storage"]
        state = PvcState(name=meta["name"], namespace=meta["namespace"],
                         requested_size=size, bound_size=size, phase="Bound",
                         storage_class=spec.get("storageClassName", ""))
        self.pvcs[(state.namespace, state.name)] = state
        return state

    def get_pvc(self, name: str, namespace: str) -> PvcState | None:
        return self.pvcs.get((namespace, name))

    def delete_pvc(self, name: str, namespace: str, *,
                   timeout: float | None = None) -> None:
        self.delete_timeouts[f"pvc:{name}"] = timeout
        self._maybe_fail("pvc", name)
        self.pvcs.pop((namespace, name), None)
        self.deleted.append(f"pvc:{name}")

    def patch_pvc_size(self, name: str, namespace: str, size: str) -> PvcState:
        state = self.pvcs.get((namespace, name))
        if state is None:
            raise KeyError(name)
        patched = PvcState(name=state.name, namespace=state.namespace,
                           requested_size=size, bound_size=size,
                           phase=state.phase, storage_class=state.storage_class)
        self.pvcs[(namespace, name)] = patched
        return patched

    # jobs and pods
    def create_job(self, manifest: Mapping[str, object]) -> None:
        meta = manifest["metadata"]
        container = manifest["spec"]["template"]["spec"]["containers"][0]
        command = container.get("args", [""])[0]
        labels = _labels(manifest)
        pod_name = meta["name"] + "-pod"
        if "sleep" in command:
            outcome = "pending"
        elif "false" in command:
            outcome = "failed"
        else:
            outcome = "succeeded"
        secret_ref = None
        env_from = container.get("envFrom") or []
        if env_from:
            secret_ref = env_from[0].get("secretRef", {}).get("name")
        job = FakeJob(name=meta["name"], namespace=meta["namespace"],
                      command=command, role=container["name"], labels=labels,
                      pod_name=pod_name, outcome=outcome,
                      active=outcome == "pending",
                      log_lines=["conformance-ok"] if outcome == "succeeded"
                      and "printf" in command else [command],
                      secret_name=secret_ref)
        self.jobs[(meta["namespace"], meta["name"])] = job
        pod_labels = dict(labels)
        pod_labels["job-name"] = meta["name"]
        self.pods[(meta["namespace"], pod_name)] = PodState(
            name=pod_name, namespace=meta["namespace"],
            phase="Running" if outcome == "pending" else "Succeeded",
            ready=True)
        self._pod_labels_cache[(meta["namespace"], pod_name)] = pod_labels

    def get_job(self, name: str, namespace: str) -> JobState | None:
        job = self.jobs.get((namespace, name))
        if job is None or job.deleted:
            return None
        outcome = self.terminal_override.get(name, job.outcome)
        succeeded = 1 if outcome == "succeeded" else 0
        failed = 1 if outcome == "failed" else 0
        conditions = ()
        if outcome == "succeeded":
            conditions = (("Complete", ""),)
        elif outcome == "failed":
            conditions = (("Failed", ""),)
        pod_present = (namespace, job.pod_name) in self.pods
        return JobState(name=name, namespace=namespace, active=job.active,
                        succeeded=succeeded, failed=failed,
                        pod_name=job.pod_name if pod_present else None,
                        conditions=conditions)

    def list_jobs(self, namespace: str, selector: str) -> tuple[JobState, ...]:
        states = []
        for (ns, _name), job in self.jobs.items():
            if ns != namespace or job.deleted:
                continue
            if not _matches(selector, job.labels):
                continue
            state = self.get_job(job.name, namespace)
            if state is not None:
                states.append(state)
        return tuple(states)

    def delete_job(self, name: str, namespace: str, *,
                   propagation: str = "Foreground",
                   timeout: float | None = None) -> None:
        self.delete_timeouts[f"job:{name}"] = timeout
        self._maybe_fail("job", name)
        job = self.jobs.get((namespace, name))
        if job is not None:
            job.deleted = True
            job.active = False
            self.pods.pop((namespace, job.pod_name), None)
            self._pod_labels_cache.pop((namespace, job.pod_name), None)
        self.deleted.append(f"job:{name}")
        self.wait_for_pods_gone(namespace, name, timeout=timeout)

    def wait_for_pods_gone(self, namespace: str, job_name: str, *,
                           timeout: float | None = None) -> None:
        deadline = time.monotonic() + (5.0 if timeout is None
                                       else max(timeout, 0.0))
        while time.monotonic() < deadline:
            remaining = [
                name for (ns, name), labels in self._pod_labels_cache.items()
                if ns == namespace and labels.get("job-name") == job_name
            ]
            if not remaining:
                return
            for name in remaining:
                self.pods.pop((namespace, name), None)
                self._pod_labels_cache.pop((namespace, name), None)
            time.sleep(0.01)

    def create_pod(self, manifest: Mapping[str, object]) -> None:
        meta = manifest["metadata"]
        labels = _labels(manifest)
        self.pods[(meta["namespace"], meta["name"])] = PodState(
            name=meta["name"], namespace=meta["namespace"], phase="Running",
            ready=True)
        self._pod_labels_cache[(meta["namespace"], meta["name"])] = labels


    def drop_pod(self, name: str, namespace: str) -> None:
        """Remove a pod's visible state without recording a deletion."""
        self.pods.pop((namespace, name), None)
        self._pod_labels_cache.pop((namespace, name), None)

    def set_pod_not_ready(self, name: str, namespace: str) -> None:
        pod = self.pods.get((namespace, name))
        if pod is not None:
            self.pods[(namespace, name)] = PodState(
                name=pod.name, namespace=pod.namespace, phase="Pending",
                container_statuses=pod.container_statuses, ready=False)

    def get_pod(self, name: str, namespace: str) -> PodState | None:
        return self.pods.get((namespace, name))

    def _pod_labels(self, name: str, namespace: str) -> dict[str, str]:
        cached = self._pod_labels_cache.get((namespace, name))
        if cached is not None:
            return cached
        for job in self.jobs.values():
            if job.pod_name == name and job.namespace == namespace:
                return job.labels
        return {"fabriek.io/role": "transfer"}

    def list_pods(self, namespace: str, selector: str, *,
                  timeout: float | None = None) -> tuple[PodState, ...]:
        self.delete_timeouts[f"list_pods:{selector}"] = timeout
        self._expire_pending_pod_removals()
        result = []
        for (ns, name), pod in self.pods.items():
            if ns != namespace:
                continue
            if _matches(selector, self._pod_labels(name, namespace)):
                result.append(pod)
        return tuple(result)

    def _expire_pending_pod_removals(self) -> None:
        now = time.monotonic()
        expired = [key for key, at in self._pod_removal_at.items()
                   if at <= now]
        for key in expired:
            self._pod_removal_at.pop(key, None)
            self.pods.pop(key, None)
            self._pod_labels_cache.pop(key, None)

    def delete_pod(self, name: str, namespace: str, *,
                   timeout: float | None = None) -> None:
        self.delete_timeouts[f"pod:{name}"] = timeout
        self._maybe_fail("pod", name)
        if (namespace, name) not in self.pods:
            return
        if self.pod_delete_grace > 0:
            self._pod_removal_at[(namespace, name)] = (
                time.monotonic() + self.pod_delete_grace)
            return
        self.pods.pop((namespace, name), None)
        self._pod_labels_cache.pop((namespace, name), None)
        self.deleted.append(f"pod:{name}")

    # logs and streams
    def read_pod_log(self, name: str, namespace: str, *,
                     container: str | None = None, follow: bool = True,
                     tail_lines: int | None = None) -> Iterator[str]:
        for job in self.jobs.values():
            if job.pod_name == name and job.namespace == namespace:
                yield from job.log_lines
                return

    def exec_stream(self, pod: str, namespace: str, *, container: str,
                    command: Sequence[str], stdin: BinaryIO | None = None,
                    stdout: BinaryIO | None = None,
                    stderr: BinaryIO | None = None, timeout: float) -> int:
        self.last_exec = {"pod": pod, "command": list(command),
                          "timeout": timeout}
        command = [part for part in command if not part.startswith("--exclude=")]
        command = [part for part in command if part != "tar"]
        if "-x" in command:
            raw = stdin.read() if stdin is not None else b""
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r") as tar:
                for member in tar.getmembers():
                    if not member.isfile():
                        continue
                    handle = tar.extractfile(member)
                    if handle is not None:
                        rel = member.name[2:] if member.name.startswith("./") else member.name
                        self.volume[rel] = handle.read()
            return 0
        if "-c" in command:
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w") as tar:
                # Mirror GNU/busybox tar's `-C dir .` member naming.
                root = tarfile.TarInfo(".")
                root.type = tarfile.DIRTYPE
                tar.addfile(root)
                for rel, data in sorted(self.volume.items()):
                    info = tarfile.TarInfo(f"./{rel}")
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            if stdout is not None:
                stdout.write(buffer.getvalue())
            return 0
        return 0

    # policy and support resources
    def apply_network_policy(self, manifest: Mapping[str, object]) -> None:
        self.replace_network_policy(manifest)

    def replace_network_policy(self, manifest: Mapping[str, object]) -> None:
        meta = manifest["metadata"]
        key = (meta["namespace"], meta["name"])
        self.network_policies[key] = _labels(manifest)
        self.network_policy_manifests[key] = dict(manifest)

    def delete_network_policy(self, name: str, namespace: str, *,
                              timeout: float | None = None) -> None:
        self.delete_timeouts[f"netpol:{name}"] = timeout
        self._maybe_fail("netpol", name)
        if self.network_policies.pop((namespace, name), None) is None:
            return
        self.network_policy_manifests.pop((namespace, name), None)
        self.deleted.append(f"netpol:{name}")

    def get_network_policy(self, name: str, namespace: str, *,
                           timeout: float | None = None):
        labels = self.network_policies.get((namespace, name))
        if labels is None:
            return None
        return ResourceState(kind="NetworkPolicy", name=name, labels=labels)

    def apply_config_map(self, manifest: Mapping[str, object]) -> None:
        self.replace_config_map(manifest)

    def replace_config_map(self, manifest: Mapping[str, object]) -> None:
        self.config_maps[manifest["metadata"]["name"]] = dict(manifest)

    def delete_config_map(self, name: str, namespace: str, *,
                          timeout: float | None = None) -> None:
        self.delete_timeouts[f"configmap:{name}"] = timeout
        self._maybe_fail("configmap", name)
        if self.config_maps.pop(name, None) is None:
            return
        self.deleted.append(f"configmap:{name}")

    def get_config_map(self, name: str, namespace: str, *,
                       timeout: float | None = None):
        item = self.config_maps.get(name)
        if item is None:
            return None
        return ResourceState(kind="ConfigMap", name=name,
                             labels=_labels(item))

    def apply_service(self, manifest: Mapping[str, object]) -> None:
        self.replace_service(manifest)

    def replace_service(self, manifest: Mapping[str, object]) -> None:
        self.services[manifest["metadata"]["name"]] = dict(manifest)

    def delete_service(self, name: str, namespace: str, *,
                       timeout: float | None = None) -> None:
        self.delete_timeouts[f"service:{name}"] = timeout
        self._maybe_fail("service", name)
        if self.services.pop(name, None) is None:
            return
        self.deleted.append(f"service:{name}")

    def get_service(self, name: str, namespace: str, *,
                    timeout: float | None = None):
        item = self.services.get(name)
        if item is None:
            return None
        return ResourceState(kind="Service", name=name, labels=_labels(item))

    def apply_deployment(self, manifest: Mapping[str, object]) -> None:
        self.replace_deployment(manifest)

    def replace_deployment(self, manifest: Mapping[str, object]) -> None:
        name = manifest["metadata"]["name"]
        self.deployments[name] = dict(manifest)
        self.deployment_ready_names.add(name)

    def delete_deployment(self, name: str, namespace: str, *,
                          timeout: float | None = None) -> None:
        self.delete_timeouts[f"deployment:{name}"] = timeout
        self._maybe_fail("deployment", name)
        item = self.deployments.pop(name, None)
        if item is None:
            return
        self.deployment_ready_names.discard(name)
        self.deleted.append(f"deployment:{name}")
        if self.drop_proxy_pods_on_deployment_delete:
            profile = _labels(item).get("fabriek.io/profile")
            for key, labels in list(self._pod_labels_cache.items()):
                if labels.get("fabriek.io/role") != "egress-proxy":
                    continue
                if profile is not None and labels.get(
                        "fabriek.io/profile") != profile:
                    continue
                self.pods.pop(key, None)
                self._pod_labels_cache.pop(key, None)

    def get_deployment(self, name: str, namespace: str, *,
                       timeout: float | None = None):
        item = self.deployments.get(name)
        if item is None:
            return None
        return ResourceState(kind="Deployment", name=name,
                             labels=_labels(item))

    def deployment_ready(self, name: str, namespace: str) -> bool:
        return name in self.deployment_ready_names

    def create_secret(self, manifest: Mapping[str, object]) -> None:
        meta = manifest["metadata"]
        self.secrets[(meta["namespace"], meta["name"])] = {
            "labels": _labels(manifest),
            "data": dict(manifest.get("stringData", {})),
        }

    def get_secret(self, name: str, namespace: str):
        record = self.secrets.get((namespace, name))
        if record is None:
            return None
        return dict(record["data"])

    def delete_secret(self, name: str, namespace: str, *,
                      timeout: float | None = None) -> None:
        self.delete_timeouts[f"secret:{name}"] = timeout
        self._maybe_fail("secret", name)
        if self.secrets.pop((namespace, name), None) is None:
            return
        self.deleted.append(f"secret:{name}")

    def network_policy_profile_values(self, namespace: str) -> set[str]:
        values: set[str] = set()
        for (ns, _name), manifest in self.network_policy_manifests.items():
            if ns != namespace:
                continue
            spec = manifest.get("spec", {})
            for rule in spec.get("egress", []):
                for peer in rule.get("to", []):
                    labels = (peer.get("podSelector", {})
                              .get("matchLabels", {}))
                    value = labels.get("fabriek.io/profile")
                    if value:
                        values.add(value)
        return values

    def wait_for_absent(self, kind: str, name: str, namespace: str,
                        timeout: float) -> bool:
        getter = {
            "Deployment": self.get_deployment,
            "Service": self.get_service,
            "ConfigMap": self.get_config_map,
            "NetworkPolicy": self.get_network_policy,
        }[kind]
        return getter(name, namespace) is None

    def list_by_role(self, namespace: str, selector: str,
                     role: str) -> tuple[ResourceState, ...]:
        result: list[ResourceState] = []
        if role == "egress-proxy":
            for kind, store in (("Deployment", self.deployments),
                                ("Service", self.services),
                                ("ConfigMap", self.config_maps)):
                for name, manifest in store.items():
                    labels = _labels(manifest)
                    if manifest["metadata"].get("namespace") != namespace:
                        continue
                    if labels.get("fabriek.io/role") != role:
                        continue
                    if not _matches(selector, labels):
                        continue
                    result.append(ResourceState(kind=kind, name=name,
                                                labels=labels))
            for (ns, name), labels in self.network_policies.items():
                if ns != namespace:
                    continue
                if labels.get("fabriek.io/role") != role:
                    continue
                if not _matches(selector, labels):
                    continue
                result.append(ResourceState(kind="NetworkPolicy", name=name,
                                            labels=labels))
            return tuple(result)
        for (ns, name), record in self.secrets.items():
            if ns != namespace:
                continue
            labels = record["labels"]
            if labels.get("fabriek.io/role") != role:
                continue
            if not _matches(selector, labels):
                continue
            result.append(ResourceState(kind="Secret", name=name, labels=labels))
        return tuple(result)


def fake_client_factory(gateway: FakeClusterGateway):
    class _Factory:
        def create(self, credentials, *, request_timeout=None):
            gateway.request_timeout = request_timeout
            return gateway

    return _Factory()
