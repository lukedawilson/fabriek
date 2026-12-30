<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/lukedawilson/fabriek/main/docs/assets/fabriek-logo-on-dark.svg">
    <img src="https://raw.githubusercontent.com/lukedawilson/fabriek/main/docs/assets/fabriek-logo-on-light.svg" alt="fabriek" height="56">
  </picture>
</h1>

> **The code factory: gated, sandboxed, resumable agent loops over your codebase.**

Describe your pipeline in one YAML file - agent steps, mechanical test gates, and
trusted actions - and `fabriek` runs it end to end: agent and command steps get
kernel-level sandboxing via Docker, verdicts route the graph, every boundary is
checkpointed, and nothing gets committed until every gate passes.

![The live graph view - pipeline graph with fail loopbacks, summary tiles, per-stage consoles, and event log](https://raw.githubusercontent.com/lukedawilson/fabriek/main/docs/viz-pipeline.png)

## Key features

- **A tool, not a wiring project.** One CLI entry point, opinionated defaults,
  fixed safety policies. You write the pipeline and the agent definitions -
  nothing else.
- **Deterministic.** Same pipeline + same state means the same routing.
  Verdicts are parsed from files and validated tool calls, retries are
  bounded, nothing is best-effort.
- **Sandboxed by default.** The agent's shell and every command step run
  inside an always-on Docker sandbox: network off by default, writes only to
  declared `mounts:`, no `.git`. If no sandbox is available, the run stops
  instead of degrading.
- **Crash-safe and resumable.** Every boundary is checkpointed; interrupt a
  run and resume it from the exact checkpoint with `--resume`, notes intact.
- **Watchable.** A live browser graph view with per-stage consoles and an
  event log, a browsable run history, and markdown reports.

  ![The history view - aggregate loop-health and TDD metrics with filters](https://raw.githubusercontent.com/lukedawilson/fabriek/main/docs/viz-history.png)
- **Gated commits.** A single commit point that fires only when every gate
  passed and the worktree was clean at start.
- **Supply-chain careful.** A digest-pinned dev image, a locked-by-default
  dependency policy, and a CVE-audited restore step.
- **Secret-safe.** Secrets are refs in config, values in the host environment,
  opted in per step, and scrubbed from every engine-written output; the
  workspace may not contain `.env*` files.
- **Onboarding that stays honest.** `init` scaffolds a working loop for your
  repo, `doctor` probes the host before every run, `upgrade` installs the
  latest release or a version you name.
- **Extensible.** Plugins add your own actions, tools, and document loaders,
  loaded from outside the workspace only.

## Supported platforms

The engine is plain Linux under the hood and runs wherever a compliant
Docker engine does:

| Platform | Support |
| --- | --- |
| **Linux** | Native. Docker Engine, OrbStack, Colima, or podman with docker compat. |
| **macOS** | Native. Docker Desktop, OrbStack, or Colima. |
| **Windows** | Via **WSL2** (Ubuntu distro). Enable Docker Desktop's WSL integration (or run Docker Engine inside the distro) and keep the repo on the WSL filesystem (`~/dev/...`), not `/mnt/c` - bind-mounting a 9p path into containers breaks permissions and is slow. |

## Quickstart

### Prerequisites

| Requirement | Detail |
| --- | --- |
| Python | >= 3.12 |
| Git repository | A git repository whose `HEAD` contains the pipeline and plan: every run starts from `HEAD` in its own worktree. |
| Docker engine | Engine API >= 1.43 (Engine 24). Any compliant engine works - Docker Desktop, OrbStack, Colima, Rancher Desktop, podman docker-compat. On Windows, run under WSL2: the repo must live on the WSL filesystem, not /mnt/c. |
| LLM API key | The env var named by your pipeline's `api_key_env` (e.g. `OPENAI_API_KEY`) must be set - a missing key fails fast, naming it. Alternatively, `fabriek copilot-login` authenticates a Copilot subscription, and a Claude Pro or Max subscription runs on Anthropic's own endpoint after `fabriek claude-login` (see [LLM providers](https://docs.fabriek.io/llm-providers/)). |

### Installation

```bash
pipx install fabriek
pipx runpip fabriek uninstall -y orjson   # unpatched advisories; fabriek ships a replacement
fabriek --version
```

Install with **pipx**: the engine's venv lives outside the workspace, so it
is unmounted from the sandbox and never agent-writable. On the first run the
engine pulls the digest-pinned dev image and verifies its digest. Setup
details and troubleshooting live in the [setup guide](https://docs.fabriek.io/setup/).

### Running a specific version

`pipx run` executes a named release in a cached temporary environment
without changing the global install:

```bash
pipx run --spec "fabriek==<version>" fabriek doctor
```

The first run downloads that release; later runs reuse pipx's cache. Use it
when a branch needs an engine version different from the one on your PATH.

### Your first loop

```bash
cd <your-repo>
fabriek init --profile python                     # writes the pipeline + agents
# or: --profile dotnet-node, rust
# or any toolchain image: --profile ./my-profile.yaml --recipe ./my-recipe.yaml

# write the change you want in plans/my-change.md, then commit it with the pipeline
git add .gitignore fabriek fabriek.env.example plans
# profiles also write premise files: include them too (dotnet-node writes NuGet.Config)
# git add NuGet.Config
git commit -m "Add fabriek pipeline"

export OPENAI_API_KEY=...   # whatever api_key_env names; the default model needs a DeepSeek key
fabriek fabriek/pipeline.yaml --plan plans/my-change.md --dry-run  # validate - no LLM, no Docker
fabriek fabriek/pipeline.yaml --plan plans/my-change.md            # run it
```

Runs start from `HEAD` in their own git worktree, so the pipeline and the plan
must be committed first. The `python` profile expects a `tests/` folder and a
`[dev]` extra that installs `pytest` and `pip-audit`.

`init` scaffolds `fabriek/pipeline.yaml` plus the agent files it
names; `--dry-run` loads and validates with no LLM, no Docker, and no state
writes. Bundled profiles cover `python`, `dotnet-node`, and `rust`; for any
other toolchain, pass your own profile and recipe files and point the
profile's `isolation.image` at your image (see the
[setup guide](https://docs.fabriek.io/setup/)). A minimal pipeline looks like:

```yaml
name: my-construction-loop

llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: OPENAI_API_KEY
  reasoning_effort: medium

max_attempts: 20
agents_dir: sdk_agents
lockfiles: [uv.lock]

steps:
  - name: dev
    agent: dev
    mounts: [{ path: ., mode: rw }]
    produces: implementation-summary.md
    on_pass: test

  - name: test
    command: .venv-sandbox/bin/python -m pytest tests/ -q
    mounts: [{ path: ., mode: rw }]
    on_pass: review
    on_fail: { goto: dev, retry: true }

  - name: review
    agent: review
    mounts: [{ path: ., mode: ro }]
    artifact: review-findings.md
    verdicts: { pass: APPROVED, fail: NEEDS CHANGES }
    on_pass: commit
    on_fail: { goto: dev, retry: true }

  - name: commit
    action: commit
    params: { message: "feat: construct {subject}" }
```

Every field - per-step isolation, mounts and egress, secrets, dependency
policy, named LLM profiles - is in the
[pipeline.yaml reference](https://docs.fabriek.io/pipeline/).

## Documentation

| Page | What it covers |
| --- | --- |
| [Architecture](https://docs.fabriek.io/architecture/) | The five layers, one full run end to end, and the host-boundary security model |
| [CLI](https://docs.fabriek.io/cli/) | Run flags, resuming, the live view, reports, container management, and onboarding commands |
| [pipeline.yaml](https://docs.fabriek.io/pipeline/) | The complete configuration reference: steps, isolation, secrets, networking, dependency policy |
| [Backend plugins](https://docs.fabriek.io/plugin-api/) | The public backend plugin API: contract, registration, lifecycle, conformance, and an AKS walkthrough |
| [LLM providers](https://docs.fabriek.io/llm-providers/) | OpenAI-compatible endpoints (OpenAI, DeepSeek, and others), the GitHub Copilot subscription, and the Claude subscription |
| [LLM credentials for installers](https://docs.fabriek.io/install-for-agents/) | The credential decision tree: API key, Copilot subscription, or Claude subscription, with the exact `llm:` block for each |
| [Authoring a loop](https://docs.fabriek.io/authoring/) | From `init` to a committed pipeline: agent files, stage lineup, adaptation checklist |
| [Setup and troubleshooting](https://docs.fabriek.io/setup/) | Docker engines, the dev image, caching, error codes |
| [Browser sandbox](https://docs.fabriek.io/browser-sandbox/) | Running a browser inside the sandbox |
| [Known issues](https://docs.fabriek.io/known-issues/) | Container lifecycle edge cases |

## Contributing

Read [AGENTS.md](https://github.com/lukedawilson/fabriek/blob/main/AGENTS.md) first -
it is the instruction set for both human and agent contributors - then see
[CONTRIBUTING.md](https://github.com/lukedawilson/fabriek/blob/main/CONTRIBUTING.md)
for the development workflow and the OpenCode commands.

## License

Fabriek is licensed under the
[Apache License 2.0](https://github.com/lukedawilson/fabriek/blob/main/LICENSE).
Contributions are accepted under the
[Contributor License Agreement](https://github.com/lukedawilson/fabriek/blob/main/CLA.md).

The Fabriek name and logo are trademarks of Luke Wilson. See
[TRADEMARK.md](https://github.com/lukedawilson/fabriek/blob/main/TRADEMARK.md)
for the permitted uses.

---

Built on [OpenHands SDK](https://github.com/OpenHands/software-agent-sdk) and
[LangGraph](https://github.com/langchain-ai/langgraph).
