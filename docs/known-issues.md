# Known issues

## Unregistered containers

Containers that predate the engine's container registry carry no registry
record, so `fabriek containers` classifies them `unregistered`.
Ownership is unproven, so `containers --reap` never removes them
automatically: they surface in the report and are removed only after
ownership is proven from the audit log.

## Verifying container ownership

Before removing any loop container:

1. Use `fabriek containers --json` to resolve each engine container
   to its registry record, owner pid, and a `live`/`orphaned`/`stale-entry`
   verdict. Do not reason from `ps` output or static CPU time: I/O-bound
   steps (restore, test) burn almost no CPU while healthy, so a step that
   looks hung is usually just waiting on network or disk.
2. Run state lives under `~/.fabriek/runs/<pipeline-hash>/` (or the
   pipeline's explicit `state_dir`), not inside the workspace.
3. If ownership cannot be proven, leave the container alone and surface it
   to the owner instead of removing it.

---

A run started over a dirty worktree skips its auto-commit by design (the
human commits); restarting over a killed run's uncommitted changes is
expected to skip the commit step.

## Fanout worktree missing a late-committed plan

`fabriek <pipeline> --plan <path>` creates one worktree per plan and
re-roots the `--plan` path into that worktree. An existing worktree is
reused, not recreated. If the worktree was created before the plan file
was committed, the parent still accepts the path because it exists in the
current checkout, but the child reads the re-rooted path from the older
worktree and aborts with:

```text
Plan doc not found: <worktree>/<plan path>
```

The child opens the backend before it resolves the plan, so the failed
run can still start and close a sandbox before exiting.

To recover, commit the plan first, then either fast-forward the existing
worktree to the current base:

```text
git -C <worktree> merge --ff-only <base branch>
```

or remove the worktree and its branch, then rerun the fanout. The preflight
does not currently prove that a document is tracked in the base commit or
present in a reused worktree.
