"""In-memory ClusterGateway for unit-15 tests.

This is a test-only double of the plugin's external cluster boundary. It models
PVCs, Jobs, pods, logs, exec tar streams, NetworkPolicies, and Secrets so the
production session, Job runner, transfer, and cleanup paths run unchanged.
"""

from __future__ import annotations

import io
import tarfile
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


class FakeClusterGateway:
    def __init__(self) -> None:
        self.jobs: dict[tuple[str, str], FakeJob] = {}
        self.pvcs: dict[tuple[str, str], PvcState] = {}
        self.pods: dict[tuple[str, str], PodState] = {}
        self.secrets: dict[tuple[str, str], dict[str, str]] = {}
        self.network_policies: dict[tuple[str, str], dict[str, str]] = {}
        self.deployments: dict[str, dict[str, object]] = {}
        self.services: dict[str, dict[str, object]] = {}
        self.config_maps: dict[str, dict[str, object]] = {}
        self.volume: dict[str, bytes] = {}
        self.namespace_labels = {"pod-security.kubernetes.io/enforce": "restricted"}
        self.deleted: list[str] = []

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

    def delete_pvc(self, name: str, namespace: str) -> None:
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
        job = FakeJob(name=meta["name"], namespace=meta["namespace"],
                      command=command, role=container["name"], labels=labels,
                      pod_name=pod_name, outcome=outcome,
                      active=outcome == "pending",
                      log_lines=["conformance-ok"] if outcome == "succeeded"
                      and "printf" in command else [command])
        self.jobs[(meta["namespace"], meta["name"])] = job
        self.pods[(meta["namespace"], pod_name)] = PodState(
            name=pod_name, namespace=meta["namespace"],
            phase="Running" if outcome == "pending" else "Succeeded")

    def get_job(self, name: str, namespace: str) -> JobState | None:
        job = self.jobs.get((namespace, name))
        if job is None or job.deleted:
            return None
        succeeded = 1 if job.outcome == "succeeded" else 0
        failed = 1 if job.outcome == "failed" else 0
        conditions = ()
        if job.outcome == "succeeded":
            conditions = (("Complete", ""),)
        elif job.outcome == "failed":
            conditions = (("Failed", ""),)
        return JobState(name=name, namespace=namespace, active=job.active,
                        succeeded=succeeded, failed=failed,
                        pod_name=job.pod_name, conditions=conditions)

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
                   propagation: str = "Foreground") -> None:
        job = self.jobs.get((namespace, name))
        if job is not None:
            job.deleted = True
            job.active = False
            self.pods.pop((namespace, job.pod_name), None)
        self.deleted.append(f"job:{name}")

    def create_pod(self, manifest: Mapping[str, object]) -> None:
        meta = manifest["metadata"]
        self.pods[(meta["namespace"], meta["name"])] = PodState(
            name=meta["name"], namespace=meta["namespace"], phase="Running")

    def get_pod(self, name: str, namespace: str) -> PodState | None:
        return self.pods.get((namespace, name))

    def _pod_labels(self, name: str, namespace: str) -> dict[str, str]:
        for job in self.jobs.values():
            if job.pod_name == name and job.namespace == namespace:
                return job.labels
        return {"fabriek.io/role": "transfer"}

    def list_pods(self, namespace: str, selector: str) -> tuple[PodState, ...]:
        result = []
        for (ns, name), pod in self.pods.items():
            if ns != namespace:
                continue
            if _matches(selector, self._pod_labels(name, namespace)):
                result.append(pod)
        return tuple(result)

    def delete_pod(self, name: str, namespace: str) -> None:
        self.pods.pop((namespace, name), None)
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
                    stdout: BinaryIO | None = None, timeout: float) -> int:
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
                for rel, data in sorted(self.volume.items()):
                    info = tarfile.TarInfo(rel)
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
            if stdout is not None:
                stdout.write(buffer.getvalue())
            return 0
        return 0

    # policy and support resources
    def apply_network_policy(self, manifest: Mapping[str, object]) -> None:
        meta = manifest["metadata"]
        self.network_policies[(meta["namespace"], meta["name"])] = _labels(manifest)

    def delete_network_policy(self, name: str, namespace: str) -> None:
        self.network_policies.pop((namespace, name), None)
        self.deleted.append(f"netpol:{name}")

    def apply_config_map(self, manifest: Mapping[str, object]) -> None:
        self.config_maps[manifest["metadata"]["name"]] = dict(manifest)

    def delete_config_map(self, name: str, namespace: str) -> None:
        self.config_maps.pop(name, None)

    def apply_service(self, manifest: Mapping[str, object]) -> None:
        self.services[manifest["metadata"]["name"]] = dict(manifest)

    def delete_service(self, name: str, namespace: str) -> None:
        self.services.pop(name, None)

    def apply_deployment(self, manifest: Mapping[str, object]) -> None:
        self.deployments[manifest["metadata"]["name"]] = dict(manifest)

    def delete_deployment(self, name: str, namespace: str) -> None:
        self.deployments.pop(name, None)

    def create_secret(self, manifest: Mapping[str, object]) -> None:
        meta = manifest["metadata"]
        self.secrets[(meta["namespace"], meta["name"])] = {
            "labels": _labels(manifest),
            "data": dict(manifest.get("stringData", {})),
        }

    def delete_secret(self, name: str, namespace: str) -> None:
        self.secrets.pop((namespace, name), None)
        self.deleted.append(f"secret:{name}")

    def list_by_role(self, namespace: str, selector: str,
                     role: str) -> tuple[ResourceState, ...]:
        if role == "egress-proxy":
            result = []
            for name, manifest in self.deployments.items():
                labels = _labels(manifest)
                if manifest["metadata"]["namespace"] != namespace:
                    continue
                if labels.get("fabriek.io/role") != role:
                    continue
                if not _matches(selector, labels):
                    continue
                result.append(ResourceState(kind="Deployment", name=name,
                                            labels=labels))
            return tuple(result)
        result = []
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
        def create(self, credentials):
            return gateway
    return _Factory()
