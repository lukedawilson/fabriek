# Agent prompts

Each agent is a Markdown file in the folder named by `agents_dir:`. A step with
`agent: review` uses `review.agent.md`.

```markdown
---
name: review
tools: [terminal, record_verdict]
---
# Review agent

You review a change to the billing service against its plan.

## What to check
...
```

| Field | Meaning |
| --- | --- |
| `name` | Must match the file name and the step's `agent:` value |
| `tools` | The tools this agent may use |

| Tool | Needed by |
| --- | --- |
| `terminal` | Any agent that reads files or runs commands. It runs in the sandbox. |
| `record_verdict` | Any agent whose step has `verdicts:` |

Do not list `file_editor`, a tool from the underlying SDK. Fabriek rejects a
prompt that lists it, because it edits files on your machine directly, outside the
sandbox. Agents edit files through `terminal`.

To add your own, see [Custom tools](extensions.md#custom-tools).

## What the agent receives

Fabriek builds each message from:

- the prompt file
- the plan
- the files in `additional_files:`
- the brief, if an earlier step wrote one
- the results of earlier steps
- after a failure, the output that caused it

You do not need to repeat any of that in the prompt.

To add instructions for one step only, set `custom_prompt:` on it. The value is
text, or the path of a file relative to the pipeline.

## Three common roles

| Role | Finishes with | Files |
| --- | --- | --- |
| **dev** | A written summary, saved under the step's `produces:` name | rw |
| **review** | `APPROVED` or `NEEDS CHANGES` | ro |
| **qa** | `PASS`, `FAIL`, or `UNVERIFIABLE` | ro, or rw with network if it runs the app |

The verdict words are yours. They must match the step's `verdicts:`.

## Writing a good prompt

**Describe the sandbox.** Say which folders are writable, whether there is a
network, and which checks have already run. An agent that expects to run
`npm install` will waste attempts finding out that it cannot.

**List what cannot work.** For example: "Package downloads fail here. The restore
step does them." Tell the agent to try such a command once at most.

**Make failures count.** Tell the dev agent to fix everything listed under
"Previous attempt feedback" and "Mechanical gate output" before anything else.

**Do not repeat work.** The review and qa agents do not need to run the test
suite again if a step has already run it. Ask them to check what the tests miss.

**Ask for evidence.** Have qa list each requirement in the plan with what proves
it. "Looks correct" is not evidence.

**Leave git alone.** Commits, pushes, checkouts, resets, rebases, and tags are
blocked. There is no `.git` folder in the sandbox, so `git status` does not work
either.

## Commands an agent may not run

Fabriek refuses git changes and anything containing the word `docker`. Add your
own patterns for a step:

```yaml
- name: dev
  agent: dev
  forbidden_commands: ["npm install", "pip install"]
```

Each entry is a regular expression. The agent is told that the command is
forbidden. This guides an agent; it is not a security boundary, because a script
can run a command without naming it. The [sandbox](security.md) is the boundary.
Command steps are not checked.
