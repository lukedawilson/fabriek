# fabriek manual

fabriek is the code factory for agentic software development. It runs gated, sandboxed, resumable agent loops over your codebase.

## Start here

The [README quickstart](https://github.com/lukedawilson/fabriek#quickstart) covers installation and your first loop. For credentials, Docker engine setup, and troubleshooting, see [Setup and troubleshooting](setup.md). To define or adapt a pipeline, start with [Authoring a loop](authoring.md) and the [pipeline.yaml reference](pipeline.md).

## Manual

| Page | What it covers |
| --- | --- |
| [Architecture](architecture.md) | The five layers, one full run end to end, and the host-boundary security model |
| [CLI](cli.md) | Run flags, resuming, the live view, reports, container management, and onboarding commands |
| [pipeline.yaml](pipeline.md) | The complete configuration reference: steps, isolation, secrets, networking, and dependency policy |
| [Backend plugins](plugin-api.md) | The backend plugin contract, registration, lifecycle, and conformance |
| [Programmatic API](api.md) | Running pipelines and inspecting results from Python |
| [LLM providers](llm-providers.md) | OpenAI-compatible endpoints, GitHub Copilot, and Claude subscriptions |
| [LLM credentials for installers](install-for-agents.md) | The credential decision tree and exact `llm:` block for each provider |
| [Authoring a loop](authoring.md) | Agent files, stage lineup, and pipeline adaptation |
| [Setup and troubleshooting](setup.md) | Docker engines, the dev image, caching, and error codes |
| [Browser sandbox](browser-sandbox.md) | Running a browser inside the sandbox |
| [Known issues](known-issues.md) | Container lifecycle edge cases |
| [Development](development.md) | Local development, tests, docs, and releases |
