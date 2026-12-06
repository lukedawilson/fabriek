"""Companion resolution, value-object, mount-flag, and prompt-section tests."""

from pathlib import Path

import pytest

from fabriek.core.config import PipelineConfig
from fabriek.backends.docker.companions import (
    Companion, CompanionError, CompanionSet, companion_mount_flags,
    companion_prompt_section, resolve_companions,
)


def make_cfg(companions, step_companions=None):
    step = {"name": "dev", "agent": "dev", "on_pass": "success"}
    if step_companions is not None:
        step["companions"] = step_companions
    return PipelineConfig.model_validate({
        "name": "t",
        "llm": {"model": "m", "api_key_env": "K"},
        "agents_dir": "agents",
        "lockfiles": ["uv.lock"],
        "companions": companions,
        "steps": [step],
    })


def resolve(cfg, tmp_path, *, environ=None, state_dirs=None):
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    return resolve_companions(
        cfg, tmp_path, workspace=workspace,
        state_dirs=state_dirs or [tmp_path / "state"], environ=environ or {})


class TestResolve:
    def test_absolute_path(self, tmp_path):
        shared = tmp_path / "shared" / "platform"
        shared.mkdir(parents=True)
        cfg = make_cfg({"platform": {"path": str(shared),
                                     "description": "shared types"}})
        result = resolve(cfg, tmp_path)
        (companion,) = result.companions
        assert companion.host_path == shared.resolve()
        assert companion.container_path == "/companions/platform"
        assert companion.description == "shared types"

    def test_env_expansion(self, tmp_path):
        root = tmp_path / "root"
        (root / "platform").mkdir(parents=True)
        cfg = make_cfg({"platform": {"path": "${ROOT}/platform"}})
        result = resolve(cfg, tmp_path, environ={"ROOT": str(root)})
        assert result.companions[0].host_path == (root / "platform").resolve()

    def test_relative_resolves_against_pipeline_dir(self, tmp_path):
        (tmp_path / "sibling").mkdir()
        cfg = make_cfg({"platform": {"path": "sibling"}})
        result = resolve(cfg, tmp_path)
        assert result.companions[0].host_path == (tmp_path / "sibling").resolve()

    def test_tilde_expands(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        (home / "platform").mkdir(parents=True)
        monkeypatch.setenv("HOME", str(home))
        cfg = make_cfg({"platform": {"path": "~/platform"}})
        result = resolve(cfg, tmp_path)
        assert result.companions[0].host_path == (home / "platform").resolve()

    def test_declaration_order_is_preserved(self, tmp_path):
        for name in ("alpha", "beta", "gamma"):
            (tmp_path / name).mkdir()
        cfg = make_cfg({
            "gamma": {"path": "gamma"},
            "alpha": {"path": "alpha"},
            "beta": {"path": "beta"},
        })
        result = resolve(cfg, tmp_path)
        assert [c.name for c in result.companions] == [
            "gamma", "alpha", "beta"]

    def test_all_declared_resolve_even_when_unused(self, tmp_path):
        (tmp_path / "platform").mkdir()
        cfg = make_cfg({"platform": {"path": "platform"}})
        result = resolve(cfg, tmp_path)
        assert [c.name for c in result.companions] == ["platform"]


class TestResolveErrors:
    def test_unset_env_names_companion_and_var(self, tmp_path):
        cfg = make_cfg({"platform": {"path": "${MISSING}/platform"}})
        with pytest.raises(CompanionError, match="platform.*MISSING"):
            resolve(cfg, tmp_path, environ={})

    def test_malformed_expansion(self, tmp_path):
        (tmp_path / "platform").mkdir()
        cfg = make_cfg({"platform": {"path": "${BROKEN/platform"}})
        with pytest.raises(CompanionError, match="malformed"):
            resolve(cfg, tmp_path)

    def test_missing_path(self, tmp_path):
        cfg = make_cfg({"platform": {"path": "nope"}})
        with pytest.raises(CompanionError, match="does not exist"):
            resolve(cfg, tmp_path)

    def test_path_is_a_file(self, tmp_path):
        (tmp_path / "file").write_text("x")
        cfg = make_cfg({"platform": {"path": "file"}})
        with pytest.raises(CompanionError, match="not a directory"):
            resolve(cfg, tmp_path)

    def test_path_inside_workspace(self, tmp_path):
        (tmp_path / "workspace" / "nest").mkdir(parents=True)
        cfg = make_cfg({"platform": {"path": "workspace/nest"}})
        with pytest.raises(CompanionError, match="overlaps the run workspace"):
            resolve(cfg, tmp_path)

    def test_workspace_inside_path(self, tmp_path):
        nested_ws = tmp_path / "outer" / "workspace"
        nested_ws.mkdir(parents=True)
        cfg = make_cfg({"platform": {"path": "outer"}})
        with pytest.raises(CompanionError, match="overlaps the run workspace"):
            resolve_companions(cfg, tmp_path, workspace=nested_ws,
                               state_dirs=[tmp_path / "state"], environ={})

    def test_run_state_dir_overlap(self, tmp_path):
        state = tmp_path / "run-state"
        (state / "platform").mkdir(parents=True)
        cfg = make_cfg({"platform": {"path": "run-state/platform"}})
        with pytest.raises(CompanionError, match="state directory"):
            resolve(cfg, tmp_path, state_dirs=[state])

    def test_isolation_state_dir_overlap(self, tmp_path):
        iso = tmp_path / "iso-state"
        iso.mkdir()
        cfg = make_cfg({"platform": {"path": "iso-state"}})
        with pytest.raises(CompanionError, match="state directory"):
            resolve(cfg, tmp_path,
                    state_dirs=[tmp_path / "run-state", iso])

    def test_refuses_root(self, tmp_path):
        cfg = make_cfg({"platform": {"path": "/"}})
        with pytest.raises(CompanionError, match="filesystem root"):
            resolve(cfg, tmp_path)

    def test_refuses_home(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        cfg = make_cfg({"platform": {"path": "~"}})
        with pytest.raises(CompanionError, match="home directory"):
            resolve(cfg, tmp_path)

    def test_refuses_colon(self, tmp_path):
        cfg = make_cfg({"platform": {"path": "a:b"}})
        with pytest.raises(CompanionError, match="':'"):
            resolve(cfg, tmp_path)

    def test_refuses_control_characters(self, tmp_path):
        cfg = make_cfg({"platform": {"path": "a\nb"}})
        with pytest.raises(CompanionError, match="control character"):
            resolve(cfg, tmp_path)


def _set(*names):
    return CompanionSet(tuple(
        Companion(name=n, host_path=Path("/host") / n,
                  container_path=f"/companions/{n}")
        for n in names))


class TestCompanionSet:
    def test_for_step_filters_and_keeps_order(self):
        s = _set("alpha", "beta", "gamma")
        assert [c.name for c in s.for_step(["gamma", "alpha"]).companions] == [
            "gamma", "alpha"]

    def test_for_step_unknown_name_raises(self):
        with pytest.raises(CompanionError, match="nope"):
            _set("alpha").for_step(["nope"])

    def test_to_dict_has_no_file_contents(self, tmp_path):
        (tmp_path / "x").write_text("SECRET-CONTENT")
        s = CompanionSet((Companion(name="alpha", host_path=tmp_path,
                                    container_path="/companions/alpha"),))
        data = s.to_dict()
        assert data == [{"name": "alpha", "host_path": str(tmp_path),
                         "container_path": "/companions/alpha"}]
        assert "SECRET-CONTENT" not in str(data)


class TestMountFlags:
    def test_flags_end_with_ro(self):
        s = _set("platform")
        assert companion_mount_flags(s) == [
            "-v", "/host/platform:/companions/platform:ro"]

    def test_empty_set_has_no_flags(self):
        assert companion_mount_flags(CompanionSet()) == []
        assert companion_mount_flags(None) == []


class TestPromptSection:
    def test_section_lists_name_path_and_description(self):
        s = CompanionSet((Companion(
            name="platform", host_path=Path("/host/platform"),
            container_path="/companions/platform",
            description="Canonical request types"),))
        text = companion_prompt_section(s)
        assert "## Companion repositories (read-only)" in text
        assert "`platform` at `/companions/platform`" in text
        assert "Canonical request types." in text

    def test_section_warns_read_only_and_not_part_of_repo(self):
        text = companion_prompt_section(_set("platform"))
        assert "(read-only)" in text
        assert "Do not modify these trees." in text
        assert "is part of the task repository" in text

    def test_empty_set_returns_empty_string(self):
        assert companion_prompt_section(CompanionSet()) == ""
        assert companion_prompt_section(None) == ""
