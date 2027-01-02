# fabriek Security Knowledge Base - Index

Repository: `fabriek` - gated, sandboxed, resumable agent loops over a codebase.
Audited scope: `src/fabriek/**` (first-party production code only).

## Architecture

- [Architecture](architecture.md) - zones, data flows, trust boundaries B1-B6, fail-fast availability contract, known weak seams.

## Entities

| Entity | Criticality | One-line summary |
| --- | --- | --- |
| [CLI and Pipeline Configuration](entities/cli_and_pipeline_config.md) | STANDARD | Entrypoint and strict pydantic schema; mount/egress/secret validation lives here. |
| [Sandbox Backend (Docker)](entities/sandbox_backend_docker.md) | CRITICAL | `DockerBackend` + `docker_create_payload`: read-only rootfs, cap-drop ALL, network none, export-only mounts, provision container caveat. |
| [Egress Boundary](entities/egress_boundary.md) | CRITICAL | Allowlist policy + hand-rolled CONNECT proxy container; fail-closed enforcement and its limits. |
| [Workspace Export and Sync-back](entities/workspace_export_syncback.md) | CRITICAL | `.git`-free export, declared-rw sync-back, lane allowlist, symlink handling. |
| [Secrets Management](entities/secrets_management.md) | CRITICAL | Refs in config, values from env/file, `.env*` ban, exact-value output scrubbing. |
| [LLM Provider and Auth](entities/llm_provider_and_auth.md) | STANDARD | `build_llm`, provider wire validation, PKCE and device-flow token files (0600). |
| [Extension and Plugin Loading](entities/extension_plugin_loading.md) | CRITICAL | In-host import of `module:Class`, import audit (not a boundary), sealed host actions, bundled `local` host-execution backend. |
| [Host Boundary and Actions](entities/host_boundary_and_actions.md) | CRITICAL | Orchestrator-install and tooling-integrity guards, trusted `commit` action, scrubbed child env. |
| [Stage Orchestration](entities/stage_orchestration.md) | CRITICAL | Graph nodes, structured vs prose verdicts, single outcome rule, fanout child processes. |
| [Agent Runtime](entities/agent_runtime.md) | CRITICAL | `SandboxTerminalExecutor`, `record_verdict` tool, forbidden-command deny-list, prompt assembly. |
| [Localhost HTTP Surfaces](entities/viz_http_surface.md) | LOW_CRITICALITY | viz/history/SSE servers and OAuth callback; GET-only, no auth, no Host/Origin check. |
| [Run State and Audit](entities/run_state_and_audit.md) | STANDARD | `sandbox-audit.jsonl`, container registry and orphan reaper, egress event merge. |

## Vulnerability classes

| Class | One-line summary |
| --- | --- |
| [CWE-78](vulnerabilities/CWE-78.md) | Shell interpretation of step/agent-influenced commands (`local` backend, host fallback, doctor fix commands). |
| [CWE-22](vulnerabilities/CWE-22.md) | Path traversal and out-of-lane writes; `..` handling in path normalisers and glob allowlists. |
| [CWE-59](vulnerabilities/CWE-59.md) | Agent-created symlinks preserved by export copy and sync-back into the real worktree. |
| [CWE-863](vulnerabilities/CWE-863.md) | Capability decisions: sealed host actions, workspace-resident refusal, `backend: local` and provision bypasses. |
| [CWE-918](vulnerabilities/CWE-918.md) | Egress allowlist bypass: port-less entries, divergent CONNECT parsers, `dial_rewrites`, unproxied provision container. |
| [CWE-94](vulnerabilities/CWE-94.md) | Extension/plugin import is execution; the static import audit is not a boundary. |
| [CWE-200](vulnerabilities/CWE-200.md) | Secrets on `docker` argv, substring-only scrubbing, console/log exposure, unauthenticated loopback data. |
| [CWE-1385](vulnerabilities/CWE-1385.md) | Localhost HTTP services without `Host`/`Origin` validation (DNS rebinding). |
| [Sandbox-Escape](vulnerabilities/Sandbox-Escape.md) | Container hardening regressions: `--cap-add SYS_CHROOT`, raw seccomp paths, provision container, docker socket. |

## How to use this KB

1. Start with [architecture.md](architecture.md) for the zone model and boundaries.
2. Any finding in a sandbox/egress/sync-back path must be checked against the
   entity's stated constraints before being called exploitable.
3. Any proposed hardening must not break the invariants recorded in the entity
   files (fail-fast, deny-by-default, export-only mounts, no host env bleed, no
   workspace-resident imports).