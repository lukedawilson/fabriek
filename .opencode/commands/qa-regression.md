---
description: Run the full QA regression: the eight-file test matrix plus the three qa-e2e scenarios. Usage: /qa-regression
---

Run the full QA regression from the repository root. Do not edit files, create
scripts, commit, push, or merge. Reuse the existing `qa-e2e.sh` and pytest
suites; do not add a wrapper script.

Record every phase. Do not stop at the first failure. Finish with a single
PASS/FAIL/INCONCLUSIVE table covering all four phases.

## Output handling

Create one scratch results file at the start, outside the repository, for
example:

```bash
scratch="$(mktemp "${TMPDIR:-/tmp}/qa-regression.XXXXXX.log")"
```

Reuse that path for every phase. Each shell call starts fresh, so set the
scratch variable to that same path again before `tee`. Print each phase
summary and the final table to the screen and write the same text to the
scratch file with `tee -a "$scratch"`.
After the final table is printed, remove the scratch file, the qa-e2e logs, and
any qa-e2e workspaces. Do not leave result files, logs, or worktrees behind.
Print the relevant failure tail before deleting it; do not retain it.

## Preconditions

- Docker daemon reachable.
- `OPENAI_API_KEY` set in the process environment.
- `./.venv/bin/python` exists; otherwise use `python3`.
- Port 8321 is free. If it is in use, report that and stop before starting the
  first qa-e2e run.

## Phase 1: test matrix

Run the eight-file refactor matrix:

```bash
set -o pipefail
PYTHONPATH=src ./.venv/bin/python -m pytest -q \
  tests/test_stage_executor_path.py \
  tests/test_graph.py \
  tests/test_run_lifecycle.py \
  tests/test_run_production_attempts.py \
  tests/test_core_run_model.py \
  tests/test_core_import_direction.py \
  tests/test_engine_import_direction.py \
  tests/test_repo_fanout.py 2>&1 | tee -a "$scratch"
```

PASS means exit 0. Append the pass/fail counts to the scratch file.

## Phase 2: qa-e2e scenario 1, let both runs finish

Start the existing script in the background with a unique log:

```bash
log="$(mktemp "${TMPDIR:-/tmp}/qa-regression-happy.XXXXXX.log")"
QA_E2E_SECONDS=30 ./qa-e2e.sh >"$log" 2>&1 &
shell_pid=$!
```

Find the qa-e2e Python child with the same `pgrep -P` and `ps` pattern used by
the `_python_child` helper in `tests/test_qa_e2e.py`.

Wait up to 180 seconds for all of:

- `2 runs across 2 repos: 2 passed 0 failed`
- `Exit 0.`
- two `verify VERDICT: PASS` lines
- two `export: exported=True` lines

Use `tests/test_qa_e2e.py` as the source of truth for the fanout, analytics, and
child graph URL checks and for the artifact assertions. Require all four HTTP
surfaces to return 200 and both artifact files to exist and match their
worktree content.

After the checks, stop the server with SIGTERM to the Python child, wait for
the shell, and delete the raw qa-e2e log. PASS only if every assertion holds.
The script removes its workspace on exit because it runs without --keep.
Append the phase result and any evidence to the scratch file.

## Phase 3: qa-e2e scenario 2, kill when RUNNING

Start a fresh `QA_E2E_SECONDS=30 ./qa-e2e.sh` with a new log. It removes its
workspace on exit.

Wait until both repositories have printed `Running write agent`. Then send
SIGINT to the qa-e2e Python child, not to the shell and not to the process
group. Wait up to 20 seconds.

PASS means the run exits within 20 seconds. Record any final fanout table and
whether it shows CANCELLED. If it is still alive after 20 seconds, send SIGTERM
to the Python child, wait for cleanup, and record FAIL with the known SIGINT
cancellation gap. Do not hide the gap. Append the phase result to the scratch
file.

## Phase 4: qa-e2e scenario 3, kill when STARTING

Start a fresh `QA_E2E_SECONDS=30 ./qa-e2e.sh` with a new log. It removes its
workspace on exit.

Poll the log every 0.1 seconds. Send SIGINT to the Python child only when both
of these are true:

- both repositories have printed `probing docker daemon` and at least one has
  printed `starting execution container`
- no repository has printed `execution container started`

If an execution container starts before the signal, discard that attempt and
retry once. After two missed windows, record INCONCLUSIVE, terminate the run,
and move on.

If the signal is sent in the window, PASS means the run exits within 20
seconds. Record the final fanout table and whether it shows CANCELLED. If it is
still alive after 20 seconds, send SIGTERM, wait, and record FAIL with the
known SIGINT cancellation gap. Append the phase result to the scratch file.

## Final report

Report one table:

| Phase | Result | Evidence |
| --- | --- | --- |
| Test matrix | PASS/FAIL | pytest summary |
| E2E both finish | PASS/FAIL | final table, URL and artifact checks |
| E2E kill RUNNING | PASS/FAIL | stop time, final state |
| E2E kill STARTING | PASS/FAIL/INCONCLUSIVE | window hit, stop time, final state |

Print the table to the screen with `tee -a "$scratch"`, then remove the
scratch file and any remaining qa-e2e logs. State whether Docker or qa-e2e
processes remain. Do not leave result files or workspaces behind.
