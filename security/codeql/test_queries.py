#!/usr/bin/env python3
"""Regression tests for the local CodeQL host-boundary query pack.

Requires the CodeQL CLI on PATH or via the CODEQL environment variable.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def resolve_codeql() -> str:
    explicit = os.environ.get("CODEQL")
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise RuntimeError(f"CODEQL does not point to a file: {path}")
        return str(path)
    found = shutil.which("codeql")
    if not found:
        raise RuntimeError(
            "CodeQL CLI not found; set CODEQL or add codeql to PATH")
    return found


class TestHostBoundaryQueries(unittest.TestCase):
    def test_detects_c1_and_c2_at_expected_locations(self) -> None:
        codeql = resolve_codeql()
        with tempfile.TemporaryDirectory(prefix="fabriek-codeql-") as work:
            work_path = Path(work)
            database = work_path / "db"
            sarif = work_path / "results.sarif"
            subprocess.run(
                [codeql, "database", "create", str(database),
                 "--language=python",
                 f"--source-root={HERE / 'test' / 'src'}"],
                check=True, capture_output=True, text=True,
            )
            subprocess.run(
                [codeql, "database", "analyze", str(database),
                 str(HERE / "host-boundary.qls"),
                 "--format=sarif-latest",
                 f"--output={sarif}",
                 "--threads=2"],
                check=True, capture_output=True, text=True,
                cwd=HERE,
            )
            data = json.loads(sarif.read_text(encoding="utf-8"))
            results: set[tuple[str, str, int]] = set()
            for run in data.get("runs", []):
                for result in run.get("results", []):
                    rule_id = result["ruleId"]
                    for location in result.get("locations", []):
                        physical = location["physicalLocation"]
                        uri = physical["artifactLocation"]["uri"]
                        line = physical["region"]["startLine"]
                        results.add((rule_id, Path(uri).name, line))
            self.assertEqual(results, {
                ("py/fabriek-c1-loaded-agent-to-mcp-tools",
                 "c1_consumer.py", 10),
                ("py/fabriek-c1-agent-definition-to-sdk-factory",
                 "c1_consumer.py", 20),
                ("py/fabriek-c2-sync-back-copy-through-destination",
                 "c2_copy.py", 7),
            })


if __name__ == "__main__":
    unittest.main()
