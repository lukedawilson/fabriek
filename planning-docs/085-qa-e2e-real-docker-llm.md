# Real Docker and LLM QA end-to-end run - Plan

> **Status: APPROVED**

**Goal:** Turn `qa-e2e.sh` and its pytest coverage into a real end-to-end test: both fanout modes build committed repositories with two LLM-backed agent stages that execute in Docker, run the live parent and child pages, and are asserted over HTTP and process output rather than only through dry-run workspace inspection.

**Size:** Medium. The Bash driver, one pytest module, and one docs section change. No engine, fanout, graph, sandbox, or page code changes.

**Tech stack:** Bash 3.2-compatible driver, Python 3.12 pytest with `urllib` and `subprocess`, the existing Docker sandbox, and the DeepSeek OpenAI-compatible endpoint already used by `fabriek/pipeline.yaml`.

## Evidence

The current script and tests do not exercise execution:

- `qa-e2e.sh:190-209` generates command steps only. The header at `:19` says "Both modes use command steps only, so they need Docker but no API key." The pipeline uses a dummy `QA_E2E_UNUSED` key at `:153` and `:196`, and the commands at `:200-206` only write a file, sleep, and assert it.
- `qa-e2e.sh:275` runs the parent in the foreground. In a real page-active run the parent prints `Fanout:` and `Analytics:` URLs, then keeps the children and HTTP servers alive until ctrl+c (`src/fabriek/engine/fanout.py:917-923` and `:1222`; `src/fabriek/engine/repo_fanout.py:735-748`). No test currently reads those URLs.
- `tests/test_qa_e2e.py` always prepends `--dry-run` in `_run`, so every test stops after the dry-run plan. Its docstring says the full run needs Docker. No test asserts HTTP pages, history records, child graph availability, cleanup, or LLM execution.
- The fixture-based full pipeline tests (for example `tests/test_e2e_fixtures.py` and `tests/test_graph.py`) monkeypatch `Runtime.run_agent` and `startup_sandbox`; none is a real Docker or LLM run.
- The single-run dry-run path validates agent files: `src/fabriek/engine/dryrun.py:30-48` loads every referenced agent and checks the verdict tool contract. The fanout dry-run paths do not call it: they only render plans (`src/fabriek/engine/fanout.py:1068-1080`, `src/fabriek/engine/repo_fanout.py:558-582`). The dry-run tests must therefore validate the generated agent files directly.
- Agent stages make a real LLM call. `Runtime.run_agent` builds an SDK `Conversation` (`src/fabriek/engine/stages.py:216`), and the default LLM is built eagerly before the run (`src/fabriek/engine/graph.py:264`; profile LLMs at `:246-252`). The completion check rejects only a conversation with zero `ActionEvent`s (`src/fabriek/engine/completion.py:11-39`); the SDK's `FinishAction` is itself an `ActionEvent`, so a stage can pass with `finish` alone. The test therefore cannot treat `VERDICT: PASS` or completion as proof that a Docker terminal command ran. It proves the terminal path with a per-repo random token that the write agent writes and the verify agent's context does not contain; learning it requires a terminal read inside the sandbox, and the verify agent echoes the token into the captured `verification.md`, where the test asserts it. The cross-repo test also reads exactly two worktree `artifact.txt` files, one per repo, before the default cleanup removes them, so the write terminal and the verify terminal are proven independently.
- The pipeline dogfood values are already proven in this repository: `fabriek/pipeline.yaml:17-20` uses `openai/deepseek-flash`, `https://api.deepseek.com`, and `OPENAI_API_KEY`, and the `llms.flash` profile sets `reasoning_effort: medium` at `:34-39`.
- Docker is started once per pipeline run before stages execute (`src/fabriek/engine/graph.py:236`), and agent terminal commands run against the Docker export (`src/fabriek/engine/stages.py:337-360`). LLM traffic is host-side, so `network: false` does not block it.
- Both parent implementations print the landing and analytics URLs before execution and retain the children until interrupted (`src/fabriek/engine/fanout.py:1096-1110`, `src/fabriek/engine/repo_fanout.py:712-735`). `FanoutProgress.finish` sets `state` to `finished` before the keep-alive, so the snapshot is stable while the child URLs still work.
- Page markers are present in `src/fabriek/viz/page.py`: the child graph page has `id="pipeline-panel"`, the fanout landing page has `id="fanout-root"` and `Live entries`, and the analytics page has `id="runs-root"`. The JSON routes are `/fanout/<id>/data`, `/history/data`, and `/stats/data` (`src/fabriek/viz/server.py:451-523`).
- `RunRecord` is built one per checkpoint thread (`src/fabriek/reporting/sources.py:699-777`), so a two-entry fanout produces two history records, one per child run. `record_summary` exposes `fanout`, `repo`, `source`, `status`, and `run_id` (`src/fabriek/viz/runs_view.py:126-143`).
- Default fanout state is `~/.fabriek/runs/<hash of absolute pipeline path>` (`src/fabriek/core/config.py:969-976`). History discovers that root (`src/fabriek/reporting/sources.py:55-85`). `FABRIEK_RUNS_ROOT` only changes discovery, not where runs are written. The script never sets it, but an inherited value would point the parent's history server at a different root, so the script must unset it. The real tests set it to a bogus path in the child environment and still assert two history records, which proves the script cleared it.
- The engine never removes worktrees or branches after a run. Cleanup is the script's job: the current trap at `qa-e2e.sh:116-126` removes the whole workspace unless `--keep` or `--dry-run` is set.
- Two fanout entries make both parent paths call `start_fanout_browser` to open the landing page (the automatic-open branch is only for a single entry, and it opens child tabs rather than the parent page). Setting `BROWSER=true` makes `webbrowser.get()` return `GenericBrowser` in the local venv, so tests can suppress the window.
- `OPENAI_API_KEY` is present in the local environment, but `.github/workflows/ci.yml` has no LLM key. The real tests must skip with an explicit reason in CI, while the dry-run tests must keep running in the normal non-Docker job.

## Files

**Create:**

- `planning-docs/085-qa-e2e-real-docker-llm.md` (this plan).

**Modify:**

- `qa-e2e.sh` (ordinary tracked driver at the repository root; it is not a tooling path, so the host-boundary commit exclusion does not apply and the loop commits it with the rest of the unit).
  - Header comments at `:3-32`: describe LLM-backed agent stages, Docker plus `OPENAI_API_KEY` for real runs, and dry-run as the no-key alternative. Keep `usage()`'s `sed -n '2,32p'` range aligned with the header if the line count changes.
  - Environment block at `:149-158`: remove `QA_E2E_UNUSED`; add `FABRIEK_RUNS_ROOT` to the unsets so an inherited value cannot point the history server at a different root; keep `PYTHONPATH`, `OPENHANDS_SUPPRESS_BANNER`, and the fanout protocol unsets.
  - Preflight at `:160-175`: after the import check and before Docker checks, require a non-empty `OPENAI_API_KEY` for real runs and exit 2 with a message naming the variable and `--dry-run`.
  - `write_repo` at `:177-230`: create `$repo/fabriek/agents/` and write `write.agent.md` and `verify.agent.md` there; replace the command pipeline with the two agent stages; generate a per-repo token and embed it only in the write agent body; keep the per-repo plan docs and git commit. `agents_dir: agents` is resolved relative to the pipeline file's directory (`fabriek/pipeline.yaml`), so the files must sit beside the pipeline, not in a repository-root `agents/` directory.
  - In-repo branch at `:232-242`: add `--worktree-root "$WORK/worktrees"`; print `Worktrees:`.
  - Cross-repo branch at `:243-269`: add `--worktree-root "$WORK/worktrees"`; print `Worktrees:`.
  - Keep `--port 0` pass-through, `--keep`, `--dry-run`, `--workdir`, `QA_E2E_WORKDIR`, and `QA_E2E_SECONDS` behavior.
- `tests/test_qa_e2e.py`.
  - Keep and rewrite the dry-run tests for agent stages.
  - Add a fast no-key real-mode failure test.
  - Add two real Docker plus LLM tests, one per fanout mode, with the HTTP, history, stream, and cleanup assertions below.
- `docs/development.md` (developer-facing, not public product docs).
  - Add a short "Real end-to-end run" paragraph near the existing Docker test guidance: `./qa-e2e.sh` needs a running Docker daemon and `OPENAI_API_KEY`; `./qa-e2e.sh --dry-run` builds the workspace and prints the plan without Docker or a key; `--in-repo` selects the in-repo mode, and the default is cross-repo. State that the pytest dry-run tests, not the script's fanout dry-run, validate the generated agent files.

**Delete:** none.

**Read (context only):**

- `fabriek/pipeline.yaml:17-39` (the dogfood LLM block and the `llms.flash` profile's `reasoning_effort`).
- `fabriek/sdk_agents/dev.agent.md` and `fabriek/sdk_agents/qa.agent.md` (agent frontmatter and tools style).
- `src/fabriek/engine/stages.py:143-360` (agent sandbox terminal and mount resolution).
- `src/fabriek/engine/completion.py:27-39` (`NO_ACTIONS`).
- `src/fabriek/engine/dryrun.py:30-48` (agent validation in the single-run dry-run path; fanout dry-run does not call it).
- `src/fabriek/viz/page.py` (page markers used by assertions).
- `tests/test_isolation_integration.py:1-80` (Docker skip helper style).

## Design

### 1. Keep the two stages, but make both agent stages

The demo still has exactly two stages, `write` then `verify`, with success propagation unchanged. Both are `agent:` stages so each exercises a real LLM conversation and the real Docker terminal:

```yaml
name: qa-e2e-$name
max_attempts: 1
deps_policy: open
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: OPENAI_API_KEY
  reasoning_effort: medium
agents_dir: agents
steps:
  - name: write
    agent: write
    max_iterations: 8
    terminal_timeout: $((STEP_SECONDS + 120))
    mounts: [{path: ".", mode: rw}]
    on_pass: verify
  - name: verify
    agent: verify
    max_iterations: 8
    terminal_timeout: $((STEP_SECONDS + 120))
    artifact: verification.md
    verdicts: {pass: PASS, fail: FAIL}
    mounts: [{path: ".", mode: ro}]
    on_pass: success
    on_fail: failure
```

`on_fail: failure` is required because the only terminal targets are `success` and `failure` (`src/fabriek/core/config.py:18`). `artifact` and `verdicts` are required together (`config.py:616-618`). The artifact is written under the run state directory, not into the mounted workspace (`src/fabriek/engine/outputs.py:36-49`), so it does not disturb `artifact.txt`. The verify step deliberately omits `produces`, since its real product is the verdict plus the captured final response.

Rejected: keep a command step and add an LLM call elsewhere (the user asked for at least one LLM call per stage, and a command stage would not prove the agent path); use one agent stage that writes and verifies (the user said the defined stages are fine, and two stages exercise the read-only mount and the verdict tool); use `produces` on verify (would overwrite a file the agent did not write and conflates final response capture with the verdict).

### 2. Generate agent files instead of `custom_prompt`

`StepConfig.custom_prompt` is path-shaped when the value contains `/`, `\`, or any non-empty suffix (`src/fabriek/core/config.py:947-950`). A prompt mentioning `artifact.txt` can therefore be mistaken for a file path. Generate two committed agent files per repository, beside the pipeline, and keep the full instructions in their bodies:

- `$repo/fabriek/agents/write.agent.md`
- `$repo/fabriek/agents/verify.agent.md`

`agents_dir: agents` resolves relative to the pipeline file's directory (`src/fabriek/engine/dryrun.py:169` and `src/fabriek/engine/graph.py:266`), so the files must not be written to `$repo/agents/`. The current `write_repo` creates `$repo/agents`; that directory is replaced by `$repo/fabriek/agents`.

`fabriek/agents/write.agent.md`:

```markdown
---
name: write
tools: [terminal]
---

You are the write stage of a disposable QA demo.

Use the terminal exactly once to run this command:

python -c "import pathlib, time; time.sleep(<STEP_SECONDS>); pathlib.Path('artifact.txt').write_text('<TOKEN>')"

Then finish with one short sentence confirming that artifact.txt was written.
```

`<TOKEN>` is generated per repository by the script, for example `qa-e2e-<name>-<epoch>-<random><random>`. It appears only in the write agent body. It is not in the verify agent body, the pipeline, or the plan document. A verify run that follows its instructions reads `artifact.txt` to echo it; a verify run could also read the committed `write.agent.md` through the sandbox terminal, so the token in `verification.md` proves a Docker terminal read, not specifically the artifact read. The tests assert exactly two worktree `artifact.txt` files on disk as well, so the write terminal is proven independently and the verify terminal is proven by the token.

`fabriek/agents/verify.agent.md`:

```markdown
---
name: verify
tools: [terminal, record_verdict]
---

You are the verify stage of a disposable QA demo.

Use the terminal exactly once to run this command:

python -c "import pathlib, time; time.sleep(<STEP_SECONDS>); print(pathlib.Path('artifact.txt').read_text())"

If the command prints a non-empty value, call record_verdict with PASS. If the
file is missing, empty, or the command fails, call record_verdict with FAIL.
Then finish with one short sentence that includes the exact text the command
printed.
```

The body is the system prompt suffix; `FinishTool` and `ThinkTool` are added by the SDK. The `tools:` list is the exact allowlist (`src/fabriek/engine/agents.py:70`), so `record_verdict` must be listed on verify. The write stage intentionally has no `record_verdict`; its success is proven by the worktree artifact token. Completion cannot prove a terminal call because `FinishAction` counts as an action (`src/fabriek/engine/completion.py:19-24`); the token in `verification.md` proves the verify stage performed a Docker terminal read, while the worktree artifact proves the write stage did.

Rejected: a shared `agents/` directory at the repository root (it would not be beside the pipeline, and `agents_dir` resolves relative to the pipeline file); a prompt file referenced by path (adds a second generated file without removing the path-detection problem); `custom_prompt` (the path heuristic is input-shape dependent and would make the demo fail on an innocuous wording change).

### 3. Require a real key for real runs, not for dry-run

After the import check, add:

```bash
if [[ "$DRY_RUN" -eq 0 && -z "${OPENAI_API_KEY:-}" ]]; then
  echo "OPENAI_API_KEY is required for a real run." >&2
  echo "Export a key for openai/deepseek-flash, or use --dry-run to build the workspace and print the plan without Docker or LLM." >&2
  exit 2
fi
```

The key check runs before the Docker checks so the fast failure test does not need a Docker daemon. Dry-run builds no LLM and needs no key. The fanout dry-run paths only render plans, so they do not validate the generated agent files; the dry-run tests call `_validate_agents(cfg, pipeline.parent / cfg.agents_dir)` directly, which checks file existence and the `record_verdict` contract. The dummy `QA_E2E_UNUSED` export disappears entirely.

The same environment block adds `FABRIEK_RUNS_ROOT` to the `unset` line. The variable changes only where history discovery looks (`src/fabriek/reporting/sources.py:55-70`), while run state is always written under `~/.fabriek/runs` (`src/fabriek/core/config.py:969-976`). Without the unset, a developer shell that exports `FABRIEK_RUNS_ROOT` would run pipelines into one root and serve the analytics page from another, so the real run would pass its stages and show an empty history page.

Rejected: silently skip the LLM call when the key is missing (the repo forbids silent fallbacks and the test would stop being end-to-end); reuse a separate `QA_E2E_API_KEY` (the pipeline already dogfoods `OPENAI_API_KEY` against the DeepSeek base URL; a second name adds setup without changing behavior).

### 4. Put worktrees under the workspace and let the existing trap own them

Add `--worktree-root "$WORK/worktrees"` to both `fanout_args` arrays. The in-repo parser accepts it (`src/fabriek/engine/fanout.py:1125`); the cross-repo parser accepts it (`src/fabriek/engine/repo_fanout.py:595`) and forwards it to each child (`:261-266`). The default root is each repository's parent (`$WORK/repos` cross-repo, `$WORK` in-repo), so it is already inside `$WORK`. An explicit root gives both modes one predictable location and makes the in-repo `--keep` assertion a simple `$WORK/worktrees/*` check.

Print `Worktrees: $WORK/worktrees` beside the other path lines. The engine never removes worktrees, so the existing EXIT trap remains the only cleanup: default real runs delete `$WORK` (worktrees included), and `--keep` preserves them for inspection.

Rejected: rely on the default worktree root (it is already inside `$WORK`, but the paths differ by mode and the `--keep` test cannot assert a single stable directory); add engine cleanup (out of scope and would change fanout behavior for every user); remove worktrees in a second trap (duplicates lifecycle logic and risks deleting a user's pre-existing worktrees).

### 5. Keep `QA_E2E_SECONDS` as a per-run pacing budget split across stages

The existing `DEMO_SECONDS` validation and `STEP_SECONDS=DEMO_SECONDS/2` stay. The generated agent bodies embed `time.sleep(<STEP_SECONDS>)` in the Python one-liner, so the default 180 seconds gives 90 seconds of pacing in each stage, and `QA_E2E_SECONDS=20` gives 10 seconds. The `terminal_timeout` is `STEP_SECONDS + 120`, so the sleep cannot trip the timeout at any allowed duration. This preserves the timing coverage the current sleep-based tests had, while the LLM call is the real work being timed.

Rejected: remove the sleep entirely (the demo would finish so fast that a human cannot see the live pages, and the step-timing coverage would disappear); add a command step just to sleep (adds a stage the user did not ask for).

### 6. Real-run pytest harness: tail the log, parse the URLs, interrupt the Python child

The tests must control a page-active parent that never exits on its own. Add a helper that starts the shell script with `subprocess.Popen`:

- `stdout=<log file>`, `stderr=subprocess.STDOUT`, `cwd=REPO_ROOT`, `start_new_session=True`.
- `PYTHON=sys.executable`, `QA_E2E_WORKDIR=<tmp_path>/workspace`, `QA_E2E_SECONDS=20`, `BROWSER=true`, `PYTHONUNBUFFERED=1`, `OPENHANDS_SUPPRESS_BANNER=1`.
- Inherit `OPENAI_API_KEY`; remove `FABRIEK_FANOUT_TOKEN`, `FABRIEK_FANOUT_PARENT_TOKEN`, and `FABRIEK_FANOUT_RUNS` from the child environment.
- Set `FABRIEK_RUNS_ROOT=<tmp_path>/bogus-runs-root` rather than removing it. The script unsets it, so the parent history server must still find the two records in the default run root. If the script omitted the unset, the history assertions would fail against the bogus root.
- Pass `--port 0` so the parent binds an ephemeral port and prints the actual URL.

`PYTHONUNBUFFERED=1` is required because both parents print the `Fanout:` and `Analytics:` lines with plain `print` (`src/fabriek/engine/fanout.py:1100`, `src/fabriek/engine/repo_fanout.py:718`); without it a redirected log is block-buffered and the test cannot learn the URLs while the process is alive.

Helper behavior:

1. Poll the log file for `QA_E2E workspace: (\S+)`, `Worktrees: (\S+)`, `Fanout: (http://\S+)`, and `Analytics: (http://\S+)` with a deadline. Derive `<base>` and `<fanout_id>` from the fanout URL path. Assert the `Worktrees:` value is `<workspace>/worktrees` as a script contract. Do not treat that line as proof that `--worktree-root` reached the engine: the script prints it itself. The real proof is the exactly-two worktree artifact paths under `<workspace>/worktrees` (step 8), plus the dry-run `worktree-root:` line.
2. Read the generated `write.agent.md` file for each repository and extract `<TOKEN>` from the `write_text('<TOKEN>')` call. Assert the token starts with `qa-e2e-` and that the matching `verify.agent.md` does not contain it. Cross-repo reads `<workspace>/repos/alpha/fabriek/agents/write.agent.md` and the beta equivalent; in-repo reads `<workspace>/repo/fabriek/agents/write.agent.md`.
3. Poll `GET <base>/fanout/<fanout_id>/data` until every row has a non-empty `live` URL, then GET each live URL and assert the response contains `id="pipeline-panel"`.
4. Poll the same snapshot until `state == "finished"`. Assert `summary.runs == 2`, `summary.passed == 2`, `summary.failed == 0`, exactly two rows, every row `state == "passed"` (the snapshot lowercases row states at `src/fabriek/engine/fanout_progress.py:194-201`), and every row has a `live` URL.
5. Assert `GET <base>/fanout/<fanout_id>` contains `id="fanout-root"` and `Live entries`.
6. Assert `GET <base>/history?fanout=<fanout_id>` contains `id="runs-root"`; assert `GET <base>/history/data?fanout=<fanout_id>` returns two records, each with `fanout == <fanout_id>` and `status == "success"`.
7. For each history record, read `Path(record["run_dir"]) / "verification.md"` and assert it contains the token for that record's repo. Cross-repo maps `record["repo"]` to `alpha` or `beta`; in-repo has one repo token and applies it to both records. `RunRecord` exposes `run_dir` as the run state directory (`src/fabriek/viz/runs_view.py:126-143`), and captured artifacts are written under that directory (`src/fabriek/engine/outputs.py:36-49`).
8. Before interrupting the parent, read `<workspace>/worktrees/*/artifact.txt`. Default cleanup has not run yet, so the cross-repo worktrees are still present. Assert there are exactly two files, one per repo, each path is under `<workspace>/worktrees`, and each file's contents equal the token embedded in that repo's `write.agent.md`. An empty glob must fail. This is the write-terminal proof and the real proof that `--worktree-root` reached the engine, independently of the verify echo.
9. Assert `GET <base>/stats/data` returns 200.
10. Poll the log for `Fanout finished: press ctrl+c to exit`, then send `SIGINT` to the Python child, not to the shell. Find it with `pgrep -P <shell pid>` (the script invokes `$PYTHON -m fabriek` as its foreground child). If no child is found, fail with the shell pid and the log tail rather than signalling the process group: a group SIGINT also hits the shell and yields a negative return code, which is not the exit-0 path this test proves. Wait up to 120 seconds and assert the script exits 0.
11. Read the log and assert the fanout stream prefix appears for every child. Cross-repo expects `[alpha]` and `[beta]`; in-repo expects `[demo]` and `[demo-two]`. Assert `Running write agent...`, `Running verify agent...`, and `VERDICT: PASS` are present for both children. `Running {step.agent} agent...` is printed before the conversation starts (`src/fabriek/engine/stages.py:815`), so it only proves the stage was entered. The structural proof of real Docker terminal execution is the exactly-two worktree `artifact.txt` files, one per repo (write terminal), plus the token in `verification.md` (verify terminal): a verify run that follows its instructions echoes the token only after a terminal read inside the sandbox. `VERDICT: PASS`, the `passed` snapshot rows, and the `success` history records are corroborating evidence.

The tests must always clean up in a `finally` block: kill the process group if it is still running, then remove the kept workspace when the test itself passed.

Rejected: run the parent with `--no-viz` (no landing page, no child live URLs, and the keep-alive prompt never appears); use `proc.terminate()` (SIGTERM may not run the parent's `finally` and would not prove the ctrl+c path); wait for the process to exit naturally (it never does while the page is active); send SIGINT to the shell (the trap path is about the parent, and the shell would be interrupted before cleanup).

### 7. One real test per mode, with the cleanup behavior split intentionally

`test_real_cross_repo_fanout_runs_docker_and_llm` runs the default cross-repo mode with no `--keep`. It asserts the two-repo landing page, both child graph pages, the two history records, the stream prefixes, the logged `Worktrees:` value equal to `<workspace>/worktrees` as a script contract, and that the `QA_E2E workspace:` directory no longer exists after exit. It also asserts each record's `verification.md` contains the token for that repo, and reads exactly two worktree `artifact.txt` files before interrupting the parent, one per repo, each under `<workspace>/worktrees` with that repo's token, while the default cleanup has not run. This is the cleanup proof for the workspace and worktrees, the real cross-repo worktree-root proof via the artifact paths, and the Docker terminal proof even though the workspace is deleted after exit. Run state is written under `~/.fabriek/runs` (`src/fabriek/core/config.py:969-976`), which the script does not remove; under pytest the `HOME` fixture (`tests/conftest.py:231-244`) makes that temporary. A failed run also loses `$WORK` because the script's trap removes it unless `--keep`; the pytest log in `tmp_path` remains for diagnosis.

`test_real_in_repo_fanout_runs_docker_and_llm` runs `--in-repo --keep`. It asserts the two-entry landing page, both child graph pages, the two history records, the stream prefixes, `Workspace kept:`, exactly two `$WORK/worktrees/*/artifact.txt` files whose contents equal the one in-repo token, and each record's `verification.md` containing that token. This is the worktree proof plus the second mode's Docker terminal proof. The test removes the kept workspace itself after the assertions so pytest temp cleanup is not left with a large tree.

Both tests are marked `@pytest.mark.docker` and `@pytest.mark.timeout(1800)`. They use a shared fixture that collects missing prerequisites and skips with one explicit message naming every missing item: the Docker CLI or daemon, and a non-empty `OPENAI_API_KEY`. Checking the key independently of Docker means a machine with neither reports both, and the key-reason verification below cannot be masked by fixture order. The module docstring states that these two tests require Docker plus a key, that CI skips them because it has no key, and that the dry-run tests run everywhere.

Do not put `pytestmark = pytest.mark.docker` at module level: the dry-run tests must remain in the normal `-m "not docker"` CI job.

Rejected: one test looping over both modes (a failure in the first mode hides the second and the cleanup assertions differ); use `--keep` for both (loses the default cleanup assertion); mark the whole module Docker (removes dry-run coverage from CI); use the `FakeSandbox` or `FakeAgents` fixtures (the point is a real Docker and LLM run).

### 8. Update the dry-run tests to the agent shape

The dry-run tests keep their CLI coverage but assert the new contract:

- Both steps have `agent == "write"` and `agent == "verify"`; `step.command` is absent.
- `fabriek/agents/write.agent.md` and `fabriek/agents/verify.agent.md` (relative to each generated repository root) exist and are tracked by `git ls-files`.
- The write agent contains a `write_text('<TOKEN>')` call whose token starts with `qa-e2e-`; the verify agent does not contain that token. This is the dry-run check that the structural terminal proof is wired.
- The dry-run test calls `dryrun._validate_agents(cfg, pipeline_path.parent / cfg.agents_dir)` on each generated pipeline, because the fanout dry-run paths do not validate agents. This catches a wrong `agents_dir`, a missing file, and a missing `record_verdict`.
- `llm.model == "openai/deepseek-flash"`, `llm.base_url == "https://api.deepseek.com"`, `llm.api_key_env == "OPENAI_API_KEY"`, `llm.reasoning_effort == "medium"`.
- Write mounts are `rw` and verify mounts are `ro`.
- Verify has `artifact == "verification.md"`, `verdicts.pass_ == "PASS"`, `verdicts.fail == "FAIL"`, `on_pass == "success"`, `on_fail == "failure"`.
- Default duration is `time.sleep(90)` in both agent files; `QA_E2E_SECONDS=600` gives `time.sleep(300)`.
- Both modes' dry-run output names `worktree-root: <workspace>/worktrees`, so the flag is covered without Docker; the cross-repo real test asserts the logged `Worktrees:` line as a script contract and the worktree artifact paths as the engine proof.
- One dry-run test runs with `OPENAI_API_KEY` removed and still succeeds, proving dry-run needs no key.
- One fast non-dry-run test runs with `OPENAI_API_KEY` removed, asserts exit 2 and a stderr message naming `OPENAI_API_KEY`, and does not require Docker.

The existing relative `PYTHON`, bare `python3`, relative `--workdir`, relative `QA_E2E_WORKDIR`, `--keep`, and non-positive duration tests stay, with their command assertions replaced by agent-file assertions.

Rejected: delete the dry-run tests and rely only on the real tests (real tests are skipped in CI and need external credentials); keep the old `step.command` assertions (the generated config no longer has command steps).

### 9. Document the prerequisites

In `docs/development.md`, add one short section near the Docker test instructions:

- `./qa-e2e.sh` needs a running Docker daemon and `OPENAI_API_KEY`; it runs the cross-repo fanout by default.
- `./qa-e2e.sh --in-repo` runs the in-repo fanout.
- `./qa-e2e.sh --dry-run` builds the workspace and prints the plan without Docker or a key; the pytest dry-run tests, not the script's fanout dry-run, validate the generated agent files.
- `QA_E2E_SECONDS` is the total pacing budget, split evenly across the two stages; `--keep` preserves the workspace and worktrees.
- The script clears `FABRIEK_RUNS_ROOT` so the analytics page reads the same default run root the pipelines write to.

No history of the previous mechanical demo and no planning-doc IDs in this developer-facing text.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: grep for every removed symbol, test assertion, and doc claim. This list is a floor, not the set.

- `qa-e2e.sh:19` and `:150-153`: the "no LLM" and "no API key" comments and the `QA_E2E_UNUSED` export.
- `qa-e2e.sh:182`: the repository-root `agents` directory; it moves to `$repo/fabriek/agents` because `agents_dir` resolves relative to the pipeline file.
- `qa-e2e.sh:194-196`: the dummy LLM model and `api_key_env`.
- `qa-e2e.sh:198-209`: the two command-step definitions and their inline Python commands.
- `tests/test_qa_e2e.py`: every assertion on `step.command` and on command-step `time.sleep(...)` strings in the generated pipeline; the timing assertions are replaced by agent-file reads. Also the module docstring sentence claiming only the dry-run workspace builder is exercised.
- Any `QA_E2E_UNUSED` reference outside `qa-e2e.sh` (grep the whole tree, including docs and planning docs; this plan is the only planning-doc reference).

## Assumptions

- Verified: both fanout modes print `Fanout:` and `Analytics:` before execution and keep the parent alive until SIGINT - checked at `src/fabriek/engine/fanout.py:1096-1110`, `:917-923`, `:1222`, and `src/fabriek/engine/repo_fanout.py:712-748`.
- Verified: the child fanout process prints `Live graph viz: <url>` with `flush=True` and the parent records it as the row `live` value - checked at `src/fabriek/engine/graph.py:421` and `src/fabriek/engine/fanout.py:70`.
- Verified: `/fanout/<id>/data` returns `state == "finished"` after the run but before the keep-alive ends - checked at `src/fabriek/engine/fanout_progress.py:172` and the `finish` call before `_should_keep_alive`.
- Verified: history discovery finds the default run root, and the fanout query filters by `fanout_id` - checked at `src/fabriek/reporting/sources.py:55-85` and `src/fabriek/viz/runs_view.py:149-171`.
- Verified: with two entries `auto_open` is false and both parent paths call `start_fanout_browser`, and `BROWSER=true` yields `GenericBrowser` in the local venv - checked at `src/fabriek/engine/fanout.py` and `src/fabriek/engine/repo_fanout.py`, and by importing `webbrowser` under `.venv/bin/python`.
- Verified: `--viz-port 0` is accepted and the actual bound port is printed - checked in both fanout parsers and `serve_history`; `_bind_server` falls back to port 0 only on a bind conflict.
- Verified: `--worktree-root` is accepted in-repo (`src/fabriek/engine/fanout.py:1125`), accepted by the cross-repo parser (`src/fabriek/engine/repo_fanout.py:595`), and forwarded to each child at `:261-266`.
- Verified: `on_fail: failure` is the only valid failure terminal, and `artifact` plus `verdicts` are paired - checked at `src/fabriek/core/config.py:18` and `:616-618`.
- Verified: completion does not prove a terminal call because `FinishAction` is an `ActionEvent` and `classify_completion` only rejects zero actions - checked at `src/fabriek/engine/completion.py:19-39`. The token round trip is the structural proof.
- Verified: captured `verification.md` is written under the run state directory, and history records expose that directory as `run_dir` - checked at `src/fabriek/engine/outputs.py:36-49` and `src/fabriek/viz/runs_view.py:126-143`.
- Verified: `FABRIEK_RUNS_ROOT` changes only history discovery while run state is written under `~/.fabriek/runs` - checked at `src/fabriek/reporting/sources.py:55-70` and `src/fabriek/core/config.py:969-976`. The script unsets it; the real tests set a bogus value and assert history still finds both records.
- Verified: the single-run dry-run path loads and validates agent files without building an LLM (`src/fabriek/engine/dryrun.py:30-48`). The fanout dry-run paths do not call it (`src/fabriek/engine/fanout.py:1068-1080`, `src/fabriek/engine/repo_fanout.py:558-582`), so the tests call `_validate_agents` directly.
- Verified: snapshot rows lowercase their state (`src/fabriek/engine/fanout_progress.py:194-201`), so the JSON value is `passed`, not `PASSED`.
- Unverified: the current DeepSeek endpoint accepts the configured model and key from this machine. The real tests will fail loudly if it does not; this is the intended end-to-end signal, and the first verification run resolves it.
- Unverified: two concurrent child containers fit the local Docker daemon's resource limits. The tests run two entries; if the daemon is too small, the run fails and the verification plan records it as an environment failure, not a code pass.

## Tests

`tests/test_qa_e2e.py`:

- Keep the existing dry-run tests, rewritten to assert agent files, agent steps, LLM config, mounts, verdicts, and route targets.
- Call `dryrun._validate_agents(cfg, pipeline_path.parent / cfg.agents_dir)` on each generated pipeline, because the fanout dry-run paths do not perform this validation.
- Keep the duration tests, rewritten to read `time.sleep(90)` and `time.sleep(300)` from the generated agent files.
- Assert the write agent contains a `write_text('<TOKEN>')` token starting with `qa-e2e-`, and the verify agent does not contain that token.
- Assert `worktree-root: <workspace>/worktrees` in both dry-run modes, and assert `Worktrees: <workspace>/worktrees` in the cross-repo real log as a script contract only; the real-run engine proof is the exactly-two worktree artifact paths.
- Add `test_dry_run_needs_no_api_key`.
- Add `test_real_mode_requires_openai_api_key` (fast, no Docker).
- Add `test_real_cross_repo_fanout_runs_docker_and_llm` (Docker plus key, 1800 second timeout). It sets a bogus `FABRIEK_RUNS_ROOT` in the script environment, asserts history still returns two records, asserts exactly two worktree `artifact.txt` files before cleanup, one per repo, each under `<workspace>/worktrees` and containing that repo's token, and asserts each record's `verification.md` contains the token for its repo. The artifact check is the write-terminal proof; the empty-glob case must fail.
- Add `test_real_in_repo_fanout_runs_docker_and_llm` (Docker plus key, 1800 second timeout). It asserts both worktree artifacts contain the in-repo token and both `verification.md` captures contain it.

## Verification plan

1. `./qa-e2e.sh --dry-run` with `OPENAI_API_KEY` unset: exits 0, prints one single-entry plan per repo (`[alpha] fanout plan: 1 entries`, `[beta] fanout plan: 1 entries`), and writes the generated agent files.
2. `./qa-e2e.sh --in-repo --dry-run` with `OPENAI_API_KEY` unset: exits 0, prints `fanout plan: 2 entries`, and writes the agent files.
3. `python -m pytest tests/test_qa_e2e.py -q -m "not docker"`: all fast tests pass without Docker or a key. This includes the dry-run tests, `test_dry_run_needs_no_api_key`, and `test_real_mode_requires_openai_api_key`; it excludes the two real tests by marker.
4. With the Docker daemon running and `OPENAI_API_KEY` exported: `python -m pytest tests/test_qa_e2e.py -q -k "real_cross_repo"`. Observe the live run, the two agent stages per child, the landing page, both child graph pages, the history records, the logged `Worktrees:` script contract, the exactly-two worktree `artifact.txt` tokens read before cleanup (one per repo, under `<workspace>/worktrees`), the token in each record's `verification.md`, the two records despite the bogus inherited `FABRIEK_RUNS_ROOT`, and the workspace removal. The test must pass.
5. Same for `-k "real_in_repo"`, with `--keep`, and confirm the two worktree `artifact.txt` files contain the in-repo token, both `verification.md` captures contain it, and the explicit `Workspace kept:` line.
6. `python -m pytest tests/ -m "not docker" -q`: the full non-Docker suite still passes, including the dry-run e2e tests.
7. `python -m pytest tests/test_qa_e2e.py -q -m docker` on a machine without a key: both real tests skip with one explicit message naming every missing prerequisite, including `OPENAI_API_KEY`, not silently.
8. Run `tools/check_no_em_dash.py` (or the pre-commit hook) over the changed files.
9. Read `docs/development.md` and confirm it says the dry run builds the workspace and prints the plan, that the pytest dry-run tests validate the agent files, and that `--in-repo` is a mode switch rather than an addition to the default mode.

## Out of scope

- Changing the fanout, graph, sandbox, page, history, or reporting code. The plan is a test and driver change only.
- Adding a new CI job with an LLM key. CI keeps the non-Docker and Docker-without-key split.
- Making the demo's stages representative of a product workflow. The stages remain a write/verify pair that proves real agent execution.
- Removing worktrees from the engine. The script's workspace trap remains the owner.
- Adding retries around LLM or Docker failures. A failure is the signal the test exists to produce.

## Sequencing

Independent of other plans. Implement after any in-flight plan that changes the generator or test harness, then run the verification plan. This unit has no tooling-path deliverables: `qa-e2e.sh`, `tests/test_qa_e2e.py`, and `docs/development.md` are ordinary tracked files, so the implementing loop commits all three with the rest of the unit.

## Decisions (recorded ready)

1. Both stages remain `write` and `verify`, and both become `agent:` stages.
2. The generated agent instructions live in committed `$repo/fabriek/agents/write.agent.md` and `$repo/fabriek/agents/verify.agent.md`, beside the pipeline, not in `custom_prompt`.
3. The pipeline uses the same DeepSeek LLM block as `fabriek/pipeline.yaml` and requires `OPENAI_API_KEY` for real runs.
4. `QA_E2E_SECONDS` stays the total pacing budget, split evenly across both stages, and each agent body embeds `time.sleep(<half>)`.
5. `--worktree-root "$WORK/worktrees"` is set in both modes so both modes share one predictable location and the `--keep` test can assert `$WORK/worktrees/*`.
6. Real tests start the script with `PYTHONUNBUFFERED=1` and `BROWSER=true`, set a bogus `FABRIEK_RUNS_ROOT` (the script unsets it), parse the printed fanout URL, and assert pages over HTTP.
7. Real tests SIGINT the foreground Python child, not the shell, and clean up in `finally`. If the child cannot be found, the test fails with diagnostics rather than signalling the process group and asserting exit 0.
8. Dry-run tests call `dryrun._validate_agents` directly, because the fanout dry-run paths only render plans and do not validate agent files.
9. Cross-repo runs default cleanup, reads exactly two worktree artifacts before cleanup (one per repo), and asserts the token in each `verification.md`; in-repo runs `--keep` and asserts the token in the two worktree artifacts and both captures. The write-terminal proof is the artifacts; the verify-terminal proof is the token in `verification.md`.
10. Real tests are Docker-marked and key-gated with explicit skips; dry-run tests stay unmarked and run in CI.
11. No mocks are introduced: Docker, the LLM endpoint, the fanout parents, and the HTTP servers are all real.
12. Each generated repository gets a random `qa-e2e-<repo>-...` token embedded only in the write agent body. The verify agent reads `artifact.txt` and echoes the token into `verification.md`; the tests assert the token there and assert exactly two worktree `artifact.txt` files before the cross-repo cleanup, one per repo. The artifacts prove the write terminal; the token in `verification.md` proves a verify terminal read. This does not rely on the completion check, which `FinishAction` alone satisfies.
13. The script unsets `FABRIEK_RUNS_ROOT`; the real tests set a bogus value to prove the unset, because an inherited value would silence the analytics page without failing any stage.

## Review findings (recorded ready)

Round 1 used two independent reviewers: plan structure and coverage, and assumptions and blind spots. Findings and dispositions:

**Critical**

- Agent files under the wrong directory: rejected as stale. The reviewed revision already writes `$repo/fabriek/agents/write.agent.md` and `verify.agent.md` (Files, Design 2, Design 8) because `agents_dir: agents` resolves against the pipeline file's directory (`src/fabriek/engine/graph.py:266`, `src/fabriek/engine/dryrun.py:169`). Decision 2 now states the full path to remove the remaining ambiguity.
- Snapshot row state asserted as `"PASSED"`: fixed. `FanoutProgress.snapshot` lowercases row states (`src/fabriek/engine/fanout_progress.py:194-201`); Design 6 step 4 and the Assumptions now assert `"passed"`.

**Important**

- The plan claimed fanout `--dry-run` validates agent files: fixed. Both fanout dry-run paths only render plans (`src/fabriek/engine/fanout.py:1068-1080`, `src/fabriek/engine/repo_fanout.py:558-582`); only the single-run path calls `dryrun._validate_agents` (`src/fabriek/engine/dryrun.py:30-48`). Evidence, Design 3, Design 8, Assumptions, and Tests now require a direct `_validate_agents` call in the dry-run tests.
- `qa-e2e.sh` and `docs/development.md` were described as tooling paths and human-owned: fixed. Neither is in the host-boundary tooling set (`src/fabriek/engine/hostboundary.py:34-35`); Files and Sequencing now state that the loop commits them.
- The pacing test contract mixed `time.sleep(...)` with a literal `sleep ...`: fixed. The agent bodies use `time.sleep(<STEP_SECONDS>)`; Design 5, Design 8, Tests, and Decision 4 all use that form, and the tests read `time.sleep(90)` / `time.sleep(300)`.

**Minor**

- Default worktree-root rationale was wrong: fixed. The default root is already inside `$WORK`; the explicit root is for one predictable location and the `--keep` assertion.
- Wrong line references for the pipeline LLM block and profile: fixed to `:17-20` and the `llms.flash` profile at `:34-39`.
- Wrong line references for the default LLM and `Conversation`: fixed to `graph.py:264` (profiles at `:246-252`) and `stages.py:216`.
- Cross-repo `--worktree-root` forwarding cited the parser only: fixed to include `repo_fanout.py:261-266`.
- Verification step 1 claimed a two-entry cross-repo plan: fixed to one single-entry plan per repo. The two-entry line is in-repo only.
- Verification step 3 used a `-k` filter that did not select all fast tests: fixed to `-m "not docker"`.
- Cleanup proof covered only `$WORK`: fixed. Design 7 now states that run state lives under `~/.fabriek/runs` and is isolated by the pytest `HOME` fixture, and that a failed real run loses `$WORK` unless `--keep`.
- SIGINT fallback to `os.killpg` contradicted the exit-0 assertion: fixed. The test now fails with diagnostics if the Python child cannot be found, rather than signalling the group.
- Browser wording implied child auto-open: clarified to say the two-entry path opens the landing page.
- `Running {step.agent} agent...` was treated as proof the conversation ran: fixed. The running line only shows the stage was entered; the structural proof is the worktree `artifact.txt` plus the token in `verification.md`, with `VERDICT: PASS`, `passed` snapshot rows, and `success` history records as corroborating evidence.
- Goal said the pages run under Docker: fixed to say the stages execute in Docker while the pages run host-side.
- Verification skip reason depended on fixture order: fixed. The fixture now collects and names every missing prerequisite.
- `QA_E2E_SECONDS` was called per-stage: fixed to a total budget split evenly across both stages.
- `tests/test_e2e_fixtures.py` was called the only full pipeline test: fixed to name it as one of the fixture-based pipeline tests.
- Module docstring grammar in Design 7: no change needed; the current sentence is already grammatical.

Round 2 re-review, structure and coverage reviewer:

**Important**

- The docs section said `./qa-e2e.sh --dry-run` "builds and validates the workspace", contradicting the plan's own finding that the fanout dry-run only renders plans. Fixed: Files, Design 9, and a new Verification plan step 9 now say the script builds and prints, while the pytest dry-run tests call `_validate_agents` and validate the agent files. The same edit removed the claim that `--in-repo` is an addition to the default mode; it is a mode switch.
- The cross-repo `--worktree-root` and the new `Worktrees:` line had no assertion, so the flag could be dropped while every test still passed. Fixed: Design 6 now parses `Worktrees: (\S+)` and asserts `<workspace>/worktrees` as a script contract; Design 7 and Verification step 4 assert it on the cross-repo real run, while the artifact paths prove the flag reached the engine; Design 8 and the Tests section assert `worktree-root: <workspace>/worktrees` in both dry-run modes.

Round 2 assumptions and blind-spots reviewer:

**Important**

- The plan claimed each stage must perform a terminal action because a finished agent with no action is rejected as `NO_ACTIONS`. That is false: `FinishAction` is itself an `ActionEvent`, and `classify_completion` only rejects zero actions (`src/fabriek/engine/completion.py:19-39`). The cross-repo test would have proven only host-side LLM and verdict activity, and the deleted workspace left no artifact to inspect. Fixed: the write agent now writes a per-repo random token into `artifact.txt`; the verify agent can learn it only through a terminal read in the sandbox and echoes it into `verification.md`. The real tests assert exactly two worktree artifacts, one per repo, and each record's `verification.md` contains the token: the artifacts prove the write terminal, the token proves the verify terminal, so both must have run inside Docker. Evidence, Design 2, Design 6, Design 7, Design 8, Tests, Verification, Decision 12, and the Assumptions record this.
- The script did not clear an inherited `FABRIEK_RUNS_ROOT`, so a manual run in a shell that exports it would write run state to one root and serve the analytics page from another. Fixed: the environment block adds `FABRIEK_RUNS_ROOT` to its unsets; the real tests set a bogus value in the child environment and assert two history records, proving the unset; Files, Design 3, Design 6, Design 9, Assumptions, Tests, Verification, and Decision 13 record it.

Round 3 re-review, structure and coverage reviewer:

No Critical or Important findings. It verified token context isolation, the `FABRIEK_RUNS_ROOT` proof, the docs wording, and the worktree assertions against the code.

Round 3 assumptions and blind-spots reviewer:

**Critical**

- The cross-repo Tests contract did not require reading the worktree artifacts, and the verify token can also be obtained from the committed `write.agent.md`, which the verify sandbox mounts read-only. A write stage with no Docker terminal could therefore still pass if the implementation followed the Tests section literally. Fixed: Design 6 step 8 and the Tests section now require exactly two worktree `artifact.txt` files, one per repo, each under `<workspace>/worktrees` and containing that repo's token; an empty glob fails. The artifact check is the write-terminal proof; the `verification.md` token is the verify-terminal proof.

**Important**

- The plan claimed the verify agent must read `artifact.txt`; `write.agent.md` is inside the verify sandbox, so the token in `verification.md` proves a Docker terminal read, not specifically the artifact read. Fixed: Evidence, Design 2, Design 6 step 11, and Decision 12 now state the weaker, accurate claim.
- The logged `Worktrees:` line is script output, not proof that `--worktree-root` reached the engine. Fixed: helper step 1, Design 7, Tests, Verification step 4, and Decision 9 now call it a script contract; the real proof is the exactly-two worktree artifact paths, plus the dry-run `worktree-root:` line.
