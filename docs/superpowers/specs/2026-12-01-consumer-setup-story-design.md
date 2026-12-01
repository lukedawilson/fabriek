# Consumer Setup Story - Design

Date: 2026-12-01

Status: design validated through brainstorm; every section below was approved in conversation. Implementation follows plan 070 (seccomp superset and exec liveness) and goes through the writing-plans skill before any code.

## Problem

A consuming dotnet pipeline surfaced sixteen setup gotchas while getting a live run working. Eleven are gaps in fabriek itself; the rest are consumer-side configuration. The install story today points agents at docs and lets them hit each gap in turn. This design makes the default path work without manual fixes, and gives the doctor enough teeth to catch what remains, so a consuming agent runs `fabriek init`, then `fabriek doctor`, and everything else is either fixed automatically or printed as an exact command.

## Scope

Fabriek-side gotchas only: 1 (init fails on detected tokens), 2 (extension not importable), 5 (git identity unset), 8 (Copilot token stale), 13 (NuGet packages cache lost per step), 14 (GitHub Packages feed missing from the egress preset), 15 (produces file written into the read-only run folder), 16 (dotnet major mismatch).

Out of scope: 9 (TLS interception, its own open track), 11 (bundled seccomp profile, plan 070), and the consumer-side items 3, 4, 6, 10, 12 (documented only).

## Settled decisions

1. Direction: zero-fix default path AND guided setup; docs are a supporting layer, not the story.
2. Guided setup: actionable non-interactive doctor output plus a `--fix` flag limited to clearly safe reversible fixes, preview printed first.
3. `--fix` safety boundary: `--fix` runs only clearly safe reversible fixes (today: the extension inject). Everything else prints the exact command for the user.
4. .NET major handling: ship `DOTNET_ROLL_FORWARD` as a default in the dotnet-node recipe.
5. A2 (egress preset): add both missing hosts to the shared `package-registries` preset.
6. C (docs): one thin doc update, no separate playbook; the doctor is the source of truth for checkable failures.

## Workstream A: scaffold correctness

**A1 - NuGet packages cache (gotcha 13).** `recipes/dotnet-node.yaml` declares no `caches:` key and no `NUGET_PACKAGES` env, so restore writes to `$HOME/.nuget/packages` (tmpfs, lost per step). Fix: the recipe's dev/restore/test steps get `NUGET_PACKAGES` in their env and the `.nuget-packages` cache mount. The profile already declares the cache; the `{export}` substitution already exists in `resolve_sandbox_env`. Exact path shape settled at plan time, expected `'{export}/.nuget-packages'`.

**A2 - egress preset (gotcha 14).** `package-registries` (src/fabriek/engine/presets.py:17-32) lacks `nuget.pkg.github.com` and `pkg-containers.githubusercontent.com`. Fix: add both hosts to the shared preset. Deny-by-default still applies to steps that do not use the preset. Exact host list settled at plan time. Rejected alternative: a dotnet-specific preset (more conservative, but the shared preset already carries the other GitHub-owned hosts and the split adds a preset name for little benefit).

**A3 - produces guidance (gotcha 15).** The dev and qa agent templates gain one sentence: the engine files `produces:` artifacts from the agent's final message (stages.py:145-148), so the agent must never write them itself. The workspace mounts rw for dev and qa, so the rule is about the engine's capture, not mount permissions. Wording settled at plan time.

**A4 - roll-forward (gotcha 16).** The dotnet-node recipe's dotnet steps get `DOTNET_ROLL_FORWARD: 'Major'` so net9.0 assemblies run on the image's 10.0 runtime. Exact value settled at plan time. Rejected alternatives: a parameterized SDK channel/image matrix (heavy), document-only guidance (does not fix the default path).

**A5 - init tokens (gotcha 1).** `fabriek init` fails non-interactively when a DETECTED token has zero or multiple candidates: `--yes` raises InitError and without `--yes` it calls `input()`. Fix: flags mirroring DETECTED_SOURCES (`--solution`, `--frontend-dir`) that feed `_answers` directly, bypassing `_prompt`/`_prompt_choice`; under `--yes` with zero or multiple candidates, fail with a message naming the flag instead of "cannot answer this question". Flag shape settled at plan time.

**A6 - extension story (gotcha 2).** fabriek extensions come in two shapes: pip-installed modules (the consumer's gotcha-2 failure: pipx isolates the venv, so `pipx inject fabriek <extension>` is the repair) and `module:Class` file drops in `~/.fabriek/extensions`. The doctor check in B2 detects a missing extension, distinguishes the shape, and prints the matching repair; `--fix` runs the pipx inject for the pip shape (safe and reversible), never for a broken file-drop. Docs carry one line in the get-set-up section.

## Workstream B: guided setup

**B1 - output model.** Doctor output gains an action layer: every finding prints exactly one actionable line (the exact command or a doc pointer), non-interactive, suitable for an agent to execute or report. New ACTION severity alongside the existing pass/warn checks.

**B2 - new checks.**
- Git identity (gotcha 5): check `git config user.name` / `user.email` (repo, then global). Missing: print the exact `git config --global user.name "..."` / `user.email "..."` commands. Not a `--fix` (touching identity defaults is not clearly safe).
- Copilot token (gotcha 8): read `~/.fabriek/auth/copilot.json`; expired or absent: print `fabriek copilot-login` to refresh. Emitted only when the default llm block or a named `llms:` profile uses the Copilot credential file (api_key_secret with key `~/.fabriek/auth/copilot.json`); the init-default api_key_env pipeline and Claude pipelines never see it. Not a `--fix` (interactive, and credentials are the user's to manage).
- Extension presence (gotcha 2): check the pipeline's configured extension imports cleanly, and which shape it is. Missing and not a file-drop: print both repair commands (`pipx inject fabriek <extension>` for a pip-installed extension, or place `<extension>.py` in `~/.fabriek/extensions` for a file drop); `--fix` runs the pipx inject. A file-drop that exists but fails to import: print the file path and repair guidance; no automated fix (not fix-safe). This is the only fix-safe check.

**B3 - `--fix`.** Runs only the clearly safe reversible fixes (today: the extension inject). Preview printed first (the exact command), then executed; every other finding prints its command for the user. Each check declares whether it has a safe fix, so the set is explicit in code, not implicit in the flag.

## Workstream C: docs

**C - one thin doc update.** No new playbook. `install-for-agents.md` gains a "get set up" section that is a pointer, not a guide: run `fabriek doctor`, every finding prints the exact fix, `fabriek doctor --fix` applies the safe ones. The only prose the doc carries is what no check can automate: the consumer-side decisions (private-feed auth: NuGet.config PAT + SSO; the consumer-side sync-agents script that converts their .github/agents definitions into the loop's agents dir, described without naming a fabriek symbol since none exists). Everything checkable stays in the doctor; the doc routes to it. Written after A and B land (the doc describes fixed behavior, not future state).

## Sequencing

One spec, three workstreams, implemented in the fabriek repo. Implementation follows plan 070 (which is validated and awaiting go-ahead). TDD red, green, refactor per repo rules. The writing-plans skill produces the implementation plan, with the exact values settled there.

## Out of scope

- ca_bundle / TLS interception engine design (its own open track)
- plan 070 content (bundled seccomp profile, exec liveness, AE-SBX-019)
- consumer repo edits
- an interactive setup wizard (consuming agents cannot click through it)
- a parameterized SDK channel/image matrix

## Open questions

None. Exact values (NUGET_PACKAGES path, DOTNET_ROLL_FORWARD value, feed host list, init flag names, produces wording, doctor output details) are deferred to the implementation plan by design.
