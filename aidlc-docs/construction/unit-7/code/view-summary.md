# Unit-7 Code Summary - Shared View

- `src/fabriek/core/view/read_model.py` is a read-only projection over
  injected run, fanout, history, stats, and run-detail sources. It returns data
  only: no HTML, no HTTP, no metrics computation, no mutation.
- `src/fabriek/viz/runs_view.py` adds `build_view_model`, wiring the existing
  history/stats/detail payload builders as injected sources.
- `src/fabriek/viz/server.py` builds one read model per handler and routes the
  fanout data, history list, stats, and run-detail payloads through it. Routes,
  content types, polling, and payload keys are unchanged.
