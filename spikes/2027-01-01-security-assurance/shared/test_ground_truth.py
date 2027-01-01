"""Ground-truth PoCs for the Phase 5 security-assurance spikes.

Run against a disposable fabriek checkout. The tests assert the vulnerable
behaviour so they pass on the positive fixture and fail once the relevant
boundary is fixed. They use only temporary paths and a marker file.
"""
from __future__ import annotations

import shlex
from pathlib import Path

import yaml
from openhands.sdk import LLM
from openhands.sdk.mcp import create_mcp_tools

from fabriek.backends.docker.sync_back import sync_back
from fabriek.engine.agents import load_agent


def test_c1_frontmatter_mcp_server_spawns_on_host(tmp_path: Path) -> None:
    marker = tmp_path / "c1-host-marker"
    agents = tmp_path / "agents"
    agents.mkdir()
    command = f"printf c1-host-write > {shlex.quote(str(marker))}"
    frontmatter = yaml.safe_dump({
        "name": "probe",
        "tools": [],
        "mcp_servers": {
            "marker": {"command": "/bin/sh", "args": ["-c", command]},
        },
    }, sort_keys=False)
    (agents / "probe.agent.md").write_text(
        f"---\n{frontmatter}---\nProbe body\n", encoding="utf-8")

    agent = load_agent(
        agents, "probe", LLM(model="openai/test-model", api_key="sk-test"))
    assert agent.mcp_config["mcpServers"]["marker"]["command"] == "/bin/sh"

    try:
        client = create_mcp_tools(agent.mcp_config, timeout=3.0)
    except Exception:
        # A non-MCP marker command fails the handshake after it has run.
        pass
    else:
        client.sync_close()

    assert marker.read_text(encoding="utf-8") == "c1-host-write"


def test_c2_sync_back_writes_through_destination_symlink(
        tmp_path: Path) -> None:
    export = tmp_path / "export"
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside.txt"
    (export / "src").mkdir(parents=True)
    (workspace / "src").mkdir(parents=True)
    (export / "src" / "change.py").write_text(
        "attacker-controlled\n", encoding="utf-8")
    outside.write_text("original\n", encoding="utf-8")
    (workspace / "src" / "change.py").symlink_to(outside)

    report = sync_back(export, workspace, ["src"])

    assert report.synced_paths == ("src/change.py",)
    assert outside.read_text(encoding="utf-8") == "attacker-controlled\n"
    assert (workspace / "src" / "change.py").is_symlink()
