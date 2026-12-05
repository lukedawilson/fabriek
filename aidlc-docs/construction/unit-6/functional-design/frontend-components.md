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
  to pull from the run store. The static HTML is the first paint; a per-run SSE
  feed keeps it live.
- Data: run record + step states + stored step logs (a step's pod logs are stored
  when the step ends; live pod-log tailing follows in the next plan) + lease state.
- Components: PerRunView (page), StepTimeline (step states as timeline rows with
  retry badges), LogPane (stored step logs), GatePanel (test and review gate
  verdicts, same presentation as local mode), SyncBackPanel (branch + commit sha
  once pushed).
- Live behaviour: the page opens `/runs/<id>/events`, applies the full snapshot,
  then changed frames, and closes the stream on the terminal frame; it shows the
  re-adopt notice if the run was re-adopted after a worker failure.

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

- One data-access layer takes the token-derived identity on every call and filters
  on tenant id and owner id; no view queries the run store without it (FD-6).
- Tokens are validated at `/login` and exchanged for an opaque server-side
  session id; the HttpOnly SameSite=Strict cookie carries only that id, so the
  bearer token is never stored in the browser. `/login` and `/vendor/*` are the
  only unauthenticated routes (NFR-6.2).

## Explicit non-goals for the first slice

- No SSO/Entra integration and no per-user RBAC beyond the viewer, worker, and
  retention roles (bearer tokens only, NFR-6.2).
- No billing or tenant-management UI (deferred out of unit 6).
- No scheduling/webhook UI (manual triggers only, FD-2).

## Cluster egress trust boundary (current)

Cluster submissions do not carry egress authority. A submission selects exactly
one operator-published, hostname-based egress profile for the whole run; every
step that declares `egress:` must name the same profile, and a step with no
`egress:` inherits the run profile. A submission cannot supply classes,
presets, targets, raw hosts, ports, IPs, or CIDRs. Local execution keeps its
existing class, preset, target, and built-in profile behavior.

Ownership:
- The submission API owns the per-run NetworkPolicy. It creates exactly one
  policy, `fabriek-run-<hash(run_id)>` in `fabriek-sandbox`, labeled
  `fabriek.io/run-id` and `app.kubernetes.io/managed-by=fabriek-api`, before
  storing the run row, and deletes it before the row on the API delete path.
  Startup reconciles managed policies against store rows and deletes orphans.
- The worker, retention, and test-auth identities have no NetworkPolicy verbs.
  `fabriek-control-plane` gets a namespaced Role in `fabriek-sandbox` with
  create, get, list, delete, and deletecollection only.
- Retention deletes pods and PVCs through the API path and never deletes a
  NetworkPolicy directly.

Proxy namespace and stack:
- Step proxies and the worker proxy live in the static PSA-restricted
  `fabriek-egress` namespace with a token-free ServiceAccount.
- One entry in the operator profile file generates one proxy ConfigMap, one
  Deployment, one headless Service on 3128, and one proxy NetworkPolicy. Proxy
  pods carry `app.kubernetes.io/name=fabriek-egress-proxy` plus the profile
  label; step pods carry only the profile label and never match a proxy policy.
- The worker proxy `fabriek-worker-egress` uses `--allow-public` and a distinct
  name label; its NetworkPolicy allows ingress only from worker pods. The
  worker receives uppercase and lowercase proxy variables and NO_PROXY entries,
  and its generated egress NetworkPolicy allows only DNS, the submission API
  Service, the Kubernetes API Service, and the worker proxy. A client that
  ignores the proxy variables fails closed.
- Proxies are `Recreate`, use an exec loopback readiness probe, run non-root
  read-only with all capabilities dropped and `seccompProfile: RuntimeDefault`.

Apply order and default-deny:
- The static `16-sandbox-egress-deny.yaml` sorts after
  `15-control-plane-ingress.yaml` and before the workload manifests, so a
  normal apply creates the sandbox default-deny before any workload.
- `fabriek cluster apply --egress-profile-file` creates the namespace, config,
  profile config maps, proxy Deployments, Services, and proxy NetworkPolicies;
  waits for proxy readiness (updated replicas available); applies the static
  deny and worker egress policy; then rolls the API and worker and waits.
  Omitting the profile file means an empty profile set and no step proxy stack;
  a supplied file must contain at least one profile.
- Removal is explicit: freeze submissions through maintenance mode, drain or
  cancel active runs, verify no active run or pod uses the profile, remove it
  from the file and apply, delete the old stack, verify absence.

Version and cutover:
- `CURRENT_SUBMISSION_VERSION = 2`; the exact current predicate is
  `submission_version == 2`. Absent, version 1, and unknown future versions are
  read-only history and are never claimed by a version-2 worker; the queue
  claim returns `{"run": null}`, not 409.
- Cutover: enter maintenance mode (reject new submissions, keep serving
  claims, state, heartbeats, cancels, and reads), drain or cancel v1 runs, stop
  API/workers/retention, archive v1 pods/PVCs/workspaces and external state
  with capacity and checksum proof under
  `FABRIEK_CLUSTER_WORKSPACES/legacy-archive/<run_id>/`, delete v1 pods, PVCs,
  and worker-created NetworkPolicies by label and verify absence, run the
  one-off retirement Job to set `legacy_resources_retired=true`, then apply v2
  and start the API and workers.

Audit dependency:
- Proxy `--events -` writes JSONL to stdout and retains a bounded in-memory
  list (1024 events). Durable proxy-log retention is a deployment logging
  concern, not a claimed per-run audit stream.
