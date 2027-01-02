# CWE-59 - Symlink Following Across the Export Boundary

**Where it can occur in this codebase:**

- `src/fabriek/backends/docker/sync_back.py` `_snapshot` hashes a symlink by its
  link target (`link:` + sha256 of `os.readlink`), and `sync_back` then calls
  `shutil.copy2(src, dst, follow_symlinks=False)`. An agent with an rw mount can
  therefore create `docs/notes.md -> /home/operator/.ssh/id_rsa` (or any path)
  in the export, and sync-back reproduces **that symlink** in the real worktree.
- `src/fabriek/backends/docker/step_workspace.py` `_copy` uses the same
  `copy2(..., follow_symlinks=False)`, so a symlink in the workspace is
  replicated into the export verbatim (the target then resolves against the
  *container* filesystem, not the host).
- The walks in `_snapshot` / `plan_step_workspace` do not descend into symlinked
  directories (default `os.walk(followlinks=False)`), which is the correct
  default and must not be changed.

## Why it matters downstream

`engine/actions.py` `commit` runs `git add -A` in the workspace, so a planted
symlink is staged and committed; any later host-side consumer (the operator, a
CI job, the next run's `additional_files:` read) that opens the path follows the
link. The `copy2` family is the only place in the sync path where link-ness is
preserved deliberately - it should be paired with an explicit
reject-symlinks-exiting-the-root rule if link targets are ever consumed
host-side.

## What not to do

- Do not resolve a symlink from the untrusted tree against the host filesystem
  (`path.resolve()` / `.read_bytes()` on a link) - the code already avoids this
  in `_digest` for exactly this reason (dangling host-darwin venv links).
- Do not `os.walk(..., followlinks=True)` or `shutil.copytree(..., symlinks=False)`
  over an agent-writable tree.
