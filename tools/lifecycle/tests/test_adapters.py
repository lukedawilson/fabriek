"""Adapters for TLA+ parsers, model checkers, and symbolic checks."""

from pathlib import Path

import pytest

from lifecycle_core.example import REGISTRY, make_engine
from lifecycle_core.tla_tools import (
    ApalacheAdapter,
    CrosshairAdapter,
    MissingToolError,
    ModelCheckError,
    TlapyAdapter,
    TlcAdapter,
    find_apalache,
    find_crosshair,
    find_tlc_jar,
)
from lifecycle_core.trace_validate import validate_trace

LIFECYCLE_ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = LIFECYCLE_ROOT / "spec"


def test_tlc_adapter_reports_a_missing_jar(tmp_path):
    adapter = TlcAdapter(tmp_path / "missing.jar")
    with pytest.raises(MissingToolError) as excinfo:
        adapter.check(SPEC_DIR / "Lifecycle.tla", SPEC_DIR / "Lifecycle.cfg")
    message = str(excinfo.value)
    assert "tla2tools.jar" in message
    assert "https://github.com/tlaplus/tlaplus/releases" in message


def test_tlc_adapter_runs_the_generated_lifecycle_model():
    jar = find_tlc_jar(LIFECYCLE_ROOT)
    assert jar is not None, (
        "TLC is not installed. Run tools/lifecycle/install_model_checkers.sh. "
        "The adapter must not silently skip a missing model checker."
    )
    result = TlcAdapter(jar).check(
        SPEC_DIR / "Lifecycle.tla", SPEC_DIR / "Lifecycle.cfg"
    )
    assert result.passed is True
    assert result.states_generated > 0


def test_tlc_adapter_reports_a_model_violation(tmp_path):
    jar = find_tlc_jar(LIFECYCLE_ROOT)
    if jar is None:
        pytest.fail("TLC is not installed; run install_model_checkers.sh")
    source = (SPEC_DIR / "Lifecycle.tla").read_text(encoding="utf-8")
    broken = source.replace(
        "SingleWriter == (writers =< 1)",
        "SingleWriter == (writers =< 0)",
        1,
    )
    assert broken != source
    broken_dir = tmp_path / "broken"
    broken_dir.mkdir()
    (broken_dir / "Lifecycle.tla").write_text(broken, encoding="utf-8")
    (broken_dir / "Lifecycle.cfg").write_text(
        (SPEC_DIR / "Lifecycle.cfg").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    for name in ("KubernetesEnv.tla", "FilesystemEnv.tla"):
        (broken_dir / name).write_text(
            (SPEC_DIR / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    with pytest.raises(ModelCheckError) as excinfo:
        TlcAdapter(jar).check(
            broken_dir / "Lifecycle.tla", broken_dir / "Lifecycle.cfg"
        )
    assert "SingleWriter" in str(excinfo.value)


def test_apalache_adapter_reports_a_missing_binary(tmp_path):
    adapter = ApalacheAdapter(tmp_path / "apalache-mc")
    with pytest.raises(MissingToolError) as excinfo:
        adapter.check(SPEC_DIR / "Lifecycle.tla", SPEC_DIR / "Lifecycle.cfg")
    assert "apalache" in str(excinfo.value).lower()


def test_apalache_adapter_runs_the_generated_lifecycle_model():
    binary = find_apalache(LIFECYCLE_ROOT)
    assert binary is not None, (
        "Apalache is not installed. Run "
        "tools/lifecycle/install_model_checkers.sh --with-apalache. "
        "The adapter must not silently skip a missing model checker."
    )
    result = ApalacheAdapter(binary).check(
        SPEC_DIR / "Lifecycle.tla", SPEC_DIR / "Lifecycle.cfg"
    )
    assert result.passed is True
    assert result.states_generated > 0


def test_tlapy_adapter_does_not_fake_a_parser():
    adapter = TlapyAdapter()
    with pytest.raises(MissingToolError) as excinfo:
        adapter.parse(SPEC_DIR / "Lifecycle.tla")
    message = str(excinfo.value)
    assert "tlapy" in message
    assert "placeholder" in message


def test_crosshair_adapter_reports_a_missing_binary(tmp_path):
    adapter = CrosshairAdapter(tmp_path / "crosshair")
    with pytest.raises(MissingToolError):
        adapter.check("lifecycle_core.helpers.at_most_one")


def test_crosshair_runs_a_pure_helper():
    binary = find_crosshair()
    assert binary is not None, (
        "crosshair is not installed. Install tools/lifecycle.[test] and rerun."
    )
    result = CrosshairAdapter(binary).check(
        "lifecycle_core.helpers.all_globally_routable"
    )
    assert result.passed is True, result.output


def test_trace_validator_accepts_a_real_engine_trace():
    engine = make_engine()
    engine.execute("PrepareClaim")
    engine.execute("CreateJob")
    engine.execute("CompleteJob")
    engine.execute("BeginCleanup")
    errors = validate_trace(REGISTRY, engine.trace)
    assert errors == []


def test_trace_validator_rejects_a_source_state_mismatch():
    engine = make_engine()
    engine.execute("PrepareClaim")
    engine.execute("CreateJob")
    trace = list(engine.trace)
    trace[1] = trace[1]._replace(before={**trace[1].before, "lifecycle_state": "Empty"})
    errors = validate_trace(REGISTRY, trace)
    assert errors
    assert "CreateJob" in errors[0]
