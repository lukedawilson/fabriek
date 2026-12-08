"""One bounded pod-absence wait shared by every teardown path.

Cleanup, orphan reaping, and proxy pruning all need the same guarantee: a
workload or proxy pod set is gone before isolation or storage is removed. The
helper returns the names still present at the deadline; each caller raises its
own typed error.
"""

from __future__ import annotations

import time
from collections.abc import Sequence

from .cluster.gateway import ClusterGateway

_POLL_SECONDS = 0.2


def wait_for_pods_absent(gateway: ClusterGateway, namespace: str,
                         selectors: Sequence[str], deadline: float, *,
                         call_timeout: float | None = None) -> tuple[str, ...]:
    """Poll every selector until no pod remains or the deadline passes.

    Returns de-duplicated pod names still present at the deadline; an empty
    tuple means the whole selector set is absent. Sleeps at most 0.2 seconds
    per pass and never blocks past ``deadline``.
    """
    while True:
        remaining = _present_pods(gateway, namespace, selectors, deadline,
                                 call_timeout)
        if not remaining:
            return ()
        now = time.monotonic()
        if now >= deadline:
            return tuple(remaining)
        time.sleep(min(_POLL_SECONDS, max(deadline - now, 0.001)))
        if time.monotonic() >= deadline:
            return tuple(remaining)


def _present_pods(gateway: ClusterGateway, namespace: str,
                  selectors: Sequence[str], deadline: float,
                  call_timeout: float | None) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for selector in selectors:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        bounded = remaining if call_timeout is None else min(
            call_timeout, remaining)
        for pod in gateway.list_pods(namespace, selector, timeout=bounded):
            if pod.name not in seen:
                seen.add(pod.name)
                names.append(pod.name)
    return names
