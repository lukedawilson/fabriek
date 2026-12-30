# Writing a plan

A plan tells the agents what to build. It is an ordinary Markdown file with no
required format. The dev agent works from it, and the review and qa agents
check the result against it.

```bash
fabriek fabriek/pipeline.yaml --plan plans/rate-limit.md
```

## A template

```markdown
# Limit login attempts

## Why

Password guessing is not limited. We want to slow it down without locking
people out of their accounts.

## Change

- After 5 failed logins for one account in 15 minutes, return 429.
- Include a Retry-After header.
- A successful login resets the count.

## Out of scope

- Limiting by IP address.
- Any change to the login form.

## Tests

- The sixth failure in 15 minutes returns 429.
- The sixth attempt succeeds if the window has passed.
- A successful login resets the count.

## Notes

- Use the existing Redis client in `app/cache.py`.
- Follow the pattern in `app/limits/uploads.py`.
```

## What makes a plan work

- **One change per plan.** Aim for something you would review as one pull
  request. Split bigger work into several plans.
- **Say how to tell it is done.** The review and qa agents need something to
  check. "Returns 429 on the sixth failure" can be checked; "handles abuse
  better" cannot.
- **Say what not to do.** An agent will often tidy up nearby code unless you
  rule it out.
- **Point at existing code.** Naming a file to follow is quicker and more
  reliable than describing your conventions.
- **Mention new dependencies.** By default the agent may not add any. See
  [dependency policy](pipeline.md#dependency-policy).

Put rules that apply to every plan in `AGENTS.md`, and list that file under
`additional_files:` in the pipeline.

## Where plans live

Anywhere in the repo, as long as they are committed. The file name matters: it
becomes the branch and worktree name, so `plans/rate-limit.md` runs on
`loop/fanout/rate-limit`.

After a successful run, fabriek adds a "Status: COMPLETED" line to the copy in
the worktree.

## Several plans at once

Repeat the flag. Each plan gets its own branch and runs in parallel:

```bash
fabriek fabriek/pipeline.yaml --plan plans/rate-limit.md --plan plans/audit-log.md
```

Plans that change the same files will conflict when you merge them. See
[Running several plans](fanout.md).

## Using AI-DLC

If your repo uses the AI-DLC method, load its extension and pass a unit instead
of a plan:

```yaml
extensions:
  - fabriek.engine.extensions.aidlc:AidlcExtension
```

```bash
fabriek fabriek/pipeline.yaml --aidlc-unit unit-3
```

The value is the exact folder name under `aidlc-docs/construction/`. With no
flag, fabriek uses the current unit named in `aidlc-docs/aidlc-state.md`.

To read tasks from somewhere else, write a
[document loader](extensions.md#document-loaders).
