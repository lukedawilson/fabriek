# Plan 072: fanout outcome token

> **Status: COMPLETED**

## Goal

Stop the fanout parent from misclassifying a running child as finished when
arbitrary child stdout happens to contain the terminal-marker phrase, and make
the completion signal actually reach the parent: today's keep-alive marker is
printed unflushed onto a block-buffered pipe, so the parent never receives it
on a normal viz run. The markers stop being human sentences and become a
per-run random token the child echoes, matched exactly by the pump, flushed
on every emit.

## Size

Small. Two source files (fanout.py, cli.py), two test files, no docs.

## Tech stack

Python 3.12 (engine and tests), pytest, stdlib uuid.

## Evidence

The fanout parent matches each child's terminal markers as substrings of
every stdout line the child prints:

- `FINISHED_MARKER = "Pipeline finished: press ctrl+c to exit"` (fanout.py:40)
- `FAILED_MARKER = "fabriek: pipeline failed - exiting with code 1"` (fanout.py:41)
- `is_finished_line(line)` / `is_failed_line(line)` both test `marker in line`
  (fanout.py:276-281)

`consume_stream` (fanout.py:305-322) returns immediately when a line matches
the finished marker, before the child process has exited. `classify_outcome`
(fanout.py:284-294) then reports PASSED, the parent prints the table and
"Fanout finished" (fanout.py:450-452), and stops draining the pipe.

Two defects follow from this design.

Defect 1: substring false-triggering. Observed three times on live runs: the
repo CHANGELOG contained the phrase "Pipeline finished: press ctrl+c to exit"
as prose describing the keep-alive feature, and the pipeline's brief step
printed that changelog text to the child's stdout. Within seconds of spawn
each child's stdout carried a line containing the phrase, the parent
misclassified the still-running children as PASSED, and the children later
froze blocked in `print` when their stdout pipes filled (the parent had
stopped reading). Table says PASSED instantly, nothing gets committed, plans
stay unstamped. This is observed incident narrative from the user's live
runs, not engine-code-verifiable: the brief step is agent behavior, and
there is no `brief.py` in the tree (`brief_prompt.py` is a static prompt
plus rendered OUTPUT block). `is_failed_line` has the identical substring
vulnerability: any line containing the failed-marker phrase mid-run is
misclassified as FAILED just as wrongly.

Defect 2: the finished marker never reaches the pump on a normal viz run.
cli.py:527 prints the human keep-alive marker with no flush; the child's
stdout is the fanout pipe (fanout.py:410-413, stdout=PIPE), which Python
block-buffers; the keep-alive child then enters `_wait_for_interrupt`
(cli.py:84-89) and never exits; and nothing after `run_pipeline` returns
flushes stdout. The pipeline prints themselves all carry flush=True
(e.g. graph.py:301, stages.py throughout), which is why the false-triggering
changelog text reached the pump in defect 1, but the keep-alive print does
not. Local probe: a child that printed two unflushed lines to a pipe and
then blocked sent zero bytes to the pipe reader after 3 seconds; the same
child with flush=True sent both lines. So on a legitimate viz completion
the finished match never fires and `consume_stream` blocks in `readline` on
a live pipe that produces no more bytes. The failed marker reaches the pump
only because it goes to stderr (cli.py:524-525), which flushes at the
newline; after setting `failed`, the pump still blocks waiting for a
finished line or EOF that never arrives while the keep-alive child lives.

Interim mitigation already landed: CHANGELOG.md:240 was reworded, so the
phrase no longer appears in this repo's changelog. That unblocks the current
version but leaves both defects: any future output that happens to contain
either phrase reproduces the misclassification, and the finished marker is
still never delivered on a normal viz run. This plan makes
false-triggering impossible by construction (the token match) and repairs
delivery (the machine line, and thereby the human line riding the same
buffer, is flushed).

## Files

**Modify:** `src/fabriek/engine/fanout.py`
- Delete the two human markers (40-41) and the two substring matchers
  (276-281); add the token protocol constants and `match_outcome_line`
  (Design 1, 4).
- Update the three docstrings that describe the removed terminal-marker
  mechanism: module docstring (9-13), `classify_outcome` (286-287),
  `consume_stream` (306-308).
- `_execute` generates the per-run token and passes it via `env` on the
  Popen at 410-413 (Design 2), with the env dict built by the extracted
  `_child_env(token)` helper.
- `consume_stream` and `_pump` thread the token through and match on the
  machine line (Design 4).

**Modify:** `src/fabriek/engine/cli.py`
- Module-level import of `TOKEN_ENV` (and the line prefix constant) from
  `.fanout` (cycle-free: fanout.py's cli import is function-local at
  fanout.py:470) (Design 3).
- `_emit_outcome(status)` helper plus the two emission points in the run
  path after cli.py:525 and after cli.py:527 (Design 3).

**Modify:** `tests/test_fanout.py`
- Replace the substring-matcher tests (TestStreamMatchers 361-368) with
  `match_outcome_line` unit tests (Design 6).
- Rewrite the two marker-based `consume_stream` Popen tests (388-421) to use
  machine lines; add the early-return regression test (Design 6).
- `test_dead_process_fallback_without_markers` (423-430) keeps its scenario
  (no markers, returncode 0 -> PASSED) but its `consume_stream` call site
  gains the token argument; `test_classify_outcome_matrix` (370-380) stays
  unchanged.

**Modify:** `tests/test_055_cli.py`
- Add machine-line tests with the token env var set and unset (Design 6).
- Existing KEEPALIVE_LINE tests (110-177) stay green: the human marker still
  prints.

**Read (context only):** `src/fabriek/engine/registry.py` (module-level
imports are stdlib only, confirming no import cycle from the new
cli.py -> fanout.py module import), `src/fabriek/__main__.py` (fanout
children run the same `main`).

## Design

### 1. Protocol constants live in fanout.py

```
TOKEN_ENV = "FABRIEK_FANOUT_TOKEN"
OUTCOME_PREFIX = "FABRIEK_FANOUT_OUTCOME:"
```

The machine line format is `FABRIEK_FANOUT_OUTCOME:<token>:SUCCESS` on the
success path and `:FAILURE` on the failed path. The token is
`uuid.uuid4().hex`: 32 lowercase hex characters, no colons, so it is safe
both as an env var value and inside the line format, and the three-field
line can be parsed by splitting on the last two colons.

Rejected: a fixed-length random string from `secrets.token_hex`. Identical
properties; `uuid4` is one call and already a stdlib import-free choice.
Rejected: base64 tokens. Introduce characters that can collide with the
colon delimiters for no benefit.

### 2. Parent side: one token per run, passed through env

`_execute` generates the token once before the spawn loop. The env dict is
built by a module-level pure helper:

```
def _child_env(token: str) -> dict[str, str]:
    return {**os.environ, TOKEN_ENV: token}
```

The Popen at fanout.py:410-413 gains `env=_child_env(token)`. The explicit
copy means the parent's per-run token overrides any same-named variable a
user or env-file happened to set: the token the pump matches is always the
one the children receive. Extracting the helper makes that
token-wins-over-preexisting-value rule directly unit-testable without
spawning a child (mock policy: no mocks, real helpers, real child processes
where a process is the thing under test). The token is threaded through
`_pump` into `consume_stream` as an argument.

Rejected: passing the token on the child command line instead of env. The
token would appear in `ps` output and in the parent's own printed argv
echo, and the env slot already exists naturally here (no env is passed
today, so adding one is a one-line change).
Rejected: one token per child. Multiple tokens buy nothing: the line
already carries the per-line identity via the `[slug]` prefix, and a single
per-run token keeps `consume_stream`'s signature to one extra parameter.

### 3. Child side: emit machine lines next to the human markers

cli.py imports `TOKEN_ENV` and `OUTCOME_PREFIX` from `.fanout` at module
level. This is cycle-free: fanout.py imports from `.cli` only inside
`_run_fanout` (fanout.py:470), and cli.py's other engine imports do not
touch fanout.

A module-level helper:

```
def _emit_outcome(status: str) -> None:
    token = os.environ.get(TOKEN_ENV)
    if token:
        print(f"{OUTCOME_PREFIX}{token}:{status}", flush=True)
```

The `flush=True` is load-bearing, not cosmetic. The child's stdout is the
fanout pipe (fanout.py:410-413), so Python block-buffers it; the keep-alive
child then enters `_wait_for_interrupt` (cli.py:84-89) and never exits, so
nothing ever flushes the buffer on its own (probe-verified: unflushed
pipe-bound prints send zero bytes - Evidence, defect 2). An unflushed
machine line would never reach the pump: `consume_stream` would block in
`readline` on a live pipe that produces no more bytes, the pump thread would
never set `done`, the parent would never print the table, and the run would
end only when the user kills the group. The same applies to the FAILURE
line: today the human failed marker goes to stderr (cli.py:524-525), which
flushes at the newline, but the pump no longer matches that line, so the
machine FAILURE line must flush itself. The flush also carries the human
keep-alive line at cli.py:527 out of the same buffer, for free - repairing
the defect-2 delivery failure in today's human-marker path, not just
guarding the new machine line.

Two emission points in the run path:

- Failure: immediately after the existing human failed marker (cli.py:524-525),
  unconditional on viz: `_emit_outcome("FAILURE")`.
- Success: immediately after the human keep-alive marker at cli.py:527,
  inside the existing `if keep_alive and not args.no_viz` block:
  `_emit_outcome("SUCCESS")`.

Consequences, all deliberate:

- Standalone runs (no env var) print nothing new: `_emit_outcome` is a
  no-op without the token.
- A failed keep-alive child prints the machine FAILURE line then the machine
  SUCCESS line, mirroring today's human-marker ordering (human failed marker
  at cli.py:524-525 prints before the keep-alive marker at 527). The pump
  prefers FAILED: `classify_outcome` checks `failed` first
  (fanout.py:288-289).
- A `--no-viz` success prints no machine line (the keep-alive block is
  skipped); the pump's dead-process fallback (`returncode == 0` -> PASSED)
  classifies it, exactly as today.
- A `--no-viz` failure prints the machine FAILURE line (the failure block is
  unconditional), so the fanout parent still classifies it FAILED.

Rejected: emitting the machine line only when the env var is set via
conditionals scattered in `main`. One helper keeps the run path readable and
the no-op behavior centralized.
Rejected: replacing the human markers with machine lines. The human lines
are what the user reads in their own terminal during standalone runs; the
machine line is additive.

### 4. Pump side: exact token match, no substrings

Delete `is_finished_line` and `is_failed_line` (fanout.py:276-281). Add:

```
def match_outcome_line(line: str, token: str) -> str | None:
    prefix = f"{OUTCOME_PREFIX}{token}:"
    if line.startswith(prefix):
        status = line[len(prefix):]
        if status in ("SUCCESS", "FAILURE"):
            return status
    return None
```

`consume_stream` gains a required `token` parameter (no default: every call
site, `_pump` included, always has the token now) and matches on this
instead:

- FAILURE sets `failed = True` and keeps reading. A failed keep-alive child
  prints FAILURE and then SUCCESS, and a child that prints FAILURE and then
  exits closes its pipe, which EOFs the read naturally.
- SUCCESS sets `finished = True` and returns, preserving today's
  early-return semantics (fanout.py:318-320).
- Every line still echoes with the `[slug]` prefix, machine lines included.
  Kept deliberately: the echo is the run log, and hiding the protocol lines
  would need an extra conditional in the hottest loop for a cosmetic
  benefit.

`classify_outcome` (fanout.py:284-294) is unchanged, including the
`returncode == 0` fallback that classifies dead `--no-viz` children.

The three docstrings that describe the removed mechanism are rewritten to
describe the token protocol: the module docstring (fanout.py:9-13),
`classify_outcome`'s (fanout.py:286-287), and `consume_stream`'s
(fanout.py:306-308).

Rejected: full-line equality instead of startswith-plus-status. Full-line
equality would break the moment anything (a slug prefix, an accidental
trailing space) rides along; startswith on the token-prefixed line keeps the
match exact where it matters (the token) and tolerant where it does not.
Rejected: a regex. A startswith plus a two-member membership test is
simpler and faster than compiling a pattern per run.

### 5. The same-install invariant removes the version matrix

The child argv is `(sys.executable, "-m", "fabriek", ...)` (fanout.py:197):
children run the parent's own interpreter and installed fabriek. Parent and
child always ship the token contract together; there is no scenario where an
old child does not understand the env var while the new pump waits for a
machine line, or vice versa. No compatibility shim, no version check.

### 6. Tests

In tests/test_fanout.py:

- Replace the two substring-matcher methods inside TestStreamMatchers
  (tests/test_fanout.py:361-368) with `match_outcome_line` unit tests:
  exact SUCCESS line matches; exact FAILURE line matches; a line with the
  right token but no status returns None; a line where the token is embedded
  mid-line (not at the start) returns None; a status with trailing junk
  (e.g. `SUCCESSX`) returns None; a wrong token returns None; the old human
  phrase `Pipeline finished: press ctrl+c to exit` returns None.
- Early-return regression test: feed `consume_stream` an iterable of lines
  where the first line contains the old finished-marker phrase, the second
  is the machine SUCCESS line, and the third is a sentinel. Assert the
  phrase line was consumed (it must be: the bug is only that it used to
  *match*), the machine line was consumed, and the sentinel line was never
  consumed.
- Rewrite `test_consume_stream_prefixes_and_captures_url` (388-402) and
  `test_consume_stream_merges_failure_marker` (404-421) to print machine
  lines instead of human markers, with the token passed through.
- Add a FAILURE-then-EOF `consume_stream` test: the child prints the machine
  FAILURE line and exits 1; assert `failed=True` and `finished=False` at
  EOF (the pump then classifies FAILED from the flag plus the nonzero
  returncode). This is the `--no-viz` failure shape.
- Keep `test_classify_outcome_matrix` (370-380) unchanged;
  `test_dead_process_fallback_without_markers` (423-430) keeps its scenario
  but its `consume_stream` call site gains the token argument.
- Unit tests for `_child_env`: returns a dict equal to `os.environ` plus
  `TOKEN_ENV` set to the token; overrides a preexisting
  `FABRIEK_FANOUT_TOKEN` value with the passed token.
- A `_pump`-level test using the repo's existing `_child` Popen pattern: the
  child script reads its own env token and prints
  `FABRIEK_FANOUT_OUTCOME:<that token>:SUCCESS`, then sleeps (keep-alive
  mimic). Run `_pump(child, slug, out, state)` with the same token; assert
  `state.outcome` is PASSED and `state.done` is set. This exercises the
  token threading through `_pump` into `consume_stream` end to end.

In tests/test_055_cli.py, with
`monkeypatch.setenv("FABRIEK_FANOUT_TOKEN", "abc123")`:

- Success keep-alive run prints
  `FABRIEK_FANOUT_OUTCOME:abc123:SUCCESS`.
- Failed keep-alive run prints `FABRIEK_FANOUT_OUTCOME:abc123:FAILURE` and
  then `FABRIEK_FANOUT_OUTCOME:abc123:SUCCESS`, in that order.
- `--no-viz` success run prints no `FABRIEK_FANOUT_OUTCOME` line.
- `--no-viz` failed run (the existing RETRY_YAML VERDICT: FAIL pattern from
  the failed keep-alive test, run with `--no-viz`) prints the machine
  FAILURE line and no machine SUCCESS line, and exits 1.
- No-env-var run (standalone) prints no `FABRIEK_FANOUT_OUTCOME` text
  anywhere in its output.
- Existing KEEPALIVE_LINE tests (110-177) stay as-is: they assert the human
  marker, which still prints.
- Buffering is not testable with capsys: capsys intercepts `sys.stdout` at
  the Python level, above the OS pipe where block-buffering happens. The
  `flush=True` decision is pinned in Design 3 and covered by the live probe
  (Verification plan 4); do not try to unit-test flush behavior via capsys.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for
every removed symbol, grep for siblings of the same kind (error-code members
whose only readers were the removed path, call sites passing an always-null
parameter, import-time registrations the removed feature no longer reaches,
tests, docs, qa fixtures, and scripts referencing it). This list is a floor,
not the set.

- `FINISHED_MARKER` and `FAILED_MARKER` (fanout.py:40-41): only readers are
  the matchers below.
- `is_finished_line` and `is_failed_line` (fanout.py:276-281): only callers
  are `consume_stream` (fanout.py:316-318); only test readers are
  TestStreamMatchers (tests/test_fanout.py:361-368) and the import on
  tests/test_fanout.py:19, all replaced by this plan.
- No docs, qa fixtures, or scripts reference these symbol names (grep
  swept: the names appear only in fanout.py and tests/test_fanout.py;
  planning-docs/067 quotes the human phrases as historical prose, not the
  symbols). docs/cli.md's fanout section (47-65) describes
  behavior only, never the marker mechanism, and needs no change.
- The human markers in cli.py (523-527) are NOT removed: they are user-facing
  output on standalone runs, not dead code.
- Three docstrings describe the removed mechanism (module docstring
  fanout.py:9-13, `classify_outcome` 286-287, `consume_stream` 306-308);
  they are rewritten to describe the token protocol, not deleted.

## Assumptions

- Verified: markers are matched by substring today - fanout.py:276-281.
- Verified: `consume_stream` returns immediately on a finished match -
  fanout.py:318-320.
- Verified: cli.py can import fanout at module level without a cycle -
  fanout.py's cli import is function-local (fanout.py:470); registry.py's
  module imports are stdlib only.
- Verified: children run the parent's interpreter (`sys.executable`) -
  fanout.py:197.
- Verified: the CHANGELOG phrase is already gone - grep for
  "press ctrl+c" in CHANGELOG.md returns nothing.
- Verified: a child's stdout is a pipe (fanout.py:410-413), which Python
  block-buffers, and the keep-alive child never exits
  (`_wait_for_interrupt`, cli.py:84-89), so an unflushed line would never
  reach the parent. Hence `_emit_outcome` prints with `flush=True`
  (Design 3).
- Verified by local probe: a child printing two unflushed lines to a pipe
  and then blocking sent zero bytes to the pipe reader after 3 seconds; the
  same child with flush=True sent both lines. Combined with cli.py:527's
  bare print, the pipe stdout (fanout.py:410-413), the never-exiting
  keep-alive child, and no flush anywhere after `run_pipeline` returns
  (all pipeline prints carry flush=True, e.g. graph.py:301), today's human
  finished marker never reaches the pump.
- Verified: today's human failed marker goes to stderr (cli.py:524-525),
  which is why it reaches the pump today; after this plan the pump no
  longer matches it, so the machine FAILURE line carries the signal and
  must flush itself.
- Unverified: the exact mechanism by which the changelog text reached child
  stdout (the brief step's agent behavior). This is incident narrative, not
  a code claim, and the design does not depend on it: the token match is
  immune to any output content by construction.
- Unverified: whether the parent's env already carries a
  `FABRIEK_FANOUT_TOKEN` value in the user's real fanout environment. The
  explicit env copy makes the parent's per-run token win either way, so the
  design does not depend on this.

## Tests

See Design 6. Full gate command:

```
.venv/bin/python -m pytest tests/ -m "not docker and not integration" --ignore=tests/smoke
```

plus the ASCII gate (tests/test_repo_ascii.py) and the pre-commit em-dash
hook.

## Verification plan

Gate:

1. The pytest gate above passes, including the new matcher, regression, and
   cli machine-line tests.
2. tests/test_repo_ascii.py passes; the pre-commit em-dash hook passes.

Probes:

3. Regression probe: run the exact early-return regression test described in
   Design 6 and confirm it fails on the pre-change tree (red) and passes
   after (green). This is the incident reproduced in miniature: a phrase
   line must be consumed without terminating the pump.
4. Live probe: the user runs a real fanout with `--no-viz` on one plan and
   with viz on another, and confirms the table verdicts match what the
   children actually did (both PASSED after real completion). For the viz
   run, the table appearing after real completion, unprompted by any
   interruption, is the delivery fix working end to end: before this unit,
   the finished marker never reaches the pump on its own (Evidence, defect
   2). The user owns this run; the agent does not claim the fix landed
   until it is observed.
5. Standalone-unchanged probe: `fabriek --help` and one real standalone run
   print no `FABRIEK_FANOUT_OUTCOME` line (the env var is unset outside
   fanout).

## Out of scope

- Changing the human markers or the keep-alive UX in cli.py.
- Changing how the parent waits, times out, or classifies dead `--no-viz`
  children (the `returncode == 0` fallback stays).
- Guarding other fanout internals against arbitrary child output (only the
  terminal classification is mis-triggerable today).
- Reintroducing or extending the changelog wording further.
- Any change to the brief step or its prompt.

## Sequencing

Independent unit. Disjoint files from 070 (isolation, seccomp,
agent_error_guide) and 071 (onboarding), so it can run in parallel with
either, including via fanout. No tooling-path deliverables. Run as a
user-driven TDD unit per AGENTS.md: red tests first, then implementation,
then refactor. The fix does not invalidate stored data; no delete/recreate
instructions needed.

## Decisions (recorded ready)

1. Protocol: `FABRIEK_FANOUT_TOKEN` env var carries a per-run
   `uuid4().hex` token; the child prints
   `FABRIEK_FANOUT_OUTCOME:<token>:SUCCESS` (or `:FAILURE`); the pump
   matches the line by startswith on the token-prefixed string plus an
   exact two-member status check. Constants live in fanout.py.
2. The parent generates one token per run and passes it via an explicit
   `env=_child_env(token)` on the Popen (the extracted pure helper returns
   `{**os.environ, TOKEN_ENV: token}`), overriding any preexisting
   same-named variable.
3. The child emits machine lines next to the human markers in cli.py
   (FAILURE after cli.py:524-525, SUCCESS after cli.py:527 inside the
   keep-alive block), each printed with `flush=True` so the line reaches
   the parent despite stdout block-buffering, and prints nothing new when
   the env var is unset.
4. The pump keeps echoing machine lines, continues reading after a FAILURE
   match, and returns after a SUCCESS match. `classify_outcome` is
   unchanged.
5. `FINISHED_MARKER`, `FAILED_MARKER`, `is_finished_line`, and
   `is_failed_line` are deleted; their test readers are replaced.
6. Tests pin the new behavior in tests/test_fanout.py and
   tests/test_055_cli.py as specified in Design 6, including the
   early-return regression test, the `_child_env` unit tests, and the
   `_pump` token-threading test.

## Review findings (recorded ready)

Round 1:

- Agent 1 (structure and coverage): no Critical, no Important findings.
  Naming verified throughout; removal sweep complete; cycle-free claim
  holds.
- Minor - fixed: the plan said `test_dead_process_fallback_without_markers`
  "stays unchanged" while Design 2 threads a token into `consume_stream`;
  the plan now states that the test keeps its scenario but its call site
  gains the token argument, and Design 4 states the token parameter is
  required (no default).
- Minor - fixed: docs/cli.md fanout section cited as (46-62); corrected to
  (47-65).
- Minor - fixed: TestStreamMatchers labeled by class where only the two
  substring-matcher methods (361-368) are in scope; the label now names the
  methods.
- Agent 2 (assumptions and blind spots):
- Critical - accepted and fixed: `_emit_outcome` as first written did not
  flush, and the child's pipe-bound stdout is block-buffered while the
  keep-alive child never exits, so the machine line would never reach the
  pump. Design 3 now prints with `flush=True`, with the mechanism stated
  (the pump would otherwise block in `readline` on a live pipe and the
  parent would never print the table). Noted in Assumptions as Verified,
  and in Design 6 (buffering is not capsys-testable; covered by the live
  probe).
- Important - already fixed in round 1 (duplicate): the dead-process test's
  `consume_stream` call site needs the token argument; the plan states this.
- Minor - fixed: stale docstrings describing the removed mechanism are now
  enumerated in Files, Design 4, and Dead code to remove.
- Minor - fixed: human failed marker cited as cli.py:525; corrected to
  cli.py:524-525 throughout.

Re-review round (dispatched because round 2 had a Critical):

- Agent 1 (structure and coverage): no Critical findings.
- Important - accepted and fixed: Design 2's parent-side wiring (token
  generation, `env` on the Popen, threading through `_pump`) had no
  automated test; only the user-owned live probe covered it. Design 2 now
  extracts `_child_env(token)` as a pure helper with its own unit tests
  (inherits os.environ, sets TOKEN_ENV, overrides a preexisting value), and
  Design 6 adds a `_pump`-level test through the real `_child` Popen
  pattern asserting the token threads end to end (outcome PASSED, done
  set).
- Agent 2 (assumptions and blind spots): no Critical findings.
- Important - accepted and fixed: the Evidence under-diagnosed the current
  defect by presenting the finished-marker path as functioning today.
  Probe-verified and corrected: the human keep-alive marker (cli.py:527)
  is printed unflushed onto the block-buffered fanout pipe, the keep-alive
  child never exits, and nothing after `run_pipeline` returns flushes
  stdout, so the finished marker never reaches the pump on a normal viz
  run (probe: unflushed pipe-bound prints send zero bytes; flushed ones
  arrive). Evidence now states both defects (substring false-trigger and
  undelivered marker); Goal, Design 3, Assumptions, and Verification plan 4
  updated so the flush is load-bearing for delivery, not just a
  false-trigger guard.
- Minor - fixed: the Dead code sweep said planning-docs/067 references the
  removed symbols; it quotes the human phrases as prose. Wording
  corrected.

Round 3 (dispatched because the re-review round had an Important):

- Agent 1 (structure and coverage): no Critical, no Important findings.
  Every named file, symbol, and line reference resolves; removal sweep
  complete; cycle-free claim holds; decisions map to Files, Verification
  plan, and tests.
- Agent 2 (assumptions and blind spots): no Critical findings.
- Important - accepted and fixed at the round cap: Design 3's unconditional
  FAILURE emission had no test for the `--no-viz` failure shape. If that
  emission were accidentally gated on viz, a failed `--no-viz` child would
  print no machine line, the pump would EOF with `returncode == 1`, and
  `classify_outcome` would report ABORTED instead of FAILED, silently.
  Design 6 now adds a FAILURE-then-EOF `consume_stream` test
  (tests/test_fanout.py) and a `--no-viz` failed-run machine-line test
  (tests/test_055_cli.py, RETRY_YAML VERDICT: FAIL pattern with `--no-viz`:
  machine FAILURE printed, no machine SUCCESS, exit 1).

Round 3 is the stop-rule cap: no further re-review round was dispatched.
The round-3 fix is a two-test addition applied without a reviewer pass.

Round 4 (user-requested, beyond the skill's three-round cap):

- Agent 1 (structure and coverage): no Critical, no Important findings.
  Every file, symbol, and line reference resolves against the live tree;
  removal sweep complete; scope decisions explicit; coverage maps each
  decision to Files, Verification plan, and tests.
- Agent 2 (assumptions and blind spots): no Critical, no Important
  findings. Line citations match the code; both Unverified assumptions are
  genuinely unverifiable from engine code and insulated (the design does
  not depend on them); cycle-free claim holds; dead-code sweep accurate;
  CHANGELOG reword confirmed in place; same-install invariant holds.

The review loop closes here: round 4 returned no Critical or Important
findings.

Post-merge review (PR 2, copilot review 6147960207), applied on main after
the merge:

- Medium - accepted and fixed in tests/test_fanout.py: the synthetic
  SUCCESS lines in test_consume_stream_prefixes_and_captures_url,
  test_consume_stream_merges_failure_line, and
  test_pump_threads_token_end_to_end were printed unflushed onto a
  block-buffered pipe, so the marker only reached the pump at process
  exit. The tests passed without exercising live keep-alive detection and
  each waited out a five-second sleep. The child scripts now flush the
  SUCCESS print, and each test asserts the pump returned while the child
  was still alive (child.poll() is None, and an after-sleep line written
  to line-buffered stderr was never consumed). Red demonstrated against
  the unflushed children; green in 0.15s instead of the previous 15s.
