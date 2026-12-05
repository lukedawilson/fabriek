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
import os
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
    retry_target: str | None = None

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
                 doc_sources: dict[str, str] | None = None,
                 resumed: bool = False,
                 secret_resolver: Any | None = None,
                 clone_root: Path | None = None,
                 max_attempts: int | None = None,
                 egress_profile: str | None = None):
        from fabriek.engine.registry import default_registry, load_extensions
        from fabriek.engine.stages import Runtime

        registry = registry if registry is not None else default_registry()
        if cfg.extensions:
            load_extensions(cfg.extensions, registry,
                            extensions_dir=None,
                            workspace=workspace, cluster_only=True)
        if llm is None:
            from fabriek.engine.llm import build_llm

            llm = build_llm(cfg.llm, environ={},
                            secret_resolver=secret_resolver)
        if llms is None:
            from fabriek.engine.graph import _build_profile_llms

            llms = _build_profile_llms(
                cfg, environ={}, secret_resolver=secret_resolver)
        self.cfg = cfg
        self.base = base
        self.workspace = workspace
        self.sandbox = sandbox
        self.state_dir = state_dir
        self.registry = registry
        self.runtime = Runtime(
            cfg=cfg, registry=registry, llm=llm, llms=llms,
            agents_dir=base / cfg.agents_dir, state_dir=state_dir,
            workspace=workspace, sandbox=sandbox, secrets=dict(secrets or {}),
            clone_root=clone_root, egress_profile=egress_profile,
            secret_resolver=secret_resolver)
        self.subject = subject or cfg.name
        self.resumed = resumed
        self._max_attempts_override = max_attempts
        self.max_attempts = (max_attempts if max_attempts is not None
                             else cfg.max_attempts)
        self.secret_resolver = secret_resolver
        self.docs = dict(docs or {})
        self.doc_sources = dict(doc_sources or {})
        self.state_path = Path(state_dir) / STATE_FILE

    @classmethod
    def for_run(cls, run: dict[str, Any], *, backend: Sandbox,
                workspace: Path | None = None,
                llm: Any | None = None, registry: Any | None = None,
                secrets: dict[str, str] | None = None,
                resumed: bool = False,
                secret_resolver: Any | None = None,
                egress_profile: str | None = None) -> "EngineStepRunner":
        from fabriek.cluster.git_ops import run_workspace_dir
        from fabriek.core.config import load_config

        overrides = run.get("overrides") or {}
        # The exact current version predicate: a non-current row must fail
        # before any path derivation, secret resolution, or state load, never
        # silently resume under the new trust model.
        from .run_store import CURRENT_SUBMISSION_VERSION, is_current_run

        if not is_current_run(overrides):
            raise StepRunnerError(
                f"run {run.get('run_id')} is not a version-"
                f"{CURRENT_SUBMISSION_VERSION} submission "
                f"(got {overrides.get('submission_version')!r}); non-current "
                "runs are read-only history - preserve them and submit new "
                "work")
        for key in ("workspace", "state_dir", "pod_workspace",
                    "manage_namespace"):
            if key in overrides:
                raise StepRunnerError(
                    f"run {run.get('run_id')} carries a privileged {key!r} "
                    "override; cluster paths are derived by the worker and "
                    "never taken from a submission")
        run_id = str(run["run_id"])
        local_root = Path(
            workspace if workspace is not None
            else run_workspace_dir(run_id) / "repo").resolve()
        relative = overrides.get("pipeline_relpath")
        if not relative:
            raise StepRunnerError(
                f"run {run_id} carries no repo-relative pipeline_relpath")
        candidate = _contained_clone_path(relative, local_root)
        if not candidate.is_file():
            raise StepRunnerError(
                f"run {run_id} pipeline {relative!r} is not present at "
                f"{candidate}")
        cfg = load_config(candidate, clone_root=local_root)
        if cfg.companions or any(step.companions for step in cfg.steps):
            raise StepRunnerError(
                f"run {run_id} declares companions; cluster execution does "
                "not mount host companion directories - remove companions or "
                "run locally")
        base = candidate.parent
        agents_path = (base / cfg.agents_dir).resolve()
        try:
            agents_path.relative_to(local_root)
        except ValueError as exc:
            raise StepRunnerError(
                f"run {run_id} agents_dir {cfg.agents_dir!r} escapes the "
                f"worker clone {local_root}") from exc
        # The worker reads agent files and the pipeline from its local clone;
        # the engine's workspace is the pod's PVC mount.
        pod_root = Path("/workspace")
        state_dir = local_root.parent / "state"
        docs, sources, loader_subject = _resolve_clone_docs(
            cfg, base, local_root, overrides)
        subject = (loader_subject or overrides.get("entry")
                   or run.get("repo_url"))
        raw_budget = overrides.get("max_attempts")
        max_attempts = int(raw_budget) if raw_budget is not None else None
        if egress_profile is None:
            from .workers import run_egress_profile

            egress_profile = run_egress_profile(overrides)
        return cls(cfg=cfg, base=base, workspace=pod_root, sandbox=backend,
                   state_dir=state_dir, registry=registry, llm=llm,
                   secrets=secrets, subject=subject, docs=docs,
                   doc_sources=sources, resumed=resumed,
                   secret_resolver=secret_resolver, clone_root=local_root,
                   max_attempts=max_attempts, egress_profile=egress_profile)

    def _initial_state(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "docs": self.docs,
            "doc_sources": self.doc_sources,
            "artifacts": {},
            "attempt": 1,
            "max_attempts": self.max_attempts,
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

    def _load_state(self, *, initial_allowed: bool = True) -> dict[str, Any]:
        if self.state_path.is_file():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise StepRunnerError(
                    f"run state file {self.state_path} is unreadable or "
                    f"invalid: {exc}") from exc
            if not isinstance(data, dict):
                raise StepRunnerError(
                    f"run state file {self.state_path} is not a JSON object")
            if self._max_attempts_override is not None:
                # Reapply a CLI --max-attempts override to resumed state, the
                # same way local graph resume updates the persisted budget.
                data["max_attempts"] = self.max_attempts
            return data
        if initial_allowed and not self.resumed:
            return self._initial_state()
        raise StepRunnerError(
            f"run state file {self.state_path} is missing for a resumed run; "
            "refusing to start fresh under the store's passed steps")

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def reset_steps(self, step_names: list[str]) -> None:
        """Retry reset: drop the named steps' artifacts and verdicts."""
        names = set(step_names)
        state = self._load_state(initial_allowed=True)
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

        from fabriek.engine.graph import merge_loop_state

        state = self._load_state(initial_allowed=True)
        update = node(state) or {}
        merged = merge_loop_state(state, update)
        self._save_state(merged)
        failed = bool(merged.get("failed"))
        retry_target = update.get("retry_target")
        decision = merged.get("step_verdicts", {}).get(step.name)
        # A step passes only when it did not fail, requested no retry, its
        # decision is not ``fail``, and (when verdicts are configured) the
        # decision is ``pass`` or ``unverifiable``. An action failure with no
        # verdict config and a brief/capture retry with no decision both fail.
        gate_ok = (not failed) and retry_target is None and decision != "fail"
        if step.verdicts is not None:
            gate_ok = gate_ok and decision in ("pass", "unverifiable")
        stdout = self._stdout(merged, step.name)
        gate_verdict = self._gate_verdict(step, decision)
        return EngineStepResult(
            exit_code=0 if gate_ok else 1, stdout=stdout, stderr="",
            engine_decided=True, gate_ok=gate_ok, gate_verdict=gate_verdict,
            decision=decision, retry_target=retry_target)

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
                            reasoning_effort=step.reasoning_effort,
                            environ={},
                            secret_resolver=self.secret_resolver)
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


def _contained_clone_path(raw: str | Path, root: Path) -> Path:
    """Resolve ``raw`` under ``root`` and require the target stays inside it.

    An absolute submitted path is refused: the submitter's filesystem does not
    exist in the worker. A lexical ``..`` is allowed only when the resolved
    target remains inside the clone (the dogfood ``../README.md`` include).
    """
    path = Path(raw)
    if path.is_absolute():
        raise StepRunnerError(
            f"submitted path {raw!r} is absolute; cluster paths are "
            "repo-relative")
    root = root.resolve()
    candidate = (root / path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise StepRunnerError(
            f"submitted path {raw!r} escapes the worker clone {root}") from exc
    return candidate


def _contained_relative_to(raw: str | Path, base: Path, root: Path, *,
                            label: str) -> Path:
    """Resolve ``base / raw`` and require the target stays inside ``root``.

    Used for pipeline-relative reads such as ``additional_files``: the
    dogfood ``../README.md`` sits above the pipeline file but inside the
    clone, while an absolute or escaping value is refused.
    """
    path = Path(raw)
    if path.is_absolute():
        raise StepRunnerError(
            f"{label} {raw!r} is absolute; cluster paths are repo-relative")
    candidate = (base / path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise StepRunnerError(
            f"{label} {raw!r} escapes the worker clone {root}") from exc
    return candidate


def _resolve_clone_docs(cfg: Any, base: Path, local_root: Path,
                        overrides: dict[str, Any]
                        ) -> tuple[dict[str, str], dict[str, str],
                                   str | None]:
    """Reconstruct the document inputs against the worker's clone.

    ``doc_paths`` are contained under the clone (an absolute or escaping path
    is refused); ``aidlc_unit`` rebuilds the AIDLC loader with
    ``docs_dir = local_root / "aidlc-docs"`` because the loader's default
    relative dir would resolve against the worker's CWD, not the clone. The
    loader-resolved subject is returned so a fanout entry keeps its plan/unit
    subject instead of falling back to ``cfg.name``.
    """
    import argparse

    from fabriek.engine.loaders import resolve_docs
    from fabriek.engine.registry import default_registry, load_extensions

    for rel in cfg.additional_files:
        _contained_relative_to(rel, base, local_root,
                               label="additional_files entry")
    doc_paths = list(overrides.get("doc_paths") or ())
    aidlc_unit = overrides.get("aidlc_unit")
    registry = default_registry()
    if cfg.extensions:
        load_extensions(cfg.extensions, registry,
                        extensions_dir=None,
                        workspace=local_root, cluster_only=True)
        for loader in registry.document_loaders:
            if hasattr(loader, "docs_dir"):
                loader.docs_dir = local_root / "aidlc-docs"
                loader.containment_root = local_root
    if aidlc_unit is not None:
        if "/" in str(aidlc_unit) or str(aidlc_unit) in (".", ".."):
            raise StepRunnerError(
                f"aidlc_unit {aidlc_unit!r} must be a single path component")
        args = argparse.Namespace(aidlc_unit=aidlc_unit)
    elif doc_paths:
        # Select the plan loader explicitly; otherwise a defaultable loader
        # (the AIDLC extension) would autodetect an unrelated unit.
        first = _contained_clone_path(doc_paths[0], local_root)
        args = argparse.Namespace(plan=first)
    else:
        # Additional-files-only pipeline: run no document loader (a
        # defaultable loader would autodetect from the worker CWD), but still
        # reach resolve_docs so additional_files load and a missing file fails.
        registry.document_loaders = [
            loader for loader in registry.document_loaders
            if not getattr(loader, "defaultable", False)]
        args = argparse.Namespace()
    _loader, docs, subject, sources = resolve_docs(cfg, base, registry, args)
    for raw in doc_paths:
        path = _contained_clone_path(raw, local_root)
        if not path.is_file():
            raise StepRunnerError(
                f"plan doc {raw!r} is not present in the worker clone "
                f"({path}); the submission carried a stale doc path")
        docs[path.name] = path.read_text(encoding="utf-8")
        sources[path.name] = str(path)
    return docs, sources, subject
