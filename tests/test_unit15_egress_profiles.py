"""Unit-15: named egress profiles and unsafe target rejection."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendConfigurationError, ExecutionRequest

from fabriek_kubernetes.egress.profiles import (
    EgressProfileCatalog,
    profile_digest,
)
from fabriek_kubernetes.settings import KubernetesSettings


def _settings(**overrides):
    base = dict(namespace="fabriek", service_account="runner",
                image="step@sha256:" + "a" * 64,
                transfer_image="t@sha256:" + "b" * 64,
                storage_class="standard", proxy_image="p@sha256:" + "c" * 64)
    base.update(overrides)
    return KubernetesSettings(**base)


def test_valid_profiles_parse_and_digest_is_stable():
    settings = _settings(egress_profiles={
        "internet": ["example.com", "api.example.com:443", "93.184.216.34:80"]})
    catalog = EgressProfileCatalog.from_settings(settings)
    profile = catalog.get("internet")
    assert [target.host for target in profile.targets] == [
        "example.com", "api.example.com", "93.184.216.34"]
    assert profile.digest == catalog.get("internet").digest


@pytest.mark.parametrize("target", [
    "10.0.0.0/8",
    "*.example.com",
    "http://example.com",
    "localhost:8080",
    "127.0.0.1",
    "169.254.1.1",
    "169.254.169.254",
    "svc.cluster.local",
    "kubernetes.default",
    "64:ff9b::1",
    "2002::1",
    "2001::1",
])
def test_unsafe_targets_are_rejected(target):
    with pytest.raises(BackendConfigurationError):
        EgressProfileCatalog.from_settings(_settings(
            egress_profiles={"bad": [target]}))


def test_ipv6_literals_parse_with_and_without_ports():
    settings = _settings(egress_profiles={
        "internet": ["2001:4860:4860::8888",
                     "[2001:4860:4860::8844]:443"]})
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    assert [(target.host, target.port) for target in profile.targets] == [
        ("2001:4860:4860::8888", None),
        ("2001:4860:4860::8844", 443),
    ]


@pytest.mark.parametrize("target", [
    "[2001:4860:4860::8888",
    "[2001:4860:4860::8888]bad",
    "[2001:4860:4860::8888]:notaport",
])
def test_invalid_ipv6_forms_are_rejected(target):
    with pytest.raises(BackendConfigurationError):
        EgressProfileCatalog.from_settings(_settings(
            egress_profiles={"bad": [target]}))


def test_profile_digest_includes_the_proxy_stack():
    first = EgressProfileCatalog.from_settings(_settings(
        egress_profiles={"internet": ["example.com:443"]},
        proxy_image="p@sha256:" + "a" * 64, proxy_port=8443)).get("internet")
    second = EgressProfileCatalog.from_settings(_settings(
        egress_profiles={"internet": ["example.com:443"]},
        proxy_image="p@sha256:" + "b" * 64, proxy_port=8443)).get("internet")
    third = EgressProfileCatalog.from_settings(_settings(
        egress_profiles={"internet": ["example.com:443"]},
        proxy_image="p@sha256:" + "a" * 64, proxy_port=9443)).get("internet")
    assert first.digest != second.digest
    assert first.digest != third.digest
    assert first.label_value != second.label_value


def test_request_egress_must_match_the_run_profile():
    catalog = EgressProfileCatalog.from_settings(_settings(
        egress_profiles={"internet": ["example.com:443"]},
        egress_profile="internet"))
    # A matching operator profile name is accepted.
    assert catalog.resolve_for_request(
        ExecutionRequest(command="true", egress="internet")).name == "internet"
    # A matching target spec (the shape core actually sends) is accepted.
    assert catalog.resolve_for_request(
        ExecutionRequest(command="true", egress="example.com:443")).name == "internet"
    # An unmatched target spec fails loudly instead of widening the run.
    with pytest.raises(BackendConfigurationError):
        catalog.resolve_for_request(
            ExecutionRequest(command="true", egress="other.example:443"))


def test_matching_targets_are_order_insensitive():
    catalog = EgressProfileCatalog.from_settings(_settings(
        egress_profiles={"internet": ["a.example:443", "b.example:443"]},
        egress_profile="internet"))
    profile = catalog.resolve_for_request(ExecutionRequest(
        command="true", egress="b.example:443,a.example:443"))
    assert profile.name == "internet"


def test_a_step_cannot_select_a_different_configured_profile():
    catalog = EgressProfileCatalog.from_settings(_settings(
        egress_profiles={"internet": ["example.com:443"],
                         "other": ["other.example:443"]},
        egress_profile="internet"))
    with pytest.raises(BackendConfigurationError):
        catalog.resolve_for_request(
            ExecutionRequest(command="true", egress="other"))


def test_a_profile_with_targets_requires_a_proxy_image():
    settings = _settings(
        proxy_image=None, egress_profiles={"internet": ["example.com:443"]})
    with pytest.raises(BackendConfigurationError):
        EgressProfileCatalog.from_settings(settings)


def test_digest_changes_with_targets():
    from fabriek_kubernetes.egress.profiles import EgressTarget

    assert profile_digest("p", ()) == profile_digest("p", ())
    a = (EgressTarget(host="a.example", port=443),)
    b = (EgressTarget(host="b.example", port=443),)
    assert profile_digest("p", a) != profile_digest("p", b)
    assert profile_digest("p", a) != profile_digest("p", ())
    assert profile_digest("q", a) != profile_digest("p", a)


def test_label_value_is_label_sized_and_stable():
    settings = _settings(egress_profiles={"internet": ["example.com:443"]})
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    assert len(profile.label_value) <= 63
    assert len(profile.label_value) == 32
    assert len(profile.digest) == 64
    assert profile.label_value == profile.digest[:32]


@pytest.mark.parametrize("target", [
    "10.0.0.1",
    "192.168.1.1",
    "172.16.0.1",
    "fd00::1",
    "fe80::1",
    "224.0.0.1",
    "255.255.255.255",
    "0.0.0.0",
    "::",
    "100.64.0.1",
    "example.internal",
    "api.internal",
])
def test_private_multicast_unspecified_and_internal_are_rejected(target):
    with pytest.raises(BackendConfigurationError):
        EgressProfileCatalog.from_settings(_settings(
            egress_profiles={"bad": [target]}))


def test_public_ip_literal_is_accepted():
    catalog = EgressProfileCatalog.from_settings(_settings(
        egress_profiles={"internet": ["93.184.216.34:80"]}))
    profile = catalog.get("internet")
    assert profile.targets[0].host == "93.184.216.34"
    assert profile.targets[0].port == 80
