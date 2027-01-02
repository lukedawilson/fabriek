# Workspace Export and Sync-back

**Files:** `src/fabriek/backends/docker/step_workspace.py`,
`src/fabriek/backends/docker/sync_back.py`, `src/fabriek/core/paths.py`,
`src/fabriek/core/workspace_policy.py`, `src/fabriek/engine/allowlist.py`

**Criticality:** CRITICAL - the only channel by which agent influence reaches the
real working tree.

## Export (repo -> sandbox)

`plan_step_workspace` walks the repo and copies everything except: any `.git`
component, declared caches, the run state dir, `sync_excludes:`, and gitignored
paths (resolved host-side via `git check-ignore` in
`core/execution/gitignore.resolve_ignored_paths`). Caches are **bind-mounted
rw** from `{isolation.state_dir}/caches/<name>` at the same relative path, so
cache writes hit the host directly. `_copy` uses
`shutil.copy2(src, dst, follow_symlinks=False)` - symlinks are replicated as
symlinks.

## Sync-back (sandbox -> repo)

`sync_back()` snapshots both trees (rel-path -> sha256; symlinks hashed by link
target), classifies additions/deletions/modifications, filters with `_declared`
(`.git`, caches, excludes, gitignored, declared-rw prefix match), then applies
`shutil.copy2(..., follow_symlinks=False)` and `unlink`. Deletion propagates.

When an `engine-allowlist.yaml` exists in the active AI-DLC unit dir
(`resolve_engine_allowlist`), every synced path must match it; otherwise the
step fails **before** any copy/delete (`lane_violations` -> `SandboxError`).
Absent allowlist = unrestricted.

`path_excluded`/`path_allowed` (`core/paths.py`) use component-prefix matching
for literal entries and `fnmatch.fnmatchcase` on the full posix relpath for
wildcards (`*` spans `/`). `core/workspace_policy.py` serialises the neutral
policy (excludes, caches, write_paths, per-step mounts) into
`BackendOpenRequest.metadata['workspace_policy']` for plugin backends.

## Constraints

- Sync-back is skipped entirely when a stop/cancel arrived mid-exec
  (`_run_profile` checks `self._stop`), so partial export state is never
  promoted.
- The export root itself is mounted rw whole-tree unless the step declares
  subpaths; a declaration of `.` rw means everything not excluded.
- Symlinks created inside the sandbox are faithfully reproduced into the real
  worktree, including link targets pointing outside the repo.

## Related

- [Sandbox Backend (Docker)](entities/sandbox_backend_docker.md)
- [CWE-22](vulnerabilities/CWE-22.md) - [CWE-59](vulnerabilities/CWE-59.md)
