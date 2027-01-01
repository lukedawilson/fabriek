"""Regression contracts for the removed step setup hooks and provision path.

Covers schema rejection with migration messages, absence of the removed
production symbols, recipe prep steps and routes, and public docs removal.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from fabriek.core.config import load_config
from fabriek.engine.onboarding.recipes import (
    bundled_recipe_names,
    load_recipe,
)
from fabriek import plugin

REPO = Path(__file__).resolve().parents[1]

PROVISION_WORD_RE = re.compile(
    r"\b(?:provision|provisions|provisioned|provisioning)\b"
    r"|_provision_|provision_|PROVISION_")

REMOVED_SOURCE_TOKENS = (
    "docker_provision_payload",
    "provision_container_name",
    "provision_sandbox",
    "_provision_step",
    "_provision_lock",
    "_provision_active",
    "_provision_container",
    "DEFAULT_PROVISION_",
    "PROVISION_TIMEOUT_SECONDS",
    "PROVISION_STOP_GRACE_SECONDS",
    "PROVISION_STOP_POLL_SECONDS",
)

FORBIDDEN_DOC_PHRASES = (
    "setup:",
    "`setup`",
    "setup hook",
    "setup hooks",
    "provision container",
    "provision containers",
    "provisioned",
    "AE-SBX-009",
)


def _pipeline(tmp_path: Path, step: dict) -> Path:
    path = tmp_path / "pipeline.yaml"
    path.write_text(
        "name: p\n"
        "llm: {model: m, api_key_env: K}\n"
        "agents_dir: agents\n"
        "steps:\n"
        "  - name: dev\n"
        "    agent: dev\n"
        "    on_pass: success\n",
        encoding="utf-8")
    import yaml

    data = yaml.safe_load(path.read_text())
    data["steps"].append(step)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_setup_key_rejected_with_migration_message(tmp_path):
    path = _pipeline(tmp_path, {"name": "prep", "command": "make",
                                "setup": "make warm", "on_pass": "dev"})
    with pytest.raises(ValidationError) as exc:
        load_config(path)
    message = str(exc.value)
    assert "setup" in message and "removed" in message
    assert "command" in message
    assert "network" in message and "egress" in message


def test_setup_probe_key_rejected_with_migration_message(tmp_path):
    path = _pipeline(tmp_path, {
        "name": "prep", "command": "make",
        "setup_probe": "test -f stamp", "on_pass": "dev"})
    with pytest.raises(ValidationError) as exc:
        load_config(path)
    message = str(exc.value)
    assert "setup_probe" in message and "removed" in message
    assert "command" in message
    assert "network" in message and "egress" in message


def test_removed_provision_symbols_absent_from_source():
    offenders = []
    for path in sorted((REPO / "src").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for token in REMOVED_SOURCE_TOKENS:
            if token in text:
                offenders.append(f"{path.relative_to(REPO)}: {token}")
        for match in PROVISION_WORD_RE.finditer(text):
            line = text[: match.start()].count("\n") + 1
            offenders.append(
                f"{path.relative_to(REPO)}:{line}: {match.group(0)}")
    assert offenders == []


def test_removed_error_code_absent_from_source():
    offenders = []
    for path in sorted((REPO / "src").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        if "AE-SBX-009" in path.read_text(encoding="utf-8"):
            offenders.append(str(path.relative_to(REPO)))
    assert offenders == []


def test_backend_session_protocol_has_no_provision():
    assert not hasattr(plugin.BackendSession, "provision")
    assert "provision" not in inspect.getsource(plugin.BackendSession)
    assert plugin.API_VERSION == 2
    assert plugin.SUPPORTED_API_MAJOR == 2


def test_bundled_recipes_have_no_setup_key():
    for name in bundled_recipe_names():
        doc = load_recipe(name)
        for step in doc["steps"]:
            assert "setup" not in step, (name, step["name"])
        assert any(step["name"] == "prepare" for step in doc["steps"]), name


def test_public_docs_drop_removed_setup_and_provision_text():
    offenders = []
    for path in sorted((REPO / "docs").glob("*.md")):
        lower = path.read_text(encoding="utf-8").lower()
        for phrase in FORBIDDEN_DOC_PHRASES:
            if phrase.lower() in lower:
                offenders.append(f"{path.relative_to(REPO)}: {phrase}")
    assert offenders == []


def test_shipped_files_drop_removed_setup_and_provision_text():
    offenders = []
    for name in ("Dockerfile.rust", "Dockerfile.dotnet-browser",
                 "Dockerfile.worker", "setup-venv.sh"):
        lower = (REPO / name).read_text(encoding="utf-8").lower()
        for phrase in FORBIDDEN_DOC_PHRASES:
            if phrase.lower() in lower:
                offenders.append(f"{name}: {phrase}")
        if "provisions " in lower:
            offenders.append(f"{name}: provisions ")
    assert offenders == []


def test_plugin_docs_keep_export_compatibility_note_and_never_name_provision():
    text = (REPO / "docs" / "plugin-api.md").read_text(encoding="utf-8")
    assert "Compatibility note for existing plugins" in text
    assert "provision" not in text.lower()
    assert "major version is 2" in text.lower()


def test_pipeline_docs_document_prep_failure_needs_fresh_run():
    text = " ".join(
        (REPO / "docs" / "pipeline.md").read_text(encoding="utf-8").split())
    assert "fresh run" in text
    assert "prepare" in text and "qa-prepare" in text
    assert "--resume" in text
    assert "records a terminal failure outcome" in text
    assert "sets no hard-failure marker" in text


def test_toolchain_docs_go_example_declares_egress_and_retries_to_prepare():
    text = (REPO / "docs" / "toolchains.md").read_text(encoding="utf-8")
    assert any(
        line.strip() == "egress: { targets: [proxy.golang.org, sum.golang.org, storage.googleapis.com] }"
        for line in text.splitlines()
    )
    assert "name: prepare" in text
    assert "goto: prepare, retry: true" in text
    assert "timeout: 3600" in text
    assert "rerun_on_resume: true" in text


def test_browser_docs_render_example_declares_prepare_and_browser_egress():
    text = (REPO / "docs" / "browser-sandbox.md").read_text(encoding="utf-8")
    assert "name: prepare" in text
    assert "npx playwright-core install chromium" in text
    assert "class: browser" in text
    assert "setup:" not in text


def test_authoring_docs_list_prepare_for_python_without_qa_prepare():
    text = (REPO / "docs" / "authoring.md").read_text(encoding="utf-8")
    flat = " ".join(text.split())
    assert "`prepare`" in text
    assert "qa-prepare" not in text
    assert "A failure in `prepare`" not in flat
    assert (
        "A failure in `restore`, `test`, `review`, or `qa` goes back to "
        "`prepare`." in flat
    )
