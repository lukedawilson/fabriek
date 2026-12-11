---- MODULE Lifecycle ----
\* Generated from the lifecycle registry. Do not edit by hand.
\*
\* Contract ID mapping:
\* contract action: PrepareClaim
\* tla action: PrepareClaim
\* contract action: CreateJob
\* tla action: CreateJob
\* contract action: ReconcileJob
\* tla action: ReconcileJob
\* contract action: CompleteJob
\* tla action: CompleteJob
\* contract action: Export
\* tla action: Export
\* contract action: BeginCleanup
\* tla action: BeginCleanup
\* contract action: DeleteJob
\* tla action: DeleteJob
\* contract action: DeletePod
\* tla action: DeletePod
\* contract action: DeleteClaim
\* tla action: DeleteClaim
\* contract action: DeletePolicy
\* tla action: DeletePolicy
\* contract action: ConfirmCleanup
\* tla action: ConfirmCleanup
\* contract action: LoseLease
\* tla action: LoseLease
\* contract action: RefreshClaimMetadata
\* tla action: RefreshClaimMetadata
\* contract action: PutReference
\* tla action: PutReference
\* contract action: ResolveEgress
\* tla action: ResolveEgress
\* contract invariant: SingleWriter
\* tla invariant: SingleWriter
\* contract invariant: KnownClaimIdentity
\* tla invariant: KnownClaimIdentity
\* contract invariant: NoUnresolvedIntent
\* tla invariant: NoUnresolvedIntent
\* contract invariant: QuiescentExport
\* tla invariant: QuiescentExport
\* contract invariant: CompletedCleanup
\* tla invariant: CompletedCleanup
\* contract invariant: CompleteArchive
\* tla invariant: CompleteArchive
\* contract invariant: GlobalEgress
\* tla invariant: GlobalEgress
\* contract invariant: FencedMutation
\* tla invariant: FencedMutation
\* contract invariant: StaleOwner
\* tla invariant: StaleOwner
\* contract invariant: NoOrphanPolicy
\* tla invariant: NoOrphanPolicy

EXTENDS Naturals, KubernetesEnv, FilesystemEnv

VARIABLES
    \* @type: Str;
    lifecycle_state,
    \* @type: Int;
    expected_entries

\* Environment variables declared by the hand-written modules:
\*   KubernetesEnv: claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss
\*   FilesystemEnv: archive_status, archive_entries, archive_complete, archive_metadata_status

vars == <<
    lifecycle_state,
    expected_entries,
    claim_uid,
    claim_prepared,
    claim_adopted,
    claim_deleted,
    job_status,
    pod_status,
    pvc_uid,
    observed_pvc_uid,
    egress_accepted,
    egress_global,
    egress_address_count,
    delete_accepted,
    delete_observed,
    lease_held,
    owner_token,
    reference_present,
    reference_owner_token,
    policy_present,
    unresolved_jobs,
    writers,
    mutations_after_lease_loss,
    archive_status,
    archive_entries,
    archive_complete,
    archive_metadata_status
>>

Init ==
    /\ lifecycle_state = "Empty"
    /\ expected_entries = 3
    /\ K8sInit
    /\ FsInit

\* BEGIN ACTION PrepareClaim
\* contract action: PrepareClaim
\* tla action: PrepareClaim
PrepareClaim ==
    /\ lifecycle_state \in {"Empty"}
    /\ (claim_adopted = 0)
    /\ (writers = 0)
    /\ K8sPrepareClaimEffect
    /\ lifecycle_state' = IF (claim_prepared' = 0) THEN "Quarantined" ELSE "Prepared"
    /\ UNCHANGED <<expected_entries, claim_deleted, job_status, pod_status, pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, unresolved_jobs, writers, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION PrepareClaim

\* BEGIN ACTION CreateJob
\* contract action: CreateJob
\* tla action: CreateJob
CreateJob ==
    /\ lifecycle_state \in {"Prepared"}
    /\ ((claim_adopted = 1) /\ (claim_uid = observed_pvc_uid) /\ (claim_prepared = 1))
    /\ (unresolved_jobs = 0)
    /\ (lease_held = 1)
    /\ K8sCreateJobEffect
    /\ lifecycle_state' = "Executing"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION CreateJob

\* BEGIN ACTION ReconcileJob
\* contract action: ReconcileJob
\* tla action: ReconcileJob
ReconcileJob ==
    /\ lifecycle_state \in {"Executing"}
    /\ (job_status = "unknown")
    /\ K8sReconcileJobEffect
    /\ lifecycle_state' = "Executing"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION ReconcileJob

\* BEGIN ACTION CompleteJob
\* contract action: CompleteJob
\* tla action: CompleteJob
CompleteJob ==
    /\ lifecycle_state \in {"Executing"}
    /\ (job_status = "active")
    /\ (lease_held = 1)
    /\ K8sCompleteJobEffect
    /\ lifecycle_state' = "Executing"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION CompleteJob

\* BEGIN ACTION Export
\* contract action: Export
\* tla action: Export
Export ==
    /\ lifecycle_state \in {"Executing"}
    /\ ((writers = 0) /\ (pod_status = "gone"))
    /\ ((job_status = "succeeded") \/ (job_status = "gone"))
    /\ (expected_entries > 0)
    /\ (lease_held = 1)
    /\ FsExportEffect(expected_entries)
    /\ lifecycle_state' = IF (archive_complete' = 0) THEN "Quarantined" ELSE "Exported"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss>>
\* END ACTION Export

\* BEGIN ACTION BeginCleanup
\* contract action: BeginCleanup
\* tla action: BeginCleanup
BeginCleanup ==
    /\ lifecycle_state \in {"Executing", "Exported", "Quarantined"}
    /\ (lease_held = 1)
    /\ (unresolved_jobs = 0)
    /\ K8sBeginCleanupEffect
    /\ lifecycle_state' = "Cleaning"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION BeginCleanup

\* BEGIN ACTION DeleteJob
\* contract action: DeleteJob
\* tla action: DeleteJob
DeleteJob ==
    /\ lifecycle_state \in {"Cleaning"}
    /\ (lease_held = 1)
    /\ (unresolved_jobs = 0)
    /\ (job_status # "gone")
    /\ K8sDeleteJobEffect
    /\ lifecycle_state' = "Cleaning"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION DeleteJob

\* BEGIN ACTION DeletePod
\* contract action: DeletePod
\* tla action: DeletePod
DeletePod ==
    /\ lifecycle_state \in {"Cleaning"}
    /\ (lease_held = 1)
    /\ (job_status # "active")
    /\ (pod_status # "gone")
    /\ K8sDeletePodEffect
    /\ lifecycle_state' = "Cleaning"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION DeletePod

\* BEGIN ACTION DeleteClaim
\* contract action: DeleteClaim
\* tla action: DeleteClaim
DeleteClaim ==
    /\ lifecycle_state \in {"Cleaning"}
    /\ (lease_held = 1)
    /\ ((claim_adopted = 1) /\ (claim_uid = observed_pvc_uid) /\ (claim_prepared = 1))
    /\ (claim_deleted = 0)
    /\ K8sDeleteClaimEffect
    /\ lifecycle_state' = "Cleaning"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION DeleteClaim

\* BEGIN ACTION DeletePolicy
\* contract action: DeletePolicy
\* tla action: DeletePolicy
DeletePolicy ==
    /\ lifecycle_state \in {"Cleaning"}
    /\ (lease_held = 1)
    /\ (writers = 0)
    /\ ((job_status = "gone") /\ (pod_status = "gone"))
    /\ (policy_present = 1)
    /\ K8sDeletePolicyEffect
    /\ lifecycle_state' = "Cleaning"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, unresolved_jobs, writers, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION DeletePolicy

\* BEGIN ACTION ConfirmCleanup
\* contract action: ConfirmCleanup
\* tla action: ConfirmCleanup
ConfirmCleanup ==
    /\ lifecycle_state \in {"Cleaning"}
    /\ (lease_held = 1)
    /\ (delete_accepted = 1)
    /\ K8sConfirmCleanupEffect
    /\ lifecycle_state' = IF (delete_observed' = 0) THEN "Cleaning" ELSE "Closed"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION ConfirmCleanup

\* BEGIN ACTION LoseLease
\* contract action: LoseLease
\* tla action: LoseLease
LoseLease ==
    /\ lifecycle_state \in {"Executing", "Cleaning"}
    /\ (lease_held = 1)
    /\ K8sLoseLeaseEffect
    /\ lifecycle_state' = "Quarantined"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION LoseLease

\* BEGIN ACTION RefreshClaimMetadata
\* contract action: RefreshClaimMetadata
\* tla action: RefreshClaimMetadata
RefreshClaimMetadata ==
    /\ lifecycle_state \in {"Executing"}
    /\ (claim_adopted = 1)
    /\ K8sRefreshClaimMetadataEffect
    /\ lifecycle_state' = IF (claim_prepared' = 0) THEN "Quarantined" ELSE "Executing"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_deleted, job_status, pod_status, pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION RefreshClaimMetadata

\* BEGIN ACTION PutReference
\* contract action: PutReference
\* tla action: PutReference
PutReference ==
    /\ lifecycle_state \in {"Executing"}
    /\ (lease_held = 1)
    /\ (reference_owner_token = owner_token)
    /\ K8sPutReferenceEffect
    /\ lifecycle_state' = "Executing"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, egress_accepted, egress_global, egress_address_count, delete_accepted, delete_observed, lease_held, owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION PutReference

\* BEGIN ACTION ResolveEgress
\* contract action: ResolveEgress
\* tla action: ResolveEgress
ResolveEgress ==
    /\ lifecycle_state \in {"Executing"}
    /\ (lease_held = 1)
    /\ K8sResolveEgressEffect
    /\ lifecycle_state' = "Executing"
    /\ UNCHANGED <<expected_entries, claim_uid, claim_prepared, claim_adopted, claim_deleted, job_status, pod_status, pvc_uid, observed_pvc_uid, delete_accepted, delete_observed, lease_held, owner_token, reference_present, reference_owner_token, policy_present, unresolved_jobs, writers, mutations_after_lease_loss, archive_status, archive_entries, archive_complete, archive_metadata_status>>
\* END ACTION ResolveEgress

Next ==
    \/ PrepareClaim
    \/ CreateJob
    \/ ReconcileJob
    \/ CompleteJob
    \/ Export
    \/ BeginCleanup
    \/ DeleteJob
    \/ DeletePod
    \/ DeleteClaim
    \/ DeletePolicy
    \/ ConfirmCleanup
    \/ LoseLease
    \/ RefreshClaimMetadata
    \/ PutReference
    \/ ResolveEgress

Spec == Init /\ [][Next]_vars

\* BEGIN INVARIANT SingleWriter
\* contract invariant: SingleWriter
\* tla invariant: SingleWriter
SingleWriter == (writers =< 1)
\* END INVARIANT SingleWriter

\* BEGIN INVARIANT KnownClaimIdentity
\* contract invariant: KnownClaimIdentity
\* tla invariant: KnownClaimIdentity
KnownClaimIdentity == ((claim_adopted = 0) \/ ((claim_uid = observed_pvc_uid) /\ (claim_prepared = 1)))
\* END INVARIANT KnownClaimIdentity

\* BEGIN INVARIANT NoUnresolvedIntent
\* contract invariant: NoUnresolvedIntent
\* tla invariant: NoUnresolvedIntent
NoUnresolvedIntent == ((unresolved_jobs = 0) \/ (job_status = "unknown"))
\* END INVARIANT NoUnresolvedIntent

\* BEGIN INVARIANT QuiescentExport
\* contract invariant: QuiescentExport
\* tla invariant: QuiescentExport
QuiescentExport == ((archive_complete = 0) \/ (writers = 0))
\* END INVARIANT QuiescentExport

\* BEGIN INVARIANT CompletedCleanup
\* contract invariant: CompletedCleanup
\* tla invariant: CompletedCleanup
CompletedCleanup == ((lifecycle_state # "Closed") \/ ((delete_observed = 1) /\ (job_status = "gone") /\ (pod_status = "gone") /\ (claim_deleted = 1) /\ (policy_present = 0)))
\* END INVARIANT CompletedCleanup

\* BEGIN INVARIANT CompleteArchive
\* contract invariant: CompleteArchive
\* tla invariant: CompleteArchive
CompleteArchive == ((archive_complete = 0) \/ ((archive_entries = expected_entries) /\ (archive_metadata_status = "ok")))
\* END INVARIANT CompleteArchive

\* BEGIN INVARIANT GlobalEgress
\* contract invariant: GlobalEgress
\* tla invariant: GlobalEgress
GlobalEgress == ((egress_accepted = 0) \/ ((egress_global = 1) /\ (egress_address_count > 0)))
\* END INVARIANT GlobalEgress

\* BEGIN INVARIANT FencedMutation
\* contract invariant: FencedMutation
\* tla invariant: FencedMutation
FencedMutation == (mutations_after_lease_loss = 0)
\* END INVARIANT FencedMutation

\* BEGIN INVARIANT StaleOwner
\* contract invariant: StaleOwner
\* tla invariant: StaleOwner
StaleOwner == ((reference_present = 0) \/ (reference_owner_token = owner_token))
\* END INVARIANT StaleOwner

\* BEGIN INVARIANT NoOrphanPolicy
\* contract invariant: NoOrphanPolicy
\* tla invariant: NoOrphanPolicy
NoOrphanPolicy == ((policy_present = 1) \/ ((job_status = "gone") /\ (pod_status = "gone")))
\* END INVARIANT NoOrphanPolicy

====
