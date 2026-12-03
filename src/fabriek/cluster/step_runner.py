"""Drive one engine step inside a cluster worker (unit 6).

The worker owns the lifecycle and routing; this module owns the execution of a
single non-command step. It builds the same ``Runtime`` the local graph builds
(registry, extensions, LLM, resolved state dir) and calls the step's stage node,
so agent verdicts still travel on the ``record_verdict`` tool call, brief
coverage still runs, and action semantics match local mode. Command steps keep
the worker's direct pod path and do not come here.

The graph state persists between steps: a later agent reads the brief digest
and every earlier artifact from the same ``LoopState`` a local run would.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from fabriek.engine.isolation import Sandbox

STATE_FILE = "cluster-loop-state.json"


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
    decision: str | None = None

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
                 llms: dict[str, Any] | None = None,
                 secrets: dict[str, str] | None = None,
                 subject: str | None = None,
                 docs: dict[str, str] | None = None,
                 doc_sources: dict[str, str] | None = None):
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
        if llms is None:
            from fabriek.engine.graph import _build_profile_llms

            llms = _build_profile_llms(cfg)
        self.cfg = cfg
        self.base = base
        self.workspace = workspace
        self.sandbox = sandbox
        self.state_dir = state_dir
        self.registry = registry
        self.runtime = Runtime(
            cfg=cfg, registry=registry, llm=llm, llms=llms,
            agents_dir=base / cfg.agents_dir, state_dir=state_dir,
            workspace=workspace, sandbox=sandbox, secrets=dict(secrets or {}))
        self.subject = subject or cfg.name
        self.docs = dict(docs or {})
        self.doc_sources = dict(doc_sources or {})
        self.state_path = Path(state_dir) / STATE_FILE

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
        relative = overrides.get("pipeline_relpath")
        if (candidate is None or not candidate.is_file()) and relative:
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
        state_dir = Path(overrides.get("state_dir")
                         or local_root / ".fabriek-state")
        docs, sources = _resolve_clone_docs(cfg, base, local_root, overrides)
        return cls(cfg=cfg, base=base, workspace=pod_root, sandbox=backend,
                   state_dir=state_dir, registry=registry, llm=llm,
                   secrets=secrets,
                   subject=overrides.get("subject")
                   or overrides.get("entry") or run.get("repo_url"),
                   docs=docs, doc_sources=sources)

    def _initial_state(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "docs": self.docs,
            "doc_sources": self.doc_sources,
            "artifacts": {},
            "attempt": 1,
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

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.is_file():
            try:
                return json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return self._initial_state()
        return self._initial_state()

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, sort_keys=True),
                                   encoding="utf-8")

    def reset_steps(self, step_names: list[str]) -> None:
        """Retry reset: drop the named steps' artifacts and verdicts."""
        names = set(step_names)
        state = self._load_state()
        for key in ("artifacts", "step_verdicts", "verified_state",
                    "brief_hashes", "brief_retries"):
            bucket = state.get(key) or {}
            for name in list(bucket):
                if name in names:
                    bucket.pop(name, None)
        self._save_state(state)

    def run_step(self, spec: Any, env: dict[str, str] | None = None
                 ) -> EngineStepResult:
        from fabriek.engine.stages import (make_action_node, make_agent_node,
                                           make_brief_node, make_command_node)

        step = next((candidate for candidate in self.cfg.steps
                     if candidate.name == spec.name), None)
        if step is None:
            raise StepRunnerError(
                f"step {spec.name!r} is not in the pipeline the worker loaded")
        runtime = self._runtime_for(step)
        if step.kind == "agent":
            node = make_agent_node(runtime, step)
        elif step.kind == "brief":
            node = make_brief_node(runtime, step)
        elif step.kind == "command":
            node = make_command_node(runtime, step)
        else:
            node = make_action_node(runtime, step)

        state = self._load_state()
        update = node(state) or {}
        merged = {**state, **update}
        self._save_state(merged)
        failed = bool(update.get("failed"))
        decision = merged.get("step_verdicts", {}).get(step.name)
        # ``unverifiable`` advances like ``pass`` (the worker then honours a
        # declared on_unverifiable route); only an explicit ``fail`` gates.
        gate_ok = (not failed) and (
            step.verdicts is None or decision in ("pass", "unverifiable"))
        stdout = self._stdout(merged, step.name)
        gate_verdict = self._gate_verdict(step, decision)
        return EngineStepResult(
            exit_code=0 if gate_ok else 1, stdout=stdout, stderr="",
            engine_decided=True, gate_ok=gate_ok, gate_verdict=gate_verdict,
            decision=decision)

    def _runtime_for(self, step: Any) -> Any:
        """The runtime for one step: a named profile and effort override move
        model, endpoint, key, and effort together (matching local mode)."""
        from fabriek.engine.llm import build_llm

        llm = self.runtime.llm
        effective_cfg = (self.cfg.llms[step.llm]
                         if step.llm is not None else self.cfg.llm)
        if step.llm is not None:
            llm = self.runtime.llms.get(step.llm, llm)
        if step.reasoning_effort is not None:
            llm = build_llm(effective_cfg,
                            reasoning_effort=step.reasoning_effort)
        return replace(self.runtime, llm=llm)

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
        if decision == "unverifiable":
            return step.verdicts.unverifiable
        return None


def _resolve_clone_docs(cfg: Any, base: Path, local_root: Path,
                        overrides: dict[str, Any]
                        ) -> tuple[dict[str, str], dict[str, str]]:
    """Reconstruct the document inputs against the worker's clone.

    ``doc_paths`` are repo-relative (an absolute path is re-rooted under the
    clone); ``aidlc_unit`` rebuilds the AIDLC loader with
    ``docs_dir = local_root / "aidlc-docs"`` because the loader's default
    relative dir would resolve against the worker's CWD, not the clone.
    """
    import argparse

    from fabriek.engine.loaders import resolve_docs
    from fabriek.engine.registry import default_registry, load_extensions

    doc_paths = list(overrides.get("doc_paths") or ())
    aidlc_unit = overrides.get("aidlc_unit")
    if not doc_paths and not aidlc_unit:
        return {}, {}
    registry = default_registry()
    if cfg.extensions:
        load_extensions(cfg.extensions, registry,
                        extensions_dir=cfg.extensions_dir,
                        workspace=local_root)
        for loader in registry.document_loaders:
            if hasattr(loader, "docs_dir"):
                loader.docs_dir = local_root / "aidlc-docs"
    if aidlc_unit is not None:
        args = argparse.Namespace(aidlc_unit=aidlc_unit)
    elif doc_paths:
        # Select the plan loader explicitly; otherwise a defaultable loader
        # (the AIDLC extension) would autodetect an unrelated unit.
        args = argparse.Namespace(plan=_clone_doc_path(doc_paths[0],
                                                       local_root))
    else:
        return {}, {}
    # Fail loudly: a missing unit or additional_files entry must never become
    # an empty context (the repo's fail-fast rule, matching local mode).
    _loader, docs, _subject, sources = resolve_docs(cfg, base, registry, args)
    for raw in doc_paths:
        path = _clone_doc_path(raw, local_root)
        if not path.is_file():
            raise StepRunnerError(
                f"plan doc {raw!r} is not present in the worker clone "
                f"({path}); the submission carried a stale doc path")
        docs[path.name] = path.read_text(encoding="utf-8")
        sources[path.name] = str(path)
    return docs, sources


def _clone_doc_path(raw: str | Path, local_root: Path) -> Path:
    """Re-root a submitted doc path under the worker's clone.

    A repo-relative path joins the clone; an absolute path drops its anchor
    and joins the clone, because the submitter's filesystem does not exist in
    the worker pod.
    """
    path = Path(raw)
    if path.is_absolute():
        try:
            return local_root / path.relative_to(path.anchor)
        except ValueError:
            return local_root / path.name
    return local_root / path
