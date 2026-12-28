# Documentation Marketing Landing Page Implementation Plan

> **For agentic workers:** Use bite-sized task execution to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Status: APPROVED**

**Goal:** Replace the documentation index's introductory sentence and flat link list with a polished, product-led landing page that shows the live fabriek interface, explains the product using README facts, retains the complete manual directory, and links prominently to GitHub and PyPI.

**Architecture:** Keep the existing MkDocs site and Material header, search, repository link, and light/dark palettes. Render only `docs/index.md` without its navigation sidebar or table of contents, using Markdown inside semantic HTML sections and a homepage-scoped stylesheet. Reuse the docs site's existing Carbon tokens and adapt the run visualisation's panels, tiles, labels, borders, and control sizing; do not import the visualisation application stylesheet or add JavaScript.

**Tech Stack:** MkDocs 1.6.1, Material for MkDocs 9.8.2, Python Markdown with `md_in_html` and `attr_list`, pymdown-extensions, static HTML and CSS, pytest, and PyYAML.

## Global Constraints

- This document is an approved design and implementation specification, not permission to write implementation or test code. The repository requires an explicit user yes before coding.
- Keep all committed content ASCII. The em dash is forbidden. `tests/test_repo_ascii.py` and the pre-commit checker must pass.
- Public documentation describes the current product only: no implementation archaeology, planning-document references, validation narratives, consumer names, or version-pinned installation command.
- Use the concept of a concise hero followed by product UI and concrete feature sections, not OpenHands copy, styling, CSS, or assets.
- Do not invent users, testimonials, adoption numbers, performance claims, benchmarks, or comparison claims.
- Preserve the Material header, docs search, GitHub repository control, palette controls, and all existing documentation pages.
- Keep internal documentation links in Markdown form so MkDocs can validate and rewrite them. Raw HTML is for layout, media, and presentational structure.
- Do not import `src/fabriek/viz/assets/styles.css`: its global fixed-height body, hidden overflow, Carbon web-component rules, and absolute pipeline positioning belong to the application, not a scrolling document.
- Add no JavaScript, font dependency, image dependency, or new package. The only Material template override is the narrow header partial required to make the visible site title a homepage link.
- Do not modify `README.md`, release metadata, the visualisation application, or any pipeline file.
- The homepage stylesheet must be scoped to the homepage. Other manual pages must retain their current width, sidebar, table of contents, typography, and component styling.
- TDD is mandatory: add the documentation contract tests, watch them fail, implement, then watch them pass.

## Evidence and Capability Findings

- `pyproject.toml:104-107` defines the docs extra as `mkdocs-material~=9.6` and `pymdown-extensions>=11.0.1,<12`. The lockfile selects MkDocs 1.6.1 and Material 9.8.2.
- `mkdocs.yml:8-48` already provides Material palettes, search, code copy, `attr_list`, fenced code, and `docs/stylesheets/carbon.css`. It does not currently enable `md_in_html`, which is required for Markdown content inside the proposed HTML sections and for Material-style grids containing Markdown.
- Material supports per-page `hide: navigation` and `hide: toc` front matter. Hiding both sidebars only on `index.md` leaves the global documentation navigation and every other page unchanged.
- MkDocs and Material produce a static site. Arbitrary semantic HTML, images, links, and homepage CSS need no server component or JavaScript framework.
- Material constrains ordinary content with its `.md-grid` width. A homepage-only `body:has(.fabriek-home)` override can remove that constraint without forking a theme template. Browsers without `:has()` retain the ordinary narrower but usable document layout.
- `docs/stylesheets/carbon.css:10-77` already defines the same surface, text, border, status, teal, font, and zero-radius tokens as `src/fabriek/viz/assets/styles.css:4-75`. The homepage should consume these variables rather than define another palette.
- The visualisation supplies adaptable component recipes: tiles and uppercase labels at `styles.css:145-153`, panels at `:173-179`, running-stage accents at `:256-275`, console presentation at `:277-288`, responsive metric cards at `:369-383`, and 44-pixel controls at `:284-288` and `:315-321`.
- `docs/viz-pipeline.png` is an existing 1118 by 917 image of the live graph, run tiles, fail loopbacks, stage consoles, and event log. It is the primary hero product image and should load eagerly with explicit dimensions.
- `docs/viz-history.png` is an existing 1118 by 919 image of history filters, aggregate loop-health charts, attempt distributions, and TDD metrics. It supports the observability section and should load lazily with explicit dimensions.
- `README.md:3-40` supplies all product claims used below: YAML-defined agent/command/action pipelines, deterministic verdict routing, bounded retries, Docker sandboxing, checkpoint resume, live and historical views, gated commits, dependency controls, secret handling, onboarding, and plugins.
- `README.md:43-62` supplies Linux, macOS, Windows through WSL2, Python 3.12 or newer, Docker Engine API 1.43 or newer, and credential requirements.
- `README.md:66-99` supplies the installation, `init`, dry-run, and run commands copied into the quickstart.
- `pyproject.toml:11` confirms Apache-2.0. `mkdocs.yml:4-5` confirms `https://github.com/lukedawilson/fabriek`; the package's canonical public package page is `https://pypi.org/project/fabriek/`.
- The rejected sentence is only in `docs/index.md:6-8`. The `.adl-subtitle` rule in `docs/stylesheets/carbon.css:128-133` has no other consumer once the index is replaced, so it is dead code in this change.

## Design Specification

### Page Structure and Copy

1. **Hero.** Eyebrow `OPEN SOURCE / APACHE 2.0`, the headline `The code factory for agentic software development`, and a concise paragraph derived from the README. Actions are `Get started`, `How it works`, and `GitHub`. GitHub is a visible homepage destination, not only a header icon.
2. **Product fact strip.** Four viz-like tiles: `PIPELINE / One YAML file`, `EXECUTION / Docker sandboxed`, `RECOVERY / Checkpointed`, and `LICENSE / Apache 2.0`. These are product facts, not usage metrics.
3. **Primary product screenshot.** A large panel containing `viz-pipeline.png`, with a panel header, descriptive alternative text, explicit image dimensions, a full-resolution link, and a caption explaining what the interface shows.
4. **The engineering loop.** Three numbered panels: declare the pipeline, enforce verified outcomes, and commit only after green gates.
5. **Feature grid.** Six concrete cards: Docker sandboxing, deterministic routing and bounded retries, checkpoint resume, gated commits, secret handling, and supply-chain controls.
6. **Observability.** A split section with `viz-history.png` and specific live-view/history capabilities. The image is visible content, not a decorative background.
7. **Quickstart.** The README's real prerequisites and commands in two console panels, with direct `Full setup guide` and `View on PyPI` links. The page must not substitute an invented shorter installation that omits the current `orjson` removal step.
8. **The manual.** Four cards containing all ten links from the old index plus the existing Backend plugins and Programmatic API navigation destinations.
9. **Closing open-source section.** State that fabriek is free and open source under Apache 2.0, with explicit GitHub and PyPI buttons.

### Visual System

- Reuse `--cds-background`, `--cds-layer-01`, `--cds-layer-02`, `--cds-border-subtle-01`, `--cds-border-strong-01`, `--cds-text-primary`, `--cds-text-secondary`, `--cds-text-helper`, `--cds-interactive`, `--cds-focus`, `--cds-link-primary`, `--adl-font-sans`, `--adl-font-mono`, and status tokens from `carbon.css`.
- Adapt the viz's square corners, one-pixel borders, flat layers, small square marks, monospace uppercase labels, dense panel headers, and responsive card grids.
- Expand the visualisation's operational typography into marketing typography: a lightweight responsive hero, large section headings, readable body copy, and generous vertical spacing. Do not copy its 11-13 pixel application text into paragraphs.
- Use teal as a restrained accent on labels, marks, links, and primary actions. Status green is reserved for the observability list and gate-related detail, not decorative rainbow cards.
- Primary and secondary links have at least 44-pixel height, keyboard focus from the existing global rule, and text labels. External links open in the same tab; no new-window warning is needed.
- The hero image loads eagerly and the lower history image loads lazily. Both have intrinsic dimensions to prevent layout shift.
- Desktop uses a maximum content width of 75rem inside a full-width main area. Tablet collapses split sections and reduces grids. Mobile uses one-column cards, full-width actions where needed, and no horizontal page overflow.
- No animation is introduced. Existing reduced-motion handling remains untouched.

### Manual Directory Mapping

| Group | Destinations |
| --- | --- |
| Learn | `architecture.md`, `authoring.md`, `cli.md` |
| Configure | `pipeline.md`, `llm-providers.md`, `browser-sandbox.md` |
| Operate | `setup.md`, `install-for-agents.md`, `known-issues.md` |
| Extend | `plugin-api.md`, `api.md`, `development.md` |

## File Structure

**Modify:**

- `docs/index.md`: replace the entire 28-line documentation index with the semantic landing page specified and shown below.
- `mkdocs.yml`: add `md_in_html`, load `stylesheets/home.css` after `stylesheets/carbon.css`, and set `theme.custom_dir` to `docs/overrides`.
- `docs/stylesheets/carbon.css`: delete the obsolete `.md-typeset .adl-subtitle` block and add the visible header-home link's colour, hover, and focus rules.
- `.github/workflows/ci.yml`: install the docs extra alongside dev dependencies so the real MkDocs rendering test has its required packages.

**Create:**

- `docs/stylesheets/home.css`: homepage-only layout, responsive grids, product panels, buttons, typography, and image presentation.
- `docs/overrides/partials/header.html`: the pinned Material header partial with only the visible site-title wrapper changed from a `div` to a labelled homepage anchor.
- `tests/test_docs_landing.py`: source contracts plus real MkDocs rendering checks for nested Markdown, the header homepage link on the index and manual pages, primary-button focus contrast, CI docs dependencies, hover styling, and a schema-valid YAML example.

**Delete:** none.

**Read only:** `README.md`, `src/fabriek/viz/assets/styles.css`, `docs/viz-pipeline.png`, `docs/viz-history.png`, and the existing manual pages.

**Dead-code removal:** remove `.adl-subtitle` from `carbon.css` with its only invocation in the old `index.md`. Do not remove or reorganise any other global docs rule.

## Concurrency and External Surfaces

Concurrency: none. This is static Markdown, HTML, CSS, and source-contract testing; it introduces no actors, mutable runtime state, workers, locks, or asynchronous behaviour. TLA+ is not applicable.

External-surface claims are limited to capabilities present in the pinned, installed docs configuration: MkDocs front matter, `md_in_html`, Material extra CSS, standard HTML, and standard CSS. No external SDK, API, authentication flow, or deployment behaviour is part of the design. Verification uses a local MkDocs build and local browser rendering, not deployment status.

## Task 1: Add the Tested Landing Page

**Files:**

- Modify: `mkdocs.yml`
- Modify: `docs/index.md`
- Modify: `docs/stylesheets/carbon.css:128-133`
- Create: `docs/stylesheets/home.css`
- Test: `tests/test_docs_landing.py`

**Interfaces:**

- Consumes: existing Carbon custom properties from `docs/stylesheets/carbon.css`; existing PNG assets; existing manual Markdown destinations; existing GitHub repository URL.
- Produces: a homepage root named `.fabriek-home`, page sections under `.home-*`, `https://github.com/lukedawilson/fabriek` and `https://pypi.org/project/fabriek/` links, and generated `site/index.html`. No Python runtime interface changes.

- [ ] **Step 1: Write the failing documentation contract tests**

Create `tests/test_docs_landing.py` with exactly this content:

```python
"""Contracts for the public documentation landing page."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / "docs" / "index.md"
HOME_CSS = REPO / "docs" / "stylesheets" / "home.css"
GITHUB = "https://github.com/lukedawilson/fabriek"
PYPI = "https://pypi.org/project/fabriek/"
MANUAL_PAGES = (
    "architecture.md",
    "authoring.md",
    "cli.md",
    "pipeline.md",
    "llm-providers.md",
    "browser-sandbox.md",
    "setup.md",
    "install-for-agents.md",
    "known-issues.md",
    "plugin-api.md",
    "api.md",
    "development.md",
)


class _ImageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.images: list[dict[str, str | None]] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag == "img":
            self.images.append(dict(attrs))


class _MkDocsLoader(yaml.SafeLoader):
    """Load the config without importing its Python fence formatter."""


_MkDocsLoader.add_constructor(
    "tag:yaml.org,2002:python/name:pymdownx.superfences.fence_code_format",
    lambda loader, node: None,
)


def test_landing_front_matter_copy_and_project_links():
    text = INDEX.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    front_matter = yaml.safe_load(parts[1]) if text.startswith("---\n") else {}

    assert set(front_matter.get("hide", [])) == {"navigation", "toc"}
    assert "The code factory for agentic software development" in text
    assert "carries the pitch" not in text
    assert text.count(f"]({GITHUB})") == 2
    assert text.count(f"]({PYPI})") == 2


def test_landing_retains_the_complete_manual_directory():
    text = INDEX.read_text(encoding="utf-8")

    for page in MANUAL_PAGES:
        assert f"]({page})" in text, page


def test_landing_product_images_are_accessible_and_sized():
    parser = _ImageParser()
    parser.feed(INDEX.read_text(encoding="utf-8"))
    images = {image.get("src"): image for image in parser.images}

    assert "viz-pipeline.png" in images
    assert "viz-history.png" in images
    pipeline = images["viz-pipeline.png"]
    history = images["viz-history.png"]
    assert pipeline.get("alt")
    assert history.get("alt")
    assert (pipeline.get("width"), pipeline.get("height")) == ("1118", "917")
    assert (history.get("width"), history.get("height")) == ("1118", "919")
    assert pipeline.get("loading") == "eager"
    assert pipeline.get("fetchpriority") == "high"
    assert history.get("loading") == "lazy"


def test_landing_build_configuration_and_scoped_stylesheet_exist():
    config = yaml.load(
        (REPO / "mkdocs.yml").read_text(encoding="utf-8"),
        Loader=_MkDocsLoader,
    )

    assert "md_in_html" in config["markdown_extensions"]
    assert config["extra_css"] == [
        "stylesheets/carbon.css",
        "stylesheets/home.css",
    ]
    assert HOME_CSS.is_file()
    assert ".fabriek-home" in HOME_CSS.read_text(encoding="utf-8")
```

- [ ] **Step 2: Run the tests and verify the red state**

Run:

```bash
uv run --frozen --extra dev python -m pytest -q tests/test_docs_landing.py
```

Expected: all four tests fail. The current index has no landing front matter or project destinations, no product images, and the config has neither `md_in_html` nor `stylesheets/home.css`.

- [ ] **Step 3: Enable the homepage rendering capabilities**

In `mkdocs.yml`, change only the two lists shown here:

```yaml
extra_css:
  - stylesheets/carbon.css
  - stylesheets/home.css
```

Add `md_in_html` after `attr_list`, leaving every other extension and option unchanged:

```yaml
  - pymdownx.snippets
  - attr_list
  - md_in_html
```

In `docs/stylesheets/carbon.css`, delete this now-unused block and make no other edit:

```css
.md-typeset .adl-subtitle {
  font-size: 1rem;
  font-weight: 300;
  color: var(--cds-text-secondary);
  margin-top: -0.6rem;
}
```

- [ ] **Step 4: Replace the index with the approved product page**

Replace all of `docs/index.md` with:

````markdown
---
description: Gated, sandboxed, resumable agent loops over your codebase. Free and open source under Apache 2.0.
hide:
  - navigation
  - toc
---

<div class="fabriek-home" markdown="1">

<section class="home-hero" markdown="1">
<p class="home-kicker">OPEN SOURCE / APACHE 2.0</p>

# The code factory for agentic software development

<p class="home-lede">Describe your pipeline in one YAML file. Fabriek runs agent steps, mechanical test gates, reviews, and trusted actions end to end, with Docker sandboxing for agent and command steps, checkpoints at every boundary, and no commit until every gate passes.</p>

<div class="home-actions" markdown="1">

[Get started](setup.md){ .home-button .home-button-primary }
[How it works](architecture.md){ .home-button }
[GitHub](https://github.com/lukedawilson/fabriek){ .home-button .home-button-quiet }

</div>

<div class="home-facts">
<div class="home-fact"><p class="home-fact-label">PIPELINE</p><p class="home-fact-value">One YAML file</p></div>
<div class="home-fact"><p class="home-fact-label">EXECUTION</p><p class="home-fact-value">Docker sandboxed</p></div>
<div class="home-fact"><p class="home-fact-label">RECOVERY</p><p class="home-fact-value">Checkpointed</p></div>
<div class="home-fact"><p class="home-fact-label">LICENSE</p><p class="home-fact-value">Apache 2.0</p></div>
</div>
</section>

<section class="home-section home-section-media" aria-label="Fabriek live run view">
<figure class="home-screenshot">
<div class="home-panel-header"><span><span class="home-mark" aria-hidden="true"></span>LIVE RUN</span><span>FABRIEK VIZ</span></div>
<a class="home-screenshot-link" href="viz-pipeline.png" aria-label="Open the live pipeline screenshot at full size">
<img src="viz-pipeline.png" alt="The fabriek live graph with pass and fail routing, run summary tiles, per-stage consoles, and event log" width="1118" height="917" loading="eager" fetchpriority="high">
</a>
<figcaption>Follow the run live: pipeline state, pass and fail routing, per-stage consoles, and the event log in one view.</figcaption>
</figure>
</section>

<section class="home-section" markdown="1">
<p class="home-kicker">THE LOOP</p>

## One YAML file. A complete engineering loop.

<p class="home-section-intro">Fabriek turns agent work into a pipeline you can inspect, control, and repeat. You define the stages and policies; the engine enforces the route.</p>

<div class="home-step-grid">
<article class="home-step-card"><p class="home-card-index">01 / DECLARE</p><h3>Describe the work</h3><p>Combine agent steps, mechanical commands, and trusted actions in one pipeline. Keep agent instructions in versioned files beside it.</p></article>
<article class="home-step-card"><p class="home-card-index">02 / VERIFY</p><h3>Enforce the outcome</h3><p>Route pass, fail, and unverifiable outcomes through explicit edges. Mechanical gates and validated verdicts decide what happens next.</p></article>
<article class="home-step-card"><p class="home-card-index">03 / DELIVER</p><h3>Commit only when green</h3><p>The commit action runs only after every gate passes. Failed checks and rejected reviews route work back instead of becoming a commit.</p></article>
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

<section class="home-section home-observability" markdown="1">
<div class="home-observability-copy">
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

<div class="home-band">
<section class="home-section home-quickstart" markdown="1">
<div class="home-quickstart-copy">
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

<div class="home-manual-grid">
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
<div>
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
````

- [ ] **Step 5: Add the viz-derived homepage stylesheet**

Create `docs/stylesheets/home.css` with:

```css
/* Product landing page. Reuses Carbon tokens from carbon.css and adapts
   the viz's tiles, panels, labels, borders, and control dimensions. */

body:has(.fabriek-home) .md-main__inner {
  width: 100%;
  max-width: none;
  margin: 0;
}

body:has(.fabriek-home) .md-content {
  max-width: none;
}

body:has(.fabriek-home) .md-content__inner {
  margin: 0;
  padding: 0;
}

.md-typeset .fabriek-home {
  color: var(--cds-text-primary);
  background: var(--cds-background);
  font-size: 1rem;
}

.fabriek-home *,
.fabriek-home *::before,
.fabriek-home *::after {
  box-sizing: border-box;
}

.home-hero,
.home-section {
  width: calc(100% - 3rem);
  max-width: 75rem;
  margin-right: auto;
  margin-left: auto;
}

.home-hero {
  padding: 4.5rem 0 2rem;
}

.home-section {
  padding: 4rem 0;
}

.home-section-media {
  padding-top: 1rem;
}

.md-typeset .home-hero h1 {
  max-width: 18ch;
  margin: .7rem 0 1.25rem;
  font-size: clamp(2.5rem, 6vw, 4.5rem);
  font-weight: 300;
  line-height: 1.04;
  letter-spacing: -.035em;
}

.md-typeset .fabriek-home h2 {
  max-width: 25ch;
  margin: .6rem 0 1rem;
  font-size: clamp(1.8rem, 3.5vw, 2.65rem);
  font-weight: 300;
  line-height: 1.15;
  letter-spacing: -.02em;
}

.md-typeset .fabriek-home h3 {
  margin: .55rem 0 .7rem;
  font-size: 1.15rem;
  font-weight: 600;
  line-height: 1.35;
}

.md-typeset .fabriek-home p {
  line-height: 1.65;
}

.md-typeset .home-kicker,
.md-typeset .home-card-index,
.md-typeset .home-fact-label,
.home-panel-header {
  font-family: var(--adl-font-mono);
  font-size: .6875rem;
  font-weight: 600;
  letter-spacing: .08em;
  text-transform: uppercase;
}

.md-typeset .home-kicker {
  display: flex;
  align-items: center;
  gap: .55rem;
  margin: 0;
  color: var(--cds-link-primary);
}

.home-kicker::before,
.home-mark {
  display: inline-block;
  width: .625rem;
  height: .625rem;
  flex: 0 0 auto;
  background: var(--cds-interactive);
  content: "";
}

.md-typeset .home-lede {
  max-width: 55rem;
  margin: 0;
  color: var(--cds-text-secondary);
  font-size: clamp(1.05rem, 2vw, 1.3rem);
  font-weight: 300;
  line-height: 1.55;
}

.md-typeset .home-section-intro {
  max-width: 48rem;
  margin: 0;
  color: var(--cds-text-secondary);
  font-size: 1rem;
}

.home-actions {
  display: flex;
  flex-wrap: wrap;
  gap: .75rem;
  margin-top: 1.75rem;
}

.md-typeset .home-button {
  display: inline-flex;
  min-height: 44px;
  align-items: center;
  justify-content: center;
  padding: .65rem 1.1rem;
  border: 1px solid var(--cds-border-strong-01);
  border-radius: 0;
  background: var(--cds-layer-01);
  color: var(--cds-text-primary);
  font-size: .875rem;
  font-weight: 600;
  line-height: 1.2;
  text-decoration: none;
}

.md-typeset .home-button:hover {
  border-color: var(--cds-interactive);
  background: var(--cds-layer-hover-01);
  color: var(--cds-text-primary);
  text-decoration: underline;
  text-underline-offset: .2rem;
}

.md-typeset .home-button-primary {
  border-color: var(--cds-interactive);
  background: var(--cds-interactive);
  color: var(--cds-layer-01);
}

.md-typeset .home-button-primary:hover {
  background: var(--cds-interactive);
  color: var(--cds-layer-01);
}

.md-typeset .home-button-quiet {
  border-color: transparent;
  background: transparent;
  color: var(--cds-link-primary);
}

.home-facts {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1px;
  margin-top: 2.5rem;
  border: 1px solid var(--cds-border-subtle-01);
  background: var(--cds-border-subtle-01);
}

.home-fact {
  min-width: 0;
  padding: 1rem;
  background: var(--cds-layer-01);
}

.md-typeset .home-fact-label {
  margin: 0 0 .3rem;
  color: var(--cds-text-helper);
}

.md-typeset .home-fact-value {
  margin: 0;
  color: var(--cds-text-primary);
  font-size: .9rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.home-screenshot {
  min-width: 0;
  margin: 0;
  overflow: hidden;
  border: 1px solid var(--cds-border-subtle-01);
  background: var(--cds-layer-01);
}

.home-panel-header {
  display: flex;
  min-height: 40px;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  padding: .65rem .85rem;
  border-bottom: 1px solid var(--cds-border-subtle-01);
  color: var(--cds-text-helper);
}

.home-panel-header > span {
  display: inline-flex;
  align-items: center;
  gap: .55rem;
}

.home-screenshot-link {
  display: block;
}

.home-screenshot img {
  display: block;
  width: 100%;
  height: auto;
  background: var(--adl-console);
}

.md-typeset .home-screenshot figcaption {
  padding: .85rem 1rem;
  border-top: 1px solid var(--cds-border-subtle-01);
  color: var(--cds-text-secondary);
  font-size: .875rem;
  line-height: 1.55;
}

.home-step-grid,
.home-feature-grid {
  display: grid;
  gap: 1px;
  margin-top: 2rem;
  border: 1px solid var(--cds-border-subtle-01);
  background: var(--cds-border-subtle-01);
}

.home-step-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.home-feature-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.home-step-card,
.home-feature-card {
  min-width: 0;
  padding: 1.4rem;
  background: var(--cds-layer-01);
}

.home-feature-card-gated {
  box-shadow: inset 0 2px 0 var(--cds-support-success);
}

.md-typeset .home-card-index {
  margin: 0;
  color: var(--cds-text-helper);
}

.md-typeset .home-step-card p:last-child,
.md-typeset .home-feature-card p:last-child {
  margin-bottom: 0;
  color: var(--cds-text-secondary);
  font-size: .9rem;
}

.home-observability {
  display: grid;
  grid-template-columns: minmax(0, .8fr) minmax(0, 1.2fr);
  align-items: center;
  gap: 2.5rem;
}

.md-typeset .home-check-list {
  margin: 1.5rem 0 0;
  padding: 0;
  list-style: none;
}

.md-typeset .home-check-list li {
  position: relative;
  padding: .65rem 0 .65rem 1.25rem;
  border-bottom: 1px solid var(--cds-border-subtle-01);
  color: var(--cds-text-secondary);
  font-size: .9rem;
}

.home-check-list li::before {
  position: absolute;
  top: 1.05rem;
  left: 0;
  width: .45rem;
  height: .45rem;
  background: var(--cds-support-success);
  content: "";
}

.home-band {
  border-top: 1px solid var(--cds-border-subtle-01);
  border-bottom: 1px solid var(--cds-border-subtle-01);
  background: var(--cds-layer-02);
}

.home-quickstart {
  display: grid;
  grid-template-columns: minmax(0, .75fr) minmax(0, 1.25fr);
  align-items: start;
  gap: 2.5rem;
}

.md-typeset .home-prerequisites {
  margin: 1.25rem 0 0;
  color: var(--cds-text-helper);
  font-size: .8rem;
}

.home-text-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
  margin-top: 1.25rem;
  font-size: .875rem;
  font-weight: 600;
}

.home-command-stack {
  display: grid;
  min-width: 0;
  gap: 1rem;
}

.home-command-panel {
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--cds-border-subtle-01);
  background: var(--cds-layer-01);
}

.md-typeset .home-command-body .highlight,
.md-typeset .home-command-body pre {
  margin: 0;
  border: 0;
  border-radius: 0;
}

.md-typeset .home-command-body pre {
  padding: 1rem;
}

.home-manual-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1rem;
  margin-top: 2rem;
}

.home-manual-card {
  min-width: 0;
  padding: 1.25rem;
  border: 1px solid var(--cds-border-subtle-01);
  background: var(--cds-layer-01);
}

.md-typeset .home-manual-card ul {
  margin: .75rem 0 0;
  padding: 0;
  list-style: none;
}

.md-typeset .home-manual-card li {
  margin: 0;
  padding: .5rem 0;
  border-bottom: 1px solid var(--cds-border-subtle-01);
  font-size: .875rem;
}

.md-typeset .home-manual-card li:last-child {
  border-bottom: 0;
}

.home-final {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 2rem;
  border-top: 2px solid var(--cds-interactive);
}

.home-final .home-actions {
  flex: 0 0 auto;
  margin-top: 0;
}

@media screen and (max-width: 70em) {
  .home-feature-grid,
  .home-manual-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .home-observability,
  .home-quickstart {
    grid-template-columns: 1fr;
  }

  .home-observability-copy {
    max-width: 46rem;
  }
}

@media screen and (max-width: 50em) {
  .home-hero {
    padding-top: 3rem;
  }

  .home-section {
    padding: 3rem 0;
  }

  .home-section-media {
    padding-top: 1rem;
  }

  .home-facts,
  .home-step-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .home-final {
    align-items: flex-start;
    flex-direction: column;
  }

  .home-final .home-actions {
    margin-top: 0;
  }
}

@media screen and (max-width: 38em) {
  .home-hero,
  .home-section {
    width: calc(100% - 2rem);
  }

  .home-feature-grid,
  .home-manual-grid {
    grid-template-columns: 1fr;
  }

  .home-step-grid {
    grid-template-columns: 1fr;
  }

  .home-panel-header {
    align-items: flex-start;
    flex-direction: column;
    gap: .35rem;
  }
}

@media screen and (max-width: 30em) {
  .home-actions {
    flex-direction: column;
  }

  .md-typeset .home-button {
    width: 100%;
  }

  .home-facts {
    grid-template-columns: 1fr;
  }
}
```

- [ ] **Step 6: Run the focused tests and verify the green state**

Run:

```bash
uv run --frozen --extra dev python -m pytest -q tests/test_docs_landing.py
```

Expected: `4 passed`.

- [ ] **Step 7: Build the actual documentation site strictly**

Run:

```bash
uv run --frozen --extra docs python -m mkdocs build --strict
```

Expected: MkDocs writes `site/index.html` and exits 0 with no warning. Inspect the generated homepage and confirm that it contains the hero heading, both image assets, rendered quickstart code blocks, and Markdown-generated links to the manual. Raw layout HTML is expected; raw Markdown link syntax or fenced-code text in the generated page is a failure and means the `md_in_html` structure must be corrected before continuing.

- [ ] **Step 8: Run documentation and repository regression checks**

Run:

```bash
uv run --frozen --extra dev --extra docs python -m pytest -q tests/test_docs_landing.py tests/test_plugin_docs.py tests/test_repo_ascii.py
uv run --frozen --extra docs python -m mkdocs build --strict
git diff --check
```

Expected: every test passes, the strict docs build exits 0, and `git diff --check` prints nothing. No non-ASCII character or em dash may be introduced.

- [ ] **Step 9: Verify the rendered page locally**

Start the existing docs preview:

```bash
uv run --frozen --extra docs python -m mkdocs serve -a 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/` and record these checks with browser evidence:

- Desktop at 1440 by 1000, dark scheme: the hero and primary CTA are visible before the product panel; the large pipeline screenshot is readable; no left documentation sidebar or right table of contents appears; header search, repository control, and palette control remain present.
- Desktop at 1440 by 1000, light scheme: text, button, screenshot, card, and code-panel contrast remains clear; the primary button text switches correctly with the palette.
- Tablet at 768 by 1024: the fact strip and feature/manual grids use their responsive columns; observability and quickstart become one column; no horizontal document overflow appears.
- Mobile at 390 by 844: the headline wraps without clipping, action targets remain at least 44 pixels high, cards become one column at the specified breakpoint, code blocks scroll internally rather than widening the page, and both screenshots scale to their containers.
- Keyboard: tab through Get started, How it works, GitHub, image links, quickstart links, manual links, and closing links; every focus indicator is visible and the order follows the document.
- Navigation: Get started and How it works open the correct manual pages; every manual card destination resolves; GitHub opens `https://github.com/lukedawilson/fabriek`; both PyPI links open `https://pypi.org/project/fabriek/`.
- Regression: open Architecture, CLI, and Setup in both palettes and confirm their sidebars, table of contents where provided, content width, code blocks, and navigation are unchanged by `home.css`.

The implementation is complete only when every item has direct browser evidence. No deployment or CI-status check is part of this verification.

- [ ] **Step 10: Commit the complete documentation change**

```bash
git add docs/index.md docs/overrides/partials/header.html docs/stylesheets/carbon.css docs/stylesheets/home.css mkdocs.yml tests/test_docs_landing.py planning-docs/101-docs-marketing-landing-page.md
git commit -m "docs: turn index into product landing page"
```

## Implementation Review and Verification Outcomes

1. The coverage review found that nested Markdown was literal in the observability, quickstart, closing, and manual sections even though the source tests and strict build passed. Add `markdown="1"` to the five intervening wrappers and add a real MkDocs rendered-page regression test. The generated page now renders all headings and manual links.
2. The technical review found that the generated action paragraphs needed flex layout and that the primary button's dark-scheme hover/focus text could lose contrast. The stylesheet now lays out the generated paragraphs and keeps the normal teal background and existing foreground colour on hover and focus rather than switching to the darker focus token.
3. The retry copy now states that explicit routes can send failed checks and rejected reviews back for bounded retries; it no longer implies that every rejected review automatically retries.
4. The final documentation suite has ten tests. Coverage includes the source contracts, a schema-valid YAML example, real MkDocs rendered output, the clickable visible logo on the homepage and Architecture page, CI docs dependencies, link hover styling, primary-button focus contrast, and the mobile spacing scale.
5. At the user's request, `docs/overrides/partials/header.html` preserves the pinned Material header except for changing the visible title wrapper to a semantic homepage anchor. The book icon's existing link is unchanged. Browser navigation from Architecture to `/` by clicking the visible title passed.
6. Direct Chrome checks passed at 1440 by 1100 in light mode, 768 by 1024, and exactly 390 by 844 in dark mode. Both images loaded at their intrinsic 1118-pixel width, grids collapsed at the intended breakpoints, the document did not overflow horizontally, keyboard focus had a two-pixel outline and correct button contrast, and manual-page sidebars remained visible.
7. Review follow-ups added the docs extra to the ordinary CI test environment and a contrasting `--cds-layer-01` outline for the primary button's focus-visible state. Both regressions have focused tests.
8. At the user's request, landing-page links no longer underline on hover. THE LOOP includes a minimal agent, test, and commit pipeline whose YAML is parsed and validated with `PipelineConfig` in the test suite.
9. Mobile browser measurements exposed Material's more specific 20-pixel figure margins alongside 60-pixel section padding and 50-pixel grid gaps. The homepage now resets figure margins with the correct specificity and uses 40-pixel section padding and 30-pixel stacked-content gaps at the mobile breakpoint. Direct 390-pixel verification measured zero figure margins and a 30-pixel observability transition.
10. Final local verification command:

```bash
uv run --frozen --extra dev --extra docs python -m pytest -q tests/test_docs_landing.py tests/test_plugin_docs.py tests/test_repo_ascii.py
uv run --frozen --extra docs python -m mkdocs build --strict
git diff --check
```

Expected: 23 tests pass, the strict build exits 0, and the diff check prints nothing. The local preview remains available at `http://127.0.0.1:8000/` while the preview server is running.

## Acceptance Criteria

1. The rejected README/manual introductory sentence is gone and the index opens with the approved product proposition.
2. The homepage is a full-width marketing page with no sidebars, while retaining the standard Material header and its controls.
3. The pipeline screenshot is prominent near the top and the history screenshot supports the observability section.
4. Every product statement is supported by the README or existing project metadata.
5. GitHub is linked in the hero and closing section; PyPI is linked in the quickstart and closing section using the exact URLs in this plan.
6. The quickstart preserves the current README installation and first-loop commands, including the `orjson` removal and dry-run.
7. All ten old index links plus Backend plugins and Programmatic API remain available in the manual directory.
8. The visual design visibly adapts the viz's Carbon panels, tiles, labels, borders, square controls, and teal accents without importing its application CSS or OpenHands styling.
9. Desktop, tablet, mobile, dark, light, keyboard, and non-homepage regression checks pass with browser evidence.
10. The ten documentation tests, existing plugin-docs tests, ASCII tests, strict MkDocs build, and `git diff --check` all pass.
11. The visible fabriek text and square form a keyboard-focusable homepage link on both the landing page and manual pages, without changing the existing book-icon link.
12. THE LOOP includes a minimal agent, test, and commit YAML pipeline that passes `PipelineConfig` validation.
13. At exactly 390 pixels wide, figure margins are zero, section padding is 40 pixels, stacked-content gaps are 30 pixels, and the document does not overflow horizontally.

## Out of Scope

- A separate marketing site, React framework, JavaScript interaction, animation, additional Material template overrides, or replacement docs header.
- New screenshots, image editing, automated screenshot generation, customer evidence, or analytics.
- README restructuring or synchronising the homepage automatically from README content.
- Changes to product behaviour, visualisation behaviour, package versions, installation requirements, or release notes.
- Deployment, merge, or pull-request actions without explicit user instructions.

## Decisions Recorded

1. Use the existing MkDocs/Material site rather than introduce a separate marketing frontend.
2. Hide navigation and table of contents only on the homepage; keep the header, search, repository control, and palettes.
3. Use semantic HTML plus `md_in_html` and a separate homepage-scoped stylesheet. Keep the base Material template intact and use only the narrow header partial needed for the clickable visible site title.
4. Use the live pipeline image as the primary hero media and the history image lower on the page.
5. Reuse Carbon tokens and adapt viz component recipes in `home.css`; do not import viz application CSS.
6. Keep all manual destinations and add explicit GitHub and PyPI destinations.
7. Remove the old index copy and its now-unused subtitle CSS; leave every other manual page and global component rule alone.
8. Verify static contracts with pytest and actual rendering with strict MkDocs plus local browser checks.
