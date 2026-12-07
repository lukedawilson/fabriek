"""Unit-14: backend CLI selection and diagnostics."""

from __future__ import annotations

import argparse
import json

import pytest

from fabriek.engine.cli import _core_parser, main
from fabriek.engine.graph import run_pipeline
from tests.support.host_backend import HostProcessBackendProvider

BUILTIN = "dock" + "er"

PIPELINE = """\
name: backend-cli
llm:
  model: openai/test-model
  api_key_env: TEST_LLM_KEY
state_dir: .pr
max_attempts: 2
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: run
    command: printf ok
    on_pass: success
"""

LOCAL_PIPELINE = PIPELINE.replace(
    "steps:",
    "extensions: [fabriek.plugins.local:LocalBackendExtension]\nsteps:")


def test_core_parser_accepts_backend_and_defaults_to_none():
    args = _core_parser().parse_args(["pipeline.yaml"])
    assert args.backend is None
    args = _core_parser().parse_args(["pipeline.yaml", "--backend", "local"])
    assert args.backend == "local"


def test_backend_list_reports_the_builtin_default(tmp_path, capsys):
    missing = tmp_path / "none.yaml"
    code = main(["backend", "list", "--pipeline", str(missing), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    names = [item["name"] for item in payload["backends"]]
    assert BUILTIN in names
    entry = next(i for i in payload["backends"] if i["name"] == BUILTIN)
    assert entry["api_version"] == 1
    assert "workspace_export" in entry["capabilities"]


def test_backend_inspect_prints_stable_fields(tmp_path, capsys):
    missing = tmp_path / "none.yaml"
    code = main(["backend", "inspect", BUILTIN, "--pipeline", str(missing)])
    assert code == 0
    out = capsys.readouterr().out
    assert "name: " + BUILTIN in out
    assert "api_version: 1" in out
    assert "capabilities:" in out


def test_backend_inspect_lists_extension_registered_backend(tmp_path, capsys):
    pipeline = tmp_path / "pipeline.yaml"
    pipeline.write_text(LOCAL_PIPELINE)
    code = main(["backend", "list", "--pipeline", str(pipeline), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    names = [item["name"] for item in payload["backends"]]
    assert "local" in names


def test_backend_inspect_unknown_name_fails_loudly(tmp_path, capsys):
    missing = tmp_path / "none.yaml"
    code = main(["backend", "inspect", "nope", "--pipeline", str(missing)])
    assert code == 1
    err = capsys.readouterr().err
    assert "unknown backend 'nope'" in err


def test_run_selects_the_named_backend_and_unknown_fails_before_a_run(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(PIPELINE)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    args = argparse.Namespace(plan=None, resume=None, max_attempts=None,
                              no_viz=True, backend="definitely-missing")
    with pytest.raises(ValueError, match="unknown backend 'definitely-missing'"):
        run_pipeline("pipeline.yaml", args,
                     backend_providers=[HostProcessBackendProvider()])


def test_run_uses_the_cli_backend_name(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(PIPELINE)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    args = argparse.Namespace(plan=None, resume=None, max_attempts=None,
                              no_viz=True, backend="host")
    ok, attempts = run_pipeline(
        "pipeline.yaml", args,
        backend_providers=[HostProcessBackendProvider()])
    assert (ok, attempts) == (True, 1)


def test_pipeline_default_backend_is_used_when_cli_is_absent(tmp_path,
                                                             monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(PIPELINE.replace(
        "name: backend-cli", "name: backend-cli\nbackend: host"))
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    args = argparse.Namespace(plan=None, resume=None, max_attempts=None,
                              no_viz=True, backend=None)
    ok, attempts = run_pipeline(
        "pipeline.yaml", args,
        backend_providers=[HostProcessBackendProvider()])
    assert (ok, attempts) == (True, 1)


def test_cli_backend_wins_over_the_pipeline_default(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(PIPELINE.replace(
        "name: backend-cli", "name: backend-cli\nbackend: absent"))
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    args = argparse.Namespace(plan=None, resume=None, max_attempts=None,
                              no_viz=True, backend="host")
    ok, attempts = run_pipeline(
        "pipeline.yaml", args,
        backend_providers=[HostProcessBackendProvider()])
    assert (ok, attempts) == (True, 1)
