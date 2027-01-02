# THREAT_MODEL  -  fabriek

## 1. System Overview Summary

`fabriek` is a single-host CLI engine that runs **gated, checkpointed agent loops over a git repository**. A YAML pipeline declares steps  -  LLM **agent steps**, mechanical **command steps**, and trusted **host actions**  -  and step verdicts route the graph. Its entire security design reduces to one sentence: **the agent's shell is not trusted; the host process is.**

Deployment shape (from `architecture.md`): one Python process (>= 3.12) on Linux / WSL2, invoked from a checkout by an operator, driving a local Docker engine (Engine API >= 1.43, Linux containers). There is **no long-running service, no daemon, and no multi-tenant boundary**. The only listening sockets are loopback HTTP servers (viz live-graph, history, OAuth callback). Crash safety comes from checkpointing plus a pid/start-time-matched orphan reaper, so an interrupted run resumes rather than degrades.

### Zone model

| Zone | Contents | Trust |
| --- | --- | --- |
| **Z1 Host process** | `src/fabriek/**`  -  engine, CLI, plugin loader, commit action, git, `docker` CLI | Trusted; runs with the operator's uid |
| **Z2 Sandbox container** | agent `terminal` tool, command steps, sandbox actions; mounts the *export* only | **Untrusted** (LLM-influenced) |
| **Z3 Export tree** | `<run state dir>/exports/<id>/`  -  `.git`-free copy of the workspace | Untrusted content, engine-owned tree |
| **Z4 Egress boundary** | per-policy proxy container on a per-run `--internal` network | Enforcement point; semi-trusted |
| **Z5 Plugin / extension** | `~/.fabriek/extensions`, installed packages, SDK tool classes | Trusted in-process code (operator-installed) |
| **Z6 Host-only state** | `{isolation.state_dir}` (audit JSONL, container registry, caches), run state dir (checkpoints, artifacts, `last-error.md`) | Trusted; never mounted into Z2 |
| **Z7 Localhost HTTP** | viz live-graph server, history server, OAuth callback | Unauthenticated loopback HTTP |

### Primary data flows

1. **Workspace -> sandbox.** `StepWorkspace.materialise` (`backends/docker/step_workspace.py`) copies the repo into the export, excluding `.git`, gitignored paths (resolved host-side by `git check-ignore`), declared `caches:` (bind-mounted rw from `{state_dir}/caches/<name>` instead), the run state dir, and `sync_excludes:`. `docker_create_payload` (`backends/docker/backend.py:389`) then builds the container argv: `--read-only`, `--cap-drop ALL`, `--network none` (or the per-run internal network), `--user <host uid:gid>`, `--memory/--cpus`, `--tmpfs /tmp /root`, and `-v` flags from `mount_set_docker_flags`.
2. **Step execution.** `engine/stages.py` / `engine/agents.py` assemble a `SandboxExecutionRequest` (argv, cwd, env, timeout, mount set, egress policy, companions) and `DockerBackend._run_profile` pools a container keyed by `container_profile_key(mount_set, egress_policy, companions)`, then `docker exec`s the command. Git mutations are refused client-side (`is_git_mutation`, a policy convenience, *not* the boundary) and by `engine/forbidden.py` regex rules for the agent terminal.
3. **Egress.** Network-on steps attach to a per-run `docker network create --internal` network and get `HTTP_PROXY`/`HTTPS_PROXY` pointing at a per-policy proxy container (`core/execution/egress_proxy.py`), which matches each CONNECT / absolute-URI host against the allowlist (`match_target`, `egress_policy.py:114`) and logs every decision to a host-side JSONL merged into the audit log at `close()`. Missing or dead proxy = fail closed (`AE-SBX-018`).
4. **Sandbox -> repo (sync-back).** `sync_back` (`backends/docker/sync_back.py`) diff-snapshots export and repo, keeps only declared-rw paths that are not `.git`, cache, excluded, or gitignored, checks them against the optional `engine-allowlist.yaml` lane boundary, then copies/deletes in the real worktree. `_snapshot` hashes symlinks by link target; copies use `shutil.copy2(..., follow_symlinks=False)`.
5. **Secrets.** `engine/secrets.py` resolves refs host-side once per run from the `env` or `file` provider, injects only the declaring step's refs into that step's exec env, bans `.env*` in the workspace root, and scrubs resolved values out of engine-written artifacts, notes, tracebacks and `last-error.md`.
6. **Commit.** `engine/actions.py` `commit` runs `git -c core.hooksPath=<~/.fabriek/state/hooks>` so repo hooks never execute, excludes the state dir and tooling paths, and only fires when the worktree was clean at run start.
7. **Host boundary.** `engine/hostboundary.py` refuses to run when the engine package resolves inside the workspace (`check_orchestrator_install`) or when tooling paths are dirty relative to `HEAD` (`check_tooling_integrity`). `engine/registry.py` refuses to import any extension/tool module whose file resolves under the workspace, and seals the host-action registration path after built-ins register.
8. **Plugin loading.** `load_extensions` audits the plugin package's imports (`engine/plugin_audit.py`, which describes itself as a best-effort accidental-coupling guard, *not* a security boundary) then imports `module:Class` from `~/.fabriek/extensions`. A plugin is trusted in-process code.

---

## 2. Deployment Intent

**Intent: PRODUCTION**

Verdict basis  -  the PRODUCTION-signal checklist was run from scratch against the current KB, and **every** sample/test signal is absent:

| # | Check | Result |
| --- | --- | --- |
| 1 | No entity classified `CRITICAL` or `STANDARD` | **FALSE**  -  8 of 12 entities carry `CRITICAL` or `STANDARD` (sandbox backend, egress boundary, export/sync-back, secrets, plugin loading, host boundary, stage orchestration, agent runtime, CLI config, run state) |
| 2 | Architecture names no externally-reachable service / deployment descriptor | **FALSE**  -  Docker engine, per-run docker networks, proxy containers, DSH engine API >= 1.43, loopback `--viz-port` HTTP servers, OAuth callback server |
| 3 | KB describes no installable package or runtime entrypoint | **FALSE**  -  `fabriek <pipeline>` CLI (`engine/cli.py`, `src/fabriek/__main__.py`), `fabriek doctor/init/upgrade/containers`, `src/fabriek/api.py` public programmatic surface |
| 4 | Every referenced path under test/sample dirs only | **FALSE**  -  all paths under `src/fabriek/**` (production source root) |
| 5 | No real untrusted input crosses a boundary into privileged logic | **FALSE**  -  LLM-influenced commands in Z2, workspace->worktree sync-back (B4), workspace->host import guards (B1), network egress (B3) |

Additionally, the KB states an explicit operational contract that only exists for a shipped product: **fail fast, never degrade** (`SandboxError` / `SecretResolutionError` / `HostBoundaryError` instead of unsandboxed continuation), digest-pinned image verification, and audit-log integrity requirements. Downstream agents must treat this repository as production code: **no finding may be marked `SAMPLE_OR_TEST`.**

---

## 3. Trust Boundaries

### B1  -  Workspace <-> Host (`engine/hostboundary.py`, `engine/registry.py`)
- **Untrusted side:** the workspace / checked-out repo  -  agent-writable, and the place pipeline files, `agents_dir`, `additional_files`, `aidlc-docs/`, `tools/` come from.
- **Trusted side:** Z1 host process code.
- **Enforcement cited in KB:** `check_orchestrator_install` (refuse when `fabriek.__file__` resolves inside the workspace), `check_tooling_integrity` (refuse when `tooling_rel_paths` are dirty vs `HEAD`), `_refuse_workspace_resident_file` (**before** `importlib.import_module`, because import *is* execution), and `Registry.add_backend`/`add_tool` residency re-checks.
- **Residual weakness:** the guards are all *pre-flight*  -  anything the workspace can change **after** the check but **before** the read/import is unprotected; the KB explicitly notes the plugin import audit is not a boundary. Also `registry` seals host actions only for the built-in registry, and `audit_ref` only scans the top-level package of the extension ref.
- **Relevant entities:** [Host Boundary and Actions](entities/host_boundary_and_actions.md), [Extension and Plugin Loading](entities/extension_plugin_loading.md), [CLI and Pipeline Configuration](entities/cli_and_pipeline_config.md).

### B2  -  Container <-> Host filesystem (`backends/docker/backend.py`, `core/execution/mounts.py`)
- **Untrusted side:** Z2 sandbox container; the export tree (Z3) is untrusted *content* in an engine-owned tree.
- **Enforcement:** only the export, declared caches (bind-mounted **rw** from `{state_dir}/caches/<name>`), and read-only companions (`/companions/<name>`) are mounted; `--read-only`, `--cap-drop ALL`, `--user uid:gid`, `--tmpfs /tmp /root`. State dir, audit log, container registry and `egress-events-*.jsonl` are **never** mounted into Z2; the docker socket is never mounted.
- **Residual weakness:** the export root is mounted **rw whole-tree** unless the step declares subpaths (a declaration of `.` rw means "everything not excluded"); caches write straight to the host; `--cap-add SYS_CHROOT` is added whenever *any* seccomp profile is configured, and `isolation.seccomp_profile` accepts a raw host path; the **provision** container (`docker_provision_payload`) runs `setup:` hooks with **writable rootfs**, `--network bridge`, the export rw, and no egress policy.
- **Relevant entities:** [Sandbox Backend (Docker)](entities/sandbox_backend_docker.md), [Workspace Export and Sync-back](entities/workspace_export_syncback.md), `vulnerabilities/Sandbox-Escape.md`.

### B3  -  Container <-> Network (`core/execution/egress_policy.py`, `core/execution/egress_proxy.py`)
- **Untrusted side:** any socket the agent opens inside Z2; attacker-chosen destination hostnames and ports.
- **Enforcement:** default `--network none`; `network: true` is opt-in per step; the only sanctioned route out is the per-policy proxy container on a per-run `--internal` network. `match_target` (`egress_policy.py:114`) is deny-by-default **exact** hostname matching with an optional port; no wildcards, no suffix matching. Fail closed (`AE-SBX-018`) when the proxy is absent or dead.
- **Residual weakness (all KB-stated):** port-less allowlist entries match **any** port on the host; IPv6/bracketed forms are split by two divergent parsers (proxy defaults port 443, policy returns `(host, None)`); `dial_rewrites` makes an allowlisted hostname a redirection primitive; other containers on the internal network are still reachable; the **provision** container bypasses the boundary entirely; the enforcement event file is written by the enforcement point itself, so audit integrity for egress is self-attested.
- **Relevant entities:** [Egress Boundary](entities/egress_boundary.md), `vulnerabilities/CWE-918.md`.

### B4  -  Export <-> Real repository (`backends/docker/sync_back.py`, `engine/allowlist.py`, `core/paths.py`)
- **Untrusted side:** the export tree the agent could write to.
- **Enforcement:** diff-snapshot classify -> `_declared` filter (`.git`, caches, `sync_excludes:`, gitignored, declared-rw prefix) -> optional `engine-allowlist.yaml` lane boundary (`lane_violations` -> `SandboxError`) -> `copy2(..., follow_symlinks=False)` / `unlink`. Sync-back is skipped entirely if a stop/cancel arrived mid-exec (`self._stop`).
- **Residual weakness:** `_snapshot` hashes symlinks by link target and `copy2(follow_symlinks=False)` **reproduces agent-created symlinks** (including targets outside the repo) into the real worktree; the `.git` exclusion and `_declared` filter use a normalser that drops empty and `.` but does **not** strip `..`; `path_excluded`/`path_allowed` use `fnmatch.fnmatchcase` where `*` spans `/`; **absent allowlist = unrestricted**; `_validate_declared_path(..., allow_wildcards=True)` lets wildcard segments skip the `..`/`.git` literal checks so a glob like `../**` reaches matching.
- **Relevant entities:** [Workspace Export and Sync-back](entities/workspace_export_syncback.md), `vulnerabilities/CWE-22.md`, `vulnerabilities/CWE-59.md`.

### B5  -  Host <-> Provider (`engine/secrets.py`, `engine/llm.py`, `engine/claude_auth.py`, `engine/copilot_auth.py`)
- **Untrusted side:** the provider (third-party LLM API), and any local observer of the host process.
- **Enforcement:** API keys live in host env or 0600 JSON files (`~/.fabriek/auth/*.json`, outside the workspace) and are handed only to the LLM client; `SecretSpec` accepts **locators only**, fail-fast on missing key (never a fallback variable); `step_secret_env` injects **only** the declaring step's refs; `.env*` banned at workspace root; `redact_values` applied to engine-written outputs.
- **Residual weakness:** resolved values reach `docker exec -e KEY=VALUE` / `docker run --env KEY=VALUE`  -  i.e. **the host argv**, readable by other local processes; the Claude token exchange shells out to `curl` with the authorization code in `argv`; scrubbing is **exact-value substring** replacement only (misses base64/split/URL-encoded values and raw console output); a step that declares a secret puts its value inside the sandbox, where the agent can read and exfiltrate it within its egress policy; `api_key_env` is also added to `child_env` for host subprocesses.
- **Relevant entities:** [Secrets Management](entities/secrets_management.md), [LLM Provider and Auth](entities/llm_provider_and_auth.md), `vulnerabilities/CWE-200.md`.

### B6  -  Operator <-> Plugin (`engine/registry.py`, `engine/plugin_audit.py`, `plugin/*`, `plugins/local/*`)
- **Trust model:** plugins are trusted **by installation**, not by audit. `plugin_audit` is explicitly a best-effort accidental-coupling guard; `audit_ref` scans only the top-level package and anything not resolvable as a file (namespace packages, zip imports, compiled extensions) passes silently; `audit_provider` exempts anything under `fabriek.backends.*` as a trusted built-in.
- **Enforcement that does hold:** explicit `module:Class` list (no discovery), workspace-residency refusal before import, `seal_host_actions()` closing `add_action` after built-ins so consumer extensions must use `add_sandbox_action`.
- **Residual weakness:** the bundled **`local` backend** runs step command strings **on the host** with `subprocess.Popen(command, shell=True, env={**os.environ, **step_env})`, no sandbox, no mounts, no egress policy, and `prepare()` returns the real workspace. Selected by `--backend local` or a pipeline `backend: local`. `BackendSelection.resolve` just takes the name  -  no marker, warning gate, or capability check that the command is agent-influenced.
- **Relevant entities:** [Extension and Plugin Loading](entities/extension_plugin_loading.md), `vulnerabilities/CWE-94.md`, `vulnerabilities/CWE-863.md`, `vulnerabilities/CWE-78.md`.

### B7  -  Loopback HTTP <-> Browser / local processes (Z7) (`viz/server.py`, `engine/claude_auth.py`)
- **Untrusted side:** any page in the operator's browser (DNS rebinding against `127.0.0.1`) and any local process.
- **Enforcement:** binds `127.0.0.1` only (`ThreadingHTTPServer`); `do_GET` only, 405 for POST/PUT/PATCH/DELETE/HEAD/OPTIONS; `/vendor/<name>` manifest-pinned flat names (`_VENDOR_NAME_RE`, no `/`); `_RUN_ID_RE` on `/history/<run>/data`; `_header_safe` on `Location`; `html.escape(quote=True)` on `home_url`; console lines capped at `MAX_LINE`; SSE state event whitelisted; `esc()` in `runs.js` before `innerHTML`.
- **Residual weakness:** **no authentication and no `Host`/`Origin` validation**, no CSP / `X-Content-Type-Options` / framing headers. Everything readable is exposed: run history, repo paths, artifact prose, verdicts, and `/events`  -  the agent's raw console stdout/stderr stream.
- **Relevant entities:** [Localhost HTTP Surfaces](entities/viz_http_surface.md), `vulnerabilities/CWE-1385.md`.

---

## 4. Threat Actors & Vectors

### TA-1  -  LLM-Influenced Sandbox Attacker (prompt-injected agent)
- **Profile:** not a human  -  the agent loop itself, whose instructions are derived from *attacker-influenced text*: the repo contents, the doc bundle, artifacts and notes written by earlier steps, and prior verdict feedback, all of which flow into the prompt (`entities/agent_runtime.md`). Whoever plants text in the repository (upstream contributor, dependency README, PR branch) controls this actor's goals.
- **Capability:** arbitrary argv/shell inside Z2 via the `terminal` tool (`command_argv` builds `['/bin/sh','-c',cmd]` on metacharacters), arbitrary file writes within the rw mount set, arbitrary sockets within its egress policy, and arbitrary stdout.
- **Boundaries reachable:** **B2** (container<->host fs), **B3** (egress), **B4** (export<->repo, via a rw mount), **B5** (its own declared secret refs).
- **Vectors:** write into the export/shared caches; plant symlinks; probe the egress proxy with alternate host/port forms; encode stolen secrets before exfiltration; emit secret values on stdout to reach the console stream.
- **Note:** `engine/forbidden.py` regex rules and `is_git_mutation` are policy conveniences over command *text*, bypassable (`/bin/sh -c`, quoting, path prefixes)  -  **the container is the boundary**, not the deny-list.

### TA-2  -  Malicious Workspace / Repository Content Author
- **Profile:** a contributor able to land files in the repo or pipeline: `.env*` files, `.git/hooks/*`, `.gitignore` entries, `agents_dir` / `additional_files` / `tools/` content, `engine-allowlist.yaml`, `setup:` hooks, `seccomp_profile` paths, `.env.example` bypass names.
- **Boundaries reachable:** **B1** (workspace<->host), **B4**, **B5** (`.env*` ban is root-only and filename-based).
- **Vectors:** get a file imported/executed by the host (workspace-resident module / dirty tooling defeated by a clean-`HEAD` commit); a repo git hook that would execute on commit (mitigated only by `-c core.hooksPath=`); gitignored paths influencing export materialisation; a `setup:` provision hook with unrestricted egress.
- **Explicit control:** `check_orchestrator_install` + `check_tooling_integrity` are the guards; they are the thing to verify is not bypassable.

### TA-3  -  Local Host Attacker (other local user / co-resident process)
- **Profile:** another uid on the host (or an observer with `/proc` read access) watching process arguments and loopback ports; plus a browser on the host driven by a remote page.
- **Boundaries reachable:** **B5** (host argv), **B7** (loopback HTTP).
- **Vectors:** read resolved secret values out of `docker exec -e KEY=VALUE` / `docker run --env KEY=VALUE` argv (`/proc/<pid>/cmdline`, `ps`, auditd); read the `curl` argv of the Claude token exchange; poll `/history/data`, `/history/<id>/data`, `/stats/data`, `/events`; DNS-rebind a remote hostname to `127.0.0.1` to read those endpoints same-origin.
- **Note:** same-uid co-resident processes are already inside Z1; the interesting case is cross-uid `/proc` and cross-origin browser reads.

### TA-4  -  Malicious or Compromised Plugin / Extension
- **Profile:** code installed into `~/.fabriek/extensions` (or a pip package supplying a backend/tool), or a plugin whose own dependency chain is hijacked.
- **Capability:** full in-process code execution with the operator's uid once imported.
- **Vectors:** bypass `plugin_audit` via a non-literal import target, a namespace package, a zip import, or a compiled extension (`find_spec` returns no files); sit inside `fabriek.backends.*` to skip `audit_provider`; register a tool class invoked by the agent runtime inside the host process; exploit the pre-existing `import` path in `onboarding/checks.HostProbes.extension_imports` which imports refs **before** any residency or audit check.
- **Trust statement:** plugins are operator-installed, thereby trusted  -  but any *enforcement gap* that lets a workspace-planted module reach that import path is a B1/B6 violation and in scope.

### TA-5  -  Egress / SSRF Adversary (remote destination or network peer)
- **Profile:** a remote system the agent can reach, or a container on the per-run internal network.
- **Vectors:** exploit port-less allowlist entries to open raw TCP to any port on an allowlisted host (`CONNECT registry.npmjs.org:22`); exploit divergent IPv6/bracketed-parser fallbacks so a target is *matched* as one thing and *dialled* as another; use a `dial_rewrites` entry as a redirection primitive; use the provision container's plain `bridge` network, which has no proxy and no policy; reach other containers on the internal network.
- **Boundaries reachable:** **B3**.

### TA-6  -  Operator Misconfiguration / Footgun (insider, non-malicious)
- **Profile:** the operator who selects `--backend local` / `backend: local`, sets `isolation.seccomp_profile` to a raw host path, attaches `setup:` hooks, writes a permissive `engine-allowlist.yaml` (or none), or starts the viz server on a non-loopback interface.
- **Why it is a threat actor:** these are **authorization decisions** that remove the sandbox (CWE-863), and the KB states there is no marker, gate, or capability check for the `local` backend. Their effect is indistinguishable from TA-1 reaching Z1.

---

## 5. High-Risk Assets

| Asset | Where | Why an attacker wants it | Primary boundary |
| --- | --- | --- | --- |
| **Operator credentials / LLM API keys** | host env, `~/.fabriek/auth/*.json` (0600), `file`-provider secrets | Direct monetisable exfiltration; enables provider abuse | B5 |
| **Real git worktree and commit history** | the checkout, plus `commit` action | Arbitrary code lands in a trusted repo; a planted symlink is staged by `git add -A` and later followed by a host-side consumer (operator, CI, next run's `additional_files:` read) | B4 |
| **Host process execution privilege (operator uid)** | Z1  -  `local` backend, provision container, plugin import, host fallback in `stages.execute_command` | Full host compromise: no sandbox, no mounts, no egress policy | B1, B2, B6 |
| **Sandbox boundary integrity** | `docker_create_payload`, seccomp profile, docker socket adjacency | Any escape converts an LLM-influenced command into host execution | B2 |
| **Audit trail and resume state** | `sandbox-audit.jsonl` (rotated past 5 MB), `container-registry.jsonl`, egress event JSONL, checkpoints, `last-error.md` | Tampering hides agent action; a forged verdict routes a failing run to success | B2, B4; `stage_orchestration` integrity |
| **Verdict / routing integrity** | `Verdict.from_events`, `Verdict.from_text`, `step_executor.outcome_from_update` | A wrong verdict routes a failing run to success  -  the KB's stated CRITICAL integrity property | engine-internal |
| **Egress allowlist truth** | `egress_policy.match_target`, proxy event log | Bypass = unnoticed exfiltration channel; a self-written event log is not independent evidence | B3 |
| **Run history, artifacts, console stream** | viz/history HTTP (Z7) | Artifact prose and raw console output can contain anything the sandbox printed, including step-declared secrets | B7 |

### Availability targets and tiers

The KB states plainly: **no SLA or service uptime requirement  -  the system is a CLI**, and the functional contract is *fail fast, never degrade*. Thus no asset is a 24/7 operational dependency. Tiers assigned from the KB:

| Availability target | Tier | KB rationale |
| --- | --- | --- |
| Live run integrity / sandbox enforcement (make the run **stop** rather than continue unsandboxed) | **STANDARD** | Important operation; interruption is tolerable and recoverable  -  checkpointing plus the pid/start-time-matched orphan reaper let an interrupted run resume, and fail-fast is the designed behaviour. Any degradation of the fail-closed posture (e.g. continuing without a proxy instead of `AE-SBX-018`) is an **integrity** defect, not an availability one. |
| Loopback viz / history servers, OAuth callback (`--viz-port`, default 8321) | **LOW_CRITICALITY** | Explicitly rated so in the entity; a non-blocking observability utility, a mild annoyance if down, and no mutation surface (GET-only). |
| Egress proxy container availability | **STANDARD** | Its absence fails the run closed (`AE-SBX-018`); short downtime is tolerable because the run aborts rather than leaks. |
| Orphan reaping / container registry hygiene | **LOW_CRITICALITY** | Housekeeping utility; leaked containers are a resource annoyance, and unregistered-but-labelled objects are surfaced rather than auto-reaped. |
| No `CRITICAL` availability target exists in this KB |  -  | Verified: nothing in `architecture.md` or `entities/*.md` claims a 24/7 operational service. The entity *criticality* ratings are **security** criticality, not availability. |

---

## 6. Cross-Boundary Attack Chains (highest-value hypotheses for downstream stages)

1. **Prompt injection -> export write -> sync-back -> host-trusted artefact.** Repo/artifact text (TA-2/TA-1) instructs the agent to write to a rw-mounted path; `_declared` admits it; `sync_back` copies it into the real worktree; `commit` stages it with `git add -A`. Sub-variant: the planted object is a **symlink** pointing outside the repo (CWE-59), followed later by a host-side reader.
2. **Declared secret -> sandbox env -> egress exfiltration.** A step declares a secret ref; the value is in the sandbox env for the whole attempt (`entities/agent_runtime.md`); the agent reads it and exfiltrates within its egress policy, or simply prints it to the console stream that `ConsoleCapture` tees to the browser and to the operator's terminal  -  outside `redact_values` coverage.
3. **Secret ref -> `docker exec -e KEY=VALUE` -> host argv.** Any resolved secret for a step lands in the host process argv; a cross-uid local observer reads it from `/proc/<pid>/cmdline` (CWE-200). Same shape for the `curl` argv in the Claude token exchange.
4. **Remote page -> DNS rebinding -> `127.0.0.1` viz/history -> run history and console output.** No `Host`/`Origin` check and no auth on Z7 (CWE-1385). GET-only limits this to disclosure, not mutation.
5. **Pipeline YAML -> `backend: local` -> agent-influenced command on the host with `shell=True` and full `os.environ`.** Trust-boundary collapse from Z2 to Z1, with no gate (CWE-863 + CWE-78).
6. **Provision container -> unrestricted egress and writable rootfs.** `setup:` hooks run with `--network bridge`, no proxy, no policy; the one path that leaves the sandbox network posture and the egress allowlist (CWE-918, Sandbox-Escape).
7. **Port-less / IPv6 allowlist entry -> raw TCP tunnel off-allowlist.** `TargetEntry(host=..., port=None)` matches any port; two parsers with different fallbacks; `dial_rewrites` as a redirection primitive (CWE-918).
8. **Workspace-resident module / pre-audit import -> host code execution.** `onboarding/checks.HostProbes.extension_imports` imports refs before residency/audit; `audit_ref` covers only the top-level package and misses non-file-resolvable modules; `fabriek.backends.*` is exempt from `audit_provider` (CWE-94, CWE-863).
9. **Verdict channel manipulation.** Prose fallback (`Verdict.from_text`, last decoration-tolerant `VERDICT: X` line wins) versus the structured `record_verdict` channel; stage artifacts injected into prompts are labelled unverified claims  -  check that nothing agent-claimed ever routes a node.

---

## 7. Assumptions and Out-of-Model

- Single host, single operator, **no multi-tenant boundary**. The operator is trusted; the Docker daemon is trusted.
- Plugins in `~/.fabriek/extensions` are trusted **by installation**, not by audit  -  the KB says so explicitly. Findings must target *enforcement gaps* (pre-audit imports, exemption rules, workspace-residency bypass), not "plugins can run code".
- Compromise of an attacker who already has the operator's uid **and** full host access is out of model; cross-uid argv/`/proc` exposure, browser-origin reads, and any path from Z2/Z3 into Z1 are **in** model.
- No WAF, gateway, framework auto-sanitisation or upstream service is assumed anywhere. A defence not citable at a `file:line` in this repo does not exist.
- `engine/forbidden.py`, `is_git_mutation`, and `plugin_audit.py` are policy conveniences, **not** boundaries (their own docstrings say so)  -  do not cite them as containment.
- **Committed secrets are out of scope** for this pass: hardcoded passwords, API keys, private keys, tokens and connection strings are handled by a separate secret-scanning pipeline (CWE-798/259/321/256/260/547 are rejected outright). In scope is what the code *does* with a secret at runtime  -  argv exposure, logging, URL placement, third-party transmission, weak crypto, missing or bypassable authz.
- Test code, build/config scripts (except security-relevant infrastructure config), vendored third-party code, generated code, and documentation are not audited.

---

## 8. Invariants Downstream Agents Must Not Break

Recorded from the entity files so proposed hardening does not regress the design:

- **Fail fast, never degrade.** A missing Docker engine, missing image digest (`AE-SBX-007`), missing secret, dirty tooling, or dead egress proxy must raise and stop the run, never continue unsandboxed (`AE-SBX-018`).
- **`match_target` stays exact-match.** No substring, suffix or `endswith` allowance; a port-less entry matching any port is a defect to fix, not a feature to lean on.
- **Export-only mounts; state dir and audit never mounted into Z2; docker socket never mounted.** No `--privileged`, no `--network host`, no `--pid=host`, no writable rootfs, no `--cap-add` beyond the single documented `SYS_CHROOT` case.
- **`os.walk(followlinks=False)` everywhere over agent-writable trees; `copy2(..., follow_symlinks=False)`.** Never resolve a symlink from the untrusted tree against the host filesystem.
- **No host env bleed** into the sandbox (`resolve_sandbox_env` starts from `SANDBOX_ENV_BASE`).
- **No discovery for extensions**  -  the explicit `module:Class` list is the control; never import a module merely to *check* it (resolve origin with `importlib.util.find_spec`).
- **Keep the reaper asymmetry:** registry-gated, name-regex + pid-start-time matched; labelled-but-unregistered objects are surfaced, never auto-reaped.
- **Viz stays bound to `127.0.0.1`**, GET-only; no state-changing GET and no unauthenticated POST route; keep `/vendor/` manifest+regex+no-slash, `_RUN_ID_RE`, `_header_safe`, `html.escape`, and `esc()`/`textContent`.
- **Audit records keep storing env key names only** (`_request_digest` hashes argv + cwd + env *keys*), never values  -  the good pattern to preserve.
