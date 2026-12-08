"""Unit-15: deterministic, label-scoped resource identity."""

from __future__ import annotations

import re

from fabriek.plugin import BackendOpenRequest

from fabriek_kubernetes.identity import ResourceIdentity, compute_scope
from fabriek_kubernetes.settings import KubernetesSettings

_DNS = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_IMAGE = "step@sha256:" + "a" * 64


def _settings(**overrides):
    base = dict(kubeconfig_path="/tmp/k", namespace="fabriek",
                service_account="runner", image=_IMAGE,
                transfer_image="t@sha256:" + "b" * 64,
                storage_class="standard")
    base.update(overrides)
    return KubernetesSettings(**base)


def _request(workspace, run="run-abcdef", pipeline="/p/pipeline.yaml"):
    return BackendOpenRequest(
        run_id=run, workspace=workspace, state_dir=workspace,
        metadata={"pipeline_path": pipeline})


def test_scope_is_stable_for_the_same_inputs(tmp_path):
    first = compute_scope(workspace=str(tmp_path), pipeline_path="/p",
                          namespace="fabriek", run_scope=None)
    second = compute_scope(workspace=str(tmp_path), pipeline_path="/p",
                           namespace="fabriek", run_scope=None)
    assert first == second


def test_scope_changes_with_run_scope(tmp_path):
    first = compute_scope(workspace=str(tmp_path), pipeline_path="/p",
                          namespace="fabriek", run_scope=None)
    second = compute_scope(workspace=str(tmp_path), pipeline_path="/p",
                           namespace="fabriek", run_scope="nightly")
    assert first != second


def test_names_are_dns_safe_bounded_and_deterministic(tmp_path):
    identity = ResourceIdentity.create(_request(str(tmp_path)), _settings())
    name = identity.name("step-job", step="Development", execution=3)
    assert identity.name("step-job", step="Development", execution=3) == name
    assert len(name) <= 63
    assert _DNS.match(name)


def test_labels_and_selector_carry_full_identity(tmp_path):
    identity = ResourceIdentity.create(_request(str(tmp_path)), _settings())
    labels = identity.labels("job", step="dev", execution=2)
    assert labels["fabriek.io/scope"] == identity.scope
    assert labels["fabriek.io/run"] == identity.run
    assert labels["fabriek.io/session"] == identity.session
    assert labels["fabriek.io/role"] == "job"
    selector = identity.selector(role="job")
    for part in ("fabriek.io/scope=", "fabriek.io/run=",
                 "fabriek.io/session=", "fabriek.io/role=job"):
        assert part in selector


def test_run_label_never_ends_with_a_hyphen(tmp_path):
    identity = ResourceIdentity.create(
        _request(str(tmp_path), run="a" * 15 + "-b"), _settings())
    label = identity.labels("job")["fabriek.io/run"]
    assert label and not label.endswith("-")
    assert _DNS.match(label)


def test_step_label_never_ends_with_a_hyphen(tmp_path):
    identity = ResourceIdentity.create(_request(str(tmp_path)), _settings())
    step = "a" * 62 + "-b"
    label = identity.labels("job", step=step)["fabriek.io/step"]
    assert label and not label.endswith("-")
    assert _DNS.match(label)
    assert f"fabriek.io/step={label}" in identity.selector(step=step)
