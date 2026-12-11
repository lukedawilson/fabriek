"""Fault matrix tests: each known failure has a negative test."""

import pytest

from lifecycle_core.contracts import LifecycleContractError
from lifecycle_core.example import REGISTRY, make_engine


def _prepared():
    engine = make_engine()
    engine.execute("PrepareClaim")
    return engine


def _executing(create_fault=None):
    engine = _prepared()
    engine.execute("CreateJob", fault=create_fault)
    return engine


def _cleaning(complete_job=True):
    engine = _executing()
    if complete_job:
        engine.execute("CompleteJob")
    engine.execute("BeginCleanup")
    return engine


def _assert_invariants(engine):
    for spec in REGISTRY.invariants:
        assert spec.predicate.evaluate(engine.state), spec.name


def _assert_refused(engine, action, fault=None):
    before = engine.state.as_dict()
    with pytest.raises(LifecycleContractError):
        engine.execute(action, fault=fault)
    assert engine.state.as_dict() == before


def test_prepare_claim_fails_closed_on_metadata_error():
    engine = make_engine()
    engine.execute("PrepareClaim", fault="metadata_read_failed")
    assert engine.state.lifecycle_state == "Quarantined"
    assert engine.state.claim_adopted == 0
    assert engine.state.claim_prepared == 0
    _assert_invariants(engine)


def test_prepare_claim_rejects_uid_mismatch():
    engine = make_engine()
    engine.execute("PrepareClaim", fault="pvc_uid_reuse")
    assert engine.state.lifecycle_state == "Quarantined"
    assert engine.state.claim_adopted == 0
    assert engine.state.observed_pvc_uid != engine.state.claim_uid
    _assert_invariants(engine)


def test_create_job_lost_response_blocks_second_writer():
    engine = _executing(create_fault="create_lost")
    assert engine.state.job_status == "unknown"
    assert engine.state.unresolved_jobs == 1
    assert engine.state.writers == 0
    _assert_refused(engine, "CreateJob")
    _assert_invariants(engine)


def test_create_job_guard_rejects_unknown_intent():
    engine = _prepared()
    engine.state.unresolved_jobs = 1
    engine.state.job_status = "unknown"
    _assert_refused(engine, "CreateJob")
    _assert_invariants(engine)


def test_reconcile_job_keeps_unknown_on_metadata_failure():
    engine = _executing(create_fault="create_lost")
    engine.execute("ReconcileJob", fault="metadata_read_failed")
    assert engine.state.job_status == "unknown"
    assert engine.state.unresolved_jobs == 1
    assert engine.state.writers == 0
    _assert_invariants(engine)


def test_reconcile_job_observes_active_job():
    engine = _executing(create_fault="create_lost")
    engine.execute("ReconcileJob")
    assert engine.state.job_status == "active"
    assert engine.state.unresolved_jobs == 0
    assert engine.state.writers == 1
    _assert_invariants(engine)


def test_complete_job_lingering_pod_keeps_writer():
    engine = _executing()
    engine.execute("CompleteJob", fault="lingering_pod")
    assert engine.state.job_status == "succeeded"
    assert engine.state.pod_status == "terminating"
    assert engine.state.writers == 1
    _assert_invariants(engine)


def test_complete_job_success_clears_writer():
    engine = _executing()
    engine.execute("CompleteJob")
    assert engine.state.job_status == "succeeded"
    assert engine.state.pod_status == "gone"
    assert engine.state.writers == 0
    _assert_invariants(engine)


def test_export_partial_archive_quarantines():
    engine = _executing()
    engine.execute("CompleteJob")
    engine.execute("Export", fault="partial_archive")
    assert engine.state.lifecycle_state == "Quarantined"
    assert engine.state.archive_complete == 0
    _assert_invariants(engine)


def test_export_refuses_while_writer_active():
    engine = _executing()
    _assert_refused(engine, "Export")
    _assert_invariants(engine)


def test_begin_cleanup_requires_fenced_lease():
    engine = _executing()
    engine.execute("LoseLease")
    assert engine.state.lifecycle_state == "Quarantined"
    _assert_refused(engine, "BeginCleanup")
    _assert_invariants(engine)


def test_begin_cleanup_rejects_unknown_intent():
    engine = _executing(create_fault="create_lost")
    _assert_refused(engine, "BeginCleanup")
    _assert_invariants(engine)


def test_delete_job_accepted_is_not_completion():
    engine = _cleaning()
    engine.execute("DeleteJob", fault="delete_delayed")
    assert engine.state.delete_accepted == 1
    assert engine.state.job_status == "terminating"
    engine.execute("ConfirmCleanup", fault="delete_delayed")
    assert engine.state.lifecycle_state == "Cleaning"
    assert engine.state.delete_observed == 0
    _assert_invariants(engine)


def test_delete_job_refuses_after_lease_loss():
    engine = _cleaning()
    engine.execute("LoseLease")
    engine.state.lifecycle_state = "Cleaning"
    _assert_refused(engine, "DeleteJob")
    _assert_invariants(engine)


def test_delete_pod_lingering_keeps_writer():
    engine = _cleaning(complete_job=False)
    engine.execute("DeleteJob")
    engine.execute("DeletePod", fault="lingering_pod")
    assert engine.state.pod_status == "terminating"
    assert engine.state.writers == 1
    _assert_invariants(engine)


def test_delete_pod_refuses_while_job_active():
    engine = _cleaning(complete_job=False)
    _assert_refused(engine, "DeletePod")
    _assert_invariants(engine)


def test_delete_claim_refuses_reused_uid():
    engine = _executing()
    engine.execute("RefreshClaimMetadata", fault="pvc_uid_reuse")
    engine.state.lifecycle_state = "Cleaning"
    _assert_refused(engine, "DeleteClaim")
    _assert_invariants(engine)


def test_delete_claim_marks_claim_deleted():
    engine = _cleaning()
    engine.execute("DeleteClaim")
    assert engine.state.claim_deleted == 1
    assert engine.state.delete_accepted == 1
    _assert_invariants(engine)


def test_delete_policy_waits_for_resources():
    engine = _cleaning(complete_job=False)
    _assert_refused(engine, "DeletePolicy")
    _assert_invariants(engine)


def test_delete_policy_refuses_after_lease_loss():
    engine = _cleaning()
    engine.execute("LoseLease")
    engine.state.lifecycle_state = "Cleaning"
    _assert_refused(engine, "DeletePolicy")
    _assert_invariants(engine)


def test_confirm_cleanup_requires_observed_gone():
    engine = _cleaning(complete_job=False)
    engine.execute("DeleteJob")
    engine.execute("ConfirmCleanup")
    assert engine.state.lifecycle_state == "Cleaning"
    assert engine.state.delete_observed == 0
    _assert_invariants(engine)


def test_confirm_cleanup_fails_closed_on_metadata_error():
    engine = _cleaning()
    engine.execute("DeleteJob")
    engine.execute("DeleteClaim")
    engine.execute("DeletePolicy")
    engine.execute("ConfirmCleanup", fault="metadata_read_failed")
    assert engine.state.lifecycle_state == "Cleaning"
    assert engine.state.delete_observed == 0
    _assert_invariants(engine)


def test_confirm_cleanup_closes_only_after_all_observations():
    engine = _cleaning()
    engine.execute("DeleteJob", fault="delete_delayed")
    engine.execute("DeleteClaim")
    _assert_refused(engine, "DeletePolicy")
    engine.execute("DeleteJob")
    engine.execute("DeletePolicy")
    engine.execute("ConfirmCleanup")
    assert engine.state.lifecycle_state == "Closed"
    assert engine.state.delete_observed == 1
    _assert_invariants(engine)


def test_lose_lease_quarantines_and_blocks_deletes():
    engine = _cleaning()
    engine.execute("LoseLease")
    assert engine.state.lifecycle_state == "Quarantined"
    assert engine.state.lease_held == 0
    _assert_refused(engine, "DeleteJob")
    _assert_invariants(engine)


def test_refresh_claim_metadata_quarantines_on_uid_reuse():
    engine = _executing()
    engine.execute("RefreshClaimMetadata", fault="pvc_uid_reuse")
    assert engine.state.lifecycle_state == "Quarantined"
    assert engine.state.claim_adopted == 0
    _assert_invariants(engine)


def test_refresh_claim_metadata_keeps_identity_when_unchanged():
    engine = _executing()
    engine.execute("RefreshClaimMetadata")
    assert engine.state.lifecycle_state == "Executing"
    assert engine.state.claim_adopted == 1
    assert engine.state.claim_uid == engine.state.observed_pvc_uid
    _assert_invariants(engine)


def test_put_reference_refuses_stale_owner():
    engine = _executing()
    result = engine.execute("PutReference", fault="stale_owner")
    assert result.outcome == "failed"
    assert engine.state.reference_present == 0
    _assert_invariants(engine)


def test_put_reference_records_current_owner():
    engine = _executing()
    engine.execute("PutReference")
    assert engine.state.reference_present == 1
    assert engine.state.reference_owner_token == engine.state.owner_token
    _assert_invariants(engine)


def test_resolve_egress_rejects_private_answer():
    engine = _executing()
    engine.execute("ResolveEgress", fault="dns_private_answer")
    assert engine.state.egress_accepted == 0
    assert engine.state.egress_global == 0
    _assert_invariants(engine)


def test_resolve_egress_rejects_multi_answer():
    engine = _executing()
    engine.execute("ResolveEgress", fault="dns_multi_answer")
    assert engine.state.egress_accepted == 0
    assert engine.state.egress_address_count == 2
    _assert_invariants(engine)


def test_resolve_egress_accepts_global_answer():
    engine = _executing()
    engine.execute("ResolveEgress")
    assert engine.state.egress_accepted == 1
    assert engine.state.egress_global == 1
    assert engine.state.egress_address_count == 1
    _assert_invariants(engine)
