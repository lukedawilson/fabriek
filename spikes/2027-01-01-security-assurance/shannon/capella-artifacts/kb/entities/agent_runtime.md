# Agent Runtime and Terminal Tool

**Files:** `src/fabriek/engine/agents.py`, `src/fabriek/engine/forbidden.py`,
`src/fabriek/engine/brief_prompt.py`, `src/fabriek/engine/brief_coverage.py`,
`src/fabriek/engine/agent_error_guide.py`

**Criticality:** CRITICAL - the LLM's only execution channel.

## Role

`register_sandbox_terminal` re-registers the SDK tool name `terminal` per agent
step with a `SandboxTerminalExecutor`, so **every** agent command becomes one
`Sandbox.run(SandboxExecutionRequest)` - stateless, no persistent shell.

Each call:
1. `command_argv(action.command)` -> `['/bin/sh','-c',cmd]` when metacharacters
   are present, otherwise `shlex.split`.
2. `match_forbidden_command(argv, rules)` - engine-default deny-list
   (`git commit|push|rebase|checkout|reset|tag`, `docker`) merged with the step's
   `forbidden_commands` regexes; no escape hatch for the defaults. A match
   returns a structured observation instead of reaching the sandbox. This is a
   policy layer; the container remains the boundary.
3. `Sandbox.run` with the step's resolved mount set, egress policy, companions,
   timeout (`DEFAULT_TERMINAL_TIMEOUT = 600s`), network flag and allowlist.

`RecordVerdictAction` / the `record_verdict` tool is registered by the engine and
is the structured verdict channel (see
[Stage Orchestration](entities/stage_orchestration.md)). `brief_prompt` /
`brief_coverage` render the engine-owned brief step's prompt and check the
captured digest covers the required sections.

## Constraints

- `agent_error_guide.py` content is injected into every attempt; the doc bundle,
  artifacts, notes and prior verdict feedback all flow into the prompt, so any
  file an earlier step wrote is attacker-influenced text inside the prompt.
- Secrets declared by the step are in the executor's env for the whole attempt.

## Related

- [Sandbox Backend (Docker)](entities/sandbox_backend_docker.md)
- [CWE-78](vulnerabilities/CWE-78.md) - [CWE-863](vulnerabilities/CWE-863.md)
