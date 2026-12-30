# Known issues

## The run passed but did not commit

If the worktree has uncommitted changes when a run starts, the `commit` step is
skipped, so that it cannot pick up work that is not its own. This often happens
when you run a plan again after an interrupted run.

Check the worktree, then commit the changes yourself or discard them:

```bash
git -C ../fanout-<plan> status
```

## "Plan doc not found" for a plan that exists

A run reads the plan from its worktree. If the worktree was created before you
committed the plan, the plan is not there.

Commit the plan, then bring the worktree up to date:

```bash
git -C ../fanout-<plan> merge --ff-only <your-branch>
```

Or remove the worktree and its branch, then run again.

## Containers marked "unregistered"

`fabriek containers` shows this for containers that have no record of which run
started them. `--reap` never removes them.

Before you remove one yourself, make sure that nothing is using it:

1. Run `fabriek containers --json` and look for a matching live run.
2. Do not judge by CPU use. A step that is waiting on the network or disk looks
   idle.
3. If you cannot tell, leave it alone.

## Files owned by the wrong user

Containers run with your user ID. If you find files owned by root in a worktree,
they came from something else, such as a container you started yourself. Fix
them with `sudo chown -R $USER <worktree>`.
