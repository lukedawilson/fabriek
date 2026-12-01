# fabriek

The code factory: gated, sandboxed, resumable agent loops over your codebase
{: .adl-subtitle }

The [README](https://github.com/lukedawilson/fabriek/blob/main/README.md)
carries the pitch, the key features, and a quickstart; the pages below are the
manual.

- [Architecture](architecture.md) - the five layers, one full run end to end,
  and the host-boundary security model
- [CLI](cli.md) - run flags, resuming, the live view, reports, container
  management, and onboarding commands
- [pipeline.yaml reference](pipeline.md) - the complete configuration
  reference: steps, isolation, secrets, networking, dependency policy
- [LLM providers](llm-providers.md) - OpenAI-compatible endpoints and the
  GitHub Copilot subscription
- [Installing for agents](install-for-agents.md) - the LLM credential
  decision tree: API key, Copilot subscription, or Claude subscription,
  with the exact `llm:` block for each
- [Authoring a loop](authoring.md) - from `init` to a committed pipeline:
  agent files, stage lineup, adaptation checklist
- [Setup and troubleshooting](setup.md) - Docker engines, the dev image,
  caching, error codes
- [Browser sandbox](browser-sandbox.md) - running a browser inside the
  sandbox
- [Known issues](known-issues.md) - container lifecycle edge cases
- [Development environment](development.md) - hacking on the engine itself
