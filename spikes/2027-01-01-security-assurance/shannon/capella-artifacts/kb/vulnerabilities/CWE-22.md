# CWE-22 - Path Traversal and Out-of-Lane Writes

**Where it can occur in this codebase:**

- `src/fabriek/backends/docker/sync_back.py` `_parts` / `_declared`: the
  normaliser drops empty and `.` segments but does **not** strip `..`; safety
  relies on relative paths coming from `os.walk` of the export. Any future caller
  that feeds an externally-derived relative path into `_declared`, `path_allowed`,
  `path_excluded` or `dir_excluded` (`core/paths.py` has the same normaliser)
  reintroduces traversal.
- `mount_set_docker_flags` (`backends/docker/backend.py`) interpolates the mount
  path into `export_root/<path>` for the `-v` flag. Validation
  (`core/config._validate_mount_path`) rejects absolute paths and `..`, so the
  invariant lives *entirely* at config load - any code path that constructs a
  `Mount` without going through pydantic re-opens it.
- `engine/allowlist.py` `load_engine_allowlist` validates entries with
  `_validate_declared_path(..., allow_wildcards=True)`; wildcard segments skip
  the `..` / `.git` literal checks, so a glob such as `../**` reaches the
  matching phase.
- `viz/server.py` `/vendor/<name>` is correctly constrained (regex + manifest
  check + no `/`); `/history/<run>/data` is regex-validated. These are the
  patterns to copy.

## What not to do

- Do not build a filesystem path from a request value, a manifest entry, an
  export-derived name, or an allowlist glob and then open it without a
  containment check (`resolved.is_relative_to(root)` as in
  `hostboundary.check_orchestrator_install`).
- Do not rely on substring tests (`.. not in path`) or on a single validator
  living far away from the sink.
- Do not let `fnmatch` glob semantics stand in for containment: `*` in
  `fnmatch.fnmatchcase` matches `/` (documented in `core/paths.py`).
