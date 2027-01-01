"""Integration tests for the custom Joern host-boundary script."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
TOOL_ROOT = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/"
    "opencode/fabriek-phase5-tools"
)
DEFAULT_WORK = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/"
    "opencode/fabriek-phase5-work"
)


class HostBoundaryQueryTest(unittest.TestCase):
    def test_positive_and_benign_controls(self) -> None:
        joern_home = Path(os.environ.get("JOERN_HOME", str(TOOL_ROOT / "joern" / "joern-cli")))
        coreutils = Path(os.environ.get("COREUTILS_BIN", str(TOOL_ROOT / "coreutils" / "coreutils" / "9.13" / "bin")))
        work = Path(os.environ.get("SPIKE_WORK", str(DEFAULT_WORK)))
        work.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["PATH"] = f"{coreutils}:{env['PATH']}"
        with tempfile.TemporaryDirectory(prefix="joern-rule-test-", dir=work) as tmp:
            cpg = Path(tmp) / "test.cpg"
            subprocess.run(
                [
                    str(joern_home / "joern-parse"),
                    str(HERE / "test" / "src"),
                    "--language",
                    "PYTHONSRC",
                    "--output",
                    str(cpg),
                ],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            completed = subprocess.run(
                [
                    str(joern_home / "joern"),
                    str(cpg),
                    "--script",
                    str(HERE / "host_boundary.sc"),
                ],
                check=True,
                capture_output=True,
                text=True,
                env=env,
                cwd=tmp,
            )
            lines = completed.stdout.splitlines()
            start = lines.index("JOERN_RESULTS_BEGIN") + 1
            end = lines.index("JOERN_RESULTS_END")
            results = [json.loads(line) for line in lines[start:end] if line]
            locations = {
                (result["ruleId"], Path(result["path"]).name, result["line"])
                for result in results
            }
            self.assertEqual(
                {
                    ("fabriek.c1.loaded-agent-to-mcp-tools", "c1_consumer.py", 10),
                    ("fabriek.c1.agent-definition-to-sdk-factory", "c1_consumer.py", 20),
                    ("fabriek.c2.sync-back-copy-through-destination", "c2_copy.py", 7),
                },
                locations,
            )


if __name__ == "__main__":
    unittest.main()
