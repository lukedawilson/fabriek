# Plan 071: consumer setup story - dotnet recipe, doctor actions, and the setup doc

> **Status: COMPLETED**

**Goal:** Close the fabriek-side setup gaps the consumer's dotnet pipeline hit: the dotnet-node recipe gains the NuGet cache env and roll-forward, the egress preset gains the GitHub Packages hosts, init accepts explicit token values, the agent templates state the produces rule, and the doctor gains actionable checks plus a limited --fix.

**Size:** Medium: one recipe, one preset tuple, two templates, init, doctor checks and flag, one docs section, and four test files; each change is small but the surface spans onboarding, presets, and docs.

**Tech stack:** Python (onboarding init/doctor/checks, presets), YAML (recipe, profile), markdown templates and docs, pytest.

## Evidence

- The consumer's dotnet pipeline hit 16 setup gotchas; 8 are fabriek-side and in scope (1 init tokens, 2 extensions, 5 git identity, 8 Copilot token, 13 NuGet cache, 14 feed preset, 15 produces, 16 dotnet major). See docs/superpowers/specs/2026-12-01-consumer-setup-story-design.md, which this plan implements.
- `src/fabriek/engine/onboarding/recipes/dotnet-node.yaml` declares no `NUGET_PACKAGES` and no `DOTNET_ROLL_FORWARD` anywhere; dev step env absent (29-46), restore (47-55) and test (56-64) carry network true + egress `[package-registries]` only. Grep across src/, tests/, Dockerfiles: zero hits for either name.
- The profile already declares the `.nuget-packages` cache (src/fabriek/core/profiles/data/dotnet-node.yaml), and cache mounts land at `export_root/<relative>` (step_workspace.mount_points 169-177, isolation.py:1861-1874), so `NUGET_PACKAGES: '{export}/.nuget-packages'` matches the mount target. The `{export}` substitution exists in `resolve_sandbox_env` (isolation.py:374, 394-395) and provision env passes through the same function (stages.py:348-349). The rust recipe already uses this shape: `CARGO_HOME: '{export}/.cargo-cache'` (src/fabriek/engine/onboarding/recipes/rust.yaml; pinned at tests/test_055_recipes.py:95-96).
- `presets.py:17-32`: `package-registries` holds 12 hosts and lacks `nuget.pkg.github.com` and `pkg-containers.githubusercontent.com` (the GitHub Packages feed and its redirect target). `expand_presets` (35-46) fails loud on unknown names; config.py:24 and presets.py:51 pin the preset name set.
- init has no way to pass DETECTED token values non-interactively: `--yes` plus zero candidates raises `InitError('--yes cannot answer this question: ...')` (init.py _prompt 133-144), multiple candidates raise `'--yes cannot choose between ...'` (_prompt_choice 147-161); without `--yes` both call `input()`. Reproduced live: `fabriek init --profile dotnet-node --yes` in an empty repo exits 1 with that error. Flags `--profile/--recipe/--yes/--dir` exist (_init_parser 392-405); no token flags exist.
- The templates already tell the agent to answer in the final response (dev.agent.md WORKFLOW step 5, qa.agent.md report line) but never state the produces rule explicitly: the engine files the artifact from the final response (stages.py:145-148), so the agent must not write the produces file itself. The dev and qa steps mount the workspace rw (recipes/dotnet-node.yaml:45, :113), so the rule is about the engine's capture, not mount permissions; the consumer's gotcha-15 write error came from a path outside the rw mount.
- doctor checks today: `Check(name, severity, ok, message, fix_text)` (checks.py:31-37), severities `hard`/`warn` (_hard/_warn 100-107), HostProbes (40-97) with 7 methods; `collect_checks` (156-273) covers engine, pin, docker, git repo, env files, image, profile checks, llm/secrets warns, compose. No git-identity, Copilot-token, or extension checks. `_print_failures` (doctor.py:34-42) loops `('hard','warn')`; exit 1 iff a hard check fails; `_doctor_parser` (45-54) has `--fast/--json`.
- `copilot_auth.read_token` (178-203) raises a message naming the token file and the copilot-login refresh on missing/expired token; `TOKEN_PATH` = `~/.fabriek/auth/copilot.json` (27).
- Extensions: `PipelineConfig.extensions: list[str]` and `extensions_dir = '~/.fabriek/extensions'` (config.py:657-663); `registry.load_extensions` (239-264) prepends extensions_dir to sys.path and imports `module:Class` refs.
- docs/install-for-agents.md headings: `# Installing fabriek: LLM credentials`, `## Decide first`, `## API-key endpoint`, `## Copilot subscription`, `## Claude subscription`. No get-set-up/doctor pointer exists.

## Files

**Modify:**
- `src/fabriek/engine/onboarding/recipes/dotnet-node.yaml` - dev/restore/test steps gain `env: {NUGET_PACKAGES: '{export}/.nuget-packages', DOTNET_ROLL_FORWARD: Major}` (Designs 1 and 4)
- `src/fabriek/engine/presets.py` - add the two hosts to the `package-registries` tuple (Design 2)
- `src/fabriek/engine/onboarding/templates/dev.agent.md` and `qa.agent.md` - one sentence stating the produces/read-only rule (Design 3)
- `src/fabriek/engine/onboarding/init.py` - `--solution`/`--frontend-dir` flags, token_values flow through `_answers`/`_render`/`_resolve_tokens`, error messages naming the flags (Design 5)
- `src/fabriek/engine/onboarding/checks.py` - `Check` gains `fix_cmd`/`fix_safe`; `HostProbes` gains `git_identity`, `copilot_token`, `extension_imports`, `run_fix`; three new `action`-severity checks (Designs 6 and 7)
- `src/fabriek/engine/onboarding/doctor.py` - `_print_failures` loops `('hard','warn','action')`; `--fix` flag runs safe fixes after printing (Design 7)
- `docs/install-for-agents.md` - new `## Get set up` section between `## Decide first` (ends line 36) and `## API-key endpoint` (line 37) (Design 8)
- `tests/test_055_recipes.py`, `tests/test_055_init.py`, `tests/test_055_doctor.py`, `tests/test_055_templates.py` - new asserts per the Tests section

**Read (context only):**
- `src/fabriek/engine/isolation.py` (resolve_sandbox_env 359-396), `src/fabriek/engine/step_workspace.py` (mount_points 169-177), `src/fabriek/engine/stages.py` (348-349) - the env/mount pairing the recipe env relies on
- `src/fabriek/core/config.py` (657-663), `src/fabriek/engine/registry.py` (239-264) - extension refs for the doctor check
- `src/fabriek/engine/copilot_auth.py` (178-203) - the token read to wrap
- `docs/superpowers/specs/2026-12-01-consumer-setup-story-design.md` - the approved spec this plan implements

## Design

### 1. NuGet packages cache env (gotcha 13)

The dotnet-node recipe's dev, restore, and test steps each gain `env: {NUGET_PACKAGES: '{export}/.nuget-packages'}`. Restore then writes packages into the mounted `.nuget-packages` cache (profile-declared, mount target `{export_root}/.nuget-packages`), so they persist across steps and runs and the offline dev agent can build. Both provision and exec env pass through `resolve_sandbox_env`, so `{export}` substitutes in both.

Rejected alternatives: mounting into `$HOME/.nuget/packages` (tmpfs, lost per step, the bug); a `caches:` key on the recipe (the profile already declares the cache; the recipe only needs the env); a bare relative path (breaks once the engine resolves it against the step cwd instead of the export root).

### 2. Egress preset hosts (gotcha 14)

Add `nuget.pkg.github.com` and `pkg-containers.githubusercontent.com` to the `package-registries` tuple in presets.py, after the existing GitHub-owned hosts. Steps that use the preset (the dotnet-node restore/test/conformance steps) can then reach the GitHub Packages feed and its redirect target; steps that do not use the preset stay deny-by-default. The widening is shared by design: the python and rust recipes' restore steps also consume this preset (recipes/rust.yaml:42; the python recipe pinned at tests/test_055_recipes.py:46), so their egress gains the same two hosts, and that is the intended surface of the shared-preset decision.

Rejected alternatives: a new dotnet-specific preset (more conservative but adds a name and splits the GitHub surface that already lives in the shared preset); documenting per-step `egress.targets` additions (the consumer's current workaround, rejected in favor of fixing the default path).

### 3. Produces guidance in the templates (gotcha 15)

dev.agent.md gains one sentence in WORKFLOW step 5: never write the produces file (implementation-summary.md) into the workspace; the engine captures the final response and files the artifact itself (stages.py:145-148). qa.agent.md gains the matching sentence next to its existing "do not write a report file" line. The workspace is mounted rw for dev and qa (recipes/dotnet-node.yaml:45, :113), so the rule is not about mount permissions; it stops the agent duplicating what the engine already files, and stops writes to paths outside the rw mount (the consumer's gotcha-15 error).

Rejected alternatives: engine-side hardening to intercept writes (out of scope; the template sentence is the fix); longer template prose (one sentence is enough; the existing final-response guidance stays).

### 4. Roll-forward in the recipe (gotcha 16)

The dev, restore, and test steps gain `DOTNET_ROLL_FORWARD: Major` alongside `NUGET_PACKAGES`, so a net9.0 consumer project runs its assemblies on the image's 10.0 runtime. The dev-dotnet image ships SDK 10.0.402 only; no image change in this unit.

Rejected alternatives: a parameterized SDK channel/image matrix (heavy, earlier brainstorm rejection); document-only guidance (does not fix the default path).

### 5. Init token flags (gotcha 1)

`_init_parser` gains `--solution PATH` and `--frontend-dir PATH` (mirroring the two DETECTED tokens in the dotnet-node recipe; the cargo token keeps its detection). `_answers` gains `token_values` (`{'__SOLUTION__': ...}`) built from the flags; `_render` passes it to `_resolve_tokens(recipe, detection, yes, token_values)`, where an explicit value wins over detection and prompting. The `--yes` error paths name the flag: zero candidates says pass `--solution`/`--frontend-dir` (whichever token failed); multiple candidates says the same instead of "cannot choose between N candidates".

Rejected alternatives: a generic `--set KEY=VALUE` (YAGNI; the spec fixed exactly two tokens and the flag shape); auto-defaulting to a guessed solution file (guessing is wrong where detection already failed); extending to `__CARGO_DIR__` (out of scope, rust detection is unchanged).

### 6. Doctor checks with a new action severity (gotchas 2, 5, 8)

`Check` gains `fix_cmd: str = ''` and `fix_safe: bool = False`. A new severity `action` joins `hard`/`warn`: printed by `_print_failures`, never affects the exit code (exit stays 1 iff a hard check fails). Three new checks in `collect_checks`, all severity `action`:

- `git-identity`: `probes.git_identity()` returns `(ok, message)` by running `git config user.name` and `git config user.email`; on failure `fix_text` prints the exact `git config --global user.name "..."` / `user.email "..."` commands.
- `copilot-token`: emitted only when the default llm block or any named `llms:` profile uses the Copilot credential shape (`api_key_secret` with `from: file` and key `~/.fabriek/auth/copilot.json`); skipped otherwise, so the init-default api_key_env pipeline and Claude pipelines never see it. Named profiles are covered (config.py:668), extending beyond the llm-key check's default-only read. When emitted, `probes.copilot_token()` wraps `copilot_auth.read_token()`; on its exception the check fails with the exception's message and `fix_text = 'run fabriek copilot-login'`.
- `extensions`: `probes.extension_imports(extensions, extensions_dir)` imports each `module:Class` ref's module with extensions_dir on sys.path (the same mechanics as registry.load_extensions 239-264); on ImportError the check fails naming the module. The check is shape-aware: if the module file (or package dir) exists in extensions_dir but fails to import, the extension is a broken file-drop - `fix_text` names the file and says to repair it and re-run doctor, with no `fix_cmd` and `fix_safe = False` (no safe automated repair). If no such file exists in extensions_dir, the extension is the pip-installed shape - `fix_text = "run 'pipx inject fabriek <module>' (pip-installed extension) or place '<module>.py' in <extensions_dir> (file-drop extension)"`, `fix_cmd = 'pipx inject fabriek <module>'`, `fix_safe = True`.

Rejected alternatives: severity `warn` for these (a warn reads as optional; these findings each carry an exact fix and are printed as such); making the Copilot check a hard failure (a missing token does not stop a run from being readable, and the existing hard set stays unchanged).

### 7. The --fix flag (gotcha 2, spec decision 3)

`_doctor_parser` gains `--fix`. After checks are collected and printed, for each failing check with `fix_safe = True` and a non-empty `fix_cmd`, doctor prints `fixing: <cmd>` and runs it via `probes.run_fix(cmd)` (default: `subprocess.run(cmd, shell=True)`), then prints the result. Checks with `fix_safe = False` print their command only. Today only the extension check is fix-safe, and only for the pip-installed shape (a broken file-drop extension has no safe automated repair, per Design 6).

Rejected alternatives: running every fix non-interactively (rejected in the spec: git identity defaults and credential flows are the user's to run); a per-check confirmation prompt (consuming agents cannot click through it).

### 8. The Get set up docs section (spec workstream C)

`docs/install-for-agents.md` gains `## Get set up` after `## Decide first`: run `fabriek doctor`, every finding prints the exact fix, `fabriek doctor --fix` applies the safe ones. Prose is limited to what no check can automate: the private-feed auth setup (NuGet.config with a PAT plus SSO) and the consumer-side sync-agents workflow (the consumer's own script that converts their .github/agents definitions into the loop's agents dir with an absolute agents_dir; the docs describe the workflow without pointing at a fabriek symbol, since none exists). Written after Designs 1-7 land, so the doc describes the behavior the checks actually have.

Rejected alternatives: a separate setup playbook doc (spec reshaped this away: the doctor is the source of truth for checkable failures; a second doc duplicates it and rots).

## Dead code to remove

None. No symbol is removed by this unit; init's prompt paths stay (interactive mode keeps working) and the existing doctor checks are untouched.

## Assumptions

- Verified: `{export}` substitution covers provision env, so the recipe env works for the dev step's setup phase as well as the sandbox - stages.py:348-349 + isolation.py:374.
- Verified: the `.nuget-packages` cache mount target is `{export_root}/.nuget-packages` - step_workspace.mount_points 169-177 with isolation.py:1861-1874.
- Verified: widening the `package-registries` tuple does not break the unit5 policy tests, which assemble policies from the preset mechanics rather than pinning the host list - tests/test_unit5_pure.py:50-51, test_unit5_config.py:104-107, test_unit5_pbt.py:53.
- Verified: `test_dotnet_init_renders_nine_steps_and_facts` (tests/test_055_init.py:89-112) asserts step names, dev setup, test command, and caches but no per-step env dicts, so the recipe env additions do not break it.
- Verified: the dev and qa steps mount the workspace rw (recipes/dotnet-node.yaml:45, :113) and the engine files the produces artifact from the final response (stages.py:145-148), so the template sentence must not claim the workspace is read-only.
- Verified: collect_checks can read the pipeline's llm block (the llm-key check reads `pipeline.llm.api_key_env` at checks.py:253-258); the copilot-token gate extends that pattern to the default block plus named `llms:` profiles (config.py:668).
- Verified: fabriek supports two extension install shapes - pip-installed modules in the venv (the consumer's gotcha-2 failure, fixed by pipx inject) and `module:Class` file drops in `~/.fabriek/extensions` (registry.py:239-264). The fix text names both; `fix_cmd` runs the pipx inject.

## Tests

- `tests/test_055_recipes.py`: extend the dotnet-node test with asserts that dev/restore/test `env == {NUGET_PACKAGES: '{export}/.nuget-packages', DOTNET_ROLL_FORWARD: 'Major'}`; new test that `package-registries` contains `nuget.pkg.github.com` and `pkg-containers.githubusercontent.com` (extend or mirror test_package_registries_preset_covers_cargo_sparse_index 108-111).
- `tests/test_055_init.py`: new tests: `--solution`/`--frontend-dir` values reach the rendered pipeline with no prompt under `--yes`; explicit flag value wins over detection; `--yes` with zero candidates fails naming the flag; `--yes` with multiple candidates fails naming the flag. Existing test at 89-112 stays green unchanged.
- `tests/test_055_doctor.py`: FakeProbes gains stubs for `git_identity`, `copilot_token`, `extension_imports`, `run_fix` (defaulting to pass) so test_happy_path_exits_zero_with_no_output (80-87) stays green; test_json_shape (156-163) updated to `{'name','severity','ok','message','fix_text','fix_cmd','fix_safe'}`; new tests: an action check prints but exits 0; `--fix` prints `fixing: <cmd>` and runs only `fix_safe` commands; git-identity fix text contains the git config commands; copilot-token fix text contains `fabriek copilot-login`; a pipeline whose llm uses api_key_env emits no copilot-token finding (the gate); a pipeline whose named `llms:` profile uses the Copilot shape emits the finding; a missing extension ref with no file in extensions_dir emits the pipx-inject `fix_cmd` and the file-drop alternative in `fix_text`; a broken file-drop extension (file present in extensions_dir, import fails) emits no `fix_cmd` and `fix_safe = False`.
- `tests/test_055_templates.py`: new asserts that rendered dev and qa templates contain the produces sentence (never write the produces/report file; the engine files the final response).

## Verification plan

- Gate: `.venv/bin/python -m pytest tests/ -m "not docker and not integration" --ignore=tests/smoke`, plus the ASCII gate (`tests/test_repo_ascii.py` and the pre-commit em-dash hook).
- Probe 1: `fabriek init --profile dotnet-node --yes --solution src/App.sln --frontend-dir frontend` in a dotnet-shaped temp repo renders without any prompt; the scaffolded pipeline's dev/restore/test steps carry both env entries.
- Probe 2: `fabriek doctor` in a temp repo without git identity prints the git-identity action line and exits 0; `fabriek doctor --fix` prints `fixing: pipx inject fabriek ...` only when the extension check fails, and does not run any non-safe fix.
- Probe 3: `fabriek doctor --json` shows the new checks with `fix_cmd`/`fix_safe` fields; the preset expands `package-registries` to 14 hosts in a rendered egress policy.
- Probe 4: docs/install-for-agents.md contains the `## Get set up` section between `## Decide first` and `## API-key endpoint`. Docs prose has no unit tests; heading presence plus the ASCII gate is the proof Design 8 landed.

## Out of scope

- The ca_bundle/TLS-inspection engine design (its own open track; consumer gotcha 9)
- Plan 070 content (bundled seccomp profile, exec liveness, AE-SBX-019); this plan sequences after it but does not touch its files
- Consumer repo edits (dropping the consumer's per-step SSL_CERT_FILE and NUGET_PACKAGES workarounds is a consumer-side follow-up)
- The interactive setup wizard and the SDK channel/image matrix (rejected in the spec)
- The `__CARGO_DIR__` token (rust detection unchanged)

## Sequencing

Independent of plan 070: the two units touch disjoint files (070: engine/seccomp, engine/isolation.py, engine/agent_error_guide.*, tests/test_isolation.py, tests/test_agent_error_guide.py, tests/fixtures/seccomp/, docs/browser-sandbox.md; 071: engine/onboarding/*, engine/presets.py, docs/install-for-agents.md, tests/test_055_*.py) and have no semantic coupling, so both may run in parallel via fanout. Implemented in the fabriek repo under the repo's default user-driven mode (AGENTS.md): TDD red, green, refactor, no code written without the user's go-ahead. No tooling-path deliverables.

## Decisions (recorded ready)

1. The dotnet-node recipe's dev/restore/test steps gain `NUGET_PACKAGES: '{export}/.nuget-packages'` and `DOTNET_ROLL_FORWARD: Major`.
2. `package-registries` gains `nuget.pkg.github.com` and `pkg-containers.githubusercontent.com` (shared preset, per the user's approval of the recommendation).
3. dev.agent.md and qa.agent.md each gain one sentence: never write the produces/artifact file into the workspace; the engine files it from the final response.
4. `fabriek init` gains `--solution PATH` and `--frontend-dir PATH`; explicit values win over detection; `--yes` errors name the flag.
5. Doctor gains three `action`-severity checks (git-identity, copilot-token, extensions); `Check` gains `fix_cmd`/`fix_safe`; action severity prints but never changes the exit code. copilot-token is emitted when the default llm block or any named `llms:` profile uses the Copilot api_key_secret file shape; the extension check is shape-aware (the fix text names both install shapes, and a broken file-drop gets no automated fix).
6. `fabriek doctor --fix` runs only `fix_safe` fixes with a `fixing: <cmd>` preview; today only the extension check is fix-safe, and only for the pip-installed shape (broken file-drops print their repair guidance, no automated fix).
7. docs/install-for-agents.md gains a `## Get set up` doctor-first section with prose only for non-automatable decisions (private-feed auth; the consumer-side sync-agents workflow, described without a fabriek symbol); written after Designs 1-7 land.
8. Plan 071 implements the spec docs/superpowers/specs/2026-12-01-consumer-setup-story-design.md; exact values above are the settled values (no placeholders).

## Review findings (recorded ready)

Round 1, agent 1 (structure and coverage): no Critical, no Important. Three Minors: (1) Evidence used abbreviated paths (`recipes/dotnet-node.yaml`, `profiles/data/dotnet-node.yaml`) - Fixed: full paths now used throughout Evidence. (2) HostProbes described as "with 6 methods" - Fixed: 7 methods. (3) Design 8 (docs section) had no Verification-plan item - Fixed: Probe 4 added (heading presence between the two anchors plus the ASCII gate, since docs prose has no unit tests). Agent 1 confirmed every named file/type/member/line resolves, the Verified assumptions hold against the code, and the no-removals claim is correct (the `--yes` error-message rewrite is token-only by construction).

Round 1, agent 2 (assumptions and blind spots): one Critical, one Important, two Minors. Critical: "the run folder is read-only" (Design 3 + Evidence) is contradicted by the code - dev and qa steps mount the workspace rw (recipes/dotnet-node.yaml:45, :113); the correct rule is the engine-files-the-artifact mechanism (stages.py:145-148). Fixed: Design 3, Evidence, Decision 3, Tests, and Assumptions now state the engine-capture rule and never claim read-only mounts. Important: the copilot-token check was unconditional, so the default api_key_env pipeline would get a spurious "run fabriek copilot-login" finding. Fixed: the check is gated on the pipeline's llm block using the Copilot api_key_secret file shape, mirroring the llm-key check (checks.py:253-258), with a test for the ungated case. Minors: HostProbes method count and the truncated profile path, both already fixed from agent 1's round. Agent 2 confirmed the env/mount/`{export}` pairing, the cache merge, the preset tuple, and the doctor line refs all hold against the code.

Round 2, agent 1 (structure and coverage): no Critical, one Important, no Minor. Important: Design 2 understated the preset widening's surface - the python and rust recipes also consume `package-registries` (recipes/rust.yaml:42; python pinned at tests/test_055_recipes.py:46), so their restore steps gain the same two hosts. Fixed: Design 2 now names the full affected surface as the intended consequence of the shared-preset decision. Agent 1 verified all naming references resolve, the zero-hit grep scope claim, the no-removals claim, and per-design coverage.
Round 2, agent 2 (assumptions and blind spots): no Critical, one Important, two Minors. Important: the extension check's fix command (`pipx inject`) contradicted the file-drop mechanism the plan cites (config.py:657-663, registry.py:239-264) - the only fix-safe action would have run a command that does not repair a missing file-drop extension. Fixed: the check's fix text names both supported install shapes (pipx inject for pip-installed extensions, the file drop in extensions_dir for file-drop extensions), `fix_cmd` stays the pipx inject, and a test asserts a missing extension ref emits both. Minor 1: the sync-agents workflow pointer referenced nothing in the repo. Fixed: Design 8 and Decision 7 describe the workflow as consumer-side without pointing at a nonexistent fabriek symbol. Minor 2: the copilot-token gate read only the default llm block, missing named `llms:` profiles (config.py:668). Fixed: the gate covers the default block plus named profiles, with a test for the named-profile case. Agent 2 confirmed the engine-files-the-artifact mechanism, the rw mounts, the `{export}`/mount pairing, the LlmConfig gate fields, the preset count, and the doctor refs; no content left emptier than it started.

Round 3, agent 1 (structure and coverage): no Critical, no Important, no Minor. Every named file, type, member, and line resolves and matches its description; the removal claim holds (all changes additive, the `--yes` rewrite is token-path-only); the Design 2 widening is explicitly named as the shared-preset surface; all seven assumptions are Verified and each holds against the code; per-design coverage is complete.

Round 3, agent 2 (assumptions and blind spots): no Critical, no Important, one Minor. Minor: the extension `--fix` was shape-blind - `fix_cmd` unconditionally ran `pipx inject`, which cannot repair a broken file-drop extension and could install an unrelated PyPI package. Fixed: the check is now shape-aware (a file present in extensions_dir that fails to import prints repair guidance with no `fix_cmd` and `fix_safe = False`; the pip-installed shape keeps the pipx-inject `fix_cmd` with `fix_safe = True`), with a test for each shape. Agent 2 confirmed the engine-files-the-artifact mechanism, the rw mounts, both extension install shapes, the copilot gate across the default block and named `llms:` profiles, the env/mount pairing including the merge_profile cache path, and the doctor/checks refs; the preset count check (12 today, 14 after) matches Probe 3.
