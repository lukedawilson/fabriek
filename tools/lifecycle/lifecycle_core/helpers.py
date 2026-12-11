"""Pure decision helpers. deal marks them pure and checks their contracts."""

from __future__ import annotations

import ipaddress

import deal


@deal.pure
@deal.pre(lambda count: count >= 0)
@deal.post(lambda result: isinstance(result, bool))
def at_most_one(count: int) -> bool:
    """True when a counter never exceeds one logical writer."""

    return count <= 1


@deal.pure
@deal.post(lambda result: isinstance(result, bool))
def all_globally_routable(addresses: tuple[str, ...]) -> bool:
    """Accept only a non-empty set of globally routable addresses.

    Loopback, private, link-local, multicast, transition, unspecified, and
    metadata addresses are rejected. An unparseable address is rejected as
    well: an egress decision fails closed.
    """

    if not addresses:
        return False
    for address in addresses:
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            return False
        if not parsed.is_global:
            return False
    return True


@deal.pure
@deal.post(lambda result: isinstance(result, bool))
def is_quiescent(writers: int, pod_status: str, job_status: str) -> bool:
    """Export and cleanup require no writer, no pod, and a finished job."""

    return (
        writers == 0
        and pod_status == "gone"
        and job_status in ("succeeded", "gone")
    )


@deal.pure
@deal.post(lambda result: isinstance(result, bool))
def archive_is_complete(
    complete: int, entries: int, expected: int, metadata_status: str
) -> bool:
    """A complete archive must have every expected entry and good metadata."""

    if complete == 0:
        return True
    return entries == expected and metadata_status == "ok"
