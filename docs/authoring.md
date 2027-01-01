# Adapting the pipeline

`fabriek init` writes a pipeline that works for a typical project. This page
helps you fit it to yours.

## What init gives you

| Step | Kind | Files | Network | What it does |
| --- | --- | --- | --- | --- |
| `brief` | brief | - | - | Condenses your rules and the plan for the later agents |
| `prepare` | command | rw | package hosts | Builds the virtualenv and records the dependency-audit baseline |
| `dev` | agent | rw | off | Makes the change |
| `restore` | command | rw | package hosts | Installs dependencies and checks them for known vulnerabilities |
| `test` | command | rw | off | Runs your tests |
| `review` | agent | ro | off | Checks the change against the plan and your rules |
| `qa` | agent | ro | off | Checks that the change does what the plan asked |
| `commit` | action | - | - | Commits to the run's branch |

A failure in `prepare`, `restore`, `test`, `review`, or `qa` goes back to
`prepare`. This table describes the `python` profile; the others differ
slightly.

## A checklist

**Do these first:**

1. **Set your LLM.** Edit the `llm:` block. See [LLM providers](llm-providers.md).
2. **Check the commands.** Make sure `restore` and `test` run what you would run
   by hand.
3. **Share your rules.** List `AGENTS.md`, coding standards, or design notes
   under `additional_files:`. Every agent receives them.
4. **Edit the agent prompts.** Check that they describe your project. See
   [Agent prompts](agent-prompts.md).
5. **Decide what happens when QA is unsure.** The generated pipeline commits
   anyway. Set `on_unverifiable: failure` on `qa` to stop instead.

**Then consider these:**

6. **Dependencies.** `init` sets `deps_policy: open`, which lets the agent add
   them. Use `locked` with a lockfile to prevent that. See
   [dependency policy](pipeline.md#dependency-policy).
7. **Different models for different steps.** Declare them under `llms:` and pick
   one with `llm: <name>`. A stronger model for `review` is a good place to
   spend more.
8. **Build output.** List folders such as `**/bin/**` under `sync_excludes:` so
   that they are not copied back.
9. **Attempts.** `init` sets `max_attempts: 20`. Lower it to limit cost.

## Common changes

### Add a check

Any command can be a step. Give it a route for failure:

```yaml
- name: lint
  command: .venv-sandbox/bin/ruff check .
  mounts: [{ path: ., mode: ro }]
  on_pass: test
  on_fail: { goto: dev, retry: true }
```

Then point the previous step's `on_pass:` at `lint`.

### Put cheap checks first

Order steps so that quick commands come before agents. A failed lint costs
seconds; a review costs tokens.

### Test against a real service

```yaml
- name: integration
  command: pytest tests/integration -q
  mounts: [{ path: ., mode: rw }]
  secrets: [stripe]
  network: true
  egress: { targets: [api.stripe.com] }
  on_pass: review
  on_fail: { goto: dev, retry: true }
```

See [Secrets](secrets.md) and [Files and network](permissions.md).

### Remove a step

Delete it, and change any route that pointed to it. The dry run reports routes
that lead nowhere.

## Check your changes

Commit first, because runs start from your last commit. Include the pipeline,
generated files, any profile premise files (for example `NuGet.Config` for
`dotnet-node`), and the plan:

```bash
git add .gitignore fabriek fabriek.env.example plans
# include profile premise files too (for example NuGet.Config for dotnet-node)
git commit -m "Add fabriek pipeline"
fabriek fabriek/pipeline.yaml --plan plans/my-change.md --dry-run
fabriek fabriek/pipeline.yaml --plan plans/my-change.md
```

The dry run loads and prints the resolved plan with no LLM, no Docker, and no
state writes. It checks the pipeline's fields and routes. It does not check
that the agent files exist or that your commands work.
