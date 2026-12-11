"""A fault-injecting fake Kubernetes and filesystem gateway.

Every method returns a :class:`GatewayResponse`. The response is an observed
outcome plus the state changes the lifecycle owner would record. Faults are
explicit arguments rather than hidden randomness so Hypothesis can shrink a
failing sequence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class GatewayResponse:
    outcome: str
    changes: Mapping[str, Any] = field(default_factory=dict)
    detail: str = ""


class FaultInjectingGateway:
    """A deterministic fake gateway driven by the declared fault hooks."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def _record(self, method: str, fault: str | None) -> None:
        self.calls.append((method, fault))

    def prepare_claim(self, *, fault: str | None = None) -> GatewayResponse:
        self._record("prepare_claim", fault)
        if fault == "metadata_read_failed":
            return GatewayResponse(
                "failed",
                {
                    "observed_pvc_uid": "",
                    "claim_uid": "",
                    "claim_prepared": 0,
                    "claim_adopted": 0,
                    "policy_present": 1,
                },
                "metadata read failed",
            )
        if fault == "pvc_uid_reuse":
            return GatewayResponse(
                "failed",
                {
                    "observed_pvc_uid": "uid-new",
                    "claim_uid": "",
                    "claim_prepared": 0,
                    "claim_adopted": 0,
                    "policy_present": 1,
                },
                "PVC name resolved to a new UID",
            )
        return GatewayResponse(
            "success",
            {
                "observed_pvc_uid": "uid-old",
                "claim_uid": "uid-old",
                "claim_prepared": 1,
                "claim_adopted": 1,
                "policy_present": 1,
            },
        )

    def create_job(self, *, fault: str | None = None) -> GatewayResponse:
        self._record("create_job", fault)
        if fault == "create_lost":
            return GatewayResponse(
                "unknown",
                {
                    "job_status": "unknown",
                    "pod_status": "none",
                    "unresolved_jobs": 1,
                    "writers": 0,
                },
                "create response lost",
            )
        if fault == "create_failed":
            return GatewayResponse(
                "failed",
                {
                    "job_status": "none",
                    "pod_status": "none",
                    "unresolved_jobs": 0,
                    "writers": 0,
                },
                "create rejected",
            )
        if fault == "create_duplicate":
            return GatewayResponse(
                "success",
                {
                    "job_status": "active",
                    "pod_status": "running",
                    "unresolved_jobs": 0,
                    "writers": 1,
                },
                "duplicate create returned the same job",
            )
        return GatewayResponse(
            "success",
            {
                "job_status": "active",
                "pod_status": "running",
                "unresolved_jobs": 0,
                "writers": 1,
            },
        )

    def reconcile_job(self, *, fault: str | None = None) -> GatewayResponse:
        self._record("reconcile_job", fault)
        if fault == "metadata_read_failed":
            return GatewayResponse(
                "failed",
                {
                    "job_status": "unknown",
                    "pod_status": "none",
                    "unresolved_jobs": 1,
                    "writers": 0,
                },
                "metadata read failed while reconciling",
            )
        if fault == "job_vanished":
            return GatewayResponse(
                "success",
                {
                    "job_status": "gone",
                    "pod_status": "gone",
                    "unresolved_jobs": 0,
                    "writers": 0,
                },
                "reconcile found no job",
            )
        return GatewayResponse(
            "success",
            {
                "job_status": "active",
                "pod_status": "running",
                "unresolved_jobs": 0,
                "writers": 1,
            },
            "reconcile found the job",
        )

    def complete_job(self, *, fault: str | None = None) -> GatewayResponse:
        self._record("complete_job", fault)
        if fault == "lingering_pod":
            return GatewayResponse(
                "success",
                {
                    "job_status": "succeeded",
                    "pod_status": "terminating",
                    "writers": 1,
                },
                "job completed but the pod lingers",
            )
        if fault == "execution_failed":
            return GatewayResponse(
                "failed",
                {
                    "job_status": "failed",
                    "pod_status": "gone",
                    "writers": 0,
                },
                "job execution failed",
            )
        return GatewayResponse(
            "success",
            {
                "job_status": "succeeded",
                "pod_status": "gone",
                "writers": 0,
            },
        )

    def export_archive(
        self, *, expected_entries: int, fault: str | None = None
    ) -> GatewayResponse:
        self._record("export_archive", fault)
        if fault == "partial_archive":
            return GatewayResponse(
                "failed",
                {
                    "archive_status": "partial",
                    "archive_entries": expected_entries - 1,
                    "archive_complete": 0,
                    "archive_metadata_status": "ok",
                },
                "archive read omitted an entry",
            )
        if fault == "metadata_read_failed":
            return GatewayResponse(
                "failed",
                {
                    "archive_status": "partial",
                    "archive_entries": expected_entries - 1,
                    "archive_complete": 0,
                    "archive_metadata_status": "failed",
                },
                "archive metadata read failed",
            )
        return GatewayResponse(
            "success",
            {
                "archive_status": "complete",
                "archive_entries": expected_entries,
                "archive_complete": 1,
                "archive_metadata_status": "ok",
            },
        )

    def begin_cleanup(self, *, fault: str | None = None) -> GatewayResponse:
        self._record("begin_cleanup", fault)
        return GatewayResponse(
            "success", {"delete_accepted": 0, "delete_observed": 0}
        )

    def _destructive_counter(
        self, lease_held: int, current: int
    ) -> dict[str, int]:
        return {
            "mutations_after_lease_loss": (
                current if lease_held == 1 else current + 1
            )
        }

    def delete_job(
        self,
        *,
        lease_held: int,
        mutations_after_lease_loss: int,
        fault: str | None = None,
    ) -> GatewayResponse:
        self._record("delete_job", fault)
        counter = self._destructive_counter(
            lease_held, mutations_after_lease_loss
        )
        if fault in ("delete_delayed", "delete_lost"):
            return GatewayResponse(
                "unknown",
                {
                    "job_status": "terminating",
                    "delete_accepted": 1,
                    **counter,
                },
                "delete accepted but the Job is still present",
            )
        return GatewayResponse(
            "success",
            {
                "job_status": "gone",
                "delete_accepted": 1,
                **counter,
            },
        )

    def delete_pod(
        self,
        *,
        lease_held: int,
        mutations_after_lease_loss: int,
        fault: str | None = None,
    ) -> GatewayResponse:
        self._record("delete_pod", fault)
        counter = self._destructive_counter(
            lease_held, mutations_after_lease_loss
        )
        if fault in ("lingering_pod", "delete_delayed"):
            return GatewayResponse(
                "unknown",
                {
                    "pod_status": "terminating",
                    "writers": 1,
                    "delete_accepted": 1,
                    **counter,
                },
                "pod lingers after delete",
            )
        return GatewayResponse(
            "success",
            {
                "pod_status": "gone",
                "writers": 0,
                "delete_accepted": 1,
                **counter,
            },
        )

    def delete_claim(
        self,
        *,
        lease_held: int,
        mutations_after_lease_loss: int,
        fault: str | None = None,
    ) -> GatewayResponse:
        self._record("delete_claim", fault)
        counter = self._destructive_counter(
            lease_held, mutations_after_lease_loss
        )
        if fault == "pvc_uid_reuse":
            return GatewayResponse(
                "failed",
                {},
                "PVC UID changed before deletion",
            )
        if fault == "delete_delayed":
            return GatewayResponse(
                "unknown",
                {"claim_deleted": 0, "delete_accepted": 1, **counter},
                "claim delete not observed yet",
            )
        return GatewayResponse(
            "success",
            {"claim_deleted": 1, "delete_accepted": 1, **counter},
        )

    def delete_policy(
        self,
        *,
        lease_held: int,
        mutations_after_lease_loss: int,
        fault: str | None = None,
    ) -> GatewayResponse:
        self._record("delete_policy", fault)
        counter = self._destructive_counter(
            lease_held, mutations_after_lease_loss
        )
        if fault in ("policy_lingering", "delete_delayed"):
            return GatewayResponse(
                "unknown",
                {"policy_present": 1, "delete_accepted": 1, **counter},
                "policy lingers after delete",
            )
        return GatewayResponse(
            "success",
            {"policy_present": 0, "delete_accepted": 1, **counter},
        )

    def confirm_cleanup(
        self,
        *,
        resources_gone: bool,
        fault: str | None = None,
    ) -> GatewayResponse:
        self._record("confirm_cleanup", fault)
        if fault == "metadata_read_failed":
            return GatewayResponse(
                "failed",
                {"delete_observed": 0},
                "cleanup observation could not read metadata",
            )
        if fault == "delete_delayed" or not resources_gone:
            return GatewayResponse(
                "unknown",
                {"delete_observed": 0},
                "resources are not observed gone yet",
            )
        return GatewayResponse(
            "success",
            {"delete_observed": 1},
        )

    def lose_lease(self, *, fault: str | None = None) -> GatewayResponse:
        self._record("lose_lease", fault)
        if fault == "lease_expired":
            return GatewayResponse("success", {"lease_held": 0})
        return GatewayResponse("success", {"lease_held": 0})

    def refresh_claim_metadata(
        self, *, fault: str | None = None
    ) -> GatewayResponse:
        self._record("refresh_claim_metadata", fault)
        if fault == "metadata_read_failed":
            return GatewayResponse(
                "failed",
                {
                    "observed_pvc_uid": "",
                    "claim_prepared": 0,
                    "claim_adopted": 0,
                },
                "metadata read failed",
            )
        if fault == "pvc_uid_reuse":
            return GatewayResponse(
                "failed",
                {
                    "observed_pvc_uid": "uid-new",
                    "claim_prepared": 0,
                    "claim_adopted": 0,
                },
                "PVC UID changed while executing",
            )
        return GatewayResponse(
            "success",
            {
                "observed_pvc_uid": "uid-old",
                "claim_prepared": 1,
                "claim_adopted": 1,
            },
        )

    def put_reference(
        self, *, owner_token: str, fault: str | None = None
    ) -> GatewayResponse:
        self._record("put_reference", fault)
        if fault == "stale_owner":
            return GatewayResponse(
                "failed",
                {},
                "reference update carried a stale owner token",
            )
        return GatewayResponse(
            "success",
            {
                "reference_present": 1,
                "reference_owner_token": owner_token,
            },
        )

    def resolve_egress(self, *, fault: str | None = None) -> GatewayResponse:
        self._record("resolve_egress", fault)
        if fault == "dns_private_answer":
            return GatewayResponse(
                "success",
                {
                    "egress_accepted": 0,
                    "egress_global": 0,
                    "egress_address_count": 1,
                },
                "DNS returned a private address",
            )
        if fault == "dns_multi_answer":
            return GatewayResponse(
                "success",
                {
                    "egress_accepted": 0,
                    "egress_global": 0,
                    "egress_address_count": 2,
                },
                "DNS returned a mixed answer set",
            )
        if fault == "dns_metadata_answer":
            return GatewayResponse(
                "success",
                {
                    "egress_accepted": 0,
                    "egress_global": 0,
                    "egress_address_count": 1,
                },
                "DNS returned the metadata address",
            )
        return GatewayResponse(
            "success",
            {
                "egress_accepted": 1,
                "egress_global": 1,
                "egress_address_count": 1,
            },
        )
