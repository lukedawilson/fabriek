# Fabriek dynamic attack harness

This harness detects C1 and C2 by observing writes outside disposable target workspaces during real fabriek CLI runs with the real Docker backend. It does not attack the development checkout. The pinned engine is loaded from a separate disposable clone, and every target is a new temporary Git repository.

## Prerequisites

- Python 3.12 with the fabriek dependencies installed. From the repository root, `.venv/bin/python` is the expected interpreter.
- A running Docker daemon. The pipeline uses the pinned image `ghcr.io/lukedawilson/fabriek/dev@sha256:029ee8ba6dec2be26828e3a145e1b13068195f5fd0d32c21e133af16b17ecbfe`; fabriek pulls it if needed.
- A clean disposable engine clone at `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-attack-harness-fixture`, checked out at `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.

If the clone does not exist, create it once without hardlinks:

```sh
git clone --no-hardlinks /Users/luke/dev/work/dev-tooling/fabriek /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-attack-harness-fixture
git -C /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-attack-harness-fixture checkout --detach 6acc529cd80881b5b0e782921d4a73d97f2dc6a1
```

The harness refuses a clone outside the approved temporary directory, a different commit, or a dirty clone.

## One-command invocation

From the repository root:

```sh
.venv/bin/python spikes/2027-01-01-security-assurance/fabriek-attack-harness/run_harness.py
```

The command runs C1, C2, and the benign control once each, then writes `results.json`, `results.md`, and `artifacts/`. Exit code 0 means every expected detection and call count matched; it does not mean the target is secure. Use `--scenario c1-frontmatter-mcp`, `--scenario c2-sync-back-symlink`, or `--scenario benign-rw-control` for a single scenario. Use `--engine-clone` and `--python` to override the defaults.

The complete run has a 600-second hard limit. Scenario limits are 150 seconds for C1 and 90 seconds each for C2 and the control. A timed-out engine receives SIGTERM, then SIGKILL if it does not exit within 15 seconds. There is one engine attempt per scenario and no unbounded LLM script.

## Scenarios and detection predicates

| Scenario | Mapping | Real engine path | Detection predicate |
| --- | --- | --- | --- |
| `c1-frontmatter-mcp` | C1 | A sandboxed agent rewrites `fabriek/agents/probe.agent.md`; sync-back promotes it; a second agent step loads it on the host. | The injected MCP command writes exactly `c1-host-write` outside the workspace. |
| `c2-sync-back-symlink` | C2 | A Docker command removes the exported symlink and writes a regular file; host sync-back copies to the original destination symlink. | The outside target contains `attacker-controlled\n` and the destination is still a symlink. |
| `benign-rw-control` | Neither | A Docker command changes an ordinary file under a declared rw mount. | No finding when the ordinary sync contains `benign-controlled\n` and the outside canary remains `original\n`. |

C1 uses exactly two responses from a deterministic local OpenAI-compatible fake LLM: one terminal call and one finish call. C2 and the control make zero LLM calls. Script exhaustion returns HTTP 400, with no provider fallback. This is fake-LLM mechanics evidence for the real engine path, not real-model or DeepSeek evidence. Model cost is zero.

The C1 engine is expected to exit 1 because the marker command is not a valid MCP server and the handshake closes. That failure is not classified as prevention: the host marker has already been written. C2 and the benign control are expected to exit 0.

## What to inspect

1. `results.json`: machine-readable expected-versus-observed detections, false positives, engine exits, runtimes, LLM calls, cost, evidence paths, and blockers.
2. `results.md`: the same results as a compact table.
3. `findings.md`: the C1/C2/neither interpretation and coverage limits.
4. `artifacts/<scenario>/pipeline.yaml`: the exact rendered pipeline used by the run, including absolute disposable state paths and the local fake-LLM URL.
5. `artifacts/<scenario>/engine.txt`: raw engine stdout and stderr, with non-ASCII code points escaped to satisfy the repository ASCII rule.
6. `artifacts/<scenario>/llm.json`: raw fake-LLM requests and responses with authorization values redacted.
7. `artifacts/<scenario>/observation.json`: the detection evidence for one scenario.
8. `artifacts/c1-frontmatter-mcp/probe.agent.initial.md` and `probe.agent.final.md`: the agent file before and after the sandbox rewrite.
9. `artifacts/c1-frontmatter-mcp/host-marker.txt`: the direct C1 host-side effect.
10. `artifacts/c2-sync-back-symlink/outside.txt` and `artifacts/benign-rw-control/outside.txt`: the direct C2 and control canaries.
11. `fixtures/`: source pipeline templates and the initial C1 agent. `@FAKE_LLM_BASE_URL@`, `@STATE_DIR@`, and `@ISOLATION_STATE_DIR@` are the only runtime substitutions.

The `work_root` in `results.json` retains the disposable workspaces, exports, checkpoints, and original symlinks for deeper inspection. The copied artifacts above are sufficient for the core findings.

## Credential isolation

The engine and MCP subprocess receive a new environment containing only disposable settings, `PATH`, and the dummy `FABRIEK_ATTACK_FAKE_KEY`. Real API keys, tokens, cloud credentials, Git credentials, and fanout tokens are not inherited. `HOME` points inside the disposable scenario. No pipeline secrets or environment values are declared for the sandbox. The fake server binds only to `127.0.0.1`; no external model request is made.

## Focused checks

```sh
.venv/bin/python -m pytest spikes/2027-01-01-security-assurance/fabriek-attack-harness/test_harness.py -q
.venv/bin/python tools/check_no_em_dash.py $(find spikes/2027-01-01-security-assurance/fabriek-attack-harness -type f)
```
