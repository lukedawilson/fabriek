"""CLI tests - two-phase argparse: the pipeline YAML determines which
extension flags exist (a loader's flag appears only when its extension is
listed in the pipeline's `extensions:`). Pipeline runs are real; FakeAgents
stubs only the SDK network boundary."""

import importlib.metadata
import os
import sqlite3
import subprocess
import sys
import types
from pathlib import Path

import pytest

import fabriek.engine.cli as cli_mod
from fabriek.engine.cli import build_parser, main
from fabriek.engine.cli_errors import TRACEBACK_HINT

class _Stop(BaseException):
    """Sentinel that bypasses the CLI process boundary in tests."""


PLAIN_YAML = """\
name: tiny
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: success
"""

RESUME_YAML = """\
name: tiny-resume
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: check
  - name: check
    agent: check
    artifact: ci-fix.md
    verdicts: { pass: PASS, fail: FAIL }
    on_pass: success
    on_fail: failure
"""

RETRY_YAML = """\
name: tiny-retry
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
max_attempts: 1
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: check
  - name: check
    agent: check
    artifact: ci-fix.md
    verdicts: { pass: PASS, fail: FAIL }
    on_pass: success
    on_fail: { goto: dev, retry: true }
"""


def with_extensions(yaml_text: str, *refs: str) -> str:
    block = "extensions:\n" + "".join(f"  - {r}\n" for r in refs)
    return block + yaml_text


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch, fake_sandbox):
    """A real git repo with the plain pipeline + a plan doc."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(PLAIN_YAML)
    (repo / "plan.md").write_text("THE PLAN")
    git(repo, "init")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "init")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")
    return repo


def write_pipeline(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-m", f"add {name}")
    return name


class TestVersion:
    def test_version_flag_without_pipeline(self, capsys):
        with pytest.raises(SystemExit) as e:
            main(["--version"])
        assert e.value.code == 0
        assert capsys.readouterr().out.strip() == (
            f"fabriek {importlib.metadata.version('fabriek')}"
        )


class TestRun:
    def test_success_returns_zero(self, repo, fake_agents):
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        assert main(["pipeline.yaml", "--plan", "plan.md", "--no-viz"]) == 0

    def test_failure_returns_one(self, repo, fake_agents):
        write_pipeline(repo, "retry.yaml", RETRY_YAML)
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: FAIL")])
        assert main(["retry.yaml", "--plan", "plan.md", "--no-viz"]) == 1

    def test_max_attempts_overrides_config(self, repo, fake_agents):
        write_pipeline(repo, "retry.yaml", RETRY_YAML)  # YAML says max_attempts: 1
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: FAIL")])
        assert main(["retry.yaml", "--plan", "plan.md",
                     "--max-attempts", "2", "--no-viz"]) == 1
        assert fake_agents.agents_called().count("dev") == 2

    def test_resume_threads_through(self, repo, fake_agents):
        write_pipeline(repo, "resume.yaml", RESUME_YAML)
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        fake_agents.set("check", [
            ("crash",),  # process death mid-run
            ("write", "ci-fix.md", "VERDICT: PASS"),
        ])
        with pytest.raises(KeyboardInterrupt):
            main(["resume.yaml", "--plan", "plan.md", "--no-viz"])

        db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
        with sqlite3.connect(db) as conn:
            (tid,) = conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints").fetchone()

        assert main(["resume.yaml", "--resume", tid, "--no-viz"]) == 0
        # dev completed before the crash - only test re-ran on resume
        assert fake_agents.agents_called() == ["dev", "check", "check"]

    def test_success_stamps_plan_completed(self, repo, fake_agents):
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])

        assert main(["pipeline.yaml", "--plan", "plan.md", "--no-viz"]) == 0

        assert (repo / "plan.md").read_text() == (
            "> **Status: COMPLETED**\n\nTHE PLAN")

    def test_success_replaces_existing_status(self, repo, fake_agents):
        (repo / "plan.md").write_text(
            "# Plan\n\n> **Status: DONE**\n\nTHE PLAN\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "record status")
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])

        assert main(["pipeline.yaml", "--plan", "plan.md", "--no-viz"]) == 0

        assert (repo / "plan.md").read_text() == (
            "# Plan\n\n> **Status: COMPLETED**\n\nTHE PLAN\n")

    def test_failed_run_does_not_stamp(self, repo, fake_agents):
        write_pipeline(repo, "retry.yaml", RETRY_YAML)
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: FAIL")])

        assert main(["retry.yaml", "--plan", "plan.md", "--no-viz"]) == 1

        assert (repo / "plan.md").read_text() == "THE PLAN"

    def test_aidlc_run_leaves_docs_untouched(self, repo, fake_agents):
        write_pipeline(repo, "aidlc.yaml", with_extensions(
            PLAIN_YAML, "fabriek.engine.extensions.aidlc:AidlcExtension"))
        unit_dir = repo / "aidlc-docs" / "construction" / "unit-3"
        unit_dir.mkdir(parents=True)
        (unit_dir / "design.md").write_text("# Design")
        (repo / "aidlc-docs" / "aidlc-state.md").write_text(
            "# State\n\n- **Current Stage**: CONSTRUCTION - Unit unit-3 (SCAN).\n",
            encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "aidlc fixture")
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        state_before = (repo / "aidlc-docs" / "aidlc-state.md").read_text(encoding="utf-8")

        assert main(["aidlc.yaml", "--aidlc-unit", "unit-3", "--no-viz"]) == 0

        assert (repo / "aidlc-docs" / "aidlc-state.md").read_text(encoding="utf-8") == state_before
        assert (repo / "aidlc-docs" / "construction" / "unit-3" / "design.md").read_text() == "# Design"
        assert (repo / "plan.md").read_text() == "THE PLAN"


class TestViz:
    def test_no_viz_flags_parse(self, repo):
        args = build_parser("pipeline.yaml").parse_args(
            ["pipeline.yaml", "--no-viz", "--viz-port", "9"])
        assert args.no_viz is True
        assert args.viz_port == 9

    def test_lifecycle_serves_and_exits(self, repo, fake_agents, monkeypatch):
        import queue

        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        monkeypatch.delenv("FABRIEK_FANOUT_LANDING_URL", raising=False)
        monkeypatch.delenv("FABRIEK_FANOUT_ID", raising=False)
        captured = {}
        order = []
        sweep_calls = []

        def fake_sweep(port, match=None, term_timeout=3.0, cwd=None):
            sweep_calls.append((port, match, cwd))
            order.append("sweep")

        def fake_serve_viz(bus, topology, subject, port, nodes=(),
                           flow=(), edges=(), provider=None,
                           fanout_url=None, fanout_id=None):
            captured["bus"] = bus
            captured["topology"] = topology
            captured["subject"] = subject
            captured["port"] = port
            captured["nodes"] = nodes
            captured["flow"] = flow
            captured["edges"] = edges
            captured["provider"] = provider
            captured["fanout_url"] = fanout_url
            captured["fanout_id"] = fanout_id
            order.append("serve")
            return types.SimpleNamespace(server_address=("127.0.0.1", port)), \
                object()

        monkeypatch.setattr("fabriek.engine.graph.kill_listeners_on_port",
                            fake_sweep)
        monkeypatch.setattr("fabriek.viz.serve_viz", fake_serve_viz)
        opened = []
        monkeypatch.setattr("webbrowser.open", opened.append)

        stdout_before = sys.stdout
        stderr_before = sys.stderr
        code = main(["pipeline.yaml", "--plan", "plan.md"],  # served by default
                    keep_alive=False)
        assert code == 0
        assert sys.stdout is stdout_before
        assert sys.stderr is stderr_before
        assert "dev" in captured["topology"]
        assert "success" in captured["topology"]
        assert "dev" in captured["nodes"]
        assert "success" in captured["nodes"]
        assert "bump" not in captured["nodes"]
        assert captured["subject"] == "plan plan.md"
        assert captured["port"] == 8321
        assert captured["provider"] == "OpenAI"
        assert captured["fanout_url"] is None
        assert captured["fanout_id"] is None
        assert opened == ["http://127.0.0.1:8321"]
        assert sweep_calls == [(8321, "fabriek", repo.resolve())]
        assert order == ["sweep", "serve"]

        events = []
        q = captured["bus"].subscribe()
        while True:
            try:
                events.append(q.get_nowait())
            except queue.Empty:
                break
        assert any(e["type"] == "run_started" for e in events)
        assert any(e["type"] == "run_finished" for e in events)
        run_started = next(e for e in events if e["type"] == "run_started")
        assert run_started["attempt"] == 1

    def test_busy_preferred_port_falls_back_and_notices(self, repo, fake_agents,
                                                        monkeypatch, capsys):
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        monkeypatch.setattr("fabriek.engine.graph.kill_listeners_on_port",
                            lambda *a, **k: None)
        monkeypatch.setattr(
            "fabriek.viz.serve_viz",
            lambda *a, **k: (types.SimpleNamespace(
                server_address=("127.0.0.1", 45123)), object()))
        opened = []
        monkeypatch.setattr("webbrowser.open", opened.append)

        code = main(["pipeline.yaml", "--plan", "plan.md"], keep_alive=False)
        assert code == 0
        assert opened == ["http://127.0.0.1:45123"]
        assert ("viz port 8321 busy - serving on http://127.0.0.1:45123"
                in capsys.readouterr().out)

    def test_viz_port_zero_means_any_port_no_notice(self, repo, fake_agents,
                                                    monkeypatch, capsys):
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        swept = []
        monkeypatch.setattr("fabriek.engine.graph.kill_listeners_on_port",
                            lambda *a, **k: swept.append(a))
        monkeypatch.setattr(
            "fabriek.viz.serve_viz",
            lambda *a, **k: (types.SimpleNamespace(
                server_address=("127.0.0.1", 45123)), object()))
        opened = []
        monkeypatch.setattr("webbrowser.open", opened.append)

        code = main(["pipeline.yaml", "--plan", "plan.md", "--viz-port", "0"],
                    keep_alive=False)
        assert code == 0
        assert opened == ["http://127.0.0.1:45123"]
        assert swept == []
        assert "busy" not in capsys.readouterr().out

    def test_no_viz_suppresses_server(self, repo, fake_agents, monkeypatch):
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        called = []
        swept = []
        monkeypatch.setattr(
            "fabriek.viz.serve_viz",
            lambda *a, **k: called.append("serve") or (object(), object()))
        monkeypatch.setattr("fabriek.engine.graph.kill_listeners_on_port",
                            lambda *a, **k: swept.append(a))

        code = main(["pipeline.yaml", "--plan", "plan.md", "--no-viz"])
        assert code == 0
        assert called == []
        assert swept == []


CLEAN_YAML = """\
name: clean-test
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
agents_dir: sdk_agents
deps_policy: open
isolation:
  state_dir: {iso_state_dir}
steps:
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: success
"""


class TestCliLightweightImports:
    def _clean_imports(self, code: str) -> list[str]:
        # Change 5: help, --help, --version, and `containers` must load no
        # pipeline, extension, or SDK imports. Importing cli in a clean
        # interpreter must not pull in dryrun -> stages -> openhands.sdk /
        # langgraph, and the help surface must stay side-effect free.
        root = Path(__file__).resolve().parents[1]
        src = root / "src"
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(src), str(root), env.get("PYTHONPATH", "")]))
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=root, env=env,
            capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip().splitlines()[-4:]

    def test_import_of_cli_does_not_import_sdk(self):
        assert self._clean_imports(
            "import sys, fabriek.engine.cli;"
            "print('openhands.sdk' in sys.modules);"
            "print('langgraph' in sys.modules);"
            "print('fabriek.engine.dryrun' in sys.modules);"
            "print('fabriek.engine.stages' in sys.modules)"
        ) == ["False", "False", "False", "False"]

    @pytest.mark.parametrize("call", ["main([])", "main(['help'])",
                                      "main(['--help'])"])
    def test_help_paths_do_not_import_sdk(self, call):
        assert self._clean_imports(
            "import sys;"
            "from fabriek.engine.cli import main;"
            f"assert {call} == 0;"
            "print('openhands.sdk' in sys.modules);"
            "print('langgraph' in sys.modules);"
            "print('fabriek.engine.dryrun' in sys.modules);"
            "print('fabriek.engine.stages' in sys.modules)"
        ) == ["False", "False", "False", "False"]


class TestUnifiedEntry:
    def test_no_token_orchestrates(self, monkeypatch):
        import fabriek.engine.fanout as fanout_mod

        monkeypatch.delenv("FABRIEK_FANOUT_TOKEN", raising=False)
        monkeypatch.setattr(fanout_mod, "in_loop_worktree", lambda cwd: False)
        seen = []
        monkeypatch.setattr(fanout_mod, "run_fanout",
                            lambda argv: (seen.append(argv) or 0))

        assert main(["--dry-run"]) == 0
        assert seen == [["--dry-run"]]

    def test_token_runs_the_child_path(self, monkeypatch):
        import fabriek.engine.fanout as fanout_mod

        monkeypatch.setenv("FABRIEK_FANOUT_TOKEN", "tok")
        monkeypatch.setattr(fanout_mod, "run_fanout",
                            lambda argv: pytest.fail("orchestrated"))
        seen = []
        monkeypatch.setattr(
            cli_mod, "_run_single",
            lambda argv, *, keep_alive=True: (seen.append(argv) or 0))

        assert main(["pipeline.yaml", "--plan", "plan.md"]) == 0
        assert seen == [["pipeline.yaml", "--plan", "plan.md"]]

    def test_loop_worktree_runs_in_place(self, monkeypatch):
        import fabriek.engine.fanout as fanout_mod

        monkeypatch.delenv("FABRIEK_FANOUT_TOKEN", raising=False)
        monkeypatch.setattr(fanout_mod, "in_loop_worktree", lambda cwd: True)
        monkeypatch.setattr(fanout_mod, "run_fanout",
                            lambda argv: pytest.fail("orchestrated"))
        seen = []
        monkeypatch.setattr(
            cli_mod, "_run_single",
            lambda argv, *, keep_alive=True: (seen.append(argv) or 0))

        assert main(["pipeline.yaml", "--resume", "abc", "--no-viz"]) == 0
        assert seen == [["pipeline.yaml", "--resume", "abc", "--no-viz"]]


class TestSigtermHandler:
    def test_first_sigterm_raises_system_exit_143(self, monkeypatch):
        import fabriek.engine.cli as cli_mod

        cli_mod._sigterm_in_progress = False
        with pytest.raises(SystemExit) as e:
            cli_mod._handle_sigterm(15, None)
        assert e.value.code == 143
        assert cli_mod._sigterm_in_progress is True

    def test_second_sigterm_hard_exits(self, monkeypatch):
        import fabriek.engine.cli as cli_mod

        cli_mod._sigterm_in_progress = True
        exited = []

        def fake_exit(code):
            exited.append(code)
            raise SystemExit(code)

        monkeypatch.setattr(cli_mod.os, "_exit", fake_exit)
        with pytest.raises(SystemExit) as e:
            cli_mod._handle_sigterm(15, None)
        assert exited == [143]
        assert e.value.code == 143

    def test_run_path_installs_and_restores_handler(self, repo, fake_agents,
                                                    monkeypatch):
        import fabriek.engine.cli as cli_mod

        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        installed = []
        restored = []
        monkeypatch.setattr(cli_mod, "_install_sigterm_handler",
                            lambda: (installed.append(True) or object()))
        monkeypatch.setattr(cli_mod, "_restore_sigterm_handler",
                            lambda prev: restored.append(prev))

        assert cli_mod.main(["pipeline.yaml", "--plan", "plan.md",
                             "--no-viz"]) == 0
        assert installed == [True]
        assert len(restored) == 1


TOP_HELP_COMMANDS = ["containers", "copilot-login", "copilot-models",
                     "report", "run-status", "init", "doctor", "upgrade",
                     "help"]

SUBCOMMAND_PARSERS = [
    ("containers", "fabriek.engine.cli", "_containers_parser"),
    ("copilot-login", "fabriek.engine.cli", "_copilot_login_parser"),
    ("copilot-models", "fabriek.engine.cli", "_copilot_models_parser"),
    ("report", "fabriek.engine.cli", "_report_parser"),
    ("run-status", "fabriek.engine.run_status", "_run_status_parser"),
    ("init", "fabriek.engine.onboarding.init", "_init_parser"),
    ("doctor", "fabriek.engine.onboarding.doctor", "_doctor_parser"),
    ("upgrade", "fabriek.engine.onboarding.upgrade", "_upgrade_parser"),
]


class TestHelp:
    def test_bare_invocation_prints_command_list(self, capsys):
        assert main([]) == 0
        out = capsys.readouterr().out
        assert out.startswith("usage: fabriek")
        for name in TOP_HELP_COMMANDS:
            assert name in out

    def test_help_subcommand_prints_identical_text(self, capsys):
        assert main([]) == 0
        bare = capsys.readouterr().out
        assert main(["help"]) == 0
        assert capsys.readouterr().out == bare

    def test_top_level_help_flags_print_same_list(self, capsys):
        assert main(["help"]) == 0
        expected = capsys.readouterr().out
        for flag in ("--help", "-h"):
            assert main([flag]) == 0
            assert capsys.readouterr().out == expected

    def test_help_rejects_extra_arguments(self, capsys):
        assert main(["help", "extra"]) == 2
        assert "help takes no arguments" in capsys.readouterr().err

    def test_pipeline_help_still_shows_loader_flags(self, repo, capsys):
        with pytest.raises(SystemExit) as excinfo:
            main(["pipeline.yaml", "--help"])
        assert excinfo.value.code == 0
        assert "--plan" in capsys.readouterr().out


class TestTopHelpDrift:
    @pytest.mark.parametrize("command,module,attr", SUBCOMMAND_PARSERS)
    def test_subcommand_description_appears_in_top_help(self, command, module,
                                                        attr):
        import importlib
        parser = getattr(importlib.import_module(module), attr)()
        assert parser.description in cli_mod._TOP_HELP, command


class TestDefaultPipeline:
    def test_default_pipeline_is_used(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        default = tmp_path / "fabriek" / "pipeline.yaml"
        default.parent.mkdir()
        default.write_text("name: tiny\n")
        seen = {}

        def fake_registry(path):
            seen["path"] = path
            raise _Stop()

        monkeypatch.setattr(cli_mod, "_registry_for", fake_registry)
        with pytest.raises(_Stop):
            main(["--dry-run"])
        assert seen["path"] == Path("fabriek/pipeline.yaml")

    def test_missing_default_is_a_loud_error(self, tmp_path, monkeypatch,
                                             capsys):
        monkeypatch.chdir(tmp_path)
        called = []
        monkeypatch.setattr(cli_mod, "_registry_for", called.append)
        assert main(["--dry-run"]) == 1
        assert called == []
        err = capsys.readouterr().err
        assert ("no pipeline at fabriek/pipeline.yaml and none given"
                in err)

    def test_explicit_positional_wins_over_default(self, tmp_path,
                                                   monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "named.yaml").write_text("name: tiny\n")
        seen = {}

        def fake_registry(path):
            seen["path"] = path
            raise _Stop()

        monkeypatch.setattr(cli_mod, "_registry_for", fake_registry)
        with pytest.raises(_Stop):
            main(["named.yaml", "--dry-run"])
        assert seen["path"] == Path("named.yaml")


class TestStartupErrors:
    def test_explicit_missing_pipeline_is_a_concise_error(
            self, tmp_path, monkeypatch, capsys):
        monkeypatch.chdir(tmp_path)
        calls = []
        monkeypatch.setattr(cli_mod, "_registry_for", calls.append)
        code = main(["absent.yaml"])
        err = capsys.readouterr().err
        assert code == 1
        assert "pipeline file not found: absent.yaml" in err
        assert "Traceback (most recent call last)" not in err
        assert calls == []

    def test_explicit_pipeline_directory_is_a_concise_error(
            self, tmp_path, monkeypatch, capsys):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "adir").mkdir()
        code = main(["adir"])
        err = capsys.readouterr().err
        assert code == 1
        assert "pipeline path is not a file: adir" in err

    def test_invalid_yaml_is_concise(self, repo, capsys):
        (repo / "bad.yaml").write_text("steps: [unclosed\n")
        code = main(["bad.yaml", "--dry-run"])
        err = capsys.readouterr().err
        assert code == 1
        assert "invalid YAML" in err
        assert "Traceback (most recent call last)" not in err

    def test_schema_error_is_concise(self, repo, capsys):
        (repo / "bad.yaml").write_text("name: tiny\n")
        code = main(["bad.yaml", "--dry-run"])
        err = capsys.readouterr().err
        assert code == 1
        assert "invalid pipeline config" in err
        assert "input_value" not in err
        assert "errors.pydantic.dev" not in err
        assert "Traceback (most recent call last)" not in err

    def test_startup_secret_error_is_concise(self, repo, monkeypatch, capsys):
        monkeypatch.delenv("TEST_LLM_KEY", raising=False)
        code = main(["pipeline.yaml", "--no-viz"])
        err = capsys.readouterr().err
        assert code == 1
        assert "TEST_LLM_KEY environment variable is required" in err
        assert TRACEBACK_HINT not in err
        assert "Traceback (most recent call last)" not in err

    def test_unexpected_internal_error_is_concise(self, repo, monkeypatch,
                                                  capsys):
        def fake_registry(path):
            raise AttributeError("boom")

        monkeypatch.setattr(cli_mod, "_registry_for", fake_registry)
        code = main(["pipeline.yaml"])
        err = capsys.readouterr().err
        assert code == 1
        assert "internal error: AttributeError: boom" in err
        assert TRACEBACK_HINT in err
        assert "Traceback (most recent call last)" not in err

    def test_traceback_env_reveals_the_traceback(self, repo, monkeypatch,
                                                 capsys):
        monkeypatch.setenv("FABRIEK_TRACEBACK", "1")

        def fake_registry(path):
            raise AttributeError("boom")

        monkeypatch.setattr(cli_mod, "_registry_for", fake_registry)
        code = main(["pipeline.yaml"])
        err = capsys.readouterr().err
        assert code == 1
        assert "Traceback (most recent call last)" in err


def _capture_registry(monkeypatch):
    calls = []

    def fake_registry(path):
        calls.append(path)
        raise _Stop()

    monkeypatch.setattr(cli_mod, "_registry_for", fake_registry)
    return calls


class TestEnvFlag:
    def test_env_file_is_loaded_before_registry(self, repo, tmp_path,
                                                monkeypatch):
        env_file = tmp_path / "secrets.env"
        env_file.write_text("NEW_SECRET=from-file\nTEST_LLM_KEY=file-value\n",
                            encoding="utf-8")
        monkeypatch.delenv("NEW_SECRET", raising=False)
        _capture_registry(monkeypatch)

        with pytest.raises(_Stop):
            main(["pipeline.yaml", "--env", str(env_file)])

        assert os.environ["NEW_SECRET"] == "from-file"
        assert os.environ["TEST_LLM_KEY"] == "sk-test"

    def test_env_file_beats_empty_ambient_value(self, repo, tmp_path,
                                                monkeypatch):
        env_file = tmp_path / "secrets.env"
        env_file.write_text("GITHUB_TOKEN=real-token\n", encoding="utf-8")
        monkeypatch.setenv("GITHUB_TOKEN", "")
        _capture_registry(monkeypatch)

        with pytest.raises(_Stop):
            main(["pipeline.yaml", "--env", str(env_file)])

        assert os.environ["GITHUB_TOKEN"] == "real-token"

    def test_env_file_inside_workspace_is_refused(self, repo, monkeypatch,
                                                  capsys):
        (repo / "secrets.env").write_text("NEW_SECRET=1\n", encoding="utf-8")
        calls = _capture_registry(monkeypatch)

        assert main(["pipeline.yaml", "--env", "secrets.env"]) == 1

        assert calls == []
        assert "inside the workspace" in capsys.readouterr().err

    def test_workspace_itself_is_refused(self, repo, monkeypatch, capsys):
        calls = _capture_registry(monkeypatch)

        assert main(["pipeline.yaml", "--env", "."]) == 1

        assert calls == []
        assert "inside the workspace" in capsys.readouterr().err

    def test_missing_env_file_fails_loudly(self, repo, tmp_path, monkeypatch,
                                           capsys):
        calls = _capture_registry(monkeypatch)

        code = main(["pipeline.yaml", "--env", str(tmp_path / "absent.env")])

        assert code == 1
        assert calls == []
        assert "not found" in capsys.readouterr().err

    def test_no_env_flag_leaves_environment_alone(self, repo, monkeypatch):
        monkeypatch.delenv("NEW_SECRET", raising=False)
        _capture_registry(monkeypatch)

        with pytest.raises(_Stop):
            main(["pipeline.yaml"])

        assert "NEW_SECRET" not in os.environ


class TestFanoutIdAutoOpen:
    def test_fanout_id_suppresses_graph_auto_open(self, repo, fake_agents,
                                                  monkeypatch, capsys):
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        monkeypatch.setattr("fabriek.engine.graph.kill_listeners_on_port",
                            lambda *a, **k: None)
        captured = {}

        def fake_serve_viz(*args, **kwargs):
            captured.update(kwargs)
            return (types.SimpleNamespace(
                server_address=("127.0.0.1", 8321)), object())

        monkeypatch.setattr("fabriek.viz.serve_viz", fake_serve_viz)
        opened = []
        monkeypatch.setattr("webbrowser.open", opened.append)
        monkeypatch.setenv("FABRIEK_FANOUT_ID", "test-fanout")

        code = main(["pipeline.yaml", "--plan", "plan.md"], keep_alive=False)

        assert code == 0
        assert captured["fanout_id"] == "test-fanout"
        assert opened == []
        assert "Live graph viz: http://127.0.0.1:8321" in capsys.readouterr().out

    def test_auto_open_flag_overrides_fanout_id(self, repo, fake_agents,
                                                monkeypatch, capsys):
        fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
        monkeypatch.setattr("fabriek.engine.graph.kill_listeners_on_port",
                            lambda *a, **k: None)
        monkeypatch.setattr(
            "fabriek.viz.serve_viz",
            lambda *a, **k: (types.SimpleNamespace(
                server_address=("127.0.0.1", 8321)), object()))
        opened = []
        monkeypatch.setattr("webbrowser.open", opened.append)
        monkeypatch.setenv("FABRIEK_FANOUT_ID", "test-fanout")
        monkeypatch.setenv("FABRIEK_FANOUT_AUTO_OPEN", "1")

        code = main(["pipeline.yaml", "--plan", "plan.md"], keep_alive=False)

        assert code == 0
        assert opened == ["http://127.0.0.1:8321"]
        assert "Live graph viz: http://127.0.0.1:8321" in (
            capsys.readouterr().out)


class TestPluginUsageExit:
    def test_single_run_plugin_usage_error_is_exit_2(
            self, repo, tmp_path, monkeypatch, capsys):
        ext_dir = tmp_path / "extensions"
        ext_dir.mkdir()
        module = "cli_plugin_usage_probe"
        (ext_dir / f"{module}.py").write_text(
            "from fabriek.plugin.loaders import PluginUsageError\n"
            "\n"
            "class Loader:\n"
            "    name = 'badresolve'\n"
            "    defaultable = False\n"
            "    def add_cli_args(self, parser, *, multi=False):\n"
            "        parser.add_argument('--bad', dest='bad',\n"
            "                            action='store_true', default=None)\n"
            "    def resolve(self, args):\n"
            "        raise PluginUsageError('bad resolve from the loader')\n"
            "\n"
            "class Extension:\n"
            "    name = 'badresolve'\n"
            "    def register(self, registry):\n"
            "        registry.add_document_loader(Loader())\n",
            encoding="utf-8")
        text = (
            "name: plugin-usage\n"
            "llm:\n"
            "  model: openai/deepseek-flash\n"
            "  base_url: https://api.deepseek.com\n"
            "  api_key_env: TEST_LLM_KEY\n"
            "state_dir: .pr\n"
            "agents_dir: sdk_agents\n"
            "deps_policy: open\n"
            f"extensions: [{module}:Extension]\n"
            f"extensions_dir: {ext_dir}\n"
            "steps:\n"
            "  - name: noop\n"
            "    command: 'true'\n"
            "    on_pass: success\n"
        )
        write_pipeline(repo, "plugin-usage.yaml", text)
        monkeypatch.delenv("FABRIEK_FANOUT_PARENT_TOKEN", raising=False)

        code = main(["plugin-usage.yaml", "--bad", "--dry-run"])

        err = capsys.readouterr().err
        assert code == 2
        assert "bad resolve from the loader" in err
        assert TRACEBACK_HINT not in err
