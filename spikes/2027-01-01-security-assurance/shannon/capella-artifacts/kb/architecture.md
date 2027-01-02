# fabriek - Security-Relevant Architecture

`fabriek` is a single-host CLI engine that runs **agent loops over a git repository**:
a YAML pipeline declares steps (LLM agent steps, mechanical command steps, trusted
host actions), verdicts route the graph, and every boundary is checkpointed. Its
entire security design is: the agent's shell is not trusted; the host process is.

Deployment shape: one Python process (>= 3.12) on Linux / WSL2, invoked from a
checkout, driving a Docker engine (Engine API >= 1.43, Linux containers). No
long-running service, no daemon, no multi-tenant boundary. The only listening
sockets are loopback HTTP servers (viz / history / OAuth callback).

## Zones

| Zone | Contents | Trust |
| --- | --- | --- |
| **Z1 Host process** | `src/fabriek/**` (engine, CLI, plugin loader, commit action, git, `docker` CLI) | Trusted; runs with the operator's uid |
| **Z2 Sandbox container** | agent `terminal` tool, command steps, sandbox actions; mounts the *export* only | **Untrusted** (LLM-influenced) |
| **Z3 Export tree** | `<run state dir>/exports/<id>/` - a `.git`-free copy of the workspace | Untrusted content, engine-owned tree |
| **Z4 Egress boundary** | per-policy proxy container on a per-run `--internal` network | Enforcement point; semi-trusted |
| **Z5 Plugin / extension** | `~/.fabriek/extensions`, installed packages, SDK tool classes | Trusted in-process code (operator-installed) |
| **Z6 Host-only state** | `{isolation.state_dir}` (audit JSONL, container registry, caches), run state dir (checkpoints, artifacts, `last-error.md`) | Trusted; never mounted into Z2 |
| **Z7 Localhost HTTP** | viz live-graph server, history server, OAuth callback | Unauthenticated loopback HTTP |

## Primary data flows

1. **Workspace -> sandbox.** `StepWorkspace.materialise` (`backends/docker/step_workspace.py`)
   copies the repo into the export, excluding `.git`, gitignored paths (resolved
   host-side by `git check-ignore`), declared `caches:` (bind-mounted rw from
   `{state_dir}/caches/<name>` instead), the run state dir, and `sync_excludes:`.
   `docker_create_payload` (`backends/docker/backend.py:389`) then builds the
   container argv: `--read-only`, `--cap-drop ALL`, `--network none` (or the
   per-run internal network), `--user <host uid:gid>`, `--memory/--cpus`,
   `--tmpfs /tmp /root`, and `-v` flags from `mount_set_docker_flags`.
2. **Step execution.** `engine/stages.py` / `engine/agents.py` assemble a
   `SandboxExecutionRequest` (argv, cwd, env, timeout, mount set, egress policy,
   companions) and `DockerBackend._run_profile` pools a container keyed by
   `container_profile_key(mount_set, egress_policy, companions)`, then
   `docker exec`es the command. Git mutations are refused client-side
   (`is_git_mutation`, a policy convenience, *not* the boundary) and by
   `engine/forbidden.py` regex rules for the agent terminal.
3. **Egress.** Network-on steps attach to a per-run `docker network create --internal`
   network and get `HTTP_PROXY`/`HTTPS_PROXY` pointing at a per-policy proxy
   container (`core/execution/egress_proxy.py`), which matches each CONNECT /
   absolute-URI host against the allowlist (`match_target`,
   `egress_policy.py:114`) and logs every decision to a host-side JSONL that is
   merged into the audit log at `close()`. Missing or dead proxy = fail closed
   (AE-SBX-018).
4. **Sandbox -> repo (sync-back).** `sync_back` (`backends/docker/sync_back.py`)
   diff-snapshots export and repo, keeps only declared-rw paths that are not
   `.git`, cache, excluded, or gitignored, checks them against the optional
   `engine-allowlist.yaml` lane boundary, and then copies/deletes in the real
   worktree. `_snapshot` hashes symlinks by link target; copies use
   `shutil.copy2(..., follow_symlinks=False)`.
5. **Secrets.** `engine/secrets.py` resolves refs host-side once per run from the
   `env` or `file` provider, injects only the declaring step's refs into that
   step's exec env, bans `.env*` in the workspace root, and scrubs resolved
   values out of engine-written artifacts, notes, tracebacks and `last-error.md`.
6. **Commit.** `engine/actions.py` `commit` runs `git -c core.hooksPath=<~/.fabriek/state/hooks>`
   so repo hooks never execute, excludes the state dir and tooling paths, and
   only fires when the worktree was clean at run start.
7. **Host boundary.** `engine/hostboundary.py` refuses to run when the engine
   package resolves inside the workspace (`check_orchestrator_install`) or when
   tooling paths are dirty relative to `HEAD` (`check_tooling_integrity`).
   `engine/registry.py` refuses to import any extension/tool module whose file
   resolves under the workspace, and seals the host-action registration path
   after the built-ins are registered.
8. **Plugin loading.** `load_extensions` audits the plugin package's imports
   (`engine/plugin_audit.py`, whose own docstring says it is a best-effort
   accidental-coupling guard, not a security boundary) then imports `module:Class`
   from `~/.fabriek/extensions`. A plugin is trusted in-process code.

## Trust boundaries

- **B1 workspace<->host** - the workspace is agent-writable; the host must never
  import, execute, or read control files from it unverified (hostboundary,
  `_refuse_workspace_resident_file`).
- **B2 container<->host fs** - only the export, declared caches, and read-only
  companions are mounted; state dir and audit/registry are never mounted.
- **B3 container<->network** - default deny; the only route out is the allowlist
  proxy; `network: true` is opt-in per step.
- **B4 export<->repo** - the only agent-influence path into the real worktree, and
  it is filtered by mount mode, excludes, gitignore and the lane allowlist.
- **B5 host<->provider** - LLM API keys live in the host env / 0600 JSON files and
  are only ever handed to the LLM client, never to the sandbox except as
  explicitly declared per-step refs.
- **B6 operator<->plugin** - plugins are trusted by installation, not by audit.

## Availability / uptime requirements

There is no SLA or service uptime requirement; the system is a CLI. The
functional availability contract is **fail fast, never degrade**: a missing
Docker engine, missing image digest, missing secret, dirty tooling, or a dead
egress proxy raises `SandboxError` / `SecretResolutionError` / `HostBoundaryError`
and stops the run rather than continuing unsandboxed (see `AGENTS.md`: silent
fallbacks are forbidden). Crash safety comes from checkpointing plus the orphan
reaper (`reap_orphaned_containers`, pid + process-start matched, registry-only),
so an interrupted run leaves no leaked containers and can be resumed.

## Known weak seams (detail in `vulnerabilities/`)

- Secret values reach the `docker exec -e KEY=VALUE` / `docker run --env KEY=VALUE`
  host argv (visible to local processes) - see [CWE-200](vulnerabilities/CWE-200.md).
- The `setup:` provision container runs with `--network bridge` and no egress
  policy - see [CWE-918](vulnerabilities/CWE-918.md).
- Sync-back reproduces agent-created symlinks into the real worktree - see
  [CWE-59](vulnerabilities/CWE-59.md).
- Loopback viz/history HTTP servers do no Host/Origin validation - see
  [CWE-1385](vulnerabilities/CWE-1385.md).
- The bundled `local` backend plugin executes agent-influenced commands on the
  host with `shell=True` and no sandbox - see
  [CWE-863](vulnerabilities/CWE-863.md) and [CWE-78](vulnerabilities/CWE-78.md).