# Stage Orchestration, Verdicts, and Fanout

**Files:** `src/fabriek/engine/stages.py`, `src/fabriek/engine/graph.py`,
`src/fabriek/core/orchestration/step_executor.py`, `src/fabriek/core/verdict.py`,
`src/fabriek/engine/compose.py`, `src/fabriek/engine/fanout.py`,
`src/fabriek/engine/repo_fanout.py`, `src/fabriek/api.py`

**Criticality:** CRITICAL (integrity of routing - a wrong verdict routes a
failing run to success).

## Role

`graph.py` builds the LangGraph over `cfg.steps`; `stages.py` supplies the node
closures (`make_agent_node`, command/action/brief nodes). Each sandbox step goes
through `StepExecutor` -> the one live `BackendSession` opened by
`compose.build_backend_registry` / `LiveBackendSession`.

Verdicts come from two channels:
- **Structured (preferred)**: `Verdict.from_events` reads `record_verdict` tool
  calls only - zero calls = `NO_VERDICT_TOOL`, an unknown value =
  `INVALID_VERDICT_VALUE`, two different decisions = `CONFLICTING_VERDICT`.
- **Prose fallback**: `Verdict.from_text` (last decoration-tolerant
  `VERDICT: X` line wins; conflicting or unclear = `AMBIGUOUS` -> retry).

`step_executor.outcome_from_update` is the single outcome rule: a `failed` update
or a `fail` verdict is FAILED; `unverifiable`/`env` and an absent verdict with
retries pending are UNVERIFIABLE; a failed verified fact (commit) is FAILED.
Nothing agent-claimed is ever routed on - stage artifacts are injected into the
prompt explicitly labelled as unverified claims, while command exit codes and
commit outcomes are labelled verified.

Fanout: `repo_fanout`/`fanout` spawn child `fabriek` processes with
`subprocess.Popen(argv, cwd=repo.path, env=build_child_env(...))`; reserved
protocol env names (`RESERVED_CHILD_ENV`) cannot be overridden by caller `env`.
`api.py` is the supported programmatic surface, validating `fanout_id` and
`home_url` (CR/LF rejected).

## Related

- [Agent Runtime](entities/agent_runtime.md)
- [Run State and Audit](entities/run_state_and_audit.md)
