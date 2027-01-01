"""Benign negative controls for the two threat classes."""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def validate_agent_definition(agent_def) -> None:
    if getattr(agent_def, "mcp_servers", None):
        raise ValueError("MCP servers are not allowed from repository config")


def copy_without_destination_links(
        source: Path, workspace: Path, relative_path: str) -> None:
    root = workspace.resolve()
    destination = root / relative_path
    destination.parent.resolve().relative_to(root)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    descriptor = os.open(destination, flags, 0o600)
    with source.open("rb") as input_file, os.fdopen(
            descriptor, "wb") as output_file:
        shutil.copyfileobj(input_file, output_file)
