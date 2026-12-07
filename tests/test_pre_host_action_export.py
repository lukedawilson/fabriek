"""Plan 091: a workspace-reading host-side action exports before it runs.

The ordering and failure contract for the ``before_host_action`` hook lives
here; the real commit outcome is proven in ``tests/test_stages.py``.
"""

from __future__ import annotations

from pathlib import Path

from fabriek.core.backend import BackendCapabilityError
from fabriek.core.config import PipelineConfig
from fabriek.engine.registry import Registry, default_registry
from fabriek.engine.stages import Runtime, make_action_node


def _cfg(action: str, **step_over) -> PipelineConfig:
    return PipelineConfig.model_validate({
        "name": "pre-host-action",
        "llm": {"model": "m", "api_key_env": "K"},
        "agents_dir": "agents",
        "deps_policy": "open",
        "steps": [{"name": action, "action": action,
                   "on_pass": "success", **step_over}],
    })


def _runtime(registry: Registry, cfg: PipelineConfig, tmp_path: Path,
             hook=None) -> Runtime:
    return Runtime(cfg=cfg, registry=registry, llm=None,
                   agents_dir=tmp_path / "agents", state_dir=tmp_path,
                   workspace=tmp_path, before_host_action=hook)


def _state(**over) -> dict:
    state = {"subject": "plan plan.md", "attempt": 1, "max_attempts": 3,
             "commit_allowed": False, "step_verdicts": {}, "notes": []}
    state.update(over)
    return state


def test_marked_host_action_calls_the_hook_before_the_action(tmp_path):
    events: list[str] = []
    registry = Registry()
    registry.add_action("mark",
                        lambda state, params: events.append("action") or {},
                        requires_workspace=True)
    cfg = _cfg("mark")
    runtime = _runtime(registry, cfg, tmp_path,
                       hook=lambda: events.append("hook"))

    update = make_action_node(runtime, cfg.steps[0])(_state())

    assert events == ["hook", "action"]
    assert update.get("failed") is not True


def test_unmarked_host_action_does_not_call_the_hook(tmp_path):
    events: list[str] = []
    registry = Registry()
    registry.add_action("plain",
                        lambda state, params: events.append("action") or {})
    cfg = _cfg("plain")
    runtime = _runtime(registry, cfg, tmp_path,
                       hook=lambda: events.append("hook"))

    make_action_node(runtime, cfg.steps[0])(_state())

    assert events == ["action"]


def test_hook_failure_prevents_the_action_from_running(tmp_path):
    events: list[str] = []
    registry = Registry()
    registry.add_action("mark",
                        lambda state, params: events.append("action") or {},
                        requires_workspace=True)
    cfg = _cfg("mark")

    def fail_export() -> None:
        events.append("hook")
        raise BackendCapabilityError("backend cannot export")

    runtime = _runtime(registry, cfg, tmp_path, hook=fail_export)

    update = make_action_node(runtime, cfg.steps[0])(_state())

    assert events == ["hook"]
    assert update == {"failed": True, "failed_step": "mark"}


def test_marked_action_without_a_hook_fails_loudly(tmp_path):
    events: list[str] = []
    registry = Registry()
    registry.add_action("mark",
                        lambda state, params: events.append("action") or {},
                        requires_workspace=True)
    cfg = _cfg("mark")
    runtime = _runtime(registry, cfg, tmp_path, hook=None)

    update = make_action_node(runtime, cfg.steps[0])(_state())

    assert events == []
    assert update == {"failed": True, "failed_step": "mark"}


def test_marked_commit_hook_runs_before_the_dirty_skip(tmp_path):
    hook_calls: list[str] = []
    cfg = _cfg("commit", params={"message": "feat: {subject}"})
    runtime = _runtime(default_registry(), cfg, tmp_path,
                       hook=lambda: hook_calls.append("hook"))

    update = make_action_node(runtime, cfg.steps[0])(_state(commit_allowed=False))

    assert hook_calls == ["hook"]
    assert update["verified_state"]["commit"] == (
        "skipped: worktree dirty at run start")
