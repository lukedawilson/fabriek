"""Detect Jobs or pods that may still be writing a run claim."""

from __future__ import annotations

from ..cluster.gateway import ClusterGateway
from ..identity import ResourceIdentity


def workspace_writers(gateway: ClusterGateway,
                      identity: ResourceIdentity) -> tuple[str, ...]:
    """Name every Job or pod that may still be writing the claim.

    A Job that has not succeeded or failed is unfinished even when its
    ``active`` count is still zero (accepted, before its first pod starts).
    A pod is a writer unless it reached a terminal phase with no running
    container, which covers a pod left behind by a terminating Job.
    """
    selector = identity.selector()
    writers: list[str] = []
    for job in gateway.list_jobs(identity.namespace, selector):
        if job.active or (not job.succeeded and not job.failed):
            writers.append(f"Job {job.name}")
    for pod in gateway.list_pods(identity.namespace, selector):
        running = any(status.running for status in pod.container_statuses)
        if running or pod.phase not in ("Succeeded", "Failed"):
            writers.append(f"Pod {pod.name}")
    return tuple(writers)
