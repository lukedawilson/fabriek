# Unit-14 Frontend Components - Public Backend Plugin API

**Status**: GENERATED - AWAITING USER APPROVAL (2026-12-06).

## Applicability

Unit 14 adds no new browser UI, page, form, or design-system component. The
existing local graph, stage, fanout, history, and analytics views remain the
product surface. They consume the shared run, fanout, and log projections.

## Existing Surfaces

- The graph and stage views continue to show step execution, verdicts, and
  log output. Plugin log events are projected through the existing log path.
- The fanout page continues to show one backend selection for the whole
  invocation and per-entry progress.
- History and analytics continue to read the shared run model. A plugin does
  not provide a separate history or viz.
- The CLI `backend list` and `backend inspect NAME` commands print diagnostics
  to the terminal. They are not a browser UI.

## No New Frontend Validation

No new browser form validation is introduced. Backend configuration is
validated by the plugin, and CLI diagnostics are plain terminal output.

## Out of Scope

- Plugin-specific visual themes.
- A plugin-managed dashboard.
- A separate plugin marketplace UI.
- Frontend changes to the Docker default journey.
