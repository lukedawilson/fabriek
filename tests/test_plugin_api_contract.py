"""Unit-14: public plugin import surface and value contract."""

from __future__ import annotations

import ast
import dataclasses
import inspect
from pathlib import Path

import pytest

import fabriek.plugin as plugin


PUBLIC_NAMES = {
    "API_VERSION",
    "SUPPORTED_API_MAJOR",
    "JsonValue",
    "PluginConfig",
    "PluginDescriptor",
    "PluginRegistry",
    "BackendProvider",
    "BackendSession",
    "BackendOpenRequest",
    "PrepareRequest",
    "PreparedWorkspace",
    "ExecutionRequest",
    "BackendResult",
    "BackendCapabilities",
    "BackendSelection",
    "LogEvent",
    "ExportRequest",
    "ExportReport",
    "ConformanceCheck",
    "ConformanceResult",
    "ConformanceReport",
    "BackendError",
    "BackendConfigurationError",
    "BackendAuthenticationError",
    "BackendVersionError",
    "BackendCapabilityError",
    "BackendExecutionError",
    "BackendTimeoutError",
    "BackendCancelledError",
    "BackendCleanupError",
    "check_api_version",
    "run_conformance",
    "DocumentLoader",
    "FanoutCapableLoader",
    "DocumentLoaderRegistry",
    "FanoutEntry",
    "PluginUsageError",
    "default_slug",
}


def test_public_all_matches_the_pinned_surface():
    assert set(plugin.__all__) == PUBLIC_NAMES
    for name in PUBLIC_NAMES:
        assert hasattr(plugin, name), name


def test_version_constants_agree():
    assert plugin.API_VERSION == 1
    assert plugin.SUPPORTED_API_MAJOR == plugin.API_VERSION


def test_public_values_are_frozen():
    for value in (
        plugin.BackendCapabilities(),
        plugin.PluginConfig({"a": 1}),
        plugin.BackendOpenRequest(run_id="r", workspace="/w", state_dir="/s"),
        plugin.PrepareRequest(workspace="/w", state_dir="/s"),
        plugin.PreparedWorkspace(root="/w"),
        plugin.ExecutionRequest(command="true"),
        plugin.BackendResult(exit_code=0),
        plugin.ExportRequest(),
        plugin.ExportReport(),
        plugin.LogEvent(sequence=1, message="m"),
        plugin.BackendSelection(name="local"),
        plugin.PluginDescriptor(name="p", api_version=1,
                                capabilities=plugin.BackendCapabilities(),
                                provider_factory=lambda: None),
        plugin.ConformanceCheck(name="c", passed=True),
        plugin.ConformanceResult(plugin="p", api_version=1),
        plugin.FanoutEntry(slug="a", label="a", invocation=()),
    ):
        assert dataclasses.is_dataclass(value)
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(value, list(dataclasses.fields(value))[0].name, object())


def test_plugin_config_is_an_immutable_mapping():
    config = plugin.PluginConfig({"region": "eu", "nested": {"n": 1}})
    assert config["region"] == "eu"
    assert dict(config) == {"region": "eu", "nested": {"n": 1}}
    with pytest.raises(TypeError):
        config["region"] = "us"  # type: ignore[index]
    with pytest.raises(TypeError):
        config._data["region"] = "us"  # type: ignore[index]


def test_plugin_config_deep_freezes_and_detaches_nested_values():
    source = {"nested": {"n": 1}, "items": [1, {"m": 2}]}
    config = plugin.PluginConfig(source)
    source["nested"]["n"] = 9
    source["items"].append(3)
    assert config["nested"]["n"] == 1
    assert config.as_dict() == {"nested": {"n": 1}, "items": [1, {"m": 2}]}
    detached = config.as_dict()
    detached["nested"]["n"] = 8
    detached["items"].append(4)
    assert config.as_dict() == {"nested": {"n": 1}, "items": [1, {"m": 2}]}


def test_backend_session_protocol_signatures_are_async_lifecycle():
    for name in ("prepare", "provision", "execute", "export", "cancel",
                 "close"):
        assert inspect.iscoroutinefunction(
            getattr(plugin.BackendSession, name)), name
    assert not inspect.iscoroutinefunction(plugin.BackendSession.logs)


def test_provider_protocol_requires_version_and_capabilities():
    annotations = plugin.BackendProvider.__annotations__
    assert "name" in annotations
    assert "api_version" in annotations
    assert "capabilities" in annotations


def test_execution_request_carries_no_routing_decision():
    names = {f.name for f in dataclasses.fields(plugin.ExecutionRequest)}
    assert not ({"verdict", "retry", "retry_target", "next_step"} & names)
    assert "config" not in names


def test_error_taxonomy_codes_are_distinct():
    subclasses = [
        plugin.BackendConfigurationError,
        plugin.BackendAuthenticationError,
        plugin.BackendVersionError,
        plugin.BackendCapabilityError,
        plugin.BackendExecutionError,
        plugin.BackendTimeoutError,
        plugin.BackendCancelledError,
        plugin.BackendCleanupError,
    ]
    codes = [cls.code for cls in subclasses]
    assert len(codes) == len(set(codes))
    for cls in subclasses:
        assert issubclass(cls, plugin.BackendError)


def test_public_module_imports_only_the_standard_library():
    package = Path(plugin.__file__).parent
    offenders = []
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("fabriek"):
                        offenders.append((path.name, alias.name))
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and (node.module or "").startswith(
                        "fabriek"):
                    offenders.append((path.name, node.module))
    assert offenders == []

_FACTORY = object()

# Snapshot of every public dataclass: its exact field order and the default of
# each defaulted field. A change here is a public contract change.
DATACLASS_SNAPSHOT = {
    "BackendCapabilities": (
        ("cancellation", "workspace_import", "workspace_export",
         "remote_durable_status"),
        {"cancellation": True, "workspace_import": False,
         "workspace_export": True, "remote_durable_status": False}),
    "PluginConfig": (("_data",), {"_data": _FACTORY}),
    "BackendOpenRequest": (
        ("run_id", "workspace", "state_dir", "config", "metadata"),
        {"config": _FACTORY, "metadata": _FACTORY}),
    "PrepareRequest": (("workspace", "state_dir"), {}),
    "PreparedWorkspace": (("root",), {}),
    "ExecutionRequest": (
        ("command", "cwd", "env", "mounts", "timeout", "egress", "companions",
         "pipeline", "step", "allowlist", "network", "payload"),
        {"cwd": None, "env": _FACTORY, "mounts": (), "timeout": None,
         "egress": None, "companions": (), "pipeline": None, "step": None,
         "allowlist": (), "network": False, "payload": None}),
    "BackendResult": (
        ("exit_code", "stdout", "stderr", "duration_seconds", "timed_out",
         "wrote_workspace", "backend_name"),
        {"stdout": "", "stderr": "", "duration_seconds": 0.0,
         "timed_out": False, "wrote_workspace": False, "backend_name": ""}),
    "ExportRequest": (("destination",), {"destination": None}),
    "ExportReport": (("exported", "detail"), {"exported": False, "detail": ""}),
    "LogEvent": (
        ("sequence", "message", "timestamp", "level", "step", "payload"),
        {"message": "", "timestamp": "", "level": "info", "step": None,
         "payload": None}),
    "BackendSelection": (("name", "source"), {"source": "default"}),
    "PluginDescriptor": (
        ("name", "api_version", "capabilities", "provider_factory",
         "module_ref", "source"),
        {"module_ref": "", "source": ""}),
    "ConformanceCheck": (("name", "passed", "detail"), {"detail": ""}),
    "ConformanceResult": (
        ("plugin", "api_version", "checks", "failures"),
        {"checks": (), "failures": ()}),
}


def test_public_dataclass_fields_and_defaults_are_pinned():
    for name, (fields, defaults) in DATACLASS_SNAPSHOT.items():
        cls = getattr(plugin, name)
        assert tuple(f.name for f in dataclasses.fields(cls)) == fields, name
        for field_name, expected in defaults.items():
            field = cls.__dataclass_fields__[field_name]
            if expected is _FACTORY:
                assert field.default_factory is not dataclasses.MISSING, (
                    name, field_name)
            else:
                assert field.default == expected, (name, field_name)


def test_protocol_signatures_are_pinned():
    assert str(inspect.signature(plugin.BackendProvider.open)) == \
        "(self, request: 'BackendOpenRequest') -> 'BackendSession'"
    expected = {
        "logs": "(self) -> 'AsyncIterator[LogEvent]'",
        "prepare": "(self, request: 'PrepareRequest') -> 'PreparedWorkspace'",
        "provision": "(self, command: 'str', env: 'Mapping[str, str]') -> 'None'",
        "execute": "(self, request: 'ExecutionRequest') -> 'BackendResult'",
        "export": "(self, request: 'ExportRequest') -> 'ExportReport'",
        "cancel": "(self, reason: 'str') -> 'None'",
        "close": "(self) -> 'None'",
    }
    for method, signature in expected.items():
        assert str(inspect.signature(
            getattr(plugin.BackendSession, method))) == signature, method
    assert str(inspect.signature(plugin.PluginRegistry.add_backend)) == (
        "(self, provider: 'BackendProvider', *, source: 'str | None' = None) "
        "-> 'None'")
    assert str(inspect.signature(plugin.run_conformance)).startswith(
        "(provider, config")
