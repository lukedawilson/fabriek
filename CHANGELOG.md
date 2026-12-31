# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.2.0] - 2026-12-31

### Changed

- The default `max_attempts` for pipelines that omit it is now 20, up from 3.

## [2.1.3] - 2026-12-30

### Added
- Generated dev and review agent prompts now include manual domain-contract checks for units that carry `aidlc-docs/construction/<unit>/functional-design/domain-contract.json`.

### Fixed
- Agent prompts that grant the host-side `file_editor` tool are now rejected during run loading and dry-run validation; agents edit files through `terminal`.
- `fabriek fanout --dry-run` now validates referenced agent prompt files and fails when one is missing, matching single-pipeline dry-run validation.
- Stage consoles in the live view now start tailing immediately after they are opened, pause when you scroll up, and resume when you scroll back to the bottom.
- `fabriek init` now generates agent prompts tailored to the target repository and pipeline-declared command gates instead of the Fabriek library, CLI, and test fixtures.

### Consumer adoption
- Remove `file_editor` from every agent prompt `tools:` list; prompts that grant it now fail validation because the tool edits files on the host outside the sandbox. Use `terminal` for file edits.

## [2.1.2] - 2026-12-28

### Changed

- The live, fan-out, and analytics viz pages now show the fabriek logo and a favicon.

## [2.1.1] - 2026-12-28

### Fixed
- Unclassified provider API errors (for example HTTP 499 or 502 responses) are now retried within the existing retry budget instead of failing the step immediately; deterministic client errors (400, 401, 403, 404, 405, 413, 415, 422) are still not retried.

### Changed
- `fabriek init` now generates pipelines with `max_attempts: 20` instead of `10`.

## [2.1.0] - 2026-12-24

### Added
- Agent steps with a verdict channel now retry verdict-channel failures. Each step retries twice by default and sends the previous response and the step's verdict keywords back to the agent; set a step's `verdict_retries` field to change the limit, or `0` to disable retries.

### Changed
- Python onboarding recipes now record a baseline of existing pip-audit findings during dev setup and report only newly introduced findings as required audit fixes.

### Consumer adoption
- Python repositories onboarded before this release must update their pipeline's dev setup command to capture the pip-audit baseline, update the restore command to compare current findings against that baseline using `fabriek/pip_audit_diff.py`, copy that script into `fabriek/`, and update the `AUDIT GATE` section of their dev agent prompt so baseline advisories are reported but only findings absent from the baseline are required fixes. Alternatively, move the existing `fabriek/` directory aside, run `fabriek init` to regenerate the files, and reconcile any local customizations.

## [2.0.1] - 2026-12-23

### Breaking

- Run state moves to `loop-checkpoints-v2.sqlite` under `state_dir`. V2 never opens the legacy `loop-checkpoints.sqlite`; v1 run history and checkpoints are ignored, not migrated, rewritten, or deleted. A single warning at run start names the legacy path, and history reads only v2-created runs. (2.0.0a1)
- The shared run, step, fanout, and view models move behind `fabriek.core` contracts. The backend boundary is an async contract with a run-scoped session. The container backend remains the built-in production default. (2.0.0a1)

### Added

- A public backend plugin API under `fabriek.plugin`: provider and session protocols, public request/result/capability/log/config value types, explicit `extensions:` registration with a static import audit, an error taxonomy, and an in-repo `run_conformance` seam. (2.0.0rc1)
- Backend selection from the CLI: `--backend NAME` for runs and fanout, plus `fabriek backend list` and `fabriek backend inspect NAME`. Docker remains the default. (2.0.0rc1)
- A bundled local host-process backend plugin for trusted local execution, selected by name. It is not a production default. (2.0.0rc1)
- A public document loader contract under `fabriek.plugin.loaders`: `DocumentLoader`, `FanoutCapableLoader`, `DocumentLoaderRegistry`, `FanoutEntry`, `default_slug`, and `PluginUsageError`. Plugin-supplied fanout entries are validated before any worktree is created. (2.0.0rc3)
- Backend open requests now carry a `workspace_policy` JSON string in `metadata`, resolved from the pipeline caches, sync excludes, declared read-write mounts, and the workspace gitignore rules. It is an additive metadata field; no public plugin class or capability changes. (2.0.0rc3)
- A public programmatic API under `fabriek.api` for one cross-repo fanout phase and one progress board: `ManifestFanoutRun`, `ManifestFanoutOptions`, `FanoutResult`, `FanoutRow`, and `ProgressBoard`. Consumer code can start a phase, reuse the live phase page and child run graphs, read rows and per-repo outcomes, and close the page without shelling out to the CLI. (2.0.0rc4)
- `fabriek run-status --json` prints run status as one JSON object on stdout; a missing run prints `{"status": "NO_RUN"}` and an error prints `{"status": "ERROR", "error": "<message>"}` with exit 1. (2.0.0rc4)
- `ManifestFanoutOptions` and `ManifestFanoutRun` accept an immutable per-run `env` mapping. Values are passed to fanout child processes without changing the fabriek process environment; reserved fanout protocol variables are rejected. Concurrent phases can use different document roots. (2.0.0rc5)
- `fabriek.api` shows planned fanout rows before they start: `FanoutEntryState.PENDING`, a `label` field on fanout snapshot rows, `ProgressBoard.add_repo` and `show_placeholders`, and a `home_url` option on `ManifestFanoutOptions` and `ProgressBoard` so nested pages link back to an outer board. (2.0.0rc6)

### Changed

- Every sandbox stage kind (command, sandbox action, and the agent terminal path) executes through the shared `StepExecutor`, and the checkpoint write/read path uses the shared run aggregate and projection mappers. (2.0.0a1)
- Production stage execution records a live step attempt on the run aggregate at the same boundary as backend execution: command, sandbox-action, agent, brief, and host-side commit paths record start and completion, every failure path records `FAILED`/`CANCELLED`/`UNVERIFIABLE`, and the terminal run hydrates from the final state. The v2 checkpoint stores `step_attempts`, preserving invocation numbers, replay identity, execution facts, and explicitly written incomplete attempts. (2.0.0a1)
- `Docker` is packaged as a peer backend package. Its session validates the materialised export in `prepare`, reports `exported=True` only when an execution wrote a declared-rw path, and delegates `cancel` to the peer backend; close remains the resource-reaping guarantee. Ctrl+C and the fanout SIGTERM path cancel the live run and session and still export and close. Shared execution values and helpers live in `fabriek.core.execution`; the `engine/isolation.py` compatibility facade is removed. Only the composition modules `engine/compose.py` and `engine/cli.py` import the backend package. (2.0.0a1)
- Fanout progress rows are stored in the shared fanout aggregate behind the existing landing-page payload, and the viz routes read history, stats, detail, and fanout data through the shared read model. (2.0.0a1)
- Backend plugins are configured through a top-level `backend_config` mapping in `pipeline.yaml`; the plugin owns validation and authentication, and no environment or Fabriek control-plane credentials are inherited. (2.0.0rc1)
- `fabriek upgrade [VERSION]` installs the latest release, or exactly the version you name, and fails when the installed version does not match the requested one. (2.0.0rc2)
- The `fabriek/.engine-version` pin is retired: `init` no longer writes it, `upgrade` no longer updates it, and `doctor` no longer checks it. Delete any existing `fabriek/.engine-version` when you upgrade. (2.0.0rc2)
- `fabriek doctor` prints one informational line when a newer release is available; it never affects the exit code. (2.0.0rc2)
- The fanout landing page shows the running step in a `Step` column while an entry runs; every other state still shows the state. (2.0.0rc3)
- A backend export now runs before host-side built-in actions that read the workspace, such as `commit`, so a remote backend's changes are visible to the action. Export may be called more than once per run and must be idempotent. (2.0.0rc3)
- The fanout page accepts optional title, metric labels, analytics visibility, hint, and live-link label metadata. Defaults preserve the existing page. (2.0.0rc4)
- Backend providers receive the checkpoint thread ID as the stable `BackendOpenRequest.run_id` for the life of a run, including `--resume`. The engine may open multiple sessions for the same run ID, so provider lifecycle resource names must include a per-open component and must not use `run_id` alone. (2.0.0rc4)
- A planned fanout row reports `pending` until `entry_started` marks it `running`; `entry_planned` on an existing row resets it to `pending` instead of `starting`. (2.0.0rc6)
- Relicensed from AGPL-3.0 to Apache-2.0, with a Contributor License Agreement for contributions and a trademark policy. Releases 1.0.0a3 through 2.0.0rc6 remain AGPL-3.0 for their recipients; the change is prospective. (post-2.0.0rc6)

## [2.0.0rc6] - 2026-12-12

### Added

- `fabriek.api` shows planned fanout rows before they start: `FanoutEntryState.PENDING`, a `label` field on fanout snapshot rows, `ProgressBoard.add_repo` and `show_placeholders`, and a `home_url` option on `ManifestFanoutOptions` and `ProgressBoard` so nested pages link back to an outer board.

### Changed

- A planned fanout row reports `pending` until `entry_started` marks it `running`; `entry_planned` on an existing row resets it to `pending` instead of `starting`.

## [2.0.0rc5] - 2026-12-10

### Added

- `ManifestFanoutOptions` and `ManifestFanoutRun` accept an immutable per-run `env` mapping. Values are passed to fanout child processes without changing the fabriek process environment; reserved fanout protocol variables are rejected. Concurrent phases can use different document roots.

## [2.0.0rc4] - 2026-12-10

### Added

- A public programmatic API under `fabriek.api` for one cross-repo fanout phase and one progress board: `ManifestFanoutRun`, `ManifestFanoutOptions`, `FanoutResult`, `FanoutRow`, and `ProgressBoard`. Consumer code can start a phase, reuse the live phase page and child run graphs, read rows and per-repo outcomes, and close the page without shelling out to the CLI.
- `fabriek run-status --json` prints run status as one JSON object on stdout; a missing run prints `{"status": "NO_RUN"}` and an error prints `{"status": "ERROR", "error": "<message>"}` with exit 1.

### Changed

- The fanout page accepts optional title, metric labels, analytics visibility, hint, and live-link label metadata. Defaults preserve the existing page.
- Backend providers receive the checkpoint thread ID as the stable `BackendOpenRequest.run_id` for the life of a run, including `--resume`. The engine may open multiple sessions for the same run ID, so provider lifecycle resource names must include a per-open component and must not use `run_id` alone.

## [2.0.0rc3] - 2026-12-07

### Added

- A public document loader contract under `fabriek.plugin.loaders`: `DocumentLoader`, `FanoutCapableLoader`, `DocumentLoaderRegistry`, `FanoutEntry`, `default_slug`, and `PluginUsageError`. Plugin-supplied fanout entries are validated before any worktree is created.
- Backend open requests now carry a `workspace_policy` JSON string in `metadata`, resolved from the pipeline caches, sync excludes, declared read-write mounts, and the workspace gitignore rules. It is an additive metadata field; no public plugin class or capability changes.

### Changed

- The fanout landing page shows the running step in a `Step` column while an entry runs; every other state still shows the state.
- A backend export now runs before host-side built-in actions that read the workspace, such as `commit`, so a remote backend's changes are visible to the action. Export may be called more than once per run and must be idempotent.

## [2.0.0rc2] - 2026-12-07

### Changed
- `fabriek upgrade [VERSION]` installs the latest release, or exactly the version you name, and fails when the installed version does not match the requested one.
- The `fabriek/.engine-version` pin is retired: `init` no longer writes it, `upgrade` no longer updates it, and `doctor` no longer checks it. Delete any existing `fabriek/.engine-version` when you upgrade.
- `fabriek doctor` prints one informational line when a newer release is available; it never affects the exit code.

## [2.0.0rc1] - 2026-12-07

### Added

- A public backend plugin API under `fabriek.plugin`: provider and session protocols, public request/result/capability/log/config value types, explicit `extensions:` registration with a static import audit, and an in-repo `run_conformance` seam.
- Backend selection from the CLI: `--backend NAME` for runs and fanout, plus `fabriek backend list` and `fabriek backend inspect NAME`. Docker remains the default.
- A bundled local host-process backend plugin for trusted local execution, selected by name. It is not a production default.

### Changed

- Backend plugins are configured through a top-level `backend_config` mapping in `pipeline.yaml`; the plugin owns validation and authentication, and no environment or Fabriek control-plane credentials are inherited.

## [2.0.0a1] - 2026-12-06

### Breaking

- Run state moves to `loop-checkpoints-v2.sqlite` under `state_dir`. V2 never opens the legacy `loop-checkpoints.sqlite`; v1 run history and checkpoints are ignored, not migrated, rewritten, or deleted. A single warning at run start names the legacy path, and history reads only v2-created runs.
- The shared run, step, fanout, and view models move behind `fabriek.core` contracts. The backend boundary is an async contract with a run-scoped session. The container backend remains the built-in production default; a public backend plugin API (`fabriek.plugin`), `--backend` selection, and `backend list`/`backend inspect` diagnostics are additive, and the bundled local host-process plugin is trusted local execution rather than a production default.

### Added

- A public backend plugin API under `fabriek.plugin`: provider and session protocols, immutable request/result/capability/log/config value types, an error taxonomy, explicit `extensions:` registration with a static import audit, `--backend` selection plus `backend list`/`backend inspect`, the in-repo `run_conformance` seam, and a bundled trusted local host-process plugin that runs through the same path.
- A test-only host-process backend under `tests/support/` selects through the real registry and factory and runs a minimal pipeline through the shared orchestration and step executor.
- Property-based tests cover run projection round trips, step outcome invariants, attempt identity, fanout aggregation, registry uniqueness, snapshot consistency, execution request/result facts, step-result stability, and view payload stability.

### Changed

- Every sandbox stage kind (command, sandbox action, and the agent terminal path) executes through the shared `StepExecutor`, and the checkpoint write/read path uses the shared run aggregate and projection mappers.
- Production stage execution now records a live step attempt on the run aggregate at the same boundary as backend execution: command, sandbox-action, agent, brief, and host-side commit paths record start and completion, every failure path records `FAILED`/`CANCELLED`/`UNVERIFIABLE`, and the terminal run hydrates from the final state. The v2 checkpoint stores `step_attempts`, preserving invocation numbers, replay identity, execution facts, and explicitly written incomplete attempts.
- `Docker` is packaged as a peer backend package. Its session validates the materialised export in `prepare`, reports `exported=True` only when an execution wrote a declared-rw path, and delegates `cancel` to the peer backend; close remains the resource-reaping guarantee. Ctrl+C and the fanout SIGTERM path cancel the live run and session and still export and close. Shared execution values and helpers live in `fabriek.core.execution`; the `engine/isolation.py` compatibility facade is removed. Only the composition modules `engine/compose.py` and `engine/cli.py` import the backend package, and an engine-side import guard enforces that boundary.
- Fanout progress rows are stored in the shared fanout aggregate behind the existing landing-page payload, and the viz routes read history, stats, detail, and fanout data through the shared read model.
- The v2 dependency-direction guards scan `fabriek.core` imports against an explicit matrix and scan `fabriek.engine` imports so only the composition modules may import a backend package; they statically reject adapter imports of the engine, viz, or reporting packages and prove at runtime that core imports no adapter package.

## [1.2.1] - 2026-12-04

### Changed

- CLI startup and configuration failures now print one actionable error instead of a Python traceback; set FABRIEK_TRACEBACK=1 to restore the full traceback.

## [1.2.0] - 2026-12-04

### Changed

- Run the live fanout landing page for both `fabriek fanout <manifest>` and normal in-repo fanout: multi-entry invocations open the parent page, single-entry invocations open their child graph with a link back to the one-row page, and the page stays available until ctrl+c.

## [1.1.0] - 2026-12-04

### Changed

- Run one independent pipeline per sibling repository with `fabriek fanout <manifest>`, including one worktree per repo and source, a live `/fanout/<id>` landing page, and Analytics views filtered by fanout.
- History and Stats are merged into one Analytics page with a Runs table and a Repositories table; `/stats` redirects to Analytics.

## [1.0.0] - 2026-12-03

### Changed

- Declarative pipelines for AI-driven development loops: agent, command and action steps composed in pipeline.yaml, including a native brief step, per-step models and prompts, timeouts, stop-when-green and resumable runs.
- Containerised execution: agent, command and sandbox-action steps run in an engine-managed Docker sandbox with declared mounts, caches and per-policy egress allowlists through a managed proxy; supported on Linux and WSL2.
- Sandbox compatibility: the seccomp profile is a superset of Docker's default, so x86_64 loaders that need arch_prctl run normally; containers that die immediately after creation are detected and cleaned up, and daemon-side failures surface as AE-SBX-019 with host troubleshooting guidance.
- Worktree-isolated runs: each run executes on its own loop/fanout branch in a dedicated git worktree, one per document source, and lands as a branch to merge instead of writing the checked-out tree.
- Repeatable setup and resume: pipeline-declared setup hooks and caches, plus rerun-on-resume steps that rebuild gitignored output before a resumed step.
- Companion repositories: named sibling checkouts mounted read-only at /companions/<name> and never synced back.
- Structured verdicts: agents record verdicts with a tool call, with configurable vocabularies for unverifiable and environmental outcomes, finalize nudges and verdict caps, and forbidden-command deny-lists.
- LLM backends: any OpenAI-compatible API, the GitHub Copilot subscription, and a Claude Pro or Max subscription, with per-step model and reasoning-effort overrides.
- Onboarding: init profiles and recipes for Python, dotnet-node and Rust, doctor checks with --fix, engine upgrade, and bundled agent prompt templates.
- Observability: live pipeline visualization with stage graph and console replay, a historical runs browser with metrics and filters, run-status, and markdown reports.
- The legacy `agentic-dev-loop` PyPI project is retired to a single release, `0.3.0`: every other release was yanked and deleted, and no deprecation stub was published. A bare `pip install agentic-dev-loop` now resolves `0.3.0`.

## [1.0.0rc6] - 2026-12-03

### Changed

- Dev and QA agents now refuse to author commands that can block without a bound: they poll a service's health endpoint for readiness instead of reading its output, bound every wait, and treat a test that can wait forever as a defect.

## [1.0.0rc5] - 2026-12-03

### Changed

- Agent-step terminal commands now default to a 600-second per-invocation timeout when neither the step's terminal_timeout nor the call sets one; a hanging command fails after 600 seconds instead of running indefinitely.

## [1.0.0rc4] - 2026-12-03

### Changed

- Command steps can opt into `rerun_on_resume`: on a resumed run, marked steps before the resume point run first, so output built outside git (for example the virtualenv) is rebuilt before the step that needs it.
- Companion repositories: declare read-only sibling repos at the top level and opt steps in by name; each mounts at `/companions/<name>` and is never exported or synced back.
- `fabriek init` now scaffolds a deepseek-flash default, and the config examples show it.
- The dev agent reports per-plan-step coverage and review certifies the ticks, so a skipped plan step is visible.

## [1.0.0rc3] - 2026-12-02

### Changed

- Worktree-isolated runs: every run now executes in its own git worktree on a loop/fanout/<slug> branch and commits there, so the checked-out branch is never written and each run's results land as a branch to merge. The fanout command is gone: invoke the pipeline directly with repeated --plan flags, and each document source runs as one isolated child.
- Sync-back simplification: runs no longer merge concurrent edits back into a live checkout, because the worktree is engine-owned for the whole run. The merge_on_conflict setting is removed.
- Empty ambient environment values no longer override --env file values, so a variable exported empty on the host cannot blank out the file's value.
- The package-registries egress preset now covers GitHub Packages feeds and the NuGet CDN (nuget.pkg.github.com, pkg-containers.githubusercontent.com, nugetregistryv2prod.blob.core.windows.net).
- The dotnet-node recipe's dev and qa setup steps skip the frontend build when the repo has no frontend directory.

### Consumer adoption

- Remove merge_on_conflict: from pipeline.yaml: the key is no longer part of the pipeline schema and a pipeline still declaring it fails to load.
- Replace fabriek fanout calls: run the pipeline directly (fabriek <pipeline> --plan <doc>); every entry now runs in its own worktree and lands on a loop/fanout/<slug> branch to merge.
- If agent prompt files were copied from the shipped templates, re-copy them: the QA prompt no longer shows a merge example.

## [1.0.0rc2] - 2026-12-02

### Changed

- Fanout runs now confirm each child's completion through a per-run token, so the summary table no longer reports a running child as PASSED because its output happened to contain a completion phrase.
- Sandboxed steps now run under a seccomp profile that is a superset of Docker's default profile, allowing the syscalls Docker permits by default (such as arch_prctl, which x86_64 loaders need); execution containers that die right after creation are detected and cleaned up, and daemon-side failures now surface as AE-SBX-019 with host troubleshooting guidance.
- The dotnet-node onboarding recipe now sets the NuGet cache and roll-forward environment on its dev, restore and test steps, and the package-registries egress preset covers the GitHub Packages hosts.
- fabriek init gained --solution and --frontend-dir flags with clearer --yes errors, fabriek doctor gained git-identity, Copilot-token and extension checks plus a --fix flag, the bundled agent prompts now state the produces rule, and the install guide gained a get-set-up section.

### Consumer adoption

- Pipelines generated from the dotnet-node recipe before this release: add env: {NUGET_PACKAGES: '{export}/.nuget-packages', DOTNET_ROLL_FORWARD: Major} to the dev, restore and test steps, or regenerate with fabriek init --profile dotnet-node.
- Repos whose dev and qa agent prompts were generated before this release: add the produces rule to each prompt (the engine files the produces artifact from the agent's final response, so the agent must not write it into the workspace), or regenerate with fabriek init.

## [1.0.0rc1] - 2026-12-01

### Changed

- Fanout with repeated --plan values now fails at planning time when a plan file is missing, with the same message as the single-run path.

## [1.0.0a2] - 2026-11-29

### Changed

- Cleaned up the package copy: the README, docs home page, package description, and module docstring now carry the final tagline with no extra annotation.

## [1.0.0a1] - 2026-11-29

### Added

- Rust support: a `dev-rust` sandbox image (python:3.12-slim base plus build-essential, pkg-config, libssl-dev, and a rustup-installed Rust 1.100.0 toolchain), a bundled `rust` profile (cargo registry cached in `.cargo-cache`), and a `rust` onboarding recipe (Cargo.toml detection, cargo fetch restore, cargo test gate). The `package-registries` egress preset now covers index.crates.io (cargo's sparse index).
- Step `env:` values now expand the `{export}` token to the sandbox's container-side export root, so recipes can point absolute-path tool env vars (CARGO_HOME, GOPATH, ...) at bind-mounted cache directories.
- Custom toolchains: `init --recipe` (and `load_recipe`) now accept a consumer recipe file path, mirroring `--profile`. Path-shaped `profile:` refs are stored pipeline-relative by `init` and resolved relative to the pipeline file's directory at load time, so path-based profiles work from any working directory.

### Changed

- Renamed the project from `agentic-dev-loop` to `fabriek` (say fa-BREEK, Dutch for factory): the PyPI project, the import package and CLI entry point (`fabriek`), the docs domain (fabriek.io), and the sandbox image paths (ghcr.io/lukedawilson/fabriek) all moved. Pipelines, verdicts, gates, and the command surface (init, doctor, upgrade, copilot-login, claude-login) are unchanged.

### Consumer adoption

- Installs do not follow the rename: uninstall the old package (`pipx uninstall agentic-dev-loop`, or the equivalent pip command) and install `fabriek` (`pipx install --pip-args="--pre" fabriek`).
- Sandbox image pins keep resolving: the images are re-published under ghcr.io/lukedawilson/fabriek with the same digests, and the old ghcr.io/lukedawilson/agentic-dev-loop packages remain valid, so pipelines pinned to the old paths keep working.
- State does not migrate: runs, checkpoints, and extension state live under a new `~/.fabriek` directory. Environment variables renamed: `AGENTIC_DEV_LOOP_RUNS_ROOT` -> `FABRIEK_RUNS_ROOT`, `AGENTIC_DEV_LOOP_STATE_DIR` -> `FABRIEK_STATE_DIR`, `AGENTIC_DEV_LOOP_DEV_IMAGE` -> `FABRIEK_DEV_IMAGE`, `AGENTIC_DEV_LOOP_CLAUDE_CLIENT_ID` -> `FABRIEK_CLAUDE_CLIENT_ID`.
- `upgrade` cannot cross the rename: run the install command above once, then `fabriek upgrade` works as before.

## [1.0.0rc2] - 2026-11-13

### Changed

- Release candidate of 1.0.0: only bug fixes are expected before the stable 1.0.0. `agentic-dev-loop upgrade` now passes the pre-release flag to pipx, so upgrading works when the only installable release on PyPI is a pre-release (every superseded release is yanked).

## [1.0.0b1] - 2026-11-11

### Changed

- The README is now a short introduction (pitch, key features, screenshot, supported platforms, quickstart with a minimal pipeline example) and the deep documentation moved into a MkDocs Material site under docs/: architecture, CLI, the full pipeline.yaml reference, LLM providers, loop authoring, and the development environment. The site deploys to GitHub Pages via a new docs workflow and is themed with the same Carbon token palette as the run visualisation (docs/stylesheets/carbon.css); PyPI keeps rendering the README, whose documentation links are absolute so they work on both GitHub and PyPI, and the project metadata gains a Documentation URL.
- docs/setup.md is trimmed to setup and troubleshooting: the pipeline contract, secrets detail, and the Copilot endpoint section moved into the new reference pages, and the sandbox error codes now point at them. The dogfood pipeline's additional_files gains docs/pipeline.md so the agents keep the binding fixed policies in context, and the shipped agent prompts reference the pipeline reference alongside the README.

- The viz chrome now runs on vendored Carbon Web Components: header, banners, summary tiles, verdict tags and the stage accordion on the live page, and status filters, reset button and the runs table on the history page, are real `cds-*` components instead of hand-written equivalents. Carbon `v2.65.0` is vendored at `src/agentic_dev_loop/viz/vendor/` with a SHA-256 manifest (verified offline by `tools/vendor_carbon_wc.py --check`), served same-origin from `/vendor/`, with the Carbon theme sheet inlined ahead of the skin and `g100`/`white` theme zones driven by the existing theme toggle. The plain-HTML fallback skin is removed; Carbon is a hard vendored dependency (plan 064).
- Pinned `browser-use==0.11.13` and `pillow>=13.0.0` so a fresh pip resolve lands on a CVE-free pillow: 12.3.0 carried 39 CVEs (fixed in 13.0.0), and browser-use 0.12.0+ hard-pins pillow==12.x, which deadlocked the restore step's pip-audit gate.
- The brief coverage gate now matches required headings and anchors as line prefixes instead of whole lines: compressed content may follow an anchor on its line, and glyph variants (em dashes, curly quotes) fold to ASCII before matching. Non-ASCII characters inside required items are still reproduced character-exact, never transliterated (plan 060).
- A failing command gate (test, restore) now reaches dev as a required fix: mechanical gate output is rendered with that binding, the dev contract names both feedback channels, and a new AUDIT GATE section makes a dependency-audit failure a required manifest edit (plan 065).

## [0.15.7] - 2026-11-10

### Changed

- Fixed a broken live viz in wheel installs: the 0.15.6 wheel did not ship the vendored Carbon web components (agentic_dev_loop/viz/vendor/), so pipx and PyPI installs rendered the live page with no header, summary tiles or stage accordion; the wheel now includes them (plan 064).

## [0.15.6] - 2026-11-10

### Changed

- Fixed the theme toggle icon alignment in the run viz header.

## [0.15.5] - 2026-11-10

### Changed

- The run history view charts three more Loop health metrics: Audit Step Durations and Per Step Durations render as horizontal per-step duration bars with a mean-and-sample-count tooltip, and Retry Target Frequency renders as a per-target frequency bar chart.

## [0.15.4] - 2026-11-10

### Changed

- A failing command gate (test, restore) now reaches dev as a required fix: the mechanical gate output heading binds each failure as a required fix, the dev contract names both feedback channels, and a new AUDIT GATE section makes a dependency-audit failure a required manifest edit.

### Consumer adoption

Plan 065-restore-audit-dev-feedback requires consumer repos to refresh the dev agent prompt (human commit; see planning-docs/065):

- Update agentic-dev-loop/sdk_agents/dev.agent.md from the engine template at src/agentic_dev_loop/engine/onboarding/templates/dev.agent.md (or copy the engine repo copy of agentic-dev-loop/sdk_agents/dev.agent.md): the old copy claims failing command-gate output arrives under Previous attempt feedback, and it lacks the AUDIT GATE section that binds a dependency-audit failure to a manifest edit via the floor-pin pattern.
- Optionally add the audit-escalation custom_prompt to the dev step in agentic-dev-loop/pipeline.yaml (copy from the engine repo dev step): a restore or dependency-audit failure is a required manifest edit, never pre-existing or unrelated.

## [0.15.3] - 2026-11-10

### Changed

- The brief coverage gate now matches required headings and anchors as line prefixes instead of whole lines: compressed content may follow an anchor on its line, and glyph variants (em dashes, curly quotes) fold to ASCII before matching. Non-ASCII characters inside required items are still reproduced character-exact, never transliterated.

## [0.15.2] - 2026-11-10

### Changed

- The run history view moved from /runs to /history; the live viz's History link and all history page links use the new path.
- In the history view, metric drill-downs are now link-styled and gauge needles sit under the centre value in a muted colour so values stay readable.
- The live viz's history page now links back to the current run.

## [0.15.1] - 2026-11-10

### Changed

- The live viz now replays every step's console log when a tab connects or refreshes: console retention is per node (the most recent 500 lines per step, plus one bucket for unattributed output) instead of a single run-wide window, so earlier stage sections no longer show "No output".

## [0.15.0] - 2026-11-09

### Changed

- `agentic-dev-loop report` now serves the run-history browser view by default, blocking until ctrl+c and printing the URL; the ASCII markdown report moved behind `--markdown`.
- `PIPELINE` is optional and defaults to `agentic-dev-loop/pipeline.yaml` relative to the current directory; a missing default fails loudly.
- Bare `agentic-dev-loop`, `agentic-dev-loop help`, and top-level `--help`/`-h` print the command list. `help` takes no arguments.
- The run path accepts `--env FILE` to load secrets from a host env file outside the workspace; values already set in the process environment win.
- The standalone viz launcher (`python -m agentic_dev_loop.viz`) and `trigger-agentic-dev-loop.sh` are gone; doctor, upgrade, and pin commits are explicit operator steps instead of trigger orchestration.
### Consumer adoption
Consumer repos running `trigger-agentic-dev-loop.sh` switch to invoking `agentic-dev-loop` directly: PIPELINE defaults to `agentic-dev-loop/pipeline.yaml`, secrets come from the process environment or `--env FILE`, and `doctor` and `upgrade` are run explicitly; the removed orchestration (doctor gate, auto-upgrade, pin commit) has no replacement.

## [0.14.5] - 2026-11-09

### Changed

- The historical runs page now renders its rate gauges (catch rate, QA pass rate, review missed rate, red-then-green rates): the bundled charting library lacked gauge support, so those key stats rendered blank.

## [0.14.4] - 2026-11-09

### Changed

- The historical runs page now leads each category with 2-3 charted key stats (gauges, bars, big numbers) and hides the full metric set behind a collapsed details expander; per-thread metrics on the run detail page follow the same pattern, and nested dict metrics render readable entries instead of [object Object].

## [0.14.3] - 2026-11-09

### Changed

- The historical runs page now displays metric names as readable titles instead of snake_case keys, and its status filter checkboxes sit in a single row on desktop (stacking on narrow screens).

## [0.14.2] - 2026-11-09

### Changed

- Security and stability fixes.

## [0.14.1] - 2026-11-09

### Changed

- The historical runs page now applies filters automatically as you change them; the Apply and Refresh buttons are gone.
- Runs-page polish: sections sit in their own spaced panels, and dict-valued loop metrics (per-step durations, verdict distributions, etc.) render as readable lists instead of [object Object].

## [0.14.0] - 2026-11-09

### Changed

- The live viz now includes a historical runs view: browse past runs with since/until/status filters, an aggregate metrics panel, and per-run detail with brief, implementation summary, review findings, and QA artifacts, charted by a vendored ECharts bundle.
- The per-run trigger script now commits the engine pin bump after a doctor-repair upgrade, so the next run's tooling integrity check passes without manual git work.

## [0.13.0] - 2026-11-08

### Changed

- `agentic-dev-loop report` renders accumulated run history as read-only ASCII markdown: an aggregate dashboard (loop health, TDD, review, and QA metrics with provenance labels) plus a per-run deep dive, with `--since` / `--until` / `--status` filters.

## [0.12.3] - 2026-11-08

### Changed

- The live run viz now shows the LLM provider (OpenAI or Copilot) in the run summary strip, derived from the configured base_url.

## [0.12.2] - 2026-11-08

### Changed

- Agent-step verdicts now travel on a structured `record_verdict` tool call
instead of a prose `VERDICT:` line; a finished turn with zero tool calls now
fails fast instead of reading as a clean pass; the adapter validates surfaced
and outgoing tool-call shapes.
- Added `agentic-dev-loop run-status` to report the latest run.

### Consumer adoption

- Add `record_verdict` to the `tools:` allowlist of every agent backing a step
  with `verdicts:` (the shipped review and qa agents), and replace the prose
  `VERDICT:` contract in those agent prompts with a `record_verdict` tool call;
  the pipeline now fails at load when the tool is missing.

## [0.12.1] - 2026-11-06

### Changed

- Security and stability fixes.

## [0.12.0] - 2026-11-06

### Changed

- Support the GitHub Copilot subscription endpoint as an LLM backend: `copilot-login` authenticates a device flow, `copilot-models` lists the tier, and the `llm:` block accepts the Copilot base URL with a file-backed access token and the required Copilot headers. Probe-validated pins: `gpt-5.6-luna` (Responses API) and `gpt-4.1` (chat); see docs/setup.md for configuration details and known limitations.
- Completed runs now keep the visualization server alive and wait for ctrl+c before exiting (skip with `--no-viz` or `--dry-run`).

## [0.11.1] - 2026-11-05

### Changed

- Security and stability fixes.

## [0.11.0] - 2026-11-04

### Changed

- Viz refresh: the pipeline visualization page is redesigned. Stage graph with flow rails and fail loopbacks, status skins including amber lighting on used fail edges, light/dark theme toggle, section-level scrolling, mobile stacking summary tiles, and thread-id click-to-copy with feedback.

## [0.10.5] - 2026-11-04

### Changed

- Add `agentic-dev-loop upgrade`: installs the latest release with pipx and
  rewrites `agentic-dev-loop/.engine-version` to the installed version, so
  the host install and the committed pin converge in one action.
- Trigger scripts (template and this repo's copy) no longer read the pin or
  downgrade the install to it; a failing `doctor --fast` gate now runs
  `agentic-dev-loop upgrade` exactly once, then fails hard if doctor still
  fails.
- doctor pin fix lines (`pin`, `pin-latest`) and the profile engine-min
  message now point at `run agentic-dev-loop upgrade`.

### Consumer adoption

Existing repos must refresh `trigger-agentic-dev-loop.sh` from the new
template (or copy it from this repo): the old script pins the install to a
stale `.engine-version` and deadlocks when the pin is behind the latest
release. Install an engine release that has the upgrade command first, then
replace the script.

## [0.10.4] - 2026-11-04

### Changed

- publish: the release-cut dry run now enforces the consumer-adoption gate, refusing entries that reference a plan with consumer obligations without a `### Consumer adoption` subsection; the tool-rules-to-profiles plan is registered and the 0.10.3 entry was curated to match
- aidlc: bare-slug code-generation plans (`unit-N-code-generation-plan.md`) now load into unit document bundles; the previous glob required an infix and never matched (latent since unit 3)
- docs: unit-9 (viz redesign) functional design artifacts, code-generation plan, and the normative values reference (tokens, layout constants, kept ids)

## [0.10.3] - 2026-11-04

### Changed

- feat: construct plan 056-tool-rules-to-profiles.md (agent dev loop)
- viz refresh docs
- Frontend rules

### Consumer adoption

Plan 056 (tool rules to profiles) requires consumer repos to make these
edits (human commits; see planning-docs/056, Consumer follow-ups):

- Add tool patterns to the brief/dev/review steps' forbidden_commands in
  agentic-dev-loop/pipeline.yaml (npm install, npm ci, dotnet add package,
  dotnet restore, dotnet add, npx playwright, playwright): the engine
  defaults no longer carry package/browser tool rules.
- Move the browser download and qa harness install into the qa step's
  setup hook (cd frontend && npm ci && npm ci --prefix qa && npx
  playwright-core install chromium-headless-shell, with
  PLAYWRIGHT_BROWSERS_PATH=qa/.browsers).
- Delete the npm ci and playwright-core install instructions from
  sdk_agents/qa.agent.md (the setup hook owns installation now).
- Fix qa/probe.mjs findHeadlessShell() to accept
  chrome-headless-shell-linux-* subdirectories.

## [0.10.2] - 2026-11-03

### Changed

- test: update trigger and viz contracts for 055

## [0.10.1] - 2026-11-03

### Changed

- feat: construct plan 055-consumer-onboarding-init-doctor.md (agent dev loop)
- Per-step config
- test: register plan 054 and 055 consumer-adoption slugs in publish.py
- Uncommitted changes: README.md, agentic-dev-loop/pipeline.yaml,
  planning-docs/055-consumer-onboarding-init-doctor.md

### Consumer adoption

Plan 055 (consumer onboarding: init + doctor) requires consumer repos to make
these edits (human commits; see planning-docs/055, Task 10). Fresh repos
should run `agentic-dev-loop init --profile dotnet-node` instead of
hand-writing the harness.

- Rewrite the trigger script to the new template shape: an
  `agentic-dev-loop/.engine-version` pin gate running `doctor --fast`, a
  one-time `pipx install --force` repair, and no `pipx upgrade`; keep the
  existing `AGENTIC_DEV_LOOP_ENV_FILE` sourcing.
- Add `profile: dotnet-node` to `agentic-dev-loop/pipeline.yaml` and delete
  the isolation and caches entries the profile now supplies.
- Add `agentic-dev-loop/.engine-version` pinned to the engine version in use.

## [0.10.0] - 2026-11-03

### Changed

- feat: construct plan 054-per-step-model.md (agent dev loop)
- docs: add plan 054 per-step model specification
- docs: mark plan 053 completed
- docs: add plan 055 consumer onboarding (init + doctor)
- docs: consumer onboarding design (init + doctor)
- Uncommitted changes: README.md, agentic-dev-loop/pipeline.yaml, planning-docs/054-per-step-model.md

## [0.9.2] - 2026-11-02

### Changed

- feat: construct plan 053-viz-stream-watchdog.md (agent dev loop)
- test: git-init docker fixtures for 052 sync-back

## [0.9.1] - 2026-11-02

### Breaking

- 052: setup hooks now run fresh at every step boundary (agent and command
  steps), targeting the per-run export, with the stamp/probe apparatus deleted
  (`--refresh`, `--clean-stamps`, `setup_probe`, `isolation.refresh`,
  `isolation.sandbox_venv_dir` all removed). Declared caches move host-side
  (`{state_dir}/caches/<name>`); the repo `.gitignore` is now the source of
  truth for export copy and sync-back, replacing the hardcoded `.venv` and
  toolchain special cases.

## [0.9.0] - 2026-11-02

0.9.0 consolidates the 1.0.0a1 through 1.0.0a51 pre-releases (plus
1.0.0rc1 and 1.0.1), a snapshot cadence cut on every commit from
2026-10-20 to 2026-11-01, into a single release. It contains every change
made since 0.3.0, re-released under a sane pre-1.0 version number. Nothing
is dropped: the full history lives in git and planning-docs/.

### Added

- Containerised execution: every step runs in an engine-managed Docker
  sandbox (multi-arch dev images, seccomp, host-user containers) with
  per-step `mounts:` and per-policy egress allowlists through an
  engine-managed proxy (plans 014-025).
- Isolation hardening: secrets store and environment ban (019),
  infra-failure classification with sticky errors and a startup reaper for
  leaked exec containers (030, 042, 050), per-proxy egress IPs (047, 048).
- Workspace sync: pipeline-declared `caches:` and `sync_excludes:` (028),
  `merge_on_conflict:` union-merge for append-style logs (029), git-aware
  sync-back with absorbed conflicts.
- New step knobs: native `brief` step type with engine-owned prompt and
  capture (033, 046, 049), stop-when-green (032, 044), custom step prompts
  (040), `reasoning_effort` per-step override (047), `--resume
  <thread-id>` (046).
- Verdict vocabulary: `unverifiable: UNVERIFIABLE` (024) and `env: ENV`
  for environmental failures (031); banned-command deny-lists for agent
  steps (036).
- Tooling: the release workflow skips already-published versions (026),
  the publish tool with Consumer adoption enforcement, and the
  core/engine/viz package split with extras inversion (a6).

### Changed

- Dropped native Windows support: the engine targets Linux and WSL2 (027).
- The package split into `core`, `engine`, and `viz`; the OpenHands-SDK
  engine moved to the `[engine]` extra (a6).

### Breaking

- Steps with no `mounts:` mount nothing (strict by default). The old
  workspace-rw plus unrestricted network maps to
  `mounts: [{path: ".", mode: rw}]` plus an `egress:` declaration (a18).
- The engine's hardcoded toolchain cache whitelist is gone: pipelines must
  declare those directories in `caches:` (a21).
- `brief` is a native step type: the old `agent: brief` shape fails
  validation naming the fix (049).
- Pipelines written for 0.2.x/0.3.x need rework against the containerised
  config; the shipped dogfood pipeline is the migration example.

### Consumer adoption

- 024: qa verdict steps must add `unverifiable: UNVERIFIABLE` to their
  `verdicts` map, and consumer qa prompt copies must gain the UNVERIFIABLE
  verdict rules (see planning-docs/024).
- 031: qa verdict steps must add `env: ENV` to their `verdicts` map
  (`on_env` unset halts the run with a report instead of a dev retry), and
  consumer qa prompt copies must gain the ENV rules and anti-livelock rule
  (plan 031, sections 3 and 5).
- 035: verdict steps should set `max_iterations: 100` and
  `finalize_nudge_turns: 10` (plan 035, D2).
- 036: agent steps should carry `forbidden_commands` deny-lists (engine
  defaults plus repo-specific additions), and the active unit should get
  its lane-boundary allowlist file (plan 036, sections 1 and 2).
- 038 C4 + 039 C7: consumer qa prompt copies must gain the persona-scope
  section (038) and the plan-mandated execution carve-out (039).
- 046 D5 + 049: delete the vendored
  `agentic-dev-loop/sdk_agents/brief.agent.md` and rewrite the brief step
  to the native shape (drop `agent:`, `produces:`, and `max_iterations:`;
  keep `brief_inputs:` with its declared `sections:`).

## [0.3.0] - 2026-10-19

### Changed

- refactor: match --aidlc-unit slugs verbatim against unit dirs; drop mangling
- Unit 3 docs fixes
- test: pin test imports to the working tree src/ (dogfood-safe)

## [0.2.0] - 2026-10-19

### Added

- `env_allowlist` pipeline config to extend the whitelisted child-process
  environment.

### Changed

- Distribution renamed from `agent-engine` to `agentic-dev-loop`; the CLI
  command renamed from `agent-engine` to `agentic-dev-loop`, the shipped
  example-pipeline directory and trigger script renamed to match, and the
  Python import renamed from `agent_engine` to `agentic_dev_loop`.
- Agent steps now capture the agent's final response as the pipeline feedback
  channel; agents no longer write artifacts through `file_editor` (the tool
  was removed).
- `tools:` is now the sole capability allowlist for agent steps; an unknown
  tool name fails to load.
- The `task_tracker` instruction was removed from the shipped `dev` agent
  definition.
- Command and action steps run subprocesses with hardened argv handling (no
  implicit shell, explicit `shell=False`) and a whitelisted child environment.
- Extension tool registration validates a non-empty identifier and rejects
  collisions with SDK-registered tools.
