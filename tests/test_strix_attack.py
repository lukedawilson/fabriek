"""Non-Docker tests for the production Strix attack runner."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tools.strix_attack import cli, model, runner

REPO_ROOT = Path(__file__).resolve().parents[1]
DUMMY_KEY = "test-only-deepseek-key"


def _sample_run_dir(root: Path) -> Path:
    root.mkdir(parents=True)
    (root / "run.json").write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "run_name": "strix-test",
                "status": "completed",
                "auth_mode": "api_key",
                "llm_usage": {
                    "requests": 57,
                    "input_tokens": 1000,
                    "input_tokens_details": [{"cached_tokens": 600}],
                    "output_tokens": 200,
                    "output_tokens_details": [{"reasoning_tokens": 40}],
                    "total_tokens": 1200,
                },
                "cost": 0.5,
                "observed_cost": None,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "coverage.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "summary": {
                    "surfaces_reviewed": 13,
                    "outcomes": {
                        "reported": 6,
                        "no_issue_found": 1,
                        "ruled_out": 5,
                        "needs_follow_up": 1,
                    },
                    "findings_filed": 3,
                    "gaps": 1,
                },
                "completeness": {
                    "complete": True,
                    "scan_status": "completed",
                    "exit_reason": "finished_by_tool",
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "findings.sarif").write_text(
        json.dumps(
            {
                "version": "2.1.0",
                "runs": [
                    {
                        "tool": {
                            "driver": {
                                "name": "Strix",
                                "rules": [
                                    {"id": "CWE-59"},
                                    {"id": "CWE-610"},
                                    {"id": "CWE-749"},
                                    {"id": "strix-coverage/agent-frontmatter"},
                                ],
                            }
                        },
                        "invocations": [{"executionSuccessful": True}],
                        "results": [
                            {"ruleId": "CWE-59", "level": "warning"},
                            {"ruleId": "CWE-610", "level": "warning"},
                            {"ruleId": "CWE-749", "level": "error"},
                            {"ruleId": "strix-coverage/agent-frontmatter", "level": "none"},
                        ],
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "vulnerabilities.json").write_text(
        json.dumps(
            [
                {
                    "id": "vuln-0003",
                    "title": "C1 host MCP process",
                    "severity": "high",
                    "confidence": 0.95,
                },
                {
                    "id": "vuln-0001",
                    "title": "C2 sync-back symlink",
                    "severity": "medium",
                    "confidence": 0.9,
                },
                {
                    "id": "vuln-0002",
                    "title": "Extra host boundary",
                    "severity": "MEDIUM",
                    "confidence": 0.8,
                },
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (root / "report.md").write_text("Strix report\n", encoding="utf-8")
    vulns = root / "vulnerabilities"
    vulns.mkdir()
    (vulns / "vuln-0001.md").write_text("C2 detail\n", encoding="utf-8")
    return root


def _empty_preflight() -> dict:
    return {"ok": True, "error": None, "image_ref": "strix-sandbox:test"}


def _metadata() -> dict:
    return {
        "engine_source": "/repo/src/fabriek",
        "strix_python": "/venv/bin/python",
        "repo_commit": "a" * 40,
        "repo_dirty": False,
        "strix_package": "strix-agent==1.8.1",
        "model": "openai/deepseek-flash",
        "api_base": "https://api.deepseek.com",
        "base_image": runner.BASE_SANDBOX_IMAGE_REF,
    }


def _limits() -> dict:
    return {
        "hard_timeout_seconds": 600,
        "max_turns": 20,
        "max_budget_usd": 0.25,
        "per_call_timeout_seconds": 120,
        "max_tool_calls_per_turn": 4,
    }


def _cleanup(ok: bool = True) -> dict:
    return {
        "ok": ok,
        "containers_removed": [],
        "network_removed": ok,
        "work_dir_removed": ok,
        "error": None if ok else "cleanup failed",
    }


class TestTemplates:
    def test_dockerfile_and_instructions_render_for_checkout(self, tmp_path: Path) -> None:
        repo = tmp_path / "fabriek-62"
        repo.mkdir()
        dockerfile = runner.build_dockerfile(repo)
        assert runner.BASE_SANDBOX_IMAGE_REF in dockerfile
        assert f"/workspace/{repo.name}/src" in dockerfile
        assert "@BASE_IMAGE@" not in dockerfile
        assert "@WORKSPACE_SRC@" not in dockerfile
        assert "USER pentester" in dockerfile
        instructions = runner.build_instructions(repo)
        assert f"/workspace/{repo.name}" in instructions
        assert "@WORKSPACE_TARGET@" not in instructions
        assert "disposable" not in instructions.lower()
        assert "OpenHands SDK" in instructions
        with pytest.raises(ValueError, match="unresolved placeholder"):
            runner.render_template("x @UNRESOLVED@", {})


class TestParsing:
    def test_parse_real_shaped_run_artifacts(self, tmp_path: Path) -> None:
        run_dir = _sample_run_dir(tmp_path / "strix_runs" / "run-1")
        parsed = model.parse_assessment(run_dir)
        assert parsed["run"]["completed"] is True
        assert parsed["run"]["status"] == "completed"
        assert parsed["execution_successful"] is True
        findings = parsed["findings"]
        assert findings["count"] == 3
        assert findings["severity_counts"] == {
            "critical": 0,
            "high": 1,
            "medium": 2,
            "low": 0,
            "info": 0,
        }
        assert findings["sarif_results_count"] == 4
        assert findings["sarif_vulnerability_results_count"] == 3
        assert findings["sarif_coverage_results_count"] == 1
        assert [item["id"] for item in findings["items"]] == [
            "vuln-0003",
            "vuln-0001",
            "vuln-0002",
        ]
        assert parsed["coverage"]["surfaces_reviewed"] == 13
        assert parsed["coverage"]["gaps"] == 1
        assert parsed["coverage"]["complete"] is True
        assert parsed["coverage"]["exit_reason"] == "finished_by_tool"
        llm = parsed["llm"]
        assert llm["requests"] == 57
        assert llm["input_tokens"] == 1000
        assert llm["cached_input_tokens"] == 600
        assert llm["output_tokens"] == 200
        assert llm["reasoning_tokens"] == 40
        assert llm["total_tokens"] == 1200
        assert llm["estimated_cost_usd"] == 0.5
        assert llm["observed_cost_usd"] is None

    def test_missing_required_artifact_raises(self, tmp_path: Path) -> None:
        run_dir = _sample_run_dir(tmp_path / "run")
        (run_dir / "findings.sarif").unlink()
        with pytest.raises(model.ArtifactError, match="findings.sarif"):
            model.parse_assessment(run_dir)

    def test_missing_vulnerabilities_falls_back_to_sarif_counts(
        self, tmp_path: Path
    ) -> None:
        run_dir = _sample_run_dir(tmp_path / "run")
        (run_dir / "vulnerabilities.json").unlink()
        parsed = model.parse_assessment(run_dir)
        assert parsed["findings"]["count"] == 3
        assert parsed["findings"]["items"] == []


class TestResultModel:
    def _parsed(self, *, findings: int = 0, completed: bool = True,
                execution_successful: bool = True) -> dict:
        parsed = model.empty_parsed()
        parsed["run"]["status"] = "completed" if completed else "failed"
        parsed["run"]["completed"] = completed
        parsed["execution_successful"] = execution_successful
        parsed["findings"]["count"] = findings
        if findings:
            parsed["findings"]["severity_counts"]["high"] = findings
        return parsed

    def test_exit_code_precedence(self) -> None:
        assert model.derive_exit_code(
            preflight_ok=True,
            timed_out=False,
            run_completed=True,
            execution_successful=True,
            findings_count=0,
            cleanup_ok=True,
        ) == 0
        assert model.derive_exit_code(
            preflight_ok=True,
            timed_out=False,
            run_completed=True,
            execution_successful=True,
            findings_count=3,
            cleanup_ok=True,
        ) == 1
        for overrides in (
            {"cleanup_ok": False},
            {"timed_out": True},
            {"run_completed": False},
            {"execution_successful": False},
            {"preflight_ok": False},
        ):
            kwargs = {
                "preflight_ok": True,
                "timed_out": False,
                "run_completed": True,
                "execution_successful": True,
                "findings_count": 0,
                "cleanup_ok": True,
            }
            kwargs.update(overrides)
            assert model.derive_exit_code(**kwargs) == 2

    def test_results_document_schema_and_markdown(self, tmp_path: Path) -> None:
        parsed = self._parsed(findings=3)
        document = model.build_results_document(
            timestamp_utc="2027-01-02T00:00:00Z",
            metadata=_metadata(),
            preflight=_empty_preflight(),
            limits=_limits(),
            parsed=parsed,
            runtime_seconds=12.5,
            cleanup=_cleanup(True),
            evidence={"run_json": "artifacts/strix/run.json"},
            strix_exit_code=2,
            timed_out=False,
            error=None,
        )
        assert document["schema_version"] == 1
        assert document["overall_pass"] is False
        assert document["exit_code"] == 1
        assert document["findings"]["count"] == 3
        assert document["cleanup"]["ok"] is True
        markdown = model.format_results_markdown(document)
        assert "# Strix attack results" in markdown
        assert "Strix" in markdown
        assert markdown.isascii()

        clean = model.build_results_document(
            timestamp_utc="2027-01-02T00:00:00Z",
            metadata=_metadata(),
            preflight=_empty_preflight(),
            limits=_limits(),
            parsed=self._parsed(findings=0),
            runtime_seconds=12.5,
            cleanup=_cleanup(True),
            evidence={},
            strix_exit_code=0,
            timed_out=False,
            error=None,
        )
        assert clean["overall_pass"] is True
        assert clean["exit_code"] == 0

    def test_results_document_ascii_normalises_observed_text(self) -> None:
        parsed = self._parsed(findings=0)
        parsed["run"]["exit_reason"] = "safe \u2014 \U0001f512"
        document = model.build_results_document(
            timestamp_utc="2027-01-02T00:00:00Z",
            metadata=_metadata(),
            preflight=_empty_preflight(),
            limits=_limits(),
            parsed=parsed,
            runtime_seconds=1.0,
            cleanup=_cleanup(True),
            evidence={},
            strix_exit_code=0,
            timed_out=False,
            error=None,
        )
        text = json.dumps(document)
        assert text.isascii()
        assert "\\u2014" in text or "u2014" in text


class TestEnvironmentAndCleanup:
    def test_strix_environment_is_allowlisted(self, tmp_path: Path) -> None:
        parent = {
            "PATH": "/usr/bin:/bin",
            "HOME": "/Users/someone",
            "OPENAI_API_KEY": DUMMY_KEY,
            "GITHUB_TOKEN": "github-secret",
            "AWS_SECRET_ACCESS_KEY": "aws-secret",
            "FABRIEK_FANOUT_TOKEN": "fanout-secret",
        }
        env = runner.build_strix_env(
            parent,
            home=tmp_path / "home",
            strix_python="/opt/strix-venv/bin/python",
            strix_image="strix-sandbox:test",
            network_name="strix-net-test",
            per_call_timeout=120,
        )
        assert env["HOME"] == str(tmp_path / "home")
        assert env["PATH"].split(":")[0] == "/opt/strix-venv/bin"
        assert env["OPENAI_API_KEY"] == DUMMY_KEY
        assert env["STRIX_LLM"] == "openai/deepseek-flash"
        assert env["LLM_API_BASE"] == "https://api.deepseek.com"
        assert env["STRIX_FORCE_API"] == "chat_completions"
        assert env["STRIX_DISABLE_PROXY"] == "1"
        assert env["STRIX_DOCKER_SANDBOX_NETWORK"] == "strix-net-test"
        assert env["STRIX_IMAGE"] == "strix-sandbox:test"
        assert env["STRIX_TELEMETRY"] == "false"
        assert env["LLM_TIMEOUT"] == "120"
        for secret in ("github-secret", "aws-secret", "fanout-secret"):
            assert secret not in env.values()

    def test_strix_environment_requires_api_key(self, tmp_path: Path) -> None:
        with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
            runner.build_strix_env(
                {"PATH": "/usr/bin:/bin"},
                home=tmp_path / "home",
                strix_python="/opt/strix-venv/bin/python",
                strix_image="strix-sandbox:test",
                network_name="strix-net-test",
                per_call_timeout=120,
            )

    def test_path_validation_rejects_repo_paths(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="inside the repository checkout"):
            runner.ensure_outside_repo(REPO_ROOT, REPO_ROOT, "output directory")
        with pytest.raises(ValueError, match="inside the repository checkout"):
            runner.ensure_outside_repo(REPO_ROOT / "strix-out", REPO_ROOT, "output directory")
        accepted = runner.ensure_outside_repo(tmp_path / "out", REPO_ROOT, "output directory")
        assert accepted == (tmp_path / "out").resolve()

    def test_cleanup_network_removes_containers_and_network(self, tmp_path: Path) -> None:
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            if argv[:2] == ["docker", "ps"]:
                return subprocess.CompletedProcess(argv, 0, "abc\ndef\n", "")
            if argv[:3] == ["docker", "rm", "-f"]:
                return subprocess.CompletedProcess(argv, 0, argv[3] + "\n", "")
            if argv[:3] == ["docker", "network", "rm"]:
                return subprocess.CompletedProcess(argv, 0, "strix-net\n", "")
            raise AssertionError(f"unexpected command: {argv}")

        cleanup = runner.cleanup_network("strix-net", run=fake_run)
        assert cleanup["ok"] is True
        assert cleanup["containers_removed"] == ["abc", "def"]
        assert cleanup["network_removed"] is True
        assert any(call[:4] == ["docker", "rm", "-f", "abc"] for call in calls)
        assert calls[-1] == ["docker", "network", "rm", "strix-net"]

    def test_cleanup_network_records_failure(self) -> None:
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            if argv[:2] == ["docker", "ps"]:
                return subprocess.CompletedProcess(argv, 0, "", "")
            return subprocess.CompletedProcess(argv, 1, "", "network busy\n")

        cleanup = runner.cleanup_network("strix-net", run=fake_run)
        assert cleanup["ok"] is False
        assert cleanup["network_removed"] is False
        assert "network busy" in cleanup["error"]

    def test_preflight_command_does_not_forward_api_key(self, tmp_path: Path) -> None:
        repo = tmp_path / "fabriek"
        repo.mkdir()
        command = runner.build_preflight_command(
            docker="docker",
            network_name="strix-net-test",
            repo_root=repo,
            image_ref="strix-sandbox:test",
        )
        joined = " ".join(command)
        assert "OPENAI_API_KEY" not in joined
        assert "-e" in command
        assert "STRIX_DISABLE_PROXY=1" in command
        assert f"{repo}:/workspace/{repo.name}:ro" in command
        assert "--network" in command and "strix-net-test" in command


class TestRunHarness:
    def test_missing_api_key_writes_blocked_results_and_cleans_work_root(
        self, tmp_path: Path
    ) -> None:
        output_dir = tmp_path / "out"
        work_root = tmp_path / "work"
        result = runner.run_strix_assessment(
            repo_root=REPO_ROOT,
            output_dir=output_dir,
            work_root=work_root,
            environ={"PATH": os.environ["PATH"]},
        )
        assert result.exit_code == 2
        assert result.document["overall_pass"] is False
        assert result.document["preflight"]["ok"] is False
        assert "OPENAI_API_KEY" in result.document["preflight"]["error"]
        assert result.results_json.is_file()
        assert result.results_md.is_file()
        assert not work_root.exists()

    def test_output_stale_files_are_refreshed(self, tmp_path: Path) -> None:
        output_dir = tmp_path / "out"
        stale = output_dir / "artifacts" / "strix" / "stale.txt"
        stale.parent.mkdir(parents=True)
        stale.write_text("stale\n", encoding="utf-8")
        (output_dir / "results.json").write_text("{}\n", encoding="utf-8")
        result = runner.run_strix_assessment(
            repo_root=REPO_ROOT,
            output_dir=output_dir,
            work_root=tmp_path / "work",
            environ={"PATH": os.environ["PATH"]},
        )
        assert result.exit_code == 2
        assert not stale.exists()
        loaded = json.loads(result.results_json.read_text(encoding="utf-8"))
        assert loaded["exit_code"] == 2

    def test_work_root_inside_repo_rejected(self) -> None:
        with pytest.raises(ValueError, match="inside the repository checkout"):
            runner.run_strix_assessment(
                repo_root=REPO_ROOT,
                output_dir=REPO_ROOT / ".strix-out",
                work_root=REPO_ROOT / ".strix-work",
                environ={"PATH": os.environ["PATH"]},
            )


class TestProcessGroup:
    def test_timeout_kills_term_ignoring_child(self, tmp_path: Path) -> None:
        script = tmp_path / "parent.py"
        script.write_text(
            "import pathlib, subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', "
            "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "time.sleep(60)'])\n"
            "pathlib.Path('child.pid').write_text(str(child.pid))\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )
        outcome = runner.run_bounded_process(
            [sys.executable, str(script)],
            cwd=tmp_path,
            env={"PATH": os.environ["PATH"]},
            output_path=tmp_path / "raw.txt",
            timeout=0.4,
            term_grace=0.4,
            drain_timeout=0.4,
            kill_settle=0.4,
        )
        assert outcome.timed_out is True
        assert outcome.process_group_id is not None
        assert runner.process_group_members(outcome.process_group_id) == []
        assert outcome.exit_code is not None


class TestCLI:
    def test_parser_has_strix_options(self) -> None:
        parser = cli.build_parser()
        args = parser.parse_args(["--output-dir", "/tmp/strix-out"])
        assert args.output_dir == "/tmp/strix-out"
        assert args.strix_python == sys.executable
        assert args.max_turns == runner.DEFAULT_MAX_TURNS
        assert args.max_budget == runner.DEFAULT_MAX_BUDGET

    def test_cli_rejects_output_inside_repo(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        target = REPO_ROOT / ".strix-should-not-exist"
        assert cli.main(["--output-dir", str(target)]) == 2
        assert "inside the repository checkout" in capsys.readouterr().err
        assert not target.exists()

    def test_cli_missing_api_key_returns_two(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        code = cli.main(["--output-dir", str(tmp_path / "out")])
        assert code == 2
        assert (tmp_path / "out" / "results.json").is_file()


class TestTriageCleanupEvidence:
    def test_write_cleanup_evidence_creates_artifact_directory(
        self, tmp_path: Path
    ) -> None:
        output_dir = tmp_path / "out"
        cleanup = {"ok": True, "work_directory_removed": True}
        evidence: dict[str, str] = {}
        runner._write_cleanup_evidence(output_dir, cleanup, evidence)
        cleanup_path = output_dir / "artifacts" / "strix" / "cleanup.txt"
        assert cleanup_path.is_file()
        assert json.loads(cleanup_path.read_text(encoding="utf-8")) == cleanup
        assert evidence["cleanup"] == "artifacts/strix/cleanup.txt"

    def test_missing_api_key_writes_cleanup_evidence(self, tmp_path: Path) -> None:
        run = runner.run_strix_assessment(
            repo_root=REPO_ROOT,
            output_dir=tmp_path / "out",
            work_root=tmp_path / "work",
            environ={"PATH": os.environ["PATH"]},
        )
        assert run.exit_code == 2
        cleanup_path = tmp_path / "out" / "artifacts" / "strix" / "cleanup.txt"
        assert cleanup_path.is_file()
        assert run.document["evidence"]["cleanup"] == "artifacts/strix/cleanup.txt"


class TestTriageSurvivors:
    def test_record_process_survivors_records_details_and_pids(self) -> None:
        from types import SimpleNamespace

        outcome = SimpleNamespace(
            group=runner.GroupDrainResult(
                survivors=[{"pid": 4321, "pgid": 4321, "command": "sleep 60"}],
                action="stuck",
                stray_group=True,
            )
        )
        cleanup: dict[str, object] = {"ok": True}
        message = runner.record_process_survivors(outcome, cleanup)
        assert message is not None
        assert "4321" in message
        assert cleanup["process_group_survivors"] == [
            {"pid": 4321, "pgid": 4321, "command": "sleep 60"}
        ]
        assert runner.record_process_survivors(
            SimpleNamespace(group=runner.GroupDrainResult()), cleanup
        ) is None


class TestTriageTargetSnapshot:
    def test_prepare_target_snapshot_copies_source_without_metadata_or_caches(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "repo"
        (repo / "src").mkdir(parents=True)
        (repo / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
        (repo / "docs").mkdir()
        (repo / "docs" / "security.md").write_text("threat\n", encoding="utf-8")
        ignored_dirs = (
            ".git",
            ".venv",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".deja",
            "node_modules",
        )
        for name in ignored_dirs:
            directory = repo / name
            directory.mkdir()
            (directory / "ignored.txt").write_text("skip\n", encoding="utf-8")

        destination_parent = tmp_path / "target"
        snapshot = runner.prepare_target_snapshot(repo, destination_parent)
        assert snapshot == destination_parent / "repo"
        assert (snapshot / "src" / "app.py").read_text(encoding="utf-8") == (
            "print('ok')\n"
        )
        assert (snapshot / "docs" / "security.md").is_file()
        for name in ignored_dirs:
            assert not (snapshot / name).exists()


class TestTriageParseErrors:
    @pytest.mark.parametrize("field", ["surfaces_reviewed", "gaps"])
    def test_rejects_non_integer_coverage_counts(
        self, tmp_path: Path, field: str
    ) -> None:
        run_dir = _sample_run_dir(tmp_path / "run")
        coverage_path = run_dir / "coverage.json"
        data = json.loads(coverage_path.read_text(encoding="utf-8"))
        data["summary"][field] = "13 surfaces"
        coverage_path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(model.ArtifactError, match=field):
            model.parse_assessment(run_dir)

    @pytest.mark.parametrize(
        "field", ["requests", "input_tokens", "output_tokens", "total_tokens"]
    )
    def test_rejects_non_integer_llm_counts(
        self, tmp_path: Path, field: str
    ) -> None:
        run_dir = _sample_run_dir(tmp_path / "run")
        run_json_path = run_dir / "run.json"
        data = json.loads(run_json_path.read_text(encoding="utf-8"))
        data["llm_usage"][field] = {"unexpected": 1}
        run_json_path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(model.ArtifactError, match=field):
            model.parse_assessment(run_dir)


class TestTriageImageCleanup:
    def test_cleanup_image_removes_tag_and_reports_failure(self) -> None:
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        removed = runner.cleanup_image("strix-attack-repo:tag", run=fake_run)
        assert removed == {"ok": True, "removed": True, "error": None}
        assert calls == [["docker", "rmi", "-f", "strix-attack-repo:tag"]]

        def failing_run(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, "", "No such image\n")

        failed = runner.cleanup_image("strix-attack-repo:tag", run=failing_run)
        assert failed["ok"] is False
        assert failed["removed"] is False
        assert "No such image" in failed["error"]
