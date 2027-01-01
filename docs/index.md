# fabriek

The code factory: gated, sandboxed, resumable agent loops over your codebase
{: .adl-subtitle }

Fabriek runs coding agents through a pipeline you define in one YAML file. Each
step gets only the files, network, and secrets you grant it. Your tests and
reviews decide what happens next, and the result is a commit on its own branch
for you to review.

**New here?** [Install fabriek](setup.md), then follow
[your first run](first-run.md).

## Get started

- [Install](setup.md) - Docker, pipx, the dev image, caching, troubleshooting
- [Your first run](first-run.md) - from `init` to a merged branch
- [Writing a plan](plans.md) - how to tell the agents what to build
- [How it works](architecture.md) - the parts, and one run end to end

## Guides

- [Adapting the pipeline](authoring.md) - fit the generated pipeline to your repo
- [Agent prompts](agent-prompts.md) - the files that define each agent
- [LLM providers](llm-providers.md) - API keys, GitHub Copilot, and Claude
- [Custom toolchains](toolchains.md) - use your own image and steps
- [Browser sandbox](browser-sandbox.md) - run Chromium inside the sandbox
- [Running several plans](fanout.md) - parallel runs, in one repo or many

## Security

- [Security model](security.md) - what is enforced, by what, and the limits
- [Files and network](permissions.md) - `mounts:` and `egress:`
- [Secrets](secrets.md) - granting a secret to one step

## Reference

- [CLI](cli.md) - every command and flag
- [pipeline.yaml](pipeline.md) - every field
- [Error codes](errors.md) - what each `AE-SBX` code means
- [Environment and files](environment.md) - variables, and where state lives
- [Known issues](known-issues.md)

## Extend

- [Actions, tools, and loaders](extensions.md)
- [Backend plugins](plugin-api.md)
- [Python API](api.md)

## Contribute

- [Development environment](development.md)

## Roadmap

- [Roadmap](roadmap.md) - planned security, assurance, and cloud execution work
