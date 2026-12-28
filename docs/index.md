---
description: Gated, sandboxed, resumable agent loops over your codebase. Free and open source under Apache 2.0.
hide:
  - navigation
  - toc
---

<div class="fabriek-home" markdown="1">

<section class="home-hero" markdown="1">
<div class="home-split home-hero-split" markdown="1">
<div class="home-split-copy" markdown="1">
<p class="home-kicker">OPEN SOURCE / APACHE 2.0</p>

# The code factory for agentic software development

<p class="home-lede">Describe your pipeline in one YAML file. Fabriek runs agent steps, mechanical test gates, reviews, and trusted actions end to end, with Docker sandboxing for agent and command steps, checkpoints at every boundary, and no commit until every gate passes.</p>

<div class="home-actions" markdown="1">

[Get started](setup.md){ .home-button .home-button-primary }
[How it works](architecture.md){ .home-button }

</div>
</div>

<figure class="home-screenshot home-screenshot-live" aria-label="Fabriek live run view">
<div class="home-panel-header"><span><span class="home-mark" aria-hidden="true"></span>LIVE RUN</span><span>FABRIEK VIZ</span></div>
<a class="home-screenshot-link" href="viz-pipeline.png" aria-label="Open the live pipeline screenshot at full size">
<img src="viz-pipeline.png" alt="The fabriek live graph with pass and fail routing, run summary tiles, per-stage consoles, and event log" width="1118" height="917" loading="eager" fetchpriority="high">
</a>
<figcaption>Follow the run live: pipeline state, pass and fail routing, per-stage consoles, and the event log in one view.</figcaption>
</figure>
</div>

<div class="home-facts">
<div class="home-fact"><p class="home-fact-label">PIPELINE</p><p class="home-fact-value">One YAML file</p></div>
<div class="home-fact"><p class="home-fact-label">EXECUTION</p><p class="home-fact-value">Docker sandboxed</p></div>
<div class="home-fact"><p class="home-fact-label">RECOVERY</p><p class="home-fact-value">Checkpointed</p></div>
<div class="home-fact"><p class="home-fact-label">LICENSE</p><p class="home-fact-value">Apache 2.0</p></div>
</div>
</section>

<section class="home-section home-split home-loop" markdown="1">
<div class="home-split-copy" markdown="1">
<p class="home-kicker">THE LOOP</p>

## One YAML file. A complete engineering loop.

<p class="home-section-intro">Fabriek turns agent work into a pipeline you can inspect, control, and repeat. You define the stages and policies; the engine enforces the route.</p>

<div class="home-loop-steps">
<article class="home-loop-step" data-step="dev"><p class="home-card-index">01 / DECLARE</p><h3>Describe the work</h3><p>Combine agent steps, mechanical commands, and trusted actions in one pipeline. Keep agent instructions in versioned files beside it.</p></article>
<article class="home-loop-step" data-step="test"><p class="home-card-index">02 / VERIFY</p><h3>Enforce the outcome</h3><p>Route pass, fail, and unverifiable outcomes through explicit edges. Mechanical gates and validated verdicts decide what happens next.</p></article>
<article class="home-loop-step" data-step="commit"><p class="home-card-index">03 / DELIVER</p><h3>Commit only when green</h3><p>Explicit routes can send failed checks and rejected reviews back for bounded retries. The commit action runs only after every gate passes.</p></article>
</div>
</div>

<div class="home-command-panel home-loop-example">
<div class="home-panel-header"><span>EXAMPLE / PIPELINE.YAML</span><span>3 STEPS</span></div>
<div class="home-command-body" markdown="1">

```yaml
name: my-loop

llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: OPENAI_API_KEY

agents_dir: sdk_agents
lockfiles: [uv.lock]

steps:
  - name: dev
    agent: dev
    on_pass: test

  - name: test
    command: pytest -q
    on_pass: commit
    on_fail: { goto: dev, retry: true }

  - name: commit
    action: commit
    params: { message: "feat: {subject}" }
```

</div>
<div class="home-run">
<div class="home-run-header"><span>EXAMPLE RUN</span><span class="home-run-attempt">Attempt 2</span><button type="button" class="home-run-control" hidden>Replay</button></div>
<div class="home-run-graph" role="img" aria-label="Example run: dev passes, test fails and routes back to dev, test passes on the second attempt, then commit runs">
<div class="home-run-node" data-node="dev" data-state="pass"><span class="home-run-index">01</span><span class="home-run-name">dev</span><span class="home-run-state">pass</span></div>
<div class="home-run-node" data-node="test" data-state="pass"><span class="home-run-index">02</span><span class="home-run-name">test</span><span class="home-run-state">pass</span></div>
<div class="home-run-node" data-node="commit" data-state="pass"><span class="home-run-index">03</span><span class="home-run-name">commit</span><span class="home-run-state">pass</span></div>
<div class="home-run-back"><span>fail</span></div>
</div>
</div>
</div>
</section>

<section class="home-section" markdown="1">
<p class="home-kicker">CONTROL BY DEFAULT</p>

## Let agents work. Keep the engineering rules.

<p class="home-section-intro">The useful parts of automation without giving up isolation, traceability, or the final say on what lands.</p>

<div class="home-feature-grid">
<article class="home-feature-card"><p class="home-card-index">SANDBOXED BY DEFAULT</p><h3>Isolation that does not silently degrade</h3><p>Agent shells and command steps run in Docker with network off by default, writes only to declared mounts, and no <code>.git</code>. If no sandbox is available, the run stops.</p></article>
<article class="home-feature-card"><p class="home-card-index">DETERMINISTIC ROUTING</p><h3>Retries with a known limit</h3><p>The same pipeline and state produce the same routing. Verdicts come from files and validated tool calls, and retry routes are bounded.</p></article>
<article class="home-feature-card"><p class="home-card-index">CRASH-SAFE RESUME</p><h3>Continue from the checkpoint</h3><p>Every boundary is checkpointed. Interrupt a run and resume it with <code>--resume</code>, with its notes and execution state intact.</p></article>
<article class="home-feature-card home-feature-card-gated"><p class="home-card-index">GATED COMMITS</p><h3>One verified commit point</h3><p>A single commit action fires only when every gate passed and the worktree was clean at the start.</p></article>
<article class="home-feature-card"><p class="home-card-index">SECRET-SAFE</p><h3>References, not workspace files</h3><p>Configuration carries secret references, values stay in the host environment, access is opted in per step, and engine-written output is scrubbed.</p></article>
<article class="home-feature-card"><p class="home-card-index">SUPPLY-CHAIN CONTROLS</p><h3>Dependencies you can inspect</h3><p>A digest-pinned dev image, locked-by-default dependency policy, and CVE-audited restore step keep execution reproducible and visible.</p></article>
</div>
</section>

<section class="home-section home-split home-observability" markdown="1">
<div class="home-split-copy" markdown="1">
<p class="home-kicker">VISIBILITY</p>

## See the run, not just the final answer.

<p class="home-section-intro">Watch decisions as they happen, then use run history to understand how the loop behaves across attempts.</p>

<ul class="home-check-list">
<li>Live pipeline graph with pass and fail routes</li>
<li>Per-stage consoles and a chronological event log</li>
<li>Browsable run history and markdown reports</li>
<li>Loop-health, retry, attempt, and TDD metrics</li>
</ul>
</div>

<figure class="home-screenshot home-screenshot-history">
<div class="home-panel-header"><span><span class="home-mark" aria-hidden="true"></span>RUN HISTORY</span><span>FABRIEK VIZ</span></div>
<a class="home-screenshot-link" href="viz-history.png" aria-label="Open the run history screenshot at full size">
<img src="viz-history.png" alt="The fabriek history view with run filters, loop-health charts, retry and attempt distributions, and TDD metrics" width="1118" height="919" loading="lazy">
</a>
<figcaption>Filter runs, inspect attempts, and see where the loop spends its retries.</figcaption>
</figure>
</section>

<div class="home-band" markdown="1">
<section class="home-section home-split home-quickstart" markdown="1">
<div class="home-split-copy" markdown="1">
<p class="home-kicker">QUICKSTART</p>

## Your first loop.

<p class="home-section-intro">Install with pipx, scaffold a pipeline in your repository, validate it without an LLM or Docker, then start the run.</p>

<p class="home-prerequisites">Requires Python 3.12 or newer, Docker Engine API 1.43 or newer, and configured LLM credentials. Linux and macOS are native; Windows runs through WSL2.</p>

<div class="home-text-actions" markdown="1">

[Full setup guide](setup.md)
[View on PyPI](https://pypi.org/project/fabriek/)

</div>
</div>

<div class="home-command-stack">
<div class="home-command-panel">
<div class="home-panel-header"><span>01 / INSTALL</span><span>PIPX</span></div>
<div class="home-command-body" markdown="1">

```bash
pipx install --pip-args="--pre" fabriek
pipx runpip fabriek uninstall -y orjson
fabriek --version
```

</div>
</div>

<div class="home-command-panel">
<div class="home-panel-header"><span>02 / RUN</span><span>YOUR REPOSITORY</span></div>
<div class="home-command-body" markdown="1">

```bash
cd <your-repo>
fabriek init --profile python
export OPENAI_API_KEY=...
fabriek fabriek/pipeline.yaml --dry-run
fabriek fabriek/pipeline.yaml
```

</div>
</div>
</div>
</section>
</div>

<section class="home-section" markdown="1">
<p class="home-kicker">THE MANUAL</p>

## Go deeper.

<p class="home-section-intro">Architecture, configuration, operation, and extension points, kept in the manual rather than compressed into marketing copy.</p>

<div class="home-manual-grid" markdown="1">
<article class="home-manual-card" markdown="1">
<p class="home-card-index">LEARN</p>
<h3>Understand the loop</h3>

- [Architecture](architecture.md)
- [Authoring a loop](authoring.md)
- [CLI](cli.md)

</article>
<article class="home-manual-card" markdown="1">
<p class="home-card-index">CONFIGURE</p>
<h3>Shape the pipeline</h3>

- [pipeline.yaml reference](pipeline.md)
- [LLM providers](llm-providers.md)
- [Browser sandbox](browser-sandbox.md)

</article>
<article class="home-manual-card" markdown="1">
<p class="home-card-index">OPERATE</p>
<h3>Run it reliably</h3>

- [Setup and troubleshooting](setup.md)
- [Installing for agents](install-for-agents.md)
- [Known issues](known-issues.md)

</article>
<article class="home-manual-card" markdown="1">
<p class="home-card-index">EXTEND</p>
<h3>Build on the engine</h3>

- [Backend plugins](plugin-api.md)
- [Programmatic API](api.md)
- [Development environment](development.md)

</article>
</div>
</section>

<section class="home-section home-final" markdown="1">
<div markdown="1">
<p class="home-kicker">FREE AND OPEN SOURCE</p>

## Inspect the factory.

<p class="home-section-intro">Fabriek is Apache 2.0 licensed, runs locally, and can be extended through external plugins. Read the source or install the package.</p>
</div>
<div class="home-actions" markdown="1">

[GitHub](https://github.com/lukedawilson/fabriek){ .home-button .home-button-primary }
[PyPI](https://pypi.org/project/fabriek/){ .home-button }

</div>
</section>

</div>

<script src="javascripts/home.js" defer></script>
