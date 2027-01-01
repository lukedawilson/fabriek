# Your first run

This walks through one change in a Python repo, from `init` to a merged branch.
[Install fabriek](setup.md) first.

The `python` profile expects a `tests/` folder, and a `[dev]` extra in
`pyproject.toml` that installs `pytest` and `pip-audit`. For other languages,
use `--profile rust` or `--profile dotnet-node`, or see
[Custom toolchains](toolchains.md).

## 1. Generate the pipeline

From the root of your repo:

```bash
fabriek init --profile python
```

This writes:

| File | What it is |
| --- | --- |
| `fabriek/pipeline.yaml` | The steps, and what each one can touch |
| `fabriek/sdk_agents/*.agent.md` | The prompts for the dev, review, and qa agents |
| `fabriek.env.example` | A template for keeping keys outside the repo |
| `.gitignore` | A few added lines |

Open `fabriek/pipeline.yaml` and read the generated `prepare` command step and
each step's `mounts:` and `network:`. Then open the agent prompts and make sure
they describe your project.

## 2. Write a plan

A plan is a Markdown file that says what you want. Start with something small:

```markdown
# Add a --version flag

The CLI has no way to report its version.

## Change

- `mytool --version` prints the package version and exits with code 0.
- Read the version from the package metadata. Do not hard-code it.

## Tests

- `--version` prints the version in `pyproject.toml`.
- `--version` works when no other arguments are given.
```

Save it as `plans/version-flag.md`. [Writing a plan](plans.md) has more advice.

## 3. Commit

Runs start from your last commit, so anything uncommitted is not seen. This
applies to the dry run too.

```bash
git add .gitignore fabriek fabriek.env.example plans
git commit -m "Add fabriek pipeline"
```

## 4. Set your key

The generated pipeline uses DeepSeek, so `OPENAI_API_KEY` must hold a DeepSeek
key:

```bash
export OPENAI_API_KEY=...
```

To use another provider, a Copilot subscription, or a Claude subscription, edit
the `llm:` block first. See [LLM providers](llm-providers.md).

## 5. Check, then run

```bash
fabriek fabriek/pipeline.yaml --plan plans/version-flag.md --dry-run
```

The dry run checks the pipeline file and shows the branch and worktree the run
will use. It does not call a model or start Docker. It also does not check that
the agent files exist.

```bash
fabriek fabriek/pipeline.yaml --plan plans/version-flag.md --max-attempts 3
```

`--max-attempts 3` limits how many times a failure can go back to the agent.
The generated pipeline allows 20, which is a lot to spend on a first try.

Your browser opens a live view of the pipeline. Click a step to see its
console.

## 6. Review the result

The run works in its own git worktree, beside your repo. Your checkout is not
touched. When every step has passed, the change is committed there on the
branch `loop/fanout/version-flag`:

```bash
git diff HEAD...loop/fanout/version-flag
git log loop/fanout/version-flag -1
```

Review it as you would a colleague's branch, then merge it or open a pull
request. Fabriek never merges or pushes.

## 7. Clean up

Press Ctrl-C to stop the live view. A successful run marks the plan as
completed in the worktree, and does not commit that edit. Commit it if you want
to keep it, or discard it with `--force`:

```bash
git worktree remove --force ../fanout-version-flag
git branch -d loop/fanout/version-flag
```

## If it does not finish

| What happened | What to do |
| --- | --- |
| The run was interrupted | Resume it. The run's thread ID is shown in the live view and by `fabriek run-status`. |
| It ran out of attempts | Look at the failing step in `fabriek report`. A vague plan is a common cause. |
| It stopped with an `AE-SBX` code | See [Error codes](errors.md). |

To resume, go to the worktree and pass the same plan:

```bash
cd ../fanout-version-flag
fabriek fabriek/pipeline.yaml --resume <thread-id> --plan plans/version-flag.md
```
