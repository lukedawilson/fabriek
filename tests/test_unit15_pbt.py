"""Unit-15: Hypothesis properties for pure mappings and invariants."""

from __future__ import annotations

import re

from hypothesis import given, strategies as st

from fabriek.plugin import BackendOpenRequest

from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.settings import KubernetesSettings, format_size, parse_size
from fabriek_kubernetes.workspace.volume import PreservationDecision, plan_size

_DNS = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_SETTINGS = KubernetesSettings(
    namespace="fabriek", service_account="runner",
    image="step@sha256:" + "a" * 64,
    transfer_image="t@sha256:" + "b" * 64, storage_class="standard")


@given(st.text(min_size=1, max_size=60))
def test_resource_name_is_always_dns_safe_and_bounded(step):
    request = BackendOpenRequest(run_id="run-1", workspace="/tmp/ws",
                                 state_dir="/tmp/state")
    identity = ResourceIdentity.create(request, _SETTINGS)
    name = identity.name("job", step=step, execution=7)
    assert len(name) <= 63
    assert _DNS.match(name)


@given(st.integers(min_value=0, max_value=10**13))
def test_plan_size_admits_the_estimate_with_headroom(estimate):
    planned = plan_size(estimate)
    assert parse_size(planned) >= estimate
    assert parse_size(planned) >= 1024**3
    assert format_size(parse_size(planned)) == planned


@given(st.booleans(), st.booleans(), st.booleans())
def test_preservation_decision_matches_the_matrix(job_started, export_completed,
                                                  abandoned):
    decision = PreservationDecision(
        workspace_unique=job_started, export_completed=export_completed,
        abandoned=abandoned, job_started=job_started)
    expected = (not job_started) or export_completed or abandoned
    assert decision.delete_allowed is expected
