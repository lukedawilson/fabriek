# Extension and Plugin Loading

**Files:** `src/fabriek/engine/registry.py`, `src/fabriek/engine/plugin_audit.py`,
`src/fabriek/plugin/{contract,conformance,loaders,registry}.py`,
`src/fabriek/core/backend/{contract,registry}.py`,
`src/fabriek/plugins/local/{provider,session}.py`,
`src/fabriek/engine/compose.py`

**Criticality:** CRITICAL - everything loaded here runs in the host process.

## Role

`load_extensions` imports `module:Class` refs from the pipeline `extensions:`
list (explicit only, no discovery), resolving consumer modules from
`extensions_dir` (`~/.fabriek/extensions`) which is inserted into `sys.path` for
the duration of the load.

Guards, in order:
1. `engine/plugin_audit.audit_ref` - AST scan rejecting imports of
   `fabriek.core|engine|backends|viz|reporting`, including literal
   `importlib.import_module` / `__import__` targets. Its own docstring states it
   is a best-effort accidental-coupling guard, not a security boundary: a plugin
   is trusted in-process code with the operator's privileges.
2. `_refuse_workspace_resident_file` - refuses any module whose file resolves
   under the workspace **before** import (import is execution).
3. `Registry.add_backend` / `add_tool` re-check API major version, capability
   declaration, name collisions, and workspace residence.

`default_registry` registers the host-side `commit` action and `plan` loader
and then calls `seal_host_actions()`, so a consumer extension calling
`add_action` is refused and must use `add_sandbox_action(name, script)`
(sandbox-executed, exit code is the verdict).

## Bundled `local` backend

`LocalBackendProvider` / `LocalBackendSession` register through the same public
path as any plugin. They execute the command string **on the host** with
`subprocess.Popen(command, shell=True, env={**os.environ, **step_env})`: no
sandbox, no mounts, no egress policy, and `prepare()` returns the real workspace
(no export, no sync-back). Selected via `--backend local` or a pipeline
`backend: local`. It is a deliberate trusted-host-execution mode, but the
command string it runs is exactly the string a step produces.

## Related

- [Host Boundary and Actions](entities/host_boundary_and_actions.md)
- [CWE-94](vulnerabilities/CWE-94.md) - [CWE-863](vulnerabilities/CWE-863.md) - [CWE-78](vulnerabilities/CWE-78.md)
