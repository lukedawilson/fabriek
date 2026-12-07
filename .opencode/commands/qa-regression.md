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
scratch="$(mktemp "${TMPDIR:-/tmp}/qa-regression.XXXXXX")"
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
- `./.venv/bin/python` exists with this checkout's dependencies. Phase 1 has no
  interpreter fallback; `qa-e2e.sh` resolves its own interpreter.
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

Start the existing script in the background and find its Python child in one
shell call:

```bash
set -m
log="$(mktemp "${TMPDIR:-/tmp}/qa-regression-happy.XXXXXX")"
QA_E2E_SECONDS=30 ./qa-e2e.sh >"$log" 2>&1 &
shell_pid=$!
child() {
  pgrep -P "$shell_pid" | while read -r pid; do
    ps -p "$pid" -o command= | grep -q " -m fabriek" && echo "$pid" && break
  done
}
deadline=$((SECONDS + 180))
while (( SECONDS < deadline )); do
  grep -q "2 passed 0 failed" "$log" && break
  kill -0 "$shell_pid" 2>/dev/null || break
  sleep 0.2
done
echo "shell_pid=$shell_pid py_child=$(child) log=$log"
```

`set -m` is required. A background job started from a non-interactive shell
inherits `SIGINT` ignored, CPython keeps the ignored disposition, and every
later `kill -INT` on the Python child would then silently do nothing. The
`pgrep -P` plus `ps` lookup matches `_python_child` in `tests/test_qa_e2e.py`.

The wait is bounded and stops early if the run exits. Once it ends, the log
must show all of:

- `2 runs across 2 repos: 2 passed 0 failed`
- `Exit 0.`
- two `verify VERDICT: PASS` lines
- two `export: exported=True` lines

Use `tests/test_qa_e2e.py` as the source of truth for the fanout, analytics, and
child graph URL checks and for the artifact assertions. Require all four HTTP
surfaces to return 200 and both artifact files to exist and match their
worktree content.

Set `shell_pid`, `py_child`, and `log` to the values printed by the launch call,
then stop the server and confirm the workspace is gone:

```bash
kill -TERM "$py_child"
deadline=$((SECONDS + 60))
while kill -0 "$shell_pid" 2>/dev/null && (( SECONDS < deadline )); do
  sleep 0.2
done
kill -0 "$shell_pid" 2>/dev/null && echo "shell still alive after SIGTERM"
tail -n 20 "$log"
```

PASS only if every assertion holds and the workspace directory is gone. The
script removes its workspace on exit because it runs without --keep. Delete the
raw qa-e2e log after reading it. Append the phase result and any evidence to the
scratch file.

## Phase 3: qa-e2e scenario 2, kill when RUNNING

Launch, wait for both write agents to start, and send SIGINT in one shell call:

```bash
set -m
log="$(mktemp "${TMPDIR:-/tmp}/qa-regression-running.XXXXXX")"
QA_E2E_SECONDS=30 ./qa-e2e.sh >"$log" 2>&1 &
shell_pid=$!
markers() { grep -c "Running write agent" "$log" || true; }
child() {
  pgrep -P "$shell_pid" | while read -r pid; do
    ps -p "$pid" -o command= | grep -q " -m fabriek" && echo "$pid" && break
  done
}
deadline=$((SECONDS + 180))
while (( SECONDS < deadline )); do
  (( $(markers) >= 2 )) && break
  kill -0 "$shell_pid" 2>/dev/null || break
  sleep 0.1
done
py_child="$(child)"
if (( $(markers) < 2 )) || [[ -z "$py_child" ]]; then
  echo "FAIL: wait ended with markers=$(markers) py_child=$py_child log=$log"
  kill -TERM "$py_child" 2>/dev/null
  exit 1
fi
kill -INT "$py_child"
echo "SIGINT py_child=$py_child shell_pid=$shell_pid log=$log sent_at=$(date +%T)"
```

Send SIGINT to the Python child, never to the shell and never to the process
group. The pre-signal wait is bounded and stops early if the run exits, so a
stalled startup is a FAIL and never a hang. Wait up to 20 seconds for the shell
to exit. The script removes its workspace on exit.

PASS means the run exits within 20 seconds. Record any final fanout table and
whether it shows CANCELLED. If it is still alive after 20 seconds, send SIGTERM
to the Python child, wait for cleanup, and record FAIL with the known SIGINT
cancellation gap. Do not hide the gap. Append the phase result to the scratch
file.

## Phase 4: qa-e2e scenario 3, kill when STARTING

The window opens when both repositories have printed `probing docker daemon` and
at least one has printed `starting execution container`, and it closes when any
repository prints `execution container started`. Poll for it and send SIGINT in
one shell call, so the signal does not wait on agent round-trips:

```bash
set -m
log="$(mktemp "${TMPDIR:-/tmp}/qa-regression-starting.XXXXXX")"
QA_E2E_SECONDS=30 ./qa-e2e.sh >"$log" 2>&1 &
shell_pid=$!
probes() { grep -c "probing docker daemon" "$log" || true; }
started() { grep -c "execution container started" "$log" || true; }
child() {
  pgrep -P "$shell_pid" | while read -r pid; do
    ps -p "$pid" -o command= | grep -q " -m fabriek" && echo "$pid" && break
  done
}
deadline=$((SECONDS + 180))
py_child=""
while (( SECONDS < deadline )); do
  if (( $(probes) >= 2 )) && grep -q "starting execution container" "$log"; then
    candidate="$(child)"
    if [[ -n "$candidate" ]] && (( $(started) == 0 )); then
      py_child="$candidate"
      break
    fi
  fi
  (( $(started) > 0 )) && break
  kill -0 "$shell_pid" 2>/dev/null || break
  sleep 0.05
done
if [[ -z "$py_child" ]]; then
  alive=no
  kill -0 "$shell_pid" 2>/dev/null && alive=yes
  echo "MISSED: containers_started=$(started) shell_alive=$alive log=$log"
  candidate="$(child)"
  [[ -n "$candidate" ]] && kill -TERM "$candidate"
  exit 1
fi
kill -INT "$py_child"
echo "SIGINT py_child=$py_child shell_pid=$shell_pid log=$log sent_at=$(date +%T)"
```

If the snippet reports MISSED, discard that attempt and rerun it once. After two
misses, record INCONCLUSIVE, terminate the run, and move on. The pre-signal wait
is bounded and stops early if the run exits, so a missed window or a stalled
startup is never a hang.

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
