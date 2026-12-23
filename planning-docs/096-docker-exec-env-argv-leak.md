# Docker exec env argv exposure - Plan

> **Status: APPROVED**

**Goal:** Stop non-base, non-empty resolved sandbox environment values,
including secrets, from appearing in the host-side `docker exec` and
`docker run` command arguments. Forward those values through the Docker CLI
process environment instead, and reject secret refs that reuse a reserved base
variable name, and any request environment entry under a reserved Docker client
endpoint, config, TLS, home, or API-version name, before the runner call, so
the container receives the same environment and the audit log is unchanged. Base-key names stay literal in
argv, as do non-selector empty values: the Python subprocess layer resolves
`docker` from the child `PATH`, the CLI uses `HOME` for its context and config,
and an empty value exposes nothing. When a step runs in a sandbox, a base-key
step `env:` override is visible, and that limitation is recorded in the
Assumptions.

**Size:** Small. One optional parameter on the shared command runner, one pure
helper, two call sites, and test updates.

**Tech stack:** Python 3.12 standard library (`subprocess`, `os`, `Mapping`),
pytest, the existing Docker backend and command-runner seam.

## Evidence

- `src/fabriek/backends/docker/backend.py:906-920` `DockerBackend._exec`
  builds `docker exec -e KEY=VALUE` for every entry in `request.env`; the
  value-bearing loop is at `backend.py:912-913`. The value is part of the host
  process argv.
- `src/fabriek/backends/docker/backend.py:513-542`
  `docker_provision_payload` builds `docker run --env KEY=VALUE` from the same
  kind of mapping.
- `src/fabriek/backends/docker/backend.py:795-834` `DockerBackend.provision`
  runs that payload through `self._runner.run(payload, ...)`.
- `request.env` is the resolved sandbox environment:
  `src/fabriek/core/execution/boundary.py:132-153` `resolve_sandbox_env`
  starts from `SANDBOX_ENV_BASE` (`boundary.py:33-39`), copies declared host
  values, and applies resolved secrets. Command steps build it at
  `src/fabriek/engine/stages.py:1156-1161`; setup hooks at
  `stages.py:360-372`, which pass only `step.env` and not resolved secrets;
  agent terminal actions at `src/fabriek/engine/agents.py:245`.
- The audit trail does not contain values today: `_request_digest` hashes
  `sorted(env.keys())` at `backend.py:566-568`, and `_audit` records only
  metadata at `backend.py:1309-1325`. Tests at
  `tests/test_isolation.py:606-620` and
  `tests/test_secrets_integration.py:56-68` already assert this.
- Host process arguments are visible to other local users. On this macOS host
  on 2026-12-11, `ps -A -o user=,args=` run as `luke` printed the full argv of
  root-owned processes. On Linux, `/proc/<pid>/cmdline` is world-readable.
- The Docker CLI supports name-only forwarding. Probe on 2026-12-11 against
  a real `python:3.12` container:
  `TEST_TOKEN=abc123 docker exec -e TEST_TOKEN <container> printenv TEST_TOKEN`
  printed `abc123`. While it ran, `ps -o args=` showed
  `docker exec -e TEST_TOKEN <container> ...` and no value.
- The Python subprocess layer resolves the `docker` executable using the
  child environment's `PATH`, before the Docker CLI starts. Probe:
  `subprocess.run(["docker", "--version"], env={...})` succeeded with
  `PATH=/usr/local/bin:/usr/bin:/bin`; the same call with
  `PATH=/opt/does-not-exist` returned `FileNotFoundError`.
- The Docker CLI interprets `HOME`: `HOME=/tmp docker context show` reported
  `default`, while the normal environment reported `desktop-linux`. The
  sandbox base `HOME` is `/tmp`, so the base keys must not override the CLI's
  own environment.
- `SANDBOX_ENV_BASE` is already imported in `backend.py` at line 54.
- `src/fabriek/core/execution/command.py:22-45` defines the shared
  `CommandRunner` protocol and `SubprocessRunner`. Neither accepts an
  environment mapping; `subprocess.run` inherits the parent environment.
- `tests/test_core_command.py` is the existing test file for that runner seam.
- `tests/test_isolation.py:43-57` and the other test fakes implement
  `CommandRunner.run` without an `env` keyword.
- No other production path passes request environment values into Docker argv.
  The egress proxy values at `backend.py:435-441` (the flags themselves at
  438-440) are fixed proxy settings, not request environment values.
- A secret ref's environment name is any non-empty string:
  `src/fabriek/core/config.py:198` defines `key: str`, and the validator at
  `config.py:210-215` only rejects an empty value. `step_secret_env` keys the
  mapping by that name at `src/fabriek/engine/secrets.py:176`, and
  `resolve_sandbox_env` applies secrets over the base map at
  `boundary.py:146-147`. A ref named `PATH` therefore overrides a base key.
- The Docker CLI's endpoint, config, TLS, and Windows home selectors are
  `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`, `DOCKER_CERT_PATH`,
  `DOCKER_TLS_VERIFY`, `DOCKER_TLS`, `USERPROFILE`, `HOMEDRIVE`, and
  `HOMEPATH`; `DOCKER_API_VERSION` is a separate setting that pins the API
  version rather than selecting a target. A request that sets one of those
  names can change which daemon, config, TLS state, or home the CLI uses, or
  which API version it negotiates. On Windows the CLI resolves its config
  directory through `USERPROFILE` (with `HOMEDRIVE` and `HOMEPATH` as
  fallbacks). The helper rejects all ten before forwarding, on every platform.
  This is a defensive guard: the fix does not depend on the precise effect of
  each variable because none is forwarded. Other Docker CLI behavior
  variables (`DOCKER_AUTH_CONFIG`, `DOCKER_CUSTOM_HEADERS`, `DOCKER_CLI_HOOKS`,
  `GODEBUG`, `DOCKER_DEFAULT_PLATFORM`) are accepted unguarded; they do not
  select the endpoint, config directory, TLS state, or home.

## Files

**Create:** none.

**Modify:**

- `src/fabriek/core/execution/command.py` (optional `env` keyword on the
  protocol, `_run_subprocess`, and `SubprocessRunner`).
- `src/fabriek/core/execution/boundary.py` (reject a secret ref whose env
  name case-insensitively matches a `SANDBOX_ENV_BASE` key).
- `src/fabriek/backends/docker/backend.py` (pure `docker_env_args` helper
  with the base-key split and the reserved Docker CLI selector guard; `_exec`;
  `docker_provision_payload` returns `(payload, client_env)`; `provision`).
- `docs/pipeline.md` (short reserved-names note for step `env:` and
  `secrets:`).
- `tests/test_core_command.py` (child env forwarding, layering, no parent
  mutation).
- `tests/test_isolation.py` (`FakeRunner` env recording; exec and provision
  argv regressions; base-key and helper-purity tests; reserved-selector
  rejection; provision runner env forwarding; unpack the existing direct
  payload call sites; update the other local runner fakes that the backend
  drives).
- `tests/test_secrets.py` (secret ref named after a base key is rejected).
- `tests/test_secrets_integration.py` (recording delegate passed as the
  backend runner; assert the real exec argv has the key only and the CLI env
  has the value; real provision env test).
- `tests/test_docker_backend_package.py` (`_RecordingRunner` accepts `env`).

**Delete:** none.

**Read (context only):**

- `src/fabriek/engine/stages.py`, `src/fabriek/engine/agents.py`,
  `src/fabriek/engine/compose.py`, and
  `src/fabriek/backends/docker/session.py` (callers and env pass-through).
- `tests/test_isolation.py` fixtures around `_backend` and `_ProvisionRunner`.

## Design

1. **The command runner gains an optional child environment.**
   Add keyword-only `env: Mapping[str, str] | None = None` to
   `CommandRunner.run`, `SubprocessRunner.run`, and `_run_subprocess`.
   `None` keeps today's behavior exactly. A supplied mapping is layered over a
   fresh `dict(os.environ)` for the child only; `os.environ` is never mutated.
   `_run_subprocess` passes the combined mapping as `subprocess.run(env=...)`.
   The docstring states the layering and the no-mutation rule. This is the only
   new seam; no new runner class or abstraction is added.

2. **One pure helper partitions the request environment.**
   Add `docker_env_args(env: Mapping[str, str], flag: str) ->
   tuple[list[str], dict[str, str]]` next to `docker_provision_payload`.
   For each key and value:
   - If `key.upper()` is in `SANDBOX_ENV_BASE` (case-insensitive so Windows
     environment-name semantics cannot smuggle a base override past the
     check), or the value is empty, emit it literally as
     `[flag, f"{key}={value}"]` and leave it out of the returned client
     environment. Base keys are the fixed public sandbox values (`PATH`,
     `HOME`, `LANG`, `LC_ALL`, `TERM`); keeping them out of the Docker CLI
     environment keeps the Python subprocess layer's `docker` resolution and
     the CLI's `HOME`-based context/config selection unchanged (see the
     probes). A non-selector empty value exposes nothing, so it can stay
     literal and the code does not depend on how Docker forwards an empty
     variable.
   - Before that split, if `key.upper()` is one of the reserved Docker CLI
     names (`DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`,
     `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `DOCKER_TLS`,
     `DOCKER_API_VERSION`, `USERPROFILE`, `HOMEDRIVE`, `HOMEPATH`), raise
     `SandboxError` naming the variable. The names other than
     `DOCKER_API_VERSION` select the endpoint, config, TLS state, or Windows
     home; `DOCKER_API_VERSION` only pins the API version. All ten are
     reserved on every platform so the rule does not depend on the host OS;
     the Windows home names are selectors only on Windows. Otherwise a request
     could point the CLI at another daemon, config, TLS state, or home while
     the same client environment carries the other forwarded values, including
     secrets, and an API-version override would change the negotiated version.
     This check runs before the empty-value literal branch, so an empty
     reserved value is rejected too.
   - Otherwise emit `[flag, key]` and return `{key: value}` in the client
     environment. Docker expands a name-only flag from its own environment.
   The helper is pure and returns a new list and dict on every call; it does
   not mutate the caller's mapping. The base set is by key, not by value, so a
   step that overrides `PATH` or `HOME` cannot change the Docker CLI's
   environment, but its value is emitted literally and is visible in host argv.
   That visibility is accepted for non-secret step `env:` values. A secret ref
   whose name collides with a base key is rejected before this helper runs
   (Design 6).

3. **`_exec` uses the helper.**
   Replace the value-bearing loop at `backend.py:912-913` with
   `env_args, client_env = docker_env_args(request.env, "-e")` and extend
   `exec_argv` with `env_args`. Call
   `self._runner.run(exec_argv, timeout=runner_timeout, env=client_env or None)`.
   If the helper rejects a Docker client variable, no runner call is made. The
   container still receives every variable. The host argv contains a non-base
   key name only, never its value.

4. **Provision uses the same helper.**
   In `docker_provision_payload`, replace the value-bearing loop at
   `backend.py:533-534` with `env_args, client_env = docker_env_args(env or {},
   "--env")`, extend the payload with `env_args`, and return
   `(payload, client_env)`. The helper's reserved-selector guard runs while the
   payload is built, before the provision lock and the runner call. The
   host-user branch keeps its existing `--env HOME=/tmp`; a step `HOME`
   override is emitted by the helper and still wins as the last occurrence,
   matching today's order. In `DockerBackend.provision`, take one
   `dict(env or {})` snapshot, pass it to `docker_provision_payload`, unpack
   `payload, client_env`, and call
   `self._runner.run(payload, timeout=PROVISION_TIMEOUT_SECONDS,
   env=client_env or None)`. Returning both from one snapshot keeps `provision`
   from recomputing the env and lets it pass the matching client environment; a
   caller that inspects only the payload still has to use the returned client
   env.

5. **The audit and the container contract do not change.**
   `_request_digest` still hashes only keys, and `_audit` still records no
   values. The container receives an environment equivalent to the current
   one. A name-only Docker flag expands from the CLI environment exactly as the
   literal form did (verified by the probe, and by the real-Docker test).

6. **Secrets move to the child environment, not the Fabriek process.**
   `subprocess.run(env=...)` applies the mapping to the Docker CLI child only.
   The Fabriek process environment is untouched, and the Docker CLI's
   environment is readable only by the same user (and root) on Linux; it is not
   world-readable like argv. A secret ref whose env name case-insensitively
   matches `SANDBOX_ENV_BASE` is rejected loudly in `resolve_sandbox_env` on
   the engine secret-ref path, before the request is built; otherwise a ref
   named `PATH` would be
   emitted literally by Design 2 and its value would stay in host argv. The
   base map's own values are public constants. The same-user case is accepted:
   an account that can read a sibling process environment can already use the
   Docker socket, which is root-equivalent.

7. **Docs note.**
   `docs/pipeline.md` gains one sentence in the step `env:` bullet and one in
   the secrets section: when a step runs in a sandbox, a base-key step override
   is visible in the backend command line and must not hold a secret; a secret
   ref may not reuse a base key; and step `env:` may not set the reserved Docker
   CLI names (`DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`,
   `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `DOCKER_TLS`,
   `DOCKER_API_VERSION`, `USERPROFILE`, `HOMEDRIVE`, `HOMEPATH`), reserved on
   every platform. No other docs change.

**Rejected alternatives:**

- `docker exec --env-file` or `docker run --env-file` with a temporary 0600
  file. Rejected: it adds a file lifecycle (creation, permissions, cleanup on
  every exit path, crash leftovers) and platform-specific ACL behavior. The
  reserved-variable guard closes the daemon/config/TLS/home redirect risk on
  the environment route, while proxy-variable transport remains an accepted
  limitation, so the file adds no security gain over the child environment.
- Treating base keys by value rather than by key. Rejected: a non-base key
  whose value happens to equal a base value would then be forced literal, and
  a base override would enter the Docker CLI environment, changing the child
  `PATH` or `HOME`. The by-key rule plus the secret-ref guard is precise.
- Forwarding the Docker CLI endpoint, config, TLS, or Windows home selectors
  and accepting redirection. Rejected: a request could point the CLI at
  another daemon, config, TLS state, or home while the client environment
  carries the other values, including secrets. The helper rejects those names
  instead.
- Passing every value, including `PATH` and `HOME`, through the Docker CLI
  environment. Rejected: it replaces the child `PATH` used by the Python
  subprocess layer to find `docker` and the child `HOME` used by the CLI for
  context/config selection (both probed).
- `-e KEY` with no client environment. Rejected: the container would receive
  nothing.
- A new backend or a direct Docker API client. Rejected: far larger than the
  problem and unnecessary for two argv builders.
- Removing env values from `SandboxExecutionRequest`. Rejected: it breaks
  secret injection and the documented step contract.

## Concurrency model

**Concurrency: none introduced.** `docker_env_args` is a pure function over
the caller's mapping: it returns new containers, does not mutate the input,
and raises before returning on a reserved variable. Each `_exec` and
`provision` call builds its own client environment dict from a per-call
snapshot, and `_run_subprocess` copies `os.environ` into a new dict before
adding those values. The secret-ref guard in `resolve_sandbox_env` only reads
the caller's mappings. No shared mutable state is added, `os.environ` is not
written, and concurrent sessions each get their own Docker CLI process
environment. The existing `_provision_lock` and `_provision_active`
serialization is unchanged. The TLA+ gate is not applicable; the review
records `TLA+: N/A`.

## Assumptions

- Verified: for a sandboxed command or agent terminal, environments can contain
  the token through a step `env:` entry with a null value or through a top-level
  `secrets:` ref. Both flow through `resolve_sandbox_env` and
  `step_secret_env` and end up in `SandboxExecutionRequest.env`. A host command
  step uses `child_env` and `Popen(env=...)` instead, so it does not build
  Docker argv.
- Verified: setup hooks receive only `step.env`. `_provision_step` calls
  `resolve_sandbox_env(step.env, export_root=...)` without `secrets=`
  (`stages.py:360-372`), so a top-level secret ref never reaches the provision
  container. The provision leak is any value declared in `step.env`, whether a
  literal or a null-inherited host value.
- Verified: `SANDBOX_ENV_BASE` contains only `PATH`, `HOME`, `LANG`,
  `LC_ALL`, and `TERM` (`boundary.py:33-39`); their values are public
  constants. A secret ref can still reuse one of those names, so
  `resolve_sandbox_env` rejects that case before argv is built (Design 6).
- Accepted: when a step runs in a sandbox, a step `env:` literal whose key is a
  base name is emitted literally and can appear in host argv. The base map's own
  values are public constants;
  the secure `secrets:` channel cannot use those names, and a secret placed in
  a base-key `env:` literal is outside the supported secret path. Rejecting all
  base-key step overrides would remove a legitimate way to set `PATH` or `HOME`
  for a step and would widen this unit into unrelated call sites.
- Verified: a secret ref's env name is any non-empty string
  (`src/fabriek/core/config.py:198`, validator at `config.py:210-215`);
  `step_secret_env` keys by that name (`secrets.py:176`). The guard is
  therefore necessary and testable.
- Verified: `docker exec -e KEY` reads the value from the Docker CLI
  environment; the probe returned `abc123` and the process list showed only the
  key. The same option semantics apply to `docker run --env KEY`.
- Verified: `subprocess.run(env=...)` affects the child process only and
  accepts a mapping.
- Verified: no other production path puts request environment values into
  Docker argv. The only other `--env` values are fixed proxy settings and the
  provision `HOME=/tmp`, none of which comes from `request.env`.
- Accepted: Docker's behavior for a non-selector empty value forwarded
  name-only is not used. The helper emits non-selector empty values literally,
  so the name-only path is never exercised with an empty value; reserved names
  are rejected before the empty-value literal branch.
- Accepted: the Docker CLI's endpoint, config, TLS, and Windows home selectors
  (`DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CONFIG`, `DOCKER_CERT_PATH`,
  `DOCKER_TLS_VERIFY`, `DOCKER_TLS`, `USERPROFILE`, `HOMEDRIVE`, `HOMEPATH`)
  can change which daemon, config, TLS state, or home the CLI uses;
  `DOCKER_API_VERSION` separately pins the API version. The helper rejects all
  ten before forwarding, so the fix does not depend on the precise effect of
  each one. The Windows home names are selectors only on Windows; rejecting
  them on every platform is a deliberate uniform rule, not a claim that they
  redirect the POSIX CLI. On Windows the CLI resolves its config directory
  through `USERPROFILE`, with `HOMEDRIVE` and `HOMEPATH` as fallbacks. Without
  the guard, a request could redirect the CLI while the same client environment
  carries the other values, including secrets.
- Accepted: Docker CLI behavior variables that do not select the endpoint,
  config directory, TLS state, or home remain unguarded (`DOCKER_AUTH_CONFIG`,
  `DOCKER_CUSTOM_HEADERS`, `DOCKER_CLI_HOOKS`, `GODEBUG`,
  `DOCKER_DEFAULT_PLATFORM`). They can change registry auth, request headers,
  CLI hooks, Go runtime behavior, or the default platform; the plan's guarantee
  is endpoint/config/TLS/home redirect and argv exposure, not full isolation of
  the host CLI from a deliberately malicious step.
- Accepted: direct `DockerBackendSession` payload-free requests and direct
  `DockerBackend.run`/`provision` callers that build `ExecutionRequest.env`
  themselves bypass `resolve_sandbox_env`; their env is caller-supplied and
  trusted, and a base-key value on those paths is emitted literally. The
  engine's pipeline path resolves secrets through `resolve_sandbox_env`, so the
  secret-ref guard covers the production path.
- Accepted: a non-base variable the Docker CLI interprets, such as
  `HTTP_PROXY` or `HTTPS_PROXY`, enters the CLI environment and can affect
  registry transport. It cannot change the daemon endpoint through the reserved
  variables because those are rejected. No step in this repository declares a
  proxy variable for a command or setup hook. A future step that needs stricter
  isolation should revisit the `--env-file` transport. This is a recorded
  limitation, not a silent fallback.
- Accepted: the same-user and root can still read the Docker CLI environment.
  The fix removes cross-user argv exposure; Docker socket access is already
  root-equivalent.
- Accepted: the code fix does not revoke the token that was already exposed.
  Revocation and rotation are a prerequisite outside this unit.

## Tests

**`tests/test_core_command.py`:**

- `SubprocessRunner().run([...], env={"FABRIEK_CHILD_ENV": "sentinel"})`
  prints the sentinel, proving the mapping reaches the child.
- A supplied mapping is layered over the parent environment: an existing
  parent variable remains and the supplied variable is added.
- A supplied mapping does not mutate `os.environ`; a later call without `env`
  does not see the variable (use `monkeypatch` and a fresh call).
- `env=None` preserves the current inheritance behavior.

**`tests/test_isolation.py`:**

- `FakeRunner` accepts `env=None`, records argv in `calls` as today, and
  records the child environment in a parallel `env_calls` list. Existing
  assertions on `calls` stay unchanged.
- Update the local runner fakes that the backend drives (`_ShutdownOnExec`,
  `_ProvisionRunner`) to accept `env=None`; `_ProvisionRunner` records it too.
  `SlowRunner` is used by `reap_orphaned_containers`, which passes no `env`, so
  it stays unchanged.
- `test_exec_argv_hides_secret_value`: build a request with
  `SANDBOX_ENV_BASE` plus `GITHUB_TOKEN=ghp_sentinel`, run it through the
  backend, and assert the exec argv contains `-e GITHUB_TOKEN` (name only),
  contains the base `PATH=...` literal, contains no element with
  `ghp_sentinel` or `GITHUB_TOKEN=`, and that
  `runner.env_calls[-1] == {"GITHUB_TOKEN": "ghp_sentinel"}`.
- `test_exec_argv_keeps_base_override_literal`: a request env with
  `PATH="/custom"` and `HOME="/custom"` emits `-e PATH=/custom` and
  `-e HOME=/custom`, and `runner.env_calls[-1]` is `None`. This pins the
  by-key rule: a value-based rule would forward those overrides.
- `test_exec_argv_forwards_nonbase_value_matching_base_value`: a request env
  with `K="/tmp"` (the base `HOME` value under a non-base key) emits `-e K`
  name-only and `runner.env_calls[-1] == {"K": "/tmp"}`. This is the other half
  of the by-key rule.
- `test_exec_argv_emits_empty_value_literally`: an environment with
  `OPTIONAL=""` and `GITHUB_TOKEN="ghp_sentinel"` puts `OPTIONAL=` in argv,
  emits `-e GITHUB_TOKEN` name-only, and leaves the secret out of argv; the
  non-empty sibling makes the test fail before the fix.
- `test_docker_env_args_rejects_client_control`: parametrize the ten reserved
  names listed in Design 2; each call raises `SandboxError` naming the
  variable, including one case with an empty value to prove the check precedes
  the empty-value literal branch.
- `test_exec_refuses_client_control_env`: build a legacy request (no mount
  set) with `DOCKER_HOST`, call `backend.run(req)`, assert `SandboxError`, and
  assert the runner recorded no `docker exec` call. This pins Design 3's
  no-runner-call behavior.
- `test_provision_refuses_client_control_env`: set `backend._export_root`,
  call `backend.provision("true", env={"DOCKER_HOST": "tcp://example"})`,
  assert `SandboxError`, and assert the runner recorded no `docker run`.
- `test_provision_payload_hides_declared_values`: call
  `payload, client_env = docker_provision_payload(...)` with
  `env={"GITHUB_TOKEN": "ghp_sentinel", "CACHE_DIR": "/cache"}` and assert the
  payload has `--env GITHUB_TOKEN` and `--env CACHE_DIR`, no
  `GITHUB_TOKEN=ghp_sentinel`, no `CACHE_DIR=/cache`, and no element containing
  the secret; assert `client_env` carries both values and no base or empty
  literal. The existing host-user `--env HOME=/tmp` assertion still passes.
- Update the four existing direct `docker_provision_payload` call sites in
  `tests/test_isolation.py` to unpack `(payload, client_env)`.
- `test_provision_payload_home_override_is_last`: with
  `env={"HOME": "/custom"}`, the payload contains `--env HOME=/custom`; when
  `host_user_flag()` is not `None`, that flag follows the base
  `--env HOME=/tmp`, preserving today's last-wins order.
- `test_provision_forwards_client_env`: set `backend._export_root`, call
  `backend.provision("make setup", env={"GITHUB_TOKEN": "ghp_sentinel"})`, and
  assert the runner's recorded environment has the value while the payload
  argv has the key only.
- `test_docker_env_args_is_pure`: call the helper twice; assert it left the
  input mapping unchanged, returned a new list and dict each time, and
  mutating the first result does not change the second.
- `test_docker_env_args_base_detection_is_case_insensitive`: `Path="/custom"`
  is emitted literally and stays out of the client env; this covers Windows
  environment-name semantics.
- Existing `test_exec_argv_assembly`, `test_no_timeout_argv_verbatim`,
  `test_provision_payload_invariants`, and
  `test_provision_payload_binds_host_user` still pass.

**`tests/test_secrets.py`:**

- `test_secret_ref_cannot_shadow_base_env`: parametrize `PATH`, `Path`, and
  `HOME`; `resolve_sandbox_env(None, host_env={}, secrets={name: "secret"})`
  raises `SandboxError` naming the key and the reserved base set.

**`tests/test_secrets_integration.py` (marked `docker`):**

- Replace the fixture's direct `SubprocessRunner` with a recording delegate
  that calls the real runner and records each argv and `env` mapping; pass it
  as `runner=delegate` to `DockerBackend` and use it for the image-inspect
  precheck. This is a test seam at the Docker CLI boundary, not a mock of
  Fabriek code.
- Extend `test_secret_reaches_exec_env_only` to assert the recorded real exec
  argv contains `TEST_SECRET_VAR` as a name and no element containing
  `sup3r-secret`, while the recorded child environment contains the value. The
  existing stdout and audit assertions stay.
- Add `test_setup_env_reaches_provision_container_only`: set
  `backend._export_root` to the workspace, run
  `provision('test "$SETUP_ENV_VAR" = "sup3r-setup"',
  env={"SETUP_ENV_VAR": "sup3r-setup"})`, and assert it succeeds, the
  recorded real `docker run` argv has `--env SETUP_ENV_VAR` and no value, and
  the recorded child environment has the value. A failure to forward makes the
  setup command exit nonzero and the test fail loudly. This drives a literal
  `step.env` value through the backend transport directly; the production
  setup path is `_provision_step`, which passes `step.env` and does not pass
  top-level secrets.

**Protocol-shape updates:**

- `tests/test_docker_backend_package.py:305-313` `_RecordingRunner.run`
  accepts `env=None`.
- Fakes for runners that never receive a Docker backend request (for example
  `tests/test_containers.py`, `tests/test_workspace_policy.py`, and
  `tests/test_core_gitignore.py`) do not need the keyword; the protocol is
  structural and they are never called with `env`. They stay unchanged.

## Verification plan

1. Write the red tests first and confirm they fail against the current code:
   `uv run --frozen --extra dev python -m pytest -q
   tests/test_core_command.py tests/test_isolation.py tests/test_secrets.py
   tests/test_docker_backend_package.py`.
2. Implement the runner seam, the secret-ref guard, the helper, the two
   call sites, and the docs note; re-run the focused non-docker tests until
   green.
3. Run the full non-docker suite:
   `uv run --frozen --extra dev python -m pytest -q -m "not docker"`.
4. Run the real-Docker secret integration tests when a daemon and
   `python:3.12` are available:
   `uv run --frozen --extra dev python -m pytest -q -m docker
   tests/test_secrets_integration.py`. The fixture skips with an explicit
   reason when Docker is unavailable.
5. Run the ASCII gate:
   `uv run --frozen --extra dev python -m pytest -q tests/test_repo_ascii.py`.
6. Build the docs after the `docs/pipeline.md` note:
   `uv run --frozen --extra docs python -m mkdocs build --strict`.
   The CI docs job installs the same extra and runs the console script; the
   module form avoids a stale local console-script shebang.
7. Run `git diff --check` and confirm no em dash in the changed files.
8. Manual live probe on a host with Docker: start a container, run a `docker
   exec` through `DockerBackend` with a sentinel secret and a command that
   sleeps briefly, poll `ps -o args=` for the exec process, and confirm the argv
   contains only the key. The automated recording test covers the same
   property; the manual probe confirms host visibility.

## Out of scope

- Revoking and rotating the token that was already exposed. That is a
  prerequisite outside this unit and must happen regardless of the code fix.
- Changing secret resolution, provider precedence, or `--env` file loading.
- Changing the audit format or the request digest.
- `docker create` payloads; they carry no request environment values.
- The fixed egress proxy settings at `backend.py:435-441`.
- Non-Docker backends, including the bundled local plugin, which passes env
  through `Popen(env=...)` in `src/fabriek/plugins/local/session.py` and does
  not use Docker argv.
- Tightening proxy-variable forwarding beyond the reserved Docker
  endpoint/config/TLS/home guard.
- The `--env-file` transport.
- Hiding the Docker CLI environment from the same user or root.
- Consumer pipeline changes.
- Windows-specific file permissions; this design creates no file.

## Sequencing

This is one unit, implemented in TDD order:

1. Add the red tests in `tests/test_core_command.py`,
   `tests/test_isolation.py`, and `tests/test_secrets.py`.
2. Extend `CommandRunner`, `SubprocessRunner`, and `_run_subprocess` with the
   optional environment; update the backend-driven fakes in
   `tests/test_isolation.py` and `tests/test_docker_backend_package.py`; make
   the runner tests green.
3. Add the secret-ref guard in `resolve_sandbox_env`; make
   `tests/test_secrets.py` green.
4. Add `docker_env_args`, wire `_exec`, `docker_provision_payload`, and
   `provision`; make the isolation tests green.
5. Update the real-Docker recording test; make the non-docker and Docker
   suites green.
6. Run the verification gates. Do not push or merge as part of this plan.

## Decisions (recorded ready)

1. Non-base environment values travel through the Docker CLI process
   environment, never through host argv.
2. Base keys (`PATH`, `HOME`, `LANG`, `LC_ALL`, `TERM`) and non-selector
   empty values stay literal in argv; the base map values are public constants,
   and the base keys must not override the Docker CLI's own environment. When a
   step runs in a sandbox, a step `env:` override of a base key is visible in
   the backend command line and is an accepted limitation for non-secret
   values. A secret ref whose name collides with a base key is rejected.
3. The command runner accepts an additive child environment layered over a
   fresh copy of `os.environ`; `None` preserves current behavior and
   `os.environ` is never mutated.
4. The audit trail and the request digest are unchanged.
5. `docs/pipeline.md` gains a short reserved-names note: base names are
   visible in the sandbox backend command line when overridden by step `env:`,
   `secrets:` refs may not reuse a base name, and step `env:` may not set the
   reserved Docker CLI names (the endpoint/config/TLS selectors,
   `DOCKER_API_VERSION`, and the Windows home names), reserved on every
   platform. The documented injection contract is unchanged.
6. Token revocation and rotation are a prerequisite outside this unit.
7. The `--env-file` transport is rejected for this fix; the reserved-variable
   guard closes the daemon/config/TLS/home redirect risk on the environment
   route, while proxy-variable transport remains accepted (see Assumptions). A
   future step that needs stricter isolation should revisit it.
8. No consumer name or consumer-specific concept enters the code, tests, or
   this plan.
9. The reserved Docker CLI names (`DOCKER_HOST`, `DOCKER_CONTEXT`,
   `DOCKER_CONFIG`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `DOCKER_TLS`,
   `DOCKER_API_VERSION`, `USERPROFILE`, `HOMEDRIVE`, `HOMEPATH`) are rejected
   before forwarding on every platform. The names other than
   `DOCKER_API_VERSION` select the endpoint, config, TLS state, or Windows
   home; `DOCKER_API_VERSION` only pins the API version.
10. Base-key detection is case-insensitive so Windows environment-name
    semantics cannot smuggle a base override past the rule.
11. `docker_provision_payload` returns `(payload, client_env)` from one
    snapshot so `provision` passes the matching environment for the name-only
    flags; callers that inspect only the payload must still use the returned
    client env.

## Review findings (recorded ready)

TLA+: N/A. The change adds no concurrency; `docker_env_args` is pure, each call
builds its own environment mapping, and the existing provision lock is
unchanged.

First review round (2026-12-11, two independent reviewers):

- Structure and coverage reviewer:
  - Important: the base-key carve-out did not enforce that a secret ref cannot
    reuse a base key. Fixed by the `resolve_sandbox_env` guard and the
    `tests/test_secrets.py` collision test.
  - Important: no test distinguished the by-key rule from a value-based rule.
    Fixed by the base-override, non-base-value-equals-base, and
    case-insensitive helper tests.
  - Minor: `SANDBOX_ENV_BASE` import cited line 47; corrected to 54.
  - Minor: integration range cited 56-66; corrected to 56-68.
  - Minor: egress proxy range cited 438-444; corrected to 435-441.
  - Minor: the empty-value test could pass before the fix; added a non-empty
    `GITHUB_TOKEN` sibling assertion.
  - Minor: the integration recorder was not passed to `DockerBackend`; the
    plan now passes it as `runner=delegate` and uses it for the inspect
    precheck.
  - Minor: sequencing updated the backend-driven fakes after the code that
    needs them; the fakes now move into step 2.
  - Minor: the empty-value assumption was Unverified; moved to Accepted
    because the name-only path is never used for an empty value.
  - Minor: no helper purity test; added `test_docker_env_args_is_pure`.
- Assumptions and blind-spots reviewer:
  - Important: base-key secret collision (same as above).
  - Important: Docker client control variables could redirect the CLI while
    the client environment carries other values, including secrets. Fixed by
    the `docker_env_args` guard and the helper and provision rejection tests.
  - Minor: the provision secret-path wording implied top-level secrets reach
    setup. Clarified that setup receives only `step.env` and renamed the test
    value to a setup step env variable.
  - Minor: "non-Docker backends; none exist" was false. Clarified that the
    bundled local plugin passes env through `Popen(env=...)` and does not use
    Docker argv.
  - Minor: stale citations corrected as above.
  - Minor: Windows case-insensitive base keys. The helper and guard compare
    `key.upper()`, with a `Path` test.

Second review round (2026-12-11):

- Structure and coverage reviewer:
  - Important: no exec-path test proved the Docker client-variable guard runs
    before the runner call. Added `test_exec_refuses_client_control_env`, which
    builds a legacy request with `DOCKER_HOST`, asserts `SandboxError`, and
    asserts no `docker exec` was recorded.
  - Important: the first-round base-key fix guarded only secret refs, while a
    step `env:` literal under a base key remained literal in argv. Narrowed the
    Goal to non-base, non-empty values and recorded base-key step overrides as
    an accepted visible-value limitation; the secret-ref guard still bars the
    secure channel from using those names. Rejecting all base-key step
    overrides would remove legitimate `PATH`/`HOME` customization and widen the
    unit into unrelated call sites.
  - Minor: provision wording said the leak was a null-inherited host value;
    corrected to any `step.env` value, literal or null-inherited.
  - Minor: "before any argv is built" and "closes the redirect risk" overstated
    the guard; changed to "before the runner call" and "the reserved-variable
    guard closes the daemon/config redirect risk", leaving proxy transport as
    the recorded accepted limitation.
- Assumptions and blind-spots reviewer:
  - Important: the guard missed the Windows home/config variables. On Windows
    the Docker CLI resolves its config directory through `USERPROFILE`, with
    `HOMEDRIVE`/`HOMEPATH` fallbacks, so a step `env:` value under one of those
    names could redirect the CLI while the client environment carried other
    values. Added all three to the reserved guard and to the helper and
    provision rejection tests. Rechecked the `--env-file` rejection: the
    reserved-variable guard now closes the documented endpoint/config/TLS/home
    redirect risk; the file lifecycle cost still outweighs it.
  - Minor: the Docker CLI variable list was incomplete and partly
    misdescribed. Added `DOCKER_TLS` to the guard, reworded the set as
    endpoint/config/TLS/Windows-home selectors, and recorded
    `DOCKER_AUTH_CONFIG`, `DOCKER_CUSTOM_HEADERS`, `DOCKER_CLI_HOOKS`,
    `GODEBUG`, and `DOCKER_DEFAULT_PLATFORM` as accepted unguarded behavior.
  - Minor: the secret-ref guard only covers `resolve_sandbox_env`; direct
    session and backend callers that build `ExecutionRequest.env` themselves
    bypass it. Narrowed the claim to the engine secret-ref path and recorded
    caller-supplied direct env as trusted and out of contract. No direct test
    is added; the production pipeline path is the guarded one.
  - Minor: the provision payload builder could lose its client environment if
    a future caller ran it directly. Changed it to return
    `(payload, client_env)`, updated the four direct test call sites to unpack
    the pair, and made the direct payload test assert the client env.
  - Minor: "No public docs change" was inaccurate because the new validation
    narrows the documented `secrets:` and step `env:` contract. Added
    `docs/pipeline.md` to Modify with a short reserved-names note.
  - Minor: executable resolution was misattributed to the Docker CLI. Corrected
    to the Python subprocess layer resolving `docker` from the child `PATH`;
    the CLI's `HOME`-based context/config selection remains the reason base
    keys stay literal.

Third review round (2026-12-11):

- Assumptions and blind-spots reviewer:
  - Minor: `DOCKER_API_VERSION` was grouped with the endpoint/config/TLS/home
    selectors and described as changing the target. Reworded as a separate
    API-version setting while keeping the rejection.
  - Minor: the Windows home names were rejected on every platform without
    saying so. Recorded the all-platform rule explicitly and noted they are
    selectors only on Windows.
  - Minor: empty-value statements did not exclude reserved names. Qualified
    them as non-selector empty values.

- Structure and coverage reviewer:
  - Important: `docs/pipeline.md` is now modified, but the Verification plan
    had no docs build gate. Added
    `uv run --frozen --extra docs python -m mkdocs build --strict` after the
    docs note; the docs extra exists and the build passes locally.
  - Minor: the Goal still said the Docker CLI needs its own `PATH`; corrected
    to the subprocess layer resolving `docker` from the child `PATH` and the
    CLI using `HOME` for context and config.
  - Minor: the "when a step runs in a sandbox" qualifier was missing from the
    Goal, Assumptions, and Decisions 2. Added, and noted that host command
    steps use `child_env` and `Popen(env=...)`, not Docker argv.
  - Minor: Design 4 and Decision 11 described the tuple return as enforcement.
    Softened to "returns both from one snapshot"; a caller can still ignore the
    client env.
  - Minor: the Goal's "Docker client connection variables" wording did not
    cover the TLS and Windows home names. Aligned it to the endpoint, config,
    TLS, home, and API-version names, and recorded the all-platform rejection
    as deliberate in the Assumptions.

All third-round findings are applied. The docs build gate was run successfully
with `uv run --frozen --extra docs python -m mkdocs build --strict`. No fourth
review round was started; the skill caps review at three rounds.
