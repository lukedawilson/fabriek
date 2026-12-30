# CLI

```text
fabriek [PIPELINE] [flags]
fabriek <command> [flags]
```

Without `PIPELINE`, fabriek uses `fabriek/pipeline.yaml`. With no arguments at
all, it prints help.

## Commands

| Command | What it does |
| --- | --- |
| [`fabriek [PIPELINE]`](#running-a-pipeline) | Run a pipeline |
| [`fanout`](#fanout) | Run pipelines in several repositories |
| [`init`](#init) | Create a pipeline and agent prompts |
| [`doctor`](#doctor) | Check your machine and repo |
| [`upgrade`](#upgrade) | Install a newer version |
| [`report`](#report) | Browse past runs |
| [`run-status`](#run-status) | Show the latest run |
| [`containers`](#containers) | List or remove sandbox containers |
| [`backend`](#backend) | List or inspect backend plugins |
| `copilot-login`, `copilot-models` | Use a [GitHub Copilot subscription](llm-providers.md#github-copilot-subscription) |
| `claude-login` | Use a [Claude subscription](llm-providers.md#claude-subscription) |

## Running a pipeline

```bash
fabriek fabriek/pipeline.yaml --plan plans/rate-limit.md
```

| Flag | Meaning |
| --- | --- |
| `--plan <file>` | The plan to work from. Repeat it to run several at once. |
| `--aidlc-unit <name>` | An AI-DLC unit instead of a plan. Needs [the extension](plans.md#using-ai-dlc). |
| `--dry-run` | Check the pipeline and show what would run |
| `--max-attempts <n>` | Override `max_attempts` |
| `--env <file>` | Load variables from a file outside the repo |
| `--backend <name>` | Use another [backend](plugin-api.md) |
| `--base-ref <ref>` | Start from this commit or branch. Default: `HEAD`. |
| `--worktree-root <dir>` | Create worktrees here. Default: beside your repo. |
| `--no-viz` | Do not start the live view |
| `--viz-port <port>` | The live view's port. Default: `8321`. `0` picks a free one. |
| `--resume <thread-id>` | Continue an interrupted run. Use it inside the run's worktree. |
| `--version` | Print the version |

Put `PIPELINE` before the flags. It must be committed.

Each run gets its own worktree and branch, `loop/fanout/<plan-name>`. In a
worktree that fabriek created, the run happens in place. That is how you resume:

```bash
cd ../fanout-rate-limit
fabriek fabriek/pipeline.yaml --resume <thread-id> --plan plans/rate-limit.md
```

**What `--dry-run` checks:** the pipeline's fields, routes, and references, that
the pipeline is committed, and that companions exist. It does not call a model,
start Docker, or check that the agent files exist.

## fanout

```bash
fabriek fanout fanout.yaml
```

Runs pipelines in the repositories listed in a
[manifest](fanout.md#across-repositories). It accepts `--base-ref`,
`--worktree-root`, `--dry-run`, `--max-attempts`, `--no-viz`, `--viz-port`,
`--env`, and `--backend`.

## init

```bash
fabriek init --profile python
```

| Flag | Meaning |
| --- | --- |
| `--profile <name or file>` | `python`, `dotnet-node`, `rust`, or [your own](toolchains.md). Default: `python`. |
| `--recipe <name or file>` | The steps to use, if they differ from the profile's |
| `--yes` | Accept the defaults without asking |
| `--dir <path>` | The repo to write to. Default: the current folder. |
| `--solution <file>` | The .NET solution, for `dotnet-node` |
| `--frontend-dir <path>` | The frontend folder, for `dotnet-node` |

It does nothing if a `fabriek/` folder already exists.

## doctor

```bash
fabriek doctor
```

| Flag | Meaning |
| --- | --- |
| `--fast` | Skip the slower network checks |
| `--fix` | Apply the safe, reversible fixes, printing each one first |
| `--json` | Print results as JSON |

## upgrade

```bash
fabriek upgrade [VERSION]
```

Installs the latest release with pipx, or the version you name. Your repos are
not changed.

## report

```bash
fabriek report
```

| Flag | Meaning |
| --- | --- |
| `--markdown` | Print a report instead of opening a browser. Add a run ID for one run in detail. |
| `--since <date>`, `--until <date>` | Only runs that started in this period |
| `--status <status>` | `success`, `failed`, `interrupted`, or `running` |
| `--port <port>` | The server's port. Default: `8321`. |
| `--runs-root <dir>` | Look for runs here |

## run-status

```bash
fabriek run-status [PIPELINE]
```

Shows the latest run as a diagram with the current step marked. `--json` prints
it as JSON. `--install` adds a `/run-status` command to OpenCode.

## containers

```bash
fabriek containers
fabriek containers --reap
```

Lists the containers and networks fabriek has started. `--reap` removes the ones
whose run has ended. `--json` prints JSON.

Fabriek also removes leftovers from crashed runs when the next run starts.

## backend

```bash
fabriek backend list
fabriek backend inspect <name>
```

Both accept `--json`.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success. With several runs, all of them passed. |
| `1` | A run failed, or could not start |
| `2` | A wrong flag, or a missing pipeline, plan, or manifest |

Inside a run's own worktree, a missing pipeline exits with `1`.

Errors are one line that starts with `fabriek:`. Set `FABRIEK_TRACEBACK=1` to see
the full traceback.
