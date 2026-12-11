"""A small example lifecycle that exercises every generic declaration."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from lifecycle_core.engine import ActionContext, EffectResult, LifecycleEngine
from lifecycle_core.faults import FaultInjectingGateway
from lifecycle_core.spec import (
    EffectSpec,
    FaultSpec,
    LifecycleRegistry,
    StateField,
    action,
    invariant,
)


STATES = (
    "Empty",
    "Prepared",
    "Executing",
    "Exported",
    "Cleaning",
    "Quarantined",
    "Closed",
)

INVARIANT_NAMES = (
    "SingleWriter",
    "KnownClaimIdentity",
    "NoUnresolvedIntent",
    "QuiescentExport",
    "CompletedCleanup",
    "CompleteArchive",
    "GlobalEgress",
    "FencedMutation",
    "StaleOwner",
    "NoOrphanPolicy",
)


@dataclass
class LifecycleState:
    # Lifecycle-owned durable fields.
    lifecycle_state: str = "Empty"
    expected_entries: int = 3
    # Kubernetes environment fields.
    claim_uid: str = ""
    claim_prepared: int = 0
    claim_adopted: int = 0
    claim_deleted: int = 0
    job_status: str = "none"
    pod_status: str = "none"
    pvc_uid: str = "uid-old"
    observed_pvc_uid: str = "uid-old"
    egress_accepted: int = 0
    egress_global: int = 0
    egress_address_count: int = 0
    delete_accepted: int = 0
    delete_observed: int = 0
    lease_held: int = 1
    owner_token: str = "token-a"
    reference_present: int = 0
    reference_owner_token: str = "token-a"
    policy_present: int = 1
    unresolved_jobs: int = 0
    writers: int = 0
    mutations_after_lease_loss: int = 0
    # Filesystem environment fields.
    archive_status: str = "none"
    archive_entries: int = 0
    archive_complete: int = 0
    archive_metadata_status: str = "ok"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def initial_state() -> LifecycleState:
    return LifecycleState()


FAULTS = (
    FaultSpec("metadata_read_failed", "metadata read returns an error", "prepare_claim"),
    FaultSpec("pvc_uid_reuse", "PVC name resolves to a new UID", "prepare_claim"),
    FaultSpec("create_lost", "create response is lost", "create_job"),
    FaultSpec("create_failed", "create is rejected", "create_job"),
    FaultSpec("create_duplicate", "duplicate create returns the same job", "create_job"),
    FaultSpec("job_vanished", "reconcile finds no job", "reconcile_job"),
    FaultSpec("execution_failed", "job execution fails", "complete_job"),
    FaultSpec("lingering_pod", "pod lingers after deletion", "delete_pod"),
    FaultSpec("partial_archive", "archive read omits entries", "export_archive"),
    FaultSpec("delete_delayed", "delete accepted but resource remains", "delete_job"),
    FaultSpec("delete_lost", "delete response is lost", "delete_job"),
    FaultSpec("policy_lingering", "policy lingers after deletion", "delete_policy"),
    FaultSpec("stale_owner", "reference update carries a stale token", "put_reference"),
    FaultSpec("dns_private_answer", "DNS returns a private address", "resolve_egress"),
    FaultSpec("dns_multi_answer", "DNS returns mixed addresses", "resolve_egress"),
    FaultSpec(
        "dns_metadata_answer",
        "DNS returns the metadata address",
        "resolve_egress",
    ),
    FaultSpec("lease_expired", "lease has expired", "lose_lease"),
)


def _state_fields() -> tuple[StateField, ...]:
    durable_k8s = (
        "claim_uid",
        "claim_prepared",
        "claim_adopted",
        "claim_deleted",
        "job_status",
        "pod_status",
        "pvc_uid",
        "observed_pvc_uid",
        "egress_accepted",
        "egress_global",
        "egress_address_count",
        "delete_accepted",
        "delete_observed",
        "lease_held",
        "owner_token",
        "reference_present",
        "reference_owner_token",
        "policy_present",
        "unresolved_jobs",
        "writers",
        "mutations_after_lease_loss",
    )
    fields: list[StateField] = [
        StateField("lifecycle_state", initial="Empty"),
        StateField("expected_entries", initial=3),
    ]
    defaults = {
        "claim_uid": "",
        "claim_prepared": 0,
        "claim_adopted": 0,
        "claim_deleted": 0,
        "job_status": "none",
        "pod_status": "none",
        "pvc_uid": "uid-old",
        "observed_pvc_uid": "uid-old",
        "egress_accepted": 0,
        "egress_global": 0,
        "egress_address_count": 0,
        "delete_accepted": 0,
        "delete_observed": 0,
        "lease_held": 1,
        "owner_token": "token-a",
        "reference_present": 0,
        "reference_owner_token": "token-a",
        "policy_present": 1,
        "unresolved_jobs": 0,
        "writers": 0,
        "mutations_after_lease_loss": 0,
    }
    for name in durable_k8s:
        fields.append(
            StateField(
                name,
                tla_module="KubernetesEnv",
                initial=defaults[name],
            )
        )
    fields.extend(
        [
            StateField("archive_status", tla_module="FilesystemEnv", initial="none"),
            StateField("archive_entries", tla_module="FilesystemEnv", initial=0),
            StateField("archive_complete", tla_module="FilesystemEnv", initial=0),
            StateField(
                "archive_metadata_status",
                tla_module="FilesystemEnv",
                durable=False,
                transient_reason="archive metadata is re-read after a crash",
                initial="ok",
            ),
        ]
    )
    return tuple(fields)


def _call(
    ctx: ActionContext, method: str, **kwargs: Any
) -> EffectResult:
    response = getattr(ctx.gateway, method)(fault=ctx.fault, **kwargs)
    return EffectResult(
        outcome=response.outcome,
        changes=dict(response.changes),
        detail=response.detail,
    )


def build_example_registry() -> LifecycleRegistry:
    registry = LifecycleRegistry()
    for state_field in _state_fields():
        registry.add_state_field(state_field)
    for fault in FAULTS:
        registry.add_fault(fault)

    # ------------------------------------------------------------------
    # PrepareClaim
    # ------------------------------------------------------------------
    @action(
        registry,
        name="PrepareClaim",
        from_states=("Empty",),
        to_state="Prepared",
        guards={
            "no_claim": "state.claim_adopted == 0",
            "no_writers": "state.writers == 0",
        },
        effects=(EffectSpec("prepare_claim"),),
        durable_fields=("claim_uid", "claim_prepared", "claim_adopted"),
        faults=("metadata_read_failed", "pvc_uid_reuse"),
        tests=(
            "test_prepare_claim_fails_closed_on_metadata_error",
            "test_prepare_claim_rejects_uid_mismatch",
        ),
        writes=(
            "observed_pvc_uid",
            "claim_uid",
            "claim_prepared",
            "claim_adopted",
            "policy_present",
        ),
        env_action="K8sPrepareClaimEffect",
        failure_state="Quarantined",
        failure_postcondition="state.claim_prepared == 0",
    )
    def prepare_claim(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "prepare_claim")

    # ------------------------------------------------------------------
    # CreateJob
    # ------------------------------------------------------------------
    @action(
        registry,
        name="CreateJob",
        from_states=("Prepared",),
        to_state="Executing",
        guards={
            "claim_identity_known": (
                "state.claim_adopted == 1 "
                "and state.claim_uid == state.observed_pvc_uid "
                "and state.claim_prepared == 1"
            ),
            "no_unresolved_job": "state.unresolved_jobs == 0",
            "fenced": "state.lease_held == 1",
        },
        effects=(EffectSpec("create_job"),),
        durable_fields=("unresolved_jobs", "writers", "job_status"),
        faults=("create_lost", "create_failed", "create_duplicate"),
        tests=(
            "test_create_job_lost_response_blocks_second_writer",
            "test_create_job_guard_rejects_unknown_intent",
        ),
        writes=(
            "job_status",
            "pod_status",
            "unresolved_jobs",
            "writers",
        ),
        env_action="K8sCreateJobEffect",
        creates_execution=True,
    )
    def create_job(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "create_job")

    # ------------------------------------------------------------------
    # ReconcileJob
    # ------------------------------------------------------------------
    @action(
        registry,
        name="ReconcileJob",
        from_states=("Executing",),
        to_state="Executing",
        guards={"job_unknown": 'state.job_status == "unknown"'},
        effects=(EffectSpec("read_job"),),
        durable_fields=("job_status", "unresolved_jobs", "writers"),
        faults=("metadata_read_failed", "job_vanished"),
        tests=(
            "test_reconcile_job_keeps_unknown_on_metadata_failure",
            "test_reconcile_job_observes_active_job",
        ),
        writes=(
            "job_status",
            "pod_status",
            "unresolved_jobs",
            "writers",
        ),
        env_action="K8sReconcileJobEffect",
        reconciles=True,
    )
    def reconcile_job(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "reconcile_job")

    # ------------------------------------------------------------------
    # CompleteJob
    # ------------------------------------------------------------------
    @action(
        registry,
        name="CompleteJob",
        from_states=("Executing",),
        to_state="Executing",
        guards={
            "job_active": 'state.job_status == "active"',
            "fenced": "state.lease_held == 1",
        },
        effects=(EffectSpec("complete_job"),),
        durable_fields=("job_status", "pod_status", "writers"),
        faults=("lingering_pod", "execution_failed"),
        tests=(
            "test_complete_job_lingering_pod_keeps_writer",
            "test_complete_job_success_clears_writer",
        ),
        writes=("job_status", "pod_status", "writers"),
        env_action="K8sCompleteJobEffect",
    )
    def complete_job(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "complete_job")

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    @action(
        registry,
        name="Export",
        from_states=("Executing",),
        to_state="Exported",
        guards={
            "quiescent": (
                'state.writers == 0 and state.pod_status == "gone"'
            ),
            "job_finished": (
                'state.job_status == "succeeded" or state.job_status == "gone"'
            ),
            "archive_expected": "state.expected_entries > 0",
            "fenced": "state.lease_held == 1",
        },
        effects=(EffectSpec("export_archive", adapter="filesystem"),),
        durable_fields=(
            "archive_complete",
            "archive_entries",
            "expected_entries",
        ),
        faults=("partial_archive", "metadata_read_failed"),
        tests=(
            "test_export_partial_archive_quarantines",
            "test_export_refuses_while_writer_active",
        ),
        writes=(
            "archive_status",
            "archive_entries",
            "archive_complete",
            "archive_metadata_status",
        ),
        env_action="FsExportEffect(expected_entries)",
        failure_state="Quarantined",
        failure_postcondition="state.archive_complete == 0",
    )
    def export(ctx: ActionContext) -> EffectResult:
        return _call(
            ctx,
            "export_archive",
            expected_entries=ctx.state.expected_entries,
        )

    # ------------------------------------------------------------------
    # BeginCleanup
    # ------------------------------------------------------------------
    @action(
        registry,
        name="BeginCleanup",
        from_states=("Executing", "Exported", "Quarantined"),
        to_state="Cleaning",
        guards={
            "fenced": "state.lease_held == 1",
            "no_unknown_intent": "state.unresolved_jobs == 0",
        },
        effects=(EffectSpec("begin_cleanup"),),
        durable_fields=("delete_accepted", "delete_observed"),
        faults=("delete_delayed", "delete_lost"),
        tests=(
            "test_begin_cleanup_requires_fenced_lease",
            "test_begin_cleanup_rejects_unknown_intent",
        ),
        writes=("delete_accepted", "delete_observed"),
        env_action="K8sBeginCleanupEffect",
    )
    def begin_cleanup(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "begin_cleanup")

    # ------------------------------------------------------------------
    # DeleteJob
    # ------------------------------------------------------------------
    @action(
        registry,
        name="DeleteJob",
        from_states=("Cleaning",),
        to_state="Cleaning",
        guards={
            "fenced": "state.lease_held == 1",
            "no_unknown_intent": "state.unresolved_jobs == 0",
            "job_present": 'state.job_status != "gone"',
        },
        effects=(EffectSpec("delete_job", destructive=True),),
        durable_fields=("job_status", "delete_accepted"),
        faults=("delete_delayed", "delete_lost"),
        tests=(
            "test_delete_job_accepted_is_not_completion",
            "test_delete_job_refuses_after_lease_loss",
        ),
        writes=(
            "job_status",
            "delete_accepted",
            "mutations_after_lease_loss",
        ),
        env_action="K8sDeleteJobEffect",
    )
    def delete_job(ctx: ActionContext) -> EffectResult:
        return _call(
            ctx,
            "delete_job",
            lease_held=ctx.state.lease_held,
            mutations_after_lease_loss=ctx.state.mutations_after_lease_loss,
        )

    # ------------------------------------------------------------------
    # DeletePod
    # ------------------------------------------------------------------
    @action(
        registry,
        name="DeletePod",
        from_states=("Cleaning",),
        to_state="Cleaning",
        guards={
            "fenced": "state.lease_held == 1",
            "job_not_active": 'state.job_status != "active"',
            "pod_present": 'state.pod_status != "gone"',
        },
        effects=(EffectSpec("delete_pod", destructive=True),),
        durable_fields=("pod_status", "writers", "delete_accepted"),
        faults=("delete_delayed", "lingering_pod"),
        tests=(
            "test_delete_pod_lingering_keeps_writer",
            "test_delete_pod_refuses_while_job_active",
        ),
        writes=(
            "pod_status",
            "writers",
            "delete_accepted",
            "mutations_after_lease_loss",
        ),
        env_action="K8sDeletePodEffect",
    )
    def delete_pod(ctx: ActionContext) -> EffectResult:
        return _call(
            ctx,
            "delete_pod",
            lease_held=ctx.state.lease_held,
            mutations_after_lease_loss=ctx.state.mutations_after_lease_loss,
        )

    # ------------------------------------------------------------------
    # DeleteClaim
    # ------------------------------------------------------------------
    @action(
        registry,
        name="DeleteClaim",
        from_states=("Cleaning",),
        to_state="Cleaning",
        guards={
            "fenced": "state.lease_held == 1",
            "claim_identity_known": (
                "state.claim_adopted == 1 "
                "and state.claim_uid == state.observed_pvc_uid "
                "and state.claim_prepared == 1"
            ),
            "claim_present": "state.claim_deleted == 0",
        },
        effects=(EffectSpec("delete_claim", destructive=True),),
        durable_fields=("claim_deleted", "delete_accepted"),
        faults=("pvc_uid_reuse", "delete_delayed"),
        tests=(
            "test_delete_claim_refuses_reused_uid",
            "test_delete_claim_marks_claim_deleted",
        ),
        writes=(
            "claim_deleted",
            "delete_accepted",
            "mutations_after_lease_loss",
        ),
        env_action="K8sDeleteClaimEffect",
    )
    def delete_claim(ctx: ActionContext) -> EffectResult:
        return _call(
            ctx,
            "delete_claim",
            lease_held=ctx.state.lease_held,
            mutations_after_lease_loss=ctx.state.mutations_after_lease_loss,
        )

    # ------------------------------------------------------------------
    # DeletePolicy
    # ------------------------------------------------------------------
    @action(
        registry,
        name="DeletePolicy",
        from_states=("Cleaning",),
        to_state="Cleaning",
        guards={
            "fenced": "state.lease_held == 1",
            "writers_stopped": "state.writers == 0",
            "resources_gone": (
                'state.job_status == "gone" and state.pod_status == "gone"'
            ),
            "policy_present": "state.policy_present == 1",
        },
        effects=(EffectSpec("delete_policy", destructive=True),),
        durable_fields=("policy_present", "delete_accepted"),
        faults=("policy_lingering", "delete_delayed"),
        tests=(
            "test_delete_policy_waits_for_resources",
            "test_delete_policy_refuses_after_lease_loss",
        ),
        writes=(
            "policy_present",
            "delete_accepted",
            "mutations_after_lease_loss",
        ),
        env_action="K8sDeletePolicyEffect",
    )
    def delete_policy(ctx: ActionContext) -> EffectResult:
        return _call(
            ctx,
            "delete_policy",
            lease_held=ctx.state.lease_held,
            mutations_after_lease_loss=ctx.state.mutations_after_lease_loss,
        )

    # ------------------------------------------------------------------
    # ConfirmCleanup
    # ------------------------------------------------------------------
    @action(
        registry,
        name="ConfirmCleanup",
        from_states=("Cleaning",),
        to_state="Closed",
        guards={
            "fenced": "state.lease_held == 1",
            "cleanup_started": "state.delete_accepted == 1",
        },
        effects=(EffectSpec("observe_cleanup"),),
        durable_fields=("delete_observed", "lifecycle_state"),
        faults=("metadata_read_failed", "delete_delayed"),
        tests=(
            "test_confirm_cleanup_requires_observed_gone",
            "test_confirm_cleanup_fails_closed_on_metadata_error",
        ),
        writes=("delete_observed",),
        env_action="K8sConfirmCleanupEffect",
        failure_state="Cleaning",
        failure_postcondition="state.delete_observed == 0",
    )
    def confirm_cleanup(ctx: ActionContext) -> EffectResult:
        state = ctx.state
        resources_gone = (
            state.job_status == "gone"
            and state.pod_status == "gone"
            and state.claim_deleted == 1
            and state.policy_present == 0
        )
        return _call(
            ctx,
            "confirm_cleanup",
            resources_gone=resources_gone,
        )

    # ------------------------------------------------------------------
    # LoseLease
    # ------------------------------------------------------------------
    @action(
        registry,
        name="LoseLease",
        from_states=("Executing", "Cleaning"),
        to_state="Quarantined",
        guards={"lease_held": "state.lease_held == 1"},
        effects=(EffectSpec("lose_lease"),),
        durable_fields=("lease_held",),
        faults=("lease_expired",),
        tests=("test_lose_lease_quarantines_and_blocks_deletes",),
        writes=("lease_held",),
        env_action="K8sLoseLeaseEffect",
    )
    def lose_lease(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "lose_lease")

    # ------------------------------------------------------------------
    # RefreshClaimMetadata
    # ------------------------------------------------------------------
    @action(
        registry,
        name="RefreshClaimMetadata",
        from_states=("Executing",),
        to_state="Executing",
        guards={"claim_adopted": "state.claim_adopted == 1"},
        effects=(EffectSpec("refresh_claim_metadata"),),
        durable_fields=(
            "claim_prepared",
            "claim_adopted",
            "observed_pvc_uid",
        ),
        faults=("pvc_uid_reuse", "metadata_read_failed"),
        tests=(
            "test_refresh_claim_metadata_quarantines_on_uid_reuse",
            "test_refresh_claim_metadata_keeps_identity_when_unchanged",
        ),
        writes=(
            "observed_pvc_uid",
            "claim_prepared",
            "claim_adopted",
        ),
        env_action="K8sRefreshClaimMetadataEffect",
        failure_state="Quarantined",
        failure_postcondition="state.claim_prepared == 0",
    )
    def refresh_claim_metadata(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "refresh_claim_metadata")

    # ------------------------------------------------------------------
    # PutReference
    # ------------------------------------------------------------------
    @action(
        registry,
        name="PutReference",
        from_states=("Executing",),
        to_state="Executing",
        guards={
            "fenced": "state.lease_held == 1",
            "reference_token_current": (
                "state.reference_owner_token == state.owner_token"
            ),
        },
        effects=(EffectSpec("put_reference"),),
        durable_fields=("reference_present", "reference_owner_token"),
        faults=("stale_owner", "metadata_read_failed"),
        tests=(
            "test_put_reference_refuses_stale_owner",
            "test_put_reference_records_current_owner",
        ),
        writes=("reference_present", "reference_owner_token"),
        env_action="K8sPutReferenceEffect",
    )
    def put_reference(ctx: ActionContext) -> EffectResult:
        return _call(
            ctx,
            "put_reference",
            owner_token=ctx.state.owner_token,
        )

    # ------------------------------------------------------------------
    # ResolveEgress
    # ------------------------------------------------------------------
    @action(
        registry,
        name="ResolveEgress",
        from_states=("Executing",),
        to_state="Executing",
        guards={"fenced": "state.lease_held == 1"},
        effects=(EffectSpec("resolve_egress"),),
        durable_fields=(
            "egress_accepted",
            "egress_global",
            "egress_address_count",
        ),
        faults=(
            "dns_private_answer",
            "dns_multi_answer",
            "dns_metadata_answer",
        ),
        tests=(
            "test_resolve_egress_rejects_private_answer",
            "test_resolve_egress_accepts_global_answer",
        ),
        writes=(
            "egress_accepted",
            "egress_global",
            "egress_address_count",
        ),
        env_action="K8sResolveEgressEffect",
    )
    def resolve_egress(ctx: ActionContext) -> EffectResult:
        return _call(ctx, "resolve_egress")

    # ------------------------------------------------------------------
    # Invariants
    # ------------------------------------------------------------------
    @invariant(
        registry,
        name="SingleWriter",
        expr="state.writers <= 1",
        scope="claim",
        message="at most one logical writer may own a claim",
        durable_fields=("writers",),
        faults=("create_lost", "create_duplicate", "lingering_pod"),
        tests=("test_single_writer_invariant_rejects_two_writers",),
    )
    def single_writer(state: LifecycleState) -> bool:
        return state.writers <= 1

    @invariant(
        registry,
        name="KnownClaimIdentity",
        expr=(
            "state.claim_adopted == 0 "
            "or (state.claim_uid == state.observed_pvc_uid "
            "and state.claim_prepared == 1)"
        ),
        scope="claim",
        message="adoption requires the durable PVC UID and prepared marker",
        durable_fields=(
            "claim_adopted",
            "claim_uid",
            "observed_pvc_uid",
            "claim_prepared",
        ),
        faults=("pvc_uid_reuse", "metadata_read_failed"),
        tests=("test_known_claim_identity_rejects_adopted_uid_mismatch",),
    )
    def known_claim_identity(state: LifecycleState) -> bool:
        return state.claim_adopted == 0 or (
            state.claim_uid == state.observed_pvc_uid
            and state.claim_prepared == 1
        )

    @invariant(
        registry,
        name="NoUnresolvedIntent",
        expr='state.unresolved_jobs == 0 or state.job_status == "unknown"',
        scope="execution",
        message="an unknown create intent must stay unknown until reconciled",
        durable_fields=("unresolved_jobs", "job_status"),
        faults=("create_lost",),
        tests=("test_no_unresolved_intent_rejects_unresolved_active_job",),
    )
    def no_unresolved_intent(state: LifecycleState) -> bool:
        return state.unresolved_jobs == 0 or state.job_status == "unknown"

    @invariant(
        registry,
        name="QuiescentExport",
        expr="state.archive_complete == 0 or state.writers == 0",
        scope="export",
        message="no export while a writer can still write",
        durable_fields=("archive_complete", "writers"),
        faults=("lingering_pod", "partial_archive"),
        tests=("test_quiescent_export_rejects_complete_archive_with_writer",),
    )
    def quiescent_export(state: LifecycleState) -> bool:
        return state.archive_complete == 0 or state.writers == 0

    @invariant(
        registry,
        name="CompletedCleanup",
        expr=(
            'state.lifecycle_state != "Closed" '
            "or (state.delete_observed == 1 "
            'and state.job_status == "gone" '
            'and state.pod_status == "gone" '
            "and state.claim_deleted == 1 "
            "and state.policy_present == 0)"
        ),
        scope="cleanup",
        message="a delete is complete only when it is observed gone",
        durable_fields=(
            "delete_observed",
            "job_status",
            "pod_status",
            "claim_deleted",
            "policy_present",
        ),
        faults=("delete_delayed", "delete_lost", "metadata_read_failed"),
        tests=("test_completed_cleanup_rejects_closed_with_unobserved_delete",),
    )
    def completed_cleanup(state: LifecycleState) -> bool:
        return state.lifecycle_state != "Closed" or (
            state.delete_observed == 1
            and state.job_status == "gone"
            and state.pod_status == "gone"
            and state.claim_deleted == 1
            and state.policy_present == 0
        )

    @invariant(
        registry,
        name="CompleteArchive",
        expr=(
            "state.archive_complete == 0 "
            "or (state.archive_entries == state.expected_entries "
            'and state.archive_metadata_status == "ok")'
        ),
        scope="export",
        message="a complete baseline never omits entries",
        durable_fields=(
            "archive_complete",
            "archive_entries",
            "expected_entries",
        ),
        faults=("partial_archive", "metadata_read_failed"),
        tests=("test_complete_archive_rejects_partial_entries",),
    )
    def complete_archive(state: LifecycleState) -> bool:
        return state.archive_complete == 0 or (
            state.archive_entries == state.expected_entries
            and state.archive_metadata_status == "ok"
        )

    @invariant(
        registry,
        name="GlobalEgress",
        expr=(
            "state.egress_accepted == 0 "
            "or (state.egress_global == 1 "
            "and state.egress_address_count > 0)"
        ),
        scope="egress",
        message="only globally routable resolved addresses are accepted",
        durable_fields=(
            "egress_accepted",
            "egress_global",
            "egress_address_count",
        ),
        faults=(
            "dns_private_answer",
            "dns_multi_answer",
            "dns_metadata_answer",
        ),
        tests=("test_global_egress_rejects_private_accept",),
    )
    def global_egress(state: LifecycleState) -> bool:
        return state.egress_accepted == 0 or (
            state.egress_global == 1 and state.egress_address_count > 0
        )

    @invariant(
        registry,
        name="FencedMutation",
        expr="state.mutations_after_lease_loss == 0",
        scope="lease",
        message="no destructive mutation after lease loss",
        durable_fields=("mutations_after_lease_loss",),
        faults=("lease_expired", "delete_delayed"),
        tests=("test_fenced_mutation_rejects_mutation_after_loss",),
    )
    def fenced_mutation(state: LifecycleState) -> bool:
        return state.mutations_after_lease_loss == 0

    @invariant(
        registry,
        name="StaleOwner",
        expr=(
            "state.reference_present == 0 "
            "or state.reference_owner_token == state.owner_token"
        ),
        scope="reference",
        message="reference mutations require the current owner token",
        durable_fields=(
            "reference_present",
            "reference_owner_token",
            "owner_token",
        ),
        faults=("stale_owner",),
        tests=("test_stale_owner_rejects_reference_with_old_token",),
    )
    def stale_owner(state: LifecycleState) -> bool:
        return (
            state.reference_present == 0
            or state.reference_owner_token == state.owner_token
        )

    @invariant(
        registry,
        name="NoOrphanPolicy",
        expr=(
            "state.policy_present == 1 "
            'or (state.job_status == "gone" and state.pod_status == "gone")'
        ),
        scope="egress",
        message="policy removal waits for jobs and pods to be gone",
        durable_fields=("policy_present", "job_status", "pod_status"),
        faults=("policy_lingering", "delete_delayed"),
        tests=("test_no_orphan_policy_rejects_policy_removed_with_active_job",),
    )
    def no_orphan_policy(state: LifecycleState) -> bool:
        return state.policy_present == 1 or (
            state.job_status == "gone" and state.pod_status == "gone"
        )

    return registry.finalize()


REGISTRY = build_example_registry()


def make_engine() -> LifecycleEngine:
    return LifecycleEngine(
        REGISTRY,
        FaultInjectingGateway(),
        initial_state(),
    )
