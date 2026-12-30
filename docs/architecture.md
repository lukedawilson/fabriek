# How it works

You write a pipeline and the prompts for its agents. Fabriek runs them, and
decides what happens after each step.

| Part | What it is | Who writes it |
| --- | --- | --- |
| **Plan** | A Markdown file that says what to build | You, for each change |
| **Pipeline** | `pipeline.yaml`: the steps, what each can touch, and where to go next | You; `init` writes the first version |
| **Agent prompts** | One Markdown file for each agent | You; `init` writes the first version |
| **Engine** | Runs the steps, applies the routes, saves progress | Fabriek |
| **Sandbox** | A Docker container for each step | Fabriek, or [another backend](plugin-api.md) |
| **Extensions** | Your own actions, tools, and document loaders | You, if you need them |

## One run, step by step

```mermaid
flowchart LR
    dev["agent: dev"] --> test{{"command: test"}} --> review["agent: review"] --> qa["agent: qa"] --> commit["action: commit"]
    test -- fail --> dev
    review -- fail --> dev
    qa -- fail --> dev
```

1. **Worktree.** Fabriek creates a git worktree and a branch from your last
   commit. Your checkout is not touched.
2. **dev.** The agent gets the plan and the shared files, and edits a copy of
   the worktree in a sandbox.
3. **test.** A command runs your tests. Exit code 0 passes. Anything else sends
   the output back to `dev`.
4. **review and qa.** Each agent must finish by calling a `record_verdict` tool.
   Fabriek acts on that call and ignores what the agent says in prose.
5. **commit.** The engine commits the result to the branch.

A failure that returns to `dev` uses one attempt. When the attempts run out,
the run fails and nothing is committed.

These are the usual steps, not fixed ones. You can add, remove, and reorder
them in `pipeline.yaml`.

## What makes it predictable

- **The engine picks the next step.** An agent cannot skip a step or choose
  where to go.
- **Results are checked, not interpreted.** A command passes on its exit code. An
  agent's verdict must be one of the values you listed.
- **Loops have a limit.** `max_attempts` applies to the whole run.
- **Missing settings stop the run.** Fabriek does not guess a default for a
  missing key, secret, or file.

The agents themselves are not deterministic. The same plan can produce
different code, but it always goes through the same checks.

## Saved progress

State is saved between steps, outside the repo. If a run is interrupted, resume
it with `--resume` and its thread ID; it starts again from the step that did not
finish.

Because a resumed run starts from a fresh copy, build output that is not in git
is gone. Mark the command that creates it with `rerun_on_resume: true`.

## Host boundary (security model)

Agents and commands run in the sandbox. The engine, the LLM calls, the commit,
and the live view run on your machine. The [security model](security.md) covers
what is enforced, how, and [its limitations](security.md#limitations).
