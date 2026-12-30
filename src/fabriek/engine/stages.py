"""Stage nodes, routers, and the run_agent port.

The consumer loop's hardcoded stages become per-step closures built from the
pipeline config; the fixed policies stay here, not in config:

- per-attempt hygiene: every declared artifact/produces file + last-error.md
  is deleted at attempt start, so stale files can't be misread
- capture-first feedback: the pipeline captures each agent's final response
  and writes the artifact itself - agents no longer file their own reports
- verdict-first truncation: a clear verdict stands even if the run was cut
  short before the agent formally finished
- empty response / unclear verdict → implicit, attempt-bounded retry with the
  captured text surfaced into notes (never routable - policy, not config)
- notes accumulate across attempts into the next attempt's context
- command steps are mechanical: the exit code is the verdict (0 ⇒ pass,
  anything else ⇒ fail), a timeout kills the whole process group, and the
  output tail rides into the retry note - "unclear" is impossible
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from langgraph.graph import END
from openhands.sdk import Conversation

from .agent_error_guide import guide_section
from .agents import (BRIEF_AGENT_NAME, load_agent, load_brief_agent,
                      register_sandbox_terminal)
from .brief_coverage import extract_anchors, missing_anchors
from .brief_prompt import BRIEF_PROMPT_VERSION
from fabriek.core.execution.companions import CompanionSet, companion_prompt_section
from .completion import classify_completion, completion_evidence
from fabriek.core.config import (DEFAULT_VERDICT_RETRIES, TERMINALS,
                                 PipelineConfig, Route, StepConfig,
                                 route_target)
from fabriek.core.failure import FailureClass
from fabriek.core.paths import _has_wildcards
from fabriek.core.orchestration import outcome_from_update
from fabriek.core.run import Run, StepOutcome
from .deps import extension_message, parse_missing_dependencies, policy_injection
from fabriek.core.execution.egress_policy import assemble_egress_policy
from .forbidden import resolve_forbidden_rules
from fabriek.core.execution.boundary import (SandboxError, SandboxExecutionRequest, command_argv,
                        resolve_sandbox_env)
from .compose import execute_sandbox_request, provision_sandbox
from .llm import build_llm
from fabriek.core.execution.mounts import resolve_mount_set
from .outputs import CapturedOutput
from .secrets import redact_values, step_secret_env
from fabriek.core.verdict import (RECORD_VERDICT_TOOL, Verdict,
                                           VerdictChannelError)
from fabriek.core.execution.proc import (child_env, host_shell_execution, kill_process_tree,
                   needs_shell, split_command)
from .registry import Registry
from .visualizer import NoRuleVisualizer

if TYPE_CHECKING:
    from openhands.sdk import LLM

    from fabriek.core.execution.boundary import Sandbox

DEFAULT_MAX_ITERATIONS = 500
DEFAULT_COMMAND_TIMEOUT = 600.0  # seconds - a pytest-class suite budget
LAST_ERROR = "last-error.md"
COVERAGE_RETRY_CAP = 3  # per-run brief coverage re-runs before the run fails (041)
ARTIFACT_CONTEXT_CAP = 24_000  # chars per artifact injected into a step's context
CUSTOM_PROMPT_HEADING = "Run-specific instructions"


def custom_prompt_section(text: str) -> str:
    """The per-step ``custom_prompt`` section (040): appended verbatim, no
    rewording, under a fixed heading."""
    return f"## {CUSTOM_PROMPT_HEADING}\n\n{text}"


class _TurnPauseController:
    """Turn-level pause callback: pause the SDK run loop after every
    agent-sourced event so the caller can drive one turn at a time. The
    finalize nudge (035) reuses this hook."""

    def __init__(self) -> None:
        self.conversation = None

    def attach(self, conversation) -> None:
        self.conversation = conversation

    def on_event(self, event) -> None:
        if self.conversation is None:
            return
        if getattr(event, "source", None) == "agent":
            from openhands.sdk.conversation.state import (
                ConversationExecutionStatus,
            )
            self.conversation.state.execution_status = (
                ConversationExecutionStatus.PAUSED
            )


class _FinalizeNudgeController(_TurnPauseController):
    """Finalize nudge (035): template text, never step-named. The turn loop
    asks for the message when the conversation reaches the configured index;
    ``nudged`` guards against re-injection on a same-turn retry."""

    _TEMPLATE = "{n} turns remain: produce your final response now"

    def __init__(self, turns: int) -> None:
        super().__init__()
        self.turns = turns
        self.nudged = False

    def message(self) -> str:
        return self._TEMPLATE.format(n=self.turns)


@dataclass
class Runtime:
    """Everything stage nodes need that isn't in LoopState: pipeline config,
    extension registry, the shared LLM, and resolved (absolute) paths."""
    cfg: PipelineConfig
    registry: Registry
    llm: "LLM"
    agents_dir: Path
    state_dir: Path
    workspace: Path
    # 054 (D7): named-profile LLMs built eagerly at run start, keyed by the
    # `llms:` profile name. `llm` above remains the default (`llm:` block).
    llms: dict[str, "LLM"] = field(default_factory=dict)
    sandbox: Sandbox | None = None
    # unit-5: the .git-free export root sandboxed steps run in (BR-2); None =
    # the real workspace (no export materialised - fake/legacy paths).
    sandbox_cwd: Path | None = None
    secrets: dict[str, str] = field(default_factory=dict)
    # 036 lane boundary (v1): the active unit's engine-allowlist.yaml paths;
    # None = unrestricted (no allowlist file).
    engine_allowlist: list[str] | None = None
    # 076: the run's resolved read-only sibling checkouts; steps opt in by
    # name via `StepConfig.companions`.
    companions: CompanionSet = field(default_factory=CompanionSet)
    # unit-7: the one live run aggregate owned by _run_pipeline. Stage nodes
    # record their attempts here at the same boundary as backend execution.
    run: Run | None = None
    # plan 091: the live backend's pre-action workspace export. Called before
    # a host-side built-in marked workspace-reading; None = no live backend.
    before_host_action: Callable[[], None] | None = None
    _attempt_backend_result: object | None = field(default=None, repr=False)

    def run_agent(self, agent_name: str, message: str,
                  max_iterations: int = DEFAULT_MAX_ITERATIONS,
                  step: StepConfig | None = None) -> AgentResult:
        """Run one agent stage. The agent file's body is delivered as a system
        message suffix (AgentContext); the user turn carries only the task.
        Any failure - setup or run - is reported to <state_dir>/last-error.md.

        For steps declaring outputs (produces/artifact), the final response is
        captured from conv.state.events (before conv.close()) and written by the
        pipeline to the declared artifact path - the agent never files its own
        report."""
        conv = None
        try:
            from openhands.sdk.conversation.state import ConversationExecutionStatus

            finalize_controller = None
            if step is not None and step.finalize_nudge_turns is not None:
                finalize_controller = _FinalizeNudgeController(
                    step.finalize_nudge_turns)

            if self.sandbox is not None:
                if step is not None:
                    (cwd, mount_set, egress_policy,
                     companions) = _step_sandbox(self, step)
                else:
                    (cwd, mount_set, egress_policy,
                     companions) = (self.workspace, None, None, CompanionSet())
                forbidden_commands = (
                    resolve_forbidden_rules(step.forbidden_commands)
                    if step is not None else None)
                allowlist = (
                    tuple(self.engine_allowlist)
                    if self.engine_allowlist is not None else None)
                register_sandbox_terminal(
                    self.sandbox,
                    env=step.env if step is not None else None,
                    workspace=str(cwd),
                    pipeline=self.cfg.name,
                    step=step.name if step is not None else None,
                    network=step.network if step is not None else False,
                    mount_set=mount_set,
                    egress_policy=egress_policy,
                    companions=companions,
                    terminal_timeout=(step.terminal_timeout
                                      if step is not None else None),
                    secrets=(step_secret_env(self.cfg, step, self.secrets)
                             if step is not None else None),
                    forbidden_commands=forbidden_commands,
                    allowlist=allowlist)
            # 054 (D6/D7): a named profile selects the whole config (model,
            # endpoint, key, effort default move together); the step's own
            # reasoning_effort then overrides the effective profile's value.
            llm = self.llm
            if step is not None:
                effective_cfg = (self.cfg.llms[step.llm]
                                 if step.llm is not None else self.cfg.llm)
                if step.llm is not None:
                    llm = self.llms.get(step.llm, self.llm)
                if step.reasoning_effort is not None:
                    llm = build_llm(effective_cfg,
                                    reasoning_effort=step.reasoning_effort)
            if step is not None and step.kind == "brief":
                agent = load_brief_agent(
                    agent_name, step.brief_inputs.sections, llm)
            else:
                required = ((RECORD_VERDICT_TOOL,)
                            if step is not None and step.verdicts is not None
                            else ())
                agent = load_agent(self.agents_dir, agent_name, llm,
                                   required_tools=required)
            callbacks = []
            if finalize_controller is not None:
                callbacks.append(finalize_controller.on_event)
            conv = Conversation(agent=agent, workspace=str(self.workspace),
                                max_iteration_per_run=max_iterations,
                                callbacks=callbacks or None,
                                visualizer=NoRuleVisualizer)
            if finalize_controller is not None:
                finalize_controller.attach(conv)
            conv.send_message(message)
            if finalize_controller is not None:
                self._run_finalize_loop(conv, max_iterations,
                                        finalize_controller)
            else:
                conv.run()

            # 030, D1/D2: a sticky infra failure must fail the run with no
            # retry - check before any capture/verdict path would schedule an
            # unclear-retry. The existing except turns this into ok=False.
            if self.sandbox is not None and self.sandbox.infra_error is not None:
                raise self.sandbox.infra_error

            events = list(getattr(conv.state, "events", []))
            truncated = conv.state.execution_status != ConversationExecutionStatus.FINISHED
            failure_class = (classify_completion(events, finished=not truncated)
                             if step is not None and step.agent is not None
                             else None)
            failure_evidence = (completion_evidence(events)
                                if failure_class is not None else None)
            verdict_value = None
            verdict_error = None
            if step is not None and step.verdicts is not None:
                parsed = Verdict.from_events(events, verdict_map(step))
                if parsed.is_ok():
                    verdict_value = parsed.unwrap().value
                else:
                    verdict_error = parsed.error

            if step is not None and (step.artifact is not None or step.produces):
                artifact = step.artifact if step.artifact is not None else step.produces[0]
                captured = CapturedOutput.from_agent_result(
                    conv, artifact, self.state_dir,
                    redactions=tuple(self.secrets.values()))
                if captured.is_err():
                    return AgentResult(ok=True, truncated=truncated,
                                       capture_error=captured.error.value,
                                       failure_class=failure_class,
                                       failure_evidence=failure_evidence,
                                       verdict=verdict_value,
                                       verdict_error=verdict_error)
                write_result = captured.unwrap().write()
                if write_result.is_err():
                    raise RuntimeError(
                        f"captured output write failed: {write_result.error.value}")
                return AgentResult(ok=True, truncated=truncated,
                                   response=captured.unwrap().raw_text,
                                   failure_class=failure_class,
                                   failure_evidence=failure_evidence,
                                   verdict=verdict_value,
                                   verdict_error=verdict_error)
            return AgentResult(ok=True, truncated=truncated,
                               failure_class=failure_class,
                               failure_evidence=failure_evidence,
                               verdict=verdict_value,
                               verdict_error=verdict_error)
        except Exception:
            err = redact_values(traceback.format_exc(), self.secrets.values())
            print(err[-4000:], file=sys.stderr, flush=True)
            self.state_dir.mkdir(parents=True, exist_ok=True)
            error_path = self.state_dir / LAST_ERROR
            error_path.write_text(
                f"# Agent run failed\n\n```\n{err[-4000:]}\n```",
                encoding="utf-8")
            print(f"Agent run failed - error details written to {error_path}", flush=True)
            return AgentResult(ok=False, truncated=False)
        finally:
            if conv is not None:
                conv.close()

    def _run_finalize_loop(self, conv,
                           max_iterations: int,
                           finalize_controller: _FinalizeNudgeController | None = None) -> None:
        """Drive one turn at a time so turn-level hooks can inject their
        nudges and enforce budgets. A controller's callback pauses the SDK
        run loop after every agent-sourced event, so each ``conv.run()`` here
        advances exactly one agent turn."""
        from openhands.sdk.conversation.state import ConversationExecutionStatus

        turns = 0
        nudge_at = (max_iterations - finalize_controller.turns
                    if finalize_controller is not None else None)
        while True:
            conv.run()
            status = conv.state.execution_status
            if status in (ConversationExecutionStatus.FINISHED,
                          ConversationExecutionStatus.STUCK,
                          ConversationExecutionStatus.ERROR):
                break

            turns += 1
            if turns >= max_iterations:
                conv.state.execution_status = ConversationExecutionStatus.ERROR
                break

            if (finalize_controller is not None and turns == nudge_at
                    and not finalize_controller.nudged):
                conv.send_message(finalize_controller.message())
                finalize_controller.nudged = True
                continue


def prompt_dir(runtime: Runtime) -> str:
    """state_dir as agents must address it. Agents resolve prompt paths
    against their workspace, so a bare `state_dir.name` only reaches the real
    state_dir when the pipeline file sits at the workspace root - the consumer runs
    fabriek/pipeline.yaml from the repo root, where `.pr` and
    `fabriek/.pr` diverge. Workspace-relative when under the workspace,
    the absolute path when outside it."""
    try:
        return runtime.state_dir.relative_to(runtime.workspace).as_posix()
    except ValueError:
        return runtime.state_dir.as_posix()


def _step_sandbox(runtime: Runtime, step: StepConfig):
    """Resolve a step's sandbox execution context (unit-5, 076): the cwd
    inside the export (or the workspace when no export exists), the resolved
    mount set (BR-1), egress policy (BR-5/BR-8), and the step's opted-in
    companions. Pure resolution - no I/O."""
    cwd = runtime.sandbox_cwd or runtime.workspace
    mount_set = resolve_mount_set(step.mounts)
    egress_policy = assemble_egress_policy(step.egress)
    companions = runtime.companions.for_step(step.companions)
    return cwd, mount_set, egress_policy, companions


def _provision_step(runtime: Runtime, step: StepConfig) -> None:
    """Run the step's setup hook at the step boundary (052), fresh, in the
    provision container, targeting the export. No-op when there is no sandbox
    or no setup. A setup failure raises SandboxError (AE-SBX-009) - the caller
    turns it into a loud halt, never an on_fail verdict."""
    if runtime.sandbox is None or step.setup is None:
        return
    if step.kind not in ("agent", "command"):
        return
    runtime_root = runtime.sandbox_cwd or runtime.workspace
    provision_sandbox(
        runtime.sandbox, step.setup,
        resolve_sandbox_env(step.env, export_root=str(runtime_root)))


@dataclass
class AgentResult:
    """Outcome of a single agent stage run.

    ok=False only on unhandled exceptions. truncated=True when the run ended
    without the agent reaching FINISHED - the turn cap (ERROR) or the SDK's
    stuck detector (STUCK) both land here. response carries the captured final
    agent message (capture-applying steps only); capture_error is set when the
    agent finished but produced no final response ("empty_response").
    failure_class names a structural completion failure (unit-11); verdict and
    verdict_error carry the structured record_verdict channel."""
    ok: bool = False
    truncated: bool = False
    response: str | None = None
    capture_error: str | None = None
    failure_class: FailureClass | None = None
    failure_evidence: str | None = None
    verdict: str | None = None
    verdict_error: VerdictChannelError | None = None


@dataclass
class CommandExecution:
    """One command/action execution: output plus the single backend result."""

    exit_code: int | None
    output: str
    timed_out: bool
    backend_result: object | None = None


def _recorded_node(runtime: Runtime, step: StepConfig, node):
    """Wrap one stage node so every return and failure path records exactly
    one attempt on the live run aggregate."""
    def wrapped(state: dict) -> dict:
        run = getattr(runtime, "run", None)
        attempt = None
        if run is not None:
            is_replay = step.name in (state.get("resume_prefix") or [])
            attempt = run.begin_step(step.name, is_replay=is_replay)
        runtime._attempt_backend_result = None
        try:
            update = node(state) or {}
        except BaseException as exc:
            if attempt is not None:
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    attempt.cancel(str(exc) or "interrupted")
                else:
                    attempt.complete(
                        runtime._attempt_backend_result, StepOutcome.FAILED,
                        failure_class=type(exc).__name__)
                run.record_step_result(attempt)
            raise
        if attempt is not None:
            outcome, failure_class, artifact = outcome_from_update(
                step.name, update)
            attempt.complete(
                runtime._attempt_backend_result, outcome,
                failure_class=failure_class,
                verified_facts=update.get("verified_state") or {},
                artifact=artifact)
            run.record_step_result(attempt)
            update = {**update,
                      "step_attempts": [attempt.to_record().to_dict()]}
        return update
    return wrapped


def _run_command(command: str, workspace: Path, timeout: float,
                 env: dict[str, str] | None = None,
                 sandbox: Sandbox | None = None,
                 pipeline: str | None = None,
                 step: str | None = None,
                 network: bool = False,
                 mount_set=None,
                 egress_policy=None,
                 companions=None,
                 cwd: Path | None = None,
                 allowlist: tuple[str, ...] | None = None) -> CommandExecution:
    """Run a command step in the workspace, capturing combined stdout/stderr.

    With a ``Sandbox`` the command routes through the isolation boundary: git
    guard (inside ``Sandbox.run``) → ``SandboxExecutionRequest`` (carrying the
    resolved mount set + egress policy, unit-5) → exec. Without one the unit-2
    host-subprocess path runs unchanged (backward compatible): no shell
    metacharacters → argv-style (``shell=False``); metacharacters →
    ``shell=True``; both under the scrubbed ``child_env`` (BR-4).

    Returns a ``CommandExecution``. ``exit_code`` is None when the command
    exceeded ``timeout`` (SIGKILLed host-side, or the container's
    ``timeout(1)`` exit 124)."""
    if sandbox is not None:
        request = SandboxExecutionRequest(
            argv=command_argv(command), cwd=str(cwd or workspace), env=env or {},
            timeout=timeout, pipeline=pipeline, step=step, network=network,
            mount_set=mount_set, egress_policy=egress_policy,
            companions=companions, allowlist=allowlist)
        result = execute_sandbox_request(sandbox, request)
        return CommandExecution(
            exit_code=result.exit_code,
            output=result.stdout + result.stderr,
            timed_out=result.timed_out,
            backend_result=result)
    if needs_shell(command):
        argv, shell = host_shell_execution(command)
    else:
        argv = split_command(command)
        shell = False
    proc = subprocess.Popen(
        argv, cwd=workspace, shell=shell, env=env, start_new_session=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        out, _ = proc.communicate(timeout=timeout)
        text = out.decode("utf-8", "replace")
        from fabriek.core.backend import BackendResult
        return CommandExecution(
            exit_code=proc.returncode, output=text, timed_out=False,
            backend_result=BackendResult(
                exit_code=proc.returncode, stdout=text, backend_name="host"))
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        out, _ = proc.communicate()
        text = out.decode("utf-8", "replace")
        from fabriek.core.backend import BackendResult
        return CommandExecution(
            exit_code=None, output=text, timed_out=True,
            backend_result=BackendResult(
                exit_code=None, stdout=text, timed_out=True,
                backend_name="host"))


def _artifact_file(runtime: Runtime, step_name: str) -> str | None:
    """The declared artifact/produces filename a step writes, keyed by step
    name - the artifacts dict only carries step name -> captured text."""
    for step in runtime.cfg.steps:
        if step.name == step_name:
            if step.artifact is not None:
                return step.artifact
            if step.produces:
                return step.produces[0]
            return None
    return None


def build_context(runtime: Runtime, docs: dict[str, str], subject: str,
                  notes: list[str] | None = None,
                  artifacts: dict[str, str] | None = None,
                  custom_prompt: str | None = None,
                  verified: dict[str, str] | None = None,
                  mechanical_notes: list[str] | None = None,
                  companions: CompanionSet | None = None) -> str:
    """Assemble the attempt's shared message: the always-on agent-facing error
    guide (034), subject, doc bundle, the run-specific instructions appended
    from the step's ``custom_prompt`` (040), the canonical dependency-policy
    paragraph (021), the expected-output-paths section generated from step
    defs (a prompt merely naming files lets agents skip them), accumulated
    stage artifacts as *claims* (027), and previous-attempt notes.

    Unit-11 (FR-11.3) splits the injected material: agent prose is labelled
    as an unverified claim, engine-captured command/action output rides in its
    own mechanical section (process fact, never an agent claim), and only
    engine-verified facts (command exit codes, brief coverage, commit outcome)
    appear in the verified section. Nothing in the claims section is ever
    routed on. The mechanical heading binds every failure it carries as a
    required fix: command gates (test, restore) never write the notes channel,
    so without that binding a retried dev agent has no required-fix trigger
    (plan 065)."""
    parts = [f"You are working on {subject}.\n", guide_section()]
    for name, content in docs.items():
        parts.append(f"## {name}\n\n{content}")
    companion_section = companion_prompt_section(companions)
    if companion_section:
        parts.append(companion_section)
    if custom_prompt:
        parts.append(custom_prompt_section(custom_prompt))
    claims: list[str] = []
    if artifacts:
        for step_name, content in artifacts.items():
            capped = content[:ARTIFACT_CONTEXT_CAP]
            if len(content) > ARTIFACT_CONTEXT_CAP:
                filename = _artifact_file(runtime, step_name)
                path = (f"{prompt_dir(runtime)}/{filename}" if filename
                        else prompt_dir(runtime))
                capped += (f"\n\n[... content truncated - full text at "
                           f"`{path}`]")
            claims.append(f"### {step_name}\n\n{capped}")
    if notes:
        claims.append("### Previous attempt feedback\n\n" + "\n\n".join(notes))
    if claims:
        parts.append("## Stage artifacts (each agent's own claims, not verified)")
        parts.extend(claims)
    if mechanical_notes:
        parts.append("## Mechanical gate output "
                     "(pipeline-captured process output, not agent claims; "
                     "each failure here is a required fix)")
        parts.extend(mechanical_notes)
    verified_lines = [f"- {name}: {fact}" for name, fact in (verified or {}).items()]
    parts.append(
        "## Verified state (mechanically checked by the pipeline)\n\n"
        + ("\n".join(verified_lines) if verified_lines else "- none yet"))
    parts.append("## Dependency policy\n\n" + policy_injection(runtime.cfg))
    lines = []
    for step in runtime.cfg.steps:
        if step.kind not in ("agent", "brief"):
            continue
        for produced in step.produces:
            lines.append(f"{step.name} agent writes: `{prompt_dir(runtime)}/{produced}`")
        if step.artifact is not None:
            lines.append(f"{step.name} agent writes: `{prompt_dir(runtime)}/{step.artifact}`")
    if lines:
        parts.append("## Expected output paths\n\n" + "\n".join(lines))
    return "\n\n".join(parts)


def declared_artifacts(cfg: PipelineConfig) -> list[str]:
    files = []
    for step in cfg.steps:
        files.extend(step.produces)
        if step.artifact is not None:
            files.append(step.artifact)
    return files


def run_scoped_artifacts(cfg: PipelineConfig) -> list[str]:
    """Artifacts that live for the whole run, not one attempt (033).

    A ``brief_inputs:`` step is the documented pattern: its digest is
    created once at run start and reused by every attempt, so its declared
    outputs are exempt from per-attempt hygiene."""
    files = []
    for step in cfg.steps:
        if step.kind != "brief":
            continue
        files.extend(step.produces)
        if step.artifact is not None:
            files.append(step.artifact)
    return files


def clear_attempt_artifacts(runtime: Runtime, *,
                            exempt_run_scoped: bool = True) -> None:
    """Per-attempt hygiene (fixed policy): delete every declared
    artifact/produces file + last-error.md so stale files from earlier
    attempts or runs can't be mistaken for this attempt's output.

    Run-scoped artifacts (033) survive attempt starts and are deleted at run
    start instead - pass ``exempt_run_scoped=False`` for that run-start sweep.
    """
    keep = set(run_scoped_artifacts(runtime.cfg)) if exempt_run_scoped else set()
    for name in [*declared_artifacts(runtime.cfg), LAST_ERROR]:
        if name in keep:
            continue
        (runtime.state_dir / name).unlink(missing_ok=True)


def _resolve_include_spec(workspace: Path, spec: str) -> list[Path]:
    """Resolve one ``brief_inputs.include`` entry to files, sorted by their
    workspace-relative posix path. Literal entries must name an existing file;
    wildcard entries must match at least one file (no silent fallback)."""
    if _has_wildcards(spec):
        matches = sorted(
            (p for p in workspace.glob(spec) if p.is_file()),
            key=lambda p: p.relative_to(workspace).as_posix())
    else:
        path = workspace / spec
        if not path.is_file():
            raise FileNotFoundError(
                f"brief_inputs include entry not found: {spec}")
        matches = [path]
    if not matches:
        raise FileNotFoundError(
            f"brief_inputs include entry matched no files: {spec}")
    return matches


def resolve_brief_inputs(runtime: Runtime, step: StepConfig
                         ) -> tuple[dict[str, str], list[str]]:
    """Resolve ``brief_inputs.include`` against the workspace into
    ``{workspace-relative-path: content}`` and return the env-facts list."""
    if step.brief_inputs is None:
        return {}, []
    included: dict[str, str] = {}
    for spec in step.brief_inputs.include:
        for path in _resolve_include_spec(runtime.workspace, spec):
            key = path.relative_to(runtime.workspace).as_posix()
            included.setdefault(key, path.read_text(encoding="utf-8"))
    return included, list(step.brief_inputs.env_facts)


def _brief_anchors(runtime: Runtime, step: StepConfig) -> list[str]:
    """The mechanical anchor set for a brief step (041), derived from the
    resolved ``brief_inputs.include`` files only - plan docs reach dev/review
    verbatim through the loader channel, so their sections need no anchor
    enforcement. Duplicate headings across files merge into one anchor."""
    included, _ = resolve_brief_inputs(runtime, step)
    anchors: list[str] = []
    for content in included.values():
        anchors.extend(extract_anchors(content))
    return list(dict.fromkeys(anchors))


def _coverage_note_text(missing: list[str]) -> str:
    """The missing-items list for the ``## Coverage retry`` section (041)."""
    return "\n".join(f"- {item}" for item in missing)


def validate_brief_inputs(workspace: Path, step: StepConfig) -> None:
    """Fail fast on ``brief_inputs.include`` entries that name no files (033).

    The no-silent-fallback rule demands these surface at load/--dry-run time,
    not on the brief step's first run."""
    if step.brief_inputs is None:
        return
    for spec in step.brief_inputs.include:
        _resolve_include_spec(workspace, spec)


def _resolved_loader_docs(docs: dict[str, str] | None,
                          doc_sources: dict[str, str] | None) -> dict[str, str]:
    """The loader/`additional_files` docs for the brief hash and message.

    When source paths are known (033 D4), re-read them from disk so a
    mid-run edit to the unit plan or an additional file changes the hash -
    the run-start snapshot alone would miss it. Doc keys without a tracked
    source keep their snapshot content (third-party loaders)."""
    if not doc_sources:
        return dict(docs or {})
    resolved = dict(docs or {})
    for name, source in doc_sources.items():
        resolved[name] = Path(source).read_text(encoding="utf-8")
    return resolved


def _brief_sections(runtime: Runtime, step: StepConfig,
                    docs: dict[str, str] | None,
                    doc_sources: dict[str, str] | None = None
                    ) -> tuple[dict[str, str], list[str]]:
    """The brief's full resolved input set: the loader docs (unit plan,
    additional_files) re-read from disk where their sources are known, merged
    with the closed include-file set, plus the env-facts list. Duplicate
    names are de-duplicated; the loader doc already carries that input, so
    the include copy is not repeated."""
    sections: dict[str, str] = {}
    for name, content in _resolved_loader_docs(docs, doc_sources).items():
        sections.setdefault(name, content)
    included, env_facts = resolve_brief_inputs(runtime, step)
    for name, content in included.items():
        sections.setdefault(name, content)
    return sections, env_facts


def brief_inputs_hash(runtime: Runtime, step: StepConfig,
                      docs: dict[str, str] | None = None,
                      doc_sources: dict[str, str] | None = None) -> str:
    """Hash the resolved brief inputs (033): loader docs + include-file
    contents + env facts. Used by the regeneration gate - a change re-runs the
    brief step, otherwise the existing digest is reused without an LLM call."""
    sections, env_facts = _brief_sections(runtime, step, docs, doc_sources)
    digest = hashlib.sha256()
    # 046, D6: the embedded prompt version and the configured section headings
    # join the hash, so an engine upgrade or a sections edit busts the cached
    # digest and forces a fresh capture.
    digest.update(BRIEF_PROMPT_VERSION.encode("utf-8"))
    digest.update(b"\0")
    for section in step.brief_inputs.sections:
        digest.update(section.encode("utf-8"))
        digest.update(b"\0")
    for key in sorted(sections):
        digest.update(key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(sections[key].encode("utf-8"))
        digest.update(b"\0")
    for fact in env_facts:
        digest.update(fact.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def build_brief_context(runtime: Runtime, step: StepConfig,
                        docs: dict[str, str],
                        doc_sources: dict[str, str] | None = None,
                        coverage_note: str | None = None) -> str:
    """Assemble the brief agent's task message (033): the always-on
    agent-facing error guide (034), the resolved unit/plan docs (re-read from
    disk where sources are known), the closed ``brief_inputs.include`` file
    set, the run-specific instructions appended from ``custom_prompt`` (040),
    and the env-facts block. A ``coverage_note`` (041) appends a correction
    request against the digest contract - it is not prior verdicts or
    feedback, so the 033 rule is unaffected. Prior verdicts and feedback are
    deliberately absent - the notes channel delivers them per attempt."""
    sections, env_facts = _brief_sections(runtime, step, docs, doc_sources)
    parts = [guide_section()]
    parts += [f"## {name}\n\n{content}" for name, content in sections.items()]
    if step.custom_prompt:
        parts.append(custom_prompt_section(step.custom_prompt))
    if env_facts:
        parts.append("## Environment facts\n\n"
                     + "\n".join(f"- {fact}" for fact in env_facts))
    if coverage_note is not None:
        parts.append(
            "## Coverage retry\n\n"
            "The captured brief is missing the following required items. "
            "Regenerate the digest so every listed item starts its own line; "
            "compressed content may follow on that line or the next line.\n\n"
            "- general_principles\n"
            "  Simplest thing that works; defer decisions to the last "
            "responsible moment.\n\n"
            + coverage_note)
    return "\n\n".join(parts)


def verdict_map(step: StepConfig) -> dict[str, str]:
    """The step's configured verdict keywords mapped to routing values."""
    if step.verdicts is None:
        return {}
    mapping = {step.verdicts.pass_: "pass", step.verdicts.fail: "fail"}
    if step.verdicts.unverifiable is not None:
        mapping[step.verdicts.unverifiable] = "unverifiable"
    if step.verdicts.env is not None:
        mapping[step.verdicts.env] = "env"
    return mapping


def _verdict_retry_budget(step: StepConfig) -> int:
    return (step.verdict_retries if step.verdict_retries is not None
            else DEFAULT_VERDICT_RETRIES)


def _verdict_retry_note(runtime: Runtime, step: StepConfig, attempt: int,
                        retry_number: int, budget: int, code: FailureClass,
                        detail: str, response: str | None) -> str:
    keywords = ", ".join(f"`{keyword}`" for keyword in verdict_map(step))
    heading = (f"## {step.name} output (attempt {attempt}, verdict retry "
               f"{retry_number} of {budget} - no verdict recorded)")
    note = (
        f"{heading}\n\n"
        f"{step.name} agent did not record a usable verdict on attempt "
        f"{attempt} (verdict retry {retry_number} of {budget}): "
        f"{code.value} - {detail}. Call the `{RECORD_VERDICT_TOOL}` tool "
        f"exactly once with one of {keywords} and no prose verdict.\n\n"
        f"{response if response is not None else '(no final response)'}")
    return redact_values(note, runtime.secrets.values())


def _unlink_step_outputs(runtime: Runtime, step: StepConfig) -> None:
    names = list(step.produces)
    if step.artifact is not None:
        names.append(step.artifact)
    for name in names:
        (runtime.state_dir / name).unlink(missing_ok=True)


def _unclear_target(runtime: Runtime, step: StepConfig) -> str:
    """Where the unclear-verdict retry loops to: on_fail's goto when that is
    a step, else the entry step (the consumer always looped back to dev)."""
    target = route_target(step.on_fail)
    if target is not None and target not in TERMINALS:
        return target
    return runtime.cfg.steps[0].name


def _unclear_note(runtime: Runtime, step: StepConfig, attempt: int,
                  text: str | None, truncated: bool, max_iterations: int,
                  error: str | None = None) -> str:
    """Explain an unclear verdict to the next attempt - and surface the
    captured response when it exists, so real findings are never swallowed."""
    expected = ""
    if step.verdicts is not None:
        keywords = [f"`VERDICT: {step.verdicts.pass_}`",
                    f"`VERDICT: {step.verdicts.fail}`"]
        if step.verdicts.unverifiable is not None:
            keywords.append(f"`VERDICT: {step.verdicts.unverifiable}`")
        if step.verdicts.env is not None:
            keywords.append(f"`VERDICT: {step.verdicts.env}`")
        expected = f" (expected {' or '.join(keywords)} on its own line)"
    if truncated:
        lead = (f"{step.name} agent was cut short on attempt {attempt} "
                f"(hit the {max_iterations}-turn limit or was stopped "
                f"by stuck detection)")
        if text is not None:
            return (f"## {step.name} output (attempt {attempt} - truncated)\n\n"
                    f"{lead}. Its findings so far:\n\n{text}")
        return f"{lead} and produced no final response."
    if text is None:
        return f"{step.name} agent produced no final response on attempt {attempt}."
    if error == "ambiguous":
        return (f"{step.name} agent's final response on attempt {attempt} carries "
                f"conflicting verdicts{expected}. Its findings so far:\n\n{text}")
    return (f"{step.name} agent's final response on attempt {attempt} contains no "
            f"verdict{expected}. Its findings so far:\n\n{text}")


def _write_structural_report(runtime: Runtime, failure_class: FailureClass,
                             step: StepConfig, attempt: int, *,
                             evidence: str, prose: str | None) -> None:
    """Record a structural failure with its class, step, attempt, evidence and
    the captured prose (display-only). Never silently swallowed (NFR-11.1)."""
    text = (
        f"# Structural failure: {failure_class.value}\n\n"
        f"- class: {failure_class.value}\n"
        f"- step: {step.name}\n"
        f"- attempt: {attempt}\n"
        f"- evidence: {evidence}\n\n"
        "## Captured prose (display-only, not routed on)\n\n"
        f"{prose if prose is not None else '(no final response)'}\n")
    text = redact_values(text, runtime.secrets.values())
    runtime.state_dir.mkdir(parents=True, exist_ok=True)
    (runtime.state_dir / LAST_ERROR).write_text(text, encoding="utf-8")
    print(text, file=sys.stderr, flush=True)


def make_agent_node(runtime: Runtime, step: StepConfig):
    """Node closure for an agent step. The pipeline captures the final
    response and writes the declared artifact itself; verdict steps parse the
    captured text (decoration-tolerant) and record pass/fail/None into
    step_verdicts. A finished agent with no final response, and a verdict the
    parser can't pin down, both fall into the attempt-bounded unclear retry."""
    verdicts_map = verdict_map(step) if step.verdicts is not None else None
    captures = step.artifact is not None or bool(step.produces)

    def node(state: dict) -> dict:
        attempt = state["attempt"]
        subject = state["subject"]
        max_iterations = step.max_iterations or DEFAULT_MAX_ITERATIONS
        try:
            _provision_step(runtime, step)
        except SandboxError:
            err = redact_values(traceback.format_exc(),
                                runtime.secrets.values())[-4000:]
            print(err, file=sys.stderr, flush=True)
            runtime.state_dir.mkdir(parents=True, exist_ok=True)
            (runtime.state_dir / LAST_ERROR).write_text(
                f"# Agent step failed\n\n```\n{err}\n```\n",
                encoding="utf-8")
            return {"failed": True, "failed_step": step.name}
        message = build_context(runtime, state["docs"], state["subject"],
                                state["notes"],
                                artifacts={k: v for k, v in
                                           state.get("artifacts", {}).items()
                                           if k != step.name},
                                custom_prompt=step.custom_prompt,
                                verified=state.get("verified_state", {}),
                                mechanical_notes=state.get("mechanical_notes", []),
                                companions=runtime.companions.for_step(
                                    step.companions))
        print(f"[{subject}] Running {step.agent} agent...", flush=True)
        result = runtime.run_agent(step.agent, message,
                                    max_iterations=max_iterations, step=step)
        if not result.ok:
            print(f"[{subject}] {step.name} agent failed on attempt {attempt}.", flush=True)
            return {"failed": True, "failed_step": step.name}

        if result.failure_class is not None:
            _write_structural_report(
                runtime, result.failure_class, step, attempt,
                evidence=result.failure_evidence or "zero ActionEvents",
                prose=result.response)
            print(f"[{subject}] {step.name} failed structurally: "
                  f"{result.failure_class.value} on attempt {attempt}.",
                  flush=True)
            return {"failed": True, "failed_step": step.name,
                    "failure_class": result.failure_class.value}

        if result.capture_error is not None:
            print(f"[{subject}] {step.name} agent produced no final response on "
                  f"attempt {attempt}, retrying.", flush=True)
            merged = {**state["step_verdicts"], step.name: None}
            return {"step_verdicts": merged,
                    "notes": [_unclear_note(runtime, step, attempt, None,
                                            result.truncated, max_iterations)],
                    "retry_target": _unclear_target(runtime, step),
                    "verdict_retry_counts": {step.name: 0}}

        if result.verdict_error is not None:
            count = (state.get("verdict_retry_counts") or {}).get(step.name, 0)
            budget = _verdict_retry_budget(step)
            if count < budget:
                retry_number = count + 1
                _unlink_step_outputs(runtime, step)
                print(f"[{subject}] {step.name} verdict channel failed: "
                      f"{result.verdict_error.code.value} on attempt "
                      f"{attempt} (verdict retry {retry_number} of {budget}), "
                      f"retrying.", flush=True)
                merged = {**state["step_verdicts"], step.name: None}
                return {
                    "step_verdicts": merged,
                    "notes": [_verdict_retry_note(
                        runtime, step, attempt, retry_number, budget,
                        result.verdict_error.code,
                        result.verdict_error.detail, result.response)],
                    "verdict_retry_counts": {step.name: retry_number},
                    "failed": False,
                }
            _write_structural_report(
                runtime, result.verdict_error.code, step, attempt,
                evidence=(f"{result.verdict_error.detail} "
                          f"(after {budget} verdict retries)"),
                prose=result.response)
            print(f"[{subject}] {step.name} failed structurally: "
                  f"{result.verdict_error.code.value} on attempt {attempt}.",
                  flush=True)
            return {"failed": True, "failed_step": step.name,
                    "failure_class": result.verdict_error.code.value}

        # 021: under `locked`, a declared missing dependency is a fail-fast -
        # one human lockfile edit, never a retry loop. The extension message
        # is written to last-error.md (the run-failure channel) and printed.
        if (runtime.cfg.deps_policy == "locked"
                and result.response is not None):
            pins = parse_missing_dependencies(result.response)
            if pins:
                msg = extension_message(runtime.cfg, pins)
                runtime.state_dir.mkdir(parents=True, exist_ok=True)
                (runtime.state_dir / LAST_ERROR).write_text(
                    f"# Missing dependencies\n\n```\n{msg}\n```\n",
                    encoding="utf-8")
                print(redact_values(msg, runtime.secrets.values()),
                      file=sys.stderr, flush=True)
                return {"failed": True, "failed_step": step.name}

        if verdicts_map is None:
            merged = {**state["step_verdicts"], step.name: "pass"} if captures else \
                state["step_verdicts"]
            update = {"step_verdicts": merged, "failed": False}
            if captures and result.response is not None:
                update["artifacts"] = {step.name: result.response}
            return update

        verdict = result.verdict
        merged = {**state["step_verdicts"], step.name: None}
        if verdict is not None:
            merged[step.name] = verdict
            if verdict == "pass":
                print(f"[{subject}] {step.name} VERDICT: PASS on attempt {attempt}.",
                      flush=True)
                update = {"step_verdicts": merged, "failed": False,
                          "verdict_retry_counts": {step.name: 0}}
                if captures and result.response is not None:
                    update["artifacts"] = {step.name: result.response}
                return update
            if verdict == "unverifiable":
                print(f"[{subject}] {step.name} verdict: UNVERIFIABLE "
                      f"(moves on).", flush=True)
                update = {"step_verdicts": merged, "failed": False,
                          "verdict_retry_counts": {step.name: 0}}
                if captures and result.response is not None:
                    update["artifacts"] = {step.name: result.response}
                return update
            if verdict == "env":
                print(f"[{subject}] {step.name} verdict: ENV "
                      f"(environmental, halting).", flush=True)
                if step.on_env is None:
                    runtime.state_dir.mkdir(parents=True, exist_ok=True)
                    (runtime.state_dir / LAST_ERROR).write_text(
                        f"# Environmental failure (verdict: ENV)\n\n"
                        f"{result.response or 'no captured response'}\n",
                        encoding="utf-8")
                    return {"step_verdicts": merged,
                            "failed": True, "failed_step": step.name,
                            "verdict_retry_counts": {step.name: 0}}
                update = {"step_verdicts": merged, "failed": False,
                          "verdict_retry_counts": {step.name: 0}}
                if captures and result.response is not None:
                    update["artifacts"] = {step.name: result.response}
                return update
            print(f"[{subject}] {step.name} verdict: fail on attempt {attempt}.",
                  flush=True)
            update = {"step_verdicts": merged,
                      "verdict_retry_counts": {step.name: 0},
                      "notes": [f"## {step.name} output (attempt {attempt})\n\n"
                                f"{result.response}"]}
            if captures and result.response is not None:
                update["artifacts"] = {step.name: result.response}
            if isinstance(step.on_fail, Route) and step.on_fail.retry:
                update["retry_target"] = step.on_fail.goto
            return update

        raise RuntimeError(
            f"step {step.name!r}: structured verdict channel produced no "
            "verdict and no error")

    return _recorded_node(runtime, step, node)


def _warn_vendored_brief(runtime: Runtime, step: StepConfig) -> None:
    """Warn once per load when a vendored brief prompt exists (046, D5).

    The embedded prompt is authoritative, so a leftover
    ``<agents_dir>/<agent>.agent.md`` for a ``brief_inputs:`` step is ignored;
    the warning names it without failing the run."""
    vendored = runtime.agents_dir / "brief.agent.md"
    if vendored.is_file():
        print(
            f"[{runtime.cfg.name}] ignoring vendored brief prompt {vendored} - "
            "the engine-embedded prompt is authoritative",
            file=sys.stderr, flush=True)


def make_brief_node(runtime: Runtime, step: StepConfig):
    """Node closure for a ``brief_inputs:`` agent step (033).

    The brief is an ordinary capture-applying agent step with one extra rule:
    it runs once per input set. The resolved inputs are hashed when the brief
    is written; on re-entry with an unchanged hash and an existing digest the
    LLM call is skipped entirely. A changed include file or env fact re-runs
    the step and refreshes the hash. Prior verdicts and feedback never enter
    the brief message - they already reach dev/review through the notes
    channel.

    The 041 coverage gate runs after every successful capture AND on the reuse
    path: the four section headings, the include-file anchors, and the env
    facts must all survive. A miss consumes one per-run retry unit (cap 3) and
    re-runs the agent with a ``## Coverage retry`` correction note. Exhausting
    the budget writes last-error.md and fails the run."""
    captures = step.artifact is not None or bool(step.produces)
    _warn_vendored_brief(runtime, step)

    def node(state: dict) -> dict:
        attempt = state["attempt"]
        subject = state["subject"]
        max_iterations = step.max_iterations or DEFAULT_MAX_ITERATIONS

        try:
            current_hash = brief_inputs_hash(runtime, step, state["docs"],
                                             state.get("doc_sources"))
            anchors = _brief_anchors(runtime, step)
            env_facts = (list(step.brief_inputs.env_facts)
                         if step.brief_inputs is not None else [])
            sections = (list(step.brief_inputs.sections)
                        if step.brief_inputs is not None else [])
        except Exception:
            err = redact_values(traceback.format_exc(), runtime.secrets.values())
            print(err[-4000:], file=sys.stderr, flush=True)
            runtime.state_dir.mkdir(parents=True, exist_ok=True)
            (runtime.state_dir / LAST_ERROR).write_text(
                f"# Brief step failed\n\n```\n{err[-4000:]}\n```\n",
                encoding="utf-8")
            return {"failed": True, "failed_step": step.name}

        existing = state.get("artifacts", {}).get(step.name)
        reused = (existing is not None
                  and state.get("brief_hashes", {}).get(step.name) == current_hash)

        if reused and not missing_anchors(existing, anchors, env_facts, sections):
            print(f"[{subject}] {step.name} brief inputs unchanged - reusing.",
                  flush=True)
            merged = {**state["step_verdicts"], step.name: "pass"}
            return {"step_verdicts": merged, "failed": False,
                    "verified_state": {
                        step.name: (f"attempt {attempt}: coverage passed "
                                    f"({len(sections)} sections)")}}

        coverage_note = None
        if reused:
            coverage_note = _coverage_note_text(
                missing_anchors(existing, anchors, env_facts, sections))
        message = build_brief_context(runtime, step, state["docs"],
                                      state.get("doc_sources"),
                                      coverage_note=coverage_note)

        print(f"[{subject}] Running {step.name} agent...", flush=True)
        result = runtime.run_agent(BRIEF_AGENT_NAME, message,
                                    max_iterations=max_iterations, step=step)
        if not result.ok:
            print(f"[{subject}] {step.name} agent failed on attempt {attempt}.",
                  flush=True)
            return {"failed": True, "failed_step": step.name}

        if result.capture_error is not None:
            print(f"[{subject}] {step.name} agent produced no final response on "
                  f"attempt {attempt}, retrying.", flush=True)
            merged = {**state["step_verdicts"], step.name: None}
            return {"step_verdicts": merged,
                    "notes": [_unclear_note(runtime, step, attempt, None,
                                            result.truncated, max_iterations)],
                    "retry_target": _unclear_target(runtime, step)}

        missing = missing_anchors(result.response or "", anchors, env_facts, sections)
        if missing:
            prev_hash = state.get("brief_hashes", {}).get(step.name)
            retries = (0 if prev_hash != current_hash
                       else state.get("brief_retries", {}).get(step.name, 0))
            if retries >= COVERAGE_RETRY_CAP:
                dropped = "\n".join(f"- {item}" for item in missing)
                runtime.state_dir.mkdir(parents=True, exist_ok=True)
                (runtime.state_dir / LAST_ERROR).write_text(
                    f"# Brief coverage failed\n\n"
                    f"The brief step repeatedly dropped the following "
                    f"required items:\n\n{dropped}\n",
                    encoding="utf-8")
                print(f"[{subject}] {step.name} brief coverage retries exhausted - "
                      f"persistent drops: {', '.join(missing)}", flush=True)
                return {"failed": True, "failed_step": step.name}
            print(f"[{subject}] {step.name} brief coverage miss on attempt "
                  f"{attempt}, retrying.", flush=True)
            merged = {**state["step_verdicts"], step.name: None}
            update = {"step_verdicts": merged, "retry_target": step.name}
            if captures and result.response is not None:
                update["artifacts"] = {step.name: result.response}
                update["brief_hashes"] = {step.name: current_hash}
                update["brief_retries"] = {step.name: retries + 1}
            return update

        merged = {**state["step_verdicts"], step.name: "pass"}
        update = {"step_verdicts": merged, "failed": False,
                  "verified_state": {
                      step.name: (f"attempt {attempt}: coverage passed "
                                  f"({len(sections)} sections)")}}
        if captures and result.response is not None:
            update["artifacts"] = {step.name: result.response}
            update["brief_hashes"] = {step.name: current_hash}
            update["brief_retries"] = {step.name: 0}
        return update

    return _recorded_node(runtime, step, node)


def _exit_fact(attempt: int, exit_code: int | None, timed_out: bool) -> str:
    """The verified exit-code fact a command/action step records, tagged with
    the attempt that produced it so an earlier attempt's fact is never
    presented as concurrently verified (m4)."""
    code = "timeout" if exit_code is None else str(exit_code)
    tail = "" if not timed_out else " (timed out)"
    return f"attempt {attempt}: exit {code}{tail}"


def make_command_node(runtime: Runtime, step: StepConfig):
    """Node closure for a mechanical command step. The exit code is the sole
    verdict: 0 ⇒ pass, anything else (nonzero, signal-killed, not-found, or
    killed for exceeding timeout) ⇒ fail. Output is printed and its tail rides
    into the retry note - mirroring the agent FAIL branch, so a retried dev
    agent sees exactly what the gate emitted."""
    timeout = step.timeout if step.timeout is not None else DEFAULT_COMMAND_TIMEOUT
    sandbox = runtime.sandbox
    cwd, mount_set, egress_policy, companions = _step_sandbox(runtime, step)
    allowlist = (tuple(runtime.engine_allowlist)
                 if runtime.engine_allowlist is not None else None)
    if sandbox is not None:
        env = resolve_sandbox_env(
            step.env, secrets=step_secret_env(runtime.cfg, step, runtime.secrets),
            export_root=str(runtime.sandbox_cwd or runtime.workspace))
    else:
        env = child_env(runtime.cfg.env_allowlist, runtime.cfg.llm.api_key_env)

    def node(state: dict) -> dict:
        attempt = state["attempt"]
        subject = state["subject"]
        print(f"[{subject}] Running command `{step.command}`...", flush=True)
        try:
            _provision_step(runtime, step)
            execution = _run_command(
                step.command, runtime.workspace, timeout, env,
                sandbox=sandbox, pipeline=runtime.cfg.name, step=step.name,
                network=step.network, mount_set=mount_set,
                egress_policy=egress_policy, companions=companions,
                cwd=cwd, allowlist=allowlist)
            runtime._attempt_backend_result = execution.backend_result
            exit_code, output, timed_out = (
                execution.exit_code, execution.output, execution.timed_out)
        except SandboxError:
            err = redact_values(traceback.format_exc(),
                                runtime.secrets.values())[-4000:]
            print(err, file=sys.stderr, flush=True)
            runtime.state_dir.mkdir(parents=True, exist_ok=True)
            (runtime.state_dir / LAST_ERROR).write_text(
                f"# Command step failed\n\n```\n{err}\n```\n",
                encoding="utf-8")
            return {"failed": True, "failed_step": step.name}
        except Exception:
            print(redact_values(traceback.format_exc(),
                                runtime.secrets.values())[-4000:],
                  file=sys.stderr, flush=True)
            return {"failed": True, "failed_step": step.name}
        if output:
            output = redact_values(output, runtime.secrets.values())
            print(output, end="" if output.endswith("\n") else "\n", flush=True)
        merged = {**state["step_verdicts"],
                  step.name: "pass" if exit_code == 0 else "fail"}
        verified = {step.name: _exit_fact(attempt, exit_code, timed_out)}
        if exit_code == 0:
            print(f"[{subject}] {step.name} command passed on attempt {attempt}.",
                  flush=True)
            return {"step_verdicts": merged, "failed": False,
                    "verified_state": verified}
        print(f"[{subject}] {step.name} command failed on attempt {attempt}.",
              flush=True)
        label = f"attempt {attempt} - timed out" if timed_out else f"attempt {attempt}"
        update = {"step_verdicts": merged,
                  "verified_state": verified,
                  "mechanical_notes": [
                      f"## {step.name} output ({label})\n\n{output[-4000:]}"]}
        if isinstance(step.on_fail, Route) and step.on_fail.retry:
            update["retry_target"] = step.on_fail.goto
        return update

    return _recorded_node(runtime, step, node)


def _render_action_script(script: str, params: dict, subject: str) -> str:
    """Render a sandbox-action script with the step's ``params:`` plus the
    run ``{subject}``. A placeholder missing from both fails loudly (no
    silent ``{key}`` passthrough)."""
    values = dict(params)
    values["subject"] = subject
    return script.format_map(values)


def make_action_node(runtime: Runtime, step: StepConfig):
    """Node closure for an action step.

    Host-side built-ins (``commit``) invoke their trusted ``fn`` in the host
    process; every other action is a sandbox-executed, command-shaped script
    (020) run through the same sandbox path as command steps - exit code is
    the verdict, and consumer action code never runs in the host. An action
    exception fails the run (same as an agent's)."""
    if step.action in runtime.registry.actions:
        fn = runtime.registry.actions[step.action]
        reads_workspace = step.action in runtime.registry.workspace_actions

        def node(state: dict) -> dict:
            try:
                if reads_workspace:
                    hook = runtime.before_host_action
                    if hook is None:
                        raise RuntimeError(
                            f"host-side action {step.action!r} reads the "
                            "workspace but no backend export hook is "
                            "configured - the action cannot run on a stale "
                            "workspace")
                    hook()
                return fn(state, step.params) or {}
            except Exception:
                print(redact_values(traceback.format_exc(),
                                    runtime.secrets.values())[-4000:],
                      file=sys.stderr, flush=True)
                return {"failed": True, "failed_step": step.name}

        return _recorded_node(runtime, step, node)

    script = runtime.registry.sandbox_actions[step.action]
    if runtime.sandbox is None:
        raise ValueError(
            f"sandbox action {step.action!r} requires a sandbox - consumer "
            "actions must execute inside the sandbox, never the host")
    timeout = DEFAULT_COMMAND_TIMEOUT
    env = resolve_sandbox_env(
        step.env, export_root=str(runtime.sandbox_cwd or runtime.workspace))
    cwd, mount_set, egress_policy, companions = _step_sandbox(runtime, step)
    allowlist = (tuple(runtime.engine_allowlist)
                 if runtime.engine_allowlist is not None else None)

    def node(state: dict) -> dict:
        attempt = state["attempt"]
        subject = state["subject"]
        try:
            command = _render_action_script(script, step.params, subject)
        except KeyError as e:
            print(redact_values(traceback.format_exc(),
                                runtime.secrets.values())[-4000:],
                  file=sys.stderr, flush=True)
            return {"failed": True, "failed_step": step.name}
        print(f"[{subject}] Running action `{step.action}`...", flush=True)
        try:
            execution = _run_command(
                command, runtime.workspace, timeout, env, sandbox=runtime.sandbox,
                pipeline=runtime.cfg.name, step=step.name, network=step.network,
                mount_set=mount_set, egress_policy=egress_policy,
                companions=companions, cwd=cwd, allowlist=allowlist)
            runtime._attempt_backend_result = execution.backend_result
            exit_code, output, timed_out = (
                execution.exit_code, execution.output, execution.timed_out)
        except SandboxError:
            err = redact_values(traceback.format_exc(),
                                runtime.secrets.values())[-4000:]
            print(err, file=sys.stderr, flush=True)
            runtime.state_dir.mkdir(parents=True, exist_ok=True)
            (runtime.state_dir / LAST_ERROR).write_text(
                f"# Action step failed\n\n```\n{err}\n```\n",
                encoding="utf-8")
            return {"failed": True, "failed_step": step.name}
        except Exception:
            print(redact_values(traceback.format_exc(),
                                runtime.secrets.values())[-4000:],
                  file=sys.stderr, flush=True)
            return {"failed": True, "failed_step": step.name}
        if output:
            output = redact_values(output, runtime.secrets.values())
            print(output, end="" if output.endswith("\n") else "\n", flush=True)
        merged = {**state["step_verdicts"],
                  step.name: "pass" if exit_code == 0 else "fail"}
        verified = {step.name: _exit_fact(attempt, exit_code, timed_out)}
        if exit_code == 0:
            print(f"[{subject}] {step.name} action passed on attempt {attempt}.",
                  flush=True)
            return {"step_verdicts": merged, "failed": False,
                    "verified_state": verified}
        print(f"[{subject}] {step.name} action failed on attempt {attempt}.",
              flush=True)
        label = f"attempt {attempt} - timed out" if timed_out else f"attempt {attempt}"
        update = {"step_verdicts": merged,
                  "verified_state": verified,
                  "mechanical_notes": [
                      f"## {step.name} output ({label})\n\n{output[-4000:]}"]}
        if isinstance(step.on_fail, Route) and step.on_fail.retry:
            update["retry_target"] = step.on_fail.goto
        return update

    return _recorded_node(runtime, step, node)


def make_router(runtime: Runtime, step: StepConfig):
    """Router closure - a pure function of state, so control flow is
    deterministic by construction. Return values are node names (resolved
    dynamically by LangGraph), "bump", "success", or END (failure).

    Sandbox-executed actions (020) are verdict-routed like command steps
    (exit code ⇒ pass/fail); host-side built-in actions keep the plain
    fire-and-continue routing."""
    order = [s.name for s in runtime.cfg.steps]
    is_sandbox_action = (step.action is not None
                         and step.action in runtime.registry.sandbox_actions)

    def resolve(route) -> str:
        target = route_target(route)
        if target is None:  # omitted on_pass: next step, or success at the end
            idx = order.index(step.name)
            return order[idx + 1] if idx + 1 < len(order) else "success"
        if target == "failure":
            return END
        return target  # a step name, or the success node

    def pass_target(state: dict) -> str:
        # A rerun-on-resume prelude step (075) jumps to the next prelude
        # entry, or to the resume target when it is last, bypassing its
        # configured on_pass.
        prefix = state.get("resume_prefix") or []
        if step.name in prefix:
            idx = prefix.index(step.name)
            if idx + 1 < len(prefix):
                return prefix[idx + 1]
            target = state.get("resume_target")
            if target:
                return target
        return resolve(step.on_pass)

    def router(state: dict) -> str:
        if state["failed"]:
            return END
        if (step.verdicts is not None
                and (state.get("verdict_retry_counts") or {}).get(
                    step.name, 0) > 0
                and state["step_verdicts"].get(step.name) is None):
            return step.name
        retryable_capture = step.kind in ("agent", "brief") and (
            step.artifact is not None or bool(step.produces))
        if (retryable_capture and state.get("retry_target")
                and state["step_verdicts"].get(step.name) is None):
            # Truncation / empty capture: the existing attempt-bounded retry.
            # This is the only remaining unclear-adjacent path; a structured
            # verdict is validated upstream and is never None here.
            return "bump" if state["attempt"] < state["max_attempts"] else END
        if step.verdicts is None and step.command is None and not is_sandbox_action:
            return pass_target(state)
        verdict = state["step_verdicts"].get(step.name)
        if verdict == "pass":
            return pass_target(state)
        if verdict == "unverifiable":
            if step.on_unverifiable is not None:
                return resolve(step.on_unverifiable)
            return resolve(step.on_pass)
        if verdict == "env":
            return resolve(step.on_env) if step.on_env is not None else END
        if verdict == "fail":
            if step.on_fail is None:
                return END
            if isinstance(step.on_fail, Route) and step.on_fail.retry:
                return "bump" if state["attempt"] < state["max_attempts"] else END
            return resolve(step.on_fail)
        # Structured verdicts are validated upstream; a missing value here
        # means a structural failure (already routed to END), never an
        # unclear-verdict bump (unit-11, rule E-2).
        return END

    return router


def make_bump_node(runtime: Runtime):
    """Close the retry cycle: consume one attempt, clear per-attempt
    artifacts, and reset verdicts/failed for the next attempt. The retried
    agent's message is rebuilt per run by make_agent_node from the
    accumulated notes and artifacts (027)."""

    def node(state: dict) -> dict:
        clear_attempt_artifacts(runtime)
        if runtime.run is not None:
            runtime.run.attempt = state["attempt"] + 1
        update = {"attempt": state["attempt"] + 1,
                  "step_verdicts": {},
                  "failure_class": None,
                  "failed": False,
                  "verdict_retry_counts": {
                      s.name: 0 for s in runtime.cfg.steps}}
        # 033 regeneration gate: if a brief step's resolved inputs changed
        # since it was written (a mid-run edit to AGENTS.md or the unit plan),
        # re-enter that brief step so it regenerates once and refreshes its
        # hash. Unchanged inputs keep the failing step's retry_target.
        for step in runtime.cfg.steps:
            if step.kind != "brief":
                continue
            try:
                current = brief_inputs_hash(runtime, step,
                                            state.get("docs", {}),
                                            state.get("doc_sources"))
            except Exception:
                update["retry_target"] = step.name
                break
            if state.get("brief_hashes", {}).get(step.name) != current:
                update["retry_target"] = step.name
                break
        return update

    return node


def success_node(_state: dict) -> dict:
    """The success terminal as a real node - any step may route here."""
    return {"outcome": "success"}
