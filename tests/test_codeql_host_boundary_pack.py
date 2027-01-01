"""The local CodeQL pack runs alongside the stock security-extended suite."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "security" / "codeql"


def test_pack_metadata_is_production_scoped() -> None:
    metadata = yaml.safe_load((PACK / "qlpack.yml").read_text(encoding="utf-8"))
    assert metadata["name"] == "fabriek/host-boundary"
    assert metadata["version"] == "0.1.0"
    assert metadata["dependencies"]["codeql/python-all"] == "5.0.3"
    assert (PACK / "codeql-pack.lock.yml").is_file()
    assert (PACK / "host-boundary.qls").is_file()
    assert (PACK / "test_queries.py").is_file()


def test_pack_contains_both_host_boundary_queries() -> None:
    ids = set()
    for query in sorted(PACK.glob("*.ql")):
        text = query.read_text(encoding="utf-8")
        start = text.index("@id ")
        ids.add(text[start + 4:].splitlines()[0].strip().strip('"'))
    assert ids == {
        "py/fabriek-c1-loaded-agent-to-mcp-tools",
        "py/fabriek-c1-agent-definition-to-sdk-factory",
        "py/fabriek-c2-sync-back-copy-through-destination",
    }


def test_codeql_config_keeps_security_extended_and_adds_local_suite() -> None:
    config = yaml.safe_load(
        (ROOT / ".github" / "codeql" / "codeql-config.yml").read_text(
            encoding="utf-8"))
    assert config["paths-ignore"] == ["security/codeql/test/**"]
    assert config["queries"] == [
        {"uses": "security-extended"},
        {"uses": "./security/codeql/host-boundary.qls"},
    ]


def test_query_fixture_locations_are_stable() -> None:
    expected = {
        ("py/fabriek-c1-loaded-agent-to-mcp-tools", "c1_consumer.py", 10),
        ("py/fabriek-c1-agent-definition-to-sdk-factory",
         "c1_consumer.py", 20),
        ("py/fabriek-c2-sync-back-copy-through-destination",
         "c2_copy.py", 7),
    }
    script = (PACK / "test_queries.py").read_text(encoding="utf-8")
    for rule_id, filename, line in expected:
        assert rule_id in script
        assert filename in script
        assert str(line) in script


@pytest.mark.skipif(
    not (os.environ.get("CODEQL") or shutil.which("codeql")),
    reason="CodeQL CLI is not installed",
)
def test_host_boundary_queries_detect_expected_locations() -> None:
    codeql = os.environ.get("CODEQL") or shutil.which("codeql")
    env = dict(os.environ, CODEQL=str(codeql))
    result = subprocess.run(
        [sys.executable, str(PACK / "test_queries.py")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
