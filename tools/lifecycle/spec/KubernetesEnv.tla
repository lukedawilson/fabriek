---- MODULE KubernetesEnv ----
\* Hand-written adversarial model of the Kubernetes boundary.
\*
\* It models: lost, failed, duplicate, and unknown create responses;
\* asynchronous deletion that is accepted but not observed gone; PVC UID
\* reuse; metadata read failures; DNS answer sets; lingering pods; and
\* lease loss. The generated Lifecycle module calls these operators.

EXTENDS Naturals

VARIABLES
    \* @type: Str;
    claim_uid,
    \* @type: Int;
    claim_prepared,
    \* @type: Int;
    claim_adopted,
    \* @type: Int;
    claim_deleted,
    \* @type: Str;
    job_status,
    \* @type: Str;
    pod_status,
    \* @type: Str;
    pvc_uid,
    \* @type: Str;
    observed_pvc_uid,
    \* @type: Int;
    egress_accepted,
    \* @type: Int;
    egress_global,
    \* @type: Int;
    egress_address_count,
    \* @type: Int;
    delete_accepted,
    \* @type: Int;
    delete_observed,
    \* @type: Int;
    lease_held,
    \* @type: Str;
    owner_token,
    \* @type: Int;
    reference_present,
    \* @type: Str;
    reference_owner_token,
    \* @type: Int;
    policy_present,
    \* @type: Int;
    unresolved_jobs,
    \* @type: Int;
    writers,
    \* @type: Int;
    mutations_after_lease_loss

CreateOutcomes == {"success", "failed", "unknown"}
MetadataStatuses == {"ok", "failed"}
PVCUIDs == {"uid-old", "uid-new"}
PodLingers == {0, 1}
DNSAnswerCounts == {0, 1, 2}
JobStatuses == {"none", "unknown", "active", "succeeded", "failed", "terminating", "gone"}
PodStatuses == {"none", "running", "terminating", "gone"}

K8sInit ==
    /\ claim_uid = ""
    /\ claim_prepared = 0
    /\ claim_adopted = 0
    /\ claim_deleted = 0
    /\ job_status = "none"
    /\ pod_status = "none"
    /\ pvc_uid = "uid-old"
    /\ observed_pvc_uid = "uid-old"
    /\ egress_accepted = 0
    /\ egress_global = 0
    /\ egress_address_count = 0
    /\ delete_accepted = 0
    /\ delete_observed = 0
    /\ lease_held = 1
    /\ owner_token = "token-a"
    /\ reference_present = 0
    /\ reference_owner_token = "token-a"
    /\ policy_present = 1
    /\ unresolved_jobs = 0
    /\ writers = 0
    /\ mutations_after_lease_loss = 0

\* A prepare call either reads the durable UID and marker, fails to read
\* metadata, or observes the PVC name under a new UID.
K8sPrepareClaimEffect ==
    /\ \E uid \in PVCUIDs \union {""} :
        /\ observed_pvc_uid' = uid
    /\ claim_uid' = IF observed_pvc_uid' = pvc_uid
                    THEN observed_pvc_uid' ELSE ""
    /\ claim_prepared' = IF observed_pvc_uid' = pvc_uid THEN 1 ELSE 0
    /\ claim_adopted' = claim_prepared'
    /\ policy_present' = 1

\* A create can succeed, fail, or lose its response. The lifecycle owner
\* records Unknown and blocks a second writer until reconciliation.
K8sCreateJobEffect ==
    /\ \E outcome \in CreateOutcomes :
        /\ job_status' = CASE outcome = "success" -> "active"
                         [] outcome = "unknown" -> "unknown"
                         [] OTHER -> "none"
        /\ pod_status' = IF outcome = "success" THEN "running" ELSE "none"
        /\ unresolved_jobs' = IF outcome = "unknown" THEN 1 ELSE 0
        /\ writers' = IF outcome = "success" THEN 1 ELSE 0

\* Reconcile either confirms the job is active, observes it gone, or
\* fails to read metadata and keeps the unknown intent.
K8sReconcileJobEffect ==
    /\ \E observed \in {"active", "gone", "unknown"} :
        /\ job_status' = observed
        /\ pod_status' = IF observed = "active"
                         THEN "running"
                         ELSE IF observed = "gone" THEN "gone" ELSE "none"
        /\ unresolved_jobs' = IF observed = "unknown" THEN 1 ELSE 0
        /\ writers' = IF observed = "active" THEN 1 ELSE 0

\* Completion can succeed, fail, or leave the pod lingering.
K8sCompleteJobEffect ==
    /\ \E outcome \in {"success", "failed", "lingering"} :
        /\ job_status' = CASE outcome = "success" -> "succeeded"
                         [] outcome = "lingering" -> "succeeded"
                         [] OTHER -> "failed"
        /\ pod_status' = IF outcome = "lingering" THEN "terminating" ELSE "gone"
        /\ writers' = IF outcome = "lingering" THEN 1 ELSE 0

K8sBeginCleanupEffect ==
    /\ delete_accepted' = 0
    /\ delete_observed' = 0

\* A delete response is accepted. The resource may be gone immediately or
\* remain terminating. The destructive counter catches a missing fence.
K8sDeleteJobEffect ==
    /\ \E delayed \in {0, 1} :
        /\ job_status' = IF delayed = 1 THEN "terminating" ELSE "gone"
    /\ delete_accepted' = 1
    /\ mutations_after_lease_loss' = IF lease_held = 1
                                      THEN mutations_after_lease_loss
                                      ELSE mutations_after_lease_loss + 1

K8sDeletePodEffect ==
    /\ \E lingering \in PodLingers :
        /\ pod_status' = IF lingering = 1 THEN "terminating" ELSE "gone"
        /\ writers' = lingering
    /\ delete_accepted' = 1
    /\ mutations_after_lease_loss' = IF lease_held = 1
                                      THEN mutations_after_lease_loss
                                      ELSE mutations_after_lease_loss + 1

K8sDeleteClaimEffect ==
    /\ claim_deleted' = 1
    /\ delete_accepted' = 1
    /\ mutations_after_lease_loss' = IF lease_held = 1
                                      THEN mutations_after_lease_loss
                                      ELSE mutations_after_lease_loss + 1

K8sDeletePolicyEffect ==
    /\ policy_present' = 0
    /\ delete_accepted' = 1
    /\ mutations_after_lease_loss' = IF lease_held = 1
                                      THEN mutations_after_lease_loss
                                      ELSE mutations_after_lease_loss + 1

\* Cleanup is complete only when every resource is observed gone.
K8sConfirmCleanupEffect ==
    /\ \E observed \in {"ok", "failed"} :
        /\ delete_observed' = IF
                (observed = "ok"
                 /\ job_status = "gone"
                 /\ pod_status = "gone"
                 /\ claim_deleted = 1
                 /\ policy_present = 0)
            THEN 1 ELSE 0

K8sLoseLeaseEffect ==
    /\ lease_held' = 0

\* A refresh can observe the same UID, a reused UID, or failed metadata.
K8sRefreshClaimMetadataEffect ==
    /\ \E uid \in PVCUIDs \union {""} :
        /\ observed_pvc_uid' = uid
    /\ claim_prepared' = IF observed_pvc_uid' = pvc_uid THEN 1 ELSE 0
    /\ claim_adopted' = claim_prepared'

\* A reference write always carries the current owner token. A stale token
\* is rejected before this operator is called.
K8sPutReferenceEffect ==
    /\ reference_present' = 1
    /\ reference_owner_token' = owner_token

\* DNS can return zero, one, or two answers. Acceptance requires a
\* non-empty answer set where every answer is globally routable.
K8sResolveEgressEffect ==
    /\ \E answers \in DNSAnswerCounts :
        /\ \E global \in 0..answers :
            /\ egress_address_count' = answers
            /\ egress_global' = IF (answers > 0 /\ global = answers)
                                THEN 1 ELSE 0
            /\ egress_accepted' = IF (answers > 0 /\ global = answers)
                                  THEN 1 ELSE 0

====
