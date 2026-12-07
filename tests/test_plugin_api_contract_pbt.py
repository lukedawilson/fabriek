"""Unit-14: Hypothesis invariants for public plugin values."""

from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given, settings, strategies as st

from fabriek.core.backend import BackendRegistry
from fabriek.engine.compose import LiveBackendSession
from fabriek.plugin import (
    API_VERSION,
    BackendCapabilities,
    BackendSelection,
    BackendVersionError,
    LogEvent,
    PluginConfig,
    PluginDescriptor,
    check_api_version,
    run_conformance,
)
from fabriek.plugins.local import LocalBackendProvider

scalar = st.one_of(st.text(max_size=20), st.integers(-100, 100),
                   st.booleans(), st.none())
json_mapping = st.dictionaries(st.text(min_size=1, max_size=20), scalar,
                               max_size=8)


@settings(max_examples=50, deadline=None)
@given(mapping=json_mapping)
def test_plugin_config_round_trips_a_mapping(mapping):
    config = PluginConfig(mapping)
    assert config.as_dict() == mapping
    assert dict(config) == mapping
    assert PluginConfig(mapping) == config


@settings(max_examples=50, deadline=None)
@given(caps=st.builds(BackendCapabilities))
def test_capability_membership_matches_the_declared_flags(caps):
    for name in ("cancellation", "workspace_import", "workspace_export",
                 "remote_durable_status"):
        assert caps.supports(name) is bool(getattr(caps, name))


@given(version=st.integers())
def test_only_the_supported_major_is_accepted(version):
    if version == API_VERSION:
        assert check_api_version(version) == API_VERSION
    else:
        with pytest.raises(BackendVersionError):
            check_api_version(version)


@given(sequence=st.integers(min_value=1, max_value=10_000),
       message=st.text(max_size=40))
def test_log_event_round_trips(sequence, message):
    event = LogEvent(sequence=sequence, message=message)
    assert dataclasses.asdict(event) == {
        "sequence": sequence, "message": message, "timestamp": "",
        "level": "info", "step": None, "payload": None}


@given(name=st.text(min_size=1, max_size=20).filter(lambda s: s.strip() == s))
def test_descriptor_is_immutable_and_carries_provider_metadata(name):
    class _Provider:
        api_version = API_VERSION
        capabilities = BackendCapabilities()

    provider = _Provider()
    descriptor = PluginDescriptor.from_provider(provider, source="pbt")
    assert descriptor.name == ""
    assert descriptor.api_version == API_VERSION
    assert descriptor.source == "pbt"
    with pytest.raises(dataclasses.FrozenInstanceError):
        descriptor.name = name  # type: ignore[misc]

class _NamedProvider:
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def __init__(self, name):
        self.name = name

    def open(self, request):
        return None


@settings(max_examples=40, deadline=None)
@given(names=st.lists(
    st.text(min_size=1, max_size=8).filter(lambda s: s.strip() == s),
    unique=True, max_size=6))
def test_registry_names_are_unique_and_deterministic(names):
    registry = BackendRegistry()
    for name in names:
        registry.register(_NamedProvider(name))
    assert registry.names() == tuple(sorted(set(names)))
    if names:
        with pytest.raises(ValueError):
            registry.register(_NamedProvider(names[0]))


class _CountingSession:
    backend_name = "counting"

    def __init__(self):
        self.closed = 0

    async def close(self):
        self.closed += 1


@settings(max_examples=10, deadline=None)
@given(times=st.integers(min_value=1, max_value=5))
def test_close_is_idempotent(times):
    session = _CountingSession()
    live = LiveBackendSession(session)
    for _ in range(times):
        live.close()
    assert session.closed == 1


@settings(max_examples=3, deadline=None)
@given(runs=st.integers(min_value=2, max_value=3))
def test_conformance_result_is_deterministic(runs):
    shapes = []
    for _ in range(runs):
        result = run_conformance(LocalBackendProvider())
        assert result.passed, result.failures
        shapes.append((
            result.plugin,
            result.api_version,
            tuple(check.name for check in result.checks),
            tuple(check.passed for check in result.checks),
            result.failures,
        ))
    assert all(shape == shapes[0] for shape in shapes)


@given(cli=st.one_of(st.none(), st.text(min_size=1, max_size=12)),
       pipeline=st.one_of(st.none(), st.text(min_size=1, max_size=12)))
def test_backend_selection_is_deterministic(cli, pipeline):
    first = BackendSelection.resolve(cli=cli, pipeline=pipeline)
    second = BackendSelection.resolve(cli=cli, pipeline=pipeline)
    assert first == second
    if cli:
        assert first == BackendSelection(name=cli, source="cli")
    elif pipeline:
        assert first == BackendSelection(name=pipeline, source="pipeline")
    else:
        assert first == BackendSelection(name="docker", source="default")
