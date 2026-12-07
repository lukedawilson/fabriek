"""055 Task 7: doctor checks and exit-code contract."""

from __future__ import annotations

import json
from pathlib import Path

from fabriek.core.profiles import (
    PremiseFile,
    Profile,
    ProfileIsolation,
)
from fabriek.core.config import load_config
from fabriek.engine.copilot_auth import CopilotAuthError
from fabriek.engine.onboarding.checks import collect_checks
from fabriek.engine.onboarding.doctor import run_doctor


class FakeProbes:
    def __init__(self, **overrides):
        self.docker = True
        self.daemon = (True, "1.45", "linux", "")
        self.image = True
        self.git = True
        self.release = "0.10.0"
        self.service = True
        self.command = True
        self.git_iden = (True, "git identity configured")
        self.copilot = "token"
        self.ext_failures = []
        self.fix_codes = []
        for key, value in overrides.items():
            setattr(self, key, value)

    def docker_present(self):
        return self.docker

    def daemon_info(self):
        return self.daemon

    def image_ok(self, image):
        return self.image

    def git_repo(self, workspace):
        return self.git

    def latest_release(self):
        return self.release

    def service_reachable(self, host, port):
        return self.service

    def command_ok(self, command):
        return self.command

    def git_identity(self):
        return self.git_iden

    def copilot_token(self):
        if isinstance(self.copilot, BaseException):
            raise self.copilot
        return self.copilot

    def extension_imports(self, refs, extensions_dir):
        return list(self.ext_failures)

    def run_fix(self, command):
        self.fix_codes.append(command)
        return 0


def _pipeline(workspace: Path, api_key_env: str = "PATH") -> Path:
    out = workspace / "fabriek"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "pipeline.yaml"
    path.write_text(
        "name: fixture\n"
        "deps_policy: open\n"
        f"llm: {{model: openai/x, api_key_env: {api_key_env}}}\n"
        "agents_dir: agents\n"
        "steps:\n"
        "  - {name: dev, agent: dev, on_pass: success}\n",
        encoding="utf-8")
    return path


def _pin(workspace: Path, version: str) -> None:
    out = workspace / "fabriek"
    out.mkdir(parents=True, exist_ok=True)
    (out / ".engine-version").write_text(version + "\n", encoding="utf-8")


def _profile(**kwargs) -> Profile:
    return Profile(
        name="python", engine_min="0.1.0",
        isolation=ProfileIsolation(image="img@sha256:abc", cpus=1),
        **kwargs,
    )


def test_happy_path_exits_zero_with_no_output(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    assert run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(), installed="0.10.0") == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_installed_pin_mismatch_is_hard_with_fix_text(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.9.2")
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(release="0.9.2"), installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 1
    assert "HARD" in out
    assert "run fabriek upgrade" in out


def test_missing_placeholder_on_path_is_hard(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(docker=False), installed="0.10.0")
    assert code == 1
    assert "HARD" in capsys.readouterr().out


def test_env_file_is_hard(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    (tmp_path / ".env").write_text("X=1\n", encoding="utf-8")
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(), installed="0.10.0")
    assert code == 1
    assert ".env" in capsys.readouterr().out


def test_env_example_is_whitelisted(tmp_path: Path):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    (tmp_path / ".env.example").write_text("X=\n", encoding="utf-8")
    assert run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(), installed="0.10.0") == 0


def test_missing_premise_file_is_warning(tmp_path: Path):
    profile = _profile(premise_files=[
        PremiseFile(path="NuGet.Config", content="<configuration/>")])
    checks = collect_checks(profile, None, "0.10.0", True,
                            workspace=tmp_path, probes=FakeProbes())
    premise = [c for c in checks if "premise" in c.name]
    assert premise and not premise[0].ok
    assert premise[0].severity == "warn"


def test_missing_llm_key_is_warning(tmp_path: Path, monkeypatch):
    _pipeline(tmp_path, api_key_env="ABSENT_KEY_055")
    _pin(tmp_path, "0.10.0")
    monkeypatch.delenv("ABSENT_KEY_055", raising=False)
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(), installed="0.10.0")
    assert code == 0


def test_only_hard_failures_exit_one(tmp_path: Path):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    assert run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(docker=False), installed="0.10.0") == 1
    assert run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(), installed="0.10.0") == 0


def test_json_shape(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    assert run_doctor(["--fast", "--json"], workspace=tmp_path,
                      probes=FakeProbes(), installed="0.10.0") == 0
    payload = json.loads(capsys.readouterr().out)
    assert isinstance(payload, list) and payload
    assert set(payload[0]) == {
        "name", "severity", "ok", "message", "fix_text",
        "fix_cmd", "fix_safe"}


def _pipeline_with(workspace: Path, extra: str) -> Path:
    out = workspace / "fabriek"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "pipeline.yaml"
    path.write_text(
        "name: fixture\n"
        "deps_policy: open\n"
        "llm: {model: openai/x, api_key_env: PATH}\n"
        f"{extra}"
        "agents_dir: agents\n"
        "steps:\n"
        "  - {name: dev, agent: dev, on_pass: success}\n",
        encoding="utf-8")
    return path


def test_action_check_prints_but_exits_zero(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    probes = FakeProbes(git_iden=(False, "git identity not configured"))
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=probes, installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 0
    assert "ACTION: git-identity" in out
    assert "git config --global user.name" in out
    assert "git config --global user.email" in out


def test_extension_missing_emits_pipx_fix_and_file_drop_alternative(
        tmp_path: Path, capsys):
    ext_dir = tmp_path / "ext"
    ext_dir.mkdir()
    _pipeline_with(tmp_path, "extensions: [missing_mod:Ext]\n"
                             f"extensions_dir: {ext_dir}\n")
    _pin(tmp_path, "0.10.0")
    probes = FakeProbes(ext_failures=[
        ("missing_mod:Ext", "ModuleNotFoundError: no module named "
                            "'missing_mod'")])
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=probes, installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 0
    assert "ACTION: extension:missing_mod:Ext" in out
    assert "pipx inject fabriek missing_mod" in out
    assert "missing_mod.py" in out


def test_fix_flag_runs_only_safe_fixes(tmp_path: Path, capsys):
    ext_dir = tmp_path / "ext"
    ext_dir.mkdir()
    _pipeline_with(tmp_path, "extensions: [missing_mod:Ext]\n"
                             f"extensions_dir: {ext_dir}\n")
    _pin(tmp_path, "0.10.0")
    probes = FakeProbes(
        git_iden=(False, "git identity not configured"),
        ext_failures=[("missing_mod:Ext", "ModuleNotFoundError")])
    code = run_doctor(["--fast", "--fix"], workspace=tmp_path,
                      probes=probes, installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 0
    assert "fixing: pipx inject fabriek missing_mod" in out
    assert probes.fix_codes == ["pipx inject fabriek missing_mod"]


def test_broken_file_drop_extension_has_no_safe_fix(tmp_path: Path):
    ext_dir = tmp_path / "ext"
    ext_dir.mkdir()
    (ext_dir / "broken_mod.py").write_text("x = (\n", encoding="utf-8")
    path = _pipeline_with(tmp_path, "extensions: [broken_mod:Ext]\n"
                                    f"extensions_dir: {ext_dir}\n")
    probes = FakeProbes(ext_failures=[
        ("broken_mod:Ext", "SyntaxError: unexpected EOF")])
    checks = collect_checks(None, load_config(path), "0.10.0", True,
                            workspace=tmp_path, probes=probes)
    ext = [c for c in checks if c.name.startswith("extension:")][0]
    assert ext.ok is False
    assert ext.fix_cmd == ""
    assert ext.fix_safe is False
    assert "broken_mod.py" in ext.fix_text


def test_api_key_pipeline_emits_no_copilot_check(tmp_path: Path):
    path = _pipeline(tmp_path)
    probes = FakeProbes(
        copilot=CopilotAuthError("Copilot token not found"))
    checks = collect_checks(None, load_config(path), "0.10.0", True,
                            workspace=tmp_path, probes=probes)
    assert not [c for c in checks if c.name == "copilot-token"]


def test_copilot_profile_failure_names_login_fix(tmp_path: Path, capsys):
    _pipeline_with(
        tmp_path,
        "llms:\n"
        "  copilot:\n"
        "    model: openai/x\n"
        "    api_key_secret:\n"
        "      from: file\n"
        "      key: ~/.fabriek/auth/copilot.json\n"
        "      json_key: access_token\n")
    _pin(tmp_path, "0.10.0")
    probes = FakeProbes(
        copilot=CopilotAuthError(
            "Copilot token not found - run `fabriek copilot-login`"))
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=probes, installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 0
    assert "ACTION: copilot-token" in out
    assert "fabriek copilot-login" in out


def _pipeline_copilot(workspace: Path) -> Path:
    out = workspace / "fabriek"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "pipeline.yaml"
    path.write_text(
        "name: fixture\n"
        "deps_policy: open\n"
        "llm:\n"
        "  model: openai/x\n"
        "  api_key_secret:\n"
        "    from: file\n"
        "    key: ~/.fabriek/auth/copilot.json\n"
        "    json_key: access_token\n"
        "agents_dir: agents\n"
        "steps:\n"
        "  - {name: dev, agent: dev, on_pass: success}\n",
        encoding="utf-8")
    return path


def test_default_block_copilot_emits_copilot_check(tmp_path: Path, capsys):
    path = _pipeline_copilot(tmp_path)
    _pin(tmp_path, "0.10.0")
    probes = FakeProbes(
        copilot=CopilotAuthError(
            "Copilot token not found - run `fabriek copilot-login`"))
    checks = collect_checks(None, load_config(path), "0.10.0", True,
                            workspace=tmp_path, probes=probes)
    copilot = [c for c in checks if c.name == "copilot-token"]
    assert copilot and copilot[0].ok is False
    assert "fabriek copilot-login" in copilot[0].fix_text
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=probes, installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 0
    assert "ACTION: copilot-token" in out


def test_pin_behind_latest_prints_info_and_exits_zero(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(release="0.11.0"),
                      installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 0
    assert "info:" in out
    assert "0.11.0" in out
    assert "0.10.0" in out
    assert "HARD" not in out
    assert "WARN" not in out


def test_json_omits_release_notice(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    code = run_doctor(["--fast", "--json"], workspace=tmp_path,
                      probes=FakeProbes(release="0.11.0"),
                      installed="0.10.0")
    raw = capsys.readouterr().out
    payload = json.loads(raw)
    assert code == 0
    assert isinstance(payload, list)
    assert not [entry for entry in payload if entry["name"] == "pin-latest"]
    assert "info:" not in raw


def test_unreachable_latest_release_prints_no_notice(tmp_path: Path, capsys):
    _pipeline(tmp_path)
    _pin(tmp_path, "0.10.0")
    code = run_doctor(["--fast"], workspace=tmp_path,
                      probes=FakeProbes(release=None), installed="0.10.0")
    out = capsys.readouterr().out
    assert code == 0
    assert "info:" not in out


def test_release_notice_skips_missing_installed_version(capsys):
    from fabriek.engine.onboarding.doctor import _print_release_notice

    _print_release_notice(None, FakeProbes(release="0.11.0"))

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
