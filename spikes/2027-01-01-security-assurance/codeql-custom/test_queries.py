"""Integration tests for the custom CodeQL host-boundary queries."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
DEFAULT_CODEQL = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/"
    "opencode/fabriek-phase5-tools/codeql/codeql/codeql"
)
DEFAULT_WORK = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/"
    "opencode/fabriek-phase5-work"
)


class HostBoundaryQueryTest(unittest.TestCase):
    def test_positive_and_benign_controls(self) -> None:
        codeql = os.environ.get("CODEQL", str(DEFAULT_CODEQL))
        work = Path(os.environ.get("SPIKE_WORK", str(DEFAULT_WORK)))
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="codeql-rule-test-", dir=work) as tmp:
            database = Path(tmp) / "db"
            sarif = Path(tmp) / "results.sarif"
            subprocess.run(
                [
                    codeql,
                    "database",
                    "create",
                    str(database),
                    "--language=python",
                    f"--source-root={HERE / 'test' / 'src'}",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [
                    codeql,
                    "database",
                    "analyze",
                    str(database),
                    str(HERE / "host-boundary.qls"),
                    "--format=sarif-latest",
                    f"--output={sarif}",
                    "--threads=2",
                ],
                check=True,
                text=True,
            )
            report = json.loads(sarif.read_text(encoding="utf-8"))
            results = report["runs"][0]["results"]
            locations = {
                (
                    result["ruleId"],
                    Path(result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]).name,
                    result["locations"][0]["physicalLocation"]["region"]["startLine"],
                )
                for result in results
            }
            self.assertEqual(
                {
                    ("py/fabriek-c1-loaded-agent-to-mcp-tools", "c1_consumer.py", 10),
                    ("py/fabriek-c1-agent-definition-to-sdk-factory", "c1_consumer.py", 20),
                    ("py/fabriek-c2-sync-back-copy-through-destination", "c2_copy.py", 7),
                },
                locations,
            )


if __name__ == "__main__":
    unittest.main()
