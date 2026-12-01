# Plan 072: fanout outcome token

> **Status: NOT READY - needs planning**

## Goal

Stop the fanout parent from misclassifying a running child as finished when
arbitrary child output happens to contain the terminal-marker phrase. The
markers stop being human sentences and become a per-run random token the child
echoes, matched exactly by the pump.

## The bug

`fanout.py` matches the child's terminal markers as SUBSTRINGS of every stdout
line the child prints:

- `FINISHED_MARKER = "Pipeline finished: press ctrl+c to exit"` (fanout.py:40)
- `FAILED_MARKER = "fabriek: pipeline failed - exiting with code 1"` (fanout.py:41)
- `is_finished_line(line)` / `is_failed_line(line)` both use `marker in line`
  (fanout.py:~274-279)

The fabriek pipeline's `brief` step prints the repo CHANGELOG to stdout.
CHANGELOG.md line 240 contained the finished-marker phrase as prose
describing the keep-alive feature. Within seconds of spawn, each child's
stdout carried a line containing the phrase; `consume_stream` (fanout.py
305-322) saw it, returned `finished=True`, `classify_outcome` (fanout.py
284-294) said PASSED, the parent printed the table and "Fanout finished"
(fanout.py 450-452) and stopped draining the pipe. The children kept running
the real pipeline; their 65KB stdout pipes filled and each child froze
blocked in `print` mid-run. Observed three times (attempts 1-3): table says
PASSED instantly, nothing gets committed, plans stay unstamped.

`is_failed_line` has the identical substring vulnerability.

## Proposed design (the direction to plan)

- The fanout parent generates a random token per run (a uuid), passes it to
  each child via an env var.
- The child, in the keep-alive completion path, prints the human line as
  today plus one machine line: `FABRIEK_FANOUT_OUTCOME:<token>:SUCCESS`
  (and `:FAILURE` on the failed path).
- The pump matches only on `<token>`; everything else is ignored.

Touch points found so far (for the eventual planning doc):

- fanout.py: child argv built at ~194-201; Popen at 410-413 (stdout=PIPE,
  stderr=STDOUT, text, utf-8, errors=replace, bufsize=1, no env passed, so
  the token env var slots in there); `consume_stream` 305-322 and `_pump`
  335-355 consume the markers; `classify_outcome` 284-294 keeps the
  `--no-viz` dead-process fallback (returncode == 0 -> PASSED).
- cli.py 516-529: success -> plan stamp; failure -> human failed marker to
  stderr (524); keep-alive finished marker (527) then `_wait_for_interrupt`
  (84-88). The machine line prints next to these, only when the token env
  var is set, so standalone runs are unchanged.
- Tests pinning today's behavior: tests/test_fanout.py TestStreamMatchers
  (362-367 substring asserts; consume_stream tests ~390-410 whose child
  scripts print the markers); tests/test_055_cli.py:16 KEEPALIVE_LINE and
  its asserts (120/135/150/165/177).
- Same-install invariant: the child runs `sys.executable -m fabriek` from the
  parent's own interpreter, so parent and child always ship the token
  contract together; no version-mismatch matrix is needed.

## Interim mitigation (done)

CHANGELOG.md:240 reworded to drop the phrase, so the current released fanout
no longer false-triggers on the changelog. This unblocks runs on the current
version until the token design lands.
