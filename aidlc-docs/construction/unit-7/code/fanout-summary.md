# Unit-7 Code Summary - Shared Fanout

- `src/fabriek/core/fanout/model.py` owns the `Fanout` aggregate,
  `FanoutEntry`, entry/state/outcome enums, the immutable `FanoutSnapshot`, and
  the thread-safe `FanoutProgress` store. Progress is in memory only.
- `src/fabriek/core/fanout/launcher.py` defines the `FanoutLauncher` protocol as
  a future seam. It is not used by unit-7 production code.
- `src/fabriek/engine/fanout_progress.py` now stores rows in the shared
  `Fanout` aggregate through `FanoutEntry` while preserving the existing page
  payload shape, placeholder rows, and orchestrator row.
- `src/fabriek/engine/fanout.py` builds the aggregate for one selected backend
  and passes it to the progress writer.
- `src/fabriek/engine/repo_fanout.py` provides `LocalFanoutLauncher`, the
  local parent/child process farm, with `run` and `cancel`; the shared
  `Fanout` aggregate records entry transitions and the final outcome.
