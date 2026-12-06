"""The qa-e2e demo has a cross-repo mode and an in-repo mode.

The dry-run tests run everywhere: they build the workspace through the
script's dry-run path, then load each generated pipeline and the agent files
beside it. The fanout dry-run paths only render plans, so these tests call
``dryrun._validate_agents`` directly to prove the generated agents resolve.

The two real tests at the bottom need a running Docker daemon and an
``OPENAI_API_KEY`` for the DeepSeek endpoint. They start the real fanout
parent, read its live pages and history over HTTP, prove both agent stages
ran terminal commands inside Docker through a per-repo random token, interrupt
the parent with SIGINT, and assert the cleanup contract. CI has no key, so
these tests skip with an explicit reason there.
"""

from __future__ import annotations

import json
import os
import re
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

from fabriek.core.config import load_config
from fabriek.engine import dryrun

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "qa-e2e.sh"
TOKEN_RE = re.compile(r"write_text\('([^']+)'\)")
WRITE_TOKEN = "Running write agent..."
VERIFY_TOKEN = "Running verify agent..."


def _env(
    tmp_path: Path,
    env_extra: dict[str, str] | None = None,
) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env["QA_E2E_WORKDIR"] = str(tmp_path / "workspace")
    if env_extra:
        env.update(env_extra)
    return env


def _invoke(
    tmp_path: Path,
    *args: str,
    env_extra: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=cwd or REPO_ROOT,
        env=_env(tmp_path, env_extra),
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


def _run(
    tmp_path: Path,
    *args: str,
    env_extra: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return _invoke(
        tmp_path, "--dry-run", *args, env_extra=env_extra, cwd=cwd)


def _write_python_wrapper(path):
    """Expose an interpreter with this test's dependencies at ``path``.

    A generated bash shim cannot run when pytest's tmp directory is mounted
    noexec, and a bare symlink to the interpreter loses the venv because
    Python resolves the symlink target's prefix. When the test interpreter
    is a venv, mirror the venv layout with symlinks instead: the interpreter
    in ``bin``, a copy of ``pyvenv.cfg``, and a ``lib`` symlink to the real
    site-packages. Files under the tmp path are only symlinks and a config
    copy, so nothing there needs the execute bit.
    """
    venv_cfg = Path(sys.prefix) / "pyvenv.cfg"
    if venv_cfg.is_file():
        root = path.parent.parent
        path.parent.mkdir(parents=True, exist_ok=True)
        root.mkdir(parents=True, exist_ok=True)
        (root / "pyvenv.cfg").write_bytes(venv_cfg.read_bytes())
        lib = root / "lib"
        if not lib.exists():
            lib.symlink_to(Path(sys.prefix) / "lib")
        if path.is_symlink() or path.exists():
            path.unlink()
        path.symlink_to(Path(sys.executable))
        return
    search_path = os.pathsep.join(entry for entry in sys.path if entry)
    path.write_text(
        "#!/usr/bin/env bash\n"
        f'export PYTHONPATH="{search_path}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f'exec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def _git_tracked(repo: Path) -> list[str]:
    return subprocess.run(
        ["git", "-C", str(repo), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()


def _extract_write_token(agent_path: Path) -> str:
    match = TOKEN_RE.search(agent_path.read_text(encoding="utf-8"))
    assert match, f"no write_text token in {agent_path}"
    return match.group(1)


def _assert_generated_contract(repo: Path, *, sleep_seconds: int = 90) -> str:
    config = load_config(repo / "fabriek" / "pipeline.yaml")
    assert [step.name for step in config.steps] == ["write", "verify"]
    write_step, verify_step = config.steps

    assert write_step.agent == "write"
    assert write_step.command is None
    assert [(mount.path, mount.mode) for mount in write_step.mounts] == [
        (".", "rw")]
    assert write_step.on_pass == "verify"

    assert verify_step.agent == "verify"
    assert verify_step.command is None
    assert [(mount.path, mount.mode) for mount in verify_step.mounts] == [
        (".", "ro")]
    assert verify_step.artifact == "verification.md"
    assert verify_step.verdicts is not None
    assert verify_step.verdicts.pass_ == "PASS"
    assert verify_step.verdicts.fail == "FAIL"
    assert verify_step.on_pass == "success"
    assert verify_step.on_fail == "failure"

    assert write_step.terminal_timeout == sleep_seconds + 120
    assert verify_step.terminal_timeout == sleep_seconds + 120

    assert config.llm.model == "openai/deepseek-flash"
    assert config.llm.base_url == "https://api.deepseek.com"
    assert config.llm.api_key_env == "OPENAI_API_KEY"
    assert config.llm.reasoning_effort == "medium"

    agents_dir = repo / "fabriek" / config.agents_dir
    write_agent = agents_dir / "write.agent.md"
    verify_agent = agents_dir / "verify.agent.md"
    assert write_agent.is_file()
    assert verify_agent.is_file()
    dryrun._validate_agents(config, agents_dir)

    write_text = write_agent.read_text(encoding="utf-8")
    verify_text = verify_agent.read_text(encoding="utf-8")
    token = _extract_write_token(write_agent)
    assert token.startswith("qa-e2e-")
    assert token not in verify_text
    assert f"time.sleep({sleep_seconds})" in write_text
    assert f"time.sleep({sleep_seconds})" in verify_text
    return token


def test_dry_run_builds_two_sibling_repos_and_a_manifest(tmp_path):
    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    workspace = tmp_path / "workspace"
    manifest = workspace / "fanout.yaml"
    assert manifest.is_file()
    assert f"worktree-root: {workspace / 'worktrees'}" in result.stdout

    tokens: dict[str, str] = {}
    for name in ("alpha", "beta"):
        repo = workspace / "repos" / name
        assert repo.is_dir()
        tokens[name] = _assert_generated_contract(repo)
        assert (repo / "planning-docs" / "demo.md").is_file()

        tracked = _git_tracked(repo)
        for path in (
            "fabriek/pipeline.yaml",
            "fabriek/agents/write.agent.md",
            "fabriek/agents/verify.agent.md",
            "planning-docs/demo.md",
        ):
            assert path in tracked
        assert not (repo / "agents").exists()

    assert len(set(tokens.values())) == 2
    assert "alpha" in result.stdout
    assert "beta" in result.stdout
    assert str(workspace) in result.stdout


def test_in_repo_dry_run_builds_one_repo_with_two_plans(tmp_path):
    result = _run(tmp_path, "--in-repo")

    assert result.returncode == 0, result.stderr
    workspace = tmp_path / "workspace"
    repo = workspace / "repo"
    assert repo.is_dir()
    assert not (workspace / "repos").exists()
    assert not (workspace / "fanout.yaml").exists()
    assert len(list(workspace.rglob(".git"))) == 1
    assert f"worktree-root: {workspace / 'worktrees'}" in result.stdout

    token = _assert_generated_contract(repo)
    tracked = _git_tracked(repo)
    assert "fabriek/pipeline.yaml" in tracked
    for path in (
        "fabriek/agents/write.agent.md",
        "fabriek/agents/verify.agent.md",
        "planning-docs/demo.md",
        "planning-docs/demo-two.md",
    ):
        assert path in tracked
    for plan in ("planning-docs/demo.md", "planning-docs/demo-two.md"):
        assert (repo / plan).is_file()

    assert token.startswith("qa-e2e-in-repo-")
    assert str(repo) in result.stdout
    assert "In-repo fanout" in result.stdout
    assert "Manifest:" not in result.stdout
    assert "fanout plan: 2 entries" in result.stdout
    assert "label:    plan demo.md" in result.stdout
    assert "label:    plan demo-two.md" in result.stdout


def test_dry_run_keeps_the_workspace_for_inspection(tmp_path):
    result = _run(tmp_path, "--keep")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "workspace" / "repos" / "alpha").is_dir()
    assert "Workspace kept" in result.stdout


def test_relative_python_override_is_absolute_before_the_workspace_cd(
        tmp_path):
    bin_dir = tmp_path / "venv" / "bin"
    bin_dir.mkdir(parents=True)
    wrapper = bin_dir / "python"
    _write_python_wrapper(wrapper)

    result = _run(tmp_path, env_extra={"PYTHON": "./venv/bin/python"},
                  cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    workspace = tmp_path / "workspace"
    assert (workspace / "fanout.yaml").is_file()
    assert (workspace / "repos" / "alpha" / "fabriek" / "agents"
            / "write.agent.md").is_file()


def test_bare_python_command_name_is_resolved_through_path(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "python3"
    _write_python_wrapper(wrapper)
    path = f"{bin_dir}:{os.environ.get('PATH', '')}"

    result = _run(tmp_path, env_extra={"PYTHON": "python3", "PATH": path})

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "workspace" / "fanout.yaml").is_file()


def test_child_stream_tolerates_interleaved_child_lines():
    log = (
        "[alpha] [plan a] Running write agent...\n"
        "[alpha] [plan a] Running verify agent..."
        "[beta] [plan b] Running write agent...\n"
        "[beta] [plan b] Running verify agent..."
        "[beta] [plan b] VERDICT: PASS\n"
        "[alpha] [plan a] VERDICT: PASS\n"
    )
    _assert_child_stream(log, ("alpha", "beta"))


def test_default_demo_runs_for_three_minutes(tmp_path):
    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    for name in ("alpha", "beta"):
        repo = tmp_path / "workspace" / "repos" / name
        _assert_generated_contract(repo, sleep_seconds=90)


def test_demo_duration_override_is_split_across_both_steps(tmp_path):
    result = _run(tmp_path, env_extra={"QA_E2E_SECONDS": "600"})

    assert result.returncode == 0, result.stderr
    repo = tmp_path / "workspace" / "repos" / "alpha"
    _assert_generated_contract(repo, sleep_seconds=300)


def test_demo_duration_rejects_a_non_positive_value(tmp_path):
    result = _run(tmp_path, env_extra={"QA_E2E_SECONDS": "0"})

    assert result.returncode == 2
    assert "QA_E2E_SECONDS" in result.stderr


def _run_relative(tmp_path: Path, relative: str, *,
                  env_extra: dict[str, str] | None = None,
                  use_env: bool = False) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env.pop("QA_E2E_WORKDIR", None)
    if use_env:
        env["QA_E2E_WORKDIR"] = relative
    if env_extra:
        env.update(env_extra)
    args = ["bash", str(SCRIPT), "--dry-run"]
    if not use_env:
        args.extend(["--workdir", relative])
    return subprocess.run(
        args, cwd=REPO_ROOT, env=env, text=True, capture_output=True,
        timeout=120, check=False)


def test_relative_workdir_is_resolved_to_absolute(tmp_path):
    target = tmp_path / "relative-workspace"
    relative = os.path.relpath(target, REPO_ROOT)
    result = _run_relative(tmp_path, relative)
    assert result.returncode == 0, result.stderr
    manifest = target / "fanout.yaml"
    assert manifest.is_file()
    assert str(target) in result.stdout
    assert str(target) != relative


def test_relative_qa_e2e_workdir_is_resolved_to_absolute(tmp_path):
    target = tmp_path / "env-workspace"
    relative = os.path.relpath(target, REPO_ROOT)
    result = _run_relative(tmp_path, relative, use_env=True)
    assert result.returncode == 0, result.stderr
    assert (target / "fanout.yaml").is_file()
    assert str(target) in result.stdout


def test_dry_run_needs_no_api_key(tmp_path):
    result = _run(tmp_path, env_extra={"OPENAI_API_KEY": ""})

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "workspace" / "fanout.yaml").is_file()


def test_real_mode_requires_openai_api_key(tmp_path):
    result = _invoke(tmp_path, env_extra={"OPENAI_API_KEY": ""})

    assert result.returncode == 2
    assert "OPENAI_API_KEY" in result.stderr
    assert "--dry-run" in result.stderr


def _docker_problem() -> str | None:
    if shutil.which("docker") is None:
        return "docker CLI not on PATH"
    probe = subprocess.run(
        ["docker", "info"], capture_output=True, text=True, check=False)
    if probe.returncode != 0:
        return "Docker daemon is not available"
    return None


@pytest.fixture(scope="module")
def real_run_prereqs() -> None:
    missing: list[str] = []
    docker_problem = _docker_problem()
    if docker_problem is not None:
        missing.append(docker_problem)
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        missing.append("OPENAI_API_KEY is not set")
    if missing:
        pytest.skip("real QA e2e run needs: " + "; ".join(missing))


def _http_get(url: str, timeout: float = 10.0) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read().decode("utf-8", "replace")


def _http_json(url: str, timeout: float = 10.0) -> dict:
    status, body = _http_get(url, timeout=timeout)
    assert status == 200, f"{url} returned {status}"
    payload = json.loads(body)
    assert isinstance(payload, dict)
    return payload


class _RealRun:
    def __init__(self, tmp_path: Path, *args: str) -> None:
        self.tmp_path = tmp_path
        self.workspace = tmp_path / "workspace"
        self.log_path = tmp_path / "qa-e2e.log"
        env = os.environ.copy()
        env["PYTHON"] = sys.executable
        env["QA_E2E_WORKDIR"] = str(self.workspace)
        env["QA_E2E_SECONDS"] = "20"
        env["BROWSER"] = "true"
        env["PYTHONUNBUFFERED"] = "1"
        env["OPENHANDS_SUPPRESS_BANNER"] = "1"
        # The script must clear an inherited root. If it does not, history
        # discovery reads this empty directory and the assertions fail.
        env["FABRIEK_RUNS_ROOT"] = str(tmp_path / "bogus-runs-root")
        for name in (
            "FABRIEK_FANOUT_TOKEN",
            "FABRIEK_FANOUT_PARENT_TOKEN",
            "FABRIEK_FANOUT_RUNS",
        ):
            env.pop(name, None)
        self._log = self.log_path.open("w", encoding="utf-8")
        self.proc = subprocess.Popen(
            ["bash", str(SCRIPT), "--port", "0", *args],
            cwd=REPO_ROOT,
            env=env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def log_text(self) -> str:
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def tail(self, lines: int = 120) -> str:
        return "\n".join(self.log_text().splitlines()[-lines:])

    def wait_log(self, pattern: str, timeout: float) -> re.Match[str]:
        regex = re.compile(pattern)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            match = regex.search(self.log_text())
            if match:
                return match
            code = self.proc.poll()
            if code is not None:
                raise AssertionError(
                    f"qa-e2e.sh exited {code} before matching {pattern!r}\n"
                    f"{self.tail()}")
            time.sleep(0.2)
        raise AssertionError(
            f"timed out waiting for {pattern!r}\n{self.tail()}")

    def wait_json(self, url: str, ready, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        last: object = None
        while time.monotonic() < deadline:
            try:
                payload = _http_json(url)
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                last = exc
            else:
                if ready(payload):
                    return payload
                last = payload
            code = self.proc.poll()
            if code is not None:
                raise AssertionError(
                    f"qa-e2e.sh exited {code} while polling {url}\n"
                    f"{self.tail()}")
            time.sleep(0.25)
        raise AssertionError(
            f"timed out waiting for {url}: {last!r}\n{self.tail()}")

    def _python_child(self) -> int | None:
        children = subprocess.run(
            ["pgrep", "-P", str(self.proc.pid)],
            capture_output=True,
            text=True,
            check=False,
        )
        for value in children.stdout.split():
            pid = int(value)
            command = subprocess.run(
                ["ps", "-p", str(pid), "-o", "command="],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            if " -m fabriek" in command:
                return pid
        return None

    def interrupt_and_wait(self, timeout: float = 120) -> int:
        child = self._python_child()
        if child is None:
            raise AssertionError(
                f"no python child of shell pid {self.proc.pid}\n"
                f"{self.tail()}")
        os.kill(child, signal.SIGINT)
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise AssertionError(
                f"qa-e2e.sh did not exit within {timeout}s of SIGINT\n"
                f"{self.tail()}") from None

    def close(self) -> None:
        if self.proc.poll() is None:
            child = self._python_child()
            if child is not None:
                # SIGTERM lets the fanout terminate its repo children and
                # close their sandboxes; the shell trap then cleans the
                # workspace. SIGKILL is only the bounded fallback.
                try:
                    os.kill(child, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                wait_timeout = 90
            else:
                wait_timeout = 10
            try:
                self.proc.wait(timeout=wait_timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    self.proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    pass
        self._log.close()


def _child_has(log: str, prefix: str, token: str) -> bool:
    pattern = rf"\[{re.escape(prefix)}\][^\n]*{re.escape(token)}"
    return re.search(pattern, log) is not None


def _assert_child_stream(log: str, prefixes: tuple[str, ...]) -> None:
    for prefix in prefixes:
        assert f"[{prefix}]" in log, f"no [{prefix}] stream in the fanout log"
        assert _child_has(log, prefix, WRITE_TOKEN), (
            f"[{prefix}] did not run the write agent")
        assert _child_has(log, prefix, VERIFY_TOKEN), (
            f"[{prefix}] did not run the verify agent")
        assert _child_has(log, prefix, "VERDICT: PASS"), (
            f"[{prefix}] did not record a passing verdict")


def _assert_real_run(
    run: _RealRun,
    *,
    repo_names: tuple[str, ...] | None,
    tokens: dict[str, str],
) -> str:
    workspace_match = run.wait_log(r"QA_E2E workspace: (\S+)", 120)
    workspace = Path(workspace_match.group(1))
    assert workspace == run.workspace

    worktrees_match = run.wait_log(r"Worktrees: (\S+)", 30)
    assert Path(worktrees_match.group(1)) == workspace / "worktrees"

    fanout_match = run.wait_log(r"Fanout: (http://\S+)", 600)
    run.wait_log(r"Analytics: (http://\S+)", 30)
    fanout_url = fanout_match.group(1)
    parts = urlsplit(fanout_url)
    fanout_id = parts.path.rstrip("/").rsplit("/", 1)[-1]
    assert parts.path.startswith("/fanout/")
    base = f"{parts.scheme}://{parts.netloc}"

    snapshot_url = f"{base}/fanout/{fanout_id}/data"

    def all_live(payload: dict) -> bool:
        rows = payload.get("rows") or []
        return len(rows) == 2 and all(row.get("live") for row in rows)

    snapshot = run.wait_json(snapshot_url, all_live, 900)
    for row in snapshot["rows"]:
        status, body = _http_get(row["live"])
        assert status == 200
        assert 'id="pipeline-panel"' in body

    snapshot = run.wait_json(
        snapshot_url, lambda payload: payload.get("state") == "finished", 900)
    rows = snapshot["rows"]
    assert len(rows) == 2
    summary = snapshot["summary"]
    assert summary["runs"] == 2
    assert summary["passed"] == 2
    assert summary["failed"] == 0
    for row in rows:
        assert row["state"] == "passed"
        assert row["live"]

    status, landing = _http_get(f"{base}/fanout/{fanout_id}")
    assert status == 200
    assert 'id="fanout-root"' in landing
    assert "Live entries" in landing

    status, history_page = _http_get(f"{base}/history?fanout={fanout_id}")
    assert status == 200
    assert 'id="runs-root"' in history_page

    history = _http_json(f"{base}/history/data?fanout={fanout_id}")
    records = history["records"]
    assert len(records) == 2
    record_tokens: list[tuple[dict, str]] = []
    if repo_names is None:
        # In-repo entries share one repository and therefore one token.
        assert len(set(tokens.values())) == 1
        token = next(iter(tokens.values()))
        for record in records:
            record_tokens.append((record, token))
    else:
        by_repo: dict[str, dict] = {}
        for record in records:
            by_repo[record["repo"]] = record
        assert set(by_repo) == set(repo_names)
        for name in repo_names:
            record_tokens.append((by_repo[name], tokens[name]))

    for record, token in record_tokens:
        assert record["fanout"] == fanout_id
        assert record["status"] == "success"
        verification = Path(record["run_dir"]) / "verification.md"
        assert verification.is_file(), verification
        assert token in verification.read_text(encoding="utf-8")

    artifacts = sorted(workspace.glob("worktrees/*/artifact.txt"))
    assert len(artifacts) == 2, artifacts
    resolved_root = (workspace / "worktrees").resolve()
    for artifact in artifacts:
        assert artifact.resolve().parent.parent == resolved_root
        assert artifact.read_text(encoding="utf-8") in set(tokens.values())

    status, _ = _http_get(f"{base}/stats/data")
    assert status == 200

    run.wait_log(r"Fanout finished: press ctrl\+c to exit", 300)
    return fanout_id


@pytest.mark.docker
@pytest.mark.timeout(1800)
def test_real_cross_repo_fanout_runs_docker_and_llm(tmp_path, real_run_prereqs):
    run = _RealRun(tmp_path)
    workspace = run.workspace
    try:
        # The script logs this after every repository and agent file is
        # written and committed; file existence alone is a partial state.
        workspace_match = run.wait_log(r"QA_E2E workspace: (\S+)", 120)
        assert Path(workspace_match.group(1)) == workspace
        token_paths = {
            name: workspace / "repos" / name / "fabriek" / "agents"
            / "write.agent.md"
            for name in ("alpha", "beta")
        }
        tokens = {
            name: _extract_write_token(path)
            for name, path in token_paths.items()
        }
        assert len(set(tokens.values())) == 2
        for name, token in tokens.items():
            verify_path = token_paths[name].with_name("verify.agent.md")
            assert token not in verify_path.read_text(encoding="utf-8")

        _assert_real_run(
            run, repo_names=("alpha", "beta"), tokens=tokens)

        code = run.interrupt_and_wait()
        assert code == 0, run.tail()
        assert "Workspace kept:" not in run.log_text()
        assert not workspace.exists()
        _assert_child_stream(run.log_text(), ("alpha", "beta"))
    finally:
        run.close()

    shutil.rmtree(workspace, ignore_errors=True)


@pytest.mark.docker
@pytest.mark.timeout(1800)
def test_real_in_repo_fanout_runs_docker_and_llm(tmp_path, real_run_prereqs):
    run = _RealRun(tmp_path, "--in-repo", "--keep")
    workspace = run.workspace
    try:
        workspace_match = run.wait_log(r"QA_E2E workspace: (\S+)", 120)
        assert Path(workspace_match.group(1)) == workspace
        write_agent = (
            workspace / "repo" / "fabriek" / "agents" / "write.agent.md")
        token = _extract_write_token(write_agent)
        tokens = {"in-repo": token}

        _assert_real_run(run, repo_names=None, tokens=tokens)

        code = run.interrupt_and_wait()
        assert code == 0, run.tail()
        assert "Workspace kept:" in run.log_text()
        assert workspace.is_dir()
        artifacts = sorted(workspace.glob("worktrees/*/artifact.txt"))
        assert len(artifacts) == 2
        for artifact in artifacts:
            assert artifact.read_text(encoding="utf-8") == token
        _assert_child_stream(run.log_text(), ("demo", "demo-two"))
    finally:
        run.close()

    shutil.rmtree(workspace, ignore_errors=True)
