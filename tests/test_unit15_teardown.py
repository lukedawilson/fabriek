"""Unit-15: the shared bounded pod-absence wait."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek_kubernetes.teardown import wait_for_pods_absent  # noqa: E402
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402

_NAMESPACE = "fabriek"


def _pod(gateway, name, labels):
    gateway.create_pod({"metadata": {"name": name,
                                     "namespace": _NAMESPACE,
                                     "labels": labels}})


def _deadline(seconds=0.05):
    return time.monotonic() + seconds


def test_no_matching_pods_returns_empty():
    gateway = FakeClusterGateway()
    remaining = wait_for_pods_absent(
        gateway, _NAMESPACE, ["fabriek.io/role=transfer"], _deadline())
    assert remaining == ()


def test_one_pod_is_reported_at_the_deadline():
    gateway = FakeClusterGateway()
    _pod(gateway, "pod-1", {"fabriek.io/role": "transfer"})
    deadline = _deadline()
    remaining = wait_for_pods_absent(
        gateway, _NAMESPACE, ["fabriek.io/role=transfer"], deadline)
    assert remaining == ("pod-1",)
    assert time.monotonic() >= deadline


def test_every_selector_is_checked_and_duplicate_names_are_deduplicated():
    gateway = FakeClusterGateway()
    _pod(gateway, "step-pod", {"fabriek.io/role": "step"})
    _pod(gateway, "transfer-pod", {"fabriek.io/role": "transfer"})
    remaining = wait_for_pods_absent(
        gateway, _NAMESPACE,
        ["fabriek.io/role=step", "fabriek.io/role=transfer",
         "fabriek.io/role=transfer,fabriek.io/role=transfer"],
        _deadline())
    assert remaining == ("step-pod", "transfer-pod")


def test_a_pod_that_disappears_returns_empty_immediately():
    gateway = FakeClusterGateway()
    _pod(gateway, "pod-1", {"fabriek.io/role": "transfer"})
    gateway.drop_pod("pod-1", _NAMESPACE)
    remaining = wait_for_pods_absent(
        gateway, _NAMESPACE, ["fabriek.io/role=transfer"], _deadline())
    assert remaining == ()


def test_each_selector_request_is_capped_by_the_remaining_deadline():
    class SlowGateway(FakeClusterGateway):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def list_pods(self, namespace, selector, *, timeout=None):
            self.calls += 1
            time.sleep(0.05)
            return []

    gateway = SlowGateway()
    deadline = time.monotonic() + 0.02
    wait_for_pods_absent(
        gateway, _NAMESPACE, ["a", "b", "c"], deadline, call_timeout=0.05)
    assert gateway.calls == 1
