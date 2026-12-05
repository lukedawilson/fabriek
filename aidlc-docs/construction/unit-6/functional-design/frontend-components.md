# Unit-6 Functional Design - Frontend Components (central viz)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

The central viz is a control-plane service with three views. Every read is scoped
by the viewer id header (FD-6); the existing local per-run page (viz/page.py,
viz/runs_view.py) is the starting point for the live view. Local mode viz is
unchanged.

## Design system

All three views use the Carbon design system, as the rest of the viz does: the
vendored Carbon web components in src/fabriek/viz/vendor/ (data-table, checkbox,
button, tag, tile, notification, tooltip, ui-shell, and the rest) with their cds-*
custom elements and --cds-* design tokens, and the existing theme zones
(cds-theme-zone-g100 dark default, cds-theme-zone-white light) with the persisted
theme toggle (localStorage 'adl-theme'). No invented CSS: no new CSS frameworks,
no hand-rolled component styles where a Carbon component or token exists; new
markup reuses the existing viz page shell and stylesheet conventions.

## LandingPage

- Purpose: entry point; lists the viewer's in-progress and recent runs.
- Data: run list scoped by viewer id (owner id match), newest first.
- Layout: header (viewer identity placeholder, reporting link), run list, submit
  hint (CLI command snippet for `fabriek <pipeline.yaml> --cluster`).
- Components: LandingPage (page), RunList, RunCard.
- RunCard fields: repo name, git ref, state chip (color per RunState), age,
  step progress, link to PerRunView.

## PerRunView (live)

- Purpose: live per-run view, built on the existing local runs_view page extended
  to pull from the run store and pod logs instead of local state.
- Data: run record + step states + streamed pod logs tagged with pod identity.
- Components: PerRunView (page), StepTimeline (step states as timeline rows with
  retry badges), LogPane (follows the active step pod's logs), GatePanel (test and
  review gate verdicts, same presentation as local mode), SyncBackPanel (branch +
  commit sha once pushed).
- Live behaviour: refreshes while the run lease is held; shows the re-adopt notice
  if the run was re-adopted after a worker failure.

## ReportingView

- Purpose: historical aggregates, per FD-5 (aggregation is per repo).
- Data: completed runs scoped by viewer id, grouped by consumer repo; time-window
  filterable.
- Components: ReportingView (page), TimeWindowFilter (last 7/30/90 days + custom),
  RepoAggregateCard (runs over time mini-chart, success rate, total wall time),
  RunDrillDown (table of the repo's runs linking to PerRunView).
- Per-run report links from the local reporting module (reporting/render.py) are
  reused for the per-run artifacts.

## Viewer scoping seam

- One data-access layer (`viz` query functions) takes viewer_id on every call and
  filters on owner id; no view queries the run store without it (FD-6).
- The header value is self-declared in the first slice (NFR-6.2); the seam is
  where a future Entra ingress verification replaces the value, with no change
  downstream.

## Explicit non-goals for the first slice

- No authentication UI, no login page (auth provider deferred, NFR-6.2).
- No billing or tenant-management UI (deferred out of unit 6).
- No scheduling/webhook UI (manual triggers only, FD-2).
