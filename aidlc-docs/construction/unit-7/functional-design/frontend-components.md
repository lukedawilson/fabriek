# Unit-7 Functional Design - Frontend Components

> **Status: APPROVED (2026-12-05T19:27:25Z).**
> Unit 7 is a data-source refactor for the existing local UI. It adds no new
> page, component, visual style, or interaction. This file records the current
> component boundaries so the implementing agent does not redesign them.

## Component hierarchy

| Level | Component | Current source | Unit-7 change |
| --- | --- | --- | --- |
| Shell | Viz page shell | `src/fabriek/viz/page.py` and assets | None |
| Page | Fanout landing page | `src/fabriek/viz/assets/fanout.html` and `fanout.js` | Payload source moves behind `ViewReadModel`; markup and polling unchanged |
| Page | Graph and stage page | `src/fabriek/viz/assets/page.html` and `page.js`, generated into `src/fabriek/viz/page.py` | Payload source moves behind `ViewReadModel`; topology and stage view unchanged |
| Page | History page | `src/fabriek/viz/assets/runs.html` and `runs.js` | History projections move behind `ViewReadModel` where they fit; payload shape unchanged |
| Data view | Stats data route | Existing `/stats/data` route backed by the reporting layer | No page component is added; reporting metrics remain in the reporting layer |
| Page | Run status | `src/fabriek/engine/run_status.py` | Uses the shared run snapshot; output format unchanged |

## Props and state

### Fanout page

- Input: `FanoutSnapshot` from the existing `/fanout/<id>/data` route.
- Displayed state: fanout id, state, started and finished time, summary counts,
  and one row per entry.
- Row fields: repo, source or slug, branch, state, age, and live URL.
- Local browser state: polling timer and last response. No client-side fanout
  state store is added.

### Graph and stage page

- Input: `RunSnapshot` plus the existing topology and node payloads.
- Displayed state: current step, step status, verdicts, artifacts, notes, and
  live events.
- The stage accordion, topology, and event stream keep their existing markup
  and interactions.

### History and stats

- Input: v2 history records and reporting metrics. V1 files are not exposed.
- Displayed state: filters, run list, status, duration, verdicts, artifacts,
  and charts.
- The view read model returns the same payload keys. It does not recompute
  metrics.

## User interactions

- Start a run or fanout through the existing CLI.
- Open the local page through the existing automatic browser path.
- Poll the existing data routes.
- Click a run or fanout row to open its existing detail page.
- Stop through the existing Ctrl+C/SIGINT process path. No cancel control or route is added.

No new button, form, route, or keyboard interaction is introduced.

## Form validation

No new form is introduced. Existing CLI validation and the existing page
route validation remain in force. The refactor must not move input validation
into the view model.

## API integration points

| Page action | Existing route | Data source after unit 7 |
| --- | --- | --- |
| Fanout page | `GET /fanout/<id>` | Static page asset |
| Fanout data | `GET /fanout/<id>/data` | `FanoutSnapshot` through `ViewReadModel` |
| Graph page | `GET /` | Static page asset |
| Graph topology | `GET /topology` | Existing topology payload through `ViewReadModel` |
| Graph events | `GET /events` | Existing event stream; no backend-specific read |
| History page | `GET /history` | Existing page asset |
| History data | `GET /history/data` | Existing history projections through `ViewReadModel` |
| Run detail | `GET /history/<id>/data` | Existing run detail payload |
| Stats | `GET /stats/data` | Existing reporting metrics |

The view read model is read-only. The routes, content types, polling behavior,
and payload keys remain compatible with the current UI.

## Accessibility and safety

- Existing focus order, labels, and accessible names are unchanged.
- No new custom control is added.
- The view model receives already-redacted text and never reintroduces raw
  secrets or unsanitized backend output.
- No new remote origin, script source, or inline event handler is introduced.
