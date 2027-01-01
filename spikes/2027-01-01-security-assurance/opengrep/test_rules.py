"""Integration tests for the custom Opengrep host-boundary rules."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import unittest


HERE = Path(__file__).resolve().parent
DEFAULT_OPENGREP = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/"
    "opencode/fabriek-phase5-tools/opengrep/opengrep"
)


class HostBoundaryRuleTest(unittest.TestCase):
    def test_positive_and_benign_controls(self) -> None:
        completed = subprocess.run(
            [
                os.environ.get("OPENGREP", str(DEFAULT_OPENGREP)),
                "scan",
                "--no-git-ignore",
                "--x-ignore-semgrepignore-files",
                "--enable-interfile",
                f"--project-root={HERE / 'test'}",
                "--interfile-depth=5",
                "--json",
                "--no-rewrite-rule-ids",
                "--config",
                str(HERE / "rules" / "host_boundary.yml"),
                str(HERE / "test"),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        report = json.loads(completed.stdout)
        self.assertEqual([], report["errors"], completed.stderr)
        locations = {
            (
                result["check_id"],
                Path(result["path"]).name,
                result["start"]["line"],
            )
            for result in report["results"]
        }
        self.assertEqual(
            {
                ("fabriek.c1.loaded-agent-to-mcp-tools", "c1_consumer.py", 11),
                ("fabriek.c1.agent-definition-to-sdk-factory", "c1_consumer.py", 23),
                ("fabriek.c2.sync-back-copy-through-destination", "c2_copy.py", 8),
            },
            locations,
        )


if __name__ == "__main__":
    unittest.main()
