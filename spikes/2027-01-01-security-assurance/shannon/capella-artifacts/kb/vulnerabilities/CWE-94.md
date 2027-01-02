# CWE-94 - Untrusted Code Import / Execution

**Where it can occur in this codebase:**

- `engine/registry.load_extensions` performs `importlib.import_module(ref)` for
  every `module:Class` entry in the pipeline `extensions:` list, after inserting
  `~/.fabriek/extensions` at `sys.path[0]`. Anything importable from that path
  executes in the host process with the operator's privileges.
- `engine/onboarding/checks.HostProbes.extension_imports` imports each ref
  **before** any residency or audit check, purely to report failures in
  `fabriek doctor` - a smaller but real difference from the guarded load path.
- `Registry.add_tool` calls the SDK's `register_tool(name, tool)` - a plugin's
  tool class is invoked by the agent runtime inside the host process (the agent
  supplies the *arguments*, not the code).
- The audit itself parses plugin sources with `ast.parse` and rejects literal
  `importlib.import_module('fabriek.core...')` / `__import__(...)` targets - a
  non-literal (computed, `getattr`, `import_module(name + suffix)`) target passes.

## What not to do

- Do not add discovery (`pkgutil.iter_modules`, entry points, globbing) for
  extensions: the explicit `module:Class` list is the control.
- Do not re-introduce importing a module to *check* it - resolve the origin with
  `importlib.util.find_spec` first, as `_module_origin` does.
- Do not widen the path search to include the workspace or the export.
- Do not `eval`, `exec`, `pickle.load`, or `yaml.load` (the codebase correctly
  uses `yaml.safe_load` throughout; keep it).
