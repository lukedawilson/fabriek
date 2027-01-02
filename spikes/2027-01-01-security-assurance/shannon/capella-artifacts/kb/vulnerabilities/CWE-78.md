# CWE-78 - OS Command Injection / Unsafe Shell Interpretation

**Where it can occur in this codebase:**

- `src/fabriek/plugins/local/session.py` `_run`: `subprocess.Popen(command,
  cwd=cwd, env={**os.environ, **step_env}, shell=True, ...)`. The bundled `local`
  backend passes the step's command string - the same string an operator writes
  and that command steps are built from - straight to a host shell with the
  operator's environment and no sandbox.
- `src/fabriek/engine/stages.py` `execute_command` host fallback:
  `needs_shell(command)` -> `host_shell_execution` returns the raw string with
  `shell=True` (production passes a `Sandbox`, so this is the direct-API path).
- `src/fabriek/engine/onboarding/checks.py` `HostProbes.command_ok` and
  `run_fix` run `subprocess.run(command, shell=True)`; `fix_cmd` strings come
  from the doctor check table.
- `src/fabriek/engine/actions.py` `commit`: `params.message` is rendered with
  `.format(subject=subject)` and passed as a separate argv element to
  `git commit -m`, so a message containing shell metacharacters is **not**
  interpreted (good precedent to copy).

## What not to do

- Do not interpolate an agent-produced string (verdict text, artifact prose, file
  names from the export, rendered `params:`) into a command that is then run
  with `shell=True`.
- Do not treat `engine/forbidden.py` regexes or `is_git_mutation` as injection
  protection: they are deny-list policy over the command text and are bypassable
  (`/bin/sh -c`, quoting, path prefixes).
- Do not pass untrusted values through `shlex.join` into a shell that re-parses
  them; keep argv lists and `shell=False` (see `core/execution/proc.split_command`
  and the `shutil.which` + argv pattern in `actions._git`).

## Notes on the existing posture

`sandbox_action` scripts are rendered with the step's `params:` and executed
inside the sandbox (still a shell), and command steps run `/bin/sh -c <cmd>`
inside the container - injection there is contained by the container, which is
the intended boundary. The risk is every code path that runs a command *without*
that container.
