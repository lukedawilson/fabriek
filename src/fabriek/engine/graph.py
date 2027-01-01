"""Config-driven LangGraph builder + the run_pipeline public API.

The pipeline is a cyclic state graph: one node per configured step, routers
steer the retry cycle, and a SQLite checkpointer makes runs crash-resumable
(--resume <thread-id> re-enters at the first stage that didn't complete).
"""

from __future__ import annotations

import operator
import os
from dataclasses import replace
import time
import uuid
import webbrowser
from pathlib import Path
from typing import Annotated, NotRequired, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from fabriek import viz
from .actions import git_worktree_clean, kill_listeners_on_port
from .agents import validate_agent_contracts
from fabriek.core.execution.companions import CompanionSet, resolve_companions
from fabriek.core.workspace_policy import workspace_policy_json
from .allowlist import resolve_engine_allowlist
from fabriek.core.config import load_config
from fabriek.core.backend import (
    BackendError,
    BackendExecutionError,
    BackendOpenRequest,
    PluginConfig,
    PrepareRequest,
)
from . import compose
from .fanout import (
    FANOUT_AUTO_OPEN_ENV,
    FANOUT_ID_ENV,
    FANOUT_LANDING_ENV,
    emit_step,
)
from .hostboundary import (check_orchestrator_install,
                           check_tooling_integrity, tooling_rel_paths)
from fabriek.core.execution.boundary import isolation_state_dir
from .llm import build_llm
from .loaders import resolve_docs
from .provider_wire import provider_name
from .secrets import resolve_secrets, scan_env_files
from .registry import (Registry, default_registry, load_extensions,
                       validate_action_companions, validate_action_mounts_egress,
                       validate_action_network)
from .stages import (Runtime, clear_attempt_artifacts,
                     make_action_node, make_agent_node, make_brief_node,
                     make_bump_node, make_command_node, make_router,
                     success_node)

from fabriek.core.run import (
    Run,
    RunStatus,
    V2_CHECKPOINT_DB,
    emit_legacy_warning,
    loop_state_from_run_snapshot,
)

CHECKPOINT_DB = V2_CHECKPOINT_DB  # v2 runs only; legacy is never opened


def _merge_artifacts(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:
    """Accumulate per-step artifact text across nodes. LangGraph gives
    un-annotated fields last-write-wins, so without this reducer one node's
    entry would silently replace the accumulated dict."""
    return {**a, **b}


def _merge_counts(a: dict[str, int], b: dict[str, int]) -> dict[str, int]:
    """Merge per-step brief coverage and verdict-channel retry counts."""
    return {**a, **b}


def _append_attempts(a: list[dict], b: list[dict]) -> list[dict]:
    """Append step-attempt records; a duplicate invocation is loud."""
    seen = {(r.get("step_name"), r.get("invocation_no")) for r in a}
    for record in b:
        key = (record.get("step_name"), record.get("invocation_no"))
        if key in seen:
            raise ValueError(f"duplicate step attempt {key!r}")
        seen.add(key)
    return [*a, *b]


def _rerun_prefix(cfg, target: str | None) -> list[str]:
    """The rerun-on-resume steps before `target`, in pipeline order (075)."""
    if target is None:
        return []
    order = [s.name for s in cfg.steps]
    if target not in order:
        return []
    return [s.name for s in cfg.steps[:order.index(target)]
            if s.rerun_on_resume]


class LoopState(TypedDict):
    """State threaded through the graph. `notes` accumulates across attempts
    (append reducer), `artifacts` accumulates across stages (merge reducer);
    every other key is last-write-wins."""
    subject: str
    pipeline: NotRequired[str]
    started_at: NotRequired[str]
    finished_at: NotRequired[str]
    docs: dict[str, str]
    doc_sources: dict[str, str]        # doc key -> source path (033 regeneration gate)
    artifacts: Annotated[dict[str, str], _merge_artifacts]  # step name -> artifact text
    attempt: int
    max_attempts: int
    notes: Annotated[list[str], operator.add]
    failed: bool                       # hard stage failure - ends the run
    failed_step: str | None            # the step that hard-failed (resume target)
    resume_target: str | None          # where a resumed run re-enters (START edge)
    resume_prefix: list[str]           # rerun-on-resume steps before resume_target
    outcome: str | None                # "success" once routed to the success terminal
    commit_allowed: bool               # worktree was clean at run start
    state_dir: str                     # resolved pipeline state dir (for the commit action)
    tooling_paths: list[str]          # workspace-relative paths the commit never sweeps
    step_attempts: Annotated[list[dict], _append_attempts]  # live attempt records
    step_verdicts: dict[str, str | None]  # per-step pass/fail/None(unclear)
    failure_class: str | None          # structural failure class (unit-11)
    mechanical_notes: Annotated[list[str], operator.add]  # command/action output
    verified_state: Annotated[dict[str, str], _merge_artifacts]  # engine-verified facts
    retry_target: str | None           # where the bump node loops back to
    thread_id: str
    brief_hashes: Annotated[dict[str, str], _merge_artifacts]  # step name -> input hash (033)
    brief_retries: Annotated[dict[str, int], _merge_counts]  # step name -> coverage retries used (041)
    verdict_retry_counts: Annotated[dict[str, int], _merge_counts]  # step name -> verdict-channel retries used
    # Cross-repo fanout metadata (informational only; absent on old runs).
    fanout_id: NotRequired[str]
    fanout_repo: NotRequired[str]
    fanout_repo_id: NotRequired[str]
    fanout_branch: NotRequired[str]
    fanout_slug: NotRequired[str]


def build_graph(runtime: Runtime, checkpointer=None):
    """Compile the pipeline's state graph: one node per step (agent, command,
    or action), plus the bump retry node and the success terminal. Unknown
    action names fail here, at build time, not mid-run."""
    validate_agent_contracts(runtime.cfg, runtime.agents_dir)
    known_actions = (set(runtime.registry.actions)
                     | set(runtime.registry.sandbox_actions))
    for step in runtime.cfg.steps:
        if step.action is None:
            continue
        if step.action not in known_actions:
            raise ValueError(
                f"step {step.name!r}: unknown action {step.action!r} "
                f"(registered: {sorted(known_actions)})")
        validate_action_network(step.name, step.action, step.network,
                                runtime.registry)
        validate_action_mounts_egress(step.name, step.action, step.mounts,
                                      step.egress, runtime.registry)
        validate_action_companions(step.name, step.action, step.companions,
                                   runtime.registry)

    def _prefix(state: dict) -> list[str]:
        return state.get("resume_prefix") or []

    def _start_target(state: dict) -> str:
        prefix = _prefix(state)
        if prefix:
            return prefix[0]
        return state.get("resume_target") or runtime.cfg.steps[0].name

    def _bump_target(state: dict) -> str:
        prefix = _prefix(state)
        if prefix:
            return prefix[0]
        return state["retry_target"]

    def _entering_target(step_name: str, node):
        def wrapped(state: dict) -> dict:
            update = node(state) or {}
            if _prefix(state) and state.get("resume_target") == step_name:
                return {**update, "resume_target": None, "resume_prefix": []}
            return update
        return wrapped

    graph = StateGraph(LoopState)
    for step in runtime.cfg.steps:
        if step.kind == "agent":
            node = make_agent_node(runtime, step)
        elif step.kind == "brief":
            node = make_brief_node(runtime, step)
        elif step.kind == "command":
            node = make_command_node(runtime, step)
        else:
            node = make_action_node(runtime, step)
        graph.add_node(step.name, _entering_target(step.name, node))
        graph.add_conditional_edges(step.name, make_router(runtime, step))
    graph.add_node("bump", make_bump_node(runtime))
    graph.add_conditional_edges("bump", _bump_target)
    graph.add_node("success", success_node)
    graph.add_conditional_edges(START, _start_target)
    graph.add_edge("success", END)
    return graph.compile(checkpointer=checkpointer)




def _record_interruption(graph, config, runtime: Runtime, sandbox) -> None:
    """Mark the live run cancelled and persist only attempts the checkpoint
    does not already carry. Close still reaps resources in run_pipeline."""
    run = runtime.run
    if run is not None:
        run.cancel("interrupted")
    cancel = getattr(sandbox, "cancel", None)
    if cancel is not None:
        try:
            cancel("interrupted")
        except Exception as exc:  # cancellation is best effort
            print(f"[backend] cancel failed: {exc!r}", flush=True)
    if graph is None:
        return
    try:
        values = graph.get_state(config).values
    except Exception:
        values = {}
    existing = {(r.get("step_name"), r.get("invocation_no"))
                for r in (values.get("step_attempts") or ())
                if isinstance(r, dict)}
    absent = []
    if run is not None:
        for attempt in run.step_attempts:
            record = attempt.to_record().to_dict()
            key = (record["step_name"], record["invocation_no"])
            if key not in existing:
                absent.append(record)
    delta = {"outcome": "CANCELLED", "failed": False}
    if absent:
        delta["step_attempts"] = absent
    graph.update_state(config, delta)


def _terminal_run(final: dict, live: Run | None = None) -> Run:
    """Rebuild the shared Run from the final checkpoint state and record the
    terminal outcome the graph already decided. The aggregate never chooses
    success: it mirrors the graph's terminal result."""
    run = Run.hydrate_from_state(final, live=live)
    if final.get("outcome") == "success":
        if not run.status.terminal:
            run.succeed()
    elif final.get("failed"):
        if not run.status.terminal:
            run.fail(final.get("failed_step"), final.get("failure_class"))
    return run


def _persist_terminal_failure(graph, config: dict, final: dict) -> dict:
    """Persist a terminal failure outcome without hard-failure semantics."""
    if final.get("outcome") or final.get("failed"):
        return final
    try:
        if graph.get_state(config).next:
            return final
        graph.update_state(config, {"outcome": "FAILED"})
        return graph.get_state(config).values
    except Exception:
        # Checkpoint access can fail at run end; keep the unpersisted state.
        return final


def run_pipeline(cfg_path, args, *, viz_bus=None,
                 registry: Registry | None = None,
                 backend_name: str | None = None,
                 backend_providers=None) -> tuple[bool, int]:
    """Load a pipeline YAML, resolve docs via the selected document loader,
    and run the graph to completion. Returns (success, attempts) - the
    public API, the consumer's `construct`/`resume_loop` equivalent.

    `args` carries the parsed CLI namespace: loader flags, --resume,
    --max-attempts (which overrides the YAML value when set), and --no-viz.

    The live viz is on by default for CLI runs (suppressed with ``--no-viz``).
    With ``viz_bus=None`` and viz suppressed, the graph runs via
    ``graph.invoke`` exactly as before. A passed-in ``viz_bus`` (programmatic)
    or a default-on CLI run switches to ``graph.stream`` and publishes live
    events; the CLI path additionally serves the HTTP page and opens the
    browser, and the process exits as soon as the loop completes.
    Programmatic Namespaces without a ``no_viz`` attribute get no server -
    default-on is a CLI-layer concern.

    ``registry`` carries extensions already loaded by the CLI (it loads them
    once, for loader-contributed flags; a second load would collide with the
    SDK's process-global tool registry). When absent - programmatic calls -
    the registry is built here."""
    cfg_path = Path(cfg_path)
    cfg = load_config(cfg_path)
    base = cfg_path.resolve().parent
    max_attempts = getattr(args, "max_attempts", None) or cfg.max_attempts

    # 020: the host must execute nothing from the workspace - refuse an
    # in-workspace engine install, then the 019 env-file ban, before any
    # sandbox/LLM work. Tooling integrity is checked once the config is known.
    check_orchestrator_install(Path.cwd())
    scan_env_files(Path.cwd())
    resolved_secrets = resolve_secrets(cfg)
    check_tooling_integrity(cfg, cfg_path, base, Path.cwd())
    tooling_paths = tooling_rel_paths(cfg, cfg_path, base, Path.cwd())

    if registry is None:
        registry = default_registry()
        load_extensions(cfg.extensions, registry,
                        extensions_dir=cfg.extensions_dir,
                        workspace=Path.cwd())

    state_dir = Path(cfg.state_dir).expanduser()
    if not state_dir.is_absolute():
        state_dir = base / state_dir
    emit_legacy_warning(state_dir)

    # 093: the checkpoint thread ID is the single run identity. Compute it
    # once, before the backend opens, so the backend session, the Run
    # aggregate, and the checkpoint agree. A resume reuses the supplied ID.
    resume = getattr(args, "resume", None)
    thread_id = resume or uuid.uuid4().hex
    if resume:
        db_path = state_dir / CHECKPOINT_DB
        if not db_path.is_file():
            raise ValueError(
                f"No checkpoint found for thread {thread_id!r} in {db_path} - "
                f"nothing to resume.")
        with SqliteSaver.from_conn_string(str(db_path)) as preflight:
            found = preflight.get_tuple(
                {"configurable": {"thread_id": thread_id}})
        if found is None:
            raise ValueError(
                f"No checkpoint found for thread {thread_id!r} in {db_path} - "
                f"nothing to resume.")

    # 076: resolve companions after state_dir and before any container starts,
    # so a bad companion fails before the container backend starts. Never at load time -
    # run-status and doctor must keep working without a checkout.
    companions = resolve_companions(
        cfg, base, workspace=Path.cwd(),
        state_dirs=[state_dir, isolation_state_dir(cfg)])
    for companion in companions.companions:
        print(f"[companions] {companion.name} -> {companion.container_path} "
              f"(read-only from {companion.host_path})", flush=True)

    # Startup: probe -> image -> create+start exec container. Dependency
    # installation and build preparation run as ordinary command steps.
    # 042 D3: startup is close-protected - a post-create failure must still
    # reach close() and reap the container it created.
    providers = [*registry.backend_providers, *(backend_providers or ())]
    backends = compose.build_backend_registry(
        providers, descriptors=registry.backend_descriptors)
    if backend_name is not None:
        selection = compose.BackendSelection.resolve(cli=backend_name)
    else:
        selection = compose.resolve_backend_selection(
            cli=getattr(args, "backend", None),
            pipeline=getattr(cfg, "backend", None))
    provider = compose.select_backend(backends, selection.name)
    try:
        workspace_policy = workspace_policy_json(
            cfg, workspace=Path.cwd(), state_dir=state_dir)
        session = provider.open(BackendOpenRequest(
            run_id=thread_id, workspace=str(Path.cwd()),
            state_dir=str(state_dir),
            config=PluginConfig(dict(getattr(cfg, "backend_config", {}) or {})),
            metadata={"pipeline_path": str(cfg_path),
                      "workspace_policy": workspace_policy}))
    except BackendError:
        raise
    except Exception as exc:
        raise BackendExecutionError(
            f"backend {selection.name!r} open failed: {exc}") from exc
    live = compose.LiveBackendSession(
        session, capabilities=getattr(provider, "capabilities", None))
    try:
        live.prepare(PrepareRequest(workspace=str(Path.cwd()),
                                    state_dir=str(state_dir)))
        return _run_pipeline(cfg, base, registry, state_dir, max_attempts,
                             args, viz_bus, live, resolved_secrets,
                             tooling_paths, thread_id, companions)
    finally:
        try:
            report = live.export()
            if report is not None:
                print(f"[backend] export: exported={report.exported} "
                      f"{report.detail}", flush=True)
        finally:
            live.close()


def _build_profile_llms(cfg) -> dict:
    """054 (D7): build the LLM for each profile referenced by any step,
    eagerly, so a missing api_key_env fails at run start, not mid-run.
    Declared-but-unreferenced profiles are shape-validated at load; their
    keys are not checked here."""
    referenced = {step.llm for step in cfg.steps if step.llm is not None}
    return {name: build_llm(cfg.llms[name]) for name in sorted(referenced)}


def _run_pipeline(cfg, base, registry, state_dir, max_attempts, args, viz_bus,
                  sandbox, resolved_secrets, tooling_paths, thread_id,
                  companions=None) -> tuple[bool, int]:
    export_root = getattr(sandbox, "export_root", None)
    engine_allowlist = resolve_engine_allowlist(registry, args)
    # 054 (D7): build the default LLM plus one per profile referenced by any
    # step, eagerly, so a missing api_key_env for a referenced profile fails
    # at run start, not mid-run.
    profile_llms = _build_profile_llms(cfg)
    runtime = Runtime(cfg=cfg, registry=registry, llm=build_llm(cfg.llm),
                      llms=profile_llms,
                      agents_dir=base / cfg.agents_dir, state_dir=state_dir,
                      workspace=Path.cwd(), sandbox=sandbox,
                      sandbox_cwd=Path(export_root) if export_root else None,
                      secrets=resolved_secrets,
                      engine_allowlist=engine_allowlist,
                      companions=companions or CompanionSet(),
                      before_host_action=getattr(
                          sandbox, "before_host_action", None))
    state_dir.mkdir(parents=True, exist_ok=True)

    resume = getattr(args, "resume", None)
    config = {"configurable": {"thread_id": thread_id}}
    db = str(state_dir / CHECKPOINT_DB)
    if resume:
        initial = None  # state (docs/subject/artifacts) comes from the checkpoint
    else:
        _loader, docs, subject, doc_sources = resolve_docs(cfg, base, registry, args)
        # A fresh run owns state_dir: drop cross-run leftovers (a previous
        # failure's last-error.md, stale artifacts) so nothing mistakes
        # them for this run's output. --resume keeps them.
        clear_attempt_artifacts(runtime, exempt_run_scoped=False)
        run = Run.start(subject, cfg.name, max_attempts, run_id=thread_id)
        run.attach_session(sandbox)
        runtime.run = run
        run.state_dir = str(state_dir)
        run.tooling_paths = list(tooling_paths)
        # Only a clean-at-start worktree gets an auto-commit - otherwise the
        # commit could swallow pre-existing changes. Computed BEFORE the
        # checkpointer creates its db under state_dir, which would itself
        # dirty the worktree.
        run.commit_allowed = git_worktree_clean(Path.cwd())
        run.fanout = {
            "id": os.environ.get("FABRIEK_FANOUT_ID", ""),
            "repo": os.environ.get("FABRIEK_FANOUT_REPO", ""),
            "repo_id": os.environ.get("FABRIEK_FANOUT_REPO_ID", ""),
            "branch": os.environ.get("FABRIEK_FANOUT_BRANCH", ""),
            "slug": os.environ.get("FABRIEK_FANOUT_SLUG", ""),
        }
        # The shared run aggregate is the write side of the checkpoint
        # projection; docs/doc_sources ride in the preserved extra keys.
        initial: LoopState = loop_state_from_run_snapshot(
            replace(run.snapshot(),
                    extra={"docs": docs, "doc_sources": doc_sources}))
    bus = viz_bus
    with SqliteSaver.from_conn_string(db) as saver:
        if resume and saver.get_tuple(config) is None:
            raise ValueError(
                f"No checkpoint found for thread {thread_id!r} in {db} - "
                f"nothing to resume.")
        graph = build_graph(runtime, saver)

        if resume:
            checkpoint_state = graph.get_state(config).values
            run = Run.hydrate_from_state(checkpoint_state)
            run.status = RunStatus.RUNNING
            run.attach_session(sandbox)
            runtime.run = run

        if resume and getattr(args, "max_attempts", None):
            # A resumed run takes its state from the checkpoint, so the CLI
            # override computed above would never reach it. Re-apply it to the
            # checkpoint state before the run re-enters.
            graph.update_state(config, {"max_attempts": max_attempts})

        if resume and initial is None:
            snapshot = graph.get_state(config)
            values = snapshot.values
            pending = snapshot.next
            step_names = [s.name for s in cfg.steps]

            def _announce(prefix: list[str], target: str) -> None:
                print(
                    f"[{values.get('subject', '?')}] Resuming: re-running "
                    f"{', '.join(prefix)} before {target}", flush=True)

            if values.get("failed"):
                # A hard-failed run's checkpoint has no pending work - a
                # plain resume would return it untouched and exit silently.
                # Re-enter at the step that failed so the run can complete.
                target = (values.get("failed_step")
                          or values.get("retry_target")
                          or cfg.steps[0].name)
                prefix = _rerun_prefix(cfg, target)
                if prefix:
                    _announce(prefix, target)
                print(
                    f"[{values.get('subject', '?')}] Resuming hard-failed run "
                    f"(thread {thread_id}) - re-entering at step {target!r}. "
                    f"Failure details: {state_dir}/last-error.md",
                    flush=True)
                # Pass only the resume fields, never the full checkpoint
                # state: `notes` and `mechanical_notes` use operator.add, so
                # re-passing them would duplicate their contents.
                initial = {"failed": False, "resume_target": target,
                           "failed_step": None, "resume_prefix": prefix,
                           "failure_class": None,
                           "verdict_retry_counts": {
                               s.name: 0 for s in cfg.steps}}
            elif pending:
                node = pending[0]
                if node == "bump":
                    # Killed between a failure and its retry: replay bump, but
                    # steer its edge into the rerun prelude when one exists.
                    # update_state needs the origin node's edge to keep the
                    # pending bump, so re-derive which step routed to it.
                    target = values.get("retry_target")
                    prefix = _rerun_prefix(cfg, target)
                    if prefix:
                        _announce(prefix, target)
                        origin = None
                        for step in cfg.steps:
                            try:
                                if make_router(runtime, step)(values) == "bump":
                                    origin = step.name
                                    break
                            except Exception:
                                continue
                        delta = {"resume_target": target,
                                 "resume_prefix": prefix}
                        if origin is not None:
                            graph.update_state(config, delta, as_node=origin)
                        else:
                            initial = delta
                elif node in step_names:
                    # Killed mid-step: the pending task would replay in place,
                    # so clear it and start from START when a prelude exists.
                    target = node
                    prefix = _rerun_prefix(cfg, target)
                    if prefix:
                        _announce(prefix, target)
                        delta = {"resume_target": target,
                                 "resume_prefix": prefix}
                        graph.update_state(config, delta, as_node="success")
                        initial = delta

        if bus is None and not getattr(args, "no_viz", True):
            start_state = (initial if initial is not None and not resume
                           else graph.get_state(config).values)
            topology = viz.topology_graph(cfg)
            bus = viz.VizBus()
            if args.viz_port:
                kill_listeners_on_port(args.viz_port, match="fabriek",
                                       cwd=runtime.workspace)
            httpd, _thread = viz.serve_viz(
                bus, topology["mermaid"], start_state["subject"],
                args.viz_port, topology["nodes"], topology["flow"],
                topology["edges"], provider_name(cfg.llm.base_url),
                fanout_url=os.environ.get(FANOUT_LANDING_ENV),
                fanout_id=os.environ.get(FANOUT_ID_ENV))
            bound = httpd.server_address[1]
            url = f"http://127.0.0.1:{bound}"
            if args.viz_port and bound != args.viz_port:
                print(f"viz port {args.viz_port} busy - serving on {url}",
                      flush=True)
            print(f"Live graph viz: {url}", flush=True)
            if (not os.environ.get(FANOUT_ID_ENV)
                    or os.environ.get(FANOUT_AUTO_OPEN_ENV) == "1"):
                webbrowser.open(url)

        try:
            if bus is not None:
                start_state = (initial if initial is not None and not resume
                               else graph.get_state(config).values)
                configured_steps = {step.name for step in cfg.steps}
                run_start = time.monotonic()
                bus.publish({
                    "type": "run_started",
                    "subject": start_state["subject"],
                    "max_attempts": start_state["max_attempts"],
                    "thread_id": thread_id,
                    "attempt": start_state["attempt"],
                    "started_at": time.time(),
                })
                watch = viz.NodeWatch()
                capture = viz.ConsoleCapture(bus, watch)
                capture.attach()
                heartbeat = viz.HeartbeatThread(watch, bus)
                heartbeat.start()
                final = None
                step_starts: dict[str, float] = {}
                try:
                    for part in graph.stream(initial, config,
                                             stream_mode=["tasks", "updates"],
                                             version="v2"):
                        for event in viz.translate(part):
                            if event["type"] == "node_started":
                                watch.start(event["node"])
                                if event["node"] in configured_steps:
                                    emit_step(event["node"])
                                step_starts[event["node"]] = time.monotonic()
                            elif event["type"] == "node_finished":
                                watch.finish(event["node"])
                                if event["node"] in step_starts:
                                    event["elapsed_seconds"] = max(
                                        0, int(round(
                                            time.monotonic()
                                            - step_starts[event["node"]])))
                            bus.publish(event)
                    final = graph.get_state(config).values
                finally:
                    heartbeat.stop()
                    heartbeat.join()
                    if final is None:
                        try:
                            final = graph.get_state(config).values
                        except Exception:
                            final = None
                    if final is not None:
                        final = _persist_terminal_failure(graph, config, final)
                        terminal = _terminal_run(final, runtime.run)
                        success = terminal.status is RunStatus.SUCCEEDED
                        attempts = terminal.attempt
                    else:
                        success = False
                        attempts = 0
                    bus.publish({
                        "type": "run_finished",
                        "success": success,
                        "attempts": attempts,
                        "elapsed_seconds": max(
                            0, int(round(time.monotonic() - run_start))),
                    })
                    capture.detach()
            else:
                final = graph.invoke(initial, config)
                final = _persist_terminal_failure(graph, config, final)
                terminal = _terminal_run(final, runtime.run)
                success = terminal.status is RunStatus.SUCCEEDED
                attempts = terminal.attempt
        except (KeyboardInterrupt, SystemExit) as exc:
            if isinstance(exc, SystemExit) and exc.code not in (143, None):
                raise
            _record_interruption(graph, config, runtime, sandbox)
            raise

    if not success and final is not None:
        if final.get("failed"):
            print(
                f"[{final['subject']}] FAILED after {final['attempt']} "
                f"attempt(s) - hard failure at step "
                f"{final.get('failed_step', 'unknown')!r}; see "
                f"{state_dir}/last-error.md",
                flush=True)
            if final.get("failure_class"):
                print(f"[{final['subject']}] structural failure class: "
                      f"{final['failure_class']}", flush=True)
        else:
            print(f"[{final['subject']}] FAILED after {final['attempt']} "
                  f"attempt(s).", flush=True)
    return success, attempts
