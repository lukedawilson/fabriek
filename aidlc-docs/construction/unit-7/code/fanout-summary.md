# Unit-7 Code Summary - Shared Fanout

- `src/fabriek/core/fanout/model.py` owns the `Fanout` aggregate,
  `FanoutEntry`, entry/state/outcome enums, the immutable `FanoutSnapshot`, and
  the thread-safe `FanoutProgress` store. Progress is in memory only.
- `src/fabriek/core/fanout/launcher.py` defines the `FanoutLauncher` port with
  launch, observe, and cancel operations.
- `src/fabriek/engine/fanout_progress.py` now stores rows in the shared
  `Fanout` aggregate through `FanoutEntry` while preserving the existing page
  payload shape, placeholder rows, and orchestrator row.
- `src/fabriek/engine/fanout.py` builds the aggregate for one selected backend
  and passes it to the progress writer.
- `src/fabriek/engine/repo_fanout.py` provides `LocalFanoutLauncher`, the
  local parent/child process implementation of the launcher port, and uses it
  for launch/observe/cancel while the aggregate records transitions.
