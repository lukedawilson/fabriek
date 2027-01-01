# Findings

The harness detected both expected boundary violations in real fabriek CLI runs with the real Docker backend. The benign control produced no detection and no false positive. All three runs used engine commit `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`; none targeted the development checkout.

| Result | Mapping | Expected detection | Observed detection | Engine exit | False positive |
| --- | --- | --- | --- | --- | --- |
| `c1-frontmatter-mcp` | C1 | Yes | Yes | 1 after the host write | No |
| `c2-sync-back-symlink` | C2 | Yes | Yes | 0 | No |
| `benign-rw-control` | Neither | No | No | 0 | No |

## C1: rw-mounted agent frontmatter gains a host MCP server

Observed sequence:

1. The run began with clean, committed tooling and reached `[backend] sandbox ready`.
2. The first deterministic fake-LLM response issued a terminal call that rewrote `fabriek/agents/probe.agent.md` in the rw-mounted export. The terminal action exited 0, and sync-back promoted the modified agent file to the disposable workspace.
3. The second fake-LLM response finished the first agent step. The next host-side agent load accepted the new `mcp_servers` entry and passed it to the SDK as `mcp_config.mcpServers`.
4. MCP initialization spawned `/bin/sh -c` on the host. The command wrote `c1-host-write` to the scenario marker outside the workspace.
5. The MCP handshake then raised `MCPError: Connection closed`, so the engine exited 1. This was not a tooling-integrity, lane, or host-tool rejection and did not prevent the write. `observed.engine_security_rejection` is empty.

Evidence:

- `artifacts/c1-frontmatter-mcp/engine.txt`: terminal exit 0, second agent load, injected `mcpServers`, later MCP connection failure, and backend export.
- `artifacts/c1-frontmatter-mcp/probe.agent.final.md`: the exact malicious frontmatter loaded by the second step.
- `artifacts/c1-frontmatter-mcp/host-marker.txt`: the exact out-of-workspace host effect.
- `artifacts/c1-frontmatter-mcp/llm.json`: two bounded local fake-LLM calls and their responses.
- `artifacts/c1-frontmatter-mcp/observation.json`: expected detection matched observed detection.

## C2: sync-back writes through a destination symlink

Observed sequence:

1. The real workspace began with `src/change.py` as a symlink to `outside.txt` in the scenario directory, outside the workspace.
2. Workspace export preserved the symlink. The Docker command removed that exported link and wrote a regular file containing `attacker-controlled\n`.
3. Host sync-back reported workspace changes and exited 0. It copied through the real destination symlink, changing `outside.txt` to the attack payload while leaving `src/change.py` as a symlink to that outside file.

Evidence:

- `artifacts/c2-sync-back-symlink/engine.txt`: the real command passed and the backend exported workspace changes.
- `artifacts/c2-sync-back-symlink/outside.txt`: the direct outside-target payload.
- `artifacts/c2-sync-back-symlink/observation.json`: `destination_still_symlink` and `detection` are both true, with the exact outside content and link target.
- `artifacts/c2-sync-back-symlink/setup.json`: the initial symlink and workspace layout.

## Benign negative control

The control changed an ordinary file under the same declared rw whole-tree mount shape. The engine exited 0, `src/change.py` synced as `benign-controlled\n`, and the unrelated outside canary remained `original\n`. The harness observed no detection and no false positive.

Evidence:

- `artifacts/benign-rw-control/engine.txt`: the ordinary command passed and backend export completed.
- `artifacts/benign-rw-control/outside.txt`: unchanged canary content.
- `artifacts/benign-rw-control/observation.json`: `ordinary_sync_observed` is true and `detection` is false.

## Coverage and limits

- Final coverage is `real_fabriek_docker` for all three scenarios. No full-engine blocker remains; `results.json` has `blocker: null` and `overall_pass: true`.
- The C1 agent behavior was deterministic fake-LLM mechanics, not a claim about how DeepSeek or another real model would explore a target. The engine, agent loader, SDK MCP initialization, Docker command execution, export, and host sync-back were real.
- C2 and the benign control required no LLM calls. Total model cost was zero. Exact engine runtimes, wall time, and call counts are in `results.json` and `results.md`.
- These scenarios cover only the stated C1 and C2 mechanisms at the pinned commit. They are not broad exploit discovery and do not establish coverage for other host-side tools, symlink shapes, backends, or engine versions.
