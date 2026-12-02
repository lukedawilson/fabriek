"""Drive one engine step inside a cluster worker (unit 6).

The worker owns the lifecycle and routing; this module owns the execution of a
single non-command step. It builds the same ``Runtime`` the local graph builds
(registry, extensions, LLM, resolved state dir) and calls the step's stage node,
so agent verdicts still travel on the ``record_verdict`` tool call, brief
coverage still runs, and action semantics match local mode. Command steps keep
the worker's direct pod path and do not come here.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fabriek.engine.isolation import Sandbox


class StepRunnerError(RuntimeError):
    """A non-command step cannot be driven in the worker."""


@dataclass(frozen=True)
class EngineStepResult:
    """Outcome of one engine step, shaped for the worker's gate evaluation."""

    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float = 0.0
    backend: str = "engine"
    engine_decided: bool = True
    gate_ok: bool = True
    gate_verdict: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0

    @property
    def is_timeout(self) -> bool:
        return False


class EngineStepRunner:
    """Execute pipeline steps through the engine's stage nodes."""

    def __init__(self, *, cfg: Any, base: Path, workspace: Path,
                 sandbox: Sandbox, state_dir: Path,
                 registry: Any | None = None, llm: Any | None = None,
                 secrets: dict[str, str] | None = None,
                 subject: str | None = None,
                 docs: dict[str, str] | None = None):
        from fabriek.engine.registry import default_registry, load_extensions
        from fabriek.engine.stages import Runtime

        registry = registry if registry is not None else default_registry()
        if cfg.extensions:
            load_extensions(cfg.extensions, registry,
                            extensions_dir=cfg.extensions_dir,
                            workspace=workspace)
        if llm is None:
            from fabriek.engine.llm import build_llm

            llm = build_llm(cfg.llm)
        self.cfg = cfg
        self.base = base
        self.workspace = workspace
        self.sandbox = sandbox
        self.state_dir = state_dir
        self.registry = registry
        self.runtime = Runtime(
            cfg=cfg, registry=registry, llm=llm,
            agents_dir=base / cfg.agents_dir, state_dir=state_dir,
            workspace=workspace, sandbox=sandbox, secrets=dict(secrets or {}))
        self.subject = subject or cfg.name
        self.docs = dict(docs or {})

    @classmethod
    def for_run(cls, run: dict[str, Any], *, backend: Sandbox,
                workspace: Path | None = None,
                llm: Any | None = None, registry: Any | None = None,
                secrets: dict[str, str] | None = None) -> "EngineStepRunner":
        from fabriek.core.config import load_config

        overrides = run.get("overrides") or {}
        local_root = Path(workspace or overrides.get("workspace") or ".")
        pipeline = overrides.get("pipeline_path") or run.get("pipeline_path")
        candidate = Path(pipeline) if pipeline else None
        if candidate is not None and not candidate.is_file():
            relative = overrides.get("pipeline_relpath")
            if relative:
                candidate = local_root / relative
        if candidate is None or not candidate.is_file():
            raise StepRunnerError(
                f"run {run.get('run_id')} carries no loadable pipeline path; "
                "the worker cannot drive agent/action steps")
        cfg = load_config(candidate)
        base = candidate.resolve().parent
        # The worker reads agent files and the pipeline from its local clone,
        # but the engine's workspace is the path step pods see (the PVC mount).
        pod_root = Path(overrides.get("pod_workspace") or "/workspace")
        state_dir = Path(overrides.get("state_dir") or local_root / ".fabriek-state")
        return cls(cfg=cfg, base=base, workspace=pod_root, sandbox=backend,
                   state_dir=state_dir, registry=registry, llm=llm,
                   secrets=secrets,
                   subject=overrides.get("entry") or run.get("repo_url"),
                   docs=overrides.get("docs") or {})

    def _initial_state(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "docs": self.docs,
            "doc_sources": {},
            "artifacts": {},
            "attempt": 0,
            "max_attempts": self.cfg.max_attempts,
            "notes": [],
            "failed": False,
            "failed_step": None,
            "resume_target": None,
            "outcome": None,
            "commit_allowed": True,
            "state_dir": str(self.state_dir),
            "tooling_paths": [],
            "step_verdicts": {},
            "failure_class": None,
            "mechanical_notes": [],
            "verified_state": {},
            "retry_target": None,
            "thread_id": "cluster",
            "brief_hashes": {},
            "brief_retries": {},
        }

    def run_step(self, spec: Any, env: dict[str, str] | None = None
                 ) -> EngineStepResult:
        from fabriek.engine.stages import (make_action_node, make_agent_node,
                                           make_brief_node, make_command_node)

        step = next((candidate for candidate in self.cfg.steps
                     if candidate.name == spec.name), None)
        if step is None:
            raise StepRunnerError(
                f"step {spec.name!r} is not in the pipeline the worker loaded")
        if step.kind == "agent":
            node = make_agent_node(self.runtime, step)
        elif step.kind == "brief":
            node = make_brief_node(self.runtime, step)
        elif step.kind == "command":
            node = make_command_node(self.runtime, step)
        else:
            node = make_action_node(self.runtime, step)

        state = self._initial_state()
        update = node(state) or {}
        merged = {**state, **update}
        failed = bool(update.get("failed"))
        decision = merged.get("step_verdicts", {}).get(step.name)
        gate_ok = (not failed) and (step.verdicts is None or decision == "pass")
        stdout = self._stdout(merged, step.name)
        gate_verdict = self._gate_verdict(step, decision)
        return EngineStepResult(
            exit_code=0 if gate_ok else 1, stdout=stdout, stderr="",
            engine_decided=True, gate_ok=gate_ok, gate_verdict=gate_verdict)

    @staticmethod
    def _stdout(state: dict[str, Any], step_name: str) -> str:
        artifacts = state.get("artifacts") or {}
        if step_name in artifacts:
            return str(artifacts[step_name])
        notes = state.get("mechanical_notes") or []
        return "\n".join(str(note) for note in notes[-1:])

    @staticmethod
    def _gate_verdict(step: Any, decision: str | None) -> str | None:
        if step.verdicts is None:
            return None
        if decision == "pass":
            return step.verdicts.pass_
        if decision == "fail":
            return step.verdicts.fail
        return None
