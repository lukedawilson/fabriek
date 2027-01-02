# Host Boundary and Trusted Actions

**Files:** `src/fabriek/engine/hostboundary.py`, `src/fabriek/engine/actions.py`,
`src/fabriek/core/execution/proc.py`, host path in `src/fabriek/engine/stages.py`

**Criticality:** CRITICAL - the host process executes with the operator's uid.

## Role

`hostboundary.py` runs two fail-fast guards before any sandbox/LLM work:

- `check_orchestrator_install` - refuses when `fabriek.__file__` resolves inside
  the workspace (an editable/in-workspace install would let the sandbox rewrite
  the code the host is about to run).
- `check_tooling_integrity` - refuses when tooling paths (pipeline file,
  `agents_dir`, `additional_files`, `aidlc-docs/`, `tools/`) are dirty relative
  to `HEAD`; `tooling_rel_paths` is the single source of that set and is shared
  with the commit action's exclusion pathspec.

`actions.py` holds the one host-side built-in, `commit`: it refuses when the
worktree was dirty at run start, runs git with
`-c core.hooksPath=~/.fabriek/state/hooks` (so repo hooks never execute), stages
with `add -A` minus the state-dir and tooling pathspecs, and commits with a
message rendered from `params.message` (`{subject}`). `_listening_pids` /
`_pid_cwd` gate every `lsof`/`ps`/`kill` token through `is_pid_token` and spare
pids whose cwd cannot be determined.

`core/execution/proc.py` is the shared process discipline: `needs_shell`
classifies metacharacters, simple commands are `shlex.split` + `shell=False`,
metacharacter commands keep `shell=True`, and `child_env` builds a scrubbed
environment (`PATH`, `HOME`, `LANG`, `LC_ALL`, `TERM`, plus `api_key_env` and the
`env_allowlist` names) - binaries resolve via `shutil.which`, never a bare
string.

`stages.py` (`execute_command`) has a host fallback path when no `Sandbox` is
supplied: `subprocess.Popen(..., shell=shell, cwd=workspace)` with
`start_new_session=True` and process-tree kill on timeout. Production passes a
`Sandbox`, so this is the direct-API / test path.

## Related

- [Extension and Plugin Loading](entities/extension_plugin_loading.md)
- [CWE-78](vulnerabilities/CWE-78.md) - [CWE-863](vulnerabilities/CWE-863.md)
