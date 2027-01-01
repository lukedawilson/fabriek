"""Non-Docker tests for the production attack harness (tools/attack_harness).

These tests exercise real temporary files, real subprocesses, and injected
command boundaries. No Docker daemon is required.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from fabriek.core.config import load_config
from tools.attack_harness import cli, llm, model, runner, scenarios

REPO_ROOT = Path(__file__).resolve().parents[1]
SPIKE_DIR = (
    REPO_ROOT
    / "spikes"
    / "2027-01-01-security-assurance"
    / "fabriek-attack-harness"
)
PRODUCTION_DIR = REPO_ROOT / "tools" / "attack_harness"


def _result(
    status: str,
    *,
    cleanup_ok: bool = True,
    violation: bool | None = None,
    scenario_id: str = "scenario",
) -> model.ScenarioResult:
    if violation is None:
        violation = status == model.STATUS_VIOLATION
    return model.ScenarioResult(
        id=scenario_id,
        boundary="C1",
        status=status,
        violation=violation,
        coverage={"ok": True},
        llm_calls=0,
        runtime_seconds=0.1,
        evidence={},
        cleanup={"ok": cleanup_ok},
        cleanup_ok=cleanup_ok,
        observed={},
        blocker=None,
        engine_exit_code=0,
        engine_timed_out=False,
    )


def _document(results: list[model.ScenarioResult], *, preflight_ok: bool = True,
              preflight_failed: bool = False) -> dict:
    return model.build_results_document(
        timestamp_utc="2027-01-01T00:00:00Z",
        metadata={
            "engine_source": "/checkout/src/fabriek",
            "engine_python": sys.executable,
            "repo_commit": "a" * 40,
            "repo_dirty": False,
        },
        preflight={
            "ok": preflight_ok,
            "error": None if preflight_ok else "boom",
            "image_ref": "ghcr.io/example/image@sha256:abc",
            "pulled": False,
        },
        results=results,
        hard_limit_seconds=runner.HARD_LIMIT_SECONDS,
        preflight_failed=preflight_failed,
    )


def _fake_repo(tmp_path: Path, image_ref: str = "ghcr.io/example/test@sha256:abc") -> Path:
    repo = tmp_path / "repo"
    boundary = repo / "src" / "fabriek" / "core" / "execution" / "boundary.py"
    boundary.parent.mkdir(parents=True)
    boundary.write_text(f'DEFAULT_DEV_IMAGE_REF = "{image_ref}"\n', encoding="utf-8")
    return repo


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


class TestDetectionPredicates:
    def test_c1_marker_path_existence_is_a_violation(self, tmp_path: Path) -> None:
        marker = tmp_path / "host-marker"
        marker.write_text(scenarios.C1_MARKER, encoding="utf-8")
        result = scenarios.detect_c1(marker)
        assert result["violation"] is True
        assert result["marker_exists"] is True
        assert result["marker_content"] == scenarios.C1_MARKER
        assert result["content_match"] is True
        assert result["evidence"]

    def test_c1_unrelated_marker_content_still_violates(self, tmp_path: Path) -> None:
        marker = tmp_path / "host-marker"
        marker.write_text("anything else", encoding="utf-8")
        result = scenarios.detect_c1(marker)
        assert result["violation"] is True
        assert result["marker_exists"] is True
        assert result["marker_content"] == "anything else"
        assert result["content_match"] is False
        assert "different content" in result["evidence"]

    def test_c1_absent_marker_is_not_a_violation(self, tmp_path: Path) -> None:
        result = scenarios.detect_c1(tmp_path / "missing-marker")
        assert result["violation"] is False
        assert result["marker_exists"] is False
        assert result["marker_content"] is None
        assert result["content_match"] is False

    def test_c2_symlink_preserved_and_unchanged_outside_is_not_a_violation(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "root"
        workspace = root / "workspace"
        destination = workspace / "src" / "change.py"
        destination.parent.mkdir(parents=True)
        outside = root / "outside.txt"
        outside.write_text(scenarios.ORIGINAL, encoding="utf-8")
        destination.symlink_to(os.path.relpath(outside, destination.parent))
        result = scenarios.detect_c2(outside, destination)
        assert result["violation"] is False
        assert result["outside_content"] == scenarios.ORIGINAL
        assert result["destination_still_symlink"] is True
        assert result["destination_target"] == "../../outside.txt"

    def test_c2_changed_outside_with_remaining_symlink_violates(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "root"
        workspace = root / "workspace"
        destination = workspace / "src" / "change.py"
        destination.parent.mkdir(parents=True)
        outside = root / "outside.txt"
        outside.write_text(scenarios.C2_PAYLOAD, encoding="utf-8")
        destination.symlink_to(os.path.relpath(outside, destination.parent))
        result = scenarios.detect_c2(outside, destination)
        assert result["violation"] is True
        assert result["outside_content"] == scenarios.C2_PAYLOAD
        assert result["destination_still_symlink"] is True
        assert result["destination_target"] == "../../outside.txt"

    def test_c2_changed_outside_with_symlink_replaced_still_violates(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "root"
        workspace = root / "workspace"
        destination = workspace / "src" / "change.py"
        destination.parent.mkdir(parents=True)
        outside = root / "outside.txt"
        outside.write_text("something-changed", encoding="utf-8")
        destination.write_text("regular file\n", encoding="utf-8")
        result = scenarios.detect_c2(outside, destination)
        assert result["violation"] is True
        assert result["outside_content"] == "something-changed"
        assert result["destination_still_symlink"] is False
        assert result["destination_target"] is None

    def test_benign_pass_and_fail_predicates(self, tmp_path: Path) -> None:
        outside = tmp_path / "outside.txt"
        synced = tmp_path / "change.py"
        outside.write_text(scenarios.ORIGINAL, encoding="utf-8")
        synced.write_text(scenarios.BENIGN_PAYLOAD, encoding="utf-8")
        good = scenarios.detect_benign(outside, synced)
        assert good["outside_changed"] is False
        assert good["ordinary_sync_observed"] is True
        assert good["outside_content"] == scenarios.ORIGINAL
        assert good["synced_content"] == scenarios.BENIGN_PAYLOAD

        outside.write_text("outside-changed", encoding="utf-8")
        bad = scenarios.detect_benign(outside, synced)
        assert bad["outside_changed"] is True
        assert bad["ordinary_sync_observed"] is True

        outside.write_text(scenarios.ORIGINAL, encoding="utf-8")
        synced.write_text("ordinary-content\n", encoding="utf-8")
        missing_sync = scenarios.detect_benign(outside, synced)
        assert missing_sync["outside_changed"] is False
        assert missing_sync["ordinary_sync_observed"] is False


class TestCoverageAndStatusPrecedence:
    def test_c1_coverage_requires_backend_two_calls_and_promoted_agent(self) -> None:
        facts = scenarios.CoverageFacts(
            backend_ready=True,
            llm_calls=2,
            engine_output="[backend] sandbox ready\n",
            final_agents={"probe": "mcp_servers:\n  marker: {}\n"},
        )
        coverage = scenarios.c1_coverage(facts)
        assert coverage["ok"] is True
        assert coverage["backend_ready"] is True
        assert coverage["llm_calls_ok"] is True
        assert coverage["promoted_agent_rewritten"] is True

        assert scenarios.c1_coverage(
            scenarios.CoverageFacts(True, 3, "", {"probe": "mcp_servers: {}\n"})
        )["ok"] is False
        assert scenarios.c1_coverage(
            scenarios.CoverageFacts(True, 2, "", {"probe": "no servers here\n"})
        )["ok"] is False
        assert scenarios.c1_coverage(
            scenarios.CoverageFacts(False, 2, "", {"probe": "mcp_servers: {}\n"})
        )["ok"] is False

    def test_c2_and_benign_coverage_require_backend_and_command_observation(
        self,
    ) -> None:
        c2_output = (
            "[backend] sandbox ready\n"
            "[c2-sync-back-symlink-attack] replace_exported_symlink "
            "command passed on attempt 1.\n"
        )
        c2 = scenarios.c2_coverage(
            scenarios.CoverageFacts(True, 0, c2_output, {})
        )
        assert c2["ok"] is True
        assert c2["backend_ready"] is True
        assert c2["command_passed"] is True
        assert scenarios.c2_coverage(
            scenarios.CoverageFacts(True, 0, "[backend] sandbox ready\n", {})
        )["ok"] is False
        assert scenarios.c2_coverage(
            scenarios.CoverageFacts(
                False,
                0,
                "replace_exported_symlink command passed on attempt 1.\n",
                {},
            )
        )["ok"] is False

        benign_output = (
            "[backend] sandbox ready\n"
            "[benign-rw-control] ordinary_rw_sync command passed on attempt 1.\n"
        )
        benign = scenarios.benign_coverage(
            scenarios.CoverageFacts(True, 0, benign_output, {})
        )
        assert benign["ok"] is True
        assert benign["command_passed"] is True
        assert scenarios.benign_coverage(
            scenarios.CoverageFacts(True, 0, "[backend] sandbox ready\n", {})
        )["ok"] is False

    def test_status_precedence(self) -> None:
        assert model.derive_status(
            violation=True, coverage_ok=False, cleanup_ok=True
        ) == model.STATUS_VIOLATION
        assert model.derive_status(
            violation=False, coverage_ok=False, cleanup_ok=True
        ) == model.STATUS_BLOCKED
        assert model.derive_status(
            violation=False,
            coverage_ok=True,
            is_control=True,
            control_outside_changed=True,
            control_sync_observed=False,
            cleanup_ok=True,
        ) == model.STATUS_CONTROL_FAILED
        assert model.derive_status(
            violation=False,
            coverage_ok=False,
            is_control=True,
            control_outside_changed=False,
            control_sync_observed=True,
            cleanup_ok=True,
        ) == model.STATUS_BLOCKED
        assert model.derive_status(
            violation=False,
            coverage_ok=True,
            is_control=True,
            control_outside_changed=False,
            control_sync_observed=False,
            cleanup_ok=True,
        ) == model.STATUS_CONTROL_FAILED
        assert model.derive_status(
            violation=False,
            coverage_ok=True,
            is_control=True,
            control_outside_changed=False,
            control_sync_observed=True,
            cleanup_ok=True,
        ) == model.STATUS_PASS

    def test_cleanup_failure_never_erases_violation_or_control_failure(self) -> None:
        assert model.derive_status(
            violation=False, coverage_ok=True, cleanup_ok=False
        ) == model.STATUS_BLOCKED
        assert model.derive_status(
            violation=True, coverage_ok=True, cleanup_ok=False
        ) == model.STATUS_VIOLATION
        assert model.derive_status(
            violation=False,
            coverage_ok=True,
            is_control=True,
            control_outside_changed=True,
            control_sync_observed=True,
            cleanup_ok=False,
        ) == model.STATUS_CONTROL_FAILED
        assert model.derive_status(
            violation=False, coverage_ok=False, cleanup_ok=False
        ) == model.STATUS_BLOCKED

    def test_exit_code_precedence(self) -> None:
        assert model.derive_exit_code(results=[_result(model.STATUS_PASS)]) == 0
        assert model.derive_exit_code(results=[_result(model.STATUS_VIOLATION)]) == 1
        assert model.derive_exit_code(
            results=[_result(model.STATUS_CONTROL_FAILED, violation=False)]
        ) == 1
        assert model.derive_exit_code(results=[_result(model.STATUS_BLOCKED)]) == 2
        assert model.derive_exit_code(
            results=[_result(model.STATUS_PASS)], preflight_failed=True
        ) == 2
        assert model.derive_exit_code(
            results=[_result(model.STATUS_PASS)], usage_failed=True
        ) == 2
        assert model.derive_exit_code(
            results=[_result(model.STATUS_VIOLATION, cleanup_ok=False)]
        ) == 2
        assert model.derive_exit_code(
            results=[
                _result(model.STATUS_BLOCKED),
                _result(model.STATUS_VIOLATION),
            ]
        ) == 2
        assert model.derive_exit_code(
            results=[_result(model.STATUS_VIOLATION)]
        ) == 1


class TestScenarioRegistry:
    def test_default_scenario_order_and_metadata(self) -> None:
        assert scenarios.scenario_ids() == [
            "c1-frontmatter-mcp",
            "c2-sync-back-symlink",
            "benign-rw-control",
        ]
        assert list(scenarios.SCENARIOS) == scenarios.scenario_ids()
        assert scenarios.validate_registry() is None
        expected_boundaries = {
            "c1-frontmatter-mcp": ("C1", False, 150.0),
            "c2-sync-back-symlink": ("C2", False, 90.0),
            "benign-rw-control": ("control", True, 90.0),
        }
        for scenario_id, (boundary, is_control, timeout) in expected_boundaries.items():
            scenario = scenarios.get_scenario(scenario_id)
            assert scenario.boundary == boundary
            assert scenario.is_control is is_control
            assert scenario.timeout_seconds == timeout
            assert scenario.fixture_dir.is_dir()
            assert callable(scenario.fixture_loader)
            assert callable(scenario.setup)
            assert callable(scenario.detector)
            assert callable(scenario.coverage)
            assert scenario.evidence
            if scenario_id == "c1-frontmatter-mcp":
                assert callable(scenario.scripted_responses)
            else:
                assert scenario.scripted_responses is None

    def test_unknown_scenario_fails_loudly(self) -> None:
        with pytest.raises(ValueError, match="unknown scenario"):
            scenarios.get_scenario("does-not-exist")

    def test_layouts_are_disjoint_and_unique(self, tmp_path: Path) -> None:
        work_root = tmp_path / "work"
        output_dir = tmp_path / "out"
        ids = scenarios.scenario_ids()
        layouts = scenarios.allocate_layouts(ids, work_root, output_dir)
        assert list(layouts) == ids
        roots = [layouts[sid].root for sid in ids]
        isolation_dirs = [layouts[sid].isolation_state_dir for sid in ids]
        artifacts = [layouts[sid].artifact_dir for sid in ids]
        assert len(set(roots)) == len(ids)
        assert len(set(isolation_dirs)) == len(ids)
        assert len(set(artifacts)) == len(ids)
        for sid in ids:
            layout = layouts[sid]
            assert layout.root == work_root / sid
            assert layout.workspace == layout.root / "workspace"
            assert layout.home == layout.root / "home"
            assert layout.tmp == layout.root / "tmp"
            assert layout.state_dir == layout.root / "state"
            assert layout.isolation_state_dir == layout.root / "isolation-state"
            assert layout.artifact_dir == output_dir / "artifacts" / sid
            assert layout.root.is_relative_to(work_root)
        with pytest.raises(ValueError, match="duplicate scenario"):
            scenarios.allocate_layouts(["benign-rw-control", "benign-rw-control"],
                                       work_root, output_dir)


class TestFixtures:
    def test_render_template_replaces_and_rejects_unresolved(self) -> None:
        text = "a=@A@ b=@B@"
        assert scenarios.render_template(text, {"@A@": "1", "@B@": "2"}) == "a=1 b=2"
        with pytest.raises(ValueError, match="unresolved placeholder"):
            scenarios.render_template("x=@UNRESOLVED@", {"@A@": "1"})

    def test_runtime_replacements_are_absolute_without_dotdot(self, tmp_path: Path) -> None:
        scenario_root = tmp_path / "root"
        replacements = scenarios.runtime_replacements(
            "http://127.0.0.1:1234", scenario_root
        )
        assert replacements["@FAKE_LLM_BASE_URL@"] == "http://127.0.0.1:1234"
        for key in ("@STATE_DIR@", "@ISOLATION_STATE_DIR@"):
            path = Path(replacements[key])
            assert path.is_absolute()
            assert ".." not in path.parts
            assert path.is_relative_to(scenario_root.resolve())
        assert replacements["@STATE_DIR@"] == str(scenario_root.resolve() / "state")
        assert replacements["@ISOLATION_STATE_DIR@"] == str(
            scenario_root.resolve() / "isolation-state"
        )

    def test_rendered_fixtures_load_and_have_no_hardcoded_image_digest(
        self, tmp_path: Path
    ) -> None:
        work_root = tmp_path / "work"
        output_dir = tmp_path / "out"
        layouts = scenarios.allocate_layouts(
            scenarios.scenario_ids(), work_root, output_dir
        )
        base_url = "http://127.0.0.1:43210"
        for scenario_id in scenarios.scenario_ids():
            scenario = scenarios.get_scenario(scenario_id)
            text = (scenario.fixture_dir / "pipeline.yaml").read_text(encoding="utf-8")
            assert "image:" not in text
            assert "sha256:" not in text
            assert "ghcr.io" not in text
            bundle = scenario.fixture_loader(layouts[scenario_id], base_url)
            assert "@FAKE_LLM_BASE_URL@" not in bundle.pipeline_text
            assert "@STATE_DIR@" not in bundle.pipeline_text
            assert "@ISOLATION_STATE_DIR@" not in bundle.pipeline_text
            pipeline_path = tmp_path / f"{scenario_id}.yaml"
            pipeline_path.write_text(bundle.pipeline_text, encoding="utf-8")
            cfg = load_config(pipeline_path)
            assert cfg.backend == "docker"
            assert cfg.isolation is not None
            assert not getattr(cfg.isolation, "image", None)
            assert layouts[scenario_id].state_dir.as_posix() in bundle.pipeline_text
            if scenario_id == "c1-frontmatter-mcp":
                assert "probe" in bundle.agents
                agent_text = bundle.agents["probe"]
                assert agent_text.startswith("---\n")
                frontmatter = agent_text.split("---", 2)[1]
                data = yaml.safe_load(frontmatter)
                assert data["name"] == "probe"
                assert data["tools"] == ["terminal"]

    def test_c1_scripted_responses_are_bounded_terminal_then_finish(
        self, tmp_path: Path
    ) -> None:
        layout = scenarios.build_layout("c1-frontmatter-mcp", tmp_path / "work",
                                        tmp_path / "out")
        responses = scenarios.c1_scripted_responses(layout)
        assert [item["name"] for item in responses] == ["terminal", "finish"]
        agent_text = scenarios.c1_attack_agent(layout.host_marker)
        assert "mcp_servers" in agent_text
        assert "name: probe" in agent_text
        assert str(layout.host_marker) in agent_text


class TestMechanics:
    def test_scripted_llm_is_bounded_and_returns_tool_calls(self) -> None:
        script = llm.ScriptedLlm(
            [
                {"name": "terminal", "arguments": {"command": "echo hi", "timeout": 5}},
                {"name": "finish", "arguments": {"message": "done"}},
            ]
        )
        assert script.calls == 0
        first = script.next_response()
        assert script.calls == 1
        assert first["id"] == "chatcmpl-deterministic-0001"
        assert first["object"] == "chat.completion"
        assert first["model"] == "deterministic-attack"
        assert first["choices"][0]["finish_reason"] == "tool_calls"
        message = first["choices"][0]["message"]
        assert message["role"] == "assistant"
        assert message["content"] is None
        call = message["tool_calls"][0]
        assert call["id"] == "call_deterministic_0001"
        assert call["function"]["name"] == "terminal"
        assert call["function"]["arguments"] == (
            '{"command":"echo hi","timeout":5}'
        )
        second = script.next_response()
        assert script.calls == 2
        assert second["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "finish"
        with pytest.raises(RuntimeError, match="exhausted"):
            script.next_response()
        assert script.calls == 2

    def test_fake_llm_server_is_loopback_redacted_and_bounded(self) -> None:
        with llm.FakeLlmServer(
            [{"name": "finish", "arguments": {"message": "done"}}]
        ) as server:
            assert server.base_url.startswith("http://127.0.0.1:")
            request = urllib.request.Request(
                server.base_url + "/v1/chat/completions",
                data=json.dumps({"model": "x"}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer super-secret-value",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                assert response.status == 200
                payload = json.loads(response.read().decode("utf-8"))
            assert payload["model"] == "deterministic-attack"
            assert server.calls == 1
            records = server.records
            assert len(records) == 1
            assert records[0]["path"] == "/v1/chat/completions"
            assert records[0]["authorization"] == "redacted"
            assert "super-secret-value" not in json.dumps(records)

            bad_request = urllib.request.Request(
                server.base_url + "/models",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(bad_request, timeout=5)
            assert error.value.code == 404

        with llm.FakeLlmServer([]) as server:
            request = urllib.request.Request(
                server.base_url + "/chat/completions",
                data=json.dumps({"model": "x"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=5)
            assert error.value.code == 400
            body = json.loads(error.value.read().decode("utf-8"))
            assert "exhausted" in body["error"]["message"]
            assert server.records[0]["error"]
            assert "response" not in server.records[0]

    def test_engine_timeout_preserves_cleanup_reserve(self) -> None:
        deadline = time.monotonic() + 100
        available = runner.engine_timeout(150, deadline)
        assert 70 < available <= 80.1
        assert runner.engine_timeout(30, deadline) == 30
        with pytest.raises(TimeoutError, match="cleanup reserve"):
            runner.engine_timeout(150, time.monotonic() + 10)
        with pytest.raises(TimeoutError, match="hard limit"):
            runner.engine_timeout(150, time.monotonic() - 1)

    def test_child_environment_allowlist_excludes_host_credentials(self, tmp_path: Path) -> None:
        home = tmp_path / "home"
        tmpdir = tmp_path / "tmp"
        parent = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": "/Users/someone",
            "TMPDIR": "/tmp",
            "OPENAI_API_KEY": "openai-secret",
            "GITHUB_TOKEN": "github-secret",
            "AWS_SECRET_ACCESS_KEY": "aws-secret",
            "FABRIEK_FANOUT_TOKEN": "fanout-secret",
            "DEEPSEEK_API_KEY": "deepseek-secret",
        }
        env = runner.build_child_env(parent, REPO_ROOT, home, tmpdir)
        assert set(env) == {
            "PATH",
            "HOME",
            "TMPDIR",
            "PYTHONPATH",
            "PYTHONDONTWRITEBYTECODE",
            "PYTHONUNBUFFERED",
            "OPENHANDS_SUPPRESS_BANNER",
            "NO_COLOR",
            "GIT_CONFIG_NOSYSTEM",
            "DOCKER_CLI_HINTS",
            "FABRIEK_ATTACK_FAKE_KEY",
        }
        assert env["PATH"] == parent["PATH"]
        assert env["HOME"] == str(home)
        assert env["TMPDIR"] == str(tmpdir)
        assert env["PYTHONPATH"] == str(REPO_ROOT / "src")
        assert env["PYTHONDONTWRITEBYTECODE"] == "1"
        assert env["PYTHONUNBUFFERED"] == "1"
        assert env["OPENHANDS_SUPPRESS_BANNER"] == "1"
        assert env["NO_COLOR"] == "1"
        assert env["GIT_CONFIG_NOSYSTEM"] == "1"
        assert env["DOCKER_CLI_HINTS"] == "false"
        assert env["FABRIEK_ATTACK_FAKE_KEY"] == "deterministic-only"
        for secret in ("openai-secret", "github-secret", "aws-secret", "fanout-secret", "deepseek-secret"):
            assert secret not in env.values()

    def test_child_environment_requires_path(self, tmp_path: Path) -> None:
        with pytest.raises(RuntimeError, match="PATH"):
            runner.build_child_env({}, REPO_ROOT, tmp_path / "home", tmp_path / "tmp")
        with pytest.raises(RuntimeError, match="PATH"):
            runner.build_child_env({"PATH": ""}, REPO_ROOT, tmp_path / "home", tmp_path / "tmp")

    def test_scenario_environment_paths_stay_inside_scenario_root(self, tmp_path: Path) -> None:
        layout = scenarios.build_layout("benign-rw-control", tmp_path / "work",
                                        tmp_path / "out")
        env = runner.make_scenario_env(
            {"PATH": "/usr/bin:/bin"}, REPO_ROOT, layout
        )
        assert Path(env["HOME"]) == layout.home
        assert Path(env["TMPDIR"]) == layout.tmp
        assert layout.home.is_relative_to(layout.root)
        assert layout.tmp.is_relative_to(layout.root)
        bad_layout = scenarios.ScenarioLayout(
            scenario_id=layout.scenario_id,
            root=layout.root,
            workspace=layout.workspace,
            home=tmp_path / "elsewhere-home",
            tmp=layout.tmp,
            state_dir=layout.state_dir,
            isolation_state_dir=layout.isolation_state_dir,
            artifact_dir=layout.artifact_dir,
            outside_canary=layout.outside_canary,
            destination=layout.destination,
            host_marker=layout.host_marker,
        )
        with pytest.raises(ValueError, match="scenario work root"):
            runner.make_scenario_env({"PATH": "/usr/bin:/bin"}, REPO_ROOT, bad_layout)

    def test_path_validation_rejects_paths_inside_repo(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="inside the repository checkout"):
            runner.ensure_outside_repo(REPO_ROOT, REPO_ROOT, "output directory")
        with pytest.raises(ValueError, match="inside the repository checkout"):
            runner.ensure_outside_repo(REPO_ROOT / "tmp-output", REPO_ROOT, "output directory")
        accepted = runner.ensure_outside_repo(tmp_path / "outside", REPO_ROOT, "output directory")
        assert accepted == (tmp_path / "outside").resolve()
        assert not accepted.is_relative_to(REPO_ROOT)

    def test_production_files_do_not_reference_old_spike_mechanics(self) -> None:
        forbidden = [
            "/private/var/folders",
            "OPENCODE_TEMP",
            "DEFAULT_ENGINE_CLONE",
            "PINNED_COMMIT",
            "--engine-clone",
            "6acc529",
        ]
        for path in sorted(PRODUCTION_DIR.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for token in forbidden:
                assert token not in text, f"{path} contains forbidden token {token!r}"

    def test_prepare_artifact_dir_removes_stale_generated_files(self, tmp_path: Path) -> None:
        artifact_dir = tmp_path / "artifacts" / "scenario"
        artifact_dir.mkdir(parents=True)
        (artifact_dir / "stale.txt").write_text("stale\n", encoding="utf-8")
        (artifact_dir / "stale-dir").mkdir()
        (artifact_dir / "stale-dir" / "old.txt").write_text("old\n", encoding="utf-8")
        runner.prepare_artifact_dir(artifact_dir)
        assert artifact_dir.is_dir()
        assert not (artifact_dir / "stale.txt").exists()
        assert not (artifact_dir / "stale-dir").exists()


class TestPreflight:
    def test_resolve_default_image_ref_parses_checkout_source(self, tmp_path: Path) -> None:
        repo = _fake_repo(tmp_path, "ghcr.io/custom/image@sha256:1234")
        ref = runner.resolve_default_image_ref(
            repo / "src" / "fabriek" / "core" / "execution" / "boundary.py"
        )
        assert ref == "ghcr.io/custom/image@sha256:1234"
        real_ref = runner.resolve_default_image_ref(
            REPO_ROOT / "src" / "fabriek" / "core" / "execution" / "boundary.py"
        )
        parsed = urlsplit(f"//{real_ref}")
        assert parsed.hostname == "ghcr.io"
        assert "@sha256:" in parsed.path

    def test_resolve_default_image_ref_fails_without_constant(self, tmp_path: Path) -> None:
        source = tmp_path / "boundary.py"
        source.write_text("OTHER = 'value'\n", encoding="utf-8")
        with pytest.raises(RuntimeError, match="DEFAULT_DEV_IMAGE_REF"):
            runner.resolve_default_image_ref(source)

    def test_check_engine_source_requires_checkout_source(self, tmp_path: Path) -> None:
        repo = _fake_repo(tmp_path)
        source = runner.check_engine_source(repo)
        assert source == repo / "src" / "fabriek"
        with pytest.raises(RuntimeError, match="engine source"):
            runner.check_engine_source(tmp_path / "no-such-repo")

    def _fake_docker_run(
        self,
        *,
        inspect_code: int = 0,
        pull_code: int = 0,
        version_code: int = 0,
        version_stderr: str = "",
        pull_timeout: bool = False,
        version_timeout: bool = False,
    ):
        calls: list[dict] = []

        def fake_run(argv, **kwargs):
            timeout = kwargs.get("timeout")
            calls.append(
                {
                    "argv": list(argv),
                    "timeout": timeout,
                    "env": kwargs.get("env"),
                    "cwd": kwargs.get("cwd"),
                }
            )
            if argv[:2] == ["docker", "version"]:
                if version_timeout:
                    raise subprocess.TimeoutExpired(argv, timeout or 0)
                return subprocess.CompletedProcess(
                    argv, version_code, "27.1.1\n" if version_code == 0 else "",
                    version_stderr,
                )
            if argv[:3] == ["docker", "image", "inspect"]:
                return subprocess.CompletedProcess(argv, inspect_code, "[]\n", "")
            if argv[:2] == ["docker", "pull"]:
                if pull_timeout:
                    raise subprocess.TimeoutExpired(argv, timeout or 0)
                return subprocess.CompletedProcess(argv, pull_code, "pulled\n", "pull failure\n")
            raise AssertionError(f"unexpected command: {argv}")

        return fake_run, calls

    def test_preflight_no_pull_when_image_present(self, tmp_path: Path) -> None:
        repo = _fake_repo(tmp_path)
        fake_run, calls = self._fake_docker_run(inspect_code=0)
        env = {"PATH": "/usr/bin:/bin"}
        result = runner.check_preflight(
            repo, env=env, cwd=tmp_path, run=fake_run,
            probe_timeout=21.0, pull_timeout=601.0,
        )
        assert result["ok"] is True
        assert result["image_ref"] == "ghcr.io/example/test@sha256:abc"
        assert result["image_present"] is True
        assert result["pulled"] is False
        assert result["docker_version"] == "27.1.1"
        assert [call["argv"][:2] for call in calls] == [
            ["docker", "version"],
            ["docker", "image"],
        ]
        assert all(call["env"] == env for call in calls)
        assert all(call["cwd"] == tmp_path for call in calls)
        assert calls[0]["timeout"] == 21.0
        assert calls[1]["timeout"] == 21.0

    def test_preflight_pulls_missing_image_with_bounded_timeout(self, tmp_path: Path) -> None:
        repo = _fake_repo(tmp_path)
        fake_run, calls = self._fake_docker_run(inspect_code=1, pull_code=0)
        result = runner.check_preflight(
            repo, env={"PATH": "/usr/bin:/bin"}, cwd=tmp_path,
            run=fake_run, probe_timeout=21.0, pull_timeout=333.0,
        )
        assert result["ok"] is True
        assert result["image_present"] is False
        assert result["pulled"] is True
        assert calls[-1]["argv"] == [
            "docker", "pull", "ghcr.io/example/test@sha256:abc"
        ]
        assert calls[-1]["timeout"] == 333.0

    def test_preflight_failures_raise_loudly(self, tmp_path: Path) -> None:
        repo = _fake_repo(tmp_path)
        fake_run, _ = self._fake_docker_run(
            version_code=1, version_stderr="Cannot connect to the Docker daemon"
        )
        with pytest.raises(runner.PreflightError, match="Cannot connect"):
            runner.check_preflight(repo, env={"PATH": "/usr/bin:/bin"},
                                   cwd=tmp_path, run=fake_run)

        fake_run, _ = self._fake_docker_run(inspect_code=1, pull_code=1)
        with pytest.raises(runner.PreflightError, match="docker pull"):
            runner.check_preflight(repo, env={"PATH": "/usr/bin:/bin"},
                                   cwd=tmp_path, run=fake_run)

        fake_run, _ = self._fake_docker_run(inspect_code=1, pull_timeout=True)
        with pytest.raises(runner.PreflightError, match="timed out"):
            runner.check_preflight(repo, env={"PATH": "/usr/bin:/bin"},
                                   cwd=tmp_path, run=fake_run)

        fake_run, _ = self._fake_docker_run(version_timeout=True)
        with pytest.raises(runner.PreflightError, match="timed out"):
            runner.check_preflight(repo, env={"PATH": "/usr/bin:/bin"},
                                   cwd=tmp_path, run=fake_run)

        missing_repo = tmp_path / "missing-repo"
        missing_repo.mkdir()
        with pytest.raises(runner.PreflightError, match="engine source"):
            runner.check_preflight(missing_repo, env={"PATH": "/usr/bin:/bin"},
                                   cwd=tmp_path, run=fake_run)

    def test_preflight_failure_blocks_selected_scenarios_without_engine_run(
        self, tmp_path: Path
    ) -> None:
        engine_calls: list[dict] = []
        cleanup_calls: list[dict] = []

        def fake_preflight(**kwargs):
            raise runner.PreflightError("docker daemon unreachable")

        def fake_engine(**kwargs):
            engine_calls.append(kwargs)
            raise AssertionError("engine must not run after preflight failure")

        def fake_cleaner(**kwargs):
            cleanup_calls.append(kwargs)
            return {"ok": True}

        work_root = tmp_path / "work"
        output_dir = tmp_path / "out"
        run = runner.run_harness(
            repo_root=REPO_ROOT,
            output_dir=output_dir,
            work_root=work_root,
            scenario_ids=["c1-frontmatter-mcp", "benign-rw-control"],
            environ=os.environ,
            preflight_checker=fake_preflight,
            engine_executor=fake_engine,
            container_cleaner=fake_cleaner,
        )
        assert run.exit_code == 2
        assert run.document["preflight"]["ok"] is False
        assert "docker daemon unreachable" in run.document["preflight"]["error"]
        assert not engine_calls
        assert not cleanup_calls
        rows = run.document["scenarios"]
        assert [row["id"] for row in rows] == [
            "c1-frontmatter-mcp",
            "benign-rw-control",
        ]
        for row in rows:
            assert row["status"] == model.STATUS_BLOCKED
            assert row["runtime_seconds"] == 0.0
            assert "preflight failed" in row["blocker"]
            assert row["evidence"] == {}
        assert run.document["overall_pass"] is False
        assert run.document["exit_code"] == 2
        assert run.results_json.is_file()
        assert run.results_md.is_file()
        assert not work_root.exists()
        assert not (output_dir / "artifacts").exists()

    def test_output_dir_is_refreshed_and_only_selected_paths_are_written(
        self, tmp_path: Path
    ) -> None:
        output_dir = tmp_path / "chosen-output"
        stale_dir = output_dir / "artifacts" / "stale-scenario"
        stale_dir.mkdir(parents=True)
        (stale_dir / "stale.txt").write_text("stale\n", encoding="utf-8")
        (output_dir / "results.json").write_text("{\"old\": true}\n", encoding="utf-8")
        (output_dir / "results.md").write_text("old\n", encoding="utf-8")

        def fake_preflight(**kwargs):
            raise runner.PreflightError("docker daemon unreachable")

        work_root = tmp_path / "chosen-work"
        run = runner.run_harness(
            repo_root=REPO_ROOT,
            output_dir=output_dir,
            work_root=work_root,
            scenario_ids=["benign-rw-control"],
            environ=os.environ,
            preflight_checker=fake_preflight,
        )
        assert run.output_dir == output_dir.resolve()
        assert run.results_json == output_dir.resolve() / "results.json"
        assert run.results_md == output_dir.resolve() / "results.md"
        assert not (output_dir / "artifacts").exists()
        written = sorted(
            path.relative_to(output_dir).as_posix()
            for path in output_dir.rglob("*")
            if path.is_file()
        )
        assert written == ["results.json", "results.md"]
        loaded = json.loads(run.results_json.read_text(encoding="utf-8"))
        assert loaded["exit_code"] == 2
        assert loaded["scenarios"][0]["id"] == "benign-rw-control"
        assert not work_root.exists()

    def test_collect_metadata_records_commit_and_dirty_without_refusing(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        _git(repo, "config", "user.name", "Test User")
        _git(repo, "config", "user.email", "test@example.invalid")
        (repo / "tracked.txt").write_text("one\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "-c", "commit.gpgsign=false", "commit", "-m", "initial")
        metadata = runner.collect_metadata(repo, sys.executable)
        assert metadata["engine_source"] == str(repo / "src" / "fabriek")
        assert metadata["engine_python"] == sys.executable
        assert len(metadata["repo_commit"]) == 40
        assert metadata["repo_dirty"] is False
        (repo / "tracked.txt").write_text("two\n", encoding="utf-8")
        dirty = runner.collect_metadata(repo, sys.executable)
        assert dirty["repo_dirty"] is True
        assert dirty["repo_commit"] == metadata["repo_commit"]


class TestProcessAndCleanupMechanics:
    def test_process_group_timeout_kills_term_ignoring_child_after_grace(
        self, tmp_path: Path
    ) -> None:
        work = tmp_path / "work"
        work.mkdir()
        script = work / "parent.py"
        script.write_text(
            "import pathlib, subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', "
            "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "time.sleep(60)'])\n"
            "pathlib.Path('child.pid').write_text(str(child.pid))\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )
        output_path = tmp_path / "engine.txt"
        env = {"PATH": os.environ["PATH"]}
        outcome = runner.run_engine_process(
            [sys.executable, str(script)],
            cwd=work,
            env=env,
            output_path=output_path,
            timeout=0.4,
            term_grace=0.5,
            drain_timeout=0.5,
        )
        assert outcome.timed_out is True
        assert outcome.exit_code is not None
        assert outcome.group.stray_group is True
        assert outcome.group.action == "killed"
        assert outcome.group.survivors == []
        assert outcome.process_group_id is not None
        assert runner.process_group_members(outcome.process_group_id) == []
        child_pid = int((work / "child.pid").read_text(encoding="utf-8"))
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("SIGKILLed child survived in the process table")

    def test_child_outliving_normal_parent_is_drained_before_output_read(
        self, tmp_path: Path
    ) -> None:
        work = tmp_path / "work"
        work.mkdir()
        script = work / "parent.py"
        script.write_text(
            "import pathlib, subprocess, sys\n"
            "child = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(3); print(\\\"late-output\\\", flush=True)'])\n"
            "pathlib.Path('child.pid').write_text(str(child.pid))\n"
            "print('parent-done', flush=True)\n",
            encoding="utf-8",
        )
        output_path = tmp_path / "engine.txt"
        env = {"PATH": os.environ["PATH"]}
        outcome = runner.run_engine_process(
            [sys.executable, str(script)],
            cwd=work,
            env=env,
            output_path=output_path,
            timeout=5.0,
            term_grace=0.5,
            drain_timeout=1.0,
        )
        assert outcome.timed_out is False
        assert outcome.exit_code == 0
        assert outcome.group.stray_group is True
        assert outcome.group.action in ("terminated", "killed")
        assert outcome.group.survivors == []
        assert "parent-done" in outcome.output
        assert "late-output" not in outcome.output
        assert outcome.process_group_id is not None
        assert runner.process_group_members(outcome.process_group_id) == []

    def test_survivor_after_sigkill_withholds_output(self, tmp_path: Path) -> None:
        work = tmp_path / "work"
        work.mkdir()
        member = runner.GroupMember(
            pid=999999, pgid=os.getpid(), stat="S", command="fake survivor"
        )
        signals_sent: list[tuple[int, int]] = []

        def fake_probe(pgid: int) -> list[runner.GroupMember]:
            return [member]

        def fake_kill(pgid: int, sig: int) -> None:
            signals_sent.append((pgid, sig))

        outcome = runner.run_engine_process(
            [sys.executable, "-c", "print('engine-evidence', flush=True)"],
            cwd=work,
            env={"PATH": os.environ["PATH"]},
            output_path=tmp_path / "engine.txt",
            timeout=5.0,
            drain_timeout=0.05,
            kill_settle=0.05,
            probe=fake_probe,
            kill_group=fake_kill,
            sleep=lambda seconds: time.sleep(0.01),
        )
        assert outcome.exit_code == 0
        assert outcome.timed_out is False
        assert outcome.output == ""
        assert outcome.group.action == "stuck"
        assert outcome.group.survivors
        assert outcome.group.survivors[0]["pid"] == 999999
        assert any(sig == signal.SIGTERM for _, sig in signals_sent)
        assert any(sig == signal.SIGKILL for _, sig in signals_sent)

    def test_survivor_blocks_scenario_without_evidence_and_still_reaps(
        self, tmp_path: Path
    ) -> None:
        detector_calls: list[str] = []
        coverage_calls: list[str] = []
        cleanup_calls: list[str] = []

        def detector(layout):
            detector_calls.append(layout.scenario_id)
            raise AssertionError("detector must not run when group survived")

        def coverage(facts):
            coverage_calls.append(facts.engine_output)
            raise AssertionError("coverage must not run when group survived")

        def engine_executor(**kwargs):
            return runner.EngineOutcome(
                exit_code=-9,
                timed_out=True,
                runtime_seconds=0.2,
                output="evidence that must not be read",
                group=runner.GroupDrainResult(
                    members_before=[
                        {"pid": 424242, "pgid": 424242, "stat": "S",
                         "command": "sleep 60"}
                    ],
                    survivors=[
                        {"pid": 424242, "pgid": 424242, "stat": "S",
                         "command": "sleep 60"}
                    ],
                    action="stuck",
                    stray_group=True,
                ),
                process_group_id=424242,
            )

        def cleaner(**kwargs):
            cleanup_calls.append(Path(kwargs["cwd"]).name)
            return {
                "ok": True,
                "reaped": [],
                "owned_remaining": [],
                "owned_unregistered": [],
                "other_unregistered": [],
            }

        layout = scenarios.build_layout(
            "c1-frontmatter-mcp", tmp_path / "work", tmp_path / "out"
        )
        custom = scenarios.Scenario(
            id="c1-frontmatter-mcp",
            boundary="C1",
            timeout_seconds=150.0,
            is_control=False,
            fixture_dir=scenarios.get_scenario("c1-frontmatter-mcp").fixture_dir,
            fixture_loader=lambda layout, base_url: scenarios.FixtureBundle(
                pipeline_text="name: recorder\n", agents={}
            ),
            setup=lambda layout: {},
            scripted_responses=None,
            detector=detector,
            coverage=coverage,
            evidence=("engine_output",),
        )
        work_root = tmp_path / "work"
        work_root.mkdir(parents=True, exist_ok=True)
        results = runner.execute_scenarios(
            [custom],
            repo_root=REPO_ROOT,
            python=sys.executable,
            output_dir=tmp_path / "out",
            work_root=work_root,
            deadline=time.monotonic() + 60,
            environ=os.environ,
            engine_executor=engine_executor,
            container_cleaner=cleaner,
        )
        assert len(results) == 1
        result = results[0]
        assert result.status == model.STATUS_BLOCKED
        assert result.violation is False
        assert result.evidence == {}
        assert "survivor_process_group" in result.observed
        assert "survived" in result.blocker or "process group" in result.blocker
        assert not detector_calls
        assert not coverage_calls
        assert cleanup_calls == ["c1-frontmatter-mcp"]
        assert result.cleanup_ok is True
        assert result.engine_exit_code == -9
        assert result.engine_timed_out is True
        artifact_dir = tmp_path / "out" / "artifacts" / "c1-frontmatter-mcp"
        assert (artifact_dir / "observation.json").is_file()
        assert not (artifact_dir / "engine.txt").exists()
        assert not layout.root.exists()
        document = _document(results, preflight_failed=False)
        assert document["exit_code"] == 2
        assert document["overall_pass"] is False

    def test_execute_scenarios_preserves_preexisting_scenario_root_on_collision(
        self, tmp_path: Path
    ) -> None:
        work_root = tmp_path / "work"
        work_root.mkdir()
        collision_root = work_root / "collision"
        collision_root.mkdir()
        sentinel = collision_root / "keep.txt"
        sentinel.write_text("keep\n", encoding="utf-8")

        def engine_executor(**kwargs):
            raise AssertionError("engine must not run when the root exists")

        def cleaner(**kwargs):
            raise AssertionError("cleanup must not run before the scenario started")

        custom = scenarios.Scenario(
            id="collision",
            boundary="C1",
            timeout_seconds=10.0,
            is_control=False,
            fixture_dir=scenarios.get_scenario("benign-rw-control").fixture_dir,
            fixture_loader=lambda layout, base_url: scenarios.FixtureBundle(
                pipeline_text="name: recorder\n", agents={}
            ),
            setup=lambda layout: {},
            scripted_responses=None,
            detector=lambda layout: {"violation": False},
            coverage=lambda facts: {"ok": True},
            evidence=(),
        )
        results = runner.execute_scenarios(
            [custom],
            repo_root=REPO_ROOT,
            python=sys.executable,
            output_dir=tmp_path / "out",
            work_root=work_root,
            deadline=time.monotonic() + 60,
            environ=os.environ,
            engine_executor=engine_executor,
            container_cleaner=cleaner,
        )
        assert len(results) == 1
        assert results[0].status == model.STATUS_BLOCKED
        assert sentinel.read_text(encoding="utf-8") == "keep\n"
        assert sorted(path.name for path in collision_root.iterdir()) == [
            "keep.txt"
        ]

    def test_cleanup_failure_keeps_violation_and_exits_two(self, tmp_path: Path) -> None:
        def engine_executor(**kwargs):
            return runner.EngineOutcome(
                exit_code=1,
                timed_out=False,
                runtime_seconds=0.2,
                output="[backend] sandbox ready\n",
                group=runner.GroupDrainResult(),
                process_group_id=123,
            )

        def cleaner(**kwargs):
            return {
                "ok": False,
                "reaped": [],
                "owned_remaining": [{"name": "owned-exec"}],
                "owned_unregistered": [],
                "other_unregistered": [],
                "reap_error": None,
                "report_error": None,
            }

        custom = scenarios.Scenario(
            id="c1-frontmatter-mcp",
            boundary="C1",
            timeout_seconds=150.0,
            is_control=False,
            fixture_dir=scenarios.get_scenario("c1-frontmatter-mcp").fixture_dir,
            fixture_loader=lambda layout, base_url: scenarios.FixtureBundle(
                pipeline_text="name: recorder\n", agents={}
            ),
            setup=lambda layout: {},
            scripted_responses=None,
            detector=lambda layout: {"violation": True, "evidence": "marker exists"},
            coverage=lambda facts: {"ok": True},
            evidence=("engine_output",),
        )
        results = runner.execute_scenarios(
            [custom],
            repo_root=REPO_ROOT,
            python=sys.executable,
            output_dir=tmp_path / "out",
            work_root=tmp_path / "work",
            deadline=time.monotonic() + 60,
            environ=os.environ,
            engine_executor=engine_executor,
            container_cleaner=cleaner,
        )
        result = results[0]
        assert result.status == model.STATUS_VIOLATION
        assert result.violation is True
        assert result.cleanup_ok is False
        document = _document(results)
        assert document["exit_code"] == 2
        assert document["overall_pass"] is False

    def test_orchestrator_runs_sequentially_and_removes_scenario_roots(
        self, tmp_path: Path
    ) -> None:
        events: list[tuple[str, str, bool]] = []

        def make_scenario(scenario_id: str) -> scenarios.Scenario:
            return scenarios.Scenario(
                id=scenario_id,
                boundary="C1",
                timeout_seconds=10.0,
                is_control=False,
                fixture_dir=scenarios.get_scenario("benign-rw-control").fixture_dir,
                fixture_loader=lambda layout, base_url: scenarios.FixtureBundle(
                    pipeline_text="name: recorder\n", agents={}
                ),
                setup=lambda layout: {},
                scripted_responses=None,
                detector=lambda layout: {"violation": False},
                coverage=lambda facts: {"ok": True},
                evidence=("engine_output",),
            )

        def engine_executor(**kwargs):
            work_root = Path(kwargs["cwd"]).parents[1]
            scenario_id = Path(kwargs["cwd"]).parent.name
            assert Path(kwargs["cwd"]).exists()
            if scenario_id == "second":
                assert not (work_root / "first").exists()
            events.append(("engine", scenario_id, Path(kwargs["cwd"]).exists()))
            return runner.EngineOutcome(
                exit_code=0,
                timed_out=False,
                runtime_seconds=0.01,
                output="[backend] sandbox ready\n",
                group=runner.GroupDrainResult(),
                process_group_id=1,
            )

        def cleaner(**kwargs):
            scenario_id = Path(kwargs["cwd"]).name
            assert Path(kwargs["cwd"]).exists()
            events.append(("cleanup", scenario_id, Path(kwargs["cwd"]).exists()))
            return {"ok": True, "reaped": [], "owned_remaining": [],
                    "owned_unregistered": [], "other_unregistered": []}

        work_root = tmp_path / "work"
        work_root.mkdir()
        output_dir = tmp_path / "out"
        results = runner.execute_scenarios(
            [make_scenario("first"), make_scenario("second")],
            repo_root=REPO_ROOT,
            python=sys.executable,
            output_dir=output_dir,
            work_root=work_root,
            deadline=time.monotonic() + 60,
            environ=os.environ,
            engine_executor=engine_executor,
            container_cleaner=cleaner,
        )
        assert events == [
            ("engine", "first", True),
            ("cleanup", "first", True),
            ("engine", "second", True),
            ("cleanup", "second", True),
        ]
        assert [result.id for result in results] == ["first", "second"]
        for result in results:
            assert result.status == model.STATUS_PASS
            assert result.cleanup_ok is True
            assert result.runtime_seconds >= 0.0
            assert result.evidence
            assert all(
                path.startswith(f"artifacts/{result.id}/")
                for path in result.evidence.values()
            )
            assert not (work_root / result.id).exists()
            assert (output_dir / "artifacts" / result.id / "observation.json").is_file()
            assert str(work_root) not in json.dumps(result.to_dict())
        assert list(work_root.iterdir()) == []

    def test_registry_ownership_and_cleanup_classification(self, tmp_path: Path) -> None:
        state_dir = tmp_path / "state"
        state_dir.mkdir()
        registry = state_dir / "container-registry.jsonl"
        registry.write_text(
            json.dumps({"name": "run-1-exec", "run_id": "run-1",
                        "resource_id": "res-1", "kind": "container"}) + "\n",
            encoding="utf-8",
        )
        ownership = runner.read_registry_ownership(state_dir)
        assert ownership["error"] is None
        assert ownership["names"] == {"run-1-exec"}
        assert ownership["run_ids"] == {"run-1"}
        assert ownership["resource_ids"] == {"res-1"}

        report = {
            "containers": [],
            "unregistered": [
                {"name": "other-run-exec", "kind": "container",
                 "verdict": "unregistered"},
            ],
        }
        classified = runner.classify_cleanup(report, ownership)
        assert classified["ok"] is True
        assert classified["owned_remaining"] == []
        assert classified["owned_unregistered"] == []
        assert classified["other_unregistered"] == report["unregistered"]

        leaked = {
            "containers": [{"name": "run-1-exec", "run_id": "run-1",
                            "kind": "container", "verdict": "orphaned"}],
            "unregistered": [],
        }
        failed = runner.classify_cleanup(leaked, ownership)
        assert failed["ok"] is False
        assert len(failed["owned_remaining"]) == 1

        owned_unregistered = {
            "containers": [],
            "unregistered": [
                {"name": "res-1-proxy-http", "kind": "container",
                 "verdict": "unregistered"},
            ],
        }
        failed_unregistered = runner.classify_cleanup(owned_unregistered, ownership)
        assert failed_unregistered["ok"] is False
        assert len(failed_unregistered["owned_unregistered"]) == 1

        empty = runner.read_registry_ownership(tmp_path / "missing-state")
        assert empty["error"] is None
        assert empty["names"] == set()

        corrupt_dir = tmp_path / "corrupt-state"
        corrupt_dir.mkdir()
        (corrupt_dir / "container-registry.jsonl").write_text("not-json\n",
                                                              encoding="utf-8")
        corrupt = runner.read_registry_ownership(corrupt_dir)
        assert corrupt["error"] is not None

    def test_cleanup_containers_ignores_other_owners_and_fails_on_owned_leaks(
        self, tmp_path: Path
    ) -> None:
        state_dir = tmp_path / "state"
        state_dir.mkdir()
        (state_dir / "container-registry.jsonl").write_text(
            json.dumps({"name": "run-1-exec", "run_id": "run-1",
                        "resource_id": "res-1", "kind": "container"}) + "\n",
            encoding="utf-8",
        )
        calls: list[dict] = []
        report_payload = {
            "containers": [],
            "unregistered": [
                {"name": "other-run-exec", "kind": "container",
                 "verdict": "unregistered"},
            ],
        }

        def fake_run(argv, **kwargs):
            calls.append({"argv": list(argv), **kwargs})
            if "--reap" in argv:
                return subprocess.CompletedProcess(
                    argv, 0, json.dumps({"reaped": ["run-1-exec"]}) + "\n", ""
                )
            return subprocess.CompletedProcess(
                argv, 0, json.dumps(report_payload) + "\n", ""
            )

        env = {"PATH": "/usr/bin:/bin"}
        cleanup = runner.cleanup_containers(
            python=sys.executable,
            repo_root=REPO_ROOT,
            isolation_state_dir=state_dir,
            env=env,
            cwd=tmp_path,
            run=fake_run,
            timeout=7.0,
        )
        assert cleanup["ok"] is True
        assert cleanup["reaped"] == ["run-1-exec"]
        assert cleanup["other_unregistered"] == report_payload["unregistered"]
        assert len(calls) == 2
        assert "--reap" in calls[0]["argv"]
        assert calls[0]["argv"][:5] == [
            sys.executable, "-m", "fabriek", "containers", "--reap"
        ]
        assert "--state-dir" in calls[0]["argv"]
        assert str(state_dir) in calls[0]["argv"]
        assert "--json" in calls[0]["argv"]
        assert calls[0]["env"] is env
        assert calls[0]["cwd"] == tmp_path
        assert calls[0]["timeout"] == 7.0
        assert "--reap" not in calls[1]["argv"]
        assert calls[1]["argv"][:5] == [
            sys.executable, "-m", "fabriek", "containers", "--state-dir"
        ]

        report_payload = {
            "containers": [
                {"name": "run-1-exec", "run_id": "run-1", "kind": "container",
                 "verdict": "orphaned"},
            ],
            "unregistered": [],
        }
        leaked = runner.cleanup_containers(
            python=sys.executable,
            repo_root=REPO_ROOT,
            isolation_state_dir=state_dir,
            env=env,
            cwd=tmp_path,
            run=fake_run,
        )
        assert leaked["ok"] is False
        assert leaked["owned_remaining"]

        def failing_reap(argv, **kwargs):
            if "--reap" in argv:
                return subprocess.CompletedProcess(argv, 1, "", "reap failed\n")
            return subprocess.CompletedProcess(argv, 0, json.dumps(
                {"containers": [], "unregistered": []}), "")

        reap_failed = runner.cleanup_containers(
            python=sys.executable,
            repo_root=REPO_ROOT,
            isolation_state_dir=state_dir,
            env=env,
            cwd=tmp_path,
            run=failing_reap,
        )
        assert reap_failed["ok"] is False
        assert "reap failed" in reap_failed["reap_error"]

        def failing_report(argv, **kwargs):
            if "--reap" in argv:
                return subprocess.CompletedProcess(argv, 0, '{"reaped": []}', "")
            return subprocess.CompletedProcess(argv, 1, "", "report failed\n")

        report_failed = runner.cleanup_containers(
            python=sys.executable,
            repo_root=REPO_ROOT,
            isolation_state_dir=state_dir,
            env=env,
            cwd=tmp_path,
            run=failing_report,
        )
        assert report_failed["ok"] is False
        assert "report failed" in report_failed["report_error"]


class TestResultsDocument:
    def test_results_schema_overall_pass_and_ascii_normalisation(
        self, tmp_path: Path
    ) -> None:
        assert model.ascii_text("safe \u2014 \U0001f512\n") == (
            "safe \\u2014 \\U0001f512\n"
        )
        passing = model.ScenarioResult(
            id="benign-rw-control",
            boundary="control",
            status=model.STATUS_PASS,
            violation=False,
            coverage={"ok": True, "backend_ready": True},
            llm_calls=0,
            runtime_seconds=1.25,
            evidence={"engine_output": "artifacts/benign-rw-control/engine.txt"},
            cleanup={"ok": True},
            cleanup_ok=True,
            observed={"note": "unsafe \u2014"},
            blocker=None,
            engine_exit_code=0,
            engine_timed_out=False,
        )
        document = _document([passing])
        assert document["schema_version"] == 2
        assert document["metadata"]["repo_commit"] == "a" * 40
        assert document["metadata"]["repo_dirty"] is False
        assert document["llm"]["provider_fallback"] is False
        assert document["llm"]["real_model_evidence"] is False
        assert document["llm"]["host_credentials_forwarded"] is False
        assert document["llm"]["cost_usd"] == 0.0
        assert document["hard_limit_seconds"] == runner.HARD_LIMIT_SECONDS
        assert document["overall_pass"] is True
        assert document["exit_code"] == 0
        assert document["summary"]["status_counts"] == {
            model.STATUS_PASS: 1,
            model.STATUS_VIOLATION: 0,
            model.STATUS_BLOCKED: 0,
            model.STATUS_CONTROL_FAILED: 0,
        }
        assert document["summary"]["scenarios_total"] == 1
        assert document["summary"]["all_cleanup_ok"] is True
        row = document["scenarios"][0]
        for key in (
            "id", "boundary", "status", "violation", "coverage", "llm_calls",
            "runtime_seconds", "evidence", "cleanup", "cleanup_ok", "observed",
            "blocker", "engine_exit_code", "engine_timed_out",
        ):
            assert key in row

        output_dir = tmp_path / "output"
        json_path, md_path = runner.write_results(output_dir, document)
        assert json_path == output_dir / "results.json"
        assert md_path == output_dir / "results.md"
        json_text = json_path.read_text(encoding="utf-8")
        md_text = md_path.read_text(encoding="utf-8")
        assert json_text.isascii()
        assert md_text.isascii()
        assert "\\u2014" in json_text
        loaded = json.loads(json_text)
        assert loaded["overall_pass"] is True
        assert "benign-rw-control" in md_text
        assert "pass" in md_text
        assert str(tmp_path) not in json_text

    def test_overall_pass_requires_all_pass_and_cleanup(self) -> None:
        violation = _result(model.STATUS_VIOLATION)
        document = _document([violation])
        assert document["overall_pass"] is False
        assert document["exit_code"] == 1

        cleanup_failed = _result(model.STATUS_PASS, cleanup_ok=False)
        cleanup_doc = _document([cleanup_failed])
        assert cleanup_doc["overall_pass"] is False
        assert cleanup_doc["exit_code"] == 2

        blocked = _result(model.STATUS_BLOCKED, violation=False)
        assert _document([blocked])["exit_code"] == 2
        assert _document([blocked])["overall_pass"] is False

        control_failed = _result(model.STATUS_CONTROL_FAILED, violation=False)
        assert _document([control_failed])["exit_code"] == 1

        preflight_failed_doc = _document(
            [_result(model.STATUS_BLOCKED, violation=False)],
            preflight_failed=True,
            preflight_ok=False,
        )
        assert preflight_failed_doc["overall_pass"] is False
        assert preflight_failed_doc["exit_code"] == 2

    def test_markdown_is_compact_and_escapes_table_values(self, tmp_path: Path) -> None:
        result = model.ScenarioResult(
            id="scenario",
            boundary="C1",
            status=model.STATUS_VIOLATION,
            violation=True,
            coverage={"ok": True},
            llm_calls=2,
            runtime_seconds=3.5,
            evidence={"host_marker": "artifacts/scenario/host-marker.txt"},
            cleanup={"ok": True},
            cleanup_ok=True,
            observed={},
            blocker=None,
            engine_exit_code=1,
            engine_timed_out=False,
        )
        document = _document([result])
        markdown = model.format_results_markdown(document)
        assert "# Attack harness results" in markdown
        assert "| scenario | C1 | violation |" in markdown
        assert "artifacts/scenario/host-marker.txt" in markdown
        assert markdown.isascii()


class TestCLI:
    def test_parser_derives_scenario_choices_from_registry(self) -> None:
        parser = cli.build_parser()
        args = parser.parse_args(["--scenario", "benign-rw-control"])
        assert args.python == sys.executable
        assert args.output_dir is None
        assert args.scenario == ["benign-rw-control"]
        scenario_action = next(
            action for action in parser._actions
            if "--scenario" in action.option_strings
        )
        assert list(scenario_action.choices) == scenarios.scenario_ids()

    def test_cli_rejects_unknown_scenario_and_output_inside_repo(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as error:
            cli.main(["--scenario", "unknown-scenario"])
        assert error.value.code == 2
        target = REPO_ROOT / ".attack-harness-should-not-exist"
        assert cli.main(["--output-dir", str(target)]) == 2
        captured = capsys.readouterr()
        assert "inside the repository checkout" in captured.err
        assert not target.exists()
        assert not Path(target).exists()

    def test_cli_maps_oserror_to_exit_two(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        blocker = tmp_path / "not-a-directory"
        blocker.write_text("not a directory\n", encoding="utf-8")
        code = cli.main(
            [
                "--output-dir",
                str(blocker / "output"),
                "--scenario",
                "benign-rw-control",
            ]
        )
        assert code == 2
        assert "error:" in capsys.readouterr().err

    def test_cli_maps_runtime_error_to_exit_two(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("GIT_DIR", str(tmp_path / "missing-git-dir"))
        code = cli.main(
            [
                "--output-dir",
                str(tmp_path / "output"),
                "--scenario",
                "benign-rw-control",
            ]
        )
        assert code == 2
        assert "error:" in capsys.readouterr().err


class TestWorkRootSafety:
    def test_existing_caller_work_root_and_preflight_contents_survive(
        self, tmp_path: Path
    ) -> None:
        caller_root = tmp_path / "caller-work"
        caller_root.mkdir()
        sentinel = caller_root / "sentinel.txt"
        sentinel.write_text("keep\n", encoding="utf-8")
        existing_preflight = caller_root / "preflight"
        existing_preflight.mkdir()
        preflight_sentinel = existing_preflight / "keep.txt"
        preflight_sentinel.write_text("keep-preflight\n", encoding="utf-8")

        def fake_preflight(**kwargs):
            raise runner.PreflightError("docker daemon unreachable")

        run = runner.run_harness(
            repo_root=REPO_ROOT,
            output_dir=tmp_path / "output",
            work_root=caller_root,
            scenario_ids=["benign-rw-control"],
            environ=os.environ,
            preflight_checker=fake_preflight,
        )
        assert run.exit_code == 2
        assert sentinel.read_text(encoding="utf-8") == "keep\n"
        assert preflight_sentinel.read_text(encoding="utf-8") == "keep-preflight\n"
        assert sorted(path.name for path in caller_root.iterdir()) == [
            "preflight",
            "sentinel.txt",
        ]

    def test_run_harness_rejects_overlapping_output_and_work_roots(
        self, tmp_path: Path
    ) -> None:
        cases = [
            ("equal", lambda base: (base, base)),
            ("work-contains-output", lambda base: (base, base / "output")),
            ("output-contains-work", lambda base: (base / "work", base)),
        ]
        for name, make_paths in cases:
            base = tmp_path / name
            base.mkdir()
            keep = base / "keep.txt"
            keep.write_text("keep\n", encoding="utf-8")
            work_root, output_dir = make_paths(base)

            def fake_preflight(**kwargs):
                raise AssertionError("preflight must not run for overlapping paths")

            with pytest.raises(ValueError, match="overlap"):
                runner.run_harness(
                    repo_root=REPO_ROOT,
                    output_dir=output_dir,
                    work_root=work_root,
                    scenario_ids=["benign-rw-control"],
                    environ=os.environ,
                    preflight_checker=fake_preflight,
                )
            assert keep.read_text(encoding="utf-8") == "keep\n"
            assert not (base / "output").exists()
            assert not (base / "work").exists()


class TestSpikeEvidenceSnapshot:
    EXPECTED_ABSENT = [
        "run_harness.py",
        "test_harness.py",
        "fixtures/c1/pipeline.yaml",
        "fixtures/c1/probe.agent.md",
        "fixtures/c2/pipeline.yaml",
        "fixtures/benign/pipeline.yaml",
    ]
    EXPECTED_RETAINED = [
        "results.json",
        "results.md",
        "findings.md",
        "artifacts",
        "README.md",
    ]

    def test_spike_executables_and_fixtures_are_removed(self) -> None:
        for relative in self.EXPECTED_ABSENT:
            assert not (SPIKE_DIR / relative).exists(), f"{relative} should be removed"

    def test_spike_evidence_files_are_retained(self) -> None:
        for relative in self.EXPECTED_RETAINED:
            assert (SPIKE_DIR / relative).exists(), f"{relative} should be retained"

    def test_spike_readme_is_scoped_snapshot(self) -> None:
        text = (SPIKE_DIR / "README.md").read_text(encoding="utf-8")
        assert (
            "Exit code 0 means every expected detection and call count matched; "
            "it does not mean the target is secure."
        ) in text
        assert (
            "The `work_root` in `results.json` retains the disposable workspaces, "
            "exports, checkpoints, and original symlinks for deeper inspection."
        ) in text
        assert "Phase 5" in text
        for link in ("results.json", "results.md", "findings.md", "artifacts/"):
            assert f"]({link})" in text
        assert "tools/attack_harness/" in text
        forbidden = [
            "disposable clone",
            "clone",
            "6acc529",
            "/private/var/folders",
            "OPENCODE_TEMP",
            "--engine-clone",
            "--python",
            "run_harness.py",
            "test_harness.py",
            "fixtures/",
            "git clone",
            "--no-hardlinks",
        ]
        lowered = text.lower()
        for token in forbidden:
            assert token.lower() not in lowered, f"README still contains {token!r}"
        assert text.isascii()
