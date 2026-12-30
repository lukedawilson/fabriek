# Running several plans

Every run works in its own git worktree and branch, so you can start several at
once.

## In one repository

Repeat `--plan`:

```bash
fabriek fabriek/pipeline.yaml --plan plans/rate-limit.md --plan plans/audit-log.md
```

| Plan | Worktree | Branch |
| --- | --- | --- |
| `plans/rate-limit.md` | `../fanout-rate-limit` | `loop/fanout/rate-limit` |
| `plans/audit-log.md` | `../fanout-audit-log` | `loop/fanout/audit-log` |

Your browser opens one page that lists every run, with a link to each live view.
When they finish, the terminal prints a table: `PASSED`, `FAILED`, `ABORTED`, or
`SKIPPED`. The views stay up until you press Ctrl-C.

The exit code is `0` only if every run passed.

Each run uses its own containers and makes its own LLM calls, so several plans
multiply the CPU, memory, and cost.

### Options

| Flag | Effect |
| --- | --- |
| `--base-ref <ref>` | Start from this commit or branch instead of `HEAD` |
| `--worktree-root <dir>` | Create the worktrees here |
| `--no-viz` | Do not start the live pages; exit when done |

### Running a plan again

Fabriek reuses the worktree and branch if they exist. It does not update them, so
a plan or pipeline you have changed since is not picked up. To bring the worktree
up to date:

```bash
git -C ../fanout-rate-limit merge --ff-only main
```

Or remove it and start again:

```bash
git worktree remove --force ../fanout-rate-limit
git branch -D loop/fanout/rate-limit      # deletes the run's commits
```

## Across repositories

List the repositories in a manifest file:

```yaml
# fanout.yaml
repos:
  api:
    path: ../api
    runs:
      - plan: plans/auth.md
      - plan: plans/audit-log.md
  web:
    path: ../web
    pipeline: fabriek/pipeline.yaml
    runs:
      - plan: plans/login-form.md
```

```bash
fabriek fanout fanout.yaml --dry-run
fabriek fanout fanout.yaml
```

| Key | Meaning |
| --- | --- |
| `path` | The repository, relative to the manifest. `${VAR}` and `~` work. It must be the root of a git worktree. |
| `pipeline` | The pipeline inside that repository. Default: `fabriek/pipeline.yaml`. |
| `runs` | One entry per run: a loader flag without its dashes, and its value. Leave it out to use the repository's default source. |

Each repository uses its own pipeline, extensions, and agents. If one fails, the
others continue.

Worktrees are named `fanout-<repo>@<plan>`. If a branch is already checked out
somewhere else, that run is skipped, and the message says how to free it.

To start fanouts from Python, see the [Python API](api.md).

## Run history

```bash
fabriek report                        # open the history in a browser
fabriek report --markdown             # print a summary
fabriek report --markdown <run-id>    # one run in detail
```

The history can be filtered by repository, fanout, status, and date. Runs that
set `state_dir:` to a folder outside `~/.fabriek/runs` are not included.
